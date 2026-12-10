from __future__ import annotations

import math
from hashlib import sha256
from typing import TYPE_CHECKING, Any, Literal, TypedDict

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
    import Part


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
    axis: Point | None
    signature: str


class EdgeDescription(TypedDict):
    kind: Literal["edge"]
    name: str
    center_mm: Point
    length_mm: float
    axis: Point | None
    signature: str


class VertexDescription(TypedDict):
    kind: Literal["vertex"]
    name: str
    center_mm: Point
    signature: str


ElementDescription = FaceDescription | EdgeDescription | VertexDescription


class SubelementPage(TypedDict):
    document_id: str
    object_id: str
    total: int
    next_offset: int | None
    subelements: list[ElementDescription]
    coordinate_frame: Literal["document"]


def _vector(vector: App.Vector) -> tuple[float, float, float]:
    return vector.x, vector.y, vector.z


def _element_signature(element: Any, kind: str) -> str:
    if kind == "vertex":
        position = tuple(round(value, 6) or 0 for value in _vector(element.Point))
        return sha256(repr(("vertex", position)).encode()).hexdigest()
    geometry = element.Surface if kind == "face" else element.Curve
    box = element.optimalBoundingBox(False, False)
    measure = element.Area if kind == "face" else element.Length
    axis = getattr(geometry, "Axis", None)
    values = (
        measure,
        *_vector(element.CenterOfMass),
        box.XMin,
        box.YMin,
        box.ZMin,
        box.XMax,
        box.YMax,
        box.ZMax,
        *(_vector(axis) if axis is not None else ()),
    )
    vertices = sorted(
        tuple(round(value, 6) or 0 for value in _vector(vertex.Point))
        for vertex in element.Vertexes
    )
    signature = (
        type(geometry).__name__,
        tuple(round(value, 6) or 0 for value in values),
        vertices,
    )
    return sha256(repr(signature).encode()).hexdigest()


class ResolvedSubelement(TypedDict):
    document_id: str
    object_id: str
    status: Literal["resolved", "missing", "ambiguous"]
    candidates: list[str]
    truncated: bool


def _matching_elements(obj: App.DocumentObject, kind: str, signature: str) -> list[str]:
    shape = shape_in_document(obj)
    elements = _subelements(shape, kind)
    matches = []
    for index, element in enumerate(elements, 1):
        if _element_signature(element, kind) == signature:
            matches.append(f"{kind.title()}{index}")
            if len(matches) > 16:
                break
    return matches


def _subelements(shape: Part.Shape, kind: str) -> Any:
    if kind == "face":
        return shape.Faces
    if kind == "edge":
        return shape.Edges
    return shape.Vertexes


def validate_subelement(
    obj: App.DocumentObject, name: str, signature: str | None
) -> str:
    if signature is None:
        return name
    matches = _matching_elements(
        obj, "face" if name.startswith("Face") else "edge", signature
    )
    if len(matches) == 1:
        return matches[0]
    raise CommandError(
        "reference_ambiguous" if matches else "reference_stale",
        f"Refresh and select the reference on {obj.Name!r}. Matching elements: {', '.join(matches[:16]) or 'none'}.",
    )


def resolve_subelement(request: requests.ResolveSubelement) -> ResolvedSubelement:
    document = require_document(request.document_id)
    obj = require_object(document, request.object_id)
    matches = _matching_elements(obj, request.kind, request.signature)
    return {
        "document_id": document.Name,
        "object_id": obj.Name,
        "status": "resolved"
        if len(matches) == 1
        else "ambiguous"
        if matches
        else "missing",
        "candidates": matches[:16],
        "truncated": len(matches) > 16,
    }


class ShapeInspection(TypedDict):
    document_id: str
    object_id: str
    shape_type: str
    valid: bool
    closed: bool
    solids: int
    shells: int
    wires: int
    faces: int
    center_of_mass_mm: Point | None
    density_kg_m3: float | None
    mass_kg: float | None


def inspect_shape(request: requests.InspectShape) -> ShapeInspection:
    document = require_document(request.document_id)
    obj = require_object(document, request.object_id)
    return inspect_object_shape(obj, request.density_kg_m3)


def inspect_object_shape(
    obj: App.DocumentObject, density_kg_m3: float | None
) -> ShapeInspection:
    shape = shape_in_document(obj)
    solids = shape.Solids
    center = mass = None
    if solids:
        weights = [abs(solid.Volume) for solid in solids]
        volume = sum(weights)
        if not math.isfinite(volume) or volume <= 0:
            raise CommandError(
                "measurement_failed", "The shape has no finite positive solid volume."
            )
        moments = [
            tuple(
                coordinate * (weight / volume)
                for coordinate in _vector(solid.CenterOfMass)
            )
            for solid, weight in zip(solids, weights, strict=True)
        ]
        x, y, z = (sum(axis) for axis in zip(*moments, strict=True))
        center = _point(x, y, z)
        if density_kg_m3 is not None:
            mass = volume * (density_kg_m3 / 1e9)
            if not math.isfinite(mass):
                raise CommandError(
                    "measurement_failed", "The calculated mass is out of range."
                )
    return {
        "document_id": obj.Document.Name,
        "object_id": obj.Name,
        "shape_type": shape.ShapeType,
        "valid": shape.isValid(),
        "closed": shape.isClosed(),
        "solids": len(solids),
        "shells": len(shape.Shells),
        "wires": len(shape.Wires),
        "faces": len(shape.Faces),
        "center_of_mass_mm": center,
        "density_kg_m3": density_kg_m3,
        "mass_kg": mass,
    }


def list_subelements(request: requests.ListSubelements) -> SubelementPage:
    import Part

    document = require_document(request.document_id)
    obj = require_object(document, request.object_id)
    shape = shape_in_document(obj)
    elements = _subelements(shape, request.kind)
    end = request.offset + request.limit
    result: list[ElementDescription] = []
    for index, element in enumerate(elements[request.offset : end], request.offset + 1):
        if request.kind == "vertex":
            result.append(
                {
                    "kind": "vertex",
                    "name": f"Vertex{index}",
                    "center_mm": _point(*_vector(element.Point)),
                    "signature": _element_signature(element, request.kind),
                }
            )
            continue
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
                    "signature": _element_signature(element, request.kind),
                    "axis": _point(*_vector(axis))
                    if (axis := getattr(element.Surface, "Axis", None)) is not None
                    else None,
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
                    "signature": _element_signature(element, request.kind),
                    "axis": _point(*_vector(axis))
                    if (axis := getattr(element.Curve, "Axis", None)) is not None
                    else None,
                }
            )
    return {
        "document_id": document.Name,
        "object_id": obj.Name,
        "total": len(elements),
        "next_offset": end if end < len(elements) else None,
        "subelements": result,
        "coordinate_frame": "document",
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
