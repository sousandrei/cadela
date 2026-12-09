from __future__ import annotations

from math import cos, isclose, isfinite, radians, sin
from typing import TYPE_CHECKING, Literal, TypedDict

import FreeCAD as App

from .measurement import validate_subelement
from .native import (
    ObjectIdentity,
    object_identity,
    require_document,
    require_object,
    require_subelement,
    transaction,
    undoable_transaction,
)
from .part_design import require_body
from .protocol import CommandError
from .protocol import sketcher as requests

if TYPE_CHECKING:
    import Part
    import Sketcher


class RectangleSketch(ObjectIdentity):
    body_id: str
    width_mm: float
    height_mm: float
    fully_constrained: bool


class CircleSketch(ObjectIdentity):
    body_id: str
    center_x_mm: float
    center_y_mm: float
    diameter_mm: float
    fully_constrained: bool


def create_rectangle_sketch(
    document: App.Document, body: App.DocumentObject, width: float, height: float
) -> tuple[App.DocumentObject, float, float]:
    import Part
    import Sketcher

    sketch = _plane_sketch(body, "xy")
    points = (
        App.Vector(0, 0, 0),
        App.Vector(width, 0, 0),
        App.Vector(width, height, 0),
        App.Vector(0, height, 0),
    )
    sketch.addGeometry(
        [
            Part.LineSegment(point, points[(index + 1) % 4])
            for index, point in enumerate(points)
        ],
        False,
    )
    sketch.addConstraint(
        [
            *(
                Sketcher.Constraint("Coincident", side, 2, (side + 1) % 4, 1)
                for side in range(4)
            ),
            Sketcher.Constraint("Horizontal", 0),
            Sketcher.Constraint("Vertical", 1),
            Sketcher.Constraint("Horizontal", 2),
            Sketcher.Constraint("Vertical", 3),
            Sketcher.Constraint("Coincident", 0, 1, -1, 1),
        ]
    )
    width_constraint = sketch.addConstraint(
        Sketcher.Constraint("DistanceX", 0, 1, 0, 2, width)
    )
    height_constraint = sketch.addConstraint(
        Sketcher.Constraint("DistanceY", 1, 1, 1, 2, height)
    )
    sketch.renameConstraint(width_constraint, "Width")
    sketch.renameConstraint(height_constraint, "Height")
    _solve_sketch(document, sketch, "rectangle")
    return (
        sketch,
        sketch.getDatum(width_constraint).Value,
        sketch.getDatum(height_constraint).Value,
    )


def create_circle_sketch(
    document: App.Document,
    body: App.DocumentObject,
    x: float,
    y: float,
    diameter: float,
) -> tuple[App.DocumentObject, float, float, float]:
    import Part
    import Sketcher

    sketch = _plane_sketch(body, "xy")
    circle = sketch.addGeometry(
        Part.Circle(App.Vector(x, y, 0), App.Vector(0, 0, 1), diameter / 2), False
    )
    diameter_constraint = sketch.addConstraint(
        Sketcher.Constraint("Diameter", circle, diameter)
    )
    sketch.renameConstraint(diameter_constraint, "Diameter")

    if x == 0 and y == 0:
        sketch.addConstraint(Sketcher.Constraint("Coincident", circle, 3, -1, 1))
    else:
        for value, axis, origin_axis in ((x, "X", -2), (y, "Y", -1)):
            if value == 0:
                sketch.addConstraint(
                    Sketcher.Constraint("PointOnObject", circle, 3, origin_axis)
                )
            else:
                constraint = sketch.addConstraint(
                    Sketcher.Constraint(f"Distance{axis}", circle, 3, value)
                )
                sketch.renameConstraint(constraint, f"Center{axis}")

    _solve_sketch(document, sketch, "circle")
    center = sketch.getPoint(circle, 3)
    return sketch, center.x, center.y, sketch.getDatum(diameter_constraint).Value


def _plane_sketch(
    body: App.DocumentObject, plane: requests.Plane
) -> App.DocumentObject:
    role = f"{plane.upper()}_Plane"
    support = next(
        (feature for feature in body.Origin.OriginFeatures if feature.Role == role),
        None,
    )
    if support is None:
        raise CommandError(
            "plane_unavailable",
            f"Body {body.Name!r} has no {plane.upper()} origin plane.",
        )
    return _attached_sketch(body, support, "")


