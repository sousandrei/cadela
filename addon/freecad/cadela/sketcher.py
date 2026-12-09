from __future__ import annotations

from contextlib import AbstractContextManager
from math import isclose, isfinite, radians
from typing import TYPE_CHECKING, Literal, TypedDict

import FreeCAD as App

from .native import (
    ObjectIdentity,
    object_identity,
    require_document,
    require_object,
    require_subelement,
    transaction,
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
    geometry_count: int
    constraint_count: int
    degrees_of_freedom: int | None
    solver_status: _SolverStatus
    geometry: list[SketchGeometry]
    constraints: list[SketchConstraint]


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
        "construction": sketch.getConstruction(index),
        "start": _xy(getattr(curve, "StartPoint", None)),
        "through": _xy(through),
        "end": _xy(getattr(curve, "EndPoint", None)),
        "center": _xy(getattr(curve, "Center", None)),
        "radius_mm": getattr(curve, "Radius", None),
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
        "constraint_count": constraint_count,
        "degrees_of_freedom": freedom if freedom >= 0 else None,
        "solver_status": status,
        "geometry": [
            _geometry_info(sketch, index, curve)
            for index, curve in enumerate(sketch.Geometry[:_PREVIEW])
        ],
        "constraints": [
            _constraint_info(sketch, index, constraint)
            for index, constraint in enumerate(sketch.Constraints[:_PREVIEW])
        ],
    }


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


def _editing_transaction(
    document: App.Document, label: str
) -> AbstractContextManager[None]:
    if not document.UndoMode:
        raise CommandError(
            "undo_disabled",
            "Enable Undo in FreeCAD to apply sketch edits that can be rolled back.",
        )
    return transaction(document, label)


def create_sketch(request: requests.CreateSketch) -> SketchState:
    document = require_document(request.document_id)
    body = require_body(document, request.body_id)
    with _editing_transaction(document, "Cadela: Create sketch"):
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
        return Part.Arc(*points)
    except (RuntimeError, ValueError, Part.OCCError) as error:
        raise CommandError(
            "invalid_geometry", f"FreeCAD could not construct the {spec.kind}: {error}"
        ) from error


def add_sketch_geometry(request: requests.AddSketchGeometry) -> GeometryAddition:
    document = require_document(request.document_id)
    sketch = _require_sketch(document, request.sketch_id)
    geometries = [_native_geometry(spec) for spec in request.geometry]
    with _editing_transaction(document, "Cadela: Add sketch geometry"):
        indices = list(sketch.addGeometry(geometries, False))
        for index, spec in zip(indices, request.geometry, strict=True):
            if spec.construction:
                sketch.setConstruction(index, True)
        _recompute_edit(document, sketch)
        return {"geometry_indices": indices, "sketch": _state(document, sketch)}


def _native_constraint(
    geometry: list[Part.Geometry], spec: requests.ConstraintSpec
) -> Sketcher.Constraint:
    import Sketcher

    point_constraint = spec.kind in (
        "coincident",
        "tangent",
        "distance_x",
        "distance_y",
    )
    geometries = spec.indices[::2] if point_constraint else spec.indices
    if any(index >= len(geometry) for index in geometries):
        raise CommandError(
            "geometry_not_found",
            "The constraint refers to a geometry index outside the sketch.",
        )
    if point_constraint:
        for index, position in zip(geometries, spec.indices[1::2], strict=True):
            attribute = {1: "StartPoint", 2: "EndPoint", 3: "Center"}[position]
            if index >= 0 and not hasattr(geometry[index], attribute):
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
    constraints = [_native_constraint(geometry, spec) for spec in request.constraints]
    with _editing_transaction(document, "Cadela: Add sketch constraints"):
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
    with _editing_transaction(document, f"Cadela: Set {request.name}"):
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
    face = require_subelement(support, reference.face)
    if not isinstance(face.Surface, Part.Plane):
        raise CommandError("invalid_support", "Sketch support must be a planar face.")
    return _attached_sketch(body, support, reference.face)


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
    with _editing_transaction(document, f"Cadela: Remove sketch {label}"):
        indices = sorted(request.indices, reverse=True)
        for index in indices:
            if geometry:
                sketch.delGeometry(index)
            else:
                sketch.delConstraint(index)
        _recompute_edit(document, sketch)
        return {"removed_indices": sorted(indices), "sketch": _state(document, sketch)}
