from __future__ import annotations

import math
from typing import TYPE_CHECKING, Literal, TypedDict

from .native import (
    require_document,
    require_object,
    require_shape,
    require_subelement,
    shape_in_document,
)
from .protocol import CommandError
from .protocol import measurement as requests
from .protocol.components import MeasureClearance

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


class FaceDescription(TypedDict):
    kind: Literal["face"]
    name: str
    center_mm: Point
    area_mm2: float
    planar: bool
    normal: Point | None


class EdgeDescription(TypedDict):
    kind: Literal["edge"]
    name: str
    center_mm: Point
    length_mm: float


class SubelementPage(TypedDict):
    document_id: str
    object_id: str
    total: int
    next_offset: int | None
    subelements: list[FaceDescription | EdgeDescription]


def list_subelements(request: requests.ListSubelements) -> SubelementPage:
    import Part

    document = require_document(request.document_id)
    obj = require_object(document, request.object_id)
    shape = shape_in_document(obj)
    elements = shape.Faces if request.kind == "face" else shape.Edges
    end = request.offset + request.limit
    result: list[FaceDescription | EdgeDescription] = []
    for index, element in enumerate(elements[request.offset : end], request.offset + 1):
        center = element.CenterOfMass
        location = _point(center.x, center.y, center.z)
        if request.kind == "face":
            planar = isinstance(element.Surface, Part.Plane)
            normal = element.normalAt(0, 0) if planar else None
            result.append(
                {
                    "kind": "face",
                    "name": f"Face{index}",
                    "center_mm": location,
                    "area_mm2": element.Area,
                    "planar": planar,
                    "normal": _point(normal.x, normal.y, normal.z)
                    if normal is not None
                    else None,
                }
            )
        else:
            result.append(
                {
                    "kind": "edge",
                    "name": f"Edge{index}",
                    "center_mm": location,
                    "length_mm": element.Length,
                }
            )
    return {
        "document_id": document.Name,
        "object_id": obj.Name,
        "total": len(elements),
        "next_offset": end if end < len(elements) else None,
        "subelements": result,
    }


class ClosestPoints(TypedDict):
    first: Point
    second: Point


class Clearance(TypedDict):
    document_id: str
    first_object_id: str
    second_object_id: str
    status: Literal["separated", "touching", "overlapping"]
    clearance_mm: float
    overlap_volume_mm3: float
    closest_points_mm: ClosestPoints | None


def measure_clearance(request: MeasureClearance) -> Clearance:
    import Part

    document = require_document(request.document_id)
    first = shape_in_document(require_object(document, request.first_object_id))
    second = shape_in_document(require_object(document, request.second_object_id))
    if not first.Solids or not second.Solids:
        raise CommandError(
            "solid_required",
            "Clearance requires both objects to contain solid geometry.",
        )
    points: ClosestPoints | None = None
    try:
        common = first.common(second)
        overlap = abs(common.Volume) if not common.isNull() and common.Solids else 0.0
        if overlap > 0:
            status: Literal["separated", "touching", "overlapping"] = "overlapping"
            clearance = 0.0
        else:
            distance, pairs, _ = first.distToShape(second)
            clearance = distance if distance > 1e-7 else 0.0
            status = "separated" if clearance else "touching"
            if pairs:
                a, b = pairs[0]
                points = {
                    "first": _point(a.x, a.y, a.z),
                    "second": _point(b.x, b.y, b.z),
                }
            if not math.isfinite(distance) or distance < 0:
                raise ValueError("The kernel returned an invalid distance.")
        if not math.isfinite(overlap):
            raise ValueError("The kernel returned an invalid interference volume.")
    except (RuntimeError, ValueError, Part.OCCError) as error:
        raise CommandError(
            "measurement_failed", f"FreeCAD could not measure clearance: {error}"
        ) from error
    return {
        "document_id": document.Name,
        "first_object_id": request.first_object_id,
        "second_object_id": request.second_object_id,
        "status": status,
        "clearance_mm": clearance,
        "overlap_volume_mm3": overlap,
        "closest_points_mm": points,
    }
