from __future__ import annotations

from base64 import b64encode
from pathlib import Path
from struct import unpack
from tempfile import TemporaryDirectory
from typing import TypedDict

import FreeCAD as App
import FreeCADGui as Gui

from .native import require_document
from .protocol import CommandError, viewport

_MAX_IMAGE_BYTES = 1024 * 1024
_MAX_SELECTION_ITEMS = 50
_MAX_SUBELEMENTS = 50
_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


class Capture(TypedDict):
    document_id: str
    width: int
    height: int
    image_base64: str


class SelectionItem(TypedDict):
    document_id: str
    object_id: str
    subelements: list[str]
    subelements_truncated: bool


class Selection(TypedDict):
    selection: list[SelectionItem]
    truncated: bool


def capture(document: App.Document, width: int, height: int) -> Capture:
    gui_document = Gui.getDocument(document.Name)
    viewport = gui_document.activeView() if gui_document is not None else None
    if viewport is None or not hasattr(viewport, "saveImage"):
        raise CommandError(
            "view_unavailable", "Open a 3D view of the document in FreeCAD and retry."
        )

    try:
        with TemporaryDirectory(prefix="cadela-view-") as directory:
            path = Path(directory) / "view.png"
            viewport.saveImage(str(path), width, height, "Current")
            with path.open("rb") as image:
                data = image.read(_MAX_IMAGE_BYTES + 1)
    except (OSError, RuntimeError, ValueError) as error:
        raise CommandError(
            "capture_failed", f"FreeCAD could not capture the 3D view: {error}"
        ) from error
    if len(data) > _MAX_IMAGE_BYTES:
        raise CommandError(
            "capture_too_large", "The PNG exceeds 1 MiB. Request a smaller capture."
        )
    if len(data) < 24 or not data.startswith(_PNG_MAGIC) or data[12:16] != b"IHDR":
        raise CommandError("capture_failed", "FreeCAD did not produce a readable PNG.")

    image_width, image_height = unpack(">II", data[16:24])
    return {
        "document_id": document.Name,
        "width": image_width,
        "height": image_height,
        "image_base64": b64encode(data).decode("ascii"),
    }


def selection(document: App.Document | None) -> Selection:
    picked = Gui.Selection.getSelectionEx(document.Name) if document is not None else []
    return {
        "selection": [
            {
                "document_id": item.DocumentName,
                "object_id": item.ObjectName,
                "subelements": list(item.SubElementNames[:_MAX_SUBELEMENTS]),
                "subelements_truncated": len(item.SubElementNames) > _MAX_SUBELEMENTS,
            }
            for item in picked[:_MAX_SELECTION_ITEMS]
        ],
        "truncated": len(picked) > _MAX_SELECTION_ITEMS,
    }


def capture_view(request: viewport.CaptureView) -> Capture:
    return capture(require_document(request.document_id), request.width, request.height)


def get_selection(request: viewport.GetSelection) -> Selection:
    document = (
        require_document(request.document_id)
        if request.document_id is not None
        else App.ActiveDocument
    )
    return selection(document)
