from dataclasses import dataclass

from .arguments import (
    CommandError,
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
    args = parameters(params, "document_id", optional=("label",))
    body_label = args.get("label")
    return CreateBody(
        nonempty_string(args["document_id"], "document_id"),
        label(body_label) if body_label is not None else None,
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


def _reversed(args: dict[str, object]) -> bool:
    value = args.get("reversed", False)
    if not isinstance(value, bool):
        raise CommandError("invalid_arguments", "reversed must be a Boolean.")
    return value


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
        _reversed(args),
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
    axis, occurrences = args["axis"], args["occurrences"]
    if not isinstance(axis, str) or axis not in ("x", "y", "z"):
        raise CommandError("invalid_arguments", "axis must be x, y, or z.")
    if type(occurrences) is not int or not 2 <= occurrences <= 100:
        raise CommandError(
            "invalid_arguments", "occurrences must be an integer from 2 to 100."
        )
    return LinearPattern(
        *_body_target(args),
        nonempty_string(args["feature_id"], "feature_id"),
        axis,
        dimension(args["spacing_mm"], "spacing_mm"),
        occurrences,
        _reversed(args),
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
