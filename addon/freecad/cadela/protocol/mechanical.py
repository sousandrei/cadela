import re
from collections.abc import Callable
from dataclasses import dataclass

from .arguments import (
    CommandError,
    dimension,
    element_name,
    finite_number,
    label,
    nonempty_string,
    parameters,
)
from .measurement import geometry_signature


@dataclass(frozen=True)
class Support:
    object_id: str
    subelement: str | None
    signature: str | None


@dataclass(frozen=True)
class Recess:
    kind: str
    diameter_mm: float
    depth_or_angle: float


@dataclass(frozen=True)
class Extent:
    kind: str
    length_mm: float | None = None
    support: Support | None = None


@dataclass(frozen=True)
class ElementMode:
    kind: str
    index: int
    enabled: bool


def _number(value: object, name: str) -> float:
    return finite_number(value, f"{name} must be a finite number.")


def _choice(value: object, name: str, choices: tuple[str, ...]) -> str:
    matched = nonempty_string(value, name)
    if matched not in choices:
        raise CommandError(
            "invalid_arguments", f"{name} must be one of {', '.join(choices)}."
        )
    return matched


def _index(value: object, name: str) -> int:
    if type(value) is not int or not 0 <= value < 2**31:
        raise CommandError("invalid_arguments", f"{name} must be a nonnegative index.")
    return value


def _flag(value: object, name: str) -> bool:
    if not isinstance(value, bool):
        raise CommandError("invalid_arguments", f"{name} must be a Boolean.")
    return value


def _identifier(value: object, *, expression_target: bool = False) -> str:
    name = nonempty_string(value, "name")
    pattern = (
        r"(?:Constraints\.)?[A-Za-z_][A-Za-z0-9_]{0,63}"
        if expression_target
        else r"[A-Za-z_][A-Za-z0-9_]{0,63}"
    )
    if re.fullmatch(pattern, name) is None:
        raise CommandError(
            "invalid_arguments", "Use a simple parameter or property name."
        )
    return name


def _support(value: object) -> Support:
    args = parameters(value, "object_id", optional=("subelement", "signature"))
    sub = args.get("subelement")
    signature = geometry_signature(args["signature"]) if "signature" in args else None
    if signature is not None and (
        not isinstance(sub, str) or not sub.startswith(("Face", "Edge"))
    ):
        raise CommandError("invalid_arguments", "Signatures require a face or edge.")
    return Support(
        nonempty_string(args["object_id"], "object_id"),
        element_name(sub, allow_vertex=True) if sub is not None else None,
        signature,
    )


def _translation(value: object) -> tuple[float, float, float]:
    args = parameters(value, "x", "y", "z")
    return _number(args["x"], "x"), _number(args["y"], "y"), _number(args["z"], "z")


def _kind(value: object, choices: tuple[str, ...]) -> str:
    return _choice(
        value.get("kind") if isinstance(value, dict) else None, "kind", choices
    )


def _recess(value: object) -> Recess:
    kind = _kind(value, ("counterbore", "countersink"))
    dimension_name = "depth_mm" if kind == "counterbore" else "angle_deg"
    args = parameters(value, "kind", "diameter_mm", dimension_name)
    depth_or_angle = dimension(args[dimension_name], dimension_name)
    if kind == "countersink" and depth_or_angle >= 180:
        raise CommandError(
            "invalid_arguments", "Countersink angle must be less than 180 degrees."
        )
    return Recess(kind, dimension(args["diameter_mm"], "diameter_mm"), depth_or_angle)


def _extent(value: object) -> Extent:
    kind = _kind(value, ("length", "symmetric", "up_to_face"))
    if kind == "up_to_face":
        args = parameters(value, "kind", "support")
        return Extent(kind, support=_support(args["support"]))
    args = parameters(value, "kind", "length_mm")
    return Extent(kind, length_mm=dimension(args["length_mm"], "length_mm"))


