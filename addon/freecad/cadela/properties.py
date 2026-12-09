from __future__ import annotations

import math
from typing import TYPE_CHECKING, TypedDict

from .protocol import CommandError, Scalar

if TYPE_CHECKING:
    import FreeCAD as App


_TYPES = {
    "App::PropertyBool": bool,
    "App::PropertyInteger": int,
    "App::PropertyFloat": float,
    "App::PropertyString": str,
    "App::PropertyLength": float,
}
_LENGTH = "App::PropertyLength"


class PropertyInfo(TypedDict):
    name: str
    type_id: str
    value: Scalar | None
    unit: str | None
    editable: bool


def describe(obj: App.DocumentObject, name: str, type_id: str) -> PropertyInfo:
    value = getattr(obj, name)
    if type_id == _LENGTH:
        value = value.Value
    if isinstance(value, float) and not math.isfinite(value):
        value = None
    return {
        "name": name,
        "type_id": type_id,
        "value": value,
        "unit": "mm" if type_id == _LENGTH else None,
        "editable": _editable(obj, name),
    }


def inspect(obj: App.DocumentObject) -> list[PropertyInfo]:
    result = []
    for name in obj.PropertiesList:
        type_id = obj.getTypeIdOfProperty(name)
        if type_id in _TYPES:
            result.append(describe(obj, name, type_id))
    return result


def require_editable(obj: App.DocumentObject, name: str) -> PropertyInfo:
    if name not in obj.PropertiesList:
        raise CommandError(
            "property_not_found", f"Object {obj.Name!r} has no property {name!r}."
        )
    type_id = obj.getTypeIdOfProperty(name)
    if type_id not in _TYPES:
        raise CommandError(
            "unsupported_property", f"Cadela cannot edit properties of type {type_id}."
        )
    info = describe(obj, name, type_id)
    if not info["editable"]:
        raise CommandError(
            "property_read_only", f"Property {name!r} is not editable in FreeCAD."
        )
    return info


def coerce(obj: App.DocumentObject, info: PropertyInfo, value: Scalar) -> Scalar:
    name, type_id = info["name"], info["type_id"]
    expected = _TYPES[type_id]
    if expected is float:
        unit = " in millimeters" if type_id == _LENGTH else ""
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            try:
                number = float(value)
            except OverflowError:
                number = math.inf
            if math.isfinite(number):
                if (
                    obj.TypeId == "Part::Box"
                    and name in ("Length", "Width", "Height")
                    and number <= 0
                ):
                    raise CommandError(
                        "invalid_arguments", f"{name} must be greater than zero."
                    )
                return number
        raise CommandError(
            "invalid_arguments", f"{name} requires a finite number{unit}."
        )
    if expected is int and isinstance(value, int) and not isinstance(value, bool):
        if -(2**31) <= value < 2**31:
            return value
        raise CommandError(
            "invalid_arguments", f"{name} requires a signed 32-bit integer."
        )
    if expected is str and isinstance(value, str) and "\0" not in value:
        return value
    if expected is bool and isinstance(value, bool):
        return value
    raise CommandError(
        "invalid_arguments", f"{name} requires a value of type {expected.__name__}."
    )


def _editable(obj: App.DocumentObject, name: str) -> bool:
    if {"ReadOnly", "Hidden"}.intersection(obj.getEditorMode(name)):
        return False
    if {"Immutable", "ReadOnly", "Hidden"}.intersection(obj.getPropertyStatus(name)):
        return False
    return all(path != name for path, _expression in obj.ExpressionEngine)
