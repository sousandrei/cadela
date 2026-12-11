import re
from typing import Any

VERSION = "v3:"
PREVIOUS_VERSION = "v2:"

_BREP_REAL = re.compile(
    r"(?<!\S)(?:-0|[+-]?(?:\d+\.\d*|\.\d+)(?:[eE][+-]?\d+)?|[+-]?\d+[eE][+-]?\d+)(?!\S)"
)
_TOPOLOGY_FLAGS = re.compile(r"(?m)^([01]{2})[01]([01]{4})(?=\s*\n\s*[-+*])")
_TOPOLOGY_TOLERANCE = re.compile(r"(?m)^((?:Ve|Ed)\n[ \t]*|Fa\n[01][ \t]+)(\S+)")


def _real(match: re.Match[str], precision: str) -> str:
    value = float(match[0])
    return format(value, precision) if abs(value) >= 1e-12 else "0"


def version(revision: str) -> str:
    return next(
        (
            prefix
            for prefix in (VERSION, PREVIOUS_VERSION)
            if revision.startswith(prefix)
        ),
        "",
    )


def geometry(shape: Any, *, revision_version: str) -> bytes:
    if not revision_version:
        return shape.exportBrepToString().encode()
    text = shape.cleaned().exportBrepToString()
    geometry, separator, topology = text.partition("\nTShapes ")
    # OCCT changes the Checked bit and rounds reals during an FCStd round-trip.
    topology = _TOPOLOGY_FLAGS.sub(r"\g<1>0\2", topology)
    topology = _TOPOLOGY_TOLERANCE.sub(
        lambda match: f"{match[1]}{float(match[2]):.9g}", topology
    )
    precision = ".15g" if revision_version == PREVIOUS_VERSION else ".14g"
    text = _BREP_REAL.sub(
        lambda match: _real(match, precision), geometry + separator + topology
    )
    if revision_version == VERSION:
        # OCCT also changes field padding and the last digit of rotations on reopen.
        text = " ".join(text.split())
    return text.encode()


def placement(value: Any, *, legacy: bool) -> Any:
    if legacy or value is None:
        return value
    position = tuple(round(component, 12) or 0 for component in value.Base)
    rotation = tuple(round(component, 12) or 0 for component in value.Rotation.Q)
    if next(component for component in rotation if component) < 0:
        rotation = tuple(-component for component in rotation)
    return position, rotation
