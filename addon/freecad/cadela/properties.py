from __future__ import annotations

import math
from itertools import islice
from typing import TYPE_CHECKING, TypedDict

from .protocol import MAX_PROPERTY_NAMES, CommandError, Scalar

if TYPE_CHECKING:
    import FreeCAD as App


_TYPES = {
    "App::PropertyBool": bool,
    "App::PropertyInteger": int,
    "App::PropertyFloat": float,
    "App::PropertyString": str,
    "App::PropertyLength": float,
    "App::PropertyDistance": float,
    "App::PropertyAngle": float,
    "App::PropertyArea": float,
    "App::PropertyVolume": float,
    "App::PropertyEnumeration": str,
}
_LENGTH = "App::PropertyLength"
_ENUM = "App::PropertyEnumeration"
_UNITS = {
    _LENGTH: "mm",
    "App::PropertyDistance": "mm",
    "App::PropertyAngle": "deg",
    "App::PropertyArea": "mm^2",
    "App::PropertyVolume": "mm^3",
}
_TEXT_PREVIEW = 512


class PropertyInfo(TypedDict):
    name: str
    type_id: str
    value: Scalar | None
    unit: str | None
    editable: bool
    value_truncated: bool
    expression: str | None
    enum_values: list[str]
    metadata_truncated: bool


def describe(obj: App.DocumentObject, name: str, type_id: str) -> PropertyInfo:
    value = getattr(obj, name)
    if type_id in _UNITS:
        value = value.Value
    if isinstance(value, float) and not math.isfinite(value):
        value = None
    expression = next(
        (formula for path, formula in obj.ExpressionEngine if path == name), None
    )
    options = obj.getEnumerationsOfProperty(name) if type_id == _ENUM else []
    return {
        "name": name,
        "type_id": type_id,
        "value": value,
        "unit": _UNITS.get(type_id),
        "editable": is_editable(obj, name),
        "value_truncated": False,
        "expression": expression[:_TEXT_PREVIEW] if expression is not None else None,
        "enum_values": [option[:128] for option in options[:32]],
        "metadata_truncated": (
            expression is not None and len(expression) > _TEXT_PREVIEW
        )
        or len(options) > 32
        or any(len(option) > 128 for option in options[:32]),
    }


def inspect(
    obj: App.DocumentObject, names: tuple[str, ...] | None
) -> tuple[list[PropertyInfo], bool]:
    if names is None:
        scalar_properties = (
            (name, type_id)
            for name in obj.PropertiesList
            if (type_id := obj.getTypeIdOfProperty(name)) in _TYPES
        )
        selected = list(islice(scalar_properties, MAX_PROPERTY_NAMES + 1))
    else:
        selected = [(name, _scalar_type(obj, name)) for name in names]

    result = []
    for name, type_id in selected[:MAX_PROPERTY_NAMES]:
        property_info = describe(obj, name, type_id)
        value = property_info["value"]
        if isinstance(value, str) and len(value) > _TEXT_PREVIEW:
            property_info["value"] = value[:_TEXT_PREVIEW]
            property_info["value_truncated"] = True
        result.append(property_info)
    return result, len(selected) > MAX_PROPERTY_NAMES


def require_editable(obj: App.DocumentObject, name: str) -> PropertyInfo:
    info = describe(obj, name, _scalar_type(obj, name))
    if not info["editable"]:
        raise CommandError(
            "property_read_only", f"Property {name!r} is not editable in FreeCAD."
        )
    return info


def _scalar_type(obj: App.DocumentObject, name: str) -> str:
    if name not in obj.PropertiesList:
        raise CommandError(
            "property_not_found", f"Object {obj.Name!r} has no property {name!r}."
        )
    type_id = obj.getTypeIdOfProperty(name)
    if type_id not in _TYPES:
        raise CommandError(
            "unsupported_property",
            f"Cadela does not expose scalar values for {type_id}.",
        )
    return type_id


def coerce(obj: App.DocumentObject, info: PropertyInfo, value: Scalar) -> Scalar:
    name, type_id = info["name"], info["type_id"]
    expected = _TYPES[type_id]
    if expected is float:
        unit = f" in {_UNITS[type_id]}" if type_id in _UNITS else ""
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
        if type_id == _ENUM and value not in obj.getEnumerationsOfProperty(name):
            raise CommandError(
                "invalid_arguments", f"{value!r} is not a valid option for {name}."
            )
        return value
    if expected is bool and isinstance(value, bool):
        return value
    raise CommandError(
        "invalid_arguments", f"{name} requires a value of type {expected.__name__}."
    )


def is_editable(obj: App.DocumentObject, name: str) -> bool:
    if {"ReadOnly", "Hidden"}.intersection(obj.getEditorMode(name)):
        return False
    if {"Immutable", "ReadOnly", "Hidden"}.intersection(obj.getPropertyStatus(name)):
        return False
    return all(path != name for path, _expression in obj.ExpressionEngine)
