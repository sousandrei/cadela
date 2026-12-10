import re
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from typing import Literal

from .arguments import (
    CommandError,
    boolean,
    dimension,
    element_name,
    index,
    label,
    nonempty_string,
    number,
    parameters,
    request_parser,
    tagged_kind,
    vector,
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
    reverse_length_mm: float | None = None
    supports: tuple[Support, ...] = ()
    offset_mm: float = 0
    limits: tuple["Extent", "Extent"] | None = None


@dataclass(frozen=True)
class ElementMode:
    kind: str
    index: int
    enabled: bool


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


def _recess(value: object) -> Recess:
    kind = tagged_kind(value, ("counterbore", "countersink"))
    dimension_name = "depth_mm" if kind == "counterbore" else "angle_deg"
    args = parameters(value, "kind", "diameter_mm", dimension_name)
    depth_or_angle = dimension(args[dimension_name], dimension_name)
    if kind == "countersink" and depth_or_angle >= 180:
        raise CommandError(
            "invalid_arguments", "Countersink angle must be less than 180 degrees."
        )
    return Recess(kind, dimension(args["diameter_mm"], "diameter_mm"), depth_or_angle)


def _extent(value: object, *, limit_only: bool = False) -> Extent:
    limits = (
        "length",
        "up_to_face",
        "up_to_shape",
        "up_to_first",
        "up_to_last",
        "through_all",
    )
    kind = tagged_kind(
        value,
        limits if limit_only else (*limits, "symmetric", "two_sided", "two_limits"),
    )
    if kind == "up_to_face":
        args = parameters(value, "kind", "support", optional=("offset_mm",))
        return Extent(
            kind,
            support=_support(args["support"]),
            offset_mm=number(args.get("offset_mm", 0), "offset_mm"),
        )
    if kind == "up_to_shape":
        args = parameters(value, "kind", "supports", optional=("offset_mm",))
        supports = args["supports"]
        if not isinstance(supports, list) or not 1 <= len(supports) <= 16:
            raise CommandError("invalid_arguments", "Choose 1 to 16 limiting shapes.")
        return Extent(
            kind,
            supports=tuple(_support(support) for support in supports),
            offset_mm=number(args.get("offset_mm", 0), "offset_mm"),
        )
    if kind in ("up_to_first", "up_to_last", "through_all"):
        parameters(value, "kind")
        return Extent(kind)
    if kind == "two_sided":
        args = parameters(value, "kind", "length_mm", "reverse_length_mm")
        return Extent(
            kind,
            length_mm=dimension(args["length_mm"], "length_mm"),
            reverse_length_mm=dimension(args["reverse_length_mm"], "reverse_length_mm"),
        )
    if kind == "two_limits":
        args = parameters(value, "kind", "forward", "reverse")
        return Extent(
            kind,
            limits=(
                _extent(args["forward"], limit_only=True),
                _extent(args["reverse"], limit_only=True),
            ),
        )
    args = parameters(value, "kind", "length_mm")
    return Extent(kind, length_mm=dimension(args["length_mm"], "length_mm"))


def _element_mode(value: object) -> ElementMode:
    kind = tagged_kind(value, ("construction", "driving"))
    field = "geometry_index" if kind == "construction" else "constraint_index"
    args = parameters(value, "kind", field, "enabled")
    return ElementMode(
        kind, index(args[field], field), boolean(args["enabled"], "enabled")
    )


@dataclass(frozen=True)
class CreateDatumPlane:
    document_id: str
    body_id: str
    plane: Literal["xy", "xz", "yz"] | None = None
    support: Support | None = None
    offset_mm: float = 0
    label: str | None = None


@dataclass(frozen=True)
class CreateDatumAxis:
    document_id: str
    body_id: str
    axis: Literal["x", "y", "z"]
    offset_mm: tuple[float, float, float] | None = None
    label: str | None = None


@dataclass(frozen=True)
class AttachSketch:
    document_id: str
    sketch_id: str
    support: Support
    offset_mm: float = 0


@dataclass(frozen=True)
class CreateShapeBinder:
    document_id: str
    body_id: str
    support: Support
    kind: Literal["shape", "subshape"]


@dataclass(frozen=True)
class CreateHole:
    document_id: str
    body_id: str
    sketch_id: str
    diameter_mm: float
    depth_mm: float | None = None
    recess: Recess | None = None
    reversed: bool = False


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
    plane: Literal["xy", "xz", "yz"] | None = None
    datum_id: str | None = None


@dataclass(frozen=True)
class SetNamedParameter:
    document_id: str
    alias: str
    value: float
    unit: Literal["mm", "deg", "unitless"]


@dataclass(frozen=True)
class BindParameter:
    document_id: str
    object_id: str
    property_name: str
    alias: str
    sheet_id: str | None = None


@dataclass(frozen=True)
class MoveSketchPoint:
    document_id: str
    sketch_id: str
    geometry_index: int
    point: Literal["start", "end", "center"]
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


PARSERS: dict[str, Callable[[object], Request]] = {
    "create_datum_plane": request_parser(
        CreateDatumPlane, support=_support, label=label
    ),
    "create_datum_axis": request_parser(CreateDatumAxis, offset_mm=vector, label=label),
    "attach_sketch": request_parser(AttachSketch, support=_support),
    "create_shape_binder": request_parser(CreateShapeBinder, support=_support),
    "create_hole": request_parser(
        CreateHole,
        diameter_mm=partial(dimension, name="diameter_mm"),
        depth_mm=partial(dimension, name="depth_mm"),
        recess=_recess,
    ),
    "set_profile_extent": request_parser(SetProfileExtent, extent=_extent),
    "mirror_feature": request_parser(MirrorFeature),
    "set_named_parameter": request_parser(SetNamedParameter, alias=_identifier),
    "bind_parameter": request_parser(
        BindParameter,
        property_name=partial(_identifier, expression_target=True),
        alias=_identifier,
    ),
    "move_sketch_point": request_parser(MoveSketchPoint),
    "set_sketch_element_mode": request_parser(SetSketchElementMode, mode=_element_mode),
}
