from dataclasses import dataclass, field
from typing import Literal

from .arguments import (
    CommandError,
    element_name,
    number,
    request_parser,
)
from .fem import _items

WorkOffset = Literal["G54", "G55", "G56", "G57", "G58", "G59"]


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
class RotaryStock:
    axis: Literal["a", "b"]
    radius_mm: float
    length_mm: float
    start_mm: float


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
    work_offset: WorkOffset = "G54"
    flip_z: bool = False
    additional_model_ids: tuple[str, ...] = ()
    fixture_ids: tuple[str, ...] = ()
    stock_object_id: str | None = None
    template_job_id: str | None = None
    max_spindle_rpm: int | None = None
    rotary_stock: RotaryStock | None = None


@dataclass(frozen=True)
class JobTarget:
    document_id: str
    job_id: str


class InspectCamJob(JobTarget):
    pass


class GenerateCamPaths(JobTarget):
    pass


@dataclass(frozen=True)
class ConfigureCamSetup(JobTarget):
    origin_mm: tuple[float, float, float]
    stock_side_mm: float
    stock_top_mm: float
    safe_above_stock_mm: float
    clearance_above_stock_mm: float
    work_offset: WorkOffset
    rotation_deg: float = 0
    flip_z: bool = False
    fixture_ids: tuple[str, ...] = ()
    stock_object_id: str | None = None
    max_spindle_rpm: int | None = None
    rotary_stock: RotaryStock | None = None


@dataclass(frozen=True)
class SimulateCamStock(JobTarget):
    chord_error_mm: float = 0.1
    compare_model: bool = False
    deviation_samples_xy_mm: tuple[tuple[float, float], ...] = ()
    through_operation_id: str | None = None
    save_stock: bool = True


@dataclass(frozen=True)
class StartCamStockSimulation(SimulateCamStock):
    pass


@dataclass(frozen=True)
class InspectCamStockSimulation(JobTarget):
    pass


@dataclass(frozen=True)
class CancelCamStockSimulation(JobTarget):
    pass


@dataclass(frozen=True)
class AddCamTool(JobTarget):
    kind: Literal[
        "end_mill",
        "ball_end_mill",
        "drill",
        "tap",
        "thread_mill",
        "v_bit",
        "chamfer",
        "probe",
        "drag_knife",
    ]
    tool_number: int
    diameter_mm: float
    cut_length_mm: float
    length_mm: float
    feed_mm_min: float
    plunge_mm_min: float
    rapid_mm_min: float
    spindle_rpm: int
    tool_bit_path: str | None = None
    tool_asset_id: str | None = None


@dataclass(frozen=True)
class ListCamToolAssets:
    kind: Literal["toolbit", "shape", "library"]
    store: Literal["local", "builtin"]
    offset: int = 0
    limit: int = 40


@dataclass(frozen=True)
class ExportCamToolBit(JobTarget):
    tool_id: str
    path: str


@dataclass(frozen=True)
class ThreadSettings:
    major_diameter_mm: float
    pitch_mm: float
    passes: int


@dataclass(frozen=True)
class ProbeGrid:
    columns: int
    rows: int
    log_name: str


@dataclass(frozen=True)
class Motion:
    code: Literal["G0", "G1"]
    x: float | None = None
    y: float | None = None
    z: float | None = None
    feed_mm_min: float | None = None


@dataclass(frozen=True)
class ThreeAxisOptions:
    radial_stock_mm: float | None = None
    axial_stock_mm: float | None = None
    rest_machining: bool | None = None
    surface_pattern: (
        Literal["line", "zigzag", "circular", "circular_zigzag", "offset", "spiral"]
        | None
    ) = None
    waterline_algorithm: Literal["drop_cutter", "adaptive", "experimental"] | None = (
        None
    )
    planar_strategy: Literal["surface_scan", "waterline", "z_level_hybrid"] | None = (
        None
    )
    z_level_pattern: (
        Literal["none", "line", "zigzag", "offset", "adaptive", "grid"] | None
    ) = None
    adaptive_sampling: bool | None = None
    sample_interval_mm: float | None = None
    finishing_offset_mm: float | None = None


@dataclass(frozen=True)
class RotarySurface:
    pattern: Literal["spiral", "parallel", "rings"]
    axial_range_mm: tuple[float, float]
    angular_range_deg: tuple[float, float]
    axial_stepover_mm: float
    angular_step_deg: float
    radial_stock_mm: float = 0


