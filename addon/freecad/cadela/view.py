from __future__ import annotations

from base64 import b64encode
from pathlib import Path
from struct import unpack
from tempfile import TemporaryDirectory
from typing import TypedDict

import FreeCAD as App
import FreeCADGui as Gui

from .native import require_document, require_object, require_subelement
from .protocol import CommandError, viewport

_MAX_IMAGE_BYTES = 1024 * 1024
_MAX_SELECTION_ITEMS = 50
_MAX_SUBELEMENTS = 50
_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_ORIENTATION_METHODS = {
    viewport.ViewOrientation.ISOMETRIC: "viewAxonometric",
    viewport.ViewOrientation.TOP: "viewTop",
    viewport.ViewOrientation.BOTTOM: "viewBottom",
    viewport.ViewOrientation.FRONT: "viewFront",
    viewport.ViewOrientation.REAR: "viewRear",
    viewport.ViewOrientation.LEFT: "viewLeft",
    viewport.ViewOrientation.RIGHT: "viewRight",
}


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


def _view(document: App.Document):
    try:
        gui_document = Gui.getDocument(document.Name)
    except NameError:
        return None
    return gui_document.activeView() if gui_document is not None else None


def capture(document: App.Document, width: int, height: int) -> Capture:
    viewport = _view(document)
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


class FittedView(TypedDict):
    document_id: str


class OrientedView(FittedView):
    orientation: viewport.ViewOrientation


def set_view_orientation(request: viewport.SetViewOrientation) -> OrientedView:
    document = require_document(request.document_id)
    orient = getattr(_view(document), _ORIENTATION_METHODS[request.orientation], None)
    if orient is None:
        raise CommandError(
            "view_unavailable", "Open a 3D view of the document in FreeCAD and retry."
        )
    orient()
    return {"document_id": document.Name, "orientation": request.orientation}


def fit_view(request: viewport.FitView) -> FittedView:
    document = require_document(request.document_id)
    active_view = _view(document)
    if active_view is None or not hasattr(active_view, "fitAll"):
        raise CommandError(
            "view_unavailable", "Open a 3D view of the document in FreeCAD and retry."
        )
    active_view.fitAll()
    return {"document_id": document.Name}


def clear_selection(request: viewport.ClearSelection) -> Selection:
    document = require_document(request.document_id)
    Gui.Selection.clearSelection(document.Name)
    return selection(document)


def _picked_targets(document_id: str, resolve: int) -> list[tuple[str, str]]:
    return [
        (item.ObjectName, name)
        for item in Gui.Selection.getSelectionEx(document_id, resolve)
        for name in item.SubElementNames or ("",)
    ]


def _replace_selection(document_id: str, targets: list[tuple[str, str]]) -> None:
    Gui.Selection.clearSelection(document_id)
    for object_id, subelement in targets:
        Gui.Selection.addSelection(document_id, object_id, subelement)


def set_selection(request: viewport.SetSelection) -> Selection:
    document = require_document(request.document_id)
    targets = []
    for target in request.targets:
        obj = require_object(document, target.object_id)
        if target.subelement is not None:
            require_subelement(obj, target.subelement)
        targets.append((obj.Name, target.subelement or ""))

    if set(_picked_targets(document.Name, 1)) != set(targets):
        previous = _picked_targets(document.Name, 0)
        try:
            _replace_selection(document.Name, targets)
            if set(_picked_targets(document.Name, 1)) != set(targets):
                raise CommandError(
                    "selection_rejected",
                    "FreeCAD did not accept the requested selection. Finish the active task and retry.",
                )
        except (CommandError, RuntimeError, ValueError):
            try:
                _replace_selection(document.Name, previous)
            except (RuntimeError, ValueError) as error:
                App.Console.PrintError(
                    f"Cadela could not restore the previous selection: {error}\n"
                )
            raise
    return selection(document)
