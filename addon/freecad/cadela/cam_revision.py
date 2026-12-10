import re
from typing import Any

VERSION = "v2:"

_BREP_REAL = re.compile(
    r"(?<!\S)(?:-0|[+-]?(?:\d+\.\d*|\.\d+)(?:[eE][+-]?\d+)?|[+-]?\d+[eE][+-]?\d+)(?!\S)"
)
_TOPOLOGY_FLAGS = re.compile(r"(?m)^([01]{2})[01]([01]{4})(?=\s*\n\s*[-+*])")
_TOPOLOGY_TOLERANCE = re.compile(r"(?m)^((?:Ve|Ed)\n[ \t]*|Fa\n[01][ \t]+)(\S+)")


def _real(match: re.Match[str]) -> str:
    value = float(match[0])
    return format(value, ".15g") if abs(value) >= 1e-12 else "0"


def geometry(shape: Any, *, legacy: bool) -> bytes:
    if legacy:
        return shape.exportBrepToString().encode()
    text = shape.cleaned().exportBrepToString()
    geometry, separator, topology = text.partition("\nTShapes ")
    # OCCT changes the Checked bit and rounds reals during an FCStd round-trip.
    topology = _TOPOLOGY_FLAGS.sub(r"\g<1>0\2", topology)
    topology = _TOPOLOGY_TOLERANCE.sub(
        lambda match: f"{match[1]}{float(match[2]):.9g}", topology
    )
    return _BREP_REAL.sub(_real, geometry + separator + topology).encode()


def placement(value: Any, *, legacy: bool) -> Any:
    if legacy or value is None:
        return value
    position = tuple(round(component, 12) or 0 for component in value.Base)
    rotation = tuple(round(component, 12) or 0 for component in value.Rotation.Q)
    if next(component for component in rotation if component) < 0:
        rotation = tuple(-component for component in rotation)
    return position, rotation
