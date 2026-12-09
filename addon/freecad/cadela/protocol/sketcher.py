from dataclasses import dataclass
from itertools import pairwise
from re import fullmatch
from typing import Literal, cast

from .arguments import (
    CommandError,
    dimension,
    element_name,
    finite_number,
    label,
    nonempty_string,
    parameters,
    request_parser,
)
from .measurement import geometry_signature


def _coordinate(value: object, name: str) -> float:
    return finite_number(value, f"{name} must be a finite coordinate in millimeters.")


@dataclass(frozen=True)
class CreateRectangleSketch:
    document_id: str
    body_id: str
    width_mm: float
    height_mm: float


@dataclass(frozen=True)
class CreateCircleSketch:
    document_id: str
    body_id: str
    center_x_mm: float
    center_y_mm: float
    diameter_mm: float


def parse_create_rectangle_sketch(params: object) -> CreateRectangleSketch:
    args = parameters(params, "document_id", "body_id", "width_mm", "height_mm")
    return CreateRectangleSketch(
        nonempty_string(args["document_id"], "document_id"),
        nonempty_string(args["body_id"], "body_id"),
        dimension(args["width_mm"], "width_mm"),
        dimension(args["height_mm"], "height_mm"),
    )


def parse_create_circle_sketch(params: object) -> CreateCircleSketch:
    args = parameters(
        params,
        "document_id",
        "body_id",
        "center_x_mm",
        "center_y_mm",
        "diameter_mm",
    )
    return CreateCircleSketch(
        nonempty_string(args["document_id"], "document_id"),
        nonempty_string(args["body_id"], "body_id"),
        _coordinate(args["center_x_mm"], "center_x_mm"),
        _coordinate(args["center_y_mm"], "center_y_mm"),
        dimension(args["diameter_mm"], "diameter_mm"),
    )


Plane = Literal["xy", "xz", "yz"]
Point2 = tuple[float, float]
Unit = Literal["mm", "deg"]


@dataclass(frozen=True)
class FaceSupport:
    object_id: str
    face: str
    signature: str | None = None


@dataclass(frozen=True)
class CreateSketch:
    document_id: str
    body_id: str
    plane: Plane | None
    label: str | None
    support: FaceSupport | None


@dataclass(frozen=True)
class SketchTarget:
    document_id: str
    sketch_id: str


@dataclass(frozen=True)
class GeometrySpec:
    kind: str
    points: tuple[Point2, ...]
    radius_mm: float
    construction: bool
    minor_radius_mm: float = 0.0
    angle_deg: float = 0.0
    closed: bool = False


@dataclass(frozen=True)
class NameSketchConstraint(SketchTarget):
    constraint_index: int
    name: str


def _reference_name(value: object) -> str:
    if (
        not isinstance(value, str)
        or fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,63}", value) is None
    ):
        raise CommandError(
            "invalid_arguments", "Use an ASCII identifier as the constraint name."
        )
    return value


parse_name_constraint = request_parser(NameSketchConstraint, name=_reference_name)


@dataclass(frozen=True)
class AddSketchGeometry(SketchTarget):
    geometry: tuple[GeometrySpec, ...]


@dataclass(frozen=True)
class ConstraintSpec:
    kind: str
    indices: tuple[int, ...]
    name: str | None = None
    value: float | None = None


@dataclass(frozen=True)
class AddSketchConstraints(SketchTarget):
    constraints: tuple[ConstraintSpec, ...]


@dataclass(frozen=True)
class SetSketchConstraint(SketchTarget):
    name: str
    value: float
    unit: Unit


def parse_create_sketch(params: object) -> CreateSketch:
    args = parameters(
        params, "document_id", "body_id", optional=("plane", "support", "label")
    )
    plane = args.get("plane")
    support = args.get("support")
    if (plane is None) == (support is None):
        raise CommandError(
            "invalid_arguments", "Supply exactly one of plane or support."
        )
    if plane is not None and plane not in ("xy", "xz", "yz"):
        raise CommandError("invalid_arguments", "plane must be xy, xz, or yz.")
    attachment = None
    if support is not None:
        source = parameters(support, "object_id", "face", optional=("signature",))
        face = element_name(source["face"])
        if not face.startswith("Face"):
            raise CommandError(
                "invalid_arguments", "Sketch support must be a numbered face."
            )
        attachment = FaceSupport(
            nonempty_string(source["object_id"], "object_id"),
            face,
            geometry_signature(source["signature"]) if "signature" in source else None,
        )
    sketch_label = args.get("label")
    return CreateSketch(
        nonempty_string(args["document_id"], "document_id"),
        nonempty_string(args["body_id"], "body_id"),
        cast(Plane | None, plane),
        label(sketch_label) if sketch_label is not None else None,
        attachment,
    )


