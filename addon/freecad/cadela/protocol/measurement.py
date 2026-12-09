from dataclasses import dataclass

from .arguments import nonempty_string, parameters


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
