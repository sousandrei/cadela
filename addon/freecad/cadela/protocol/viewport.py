from dataclasses import dataclass
from enum import Enum

from .arguments import CommandError, element_name, nonempty_string, parameters
from .documents import DocumentTarget

MAX_CAPTURE_DIMENSION = 1024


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


@dataclass(frozen=True)
class CaptureView:
    document_id: str
    width: int
    height: int


@dataclass(frozen=True)
class GetSelection:
    document_id: str | None


def parse_capture_view(params: object) -> CaptureView:
    args = parameters(params, "document_id", optional=("width", "height"))
    return CaptureView(
        nonempty_string(args["document_id"], "document_id"),
        _pixels(args.get("width", 640), "width"),
        _pixels(args.get("height", 480), "height"),
    )


def parse_get_selection(params: object) -> GetSelection:
    args = parameters(params, optional=("document_id",))
    document_id = args.get("document_id")
    return GetSelection(
        nonempty_string(document_id, "document_id") if document_id is not None else None
    )


@dataclass(frozen=True)
class SelectionTarget:
    object_id: str
    subelement: str | None


@dataclass(frozen=True)
class SetSelection:
    document_id: str
    targets: tuple[SelectionTarget, ...]


class ClearSelection(DocumentTarget):
    pass


class FitView(DocumentTarget):
    pass


class ViewOrientation(str, Enum):
    ISOMETRIC = "isometric"
    TOP = "top"
    BOTTOM = "bottom"
    FRONT = "front"
    REAR = "rear"
    LEFT = "left"
    RIGHT = "right"


@dataclass(frozen=True)
class SetViewOrientation(DocumentTarget):
    orientation: ViewOrientation


def parse_set_view_orientation(params: object) -> SetViewOrientation:
    args = parameters(params, "document_id", "orientation")
    try:
        orientation = ViewOrientation(args["orientation"])
    except ValueError as error:
        choices = ", ".join(item.value for item in ViewOrientation)
        raise CommandError(
            "invalid_arguments", f"orientation must be one of {choices}."
        ) from error
    return SetViewOrientation(
        nonempty_string(args["document_id"], "document_id"), orientation
    )


def parse_set_selection(params: object) -> SetSelection:
    args = parameters(params, "document_id", "targets")
    raw_targets = args["targets"]
    if not isinstance(raw_targets, list) or not 1 <= len(raw_targets) <= 16:
        raise CommandError("invalid_arguments", "Supply 1 to 16 selection targets.")
    targets: list[SelectionTarget] = []
    for value in raw_targets:
        target = parameters(value, "object_id", optional=("subelement",))
        element = target.get("subelement")
        targets.append(
            SelectionTarget(
                nonempty_string(target["object_id"], "object_id"),
                element_name(element, allow_vertex=True)
                if element is not None
                else None,
            )
        )
    return SetSelection(
        nonempty_string(args["document_id"], "document_id"),
        tuple(dict.fromkeys(targets)),
    )
