from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from .advanced_design import _faces, _references
from .arguments import (
    CommandError,
    element_name,
    index,
    label,
    number,
    parameters,
    request_parser,
    tagged_kind,
    vector,
)
from .mechanical import Support, _support
from .part import _ids


@dataclass(frozen=True)
class BodyTarget:
    document_id: str
    body_id: str


@dataclass(frozen=True)
class SetBodyTip(BodyTarget):
    feature_id: str


@dataclass(frozen=True)
class SetFeatureSuppressed(BodyTarget):
    feature_id: str
    suppressed: bool


@dataclass(frozen=True)
class ReorderBodyFeature(BodyTarget):
    feature_id: str
    after_id: str | None = None


@dataclass(frozen=True)
class CreateBodyDatum(BodyTarget):
    kind: Literal["point", "coordinate_system"]
    position_mm: tuple[float, float, float] | None = None
    rotation_deg: tuple[float, float, float] | None = None
    label: str | None = None
    support: Support | None = None


@dataclass(frozen=True)
class MoveBodyFeature(BodyTarget):
    feature_id: str
    target_body_id: str


@dataclass(frozen=True)
class CloneBody:
    document_id: str
    source_id: str
    label: str | None = None


@dataclass(frozen=True)
class BodyBoolean(BodyTarget):
    tool_body_ids: tuple[str, ...]
    operation: Literal["fuse", "cut", "common"]


@dataclass(frozen=True)
class Primitive:
    type_name: str
    properties: dict[str, float | int]


@dataclass(frozen=True)
class CreateBodyPrimitive(BodyTarget):
    mode: Literal["additive", "subtractive", "common"]
    primitive: Primitive
    position_mm: tuple[float, float, float] | None = None
    rotation_deg: tuple[float, float, float] | None = None
    label: str | None = None


@dataclass(frozen=True)
class DefeatureBody(BodyTarget):
    base_id: str
    faces: tuple[str, ...]


@dataclass(frozen=True)
class ProfilePlane:
    kind: Literal["profile_plane"]


@dataclass(frozen=True)
class StartOffsetMm:
    kind: Literal["start_offset_mm"]
    offset_mm: float


@dataclass(frozen=True)
class StartOffsetDeg:
    kind: Literal["start_offset_deg"]
    offset_deg: float


@dataclass(frozen=True)
class StartReference:
    kind: Literal["start_reference"]
    support: Support


@dataclass(frozen=True)
class FeatureToggle:
    kind: Literal["common", "cosmetic_thread"]
    enabled: bool


@dataclass(frozen=True)
class HoleThread:
    kind: Literal["hole_thread"]
    standard: str
    size: str
    representation: Literal["cosmetic", "modeled", "drill_only"]
    depth_mm: float | None = None
    thread_class: str | None = None
    fit: Literal["fine", "medium", "coarse"] | None = None
    tapped: bool = False
    left_handed: bool = False


@dataclass(frozen=True)
class HoleDrill:
    kind: Literal["hole_drill"]
    point_angle_deg: float | None = None
    include_tip_in_depth: bool = False
    taper_angle_deg: float | None = None


@dataclass(frozen=True)
class Chamfer:
    kind: Literal["chamfer"]
    size_mm: float
    second_size_mm: float | None = None
    angle_deg: float | None = None
    reversed: bool = False


@dataclass(frozen=True)
class PatternSuppression:
    kind: Literal["pattern_suppression"]
    indices: tuple[int, ...] = ()
    grid_positions: tuple[tuple[int, int], ...] = ()


@dataclass(frozen=True)
class PatternSpacing:
    kind: Literal["pattern_spacing"]
    gaps: tuple[float, ...]
    second_direction: bool = False
    axis: Literal["x", "y", "z"] | None = None


@dataclass(frozen=True)
class PathSpacing:
    kind: Literal["path_spacing"]
    spacing_mm: float
    count: int | None = None
    start_offset_mm: float = 0
    end_offset_mm: float = 0


@dataclass(frozen=True)
class DatumAttachment:
    kind: Literal["datum_attachment"]
    mode: str
    supports: tuple[Support, ...]
    position_mm: tuple[float, float, float] | None = None
    rotation_deg: tuple[float, float, float] | None = None
    reversed: bool = False


FeatureOption = (
    ProfilePlane
    | StartOffsetMm
    | StartOffsetDeg
    | StartReference
    | FeatureToggle
    | HoleThread
    | HoleDrill
    | Chamfer
    | PatternSuppression
    | PatternSpacing
    | PathSpacing
    | DatumAttachment
)


@dataclass(frozen=True)
class SetBodyFeatureOption(BodyTarget):
    feature_id: str
    option: FeatureOption


def feature_option(value: object) -> FeatureOption:
    return _OPTION_PARSERS[tagged_kind(value, tuple(_OPTION_PARSERS))](value)


@dataclass(frozen=True)
class PointPattern:
    kind: Literal["points"]
    reference_id: str
    vertices: tuple[str, ...]


@dataclass(frozen=True)
class PathPattern:
    kind: Literal["path"]
    reference_id: str
    count: int
    edge: str | None = None
    align: bool = False
    reverse: bool = False


@dataclass(frozen=True)
class CircularPattern:
    kind: Literal["circular"]
    axis: Literal["x", "y", "z"]
    circles: int
    radial_distance_mm: float
    tangential_distance_mm: float
    start_at_shape: bool = False


BodyPattern = PointPattern | PathPattern | CircularPattern


@dataclass(frozen=True)
class CreateBodyPattern(BodyTarget):
    feature_id: str
    pattern: BodyPattern