def _attached_sketch(
    body: App.DocumentObject, support: App.DocumentObject, subelement: str
) -> App.DocumentObject:
    sketch = body.newObject("Sketcher::SketchObject", "Sketch")
    sketch.AttachmentSupport = [(support, subelement)]
    sketch.MapMode = "FlatFace"
    return sketch


def _solve_sketch(
    document: App.Document, sketch: App.DocumentObject, shape: str
) -> None:
    document.recompute()
    if (
        not sketch.isValid()
        or not sketch.FullyConstrained
        or not sketch.Shape.isClosed()
    ):
        raise CommandError(
            "sketch_failed",
            f"FreeCAD could not solve a closed, fully constrained {shape}.",
        )


def rectangle_sketch(request: requests.CreateRectangleSketch) -> RectangleSketch:
    document = require_document(request.document_id)
    body = require_body(document, request.body_id)
    with transaction(document, "Cadela: Create rectangle sketch"):
        sketch, width, height = create_rectangle_sketch(
            document, body, request.width_mm, request.height_mm
        )
        return {
            **object_identity(document, sketch),
            "body_id": body.Name,
            "width_mm": width,
            "height_mm": height,
            "fully_constrained": sketch.FullyConstrained,
        }


def circle_sketch(request: requests.CreateCircleSketch) -> CircleSketch:
    document = require_document(request.document_id)
    body = require_body(document, request.body_id)
    with transaction(document, "Cadela: Create circle sketch"):
        sketch, x, y, diameter = create_circle_sketch(
            document,
            body,
            request.center_x_mm,
            request.center_y_mm,
            request.diameter_mm,
        )
        return {
            **object_identity(document, sketch),
            "body_id": body.Name,
            "center_x_mm": x,
            "center_y_mm": y,
            "diameter_mm": diameter,
            "fully_constrained": sketch.FullyConstrained,
        }


class SketchPoint(TypedDict):
    x: float
    y: float


class SketchGeometry(TypedDict):
    index: int
    type_id: str
    construction: bool
    start: SketchPoint | None
    through: SketchPoint | None
    end: SketchPoint | None
    center: SketchPoint | None
    radius_mm: float | None
    major_radius_mm: float | None
    minor_radius_mm: float | None
    spline_degree: int | None


class SketchConstraint(TypedDict):
    index: int
    name: str | None
    kind: str
    driving: bool
    editable: bool
    value: float | None
    unit: requests.Unit | None


_SolverStatus = Literal["empty", "underconstrained", "fully_constrained", "invalid"]


class SketchState(ObjectIdentity):
    closed_wire_count: int
    open_wire_count: int
    geometry_count: int
    constraint_count: int
    degrees_of_freedom: int | None
    solver_status: _SolverStatus
    profile_status: Literal["empty", "open", "invalid", "closed"]
    geometry: list[SketchGeometry]
    constraints: list[SketchConstraint]
    external_geometry: list[SketchGeometry]
    external_geometry_count: int


class GeometryAddition(TypedDict):
    geometry_indices: list[int]
    sketch: SketchState


class ConstraintAddition(TypedDict):
    constraint_indices: list[int]
    sketch: SketchState


class ConstraintChange(TypedDict):
    constraint: SketchConstraint
    changed: bool
    sketch: SketchState


_PREVIEW = 40
_CONSTRAINT_TYPES = {
    "point_on_object": "PointOnObject",
    "symmetric": "Symmetric",
    "block": "Block",
    "coincident": "Coincident",
    "tangent": "Tangent",
    "horizontal": "Horizontal",
    "vertical": "Vertical",
    "equal": "Equal",
    "parallel": "Parallel",
    "perpendicular": "Perpendicular",
    "length": "Distance",
    "distance_x": "DistanceX",
    "distance_y": "DistanceY",
    "distance_to_line": "Distance",
    "radius": "Radius",
    "diameter": "Diameter",
    "angle": "Angle",
}
_LENGTH_TYPES = {"Distance", "DistanceX", "DistanceY", "Radius", "Diameter"}
_ANGLE_TYPES = {"Angle", "AngleViaPoint", "AngleViaPointAndPoint"}


