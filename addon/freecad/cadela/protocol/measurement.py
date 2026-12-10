from dataclasses import dataclass

from .arguments import (
    CommandError,
    dimension,
    element_name,
    nonempty_string,
    parameters,
)


@dataclass(frozen=True)
class MeasureObject:
    document_id: str
    object_id: str


def parse_measure_object(params: object) -> MeasureObject:
    args = parameters(params, "document_id", "object_id")
    return MeasureObject(
        nonempty_string(args["document_id"], "document_id"),
        nonempty_string(args["object_id"], "object_id"),
    )


@dataclass(frozen=True)
class MeasureSubelement(MeasureObject):
    subelement: str


def parse_measure_subelement(params: object) -> MeasureSubelement:
    args = parameters(params, "document_id", "object_id", "subelement")
    return MeasureSubelement(
        nonempty_string(args["document_id"], "document_id"),
        nonempty_string(args["object_id"], "object_id"),
        element_name(args["subelement"]),
    )


@dataclass(frozen=True)
class ListSubelements(MeasureObject):
    kind: str
    offset: int
    limit: int


@dataclass(frozen=True)
class ResolveSubelement(MeasureObject):
    kind: str
    signature: str


@dataclass(frozen=True)
class InspectShape(MeasureObject):
    density_kg_m3: float | None


def geometry_signature(value: object) -> str:
    if (
        not isinstance(value, str)
        or len(value) != 64
        or any(char not in "0123456789abcdef" for char in value)
    ):
        raise CommandError(
            "invalid_arguments", "Use a signature returned by list_subelements."
        )
    return value


def parse_resolve_subelement(params: object) -> ResolveSubelement:
    args = parameters(params, "document_id", "object_id", "kind", "signature")
    kind = nonempty_string(args["kind"], "kind")
    if kind not in ("face", "edge", "vertex"):
        raise CommandError("invalid_arguments", "kind must be face, edge, or vertex.")
    return ResolveSubelement(
        nonempty_string(args["document_id"], "document_id"),
        nonempty_string(args["object_id"], "object_id"),
        kind,
        geometry_signature(args["signature"]),
    )


def parse_inspect_shape(params: object) -> InspectShape:
    args = parameters(params, "document_id", "object_id", optional=("density_kg_m3",))
    density = args.get("density_kg_m3")
    return InspectShape(
        nonempty_string(args["document_id"], "document_id"),
        nonempty_string(args["object_id"], "object_id"),
        dimension(density, "density_kg_m3") if density is not None else None,
    )


def parse_list_subelements(params: object) -> ListSubelements:
    args = parameters(
        params, "document_id", "object_id", "kind", optional=("offset", "limit")
    )
    kind, offset, limit = args["kind"], args.get("offset", 0), args.get("limit", 30)
    if not isinstance(kind, str) or kind not in ("face", "edge", "vertex"):
        raise CommandError("invalid_arguments", "kind must be face, edge, or vertex.")
    if type(offset) is not int or not 0 <= offset < 2**32:
        raise CommandError("invalid_arguments", "offset must be a nonnegative integer.")
    if type(limit) is not int or not 1 <= limit <= 50:
        raise CommandError(
            "invalid_arguments", "limit must be an integer from 1 to 50."
        )
    return ListSubelements(
        nonempty_string(args["document_id"], "document_id"),
        nonempty_string(args["object_id"], "object_id"),
        kind,
        offset,
        limit,
    )
