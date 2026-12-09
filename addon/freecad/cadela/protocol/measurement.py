from dataclasses import dataclass

from .arguments import element_name, nonempty_string, parameters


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
