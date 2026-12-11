from dataclasses import dataclass
from typing import Literal

from .arguments import request_parser
from .cam import JobTarget
from .cam_review import Point, _point
from .fem import _items


@dataclass(frozen=True)
class RotaryAxis:
    letter: Literal["a", "b", "c"]
    minimum_deg: float
    maximum_deg: float


@dataclass(frozen=True)
class RotaryMachine:
    axes: tuple[RotaryAxis, ...]
    park_machine_z_mm: float
    wrap: Literal["unwound", "modulo"]


@dataclass(frozen=True)
class MachineProfile:
    label: str
    postprocessor: Literal[
        "linuxcnc",
        "grbl",
        "fanuc",
        "haas",
        "centroid",
        "mach3_mach4",
        "masso_g3",
        "dynapath",
        "smoothie",
        "marlin",
        "generic",
    ]
    toolhead: Literal["spindle", "drag_knife"]
    minimum_mm: Point
    maximum_mm: Point
    max_spindle_rpm: int | None = None
    min_spindle_rpm: int | None = None
    axis_precision: int | None = None
    feed_precision: int | None = None
    tool_length_compensation: bool | None = None
    expand_drill_cycles: bool | None = None
    rotary: RotaryMachine | None = None


@dataclass(frozen=True)
class ListCamMachines:
    document_id: str


@dataclass(frozen=True)
class ExportCamMachine:
    document_id: str
    machine_id: str
    path: str


@dataclass(frozen=True)
class ImportCamMachine:
    document_id: str
    path: str | None = None
    native_name: str | None = None
    max_spindle_rpm: int | None = None


@dataclass(frozen=True)
class SetCamMachine:
    document_id: str
    profile: MachineProfile
    machine_id: str | None = None


@dataclass(frozen=True)
class SelectCamMachine(JobTarget):
    machine_id: str | None = None
    work_origin_machine_mm: Point | None = None


parse_profile = request_parser(
    MachineProfile,
    minimum_mm=_point,
    maximum_mm=_point,
    rotary=request_parser(RotaryMachine, axes=_items(request_parser(RotaryAxis), 1, 2)),
)
PARSERS = {
    "list_cam_machines": request_parser(ListCamMachines),
    "export_cam_machine": request_parser(ExportCamMachine),
    "import_cam_machine": request_parser(ImportCamMachine),
    "set_cam_machine": request_parser(SetCamMachine, profile=parse_profile),
    "select_cam_machine": request_parser(
        SelectCamMachine, work_origin_machine_mm=_point
    ),
}