def _require_sketch(document: App.Document, sketch_id: str) -> App.DocumentObject:
    sketch = require_object(document, sketch_id)
    if not sketch.isDerivedFrom("Sketcher::SketchObject"):
        raise CommandError(
            "invalid_sketch", f"Object {sketch_id!r} is not a Sketcher sketch."
        )
    return sketch


def _xy(value: App.Vector | None) -> SketchPoint | None:
    return {"x": value.x, "y": value.y} if value is not None else None


def _geometry_info(
    sketch: App.DocumentObject, index: int, curve: Part.Geometry
) -> SketchGeometry:
    import Part

    through = None
    if isinstance(curve, Part.ArcOfCircle):
        through = curve.value((curve.FirstParameter + curve.LastParameter) / 2)
    return {
        "index": index,
        "type_id": getattr(curve, "TypeId", type(curve).__name__),
        "construction": index < 0 or sketch.getConstruction(index),
        "start": _xy(getattr(curve, "StartPoint", getattr(curve, "Point", None))),
        "through": _xy(through),
        "end": _xy(getattr(curve, "EndPoint", None)),
        "center": _xy(getattr(curve, "Center", None)),
        "radius_mm": getattr(curve, "Radius", None),
        "major_radius_mm": getattr(curve, "MajorRadius", None),
        "minor_radius_mm": getattr(curve, "MinorRadius", None),
        "spline_degree": curve.Degree if isinstance(curve, Part.BSplineCurve) else None,
    }


def _constraint_info(
    sketch: App.DocumentObject, index: int, constraint: Sketcher.Constraint
) -> SketchConstraint:
    kind, name = constraint.Type, constraint.Name or None
    unit: requests.Unit | None = None
    if kind in _LENGTH_TYPES:
        unit = "mm"
    elif kind in _ANGLE_TYPES:
        unit = "deg"
    value = sketch.getDatum(index).getValueAs(unit).Value if unit is not None else None
    driving = unit is not None and sketch.getDriving(index)
    paths = {f"Constraints[{index}]", f"Constraints.{name}"}
    editable = bool(name and driving and sketch.getActive(index)) and not any(
        path.lstrip(".") in paths for path, _ in sketch.ExpressionEngine
    )
    return {
        "index": index,
        "name": name,
        "kind": kind,
        "driving": driving,
        "editable": editable,
        "value": value if value is None or isfinite(value) else None,
        "unit": unit,
    }


def _state(document: App.Document, sketch: App.DocumentObject) -> SketchState:
    geometry_count, constraint_count = sketch.GeometryCount, sketch.ConstraintCount
    shape = sketch.Shape
    wires = shape.Wires
    closed_wire_count = sum(wire.isClosed() for wire in wires)
    external = getattr(sketch, "ExternalGeo", ())
    freedom = sketch.DoF
    if not geometry_count:
        status: _SolverStatus = "empty"
        freedom = 0
    elif freedom < 0 or not sketch.isValid():
        status = "invalid"
    else:
        status = "fully_constrained" if sketch.FullyConstrained else "underconstrained"
    return {
        **object_identity(document, sketch),
        "geometry_count": geometry_count,
        "closed_wire_count": closed_wire_count,
        "open_wire_count": len(wires) - closed_wire_count,
        "constraint_count": constraint_count,
        "degrees_of_freedom": freedom if freedom >= 0 else None,
        "solver_status": status,
        "profile_status": _profile_status(shape, closed_wire_count, wires),
        "geometry": [
            _geometry_info(sketch, index, curve)
            for index, curve in enumerate(sketch.Geometry[:_PREVIEW])
        ],
        "external_geometry_count": max(0, len(external) - 2),
        "external_geometry": [
            _geometry_info(sketch, -index - 1, curve)
            for index, curve in enumerate(external[2 : 2 + _PREVIEW], start=2)
        ],
        "constraints": [
            _constraint_info(sketch, index, constraint)
            for index, constraint in enumerate(sketch.Constraints[:_PREVIEW])
        ],
    }


def _profile_status(
    shape: Part.Shape, closed_count: int, wires: list[Part.Wire]
) -> Literal["empty", "open", "invalid", "closed"]:
    import Part

    if not shape.Edges:
        return "empty"
    if not shape.isValid():
        return "invalid"
    if closed_count != len(wires) or not wires:
        return "open"
    try:
        faces = Part.makeFace(wires, "Part::FaceMakerBullseye")
        return "closed" if faces.Faces and faces.isValid() else "invalid"
    except (RuntimeError, Part.OCCError):
        return "invalid"


