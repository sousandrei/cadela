import json
import math
from dataclasses import dataclass
from enum import Enum

PROTOCOL = 1
MAX_REQUEST_BYTES = 4096
MAX_PROPERTY_NAMES = 24
DEFAULT_OBJECT_LIMIT = 50
MAX_OBJECT_LIMIT = 100
MAX_CAPTURE_DIMENSION = 1024


class CommandError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class Command(Enum):
    PING = "ping"
    CLOSE = "close"
    LIST_DOCUMENTS = "list_documents"


@dataclass(frozen=True)
class CreateDocument:
    label: str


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


Scalar = bool | int | float | str


@dataclass(frozen=True)
class SetProperty:
    document_id: str
    object_id: str
    property_name: str
    value: Scalar


@dataclass(frozen=True)
class OpenDocument:
    path: str


@dataclass(frozen=True)
class SaveDocument:
    document_id: str


@dataclass(frozen=True)
class SaveDocumentAs:
    document_id: str
    path: str


@dataclass(frozen=True)
class CaptureView:
    document_id: str
    width: int
    height: int


@dataclass(frozen=True)
class MeasureObject:
    document_id: str
    object_id: str


@dataclass(frozen=True)
class GetSelection:
    document_id: str | None


@dataclass(frozen=True)
class CreateBody:
    document_id: str
    label: str | None


@dataclass(frozen=True)
class CreateRectangleSketch:
    document_id: str
    body_id: str
    width_mm: float
    height_mm: float


@dataclass(frozen=True)
class CreatePad:
    document_id: str
    body_id: str
    sketch_id: str
    thickness_mm: float


@dataclass(frozen=True)
class CreateCircleSketch:
    document_id: str
    body_id: str
    center_x_mm: float
    center_y_mm: float
    diameter_mm: float


@dataclass(frozen=True)
class PocketThroughAll:
    document_id: str
    body_id: str
    sketch_id: str
    reversed: bool = True


Request = (
    Command
    | CreateDocument
    | CreateBox
    | InspectObject
    | ListObjects
    | SetProperty
    | OpenDocument
    | SaveDocument
    | SaveDocumentAs
    | CaptureView
    | MeasureObject
    | GetSelection
    | CreateBody
    | CreateRectangleSketch
    | CreatePad
    | CreateCircleSketch
    | PocketThroughAll
)


