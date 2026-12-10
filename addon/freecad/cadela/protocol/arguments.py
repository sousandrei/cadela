import math
import re
from collections.abc import Callable
from dataclasses import MISSING, fields, is_dataclass
from types import NoneType
from typing import Literal, TypeVar, get_args, get_origin, get_type_hints


class CommandError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def parameters(
    value: object, *fields: str, optional: tuple[str, ...] = ()
) -> dict[str, object]:
    if not isinstance(value, dict) or not set(fields) <= value.keys() <= set(
        fields + optional
    ):
        raise CommandError(
            "invalid_arguments", f"Expected parameters: {', '.join(fields)}."
        )
    return value


def nonempty_string(value: object, name: str) -> str:
    if not isinstance(value, str) or not value.strip() or "\0" in value:
        raise CommandError("invalid_arguments", f"{name} must be a non-empty string.")
    return value


def label(value: object) -> str:
    label = nonempty_string(value, "label").strip()
    if len(label) > 128:
        raise CommandError("invalid_arguments", "label must be at most 128 characters.")
    return label


def dimension(value: object, name: str) -> float:
    message = f"{name} must be a finite positive dimension in millimeters."
    dimension = finite_number(value, message)
    if dimension <= 0:
        raise CommandError("invalid_arguments", message)
    return dimension


def finite_number(value: object, message: str) -> float:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise CommandError("invalid_arguments", message)
    try:
        dimension = float(value)
    except OverflowError as error:
        raise CommandError("invalid_arguments", message) from error
    if not math.isfinite(dimension):
        raise CommandError("invalid_arguments", message)
    return dimension


def element_name(value: object, *, allow_vertex: bool = False) -> str:
    name = nonempty_string(value, "subelement")
    kinds = "Face|Edge|Vertex" if allow_vertex else "Face|Edge"
    if re.fullmatch(rf"(?:{kinds})[1-9][0-9]{{0,8}}", name) is None:
        raise CommandError(
            "invalid_arguments",
            "Use a numbered FreeCAD face, edge, or vertex name."
            if allow_vertex
            else "Use a numbered FreeCAD face or edge name.",
        )
    return name


def number(value: object, name: str) -> float:
    return finite_number(value, f"{name} must be a finite number.")


def choice(value: object, name: str, choices: tuple[str, ...]) -> str:
    matched = nonempty_string(value, name)
    if matched not in choices:
        raise CommandError(
            "invalid_arguments", f"{name} must be one of {', '.join(choices)}."
        )
    return matched


def tagged_kind(value: object, choices: tuple[str, ...]) -> str:
    return choice(
        value.get("kind") if isinstance(value, dict) else None, "kind", choices
    )


def index(value: object, name: str) -> int:
    if type(value) is not int or not 0 <= value < 2**31:
        raise CommandError("invalid_arguments", f"{name} must be a nonnegative index.")
    return value


def boolean(value: object, name: str) -> bool:
    if not isinstance(value, bool):
        raise CommandError("invalid_arguments", f"{name} must be a Boolean.")
    return value


def vector(value: object) -> tuple[float, float, float]:
    args = parameters(value, "x", "y", "z")
    return number(args["x"], "x"), number(args["y"], "y"), number(args["z"], "z")


_Request = TypeVar("_Request")
_FieldParser = Callable[[object], object]
_SCALARS: dict[object, Callable[[object, str], object]] = {
    str: nonempty_string,
    float: number,
    int: index,
    bool: boolean,
}


def _named_parser(annotation: object, name: str) -> _FieldParser:
    members = get_args(annotation)
    if len(members) == 2 and members[-1] is NoneType:
        annotation = members[0]
    if get_origin(annotation) is Literal:
        options = get_args(annotation)
        return lambda value: choice(value, name, options)
    scalar = _SCALARS.get(annotation)
    if scalar is None:
        raise TypeError(f"Declare a bridge parser for field {name!r}.")
    return lambda value: scalar(value, name)


def request_parser(
    target: type[_Request], /, **overrides: _FieldParser
) -> Callable[[object], _Request]:
    if not is_dataclass(target):
        raise TypeError("Bridge requests must be dataclasses.")
    required = []
    optional = []
    parsers: dict[str, _FieldParser] = {}
    annotations = get_type_hints(target)
    for member in fields(target):
        if not member.init:
            continue
        name = member.name
        if member.default is MISSING and member.default_factory is MISSING:
            required.append(name)
        else:
            optional.append(name)
        parser = overrides.pop(name, None)
        parsers[name] = (
            parser if parser is not None else _named_parser(annotations[name], name)
        )
    if overrides:
        raise TypeError(f"Unknown fields in {target.__name__}: {', '.join(overrides)}.")

    def parse(value: object) -> _Request:
        args = parameters(value, *required, optional=tuple(optional))
        return target(**{name: parsers[name](item) for name, item in args.items()})

    return parse