def parse_inspect_sketch(params: object) -> SketchTarget:
    args = parameters(params, "document_id", "sketch_id")
    return SketchTarget(*_target(args))


def _target(args: dict[str, object]) -> tuple[str, str]:
    return nonempty_string(args["document_id"], "document_id"), nonempty_string(
        args["sketch_id"], "sketch_id"
    )


def _batch(value: object, name: str) -> list[object]:
    if not isinstance(value, list) or not 1 <= len(value) <= 16:
        raise CommandError("invalid_arguments", f"Supply 1 to 16 {name} entries.")
    return value


def _point(value: object) -> Point2:
    args = parameters(value, "x", "y")
    return _coordinate(args["x"], "x"), _coordinate(args["y"], "y")


def _geometry(value: object) -> GeometrySpec:
    kind = nonempty_string(
        value.get("kind") if isinstance(value, dict) else None, "kind"
    )
    radius = minor = angle = 0.0
    closed = False
    if kind == "line":
        args = parameters(value, "kind", "start", "end", optional=("construction",))
        points = (_point(args["start"]), _point(args["end"]))
    elif kind == "circle":
        args = parameters(
            value, "kind", "center", "radius_mm", optional=("construction",)
        )
        points = (_point(args["center"]),)
        radius = dimension(args["radius_mm"], "radius_mm")
    elif kind == "arc":
        args = parameters(
            value, "kind", "start", "through", "end", optional=("construction",)
        )
        points = (_point(args["start"]), _point(args["through"]), _point(args["end"]))
    elif kind == "ellipse":
        args = parameters(
            value,
            "kind",
            "center",
            "major_radius_mm",
            "minor_radius_mm",
            optional=("angle_deg", "construction"),
        )
        points = (_point(args["center"]),)
        radius = dimension(args["major_radius_mm"], "major_radius_mm")
        minor = dimension(args["minor_radius_mm"], "minor_radius_mm")
        angle = finite_number(args.get("angle_deg", 0), "angle_deg must be finite.")
        if minor >= radius:
            raise CommandError(
                "invalid_arguments",
                "Ellipse major radius must exceed its minor radius.",
            )
    elif kind == "bspline":
        args = parameters(value, "kind", "points", optional=("closed", "construction"))
        raw = args["points"]
        if not isinstance(raw, list) or not 3 <= len(raw) <= 24:
            raise CommandError("invalid_arguments", "Supply 3 to 24 spline points.")
        points = tuple(_point(point) for point in raw)
        closed = args.get("closed", False)
        if not isinstance(closed, bool):
            raise CommandError("invalid_arguments", "closed must be a Boolean.")
    else:
        raise CommandError(
            "invalid_arguments", "Use line, circle, arc, ellipse, or bspline geometry."
        )
    construction = args.get("construction", False)
    repeated = (
        points[0] == points[-1] or any(a == b for a, b in pairwise(points))
        if kind == "bspline"
        else len(points) != len(set(points))
    )
    if not isinstance(construction, bool) or repeated:
        raise CommandError(
            "invalid_arguments",
            "Use distinct geometry points and a Boolean construction flag.",
        )
    return GeometrySpec(kind, points, radius, construction, minor, angle, closed)


def parse_add_sketch_geometry(params: object) -> AddSketchGeometry:
    args = parameters(params, "document_id", "sketch_id", "geometry")
    return AddSketchGeometry(
        *_target(args),
        tuple(_geometry(value) for value in _batch(args["geometry"], "geometry")),
    )


def _index(value: object) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value < 2**31:
        raise CommandError(
            "invalid_arguments", "Use a nonnegative zero-based geometry index."
        )
    return value


def _geometry_ref_index(value: object) -> int:
    if type(value) is int and -(2**31) <= value <= -3:
        return value
    return _index(value)


def _point_ref(value: object) -> tuple[int, int]:
    args = parameters(value, "point", optional=("geometry_index",))
    kind = args["point"]
    if kind == "origin" and "geometry_index" not in args:
        return -1, 1
    positions = {"start": 1, "end": 2, "center": 3}
    if isinstance(kind, str) and kind in positions:
        return _geometry_ref_index(args.get("geometry_index")), positions[kind]
    raise CommandError(
        "invalid_arguments", "Use a start, end, center, or origin point reference."
    )