def decode_request(line: bytes) -> Request:
    try:
        payload: object = json.loads(line)
    except (ValueError, RecursionError) as error:
        raise CommandError("invalid_request", "Expected a JSON request.") from error
    if not isinstance(payload, dict):
        raise CommandError("invalid_request", "Expected a JSON object.")

    version = payload.get("protocol")
    if type(version) is not int or version != PROTOCOL:
        raise CommandError("invalid_request", f"Expected protocol version {PROTOCOL}.")

    command = payload.get("command")
    if command in ("ping", "close", "list_documents"):
        if "params" in payload:
            raise CommandError("invalid_arguments", f"{command} takes no parameters.")
        return Command(command)

    if command == "create_document":
        args = _parameters(payload.get("params"), "label")
        return CreateDocument(_label(args["label"]))
    if command == "create_box":
        args = _parameters(
            payload.get("params"), "document_id", "length_mm", "width_mm", "height_mm"
        )
        return CreateBox(
            _nonempty_string(args["document_id"], "document_id"),
            _dimension(args["length_mm"], "length_mm"),
            _dimension(args["width_mm"], "width_mm"),
            _dimension(args["height_mm"], "height_mm"),
        )
    if command == "inspect_object":
        args = _parameters(
            payload.get("params"),
            "document_id",
            "object_id",
            optional=("property_names",),
        )
        return InspectObject(
            _nonempty_string(args["document_id"], "document_id"),
            _nonempty_string(args["object_id"], "object_id"),
            _property_names(args.get("property_names")),
        )
    if command == "list_objects":
        args = _parameters(
            payload.get("params"), "document_id", optional=("limit", "cursor")
        )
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
        return ListObjects(
            _nonempty_string(args["document_id"], "document_id"),
            limit,
            _nonempty_string(cursor, "cursor") if cursor is not None else None,
        )
    if command == "set_property":
        args = _parameters(
            payload.get("params"), "document_id", "object_id", "property_name", "value"
        )
        value = args["value"]
        if not isinstance(value, (bool, int, float, str)) or (
            isinstance(value, float) and not math.isfinite(value)
        ):
            raise CommandError(
                "invalid_arguments", "Expected a Boolean, string, or finite number."
            )
        return SetProperty(
            _nonempty_string(args["document_id"], "document_id"),
            _nonempty_string(args["object_id"], "object_id"),
            _nonempty_string(args["property_name"], "property_name"),
            value,
        )
    if command == "open_document":
        args = _parameters(payload.get("params"), "path")
        return OpenDocument(_nonempty_string(args["path"], "path"))
    if command == "save_document":
        args = _parameters(payload.get("params"), "document_id")
        return SaveDocument(_nonempty_string(args["document_id"], "document_id"))
    if command == "save_document_as":
        args = _parameters(payload.get("params"), "document_id", "path")
        return SaveDocumentAs(
            _nonempty_string(args["document_id"], "document_id"),
            _nonempty_string(args["path"], "path"),
        )
    if command == "capture_view":
        args = _parameters(
            payload.get("params"), "document_id", optional=("width", "height")
        )
        return CaptureView(
            _nonempty_string(args["document_id"], "document_id"),
            _pixels(args.get("width", 640), "width"),
            _pixels(args.get("height", 480), "height"),
        )
    if command == "measure_object":
        args = _parameters(payload.get("params"), "document_id", "object_id")
        return MeasureObject(
            _nonempty_string(args["document_id"], "document_id"),
            _nonempty_string(args["object_id"], "object_id"),
        )
    if command == "get_selection":
        args = _parameters(payload.get("params"), optional=("document_id",))
        document_id = args.get("document_id")
        return GetSelection(
            _nonempty_string(document_id, "document_id")
            if document_id is not None
            else None
        )
    if command == "create_body":
        args = _parameters(payload.get("params"), "document_id", optional=("label",))
        label = args.get("label")
        return CreateBody(
            _nonempty_string(args["document_id"], "document_id"),
            _label(label) if label is not None else None,
        )
    if command == "create_rectangle_sketch":
        args = _parameters(
            payload.get("params"), "document_id", "body_id", "width_mm", "height_mm"
        )
        return CreateRectangleSketch(
            _nonempty_string(args["document_id"], "document_id"),
            _nonempty_string(args["body_id"], "body_id"),
            _dimension(args["width_mm"], "width_mm"),
            _dimension(args["height_mm"], "height_mm"),
        )
    if command == "create_pad":
        args = _parameters(
            payload.get("params"), "document_id", "body_id", "sketch_id", "thickness_mm"
        )
        return CreatePad(
            _nonempty_string(args["document_id"], "document_id"),
            _nonempty_string(args["body_id"], "body_id"),
            _nonempty_string(args["sketch_id"], "sketch_id"),
            _dimension(args["thickness_mm"], "thickness_mm"),
        )
    if command == "create_circle_sketch":
        args = _parameters(
            payload.get("params"),
            "document_id",
            "body_id",
            "center_x_mm",
            "center_y_mm",
            "diameter_mm",
        )
        return CreateCircleSketch(
            _nonempty_string(args["document_id"], "document_id"),
            _nonempty_string(args["body_id"], "body_id"),
            _coordinate(args["center_x_mm"], "center_x_mm"),
            _coordinate(args["center_y_mm"], "center_y_mm"),
            _dimension(args["diameter_mm"], "diameter_mm"),
        )
    if command == "pocket_through_all":
        args = _parameters(
            payload.get("params"),
            "document_id",
            "body_id",
            "sketch_id",
            optional=("reversed",),
        )
        reversed_direction = args.get("reversed", True)
        if not isinstance(reversed_direction, bool):
            raise CommandError("invalid_arguments", "reversed must be a Boolean.")
        return PocketThroughAll(
            _nonempty_string(args["document_id"], "document_id"),
            _nonempty_string(args["body_id"], "body_id"),
            _nonempty_string(args["sketch_id"], "sketch_id"),
            reversed_direction,
        )
    raise CommandError(
        "unknown_command", "The FreeCAD bridge does not support this command."
    )


def _parameters(
    value: object, *fields: str, optional: tuple[str, ...] = ()
) -> dict[str, object]:
    if not isinstance(value, dict) or not set(fields) <= value.keys() <= set(
        fields + optional
    ):
        raise CommandError(
            "invalid_arguments", f"Expected parameters: {', '.join(fields)}."
        )
    return value


def _property_names(value: object) -> tuple[str, ...] | None:
    if value is None:
        return None
    if not isinstance(value, list) or len(value) > MAX_PROPERTY_NAMES:
        raise CommandError(
            "invalid_arguments",
            f"property_names must contain at most {MAX_PROPERTY_NAMES} names.",
        )
    return tuple(
        dict.fromkeys(_nonempty_string(name, "property name") for name in value)
    )


def _pixels(value: object, name: str) -> int:
    if (
        not isinstance(value, int)
        or isinstance(value, bool)
        or not 1 <= value <= MAX_CAPTURE_DIMENSION
    ):
        raise CommandError(
            "invalid_arguments",
            f"{name} must be an integer from 1 to {MAX_CAPTURE_DIMENSION} pixels.",
        )
    return value


def _nonempty_string(value: object, name: str) -> str:
    if not isinstance(value, str) or not value.strip() or "\0" in value:
        raise CommandError("invalid_arguments", f"{name} must be a non-empty string.")
    return value


def _label(value: object) -> str:
    label = _nonempty_string(value, "label").strip()
    if len(label) > 128:
        raise CommandError("invalid_arguments", "label must be at most 128 characters.")
    return label


def _dimension(value: object, name: str) -> float:
    message = f"{name} must be a finite positive dimension in millimeters."
    dimension = _finite_number(value, message)
    if dimension <= 0:
        raise CommandError("invalid_arguments", message)
    return dimension


def _coordinate(value: object, name: str) -> float:
    return _finite_number(value, f"{name} must be a finite coordinate in millimeters.")


def _finite_number(value: object, message: str) -> float:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise CommandError("invalid_arguments", message)
    try:
        dimension = float(value)
    except OverflowError as error:
        raise CommandError("invalid_arguments", message) from error
    if not math.isfinite(dimension):
        raise CommandError("invalid_arguments", message)
    return dimension