_PATTERN_PARSERS: dict[str, Callable[[object], BodyPattern]] = {
    "points": request_parser(
        PointPattern,
        vertices=lambda value: tuple(
            element_name(vertex, allow_vertex=True)
            for vertex in _references(value, 2, 100)
        ),
    ),
    "path": request_parser(PathPattern, edge=element_name),
    "circular": request_parser(CircularPattern),
}


def body_pattern(value: object) -> BodyPattern:
    return _PATTERN_PARSERS[tagged_kind(value, tuple(_PATTERN_PARSERS))](value)


_PRIMITIVE_FIELDS = {
    "box": {"length_mm": "Length", "width_mm": "Width", "height_mm": "Height"},
    "cylinder": {"radius_mm": "Radius", "height_mm": "Height"},
    "cone": {"radius_1_mm": "Radius1", "radius_2_mm": "Radius2", "height_mm": "Height"},
    "sphere": {"radius_mm": "Radius"},
    "ellipsoid": {
        "radius_1_mm": "Radius1",
        "radius_2_mm": "Radius2",
        "radius_3_mm": "Radius3",
    },
    "torus": {"major_radius_mm": "Radius1", "minor_radius_mm": "Radius2"},
    "prism": {"sides": "Polygon", "radius_mm": "Circumradius", "height_mm": "Height"},
    "wedge": {
        "top_x_min_mm": "X2min",
        "top_x_max_mm": "X2max",
        "top_z_min_mm": "Z2min",
        "top_z_max_mm": "Z2max",
    },
}


def primitive(value: object) -> Primitive:
    kind = tagged_kind(value, tuple(_PRIMITIVE_FIELDS))
    fields = _PRIMITIVE_FIELDS[kind]
    bounds = ("min_mm", "max_mm") if kind == "wedge" else ()
    args = parameters(value, "kind", *fields, *bounds)
    properties = {
        native: index(args[name], name) if name == "sides" else number(args[name], name)
        for name, native in fields.items()
    }
    for bound in bounds:
        for axis, coordinate in zip("XYZ", vector(args[bound]), strict=True):
            properties[f"{axis}{bound[:3]}"] = coordinate
    return Primitive(kind.capitalize(), properties)


def rotation(value: object) -> tuple[float, float, float]:
    args = parameters(value, "yaw", "pitch", "roll")
    return (
        number(args["yaw"], "yaw"),
        number(args["pitch"], "pitch"),
        number(args["roll"], "roll"),
    )


def option_list(value: object, maximum: int) -> list[object]:
    if not isinstance(value, list) or len(value) > maximum:
        raise CommandError(
            "invalid_arguments", f"Use an array of at most {maximum} entries."
        )
    return value


def _grid_positions(value: object) -> tuple[tuple[int, int], ...]:
    def pair(item: object) -> tuple[int, int]:
        if not isinstance(item, list) or len(item) != 2:
            raise CommandError(
                "invalid_arguments", "Each grid position needs two indices."
            )
        return index(item[0], "row"), index(item[1], "column")

    return tuple(pair(item) for item in option_list(value, 100))


_OPTION_PARSERS: dict[str, Callable[[object], FeatureOption]] = {
    "profile_plane": request_parser(ProfilePlane),
    "start_offset_mm": request_parser(StartOffsetMm),
    "start_offset_deg": request_parser(StartOffsetDeg),
    "start_reference": request_parser(StartReference, support=_support),
    "common": request_parser(FeatureToggle),
    "cosmetic_thread": request_parser(FeatureToggle),
    "hole_thread": request_parser(HoleThread),
    "hole_drill": request_parser(HoleDrill),
    "chamfer": request_parser(Chamfer),
    "pattern_suppression": request_parser(
        PatternSuppression,
        indices=lambda value: tuple(
            index(item, "index") for item in option_list(value, 100)
        ),
        grid_positions=_grid_positions,
    ),
    "pattern_spacing": request_parser(
        PatternSpacing,
        gaps=lambda value: tuple(
            number(item, "gap") for item in option_list(value, 100)
        ),
    ),
    "path_spacing": request_parser(PathSpacing),
    "datum_attachment": request_parser(
        DatumAttachment,
        supports=lambda value: tuple(_support(item) for item in option_list(value, 6)),
        position_mm=vector,
        rotation_deg=rotation,
    ),
}


Request = (
    SetBodyTip
    | SetFeatureSuppressed
    | ReorderBodyFeature
    | CreateBodyDatum
    | MoveBodyFeature
    | CloneBody
    | BodyBoolean
    | CreateBodyPrimitive
    | DefeatureBody
    | SetBodyFeatureOption
    | CreateBodyPattern
)
PARSERS: dict[str, Callable[[object], Request]] = {
    "set_body_tip": request_parser(SetBodyTip),
    "set_feature_suppressed": request_parser(SetFeatureSuppressed),
    "reorder_body_feature": request_parser(ReorderBodyFeature),
    "create_body_datum": request_parser(
        CreateBodyDatum,
        position_mm=vector,
        rotation_deg=rotation,
        label=label,
        support=_support,
    ),
    "move_body_feature": request_parser(MoveBodyFeature),
    "clone_body": request_parser(CloneBody, label=label),
    "body_boolean": request_parser(BodyBoolean, tool_body_ids=_ids),
    "defeature_body": request_parser(DefeatureBody, faces=_faces),
    "set_body_feature_option": request_parser(
        SetBodyFeatureOption, option=feature_option
    ),
    "create_body_pattern": request_parser(CreateBodyPattern, pattern=body_pattern),
    "create_body_primitive": request_parser(
        CreateBodyPrimitive,
        primitive=primitive,
        position_mm=vector,
        rotation_deg=rotation,
        label=label,
    ),
}
