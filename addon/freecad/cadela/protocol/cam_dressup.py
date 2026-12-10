from dataclasses import dataclass

from .arguments import CommandError, number, request_parser
from .cam import JobTarget
from .fem import _items


@dataclass(frozen=True)
class Lead:
    in_mm: float | None = None
    out_mm: float | None = None


@dataclass(frozen=True)
class Tabs:
    width_mm: float
    height_mm: float
    positions_xy_mm: tuple[tuple[float, float], ...]


@dataclass(frozen=True)
class SetCamDressups(JobTarget):
    operation_id: str
    ramp_angle_deg: float | None = None
    lead: Lead | None = None
    tabs: Tabs | None = None


def _point(value: object) -> tuple[float, float]:
    if not isinstance(value, list) or len(value) != 2:
        raise CommandError("invalid_arguments", "Use an XY point with two coordinates.")
    return number(value[0], "X"), number(value[1], "Y")


parse = request_parser(
    SetCamDressups,
    lead=request_parser(Lead),
    tabs=request_parser(Tabs, positions_xy_mm=_items(_point, 1, 16)),
)
