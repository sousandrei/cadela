from dataclasses import dataclass

from .arguments import CommandError, nonempty_string, parameters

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