def _recompute_edit(document: App.Document, sketch: App.DocumentObject) -> None:
    status = sketch.solve()
    if status != 0:
        raise CommandError(
            "sketch_failed", f"FreeCAD rejected the sketch edit (solver code {status})."
        )
    document.recompute()
    if not sketch.isValid():
        raise CommandError(
            "sketch_failed",
            f"FreeCAD could not recompute the sketch: {sketch.getStatusString()}",
        )


def create_sketch(request: requests.CreateSketch) -> SketchState:
    document = require_document(request.document_id)
    body = require_body(document, request.body_id)
    with undoable_transaction(document, "Cadela: Create sketch"):
        if request.support is not None:
            sketch = _face_sketch(document, body, request.support)
        else:
            assert request.plane is not None
            sketch = _plane_sketch(body, request.plane)
        if request.label is not None:
            sketch.Label = request.label
        document.recompute()
        if not sketch.isValid():
            raise CommandError(
                "sketch_failed",
                "FreeCAD could not attach the sketch to the body plane.",
            )
        return _state(document, sketch)


def inspect_sketch(request: requests.SketchTarget) -> SketchState:
    document = require_document(request.document_id)
    return _state(document, _require_sketch(document, request.sketch_id))


def _native_geometry(spec: requests.GeometrySpec) -> Part.Geometry:
    import Part

    points = [App.Vector(x, y, 0) for x, y in spec.points]
    try:
        if spec.kind == "line":
            return Part.LineSegment(*points)
        if spec.kind == "circle":
            return Part.Circle(points[0], App.Vector(0, 0, 1), spec.radius_mm)
        if spec.kind == "ellipse":
            angle = radians(spec.angle_deg % 360)
            center = points[0]
            major = App.Vector(cos(angle), sin(angle), 0) * spec.radius_mm
            minor = App.Vector(-sin(angle), cos(angle), 0) * spec.minor_radius_mm
            return Part.Ellipse(center + major, center + minor, center)
        if spec.kind == "bspline":
            spline = Part.BSplineCurve()
            spline.interpolate(Points=points, PeriodicFlag=spec.closed)
            return spline
        return Part.Arc(*points)
    except (RuntimeError, ValueError, Part.OCCError) as error:
        raise CommandError(
            "invalid_geometry", f"FreeCAD could not construct the {spec.kind}: {error}"
        ) from error


def add_sketch_geometry(request: requests.AddSketchGeometry) -> GeometryAddition:
    document = require_document(request.document_id)
    sketch = _require_sketch(document, request.sketch_id)
    geometries = [_native_geometry(spec) for spec in request.geometry]
    with undoable_transaction(document, "Cadela: Add sketch geometry"):
        indices = list(sketch.addGeometry(geometries, False))
        for index, spec in zip(indices, request.geometry, strict=True):
            if spec.construction:
                sketch.setConstruction(index, True)
        _recompute_edit(document, sketch)
        return {"geometry_indices": indices, "sketch": _state(document, sketch)}


def _geometry_at(
    geometry: list[Part.Geometry], external: list[Part.Geometry], index: int
) -> Part.Geometry:
    curves = external if index < 0 else geometry
    position = -index - 1 if index < 0 else index
    if position >= len(curves):
        raise CommandError(
            "geometry_not_found", f"Geometry index {index} is outside the sketch."
        )
    return curves[position]


