from dataclasses import dataclass
from typing import Literal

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
class Dogbone:
    style: Literal[
        "dogbone",
        "tbone_horizontal",
        "tbone_vertical",
        "tbone_long_edge",
        "tbone_short_edge",
    ]
    side: Literal["left", "right"] | None = None


@dataclass(frozen=True)
class Array:
    count: int
    step_xy_mm: tuple[float, float]


@dataclass(frozen=True)
class Mirror:
    axis: Literal["x", "y"]
    center_mm: float
    keep_original: bool = False


@dataclass(frozen=True)
class ProbeMap:
    x_mm: tuple[float, ...]
    y_mm: tuple[float, ...]
    offsets_mm: tuple[float, ...]


@dataclass(frozen=True)
class DragKnife:
    blade_offset_mm: float
    pivot_lift_mm: float
    corner_angle_deg: float


@dataclass(frozen=True)
class SetCamDressups(JobTarget):
    operation_id: str
    ramp_angle_deg: float | None = None
    lead: Lead | None = None
    tabs: Tabs | None = None
    dogbone: Dogbone | None = None
    array: Array | None = None
    mirror: Mirror | None = None
    boundary_object_id: str | None = None
    plunge_step_mm: float | None = None
    probe_map: ProbeMap | None = None
    drag_knife: DragKnife | None = None


def _point(value: object) -> tuple[float, float]:
    if not isinstance(value, list) or len(value) != 2:
        raise CommandError("invalid_arguments", "Use an XY point with two coordinates.")
    return number(value[0], "X"), number(value[1], "Y")


def _coordinate(value: object) -> float:
    return number(value, "probe coordinate")


parse = request_parser(
    SetCamDressups,
    lead=request_parser(Lead),
    tabs=request_parser(Tabs, positions_xy_mm=_items(_point, 1, 16)),
    dogbone=request_parser(Dogbone),
    array=request_parser(Array, step_xy_mm=_point),
    mirror=request_parser(Mirror),
    drag_knife=request_parser(DragKnife),
    probe_map=request_parser(
        ProbeMap,
        x_mm=_items(_coordinate, 2, 32),
        y_mm=_items(_coordinate, 2, 32),
        offsets_mm=_items(_coordinate, 4, 1024),
    ),
)
