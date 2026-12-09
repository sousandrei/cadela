from __future__ import annotations

from importlib import import_module
from math import isfinite

import FreeCAD as App

from .native import (
    ObjectIdentity,
    object_identity,
    require_document,
    require_object,
    require_shape,
    require_subelement,
    transaction,
)
from .protocol import CommandError
from .protocol import part_design as requests


def create_body(document: App.Document, label: str | None) -> App.DocumentObject:
    import_module("PartDesign")
    body = document.addObject("PartDesign::Body", "Body")
    if label is not None:
        body.Label = label
    document.recompute()
    return body


def create_pad(
    document: App.Document,
    body: App.DocumentObject,
    sketch: App.DocumentObject,
    thickness: float,
) -> App.DocumentObject:
    _preceding_features(body, sketch)
    pad = body.newObject("PartDesign::Pad", "Pad")
    pad.Profile = sketch
    pad.Length = thickness
    document.recompute()
    if not pad.isValid() or pad.Shape.isNull() or len(pad.Shape.Solids) != 1:
        raise CommandError(
            "pad_failed",
            f"FreeCAD could not create one solid from the sketch: {pad.getStatusString()}",
        )
    sketch.ViewObject.Visibility = False
    return pad


def pocket_through_all(
    document: App.Document,
    body: App.DocumentObject,
    sketch: App.DocumentObject,
    reversed_direction: bool,
) -> App.DocumentObject:
    return _create_pocket(document, body, sketch, reversed_direction, None)


def _create_pocket(
    document: App.Document,
    body: App.DocumentObject,
    sketch: App.DocumentObject,
    reversed_direction: bool,
    depth_mm: float | None,
) -> App.DocumentObject:
    preceding = _preceding_features(body, sketch)
    base = next(
        (
            feature
            for feature in reversed(preceding)
            if feature.isDerivedFrom("PartDesign::Feature")
            and not feature.Shape.isNull()
            and feature.Shape.Solids
        ),
        None,
    )
    if base is None:
        raise CommandError(
            "no_base_solid", "Create a solid in the body before making a Pocket."
        )

    original_volume = base.Shape.Volume
    pocket = body.newObject("PartDesign::Pocket", "Pocket")
    pocket.Profile = sketch
    if depth_mm is None:
        pocket.Type = "ThroughAll"
    else:
        pocket.Type = "Length"
        pocket.Length = depth_mm
    pocket.Reversed = reversed_direction
    document.recompute()
    if not pocket.isValid() or pocket.Shape.isNull() or len(pocket.Shape.Solids) != 1:
        raise CommandError(
            "pocket_failed",
            f"FreeCAD could not cut one solid from the sketch: {pocket.getStatusString()}",
        )
    if not pocket.Shape.Volume < original_volume:
        raise CommandError(
            "empty_cut",
            "The Pocket did not remove material. Check the sketch and cut direction.",
        )
    sketch.ViewObject.Visibility = False
    return pocket


def _preceding_features(
    body: App.DocumentObject, sketch: App.DocumentObject
) -> list[App.DocumentObject]:
    members = list(body.Group)
    names = [member.Name for member in members]
    if not sketch.isDerivedFrom("Sketcher::SketchObject") or sketch.Name not in names:
        raise CommandError(
            "invalid_profile", f"Use a sketch that belongs to body {body.Name!r}."
        )
    tip = body.Tip
    position = names.index(sketch.Name)
    if tip is not None and tip.Name in names and position < names.index(tip.Name):
        raise CommandError(
            "invalid_profile", "Use a sketch at or after the body's current tip."
        )
    if not sketch.isValid() or sketch.Shape.isNull() or not sketch.Shape.isClosed():
        raise CommandError(
            "invalid_profile", "The profile must be a valid, closed sketch."
        )
    return members[:position]


class Pad(ObjectIdentity):
    body_id: str
    sketch_id: str
    thickness_mm: float


class Pocket(ObjectIdentity):
    body_id: str
    sketch_id: str
    reversed: bool


def require_body(document: App.Document, body_id: str) -> App.DocumentObject:
    body = require_object(document, body_id)
    if not body.isDerivedFrom("PartDesign::Body"):
        raise CommandError(
            "invalid_body", f"Object {body_id!r} is not a Part Design body."
        )
    return body


def new_body(request: requests.CreateBody) -> ObjectIdentity:
    document = require_document(request.document_id)
    with transaction(document, "Cadela: Create body"):
        return object_identity(document, create_body(document, request.label))


def pad_sketch(request: requests.CreatePad) -> Pad:
    document = require_document(request.document_id)
    body = require_body(document, request.body_id)
    sketch = require_object(document, request.sketch_id)
    with transaction(document, "Cadela: Pad sketch"):
        pad = create_pad(document, body, sketch, request.thickness_mm)
        return {
            **object_identity(document, pad),
            "body_id": body.Name,
            "sketch_id": sketch.Name,
            "thickness_mm": pad.Length.Value,
        }


def cut_through_all(request: requests.PocketThroughAll) -> Pocket:
    document = require_document(request.document_id)
    body = require_body(document, request.body_id)
    sketch = require_object(document, request.sketch_id)
    with transaction(document, "Cadela: Pocket through all"):
        pocket = pocket_through_all(document, body, sketch, request.reversed)
        return {
            **object_identity(document, pocket),
            "body_id": body.Name,
            "sketch_id": sketch.Name,
            "reversed": pocket.Reversed,
        }


class BodyState(ObjectIdentity):
    tip_id: str | None
    feature_count: int
    features: list[ObjectIdentity]
    next_offset: int | None


class DepthPocket(Pocket):
    depth_mm: float