def _native_constraint(
    geometry: list[Part.Geometry],
    external: list[Part.Geometry],
    spec: requests.ConstraintSpec,
) -> Sketcher.Constraint:
    import Part
    import Sketcher

    indices = spec.indices
    point_refs: tuple[int, ...] = ()
    if spec.kind in ("coincident", "tangent", "distance_x", "distance_y"):
        point_refs, indices = indices, ()
    elif spec.kind in ("point_on_object", "symmetric"):
        point_refs, indices = indices[:-1], indices[-1:]
        if spec.kind == "symmetric" and not isinstance(
            _geometry_at(geometry, external, indices[0]), Part.LineSegment
        ):
            raise CommandError(
                "invalid_geometry", "The symmetry axis must be a straight line."
            )
    elif spec.kind == "distance_to_line":
        point_refs, indices = indices[:2], indices[2:]
        if not isinstance(
            _geometry_at(geometry, external, indices[0]), Part.LineSegment
        ):
            raise CommandError(
                "invalid_geometry", "The distance target must be a straight line."
            )

    for index in indices:
        _geometry_at(geometry, external, index)
    for index, position in zip(point_refs[::2], point_refs[1::2], strict=True):
        if index == -1:
            continue
        curve = _geometry_at(geometry, external, index)
        attribute = {1: "StartPoint", 2: "EndPoint", 3: "Center"}[position]
        if not hasattr(curve, attribute) and not (
            position == 1 and isinstance(curve, Part.Point)
        ):
            raise CommandError(
                "invalid_geometry_point",
                f"Geometry {index} does not expose that point.",
            )
    kind = _CONSTRAINT_TYPES[spec.kind]
    if spec.value is None:
        return Sketcher.Constraint(kind, *spec.indices)
    value = radians(spec.value) if spec.kind == "angle" else spec.value
    return Sketcher.Constraint(kind, *spec.indices, value)


def add_sketch_constraints(
    request: requests.AddSketchConstraints,
) -> ConstraintAddition:
    document = require_document(request.document_id)
    sketch = _require_sketch(document, request.sketch_id)
    names = {constraint.Name for constraint in sketch.Constraints if constraint.Name}
    for spec in request.constraints:
        if spec.name is not None:
            if spec.name in names:
                raise CommandError(
                    "constraint_name_exists",
                    f"Constraint {spec.name!r} already exists in this sketch.",
                )
            names.add(spec.name)
    geometry = sketch.Geometry
    external = getattr(sketch, "ExternalGeo", [])
    constraints = [
        _native_constraint(geometry, external, spec) for spec in request.constraints
    ]
    with undoable_transaction(document, "Cadela: Add sketch constraints"):
        indices = list(sketch.addConstraint(constraints))
        for index, spec in zip(indices, request.constraints, strict=True):
            if spec.name is not None:
                sketch.renameConstraint(index, spec.name)
        renamed = sketch.Constraints
        for index, spec in zip(indices, request.constraints, strict=True):
            if spec.name is not None and renamed[index].Name != spec.name:
                raise CommandError(
                    "constraint_name_rejected",
                    f"FreeCAD did not accept the name {spec.name!r}.",
                )
        _recompute_edit(document, sketch)
        return {"constraint_indices": indices, "sketch": _state(document, sketch)}


def set_sketch_constraint(request: requests.SetSketchConstraint) -> ConstraintChange:
    document = require_document(request.document_id)
    sketch = _require_sketch(document, request.sketch_id)
    for index, constraint in enumerate(sketch.Constraints):
        if constraint.Name == request.name:
            break
    else:
        raise CommandError(
            "constraint_not_found", f"Sketch has no constraint named {request.name!r}."
        )
    previous = _constraint_info(sketch, index, constraint)
    if not previous["editable"]:
        raise CommandError(
            "constraint_read_only",
            "Choose an active, named driving dimension without an expression.",
        )
    if previous["unit"] != request.unit:
        raise CommandError(
            "constraint_unit_mismatch", f"Use {previous['unit']} for this constraint."
        )
    value = previous["value"]
    if value is not None and isclose(
        value, request.value, rel_tol=1e-12, abs_tol=1e-10
    ):
        return {
            "constraint": previous,
            "changed": False,
            "sketch": _state(document, sketch),
        }
    with undoable_transaction(document, f"Cadela: Set {request.name}"):
        try:
            sketch.setDatum(
                index, App.Units.Quantity(f"{request.value} {request.unit}")
            )
        except (RuntimeError, ValueError) as error:
            raise CommandError(
                "sketch_failed", f"FreeCAD rejected the driving dimension: {error}"
            ) from error
        _recompute_edit(document, sketch)
        updated = _constraint_info(sketch, index, sketch.Constraints[index])
        return {
            "constraint": updated,
            "changed": True,
            "sketch": _state(document, sketch),
        }