def _element_mode(value: object) -> ElementMode:
    kind = _kind(value, ("construction", "driving"))
    index = "geometry_index" if kind == "construction" else "constraint_index"
    args = parameters(value, "kind", index, "enabled")
    return ElementMode(
        kind, _index(args[index], index), _flag(args["enabled"], "enabled")
    )


@dataclass(frozen=True)
class CreateDatumPlane:
    document_id: str
    body_id: str
    plane: str | None
    support: Support | None
    offset_mm: float
    label: str | None


@dataclass(frozen=True)
class CreateDatumAxis:
    document_id: str
    body_id: str
    axis: str
    offset_mm: tuple[float, float, float] | None
    label: str | None


@dataclass(frozen=True)
class AttachSketch:
    document_id: str
    sketch_id: str
    support: Support
    offset_mm: float


@dataclass(frozen=True)
class CreateShapeBinder:
    document_id: str
    body_id: str
    support: Support
    kind: str


@dataclass(frozen=True)
class CreateHole:
    document_id: str
    body_id: str
    sketch_id: str
    diameter_mm: float
    depth_mm: float | None
    recess: Recess | None
    reversed: bool


@dataclass(frozen=True)
class SetProfileExtent:
    document_id: str
    object_id: str
    extent: Extent


@dataclass(frozen=True)
class MirrorFeature:
    document_id: str
    body_id: str
    feature_id: str
    plane: str | None
    datum_id: str | None


@dataclass(frozen=True)
class SetNamedParameter:
    document_id: str
    alias: str
    value: float
    unit: str


@dataclass(frozen=True)
class BindParameter:
    document_id: str
    object_id: str
    property_name: str
    alias: str


@dataclass(frozen=True)
class MoveSketchPoint:
    document_id: str
    sketch_id: str
    geometry_index: int
    point: str
    x_mm: float
    y_mm: float


@dataclass(frozen=True)
class SetSketchElementMode:
    document_id: str
    sketch_id: str
    mode: ElementMode


Request = (
    CreateDatumPlane
    | CreateDatumAxis
    | AttachSketch
    | CreateShapeBinder
    | CreateHole
    | SetProfileExtent
    | MirrorFeature
    | SetNamedParameter
    | BindParameter
    | MoveSketchPoint
    | SetSketchElementMode
)


def parse_create_datum_plane(params: object) -> CreateDatumPlane:
    args = parameters(
        params,
        "document_id",
        "body_id",
        optional=("plane", "support", "offset_mm", "label"),
    )
    return CreateDatumPlane(
        nonempty_string(args["document_id"], "document_id"),
        nonempty_string(args["body_id"], "body_id"),
        _choice(args["plane"], "plane", ("xy", "xz", "yz"))
        if "plane" in args
        else None,
        _support(args["support"]) if "support" in args else None,
        _number(args.get("offset_mm", 0), "offset_mm"),
        label(args["label"]) if "label" in args else None,
    )


def parse_create_datum_axis(params: object) -> CreateDatumAxis:
    args = parameters(
        params, "document_id", "body_id", "axis", optional=("offset_mm", "label")
    )
    return CreateDatumAxis(
        nonempty_string(args["document_id"], "document_id"),
        nonempty_string(args["body_id"], "body_id"),
        _choice(args["axis"], "axis", ("x", "y", "z")),
        _translation(args["offset_mm"]) if "offset_mm" in args else None,
        label(args["label"]) if "label" in args else None,
    )


def parse_attach_sketch(params: object) -> AttachSketch:
    args = parameters(
        params, "document_id", "sketch_id", "support", optional=("offset_mm",)
    )
    return AttachSketch(
        nonempty_string(args["document_id"], "document_id"),
        nonempty_string(args["sketch_id"], "sketch_id"),
        _support(args["support"]),
        _number(args.get("offset_mm", 0), "offset_mm"),
    )


def parse_create_shape_binder(params: object) -> CreateShapeBinder:
    args = parameters(params, "document_id", "body_id", "support", "kind")
    return CreateShapeBinder(
        nonempty_string(args["document_id"], "document_id"),
        nonempty_string(args["body_id"], "body_id"),
        _support(args["support"]),
        _choice(args["kind"], "kind", ("shape", "subshape")),
    )


