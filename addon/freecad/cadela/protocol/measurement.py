from dataclasses import dataclass

from .arguments import CommandError, element_name, nonempty_string, parameters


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


def parse_list_subelements(params: object) -> ListSubelements:
    args = parameters(
        params, "document_id", "object_id", "kind", optional=("offset", "limit")
    )
    kind, offset, limit = args["kind"], args.get("offset", 0), args.get("limit", 30)
    if not isinstance(kind, str) or kind not in ("face", "edge"):
        raise CommandError("invalid_arguments", "kind must be face or edge.")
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
