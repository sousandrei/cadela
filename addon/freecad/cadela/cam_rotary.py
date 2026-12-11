from __future__ import annotations

from importlib import import_module
from importlib.util import find_spec
from itertools import product
from math import atan2, ceil, degrees, floor, hypot
from types import SimpleNamespace

import FreeCAD as App

from . import cam_machine, cam_post
from .protocol import CommandError
from .protocol.cam import RotaryStock, RotarySurface


def routes() -> list[str]:
    try:
        if not find_spec("Path.Main.Workplane"):
            return []
    except (ImportError, ValueError):
        return []
    supported = ["indexed_3_plus_1", "indexed_3_plus_2"]
    try:
        rotary = import_module("Path.Op.RotarySurface")
    except ImportError:
        return supported
    if rotary.ocl is not None:
        supported.extend(
            f"continuous_4_axis_{pattern}"
            for pattern in ("rings", "parallel", "spiral")
        )
    return supported


def uses_rotary(op: App.DocumentObject) -> bool:
    return (
        bool(getattr(op, "Workplane", None))
        or getattr(op, "CadelaOperationKind", "") == "rotary_surface"
    )


def solve_table_pose(
    machine, direction, current=None
) -> tuple[dict[str, float] | None, str]:
    rotation = import_module("Path.Base.Generator.rotation")
    chain = rotation.build_kinematic_chain(machine)
    up = App.Vector(0, 0, 1)
    direction = direction.normalize()
    if direction.isEqual(up, 1e-6):
        return {axis.name: 0.0 for axis in chain}, ""
    if len(chain) == 1:
        axis = chain[0]
        vector = axis.rotation_vector
        if abs(vector.dot(direction)) > 1e-6:
            return None, "The tool direction must be perpendicular to the rotary axis."
        # FreeCAD's single-axis solver can accept an upside-down pose as a flip.
        principal = degrees(atan2(vector.dot(direction.cross(up)), direction.dot(up)))
        first = ceil((axis.min_limit - principal - 1e-7) / 360)
        last = floor((axis.max_limit - principal + 1e-7) / 360)
        candidates = [principal + 360 * turn for turn in range(first, last + 1)]
        if not candidates:
            return None, "No equivalent angle is within the configured travel."
        previous = (current or {}).get(axis.name, 0)
        chosen = min(
            candidates, key=lambda angle: (abs(angle - previous), abs(angle), angle)
        )
        angles = {axis.name: chosen}
    else:
        result = rotation.solve_orientation(machine, direction, current_state=current)
        if not result.success:
            return None, result.reason
        angles = result.angles
    transformed = rotation.compute_rotation_matrix(chain, angles).multVec(direction)
    if not transformed.isEqual(up, 1e-6):
        return (
            None,
            "The solved pose does not put the selected tool direction on machine +Z.",
        )
    return angles, ""


def frame(job: App.DocumentObject, tool_axis: tuple[float, float, float] | None):
    if tool_axis is None:
        return None
    assigned = cam_machine.assignment(job)
    if assigned is None or assigned.profile.rotary is None:
        raise CommandError(
            "cam_rotary_machine_required", "Assign a rotary machine before indexing."
        )
    if "indexed_3_plus_1" not in routes():
        raise CommandError(
            "cam_operation_unavailable",
            "This FreeCAD build has no native indexed workplanes.",
        )
    utility = import_module("Path.Base.Util")
    axis = App.Vector(*tool_axis)
    machine = cam_post.machine_config(
        assigned.profile.postprocessor, "mm", assigned.profile
    )
    pose, reason = solve_table_pose(machine, axis)
    if pose is None:
        raise CommandError(
            "cam_rotary_limit",
            f"The machine cannot reach this tool axis: {reason}",
        )
    return utility.placementFromToolAxis(axis)


def set_frame(job: App.DocumentObject, op: App.DocumentObject, placement) -> None:
    if placement is None:
        if hasattr(op, "Workplane"):
            op.Workplane = None
        return
    native = import_module("Path.Main.Workplane")
    utility = import_module("Path.Base.Util")
    for plane in job.Workplanes.Group:
        if getattr(plane, "CadelaIndexed", False) and utility.sameWorkplane(
            placement, plane.Placement
        ):
            op.Workplane = plane
            return
    from . import cam

    plane = native.createWorkplane(job, placement=placement)
    cam._property(plane, "Bool", "CadelaIndexed", True)
    op.Workplane = plane


def in_frame(obj: App.DocumentObject, placement):
    if placement is None:
        return obj
    shape = obj.Shape.copy().transformShape(
        placement.inverse().toMatrix(), False, False
    )
    return SimpleNamespace(Name=obj.Name, Shape=shape)


def _fixture_bounds(job: App.DocumentObject):
    from . import cam
    from .native import require_object

    return [
        cam._local_shape(job, require_object(job.Document, name)).BoundBox
        for name in cam._fixture_ids(job)
    ]


def _sweep_radius(bounds, omit: str | None) -> float:
    dimensions = [
        axis for axis, rotary in zip("XYZ", "abc", strict=True) if rotary != omit
    ]
    return max(
        (
            hypot(*point)
            for box in bounds
            for point in product(
                *(
                    (getattr(box, f"{axis}Min"), getattr(box, f"{axis}Max"))
                    for axis in dimensions
                )
            )
        ),
        default=0.0,
    )


