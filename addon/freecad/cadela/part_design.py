from __future__ import annotations

from importlib import import_module

import FreeCAD as App

from .native import (
    ObjectIdentity,
    object_identity,
    require_document,
    require_object,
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
    pocket.Type = "ThroughAll"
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
