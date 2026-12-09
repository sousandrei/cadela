from __future__ import annotations

import math
from typing import TYPE_CHECKING, TypedDict

from .native import require_document, require_object
from .protocol import CommandError
from .protocol import measurement as requests

if TYPE_CHECKING:
    import FreeCAD as App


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


def _point(x: float, y: float, z: float) -> Point:
    return {"x": x, "y": y, "z": z}


def measure_object(request: requests.MeasureObject) -> Measurement:
    document = require_document(request.document_id)
    return measure(document, require_object(document, request.object_id))
