from dataclasses import dataclass

from .arguments import CommandError, dimension, label, nonempty_string, parameters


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
