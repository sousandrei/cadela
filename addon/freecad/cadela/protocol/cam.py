from dataclasses import dataclass
from typing import Literal

from .arguments import CommandError, element_name, number, request_parser


def _origin(value: object) -> tuple[float, float, float]:
    if not isinstance(value, list) or len(value) != 3:
        raise CommandError("invalid_arguments", "Use an origin with three coordinates.")
    return number(value[0], "X"), number(value[1], "Y"), number(value[2], "Z")


def _names(value: object, *, faces: bool = False) -> list[str]:
    if not isinstance(value, list) or len(value) > 64:
        raise CommandError("invalid_arguments", "Supply a list of up to 64 names.")
    if faces:
        names = [element_name(item) for item in value]
        if any(not name.startswith("Face") for name in names):
            raise CommandError("invalid_arguments", "Choose numbered faces.")
        return names
    if not all(isinstance(item, str) and item for item in value):
        raise CommandError("invalid_arguments", "Use nonempty operation IDs.")
    return value


@dataclass(frozen=True)
class CreateCamJob:
    document_id: str
    object_id: str
    origin_mm: tuple[float, float, float]
    stock_side_mm: float
    stock_top_mm: float
    safe_above_stock_mm: float
    clearance_above_stock_mm: float
    rotation_deg: float = 0


@dataclass(frozen=True)
class JobTarget:
    document_id: str
    job_id: str


class InspectCamJob(JobTarget):
    pass


class GenerateCamPaths(JobTarget):
    pass


@dataclass(frozen=True)
class AddCamTool(JobTarget):
    kind: Literal["end_mill", "drill"]
    tool_number: int
    diameter_mm: float
    cut_length_mm: float
    length_mm: float
    feed_mm_min: float
    plunge_mm_min: float
    rapid_mm_min: float
    spindle_rpm: int


@dataclass(frozen=True)
class SetCamOperation(JobTarget):
    tool_id: str
    kind: Literal["face", "drill", "pocket", "profile"]
    faces: list[str]
    start_z_mm: float
    final_z_mm: float
    step_down_mm: float | None = None
    operation_id: str | None = None


@dataclass(frozen=True)
class OrderCamOperations(JobTarget):
    operation_ids: list[str]


@dataclass(frozen=True)
class InspectCamPath(JobTarget):
    operation_id: str
    offset: int = 0
    limit: int = 40


@dataclass(frozen=True)
class PostprocessCamJob(JobTarget):
    postprocessor: Literal["linuxcnc"]
    units: Literal["mm", "inch"]
    path: str


Request = (
    CreateCamJob
    | InspectCamJob
    | GenerateCamPaths
    | AddCamTool
    | SetCamOperation
    | OrderCamOperations
    | InspectCamPath
    | PostprocessCamJob
)

PARSERS = {
    "create_cam_job": request_parser(CreateCamJob, origin_mm=_origin),
    "inspect_cam_job": request_parser(InspectCamJob),
    "generate_cam_paths": request_parser(GenerateCamPaths),
    "add_cam_tool": request_parser(AddCamTool),
    "set_cam_operation": request_parser(
        SetCamOperation, faces=lambda value: _names(value, faces=True)
    ),
    "order_cam_operations": request_parser(OrderCamOperations, operation_ids=_names),
    "inspect_cam_path": request_parser(InspectCamPath),
    "postprocess_cam_job": request_parser(PostprocessCamJob),
}