class Pattern(ObjectIdentity):
    body_id: str
    feature_id: str
    axis: str
    spacing_mm: float
    spacing_property: str
    occurrences: int
    reversed: bool


class Chamfer(ObjectIdentity):
    body_id: str
    base_id: str
    edges: list[str]
    size_mm: float


class Fillet(ObjectIdentity):
    body_id: str
    base_id: str
    edges: list[str]
    radius_mm: float


def inspect_body(request: requests.InspectBody) -> BodyState:
    document = require_document(request.document_id)
    body = require_body(document, request.body_id)
    members = body.Group
    end = request.offset + request.limit
    return {
        **object_identity(document, body),
        "tip_id": body.Tip.Name if body.Tip is not None else None,
        "feature_count": len(members),
        "features": [
            object_identity(document, member)
            for member in members[request.offset : end]
        ],
        "next_offset": end if end < len(members) else None,
    }


def pocket_sketch(request: requests.PocketSketch) -> DepthPocket:
    document = require_document(request.document_id)
    body = require_body(document, request.body_id)
    sketch = require_object(document, request.sketch_id)
    with transaction(document, "Cadela: Pocket sketch"):
        pocket = _create_pocket(
            document, body, sketch, request.reversed, request.depth_mm
        )
        return {
            **object_identity(document, pocket),
            "body_id": body.Name,
            "sketch_id": sketch.Name,
            "reversed": pocket.Reversed,
            "depth_mm": pocket.Length.Value,
        }


def _solid_tip(body: App.DocumentObject, feature_id: str) -> App.DocumentObject:
    feature = body.Tip
    if (
        feature is None
        or feature.Name != feature_id
        or not feature.isDerivedFrom("PartDesign::Feature")
    ):
        raise CommandError(
            "invalid_tip",
            "Use the solid feature at the Body tip. Call inspect_body for its ID.",
        )
    if not feature.isValid() or len(require_shape(feature).Solids) != 1:
        raise CommandError("invalid_tip", "The Body tip must contain one valid solid.")
    return feature


def _finish_feature(
    document: App.Document,
    body: App.DocumentObject,
    base: App.DocumentObject,
    feature: App.DocumentObject,
) -> None:
    document.recompute()
    if (
        not feature.isValid()
        or feature.Shape.isNull()
        or len(feature.Shape.Solids) != 1
    ):
        raise CommandError(
            "feature_failed",
            f"FreeCAD could not create one solid: {feature.getStatusString()}",
        )
    if body.Tip != feature:
        body.Tip = feature
        document.recompute()
        if body.Tip != feature:
            raise CommandError(
                "feature_failed", "FreeCAD did not set the new feature as the Body tip."
            )
    base.ViewObject.Visibility = False
    feature.ViewObject.Visibility = True


def linear_pattern(request: requests.LinearPattern) -> Pattern:
    document = require_document(request.document_id)
    body = require_body(document, request.body_id)
    source = _solid_tip(body, request.feature_id)
    role = f"{request.axis.upper()}_Axis"
    axis = next(
        (feature for feature in body.Origin.OriginFeatures if feature.Role == role),
        None,
    )
    if axis is None:
        raise CommandError(
            "axis_unavailable", f"The Body has no {request.axis.upper()} origin axis."
        )
    span = request.spacing_mm * (request.occurrences - 1)
    if not isfinite(span):
        raise CommandError("invalid_arguments", "The pattern span must be finite.")
    with transaction(document, "Cadela: Linear pattern"):
        pattern = body.newObject("PartDesign::LinearPattern", "LinearPattern")
        pattern.Originals = [source]
        pattern.Direction = (axis, [""])
        pattern.Occurrences = request.occurrences
        pattern.Reversed = request.reversed
        if "Mode" in pattern.PropertiesList and "Offset" in pattern.PropertiesList:
            pattern.Mode = "Spacing"
            pattern.Offset = request.spacing_mm
            spacing_property = "Offset"
        else:
            pattern.Length = span
            spacing_property = "Length"
        _finish_feature(document, body, source, pattern)
        return {
            **object_identity(document, pattern),
            "body_id": body.Name,
            "feature_id": source.Name,
            "axis": request.axis,
            "spacing_mm": request.spacing_mm,
            "spacing_property": spacing_property,
            "occurrences": pattern.Occurrences,
            "reversed": pattern.Reversed,
        }


def _dress_edges(
    request: requests.EdgeDressup,
    feature_type: str,
    property_name: str,
    dimension: float,
) -> App.DocumentObject:
    document = require_document(request.document_id)
    body = require_body(document, request.body_id)
    base = _solid_tip(body, request.base_id)
    for edge in request.edges:
        require_subelement(base, edge)
    with transaction(document, f"Cadela: {feature_type} edges"):
        feature = body.newObject(f"PartDesign::{feature_type}", feature_type)
        feature.Base = (base, list(request.edges))
        setattr(feature, property_name, dimension)
        _finish_feature(document, body, base, feature)
        return feature


def chamfer_edges(request: requests.ChamferEdges) -> Chamfer:
    feature = _dress_edges(request, "Chamfer", "Size", request.size_mm)
    return {
        **object_identity(feature.Document, feature),
        "body_id": request.body_id,
        "base_id": request.base_id,
        "edges": list(request.edges),
        "size_mm": feature.Size.Value,
    }


def fillet_edges(request: requests.FilletEdges) -> Fillet:
    feature = _dress_edges(request, "Fillet", "Radius", request.radius_mm)
    return {
        **object_identity(feature.Document, feature),
        "body_id": request.body_id,
        "base_id": request.base_id,
        "edges": list(request.edges),
        "radius_mm": feature.Radius.Value,
    }
