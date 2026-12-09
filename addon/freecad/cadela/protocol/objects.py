import math
from dataclasses import dataclass

from .arguments import (
    CommandError,
    dimension,
    finite_number,
    nonempty_string,
    parameters,
)

MAX_PROPERTY_NAMES = 24


DEFAULT_OBJECT_LIMIT = 50


MAX_OBJECT_LIMIT = 100


Scalar = bool | int | float | str


def _property_names(value: object) -> tuple[str, ...] | None:
    if value is None:
        return None
    if not isinstance(value, list) or len(value) > MAX_PROPERTY_NAMES:
        raise CommandError(
            "invalid_arguments",
            f"property_names must contain at most {MAX_PROPERTY_NAMES} names.",
        )
    return tuple(
        dict.fromkeys(nonempty_string(name, "property name") for name in value)
    )


@dataclass(frozen=True)
class CreateBox:
    document_id: str
    length_mm: float
    width_mm: float
    height_mm: float


@dataclass(frozen=True)
class InspectObject:
    document_id: str
    object_id: str
    property_names: tuple[str, ...] | None = None


@dataclass(frozen=True)
class ListObjects:
    document_id: str
    limit: int = DEFAULT_OBJECT_LIMIT
    cursor: str | None = None


class InspectDocumentDependencies(ListObjects):
    pass


@dataclass(frozen=True)
class SetProperty:
    document_id: str
    object_id: str
    property_name: str
    value: Scalar


def parse_create_box(params: object) -> CreateBox:
    args = parameters(params, "document_id", "length_mm", "width_mm", "height_mm")
    return CreateBox(
        nonempty_string(args["document_id"], "document_id"),
        dimension(args["length_mm"], "length_mm"),
        dimension(args["width_mm"], "width_mm"),
        dimension(args["height_mm"], "height_mm"),
    )


def parse_inspect_object(params: object) -> InspectObject:
    args = parameters(
        params,
        "document_id",
        "object_id",
        optional=("property_names",),
    )
    return InspectObject(
        nonempty_string(args["document_id"], "document_id"),
        nonempty_string(args["object_id"], "object_id"),
        _property_names(args.get("property_names")),
    )


def parse_list_objects(
    params: object, *, target: type[ListObjects] = ListObjects
) -> ListObjects:
    args = parameters(params, "document_id", optional=("limit", "cursor"))
    limit = args.get("limit", DEFAULT_OBJECT_LIMIT)
    if (
        not isinstance(limit, int)
        or isinstance(limit, bool)
        or not 1 <= limit <= MAX_OBJECT_LIMIT
    ):
        raise CommandError(
            "invalid_arguments",
            f"limit must be an integer from 1 to {MAX_OBJECT_LIMIT}.",
        )
    cursor = args.get("cursor")
    return target(
        nonempty_string(args["document_id"], "document_id"),
        limit,
        nonempty_string(cursor, "cursor") if cursor is not None else None,
    )


def parse_set_property(params: object) -> SetProperty:
    args = parameters(params, "document_id", "object_id", "property_name", "value")
    value = args["value"]
    if not isinstance(value, (bool, int, float, str)) or (
        isinstance(value, float) and not math.isfinite(value)
    ):
        raise CommandError(
            "invalid_arguments", "Expected a Boolean, string, or finite number."
        )
    return SetProperty(
        nonempty_string(args["document_id"], "document_id"),
        nonempty_string(args["object_id"], "object_id"),
        nonempty_string(args["property_name"], "property_name"),
        value,
    )


@dataclass(frozen=True)
class ObjectTarget:
    document_id: str
    object_id: str


@dataclass(frozen=True)
class SetObjectPlacement(ObjectTarget):
    translation_mm: tuple[float, float, float] | None
    rotation_deg: tuple[float, float, float] | None


@dataclass(frozen=True)
class SetObjectVisibility(ObjectTarget):
    visible: bool


def parse_object_target(params: object) -> ObjectTarget:
    args = parameters(params, "document_id", "object_id")
    return ObjectTarget(
        nonempty_string(args["document_id"], "document_id"),
        nonempty_string(args["object_id"], "object_id"),
    )


def _components(
    value: object, first: str, second: str, third: str
) -> tuple[float, float, float]:
    args = parameters(value, first, second, third)
    return (
        finite_number(args[first], f"{first} must be finite."),
        finite_number(args[second], f"{second} must be finite."),
        finite_number(args[third], f"{third} must be finite."),
    )


def parse_set_object_placement(params: object) -> SetObjectPlacement:
    args = parameters(
        params, "document_id", "object_id", optional=("translation_mm", "rotation_deg")
    )
    translation, rotation = args.get("translation_mm"), args.get("rotation_deg")
    if translation is None and rotation is None:
        raise CommandError(
            "invalid_arguments", "Supply translation_mm, rotation_deg, or both."
        )
    return SetObjectPlacement(
        nonempty_string(args["document_id"], "document_id"),
        nonempty_string(args["object_id"], "object_id"),
        _components(translation, "x", "y", "z") if translation is not None else None,
        _components(rotation, "yaw", "pitch", "roll") if rotation is not None else None,
    )


def parse_set_object_visibility(params: object) -> SetObjectVisibility:
    args = parameters(params, "document_id", "object_id", "visible")
    visible = args["visible"]
    if not isinstance(visible, bool):
        raise CommandError("invalid_arguments", "visible must be a Boolean.")
    return SetObjectVisibility(
        nonempty_string(args["document_id"], "document_id"),
        nonempty_string(args["object_id"], "object_id"),
        visible,
    )


class DeleteObject(ObjectTarget):
    pass


def parse_delete_object(params: object) -> DeleteObject:
    target = parse_object_target(params)
    return DeleteObject(target.document_id, target.object_id)
