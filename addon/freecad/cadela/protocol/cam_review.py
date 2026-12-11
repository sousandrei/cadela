from dataclasses import dataclass

from .arguments import CommandError, number, request_parser
from .cam import JobTarget

Point = tuple[float, float, float]


@dataclass(frozen=True)
class Travel:
    minimum_mm: Point
    maximum_mm: Point
    work_origin_machine_mm: Point


@dataclass(frozen=True)
class Holder:
    diameter_mm: float
    length_mm: float
    tip_to_holder_mm: float


@dataclass(frozen=True)
class ReviewCamJob(JobTarget):
    travel: Travel | None = None
    holder: Holder | None = None


def _point(value: object) -> Point:
    if not isinstance(value, list) or len(value) != 3:
        raise CommandError(
            "invalid_arguments", "Use an XYZ point with three coordinates."
        )
    return number(value[0], "X"), number(value[1], "Y"), number(value[2], "Z")


parse = request_parser(
    ReviewCamJob,
    travel=request_parser(
        Travel, minimum_mm=_point, maximum_mm=_point, work_origin_machine_mm=_point
    ),
    holder=request_parser(Holder),
)
