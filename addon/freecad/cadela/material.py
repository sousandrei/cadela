from __future__ import annotations

from importlib import import_module
from math import isfinite
from typing import Any, TypedDict

import FreeCAD as App

from .measurement import ShapeInspection, inspect_object_shape
from .native import require_document, require_object, undoable_transaction
from .protocol import CommandError
from .protocol import material as requests


class MaterialCard(TypedDict):
    material_uuid: str
    name: str
    density_kg_m3: float | None
    youngs_modulus_mpa: float | None
    poisson_ratio: float | None


class MaterialPage(TypedDict):
    materials: list[MaterialCard]
    total: int
    next_offset: int | None


class Appearance(TypedDict):
    diffuse_rgb: tuple[float, float, float]
    transparency: float
    entry_count: int


class ObjectMaterial(TypedDict):
    material: MaterialCard
    appearance: Appearance | None
    shape: ShapeInspection


def _quantity(card: Any, property_name: str, unit: str | None = None) -> float | None:
    if not card.hasPhysicalProperty(property_name):
        return None
    value = card.getPhysicalValue(property_name)
    if unit is not None and value is not None:
        value = value.getValueAs(unit).Value
    return value if isinstance(value, (int, float)) and isfinite(value) else None


def _card(card: Any) -> MaterialCard:
    density = _quantity(card, "Density", "kg/m^3")
    return {
        "material_uuid": card.UUID,
        "name": card.Name[:256],
        "density_kg_m3": density if density is not None and density > 0 else None,
        "youngs_modulus_mpa": _quantity(card, "YoungsModulus", "MPa"),
        "poisson_ratio": _quantity(card, "PoissonRatio"),
    }


def list_materials(request: requests.ListMaterials) -> MaterialPage:
    materials = import_module("Materials").MaterialManager().Materials
    query = (request.query or "").casefold()
    matches = sorted(
        (card for card in materials.values() if query in card.Name.casefold()),
        key=lambda card: (card.Name.casefold(), card.UUID),
    )
    end = request.offset + min(30, max(1, request.limit))
    return {
        "materials": [_card(card) for card in matches[request.offset : end]],
        "total": len(matches),
        "next_offset": end if end < len(matches) else None,
    }


def _material_object(document_id: str, object_id: str) -> App.DocumentObject:
    obj = require_object(require_document(document_id), object_id)
    if "ShapeMaterial" not in obj.PropertiesList:
        raise CommandError(
            "material_unavailable", "Choose an object with a native shape material."
        )
    return obj


def _report(obj: App.DocumentObject) -> ObjectMaterial:
    material = _card(obj.ShapeMaterial)
    entries = getattr(obj.ViewObject, "ShapeAppearance", ())
    appearance: Appearance | None = None
    if entries:
        r, g, b = entries[0].DiffuseColor[:3]
        appearance = {
            "diffuse_rgb": (r, g, b),
            "transparency": entries[0].Transparency,
            "entry_count": len(entries),
        }
    return {
        "material": material,
        "appearance": appearance,
        "shape": inspect_object_shape(obj, material["density_kg_m3"]),
    }


def inspect_material(request: requests.InspectMaterial) -> ObjectMaterial:
    return _report(_material_object(request.document_id, request.object_id))


def assign_material(request: requests.AssignMaterial) -> ObjectMaterial:
    obj = _material_object(request.document_id, request.object_id)
    manager = import_module("Materials").MaterialManager()
    try:
        card = manager.getMaterial(request.material_uuid)
    except LookupError as error:
        raise CommandError(
            "material_not_found",
            "Select an installed material UUID from list_materials.",
        ) from error
    appearance = getattr(obj.ViewObject, "ShapeAppearance", None)
    with undoable_transaction(obj.Document, "Cadela: Assign material"):
        obj.ShapeMaterial = card
        if not request.apply_appearance and appearance is not None:
            obj.ViewObject.ShapeAppearance = appearance
        obj.Document.recompute()
        result = _report(obj)
        if (
            not obj.isValid()
            or not result["shape"]["valid"]
            or not result["shape"]["solids"]
        ):
            raise CommandError(
                "invalid_shape", "Choose a valid solid for material assignment."
            )
        return result
