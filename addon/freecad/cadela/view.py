from __future__ import annotations

import math
from base64 import b64encode
from pathlib import Path
from struct import unpack
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING, TypedDict

import FreeCADGui as Gui

from .protocol import CommandError

if TYPE_CHECKING:
    import FreeCAD as App

_MAX_IMAGE_BYTES = 1024 * 1024
_MAX_SELECTION_ITEMS = 50
_MAX_SUBELEMENTS = 50
_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


class Capture(TypedDict):
    document_id: str
    width: int
    height: int
    image_base64: str


class Point(TypedDict):
    x: float
    y: float
    z: float


class Bounds(TypedDict):
    minimum: Point
    maximum: Point
    size: Point


class Measurement(TypedDict):
    document_id: str
    object_id: str
    bounds_mm: Bounds
    volume_mm3: float | None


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


def measure(document: App.Document, obj: App.DocumentObject) -> Measurement:
    shape = getattr(obj, "Shape", None)
    if shape is None or not hasattr(shape, "isNull") or shape.isNull():
        raise CommandError(
            "shape_unavailable", f"Object {obj.Name!r} has no measurable shape."
        )

    box = shape.BoundBox
    minimum = (box.XMin, box.YMin, box.ZMin)
    maximum = (box.XMax, box.YMax, box.ZMax)
    size = (box.XLength, box.YLength, box.ZLength)
    volume = shape.Volume if shape.Solids else None
    if (
        not all(math.isfinite(value) for value in (*minimum, *maximum, *size))
        or any(low > high for low, high in zip(minimum, maximum, strict=True))
        or (volume is not None and not math.isfinite(volume))
    ):
        raise CommandError(
            "measurement_failed",
            f"Object {obj.Name!r} has invalid geometry measurements.",
        )

    return {
        "document_id": document.Name,
        "object_id": obj.Name,
        "bounds_mm": {
            "minimum": _point(*minimum),
            "maximum": _point(*maximum),
            "size": _point(*size),
        },
        "volume_mm3": volume,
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


def _point(x: float, y: float, z: float) -> Point:
    return {"x": x, "y": y, "z": z}
