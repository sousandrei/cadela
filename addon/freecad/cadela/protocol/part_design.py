from dataclasses import dataclass

from .arguments import (
    CommandError,
    boolean,
    dimension,
    element_name,
    label,
    nonempty_string,
    parameters,
)


@dataclass(frozen=True)
class CreateBody:
    document_id: str
    label: str | None
    allow_compound: bool = False


@dataclass(frozen=True)
class CreatePad:
    document_id: str
    body_id: str
    sketch_id: str
    thickness_mm: float


@dataclass(frozen=True)
class PocketThroughAll:
    document_id: str
    body_id: str
    sketch_id: str
    reversed: bool = True


def parse_create_body(params: object) -> CreateBody:
    args = parameters(params, "document_id", optional=("label", "allow_compound"))
    body_label = args.get("label")
    return CreateBody(
        nonempty_string(args["document_id"], "document_id"),
        label(body_label) if body_label is not None else None,
        boolean(args.get("allow_compound", False), "allow_compound"),
    )


def parse_create_pad(params: object) -> CreatePad:
    args = parameters(params, "document_id", "body_id", "sketch_id", "thickness_mm")
    return CreatePad(
        nonempty_string(args["document_id"], "document_id"),
        nonempty_string(args["body_id"], "body_id"),
        nonempty_string(args["sketch_id"], "sketch_id"),
        dimension(args["thickness_mm"], "thickness_mm"),
    )


def parse_pocket_through_all(params: object) -> PocketThroughAll:
    args = parameters(
        params,
        "document_id",
        "body_id",
        "sketch_id",
        optional=("reversed",),
    )
    reversed_direction = args.get("reversed", True)
    if not isinstance(reversed_direction, bool):
        raise CommandError("invalid_arguments", "reversed must be a Boolean.")
    return PocketThroughAll(
        nonempty_string(args["document_id"], "document_id"),
        nonempty_string(args["body_id"], "body_id"),
        nonempty_string(args["sketch_id"], "sketch_id"),
        reversed_direction,
    )


@dataclass(frozen=True)
class InspectBody:
    document_id: str
    body_id: str
    offset: int
    limit: int


@dataclass(frozen=True)
class PocketSketch:
    document_id: str
    body_id: str
    sketch_id: str
    depth_mm: float
    reversed: bool


@dataclass(frozen=True)
class LinearPattern:
    document_id: str
    body_id: str
    feature_id: str
    axis: str
    spacing_mm: float
    occurrences: int
    reversed: bool


@dataclass(frozen=True)
class RotateProfile:
    document_id: str
    body_id: str
    sketch_id: str
    axis: str
    angle_deg: float
    reversed: bool


class RevolveSketch(RotateProfile):
    pass


class GrooveSketch(RotateProfile):
    pass


@dataclass(frozen=True)
class HelicalProfile:
    document_id: str
    body_id: str
    sketch_id: str
    axis: str
    pitch_mm: float
    height_mm: float
    left_handed: bool
    reversed: bool


class AdditiveHelix(HelicalProfile):
    pass


class SubtractiveHelix(HelicalProfile):
    pass


@dataclass(frozen=True)
class PolarPattern:
    document_id: str
    body_id: str
    feature_id: str
    axis: str
    angle_deg: float
    occurrences: int
    reversed: bool


@dataclass(frozen=True)
class EdgeDressup:
    document_id: str
    body_id: str
    base_id: str
    edges: tuple[str, ...]


@dataclass(frozen=True)
class ChamferEdges(EdgeDressup):
    size_mm: float


@dataclass(frozen=True)
class FilletEdges(EdgeDressup):
    radius_mm: float


def _body_target(args: dict[str, object]) -> tuple[str, str]:
    return nonempty_string(args["document_id"], "document_id"), nonempty_string(
        args["body_id"], "body_id"
    )


def _boolean(args: dict[str, object], name: str) -> bool:
    value = args.get(name, False)
    if not isinstance(value, bool):
        raise CommandError("invalid_arguments", f"{name} must be a Boolean.")
    return value


def _axis(args: dict[str, object]) -> str:
    value = args["axis"]
    if not isinstance(value, str) or value not in ("x", "y", "z"):
        raise CommandError("invalid_arguments", "axis must be x, y, or z.")
    return value


def _angle(args: dict[str, object]) -> float:
    value = dimension(args["angle_deg"], "angle_deg")
    if value > 360:
        raise CommandError(
            "invalid_arguments", "angle_deg must be at most 360 degrees."
        )
    return value


