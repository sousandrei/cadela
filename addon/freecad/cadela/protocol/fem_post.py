from dataclasses import dataclass
from typing import Literal

from .arguments import CommandError, nonempty_string, number, request_parser
from .fem import _items

Field = Literal["displacement", "mode_shape", "von_mises", "temperature"]
Point = tuple[float, float, float]


@dataclass(frozen=True)
class Plane:
    origin_mm: Point
    normal: Point
    mode: Literal["section", "clip_positive", "clip_negative"]


@dataclass(frozen=True)
class Create:
    document_id: str
    result_ids: tuple[str, ...]
    field: Field
    warp_scale: float | None = None
    plane: Plane | None = None
    scalar_minimum: float | None = None


@dataclass(frozen=True)
class Inspect:
    document_id: str
    pipeline_id: str


@dataclass(frozen=True)
class SetFrame(Inspect):
    index: int
    playback_interval_ms: int | None = None
    mode_period_ms: int | None = None


@dataclass(frozen=True)
class Query(Inspect):
    points_mm: tuple[Point, ...] = ()
    integrate: bool = False
    reference_pipeline_id: str | None = None


@dataclass(frozen=True)
class Export(Inspect):
    path: str


def _point(value: object) -> Point:
    if not isinstance(value, list) or len(value) != 3:
        raise CommandError("invalid_arguments", "Use a three-coordinate point.")
    return number(value[0], "x"), number(value[1], "y"), number(value[2], "z")


Request = Create | Inspect | SetFrame | Query | Export

PARSERS = {
    "create_fem_result_pipeline": request_parser(
        Create,
        result_ids=_items(lambda value: nonempty_string(value, "result ID"), 1, 24),
        plane=request_parser(Plane, origin_mm=_point, normal=_point),
    ),
    "inspect_fem_result_pipeline": request_parser(Inspect),
    "set_fem_result_frame": request_parser(SetFrame),
    "query_fem_result_pipeline": request_parser(Query, points_mm=_items(_point, 0, 32)),
    "export_fem_result_pipeline": request_parser(Export),
}
