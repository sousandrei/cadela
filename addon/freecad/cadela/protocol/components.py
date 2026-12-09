from dataclasses import dataclass

from .arguments import CommandError, label, nonempty_string, parameters


@dataclass(frozen=True)
class CreateLinkedComponent:
    document_id: str
    source_document_id: str
    source_object_id: str
    label: str | None


@dataclass(frozen=True)
class InspectLinkedComponent:
    document_id: str
    object_id: str


@dataclass(frozen=True)
class MeasureClearance:
    document_id: str
    first_object_id: str
    second_object_id: str


def parse_create_linked_component(params: object) -> CreateLinkedComponent:
    args = parameters(
        params,
        "document_id",
        "source_object_id",
        optional=("source_document_id", "label"),
    )
    document_id = nonempty_string(args["document_id"], "document_id")
    source_document = args.get("source_document_id")
    component_label = args.get("label")
    return CreateLinkedComponent(
        document_id,
        nonempty_string(source_document, "source_document_id")
        if source_document is not None
        else document_id,
        nonempty_string(args["source_object_id"], "source_object_id"),
        label(component_label) if component_label is not None else None,
    )


def parse_inspect_linked_component(params: object) -> InspectLinkedComponent:
    args = parameters(params, "document_id", "object_id")
    return InspectLinkedComponent(
        nonempty_string(args["document_id"], "document_id"),
        nonempty_string(args["object_id"], "object_id"),
    )


def parse_measure_clearance(params: object) -> MeasureClearance:
    args = parameters(params, "document_id", "first_object_id", "second_object_id")
    first = nonempty_string(args["first_object_id"], "first_object_id")
    second = nonempty_string(args["second_object_id"], "second_object_id")
    if first == second:
        raise CommandError(
            "invalid_arguments", "Choose two different objects to measure clearance."
        )
    return MeasureClearance(
        nonempty_string(args["document_id"], "document_id"), first, second
    )