def _occurrences(args: dict[str, object]) -> int:
    value = args["occurrences"]
    if type(value) is not int or not 2 <= value <= 100:
        raise CommandError(
            "invalid_arguments", "occurrences must be an integer from 2 to 100."
        )
    return value


def parse_rotation(params: object, *, target: type[RotateProfile]) -> RotateProfile:
    args = parameters(
        params,
        "document_id",
        "body_id",
        "sketch_id",
        "axis",
        "angle_deg",
        optional=("reversed",),
    )
    return target(
        *_body_target(args),
        nonempty_string(args["sketch_id"], "sketch_id"),
        _axis(args),
        _angle(args),
        _boolean(args, "reversed"),
    )


def parse_helix(params: object, *, target: type[HelicalProfile]) -> HelicalProfile:
    args = parameters(
        params,
        "document_id",
        "body_id",
        "sketch_id",
        "axis",
        "pitch_mm",
        "height_mm",
        optional=("left_handed", "reversed"),
    )
    return target(
        *_body_target(args),
        nonempty_string(args["sketch_id"], "sketch_id"),
        _axis(args),
        dimension(args["pitch_mm"], "pitch_mm"),
        dimension(args["height_mm"], "height_mm"),
        _boolean(args, "left_handed"),
        _boolean(args, "reversed"),
    )


def parse_polar_pattern(params: object) -> PolarPattern:
    args = parameters(
        params,
        "document_id",
        "body_id",
        "feature_id",
        "axis",
        "angle_deg",
        "occurrences",
        optional=("reversed",),
    )
    return PolarPattern(
        *_body_target(args),
        nonempty_string(args["feature_id"], "feature_id"),
        _axis(args),
        _angle(args),
        _occurrences(args),
        _boolean(args, "reversed"),
    )


def parse_inspect_body(params: object) -> InspectBody:
    args = parameters(params, "document_id", "body_id", optional=("offset", "limit"))
    offset, limit = args.get("offset", 0), args.get("limit", 30)
    if type(offset) is not int or not 0 <= offset < 2**32:
        raise CommandError("invalid_arguments", "offset must be a nonnegative integer.")
    if type(limit) is not int or not 1 <= limit <= 50:
        raise CommandError(
            "invalid_arguments", "limit must be an integer from 1 to 50."
        )
    return InspectBody(*_body_target(args), offset, limit)


def parse_pocket_sketch(params: object) -> PocketSketch:
    args = parameters(
        params,
        "document_id",
        "body_id",
        "sketch_id",
        "depth_mm",
        optional=("reversed",),
    )
    return PocketSketch(
        *_body_target(args),
        nonempty_string(args["sketch_id"], "sketch_id"),
        dimension(args["depth_mm"], "depth_mm"),
        _boolean(args, "reversed"),
    )


def parse_linear_pattern(params: object) -> LinearPattern:
    args = parameters(
        params,
        "document_id",
        "body_id",
        "feature_id",
        "axis",
        "spacing_mm",
        "occurrences",
        optional=("reversed",),
    )
    return LinearPattern(
        *_body_target(args),
        nonempty_string(args["feature_id"], "feature_id"),
        _axis(args),
        dimension(args["spacing_mm"], "spacing_mm"),
        _occurrences(args),
        _boolean(args, "reversed"),
    )


def _edge_target(args: dict[str, object]) -> tuple[str, str, str, tuple[str, ...]]:
    raw = args["edges"]
    if not isinstance(raw, list) or not 1 <= len(raw) <= 16:
        raise CommandError("invalid_arguments", "Supply 1 to 16 edge names.")
    edges = tuple(dict.fromkeys(element_name(item) for item in raw))
    if any(not edge.startswith("Edge") for edge in edges):
        raise CommandError(
            "invalid_arguments", "Use numbered edge names such as Edge5."
        )
    return (*_body_target(args), nonempty_string(args["base_id"], "base_id"), edges)


def parse_chamfer_edges(params: object) -> ChamferEdges:
    args = parameters(params, "document_id", "body_id", "base_id", "edges", "size_mm")
    return ChamferEdges(*_edge_target(args), dimension(args["size_mm"], "size_mm"))


def parse_fillet_edges(params: object) -> FilletEdges:
    args = parameters(params, "document_id", "body_id", "base_id", "edges", "radius_mm")
    return FilletEdges(*_edge_target(args), dimension(args["radius_mm"], "radius_mm"))