@dataclass(frozen=True)
class SetCamOperation(JobTarget):
    tool_id: str
    kind: Literal[
        "face",
        "drill",
        "tapping",
        "thread_mill",
        "helical_bore",
        "pocket",
        "pocket_shape",
        "profile",
        "adaptive",
        "slot",
        "engrave",
        "deburr",
        "v_carve",
        "flute",
        "planar_surface",
        "probe",
        "knife_profile",
        "custom_motion",
        "from_shape",
        "rough_3d",
        "pocket_3d",
        "surface_3d",
        "waterline",
        "rotary_surface",
    ]
    faces: list[str]
    start_z_mm: float | None = None
    final_z_mm: float | None = None
    chamfer_width_mm: float | None = None
    probe_grid: ProbeGrid | None = None
    step_down_mm: float | None = None
    peck_depth_mm: float | None = None
    chip_break: bool = False
    feed_retract: bool = False
    dwell_s: float | None = None
    thread: ThreadSettings | None = None
    helix_pitch_mm: float | None = None
    operation_id: str | None = None
    object_id: str | None = None
    active: bool = True
    start_xy_mm: tuple[float, float] | None = None
    edges: list[str] = field(default_factory=list)
    whole_model: bool = False
    slot_points_mm: tuple[tuple[float, float], tuple[float, float]] | None = None
    facing_pattern: (
        Literal[
            "zigzag",
            "bidirectional",
            "directional",
            "spiral_circular",
            "spiral_rectangular",
        ]
        | None
    ) = None
    step_over_percent: int | None = None
    profile_side: Literal["inside", "outside"] | None = None
    motion_nc: tuple[Motion, ...] | None = None
    three_axis: ThreeAxisOptions | None = None
    indexed_tool_axis: tuple[float, float, float] | None = None
    rotary_surface: RotarySurface | None = None


@dataclass(frozen=True)
class OrderCamOperations(JobTarget):
    operation_ids: list[str]


@dataclass(frozen=True)
class CopyCamOperation(JobTarget):
    operation_id: str


@dataclass(frozen=True)
class InspectCamPath(JobTarget):
    operation_id: str
    offset: int = 0
    limit: int = 40


@dataclass(frozen=True)
class PostprocessCamJob(JobTarget):
    units: Literal["mm", "inch"]
    path: str
    postprocessor: (
        Literal[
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
            "dxf",
            "svg",
        ]
        | None
    ) = None
    operation_ids: tuple[str, ...] = ()
    program_comment: str | None = None
    pause_after: Literal["optional", "mandatory"] | None = None
    tail_nc: str | None = None


def _ids(value: object) -> tuple[str, ...]:
    return tuple(_names(value))


def _start_xy(value: object) -> tuple[float, float]:
    if not isinstance(value, list) or len(value) != 2:
        raise CommandError(
            "invalid_arguments", "Use a start point with two coordinates."
        )
    return number(value[0], "X"), number(value[1], "Y")


def _slot_points(value: object) -> tuple[tuple[float, float], tuple[float, float]]:
    if not isinstance(value, list) or len(value) != 2:
        raise CommandError("invalid_arguments", "Supply two XY slot endpoints.")
    return _start_xy(value[0]), _start_xy(value[1])


def _edges(value: object) -> list[str]:
    names = [element_name(item) for item in _names(value)]
    if any(not name.startswith("Edge") for name in names):
        raise CommandError("invalid_arguments", "Select numbered edges.")
    return names


Request = (
    CreateCamJob
    | ConfigureCamSetup
    | SimulateCamStock
    | StartCamStockSimulation
    | InspectCamStockSimulation
    | CancelCamStockSimulation
    | InspectCamJob
    | GenerateCamPaths
    | AddCamTool
    | ListCamToolAssets
    | ExportCamToolBit
    | SetCamOperation
    | OrderCamOperations
    | CopyCamOperation
    | InspectCamPath
    | PostprocessCamJob
)

PARSERS = {
    "create_cam_job": request_parser(
        CreateCamJob,
        origin_mm=_origin,
        additional_model_ids=_ids,
        fixture_ids=_ids,
        rotary_stock=request_parser(RotaryStock),
    ),
    "configure_cam_setup": request_parser(
        ConfigureCamSetup,
        origin_mm=_origin,
        fixture_ids=_ids,
        rotary_stock=request_parser(RotaryStock),
    ),
    "simulate_cam_stock": request_parser(
        SimulateCamStock, deviation_samples_xy_mm=_items(_start_xy, 0, 64)
    ),
    "start_cam_stock_simulation": request_parser(
        StartCamStockSimulation, deviation_samples_xy_mm=_items(_start_xy, 0, 64)
    ),
    "inspect_cam_stock_simulation": request_parser(InspectCamStockSimulation),
    "cancel_cam_stock_simulation": request_parser(CancelCamStockSimulation),
    "inspect_cam_job": request_parser(InspectCamJob),
    "generate_cam_paths": request_parser(GenerateCamPaths),
    "add_cam_tool": request_parser(AddCamTool),
    "list_cam_tool_assets": request_parser(ListCamToolAssets),
    "export_cam_tool_bit": request_parser(ExportCamToolBit),
    "set_cam_operation": request_parser(
        SetCamOperation,
        faces=lambda value: _names(value, faces=True),
        start_xy_mm=_start_xy,
        edges=_edges,
        slot_points_mm=_slot_points,
        thread=request_parser(ThreadSettings),
        probe_grid=request_parser(ProbeGrid),
        motion_nc=_items(request_parser(Motion), 3, 128),
        three_axis=request_parser(ThreeAxisOptions),
        indexed_tool_axis=_origin,
        rotary_surface=request_parser(
            RotarySurface, axial_range_mm=_start_xy, angular_range_deg=_start_xy
        ),
    ),
    "order_cam_operations": request_parser(OrderCamOperations, operation_ids=_names),
    "copy_cam_operation": request_parser(CopyCamOperation),
    "inspect_cam_path": request_parser(InspectCamPath),
    "postprocess_cam_job": request_parser(PostprocessCamJob, operation_ids=_ids),
}