def _constraint(value: object) -> ConstraintSpec:
    kind = nonempty_string(
        value.get("kind") if isinstance(value, dict) else None, "kind"
    )
    if kind == "point_on_object":
        args = parameters(value, "kind", "point", "object_index")
        return ConstraintSpec(
            kind,
            (*_point_ref(args["point"]), _geometry_ref_index(args["object_index"])),
        )
    if kind == "symmetric":
        args = parameters(value, "kind", "first", "second", "line_index")
        return ConstraintSpec(
            kind,
            (
                *_point_ref(args["first"]),
                *_point_ref(args["second"]),
                _geometry_ref_index(args["line_index"]),
            ),
        )
    if kind == "block":
        args = parameters(value, "kind", "geometry_index")
        return ConstraintSpec(kind, (_index(args["geometry_index"]),))
    if kind in ("coincident", "tangent", "distance_x", "distance_y"):
        if kind in ("distance_x", "distance_y"):
            args = parameters(value, "kind", "first", "second", "name", "value_mm")
            return ConstraintSpec(
                kind,
                (*_point_ref(args["first"]), *_point_ref(args["second"])),
                label(args["name"]),
                _coordinate(args["value_mm"], "value_mm"),
            )
        args = parameters(value, "kind", "first", "second")
        first, second = _point_ref(args["first"]), _point_ref(args["second"])
        if kind == "tangent" and (
            first[1] not in (1, 2)
            or second[1] not in (1, 2)
            or min(first[0], second[0]) < 0
        ):
            raise CommandError(
                "invalid_arguments",
                "Endpoint tangency requires two geometry endpoints.",
            )
        return ConstraintSpec(kind, (*first, *second))
    if kind in ("horizontal", "vertical"):
        args = parameters(value, "kind", "geometry_index")
        return ConstraintSpec(kind, (_index(args["geometry_index"]),))
    if kind in ("equal", "parallel", "perpendicular"):
        args = parameters(value, "kind", "first_index", "second_index")
        return ConstraintSpec(
            kind, (_index(args["first_index"]), _index(args["second_index"]))
        )
    if kind in ("length", "radius", "diameter"):
        args = parameters(value, "kind", "geometry_index", "name", "value_mm")
        return ConstraintSpec(
            kind,
            (_index(args["geometry_index"]),),
            label(args["name"]),
            dimension(args["value_mm"], "value_mm"),
        )
    if kind == "distance_to_line":
        args = parameters(value, "kind", "point", "line_index", "name", "value_mm")
        return ConstraintSpec(
            kind,
            (*_point_ref(args["point"]), _geometry_ref_index(args["line_index"])),
            label(args["name"]),
            dimension(args["value_mm"], "value_mm"),
        )
    if kind == "angle":
        args = parameters(value, "kind", "geometry_index", "name", "value_deg")
        return ConstraintSpec(
            kind,
            (_index(args["geometry_index"]),),
            label(args["name"]),
            finite_number(
                args["value_deg"], "value_deg must be a finite angle in degrees."
            ),
        )
    raise CommandError("invalid_arguments", f"Unsupported sketch constraint {kind!r}.")


def parse_add_sketch_constraints(params: object) -> AddSketchConstraints:
    args = parameters(params, "document_id", "sketch_id", "constraints")
    return AddSketchConstraints(
        *_target(args),
        tuple(
            _constraint(value) for value in _batch(args["constraints"], "constraints")
        ),
    )


def parse_set_sketch_constraint(params: object) -> SetSketchConstraint:
    args = parameters(params, "document_id", "sketch_id", "name", "value", "unit")
    unit = args["unit"]
    if unit not in ("mm", "deg"):
        raise CommandError("invalid_arguments", "unit must be mm or deg.")
    return SetSketchConstraint(
        *_target(args),
        nonempty_string(args["name"], "name"),
        finite_number(args["value"], "The constraint value must be finite."),
        cast(Unit, unit),
    )


@dataclass(frozen=True)
class RemoveSketchGeometry(SketchTarget):
    indices: tuple[int, ...]


@dataclass(frozen=True)
class RemoveSketchConstraints(SketchTarget):
    indices: tuple[int, ...]


def parse_remove_geometry(params: object) -> RemoveSketchGeometry:
    args = parameters(params, "document_id", "sketch_id", "indices")
    return RemoveSketchGeometry(
        *_target(args),
        tuple(
            dict.fromkeys(_index(i) for i in _batch(args["indices"], "geometry index"))
        ),
    )


def parse_remove_constraints(params: object) -> RemoveSketchConstraints:
    args = parameters(params, "document_id", "sketch_id", "indices")
    return RemoveSketchConstraints(
        *_target(args),
        tuple(
            dict.fromkeys(
                _index(i) for i in _batch(args["indices"], "constraint index")
            )
        ),
    )


@dataclass(frozen=True)
class ExternalProjection(SketchTarget):
    source_id: str
    subelement: str


def parse_external_projection(params: object) -> ExternalProjection:
    args = parameters(params, "document_id", "sketch_id", "source_id", "subelement")
    element = element_name(args["subelement"], allow_vertex=True)
    if element.startswith("Face"):
        raise CommandError(
            "invalid_arguments", "Choose a numbered edge or vertex to project."
        )
    return ExternalProjection(
        *_target(args), nonempty_string(args["source_id"], "source_id"), element
    )
