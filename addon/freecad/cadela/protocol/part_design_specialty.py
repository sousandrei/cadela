from dataclasses import dataclass
from typing import Literal

from .arguments import CommandError, label, number, request_parser, vector


@dataclass(frozen=True)
class CreateInvoluteGear:
    document_id: str
    body_id: str
    teeth: int
    module_mm: float
    pressure_angle_deg: float = 20
    internal: bool = False
    high_precision: bool = True
    addendum_coefficient: float | None = None
    dedendum_coefficient: float | None = None
    root_fillet_coefficient: float | None = None
    profile_shift_coefficient: float = 0
    label: str | None = None


@dataclass(frozen=True)
class CreateSprocket:
    document_id: str
    body_id: str
    teeth: int
    pitch_mm: float
    roller_diameter_mm: float
    thickness_mm: float | None = None
    label: str | None = None


@dataclass(frozen=True)
class ShaftSegment:
    length_mm: float
    diameter_mm: float


@dataclass(frozen=True)
class CreateSteppedShaft:
    document_id: str
    segments: tuple[ShaftSegment, ...]
    bore_mm: float = 0
    label: str | None = None


@dataclass(frozen=True)
class ShaftLoad:
    segment: int
    force_n: tuple[float, float, float]


@dataclass(frozen=True)
class AnalyzeSteppedShaft:
    document_id: str
    shaft_id: str
    fixed_end: Literal["start", "end"]
    loads: tuple[ShaftLoad, ...]
    samples_mm: tuple[float, ...] = ()


def _items(value: object, minimum: int, maximum: int) -> list[object]:
    if not isinstance(value, list) or not minimum <= len(value) <= maximum:
        raise CommandError(
            "invalid_arguments", f"Use an array of {minimum} to {maximum} entries."
        )
    return value


_segment = request_parser(ShaftSegment)
_load = request_parser(ShaftLoad, force_n=vector)
Request = CreateInvoluteGear | CreateSprocket | CreateSteppedShaft | AnalyzeSteppedShaft
PARSERS = {
    "create_involute_gear": request_parser(CreateInvoluteGear, label=label),
    "create_sprocket": request_parser(CreateSprocket, label=label),
    "create_stepped_shaft": request_parser(
        CreateSteppedShaft,
        segments=lambda value: tuple(_segment(item) for item in _items(value, 1, 24)),
        label=label,
    ),
    "analyze_stepped_shaft": request_parser(
        AnalyzeSteppedShaft,
        loads=lambda value: tuple(_load(item) for item in _items(value, 1, 23)),
        samples_mm=lambda value: tuple(
            number(item, "sample position") for item in _items(value, 0, 64)
        ),
    ),
}