def parse_create_hole(params: object) -> CreateHole:
    args = parameters(
        params,
        "document_id",
        "body_id",
        "sketch_id",
        "diameter_mm",
        optional=("depth_mm", "recess", "reversed"),
    )
    return CreateHole(
        nonempty_string(args["document_id"], "document_id"),
        nonempty_string(args["body_id"], "body_id"),
        nonempty_string(args["sketch_id"], "sketch_id"),
        dimension(args["diameter_mm"], "diameter_mm"),
        dimension(args["depth_mm"], "depth_mm") if "depth_mm" in args else None,
        _recess(args["recess"]) if "recess" in args else None,
        _flag(args.get("reversed", False), "reversed"),
    )


def parse_set_profile_extent(params: object) -> SetProfileExtent:
    args = parameters(params, "document_id", "object_id", "extent")
    return SetProfileExtent(
        nonempty_string(args["document_id"], "document_id"),
        nonempty_string(args["object_id"], "object_id"),
        _extent(args["extent"]),
    )


def parse_mirror_feature(params: object) -> MirrorFeature:
    args = parameters(
        params, "document_id", "body_id", "feature_id", optional=("plane", "datum_id")
    )
    return MirrorFeature(
        nonempty_string(args["document_id"], "document_id"),
        nonempty_string(args["body_id"], "body_id"),
        nonempty_string(args["feature_id"], "feature_id"),
        _choice(args["plane"], "plane", ("xy", "xz", "yz"))
        if "plane" in args
        else None,
        nonempty_string(args["datum_id"], "datum_id") if "datum_id" in args else None,
    )


def parse_set_named_parameter(params: object) -> SetNamedParameter:
    args = parameters(params, "document_id", "alias", "value", "unit")
    return SetNamedParameter(
        nonempty_string(args["document_id"], "document_id"),
        _identifier(args["alias"]),
        _number(args["value"], "value"),
        _choice(args["unit"], "unit", ("mm", "deg", "unitless")),
    )


def parse_bind_parameter(params: object) -> BindParameter:
    args = parameters(params, "document_id", "object_id", "property_name", "alias")
    return BindParameter(
        nonempty_string(args["document_id"], "document_id"),
        nonempty_string(args["object_id"], "object_id"),
        _identifier(args["property_name"], expression_target=True),
        _identifier(args["alias"]),
    )


def parse_move_sketch_point(params: object) -> MoveSketchPoint:
    args = parameters(
        params, "document_id", "sketch_id", "geometry_index", "point", "x_mm", "y_mm"
    )
    return MoveSketchPoint(
        nonempty_string(args["document_id"], "document_id"),
        nonempty_string(args["sketch_id"], "sketch_id"),
        _index(args["geometry_index"], "geometry_index"),
        _choice(args["point"], "point", ("start", "end", "center")),
        _number(args["x_mm"], "x_mm"),
        _number(args["y_mm"], "y_mm"),
    )


def parse_set_sketch_element_mode(params: object) -> SetSketchElementMode:
    args = parameters(params, "document_id", "sketch_id", "mode")
    return SetSketchElementMode(
        nonempty_string(args["document_id"], "document_id"),
        nonempty_string(args["sketch_id"], "sketch_id"),
        _element_mode(args["mode"]),
    )


PARSERS: dict[str, Callable[[object], Request]] = {
    "create_datum_plane": parse_create_datum_plane,
    "create_datum_axis": parse_create_datum_axis,
    "attach_sketch": parse_attach_sketch,
    "create_shape_binder": parse_create_shape_binder,
    "create_hole": parse_create_hole,
    "set_profile_extent": parse_set_profile_extent,
    "mirror_feature": parse_mirror_feature,
    "set_named_parameter": parse_set_named_parameter,
    "bind_parameter": parse_bind_parameter,
    "move_sketch_point": parse_move_sketch_point,
    "set_sketch_element_mode": parse_set_sketch_element_mode,
}