def surface_clearance_base(job: App.DocumentObject) -> float:
    return max(
        job.Stock.Radius.Value,
        _sweep_radius(_fixture_bounds(job), job.CadelaRotaryStockAxis),
    )


def check_park(job: App.DocumentObject, assigned: cam_machine.Assignment) -> None:
    rotary = assigned.profile.rotary
    if rotary is None:
        return
    if (
        not assigned.travel.minimum_mm[2]
        <= rotary.park_machine_z_mm
        <= assigned.travel.maximum_mm[2]
    ):
        raise CommandError(
            "cam_travel_exceeded",
            f"Machine-Z park {rotary.park_machine_z_mm:g} mm is outside the travel range.",
        )
    omit = rotary.axes[0].letter if len(rotary.axes) == 1 else None
    radius = _sweep_radius([job.Stock.Shape.BoundBox, *_fixture_bounds(job)], omit)
    if (
        rotary.park_machine_z_mm
        < assigned.travel.work_origin_machine_mm[2] + radius + job.CadelaClearanceOffset
    ):
        raise CommandError(
            "cam_rotary_clearance",
            "The machine-Z park must clear the full rotating stock and fixtures.",
        )


def stock(job: App.DocumentObject, definition: RotaryStock) -> App.DocumentObject:
    from . import cam

    native = import_module("Path.Main.Stock")
    vector = App.Vector(1, 0, 0) if definition.axis == "a" else App.Vector(0, 1, 0)
    placement = App.Placement(
        vector * definition.start_mm, App.Rotation(App.Vector(0, 0, 1), vector)
    )
    existing = job.Stock
    if getattr(existing, "CadelaRotaryAxis", "") != definition.axis:
        existing = native.CreateCylinder(
            job, definition.radius_mm, definition.length_mm, placement
        )
        cam._property(existing, "String", "CadelaRotaryAxis", definition.axis)
    else:
        existing.Radius = definition.radius_mm
        existing.Height = definition.length_mm
        existing.Placement = placement
    return existing


def stock_definition(job: App.DocumentObject) -> RotaryStock | None:
    axis = getattr(job, "CadelaRotaryStockAxis", "")
    if axis not in ("a", "b"):
        return None
    return RotaryStock(
        axis,
        job.CadelaRotaryStockRadius,
        job.CadelaRotaryStockLength,
        job.CadelaRotaryStockStart,
    )


def check_surface(
    job: App.DocumentObject,
    options: RotarySurface,
    start_radius: float,
    final_radius: float,
    *,
    from_faces: bool,
) -> None:
    from . import cam

    if f"continuous_4_axis_{options.pattern}" not in routes():
        raise CommandError(
            "cam_operation_unavailable",
            "Rotary surfacing requires a FreeCAD build with Rotary Surface and OpenCAMLib.",
        )
    assignment = cam_machine.assignment(job)
    rotary = assignment.profile.rotary if assignment else None
    blank = stock_definition(job)
    if (
        rotary is None
        or len(rotary.axes) != 1
        or blank is None
        or blank.axis != rotary.axes[0].letter
    ):
        raise CommandError(
            "cam_rotary_machine_required",
            "Use a matching single-axis rotary profile and cylindrical blank.",
        )
    if len(job.Model.Group) != 1:
        raise CommandError(
            "invalid_cam_geometry",
            "Rotary surfacing requires one centered setup model.",
        )
    start, stop = options.axial_range_mm
    if (
        not blank.start_mm - cam.TOLERANCE
        <= start
        < stop
        <= blank.start_mm + blank.length_mm + cam.TOLERANCE
    ):
        raise CommandError(
            "invalid_cam_stock", "Set an axial range inside the cylindrical blank."
        )
    axis = rotary.axes[0]
    first, last = options.angular_range_deg
    if options.pattern == "rings" and (
        from_faces or abs(last - first - 360) > cam.TOLERANCE
    ):
        raise CommandError(
            "invalid_cam_operation",
            "Use a full 360-degree sweep and explicit axial bounds for rotary rings.",
        )
    if not axis.minimum_deg <= first < last <= axis.maximum_deg:
        raise CommandError(
            "cam_rotary_limit", "Set angular extents inside the rotary travel limits."
        )
    if (
        not 0 <= final_radius < start_radius
        or abs(start_radius - blank.radius_mm) > cam.TOLERANCE
    ):
        raise CommandError(
            "invalid_cam_depth",
            "Set the start radius to the blank radius and a smaller nonnegative final radius.",
        )


def configure_surface(
    op: App.DocumentObject, options: RotarySurface, *, from_faces: bool
) -> None:
    op.CutPattern = options.pattern.title()
    op.CutMode = "Climb"
    op.FeedMode = "AxialOnly"
    op.StartX, op.StopX = options.axial_range_mm
    op.StartAngle, op.StopAngle = options.angular_range_deg
    op.StepOver = options.axial_stepover_mm
    op.AngularResolution = options.angular_step_deg
    op.RadialStockToLeave = options.radial_stock_mm
    op.BoundaryFromFaces = from_faces


def surface_settings(op: App.DocumentObject) -> RotarySurface:
    return RotarySurface(
        op.CutPattern.lower(),
        (op.StartX.Value, op.StopX.Value),
        (op.StartAngle.Value, op.StopAngle.Value),
        op.StepOver.Value,
        op.AngularResolution.Value,
        op.RadialStockToLeave.Value,
    )
