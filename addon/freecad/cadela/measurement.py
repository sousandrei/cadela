from __future__ import annotations

import math
from typing import TYPE_CHECKING, Literal, TypedDict

from .native import require_document, require_object, require_shape, require_subelement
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
    shape = require_shape(obj)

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


class _ElementMeasurement(TypedDict):
    document_id: str
    object_id: str
    subelement: str


class FaceMeasurement(_ElementMeasurement):
    kind: Literal["face"]
    area_mm2: float


class EdgeMeasurement(_ElementMeasurement):
    kind: Literal["edge"]
    length_mm: float


def measure_subelement(
    request: requests.MeasureSubelement,
) -> FaceMeasurement | EdgeMeasurement:
    document = require_document(request.document_id)
    obj = require_object(document, request.object_id)
    element = require_subelement(obj, request.subelement)
    identity: _ElementMeasurement = {
        "document_id": document.Name,
        "object_id": obj.Name,
        "subelement": request.subelement,
    }
    if request.subelement.startswith("Face") and math.isfinite(element.Area):
        return {**identity, "kind": "face", "area_mm2": element.Area}
    if request.subelement.startswith("Edge") and math.isfinite(element.Length):
        return {**identity, "kind": "edge", "length_mm": element.Length}
    raise CommandError(
        "measurement_failed", f"{request.subelement} has invalid geometry measurements."
    )