def name_sketch_constraint(request: requests.NameSketchConstraint) -> ConstraintChange:
    document = require_document(request.document_id)
    sketch = _require_sketch(document, request.sketch_id)
    index = request.constraint_index
    constraints = sketch.Constraints
    if index >= len(constraints):
        raise CommandError("constraint_not_found", f"Sketch has no constraint {index}.")
    current = _constraint_info(sketch, index, constraints[index])
    if current["unit"] is None:
        raise CommandError("invalid_reference", "Choose a dimensional constraint.")
    if current["name"] == request.name:
        return {
            "constraint": current,
            "changed": False,
            "sketch": _state(document, sketch),
        }
    if any(item.Name == request.name for item in constraints):
        raise CommandError(
            "invalid_reference", "This constraint name is already in use."
        )
    with undoable_transaction(document, "Cadela: Name sketch constraint"):
        sketch.renameConstraint(index, request.name)
        _recompute_edit(document, sketch)
        updated = _constraint_info(sketch, index, sketch.Constraints[index])
        if updated["name"] != request.name:
            raise CommandError(
                "invalid_reference", "FreeCAD rejected the constraint name."
            )
        return {
            "constraint": updated,
            "changed": True,
            "sketch": _state(document, sketch),
        }


def _face_sketch(
    document: App.Document, body: App.DocumentObject, reference: requests.FaceSupport
) -> App.DocumentObject:
    import Part

    support = require_object(document, reference.object_id)
    members = list(body.Group)
    if support not in members or not support.isDerivedFrom("PartDesign::Feature"):
        raise CommandError(
            "invalid_support", "Use a face on an earlier feature in the same Body."
        )
    if body.Tip in members and members.index(support) > members.index(body.Tip):
        raise CommandError(
            "invalid_support", "Choose a support at or before the Body's current tip."
        )
    name = validate_subelement(support, reference.face, reference.signature)
    face = require_subelement(support, name)
    if not isinstance(face.Surface, Part.Plane):
        raise CommandError("invalid_support", "Sketch support must be a planar face.")
    return _attached_sketch(body, support, name)


class SketchRemoval(TypedDict):
    removed_indices: list[int]
    sketch: SketchState


def remove_entries(
    request: requests.RemoveSketchGeometry | requests.RemoveSketchConstraints,
) -> SketchRemoval:
    document = require_document(request.document_id)
    sketch = _require_sketch(document, request.sketch_id)
    geometry = isinstance(request, requests.RemoveSketchGeometry)
    count = sketch.GeometryCount if geometry else sketch.ConstraintCount
    label = "geometry" if geometry else "constraints"
    if any(index >= count for index in request.indices):
        raise CommandError(
            "sketch_index_not_found",
            f"One or more {label} indices are outside the sketch.",
        )
    with undoable_transaction(document, f"Cadela: Remove sketch {label}"):
        indices = sorted(request.indices, reverse=True)
        for index in indices:
            if geometry:
                sketch.delGeometry(index)
            else:
                sketch.delConstraint(index)
        _recompute_edit(document, sketch)
        return {"removed_indices": sorted(indices), "sketch": _state(document, sketch)}


class ExternalAddition(TypedDict):
    external_indices: list[int]
    sketch: SketchState


def add_external_geometry(request: requests.ExternalProjection) -> ExternalAddition:
    document = require_document(request.document_id)
    sketch = _require_sketch(document, request.sketch_id)
    source = require_object(document, request.source_id)
    if source == sketch or sketch in source.OutListRecursive:
        raise CommandError(
            "invalid_external_reference",
            "Choose a source that does not depend on the sketch.",
        )
    if not hasattr(sketch, "ExternalGeo"):
        raise CommandError(
            "external_geometry_unavailable",
            "This FreeCAD version does not expose projected sketch geometry.",
        )
    require_subelement(source, request.subelement)
    before = len(sketch.ExternalGeo)
    with undoable_transaction(document, "Cadela: Project external sketch geometry"):
        try:
            sketch.addExternal(source.Name, request.subelement)
        except (RuntimeError, ValueError) as error:
            raise CommandError(
                "external_projection_failed",
                f"FreeCAD could not project the reference: {error}",
            ) from error
        _recompute_edit(document, sketch)
        end = len(sketch.ExternalGeo)
        if end <= before:
            raise CommandError(
                "external_projection_failed",
                "FreeCAD did not add any projected geometry.",
            )
        # FreeCAD reserves -1 and -2 for the sketch axes.
        return {
            "external_indices": [-index - 1 for index in range(before, end)],
            "sketch": _state(document, sketch),
        }
