from __future__ import annotations

import re
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import asdict
from hashlib import sha256
from importlib import import_module
from importlib.util import find_spec
from math import ceil, isclose, isfinite, tau
from typing import Any, TypedDict

import FreeCAD as App

from . import (
    cam_3d,
    cam_dressup,
    cam_machine,
    cam_post,
    cam_revision,
    cam_rotary,
    document_files,
)
from .interchange import _absolute_path, _export_file
from .native import (
    require_document,
    require_object,
    require_subelement,
    shape_in_document,
    undoable_transaction,
)
from .protocol import CommandError, cam

Vector = tuple[float, float, float]
TAP_CYCLES = {"G74", "G84"}
PECK_CYCLES = {"G73", "G83"}
DRILL_CYCLES = {"G81", "G82", "G85"} | PECK_CYCLES | TAP_CYCLES
MOTION_CODES = {"G0", "G1", "G2", "G3", "G38.2"} | DRILL_CYCLES
FACTORIES = {
    "face": "MillFacing",
    "drill": "Drilling",
    "tapping": "Drilling",
    "thread_mill": "ThreadMilling",
    "helical_bore": "Helix",
    "pocket": "Pocket",
    "pocket_shape": "PocketShape",
    "profile": "Profile",
    "knife_profile": "Profile",
    "adaptive": "Adaptive",
    "slot": "Slot",
    "engrave": "Engrave",
    "deburr": "Deburr",
    "v_carve": "Vcarve",
    "flute": "Flute",
    "planar_surface": "PlanarSurface",
    "probe": "Probe",
    "rough_3d": "Adaptive",
    "pocket_3d": "Adaptive",
    "surface_3d": "Surface",
    "waterline": "Waterline",
}
TOOL_SHAPES = {
    "end_mill": ("endmill", "endmill"),
    "ball_end_mill": ("ballend", "ballend"),
    "drill": ("drill", "drill"),
    "tap": ("tap", "tap"),
    "thread_mill": ("thread-mill", "threadmill"),
    "v_bit": ("v-bit", "vbit"),
    "chamfer": ("chamfer", "chamfer"),
    "probe": ("probe", "probe"),
    # FreeCAD's non-rotating probe shape supplies the holder envelope, not the blade.
    "drag_knife": ("probe", "probe"),
}
OPERATION_TOOLS = {
    "drill": "drill",
    "tapping": "tap",
    "thread_mill": "thread_mill",
    "v_carve": "v_bit",
    "deburr": "chamfer",
    "probe": "probe",
    "knife_profile": "drag_knife",
}
EDGE_FINISHING = {"engrave", "deburr", "flute"}
FACING_PATTERNS = {
    "zigzag": "ZigZag",
    "bidirectional": "Bidirectional",
    "directional": "Directional",
    "spiral_circular": "Spiral Circular",
    "spiral_rectangular": "Spiral Rectangular",
}
MAX_COMMANDS = 100_000
TOLERANCE = 1e-5


class Bounds(TypedDict):
    minimum: Vector
    maximum: Vector


class Tool(TypedDict):
    tool_id: str
    tool_number: int
    kind: str
    diameter_mm: float
    cut_length_mm: float
    length_mm: float
    feed_mm_min: float
    plunge_mm_min: float
    rapid_mm_min: float
    spindle_rpm: float


class OperationOptions(TypedDict, total=False):
    peck_depth_mm: float
    helix_pitch_mm: float
    dressups: cam_dressup.Dressups
    edges: list[str]
    whole_model: bool
    slot_points_mm: tuple[tuple[float, float], tuple[float, float]]
    facing_pattern: str
    step_over_percent: float
    chip_break: bool
    feed_retract: bool
    dwell_s: float
    thread: dict[str, float | int]
    chamfer_width_mm: float
    profile_side: str
    probe_grid: dict[str, int | str]
    three_axis: cam_3d.Settings
    indexed_tool_axis: Vector
    rotary_surface: dict[str, Any]


class Operation(OperationOptions):
    operation_id: str
    kind: str
    tool_id: str
    faces: list[str]
    command_count: int
    stale: bool
    start_z_mm: float | None
    final_z_mm: float | None
    safe_z_mm: float
    clearance_z_mm: float
    active: bool
    object_id: str | None


class MachineId(TypedDict, total=False):
    machine_id: str


class MachineJobFields(MachineId, total=False):
    machine_work_offset: str
    work_origin_machine_mm: Vector
    rotary_stock: dict[str, Any]


class Job(MachineJobFields):
    document_id: str
    job_id: str
    object_id: str
    origin_mm: Vector
    rotation_deg: float
    stock_bounds_mm: Bounds
    stale: bool
    operations: list[Operation]
    tools: list[Tool]
    postprocessors: list[str]
    object_ids: list[str]
    work_offset: str
    flip_z: bool
    fixture_ids: list[str]
    stock_object_id: str | None
    max_spindle_rpm: int | None


class Move(TypedDict):
    code: str
    coordinates_mm: dict[str, float]
    rotary_deg: dict[str, float]
    feed_mm_min: float | None
    dwell_s: float | None


class PathPage(TypedDict):
    operation: Operation
    bounds_mm: Bounds | None
    total: int
    next_offset: int | None
    moves: list[Move]


class Program(MachineId):
    path: str
    size_bytes: int
    postprocessor: str
    units: str
    operation_count: int


def available() -> bool:
    return find_spec("Path") is not None and find_spec("Machine") is not None


@contextmanager
def _active(document: App.Document) -> Generator[None, None, None]:
    previous = App.ActiveDocument
    if previous != document:
        App.setActiveDocument(document.Name)
    try:
        yield
    finally:
        if previous is not None and previous != document:
            App.setActiveDocument(previous.Name)


def _property(obj: App.DocumentObject, kind: str, name: str, value: Any) -> None:
    if name not in obj.PropertiesList:
        obj.addProperty(f"App::Property{kind}", name, "Cadela")
    setattr(obj, name, value)
    obj.setEditorMode(name, 1)


def _value(value: Any) -> float:
    return float(getattr(value, "Value", value))


def _xyz(value: App.Vector) -> Vector:
    return value.x, value.y, value.z


def _bounds(bb: Any) -> Bounds:
    return {
        "minimum": (bb.XMin, bb.YMin, bb.ZMin),
        "maximum": (bb.XMax, bb.YMax, bb.ZMax),
    }


def _job(args: cam.JobTarget) -> App.DocumentObject:
    obj = require_object(require_document(args.document_id), args.job_id)
    if not getattr(obj, "CadelaMillingJob", False) or not obj.Model.Group:
        raise CommandError(
            "invalid_cam_job", "Choose a Cadela milling job with a source model."
        )
    return obj


def _member(group: Any, object_id: str, label: str) -> App.DocumentObject:
    for obj in group.Group:
        if obj.Name == object_id:
            return obj
    raise CommandError(
        "cam_member_not_found", f"No {label} {object_id!r} belongs to this job."
    )


def _source_revision(
    job: App.DocumentObject, *, revision_version: str = cam_revision.VERSION
) -> str:
    digest = sha256()
    for model in _sources(job):
        digest.update(model.Name.encode())
        digest.update(
            cam_revision.geometry(
                shape_in_document(model), revision_version=revision_version
            )
        )
    return revision_version + digest.hexdigest()


def _sources(job: App.DocumentObject) -> list[App.DocumentObject]:
    return job.Proxy.baseObjects(job)


def _model_bounds(job: App.DocumentObject, placement=None) -> Any:
    box = App.BoundBox()
    for clone in job.Model.Group:
        box.add(cam_rotary.in_frame(clone, placement).Shape.BoundBox)
    return box


def _stock_target(job: App.DocumentObject) -> tuple[App.Vector, App.Vector]:
    bb = _model_bounds(job)
    side = job.CadelaStockSide
    top = job.CadelaStockTop
    origin = App.Vector(bb.XMin - side, bb.YMin - side, bb.ZMin)
    extent = App.Vector(bb.XLength + 2 * side, bb.YLength + 2 * side, bb.ZLength + top)
    return origin, extent


def setup_frame(job: App.DocumentObject) -> App.Placement:
    rotation = App.Rotation(App.Vector(0, 0, 1), getattr(job, "CadelaRotation", 0))
    if getattr(job, "CadelaFlipZ", False):
        rotation = rotation * App.Rotation(App.Vector(1, 0, 0), 180)
    return App.Placement(getattr(job, "CadelaOrigin", App.Vector()), rotation)


def _fixture_ids(job: App.DocumentObject) -> list[str]:
    return getattr(job, "CadelaFixtureIds", [])


def _stock_source(job: App.DocumentObject) -> App.DocumentObject | None:
    name = getattr(job, "CadelaStockObjectId", "")
    return require_object(job.Document, name) if name else None


def _stock_is_current(
    job: App.DocumentObject, seen: frozenset[str] = frozenset()
) -> bool:
    try:
        stock = _stock_source(job)
    except CommandError:
        return False
    source_id = getattr(stock, "CadelaSimulationJob", "")
    if not source_id:
        return True
    if source_id == job.Name or source_id in seen:
        return False
    source = job.Document.getObject(source_id)
    return (
        source is not None
        and getattr(stock, "CadelaSimulationRevision", None)
        == source.CadelaGeneratedRevision
        and not _stale(source, seen | {job.Name}, check_pending=False)
    )


def _local_shape(job: App.DocumentObject, obj: App.DocumentObject):
    shape = shape_in_document(obj)
    shape.Placement = setup_frame(job).inverse() * shape.Placement
    return shape


def _stock_checks(job: App.DocumentObject) -> None:
    stock = job.Stock.Shape
    if not stock.isValid() or not stock.Solids:
        raise CommandError("invalid_cam_stock", "Use a valid solid blank.")
    for model in job.Model.Group:
        shape = model.Shape
        if shape.cut(stock).Volume > max(TOLERANCE, shape.Volume * 1e-6):
            raise CommandError(
                "invalid_cam_stock", f"The blank does not contain {model.Label}."
            )
    for fixture_id in _fixture_ids(job):
        fixture = _local_shape(job, require_object(job.Document, fixture_id))
        if fixture.common(stock).Volume > TOLERANCE:
            raise CommandError(
                "cam_fixture_interference", f"{fixture_id} interferes with the blank."
            )


def _sync_stock(job: App.DocumentObject) -> None:
    from Path.Main import Stock

    doc = job.Document
    source = _stock_source(job)
    existing = job.Stock
    if source is not None and source == existing:
        raise CommandError(
            "invalid_cam_stock",
            "Use an independent blank or the result of a preceding simulation.",
        )
    if rotary := cam_rotary.stock_definition(job):
        job.Stock = cam_rotary.stock(job, rotary)
    elif source is not None:
        if not _stock_is_current(job):
            raise CommandError(
                "stale_cam_stock",
                "Regenerate and simulate the preceding setup, then select its current stock.",
            )
        if not getattr(existing, "CadelaCarriedStock", False):
            job.Stock = doc.addObject("Part::FeaturePython", "SetupStock")
            _property(job.Stock, "Bool", "CadelaCarriedStock", True)
            Stock.SetupStockObject(job.Stock, Stock.StockType.Unknown)
        job.Stock.Shape = _local_shape(job, source)
    else:
        origin, extent = _stock_target(job)
        placement = App.Placement(origin, App.Rotation())
        if (
            existing is None
            or existing.TypeId != "Part::FeaturePython"
            or not hasattr(existing, "Length")
        ):
            job.Stock = Stock.CreateBox(job, extent, placement)
        else:
            existing.Placement = placement
            existing.Length, existing.Width, existing.Height = _xyz(extent)
    if existing is not None and existing != job.Stock:
        doc.removeObject(existing.Name)
    doc.recompute()
    _stock_checks(job)


def _configure(
    job: App.DocumentObject, args: cam.CreateCamJob | cam.ConfigureCamSetup
) -> None:
    previous = setup_frame(job)
    rotary = args.rotary_stock
    settings = (
        ("Vector", "CadelaOrigin", App.Vector(*args.origin_mm)),
        ("Float", "CadelaRotation", args.rotation_deg),
        ("Bool", "CadelaFlipZ", args.flip_z),
        ("Float", "CadelaStockSide", args.stock_side_mm),
        ("Float", "CadelaStockTop", args.stock_top_mm),
        ("Float", "CadelaSafeOffset", args.safe_above_stock_mm),
        ("Float", "CadelaClearanceOffset", args.clearance_above_stock_mm),
        ("StringList", "CadelaFixtureIds", list(args.fixture_ids)),
        ("String", "CadelaStockObjectId", args.stock_object_id or ""),
        ("Integer", "CadelaMaxSpindleRpm", args.max_spindle_rpm or 0),
        ("String", "CadelaGeneratedRevision", ""),
        ("String", "CadelaRotaryStockAxis", rotary.axis if rotary else ""),
        ("Float", "CadelaRotaryStockRadius", rotary.radius_mm if rotary else 0),
        ("Float", "CadelaRotaryStockLength", rotary.length_mm if rotary else 0),
        ("Float", "CadelaRotaryStockStart", rotary.start_mm if rotary else 0),
    )
    for kind, name, value in settings:
        if name in job.PropertiesList:
            setattr(job, name, value)
        else:
            _property(job, kind, name, value)
    job.Fixtures = [args.work_offset]
    transform = setup_frame(job).inverse() * previous
    for clone in job.Model.Group:
        clone.Placement = transform * clone.Placement
    job.Document.recompute()
    _sync_stock(job)


def create_job(args: cam.CreateCamJob) -> Job:
    from Path.Main import Job as NativeJob
    from Path.Tool import Controller

    document = require_document(args.document_id)
    sources = [
        require_object(document, name)
        for name in (args.object_id, *args.additional_model_ids)
    ]
    for source in sources:
        shape = shape_in_document(source)
        if len(shape.Solids) != 1 or not shape.isValid():
            raise CommandError(
                "invalid_cam_geometry",
                f"{source.Name} must resolve to one valid closed solid.",
            )
    document_files._ensure_idle(document)
    with _active(document), undoable_transaction(document, "Create milling job"):
        job = NativeJob.Create("MillingJob", sources)
        _property(job, "Bool", "CadelaMillingJob", True)
        _configure(job, args)
        for controller in list(job.Tools.Group):
            tool = controller.Tool
            document.removeObject(controller.Name)
            if tool is not None and not tool.InList:
                document.removeObject(tool.Name)
        if args.template_job_id:
            template = _job(cam.JobTarget(args.document_id, args.template_job_id))
            defaults = template.SetupSheet.Proxy
            job.SetupSheet.Proxy.setFromTemplate(
                defaults.templateAttributes(
                    includeOps=defaults.operationsWithSettings()
                )
            )
            for original in template.Tools.Group:
                if hasattr(original, "CadelaToolKind"):
                    copied = Controller.copyTC(original, job)
                    _property(
                        copied, "String", "CadelaToolKind", original.CadelaToolKind
                    )
        job.OrderOutputBy = "Operation"
        job.SplitOutput = False
        if App.GuiUp and job.ViewObject is not None:
            from Path.Main.Gui.Job import ViewProvider

            job.ViewObject.Proxy = ViewProvider(job.ViewObject)
        document.recompute()
    return _job_info(job)


def configure_setup(args: cam.ConfigureCamSetup) -> Job:
    job = _job(args)
    document_files._ensure_idle(job.Document)
    with (
        _active(job.Document),
        undoable_transaction(job.Document, "Configure milling setup"),
    ):
        _configure(job, args)
    return _job_info(job)


def _tool_info(controller: App.DocumentObject) -> Tool:
    bit = controller.Tool
    edge = getattr(bit, "CuttingEdgeHeight", getattr(bit, "CadelaCutLength", 0))
    return {
        "tool_id": controller.Name,
        "tool_number": controller.ToolNumber,
        "kind": controller.CadelaToolKind,
        "diameter_mm": _value(bit.Diameter),
        "cut_length_mm": _value(edge),
        "length_mm": _value(bit.Length),
        "feed_mm_min": controller.HorizFeed.getValueAs("mm/min").Value,
        "plunge_mm_min": controller.VertFeed.getValueAs("mm/min").Value,
        "rapid_mm_min": controller.HorizRapid.getValueAs("mm/min").Value,
        "spindle_rpm": _value(controller.SpindleSpeed),
    }


def add_tool(args: cam.AddCamTool) -> Tool:
    from Path.Tool import Controller
    from Path.Tool.toolbit import ToolBit

    job = _job(args)
    _check_spindle(job, args.spindle_rpm)
    document = job.Document
    document_files._ensure_idle(document)
    if len(job.Tools.Group) >= 32 or any(
        tc.ToolNumber == args.tool_number for tc in job.Tools.Group
    ):
        raise CommandError(
            "cam_tool_number_conflict",
            "Choose an unused number. A job supports up to 32 tools.",
        )
    with _active(document), undoable_transaction(document, "Add milling tool"):
        name, shape = TOOL_SHAPES[args.kind]
        if args.tool_asset_id is not None:
            from Path.Tool.assets import AssetUri
            from Path.Tool.camassets import cam_assets

            asset = cam_assets.get_or_none(
                AssetUri.build(asset_type="toolbit", asset_id=args.tool_asset_id),
                depth=1,
            )
            if asset is None:
                raise CommandError(
                    "cam_tool_asset_not_found",
                    "Select an installed tool bit from list_cam_tool_assets.",
                )
        elif args.tool_bit_path is None:
            asset = ToolBit.from_shape_id(f"{name}.fcstd")
        else:
            asset = ToolBit.from_file(_absolute_path(args.tool_bit_path, (".fctb",)))
        bit = asset.attach_to_doc(doc=document)
        if bit.ShapeType.casefold() != shape:
            raise CommandError(
                "unsupported_cam_tool",
                f"Choose a tool bit with the requested {name} shape.",
            )
        bit.Diameter = f"{args.diameter_mm} mm"
        bit.Length = f"{args.length_mm} mm"
        if hasattr(bit, "CuttingEdgeHeight"):
            bit.CuttingEdgeHeight = f"{args.cut_length_mm} mm"
        else:
            _property(bit, "Float", "CadelaCutLength", args.cut_length_mm)
        if args.kind in ("end_mill", "drill") and hasattr(bit, "ShankDiameter"):
            bit.ShankDiameter = f"{args.diameter_mm} mm"
        controller = Controller.Create(
            f"{args.kind.replace('_', ' ').title()} T{args.tool_number}"
            if args.kind == "drag_knife"
            else f"{name.title()} T{args.tool_number}",
            bit,
            args.tool_number,
        )
        job.Proxy.addToolController(controller)
        _property(controller, "String", "CadelaToolKind", args.kind)
        controller.HorizFeed = f"{args.feed_mm_min} mm/min"
        controller.VertFeed = f"{args.plunge_mm_min} mm/min"
        for axis in ("HorizRapid", "VertRapid"):
            controller.setExpression(axis, None)
            setattr(controller, axis, f"{args.rapid_mm_min} mm/min")
        controller.SpindleSpeed = args.spindle_rpm
        job.CadelaGeneratedRevision = ""
        document.recompute()
        result = _tool_info(controller)
    return result


def _check_spindle(job: App.DocumentObject, rpm: float) -> None:
    limit = getattr(job, "CadelaMaxSpindleRpm", 0)
    if limit and rpm > limit:
        raise CommandError(
            "cam_spindle_limit", f"Tool speed exceeds this setup's {limit} RPM limit."
        )


def _check_operation_tool(
    job: App.DocumentObject, kind: str, tool: App.DocumentObject | None
) -> None:
    allowed = {
        "engrave": ("end_mill", "v_bit"),
        "surface_3d": ("end_mill", "ball_end_mill"),
        "waterline": ("end_mill", "ball_end_mill"),
        "planar_surface": ("end_mill", "ball_end_mill"),
        "rotary_surface": ("ball_end_mill",),
    }.get(kind, (OPERATION_TOOLS.get(kind, "end_mill"),))
    tool_kind = getattr(tool, "CadelaToolKind", "")
    shape = getattr(getattr(tool, "Tool", None), "ShapeType", "").casefold()
    if (
        tool not in job.Tools.Group
        or tool_kind not in allowed
        or shape != TOOL_SHAPES[tool_kind][1]
    ):
        names = " or ".join(item.replace("_", " ") for item in allowed)
        raise CommandError(
            "invalid_cam_tool",
            f"Use a {names} tool from this job for {kind.replace('_', ' ')}.",
        )
    if (
        kind in ("probe", "knife_profile")
        and tool is not None
        and _value(tool.SpindleSpeed) != 0
    ):
        raise CommandError(
            "invalid_cam_tool",
            "Set the non-rotating tool controller to zero spindle speed.",
        )


def _operation_clone(
    job: App.DocumentObject, object_id: str | None
) -> App.DocumentObject:
    for clone in job.Model.Group:
        if object_id is None or job.Proxy.baseObject(job, clone).Name == object_id:
            return clone
    raise CommandError(
        "cam_member_not_found", f"No source model {object_id!r} belongs to this job."
    )


def _faces(clone: App.DocumentObject, kind: str, names: list[str]) -> None:
    import Part

    if kind in cam_3d.ROUGHING | cam_3d.FINISHING | {"rotary_surface"}:
        for name in names:
            require_subelement(clone, name)
        return
    if kind in ("face", "probe", "custom_motion"):
        if names:
            raise CommandError("invalid_cam_face", "Use the full stock for facing.")
        return
    if not names or (
        kind in ("profile", "knife_profile", "helical_bore") and len(names) != 1
    ):
        raise CommandError("invalid_cam_face", "Select the required machining faces.")
    for name in names:
        face = require_subelement(clone, name)
        surface = face.Surface
        if kind in ("drill", "helical_bore", "tapping", "thread_mill"):
            valid = isinstance(surface, Part.Cylinder) and isclose(
                abs(surface.Axis.z), 1.0, abs_tol=TOLERANCE
            )
        else:
            valid = (
                isinstance(surface, Part.Plane)
                and face.normalAt(0, 0).z > 1 - TOLERANCE
            )
        if not valid:
            raise CommandError(
                "invalid_cam_face",
                f"{name} must be a vertical cylinder for drilling or boring, or an upward planar face for facing, pocketing, or profiling.",
            )
        if kind in ("helical_bore", "tapping", "thread_mill"):
            u0, u1, v0, v1 = face.ParameterRange
            u, v = (u0 + u1) / 2, (v0 + v1) / 2
            radial = face.valueAt(u, v) - surface.Center
            radial.z = 0
            if (
                not isclose(u1 - u0, tau, abs_tol=TOLERANCE)
                or face.normalAt(u, v).dot(radial) >= 0
            ):
                raise CommandError(
                    "invalid_cam_face",
                    f"{name} must be a complete internal cylindrical bore wall.",
                )


def _selection(
    clone: App.DocumentObject,
    kind: str,
    faces: list[str],
    edges: list[str],
    whole_model: bool,
) -> None:
    import Part

    if kind == "slot":
        for name in faces or edges:
            require_subelement(clone, name)
        return
    if whole_model:
        if kind == "pocket" and faces:
            _faces(clone, kind, faces)
        return
    if edges:
        selected = [require_subelement(clone, name) for name in edges]
        if kind in EDGE_FINISHING or kind == "from_shape":
            return
        for chain in Part.sortEdges(selected):
            wire = Part.Wire(chain)
            box = wire.BoundBox
            if not wire.isClosed() or box.ZLength > TOLERANCE:
                raise CommandError(
                    "invalid_cam_edge", "Use closed horizontal edge outlines."
                )
        return
    _faces(clone, kind, faces)


def _pocket_floors(clone: App.DocumentObject, final: float) -> list[str]:
    import Part

    shape = clone.Shape
    floors = [
        f"Face{index}"
        for index, face in enumerate(shape.Faces, 1)
        if isinstance(face.Surface, Part.Plane)
        and face.normalAt(0, 0).z > 1 - TOLERANCE
        and isclose(face.CenterOfMass.z, final, abs_tol=TOLERANCE)
        and final < shape.BoundBox.ZMax - TOLERANCE
    ]
    if not floors:
        raise CommandError(
            "invalid_cam_face",
            "Final Z must match an upward pocket floor on the selected model.",
        )
    return floors


def _check_shape_depth(
    clone: App.DocumentObject, names: list[str], final: float
) -> None:
    for name in names:
        box = require_subelement(clone, name).BoundBox
        if box.ZLength > TOLERANCE or not isclose(box.ZMin, final, abs_tol=TOLERANCE):
            raise CommandError(
                "invalid_cam_depth",
                f"{name} must lie in the XY plane at the requested final Z.",
            )


def _depths(
    job: App.DocumentObject,
    clone: App.DocumentObject,
    kind: str,
    names: list[str],
    start: float,
    final: float,
    tool: App.DocumentObject,
    placement=None,
) -> None:
    edge = _tool_info(tool)["cut_length_mm"]
    if kind == "rotary_surface":
        if start - final > edge + TOLERANCE:
            raise CommandError(
                "invalid_cam_depth",
                "Keep radial cut depths within the tool's cutting length.",
            )
        return
    blank = cam_rotary.in_frame(job.Stock, placement).Shape.BoundBox
    stock_top = blank.ZMax
    if (
        not blank.ZMin - TOLERANCE <= final < start <= stock_top + TOLERANCE
        or start - final > edge + TOLERANCE
    ):
        raise CommandError(
            "invalid_cam_depth",
            "Set cut depths within the stock and the tool's cutting length.",
        )
    if kind == "face" and (
        not isclose(start, stock_top, abs_tol=TOLERANCE)
        or not isclose(final, _model_bounds(job, placement).ZMax, abs_tol=TOLERANCE)
    ):
        raise CommandError(
            "invalid_cam_depth",
            "Start facing at the stock top and finish at the model top.",
        )
    if kind in ("pocket", "pocket_shape", "adaptive"):
        for name in names:
            floor = require_subelement(clone, name).CenterOfMass.z
            if final < floor - TOLERANCE:
                raise CommandError(
                    "invalid_cam_depth", f"Final Z would cut below pocket floor {name}."
                )
    if kind == "drill":
        diameter = _value(tool.Tool.Diameter)
        for name in names:
            bore = require_subelement(clone, name).Surface
            if not isclose(2 * bore.Radius, diameter, abs_tol=TOLERANCE):
                raise CommandError(
                    "invalid_cam_tool",
                    f"The drill diameter must match cylindrical face {name}.",
                )
    if kind in ("helical_bore", "tapping", "thread_mill"):
        diameter = _value(tool.Tool.Diameter)
        for name in names:
            face = require_subelement(clone, name)
            bore_diameter = 2 * face.Surface.Radius
            if (kind == "tapping" and diameter <= bore_diameter + TOLERANCE) or (
                kind != "tapping" and diameter >= bore_diameter - TOLERANCE
            ):
                raise CommandError(
                    "invalid_cam_tool",
                    f"The cutter diameter does not fit the pilot bore {name} for this operation.",
                )
            if (
                final < face.BoundBox.ZMin - TOLERANCE
                or final >= face.BoundBox.ZMax - TOLERANCE
            ):
                raise CommandError(
                    "invalid_cam_depth",
                    f"Final Z must enter bore {name} without passing its bottom.",
                )


def set_operation(args: cam.SetCamOperation) -> Operation:
    job = _job(args)
    document = job.Document
    document_files._ensure_idle(document)
    tool = _member(job.Tools, args.tool_id, "tool")
    _check_operation_tool(job, args.kind, tool)
    options = args.three_axis or cam.ThreeAxisOptions()
    planar_strategy = options.planar_strategy or "surface_scan"
    if args.kind in cam_3d.FINISHING:
        cam_3d.check_strategy(
            args.kind,
            options.waterline_algorithm or "drop_cutter",
            planar_strategy,
            adaptive_sampling=options.adaptive_sampling or False,
        )
    op = None
    effective = None
    if args.operation_id is not None:
        effective = cam_dressup.operation_member(job, args.operation_id)
        op, _ = cam_dressup.chain(effective)
        if getattr(op, "CadelaOperationKind", None) != args.kind:
            raise CommandError(
                "invalid_cam_operation", "Choose an operation of the same kind to edit."
            )
    elif len(job.Operations.Group) >= 64:
        raise CommandError(
            "cam_operation_limit", "The job supports up to 64 operations."
        )
    start, final = args.start_z_mm, args.final_z_mm
    if args.kind != "deburr" and (start is None or final is None):
        raise CommandError("invalid_arguments", "Supply start and final Z.")
    if args.kind in cam_3d.FINISHING:
        _check_finish_sampling(
            job,
            options.sample_interval_mm or 1,
            _value(start) - _value(final),
            args.step_down_mm or 0,
            layered=args.kind == "waterline" or planar_strategy != "surface_scan",
        )
    with _active(document), undoable_transaction(document, "Set milling operation"):
        clone = _operation_clone(job, args.object_id)
        placement = cam_rotary.frame(job, args.indexed_tool_axis)
        local = cam_rotary.in_frame(clone, placement)
        _selection(local, args.kind, args.faces, args.edges, args.whole_model)
        if args.rotary_surface:
            cam_rotary.check_surface(
                job,
                args.rotary_surface,
                _value(start),
                _value(final),
                from_faces=bool(args.faces),
            )
        if start is not None and final is not None:
            _depths(job, local, args.kind, args.faces, start, final, tool, placement)
            if args.kind == "from_shape":
                _check_shape_depth(clone, args.faces or args.edges, final)
        if op is None:
            op = _create_operation(job, args.kind)
            _property(op, "String", "CadelaOperationKind", args.kind)
            _property(op, "String", "CadelaReviewedGeometry", "")
        op.ToolController = tool
        cam_rotary.set_frame(job, op, placement)
        if hasattr(op, "Base"):
            names = args.faces or args.edges
            if args.whole_model and args.kind in ("profile", "knife_profile"):
                names = [""]
            if args.whole_model and args.kind == "pocket":
                names = _pocket_floors(local, _value(final))
            if args.whole_model or hasattr(op, "CadelaWholeModel"):
                _property(op, "Bool", "CadelaWholeModel", args.whole_model)
            op.Base = [(clone, names)] if names else []
        op.Active = args.active
        if hasattr(op, "UseStartPoint"):
            op.UseStartPoint = args.start_xy_mm is not None
            if args.start_xy_mm is not None:
                op.StartPoint = App.Vector(*args.start_xy_mm, _value(start))
        if args.kind in ("drill", "tapping"):
            op.Strategy = "Tapping" if args.kind == "tapping" else "Drilling"
            op.PeckEnabled = args.peck_depth_mm is not None
            op.ChipBreakEnabled = args.chip_break
            op.DwellEnabled = args.dwell_s is not None
            op.DwellTime = args.dwell_s or 0
            op.FeedRetractEnabled = args.feed_retract
            if args.peck_depth_mm is not None:
                op.setExpression("PeckDepth", None)
                op.PeckDepth = args.peck_depth_mm
            op.KeepToolDown = False
        elif args.kind == "thread_mill":
            thread = args.thread
            if thread is None:
                raise CommandError("invalid_arguments", "Supply thread dimensions.")
            minor = 2 * require_subelement(clone, args.faces[0]).Surface.Radius
            if thread.major_diameter_mm <= minor + TOLERANCE:
                raise CommandError(
                    "invalid_cam_thread",
                    "The thread major diameter must exceed the pilot bore diameter.",
                )
            op.MinorDiameter = minor
            op.MajorDiameter = thread.major_diameter_mm
            op.Pitch = thread.pitch_mm
            op.TPI = 0
            op.Passes = thread.passes
        elif args.kind == "helical_bore":
            if args.helix_pitch_mm is None or args.helix_pitch_mm <= 0:
                raise CommandError(
                    "invalid_arguments", "Supply a positive helix pitch."
                )
            op.Side = "Inside"
            op.StartAt = "Inside"
            op.RetractFromWall = False
            op.setExpression("HelixMaxPitch", None)
            op.HelixMaxPitch = args.helix_pitch_mm
        elif args.kind in ("profile", "knife_profile"):
            op.processPerimeter = True
            op.processHoles = False
            op.processCircles = False
            op.Side = (args.profile_side or "outside").title()
            if args.kind == "knife_profile":
                op.UseComp = False
        elif args.kind == "slot":
            trim = _value(tool.Tool.Diameter) / 2 if args.faces or args.edges else 0
            op.ExtendPathStart = -trim
            op.ExtendPathEnd = -trim
            if args.slot_points_mm is not None:
                first, second = args.slot_points_mm
                op.CustomPoint1 = App.Vector(*first, _value(start))
                op.CustomPoint2 = App.Vector(*second, _value(start))
            elif not args.faces and not args.edges:
                raise CommandError("invalid_arguments", "Supply slot endpoints.")
        elif args.kind == "deburr":
            if args.chamfer_width_mm is None or args.chamfer_width_mm <= 0:
                raise CommandError(
                    "invalid_arguments", "Supply a positive chamfer width."
                )
            op.Width = args.chamfer_width_mm
        elif args.kind == "planar_surface":
            op.Strategy = "SurfaceScan"
            op.KeepToolDownRatio = 0
        elif args.rotary_surface:
            cam_rotary.configure_surface(
                op, args.rotary_surface, from_faces=bool(args.faces)
            )
        elif args.kind == "probe":
            grid = args.probe_grid
            if (
                grid is None
                or min(grid.columns, grid.rows) < 2
                or not re.fullmatch(r"[A-Za-z0-9_-]{1,60}\.txt", grid.log_name)
            ):
                raise CommandError(
                    "invalid_arguments",
                    "Supply a stock probe grid and a simple .txt log filename.",
                )
            op.PointCountX = grid.columns
            op.PointCountY = grid.rows
            op.OutputFileName = grid.log_name
        if args.facing_pattern is not None:
            op.ClearingPattern = FACING_PATTERNS[args.facing_pattern]
            _property(op, "Bool", "CadelaExplicitFacingPattern", True)
        if args.step_over_percent is not None:
            name = (
                "StepOverPercent"
                if args.kind in cam_3d.ROUGHING | {"adaptive"}
                else "StepOver"
            )
            setattr(op, name, args.step_over_percent)
            _property(op, "Bool", "CadelaExplicitStepOver", True)
        if start is not None and final is not None:
            op.setExpression("StartDepth", None)
            op.setExpression("FinalDepth", None)
            op.StartDepth = start
            op.FinalDepth = final
        if args.step_down_mm is not None:
            depth_prop = "StepDepth" if args.kind == "from_shape" else "StepDown"
            op.setExpression(depth_prop, None)
            setattr(op, depth_prop, args.step_down_mm)
        _heights(job, op)
        if args.kind != "planar_surface":
            cam_3d.configure(op, args.kind, options)
        elif args.three_axis is not None or getattr(op, "CadelaExplicit3D", False):
            cam_3d.configure(op, args.kind, options)
            _property(op, "Bool", "CadelaExplicit3D", True)
        if options.rest_machining and args.active:
            _check_rest_machining(job, op)
        if args.kind == "custom_motion":
            _set_custom_motion(op, args.motion_nc)
            _audit(op)
        op.CadelaReviewedGeometry = _source_revision(job)
        job.CadelaGeneratedRevision = ""
        document.recompute()
    return _operation(effective or op, stale=True)


def _create_operation(job: App.DocumentObject, kind: str) -> App.DocumentObject:
    from PathScripts import PathUtils

    if kind == "custom_motion":
        op = job.Document.addObject("Path::Feature", "CustomMotion")
        for prop, name in (
            ("Link", "ToolController"),
            ("Bool", "Active"),
            ("Distance", "StartDepth"),
            ("Distance", "FinalDepth"),
            ("Distance", "ClearanceHeight"),
            ("Distance", "SafeHeight"),
        ):
            op.addProperty(f"App::Property{prop}", name, "Cadela")
        job.Proxy.addOperation(op)
        return op

    if kind == "from_shape":
        try:
            path_shape = import_module("Path.Op.Gui.PathShape")
        except ImportError as error:
            raise CommandError(
                "cam_operation_unavailable",
                "This FreeCAD build does not provide CAM From Shape.",
            ) from error

        op = job.Document.addObject("Path::FeaturePython", "PathShape")
        job.Proxy.addOperation(op)
        path_shape.ObjectPathShape(op, job)
        path_shape.ViewProviderPathShape(op.ViewObject)
        op.ArcPlane = "XY"
        op.EmitPreamble = False
        op.AbsoluteArcCenter = False
        op.SafetyFinish = True
        op.addProperty("App::PropertyDistance", "FinalDepth", "Cadela")
        return op

    if kind == "v_carve":
        path = import_module("Path")
        if not hasattr(getattr(path, "Voronoi", None), "Diagram"):
            raise CommandError(
                "cam_operation_unavailable",
                "V-carving requires a FreeCAD build with OpenVoronoi.",
            )
    try:
        factory = (
            import_module(".cam_rotary_surface", __package__)
            if kind == "rotary_surface"
            else import_module(f"Path.Op.{FACTORIES[kind]}")
        )
    except ImportError as error:
        raise CommandError(
            "cam_operation_unavailable", f"FreeCAD could not load {kind}: {error}"
        ) from error
    user_input = PathUtils.UserInput
    # FreeCAD's factory can open a tool chooser before the explicit controller is assigned.
    PathUtils.UserInput = None
    try:
        if kind == "rotary_surface":
            return factory.create(job, "RotarySurface")
        return factory.Create(
            "HelicalBore" if kind == "helical_bore" else kind.title(), parentJob=job
        )
    finally:
        PathUtils.UserInput = user_input


def _set_custom_motion(
    op: App.DocumentObject, moves: tuple[cam.Motion, ...] | None
) -> None:
    path = import_module("Path")
    if moves is None:
        raise CommandError("invalid_arguments", "Supply the custom motion moves.")
    commands = []
    for move in moves:
        parameters = {
            axis: value
            for axis, value in zip("XYZ", (move.x, move.y, move.z), strict=True)
            if value is not None
        }
        if move.feed_mm_min is not None:
            parameters["F"] = move.feed_mm_min / 60
        commands.append(path.Command(move.code, parameters))
    op.Path = path.Path(commands)


def _heights(job: App.DocumentObject, op: App.DocumentObject) -> None:
    plane = getattr(op, "Workplane", None)
    top = cam_rotary.in_frame(
        job.Stock, plane.Placement if plane else None
    ).Shape.BoundBox.ZMax
    if op.CadelaOperationKind == "rotary_surface":
        top = cam_rotary.surface_clearance_base(job)
    safe_offset = (
        job.CadelaClearanceOffset
        if op.CadelaOperationKind in ("v_carve", "deburr", "engrave")
        else job.CadelaSafeOffset
    )
    for name, value in (
        ("SafeHeight", top + safe_offset),
        ("ClearanceHeight", top + job.CadelaClearanceOffset),
    ):
        op.setExpression(name, None)
        setattr(op, name, value)
    if hasattr(op, "CollisionAvoidanceStrategy"):
        op.CollisionAvoidanceStrategy = "Clearance Height"
    if hasattr(op, "RetractThreshold"):
        op.setExpression("RetractThreshold", None)
        op.RetractThreshold = 0
    if op.CadelaOperationKind == "drill":
        op.setExpression("PeckRetract", None)
        op.PeckRetract = top + job.CadelaSafeOffset
    if op.CadelaOperationKind in cam_3d.ROUGHING | {"adaptive"}:
        # Native clear links use a constant lift measured from each cutting depth.
        op.LiftDistance = top + job.CadelaSafeOffset - _value(op.FinalDepth)


def _operation(op: App.DocumentObject, *, stale: bool) -> Operation:
    effective = op
    op, layers = cam_dressup.chain(effective)
    base = getattr(op, "Base", [])
    clone = base[0][0] if isinstance(base, list) and base else None
    names = (
        [name for _, names in base for name in names] if isinstance(base, list) else []
    )
    models = getattr(clone, "Objects", [])
    kind = getattr(op, "CadelaOperationKind", "external")
    result: Operation = {
        "operation_id": op.Name,
        "kind": kind,
        "tool_id": getattr(getattr(op, "ToolController", None), "Name", ""),
        "faces": [name for name in names if name.startswith("Face")],
        "command_count": len(effective.Path.Commands)
        if hasattr(effective, "Path")
        else 0,
        "stale": stale,
        "start_z_mm": _value(getattr(op, "StartDepth", 0))
        if kind != "deburr"
        else None,
        "final_z_mm": _value(getattr(op, "FinalDepth", 0))
        if kind != "deburr"
        else None,
        "safe_z_mm": _value(getattr(op, "SafeHeight", 0)),
        "clearance_z_mm": _value(getattr(op, "ClearanceHeight", 0)),
        "active": getattr(op, "Active", False),
        "object_id": models[0].Name if models else None,
    }
    if getattr(op, "PeckEnabled", False):
        result["peck_depth_mm"] = _value(op.PeckDepth)
    if getattr(op, "ChipBreakEnabled", False):
        result["chip_break"] = True
    if getattr(op, "FeedRetractEnabled", False):
        result["feed_retract"] = True
    if getattr(op, "DwellEnabled", False):
        result["dwell_s"] = _value(op.DwellTime)
    if result["kind"] == "thread_mill":
        result["thread"] = {
            "major_diameter_mm": _value(op.MajorDiameter),
            "pitch_mm": _value(op.Pitch),
            "passes": op.Passes,
        }
    if result["kind"] == "deburr":
        result["chamfer_width_mm"] = _value(op.Width)
    if kind == "profile" and op.Side == "Inside":
        result["profile_side"] = "inside"
    if kind == "probe":
        result["probe_grid"] = {
            "columns": op.PointCountX,
            "rows": op.PointCountY,
            "log_name": op.OutputFileName,
        }
    if result["kind"] == "helical_bore":
        result["helix_pitch_mm"] = _value(op.HelixMaxPitch)
    if edges := [name for name in names if name.startswith("Edge")]:
        result["edges"] = edges
    if "" in names or getattr(op, "CadelaWholeModel", False):
        result["whole_model"] = True
    if result["kind"] == "slot":
        result["slot_points_mm"] = (
            _xyz(op.CustomPoint1)[:2],
            _xyz(op.CustomPoint2)[:2],
        )
    if result["kind"] == "face" and (
        op.ClearingPattern != "ZigZag"
        or getattr(op, "CadelaExplicitFacingPattern", False)
    ):
        for key, value in FACING_PATTERNS.items():
            if value == op.ClearingPattern:
                result["facing_pattern"] = key
                break
    if kind in cam_3d.ROUGHING | {"adaptive"}:
        result["step_over_percent"] = _value(op.StepOverPercent)
    elif getattr(op, "CadelaExplicitStepOver", False):
        result["step_over_percent"] = _value(op.StepOver)
    if settings := cam_3d.settings(op, kind):
        result["three_axis"] = settings
    if plane := getattr(op, "Workplane", None):
        result["indexed_tool_axis"] = _xyz(
            plane.Placement.Rotation.multVec(App.Vector(0, 0, 1))
        )
    if kind == "rotary_surface":
        result["rotary_surface"] = asdict(cam_rotary.surface_settings(op))
    if layers:
        result["dressups"] = cam_dressup.settings(layers)
    return result


def _revision(job: App.DocumentObject, source: str) -> str:
    revision_version = cam_revision.version(source)
    legacy = not revision_version
    digest = sha256(source.encode())
    digest.update(
        repr(
            (
                job.Fixtures,
                job.OrderOutputBy,
                job.SplitOutput,
                [
                    cam_revision.placement(clone.Placement, legacy=legacy)
                    for clone in job.Model.Group
                ],
                getattr(job, "CadelaMaxSpindleRpm", 0),
            )
        ).encode()
    )
    digest.update(
        cam_revision.geometry(job.Stock.Shape, revision_version=revision_version)
    )
    for object_id in (*_fixture_ids(job), getattr(job, "CadelaStockObjectId", "")):
        if object_id:
            obj = job.Document.getObject(object_id)
            digest.update(object_id.encode())
            if obj is not None:
                digest.update(
                    cam_revision.geometry(
                        shape_in_document(obj), revision_version=revision_version
                    )
                )
    for tc in job.Tools.Group:
        digest.update(
            repr(_tool_info(tc) if hasattr(tc, "CadelaToolKind") else tc.Name).encode()
        )
        digest.update(repr((tc.SpindleDir, tc.VertRapid)).encode())
    for op in job.Operations.Group:
        digest.update(repr(_operation(op, stale=False)).encode())
        base, layers = cam_dressup.chain(op)
        digest.update(
            repr(
                (
                    getattr(base, "Active", None),
                    getattr(base, "BlockDelete", None),
                    cam_revision.placement(
                        getattr(base, "Placement", None), legacy=legacy
                    ),
                )
            ).encode()
        )
        if plane := getattr(base, "Workplane", None):
            digest.update(
                repr(cam_revision.placement(plane.Placement, legacy=legacy)).encode()
            )
        if hasattr(op, "Path"):
            digest.update(op.Path.toGCode().encode())
        for layer in layers:
            if layer.CadelaDressupKind == "boundary" and layer.Boundary is not None:
                boundary = getattr(layer, "CadelaBoundarySource", layer.Boundary)
                if boundary is not None:
                    digest.update(
                        cam_revision.geometry(
                            shape_in_document(boundary),
                            revision_version=revision_version,
                        )
                    )
            config = [
                (
                    name,
                    (
                        cam_revision.placement(layer.Placement, legacy=legacy)
                        if name == "Placement"
                        else layer.getPropertyByName(name)
                    ),
                )
                for name in sorted(layer.PropertiesList)
                if name
                not in {
                    "Base",
                    "Label",
                    "Label2",
                    "Path",
                    "Proxy",
                    "Visibility",
                    "interpSurface",
                }
            ]
            digest.update(repr((layer.Name, config)).encode())
    return revision_version + digest.hexdigest()


def _geometry_reviewed(
    job: App.DocumentObject, op: App.DocumentObject, source: str
) -> bool:
    if getattr(op, "CadelaOperationKind", None) == "face":
        return True
    revision = getattr(op, "CadelaReviewedGeometry", "")
    return revision == source or (
        bool(revision)
        and cam_revision.version(revision) != cam_revision.version(source)
        and revision
        == _source_revision(job, revision_version=cam_revision.version(revision))
    )


def _stale(
    job: App.DocumentObject,
    seen: frozenset[str] = frozenset(),
    *,
    check_pending: bool = True,
) -> bool:
    generated = job.CadelaGeneratedRevision
    return (
        not generated
        or (check_pending and job.Document.HasPendingTransaction)
        or not _stock_is_current(job, seen)
        or generated
        != _revision(
            job,
            _source_revision(job, revision_version=cam_revision.version(generated)),
        )
    )


def _job_info(job: App.DocumentObject) -> Job:
    stale = _stale(job)
    result: Job = {
        "document_id": job.Document.Name,
        "job_id": job.Name,
        "object_id": _sources(job)[0].Name,
        "object_ids": [obj.Name for obj in _sources(job)],
        "origin_mm": _xyz(job.CadelaOrigin),
        "rotation_deg": job.CadelaRotation,
        "stock_bounds_mm": _bounds(job.Stock.Shape.BoundBox),
        "stale": stale,
        "operations": [_operation(op, stale=stale) for op in job.Operations.Group],
        "tools": [
            _tool_info(tc) for tc in job.Tools.Group if hasattr(tc, "CadelaToolKind")
        ],
        "postprocessors": [*cam_post.CONTROLLERS, *sorted(cam_post.DRAWINGS)],
        "work_offset": next(iter(job.Fixtures), ""),
        "flip_z": getattr(job, "CadelaFlipZ", False),
        "fixture_ids": _fixture_ids(job),
        "stock_object_id": getattr(job, "CadelaStockObjectId", "") or None,
        "max_spindle_rpm": getattr(job, "CadelaMaxSpindleRpm", 0) or None,
    }
    if assigned := cam_machine.assignment(job):
        result["machine_id"] = assigned.machine_id
        result["machine_work_offset"] = assigned.work_offset
        result["work_origin_machine_mm"] = assigned.travel.work_origin_machine_mm
    if rotary := cam_rotary.stock_definition(job):
        result["rotary_stock"] = asdict(rotary)
    return result


def inspect_job(args: cam.InspectCamJob) -> Job:
    return _job_info(_job(args))


def order_operations(args: cam.OrderCamOperations) -> Job:
    job = _job(args)
    current = {cam_dressup.chain(op)[0].Name: op for op in job.Operations.Group}
    if set(current) != set(args.operation_ids) or len(current) != len(
        args.operation_ids
    ):
        raise CommandError(
            "invalid_cam_order", "Supply every operation ID in the job exactly once."
        )
    document_files._ensure_idle(job.Document)
    with (
        _active(job.Document),
        undoable_transaction(job.Document, "Order milling operations"),
    ):
        job.Operations.Group = [current[name] for name in args.operation_ids]
        job.CadelaGeneratedRevision = ""
        job.Document.recompute()
    return _job_info(job)


def _motion(op: App.DocumentObject) -> list[Any]:
    return [command for command in op.Path.Commands if command.Name in MOTION_CODES]


def copy_operation(args: cam.CopyCamOperation) -> Operation:
    job = _job(args)
    document = job.Document
    document_files._ensure_idle(document)
    effective = cam_dressup.operation_member(job, args.operation_id)
    base, _ = cam_dressup.chain(effective)
    if not getattr(base, "CadelaOperationKind", None):
        raise CommandError(
            "invalid_cam_operation",
            "Choose a native operation configured through Cadela.",
        )
    if len(job.Operations.Group) >= 64:
        raise CommandError(
            "cam_operation_limit", "The job supports up to 64 operations."
        )
    with _active(document), undoable_transaction(document, "Copy milling operation"):
        duplicate = document.copyObject(base, False)
        duplicate.Label = f"{base.Label} copy"
        job.Proxy.addOperation(duplicate)
        job.CadelaGeneratedRevision = ""
        document.recompute()
        if "Invalid" in duplicate.State or "Error" in duplicate.State:
            raise CommandError(
                "cam_copy_failed", "FreeCAD could not generate the copied operation."
            )
    return _operation(duplicate, stale=True)


def _is_comment(command: Any) -> bool:
    return command.Name.startswith("(") or (
        not command.Parameters
        and re.fullmatch(r"N\s*\([^\r\n]*\)", command.Name) is not None
    )


def _path_problem(op: App.DocumentObject) -> tuple[int | None, str] | None:
    base, layers = cam_dressup.chain(op)
    kind = getattr(base, "CadelaOperationKind", "")
    custom = kind == "custom_motion"
    if kind == "knife_profile" and [layer.CadelaDressupKind for layer in layers] != [
        "drag_knife"
    ]:
        return None, f"Configure the drag-knife dress-up for {base.Name}."
    commands = op.Path.Commands
    moves = _motion(op)
    if custom and (
        len(commands) > 128
        or any(cmd.Name not in {"G0", "G1"} or cmd.Annotations for cmd in commands)
    ):
        return None, f"{op.Name} contains unsupported custom commands or annotations."
    unsupported = {cmd.Name for cmd in commands if not _is_comment(cmd)} - MOTION_CODES
    if unsupported or not moves or len(commands) > MAX_COMMANDS:
        return (
            None,
            f"{op.Name} generated an empty, oversized, or unsupported path: {sorted(unsupported)}.",
        )
    clearance = _value(base.ClearanceHeight)
    for index in (1, len(moves)):
        move = moves[index - 1]
        if not (
            move.Name == "G0"
            and move.Parameters.get("Z", float("-inf")) >= clearance - TOLERANCE
            and (not custom or set(move.Parameters) == {"Z"})
        ):
            return (
                index,
                f"{op.Name} must approach and end at its clearance height.",
            )
    safe = _value(base.SafeHeight)
    z = clearance
    position: dict[str, float] = {}
    cutting = False
    rotary = kind == "rotary_surface"
    rotary_position: dict[str, float] = {}
    for index, move in enumerate(moves, 1):
        params = move.Parameters
        if not all(isfinite(value) for value in params.values()):
            return index, f"{op.Name} contains nonfinite motion."
        angular = {axis: params[axis] for axis in "ABC" if axis in params}
        if angular and not rotary:
            return index, f"{op.Name} contains unexpected rotary motion."
        if rotary and (
            params.get("Z", z) < _value(base.FinalDepth) - TOLERANCE
            or (
                move.Name == "G0"
                and any(
                    abs(value - rotary_position.get(axis, 0.0)) > TOLERANCE
                    for axis, value in angular.items()
                )
                and min(z, params.get("Z", z)) < safe - TOLERANCE
            )
        ):
            return (
                index,
                f"{op.Name} reaches below its radial floor or rotates rapidly below its safe height.",
            )
        rotary_position.update(angular)
        if custom and (
            not params.keys() & {"X", "Y", "Z"}
            or not params.keys()
            <= ({"X", "Y", "Z", "F"} if move.Name == "G1" else {"X", "Y", "Z"})
            or params.get("Z", z) < _value(base.FinalDepth) - TOLERANCE
            or (
                move.Name == "G1"
                and (position.keys() != {"X", "Y"} or params.get("F", 0) <= 0)
            )
            or (
                move.Name == "G0"
                and params.get("Z", z) < safe - TOLERANCE
                and params.get("Z", z) < z - TOLERANCE
            )
        ):
            return index, f"{op.Name} contains an invalid custom move at line {index}."
        lateral = any(
            axis in params
            and (axis not in position or abs(params[axis] - position[axis]) > TOLERANCE)
            for axis in "XY"
        )
        if (
            move.Name == "G0"
            and lateral
            and (z < safe - TOLERANCE or params.get("Z", z) < safe - TOLERANCE)
        ):
            return (
                index,
                f"{op.Name} move {index} contains a lateral rapid below its safe plane.",
            )
        position.update({axis: params[axis] for axis in "XY" if axis in params})
        if move.Name == "G38.2" and (
            base.CadelaOperationKind != "probe"
            or lateral
            or z < safe - TOLERANCE
            or params.get("Z", z) >= z
            or params.get("F", 0) <= 0
        ):
            return index, f"{op.Name} contains an invalid vertical probe move."
        if move.Name in DRILL_CYCLES:
            retract = params.get("R")
            depth = params.get("Z")
            mode = getattr(move, "Annotations", {}).get("RetractMode", "G98")
            tapping = move.Name in TAP_CYCLES
            if (
                retract is None
                or depth is None
                or (retract < safe - TOLERANCE and (not tapping or mode != "G98"))
                or depth >= retract
                or z < safe - TOLERANCE
                or (
                    move.Name in PECK_CYCLES
                    and not 0 < params.get("Q", 0) < retract - depth
                )
                or (move.Name == "G82" and params.get("P", 0) <= 0)
                or (
                    tapping
                    and (
                        mode != "G98"
                        or min(
                            params.get("F", 0), params.get("S", 0), params.get("P", 0)
                        )
                        <= 0
                    )
                )
            ):
                return (
                    index,
                    f"{op.Name} contains an invalid drill depth, peck distance, or retract.",
                )
            z = retract if mode == "G99" else max(z, retract)
        else:
            z = params.get("Z", z)
        cutting |= move.Name != "G0"
    if not cutting:
        return None, f"{op.Name} has no cutting moves."
    return None


def _audit(op: App.DocumentObject) -> None:
    if (problem := _path_problem(op)) is not None:
        raise CommandError("invalid_cam_path", problem[1])


def _active_operations(job: App.DocumentObject) -> list[App.DocumentObject]:
    return [
        op
        for op in job.Operations.Group
        if getattr(cam_dressup.chain(op)[0], "Active", False)
    ]


def _check_rest_machining(
    job: App.DocumentObject, operation: App.DocumentObject
) -> None:
    predecessors = []
    for path in _active_operations(job):
        base, _ = cam_dressup.chain(path)
        if base == operation:
            break
        predecessors.append(base)
    if not predecessors or any(
        getattr(getattr(base, "ToolController", None), "CadelaToolKind", "")
        not in ("end_mill", "drill")
        for base in predecessors
    ):
        raise CommandError(
            "invalid_cam_rest_machining",
            "Place rest machining after at least one active operation using a cylindrical cutter or drill.",
        )


def _check_finish_sampling(
    job: App.DocumentObject,
    interval: float,
    depth: float,
    step: float,
    *,
    layered: bool,
) -> None:
    if layered and not step > 0:
        raise CommandError("invalid_cam_depth", "Set a positive finishing step down.")
    model = _model_bounds(job)
    levels = max(1, ceil(depth / step)) if layered else 1
    cam_3d.check_sampling(model.XLength, model.YLength, interval, levels=levels)


def generate_paths(args: cam.GenerateCamPaths) -> Job:
    job = _job(args)
    document = job.Document
    document_files._ensure_idle(document)
    operations = _active_operations(job)
    if not operations:
        raise CommandError(
            "empty_cam_job", "Add machining operations before generating paths."
        )
    with _active(document), undoable_transaction(document, "Generate milling paths"):
        for effective in operations:
            op, layers = cam_dressup.chain(effective)
            if kind := getattr(op, "CadelaOperationKind", None):
                _check_operation_tool(job, kind, op.ToolController)
            if getattr(op, "UseRestMachining", False):
                _check_rest_machining(job, op)
            if kind in cam_3d.FINISHING:
                options = cam_3d.settings(op, kind)
                planar_strategy = options.get("planar_strategy", "surface_scan")
                cam_3d.check_strategy(
                    kind,
                    options.get("waterline_algorithm", "drop_cutter"),
                    planar_strategy,
                    adaptive_sampling=options.get("adaptive_sampling", False),
                )
                _check_finish_sampling(
                    job,
                    op.SampleInterval.Value,
                    op.StartDepth.Value - op.FinalDepth.Value,
                    op.StepDown.Value,
                    layered=kind == "waterline" or planar_strategy != "surface_scan",
                )
            for layer in layers:
                cam_dressup.prepare(job, layer)
        document.recompute()
        source = _source_revision(job)
        _sync_stock(job)
        for effective in operations:
            op, layers = cam_dressup.chain(effective)
            kind = getattr(op, "CadelaOperationKind", None)
            if kind is None or getattr(op, "BlockDelete", False):
                raise CommandError(
                    "invalid_cam_operation",
                    f"{op.Name} is outside the supported CAM setup.",
                )
            if not _geometry_reviewed(job, op, source):
                raise CommandError(
                    "stale_cam_geometry",
                    f"Review and reselect the faces for {op.Name} using set_cam_operation.",
                )
            operation = _operation(op, stale=True)
            placement = cam_rotary.frame(job, operation.get("indexed_tool_axis"))
            faces = operation["faces"]
            clone = _operation_clone(job, operation["object_id"])
            local = cam_rotary.in_frame(clone, placement)
            _selection(
                local,
                kind,
                faces,
                operation.get("edges", []),
                operation.get("whole_model", False),
            )
            _check_spindle(job, _value(op.ToolController.SpindleSpeed))
            if kind == "rotary_surface":
                cam_rotary.check_surface(
                    job,
                    cam_rotary.surface_settings(op),
                    _value(op.StartDepth),
                    _value(op.FinalDepth),
                    from_faces=bool(faces) or op.BoundaryFromFaces,
                )
            if kind != "deburr":
                _depths(
                    job,
                    local,
                    kind,
                    faces,
                    _value(op.StartDepth),
                    _value(op.FinalDepth),
                    op.ToolController,
                    placement,
                )
            if kind == "from_shape":
                _check_shape_depth(
                    clone, faces or operation.get("edges", []), _value(op.FinalDepth)
                )
            _heights(job, op)
            op.CadelaReviewedGeometry = source
            op.touch()
            for layer in layers:
                if layer.CadelaDressupKind == "drag_knife":
                    cam_dressup.prepare(job, layer)
                layer.touch()
        if any(
            getattr(cam_dressup.chain(path)[0], "UseRestMachining", False)
            for path in operations
        ):
            for path in operations:
                document.recompute([cam_dressup.chain(path)[0], path], True)
        document.recompute()
        for effective in operations:
            op, layers = cam_dressup.chain(effective)
            if "Invalid" in op.State or "Error" in op.State:
                raise CommandError(
                    "cam_generation_failed", f"FreeCAD could not generate {op.Name}."
                )
            for layer in layers:
                cam_dressup.verify(layer)
            _audit(effective)
        job.CadelaGeneratedRevision = _revision(job, source)
    return _job_info(job)


def inspect_path(args: cam.InspectCamPath) -> PathPage:
    job = _job(args)
    op = cam_dressup.operation_member(job, args.operation_id)
    commands = _motion(op)
    end = args.offset + min(100, max(1, args.limit))
    bounds: Bounds | None = None
    if commands:
        bb = op.Path.BoundBox
        coordinates = {
            axis: [cmd.Parameters[axis] for cmd in commands if axis in cmd.Parameters]
            for axis in "XYZ"
        }
        coordinates["Z"].extend(
            cmd.Parameters["R"]
            for cmd in commands
            if cmd.Name in DRILL_CYCLES and "R" in cmd.Parameters
        )
        if bb.isValid():
            for axis, minimum, maximum in zip(
                "XYZ",
                (bb.XMin, bb.YMin, bb.ZMin),
                (bb.XMax, bb.YMax, bb.ZMax),
                strict=True,
            ):
                coordinates[axis].extend((minimum, maximum))
        x, y, z = (coordinates[axis] for axis in "XYZ")
        if x and y and z:
            bounds = {
                "minimum": (min(x), min(y), min(z)),
                "maximum": (max(x), max(y), max(z)),
            }
    return {
        "operation": _operation(op, stale=_stale(job)),
        "bounds_mm": bounds,
        "total": len(commands),
        "next_offset": end if end < len(commands) else None,
        "moves": [
            {
                "code": cmd.Name,
                "coordinates_mm": {
                    axis: value
                    for axis, value in cmd.Parameters.items()
                    if axis in "XYZIJKRQ"
                },
                "rotary_deg": {
                    axis: value
                    for axis, value in cmd.Parameters.items()
                    if axis in "ABC"
                },
                "feed_mm_min": cmd.Parameters["F"]
                * (cmd.Parameters.get("S", 0) if cmd.Name in TAP_CYCLES else 60)
                if "F" in cmd.Parameters
                else None,
                "dwell_s": cmd.Parameters.get("P")
                if cmd.Name in TAP_CYCLES | {"G82"}
                else None,
            }
            for cmd in commands[args.offset : end]
        ],
    }


def postprocess(args: cam.PostprocessCamJob) -> Program:
    job = _job(args)
    document_files._ensure_idle(job.Document)
    if _stale(job) or not job.Operations.Group:
        raise CommandError(
            "stale_cam_path", "Generate current paths before postprocessing."
        )
    active = {cam_dressup.chain(op)[0].Name: op for op in _active_operations(job)}
    selected = set(args.operation_ids)
    if not active or not selected <= active.keys():
        raise CommandError(
            "invalid_cam_selection", "Select active operations from this setup."
        )
    operations = [op for name, op in active.items() if not selected or name in selected]
    for op in operations:
        _audit(op)
    bases = [cam_dressup.chain(op)[0] for op in operations]
    continuous = [
        base for base in bases if base.CadelaOperationKind == "rotary_surface"
    ]
    indexed = any(getattr(base, "Workplane", None) for base in bases)
    assigned = (
        cam_machine.assignment(job)
        if args.postprocessor not in cam_post.DRAWINGS
        else None
    )
    selected_post = args.postprocessor or (
        assigned.profile.postprocessor if assigned else "linuxcnc"
    )
    result: Program = {
        "path": args.path,
        "size_bytes": 0,
        "postprocessor": selected_post,
        "units": args.units,
        "operation_count": len(operations),
    }
    if selected_post in cam_post.DRAWINGS:
        if continuous or indexed:
            raise CommandError(
                "cam_post_operation", "Rotary paths need a machine post."
            )
        with (
            _active(job.Document),
            _export_file(args.path, (f".{selected_post}",)) as (staged, path),
        ):
            cam_post.write_drawing(selected_post, job, operations, staged)
        result.update(path=str(path), size_bytes=path.stat().st_size)
        return result
    if (continuous or indexed) and (
        assigned is None or assigned.profile.rotary is None
    ):
        raise CommandError(
            "cam_rotary_machine_required", "Assign a rotary machine before posting."
        )
    if continuous and len(continuous) != len(bases):
        raise CommandError(
            "cam_post_operation", "Post continuous rotary passes in a separate program."
        )
    _check_post_selection(job, operations, selected_post, assigned)
    with (
        _active(job.Document),
        _export_file(args.path, cam_post.NC_SUFFIXES) as (staged, path),
    ):
        post = cam_post.controller(job, operations, selected_post, args.units, assigned)
        if any(
            cam_dressup.chain(op)[0].CadelaOperationKind == "knife_profile"
            for op in operations
        ):
            post._machine.postprocessor_properties["pre_tool_change"] = "M5"
        if assigned:
            post.apply_configuration_bundle({})
            post._bundle_applied = True
        else:
            post.apply_configuration_bundle()
        if continuous:
            # FreeCAD's index wrappers would interrupt simultaneous cutting moves.
            post._expand_rotary_move = lambda _postables: None
        _check_custom_post_feeds(operations, args.units, post.values["FEED_PRECISION"])
        sections = post.export2()
        if not sections or len(sections) != 1:
            raise CommandError(
                "cam_post_failed",
                "The postprocessor did not produce one G-code program.",
            )
        program = sections[0][1]
        if assigned and assigned.profile.rotary:
            program = cam_post.initialize_rotary(program, assigned, args.units)
        if args.program_comment is not None:
            if not re.fullmatch(r"[ -~]{1,160}", args.program_comment) or any(
                char in args.program_comment for char in "();"
            ):
                raise CommandError(
                    "invalid_arguments",
                    "Use a single-line CNC comment without delimiters.",
                )
            program = f"(Cadela: {args.program_comment})\n{program}"
        tail = []
        if args.tail_nc is not None:
            tail = args.tail_nc.splitlines()
            if not 1 <= len(tail) <= 8 or any(
                line not in {"M0", "M1", "M5", "M9"}
                and (
                    re.fullmatch(r"G4 P(?:[0-9]+\.?[0-9]*|\.[0-9]+)", line) is None
                    or float(line[4:]) > 60
                )
                for line in tail
            ):
                raise CommandError(
                    "invalid_arguments", "Use only supported non-motion tail lines."
                )
        if args.pause_after is not None:
            tail.append("M1" if args.pause_after == "optional" else "M0")
        if tail or assigned:
            ends = list(
                re.finditer(r"(?m)^[ \t]*(?:N[0-9]+[ \t]+)?M(?:0?2|30)[ \t]*$", program)
            )
            if len(ends) != 1:
                raise CommandError(
                    "cam_post_failed",
                    "Find a program end before inserting supplemental commands.",
                )
            (end,) = ends
            if tail:
                if assigned:
                    tail = cam_post.format_tail(post, tail)
                tail_text = "\n".join(tail)
                program = (
                    f"{program[: end.start()]}{tail_text}\n{program[end.start() :]}"
                )
        cam_post.check_units(program, selected_post, args.units)
        if assigned:
            cam_post.check_modal_output(
                program,
                selected_post,
                args.units,
                assigned,
                continuous_safe_mm=max(
                    max(_value(op.SafeHeight) for op in continuous),
                    cam_rotary.surface_clearance_base(job) + job.CadelaSafeOffset,
                )
                if continuous
                else None,
            )
            if continuous and assigned.profile.rotary:
                letter = assigned.profile.rotary.axes[0].letter.upper()
                program = cam_post.rotary_inverse_feed(program, letter)
            if assigned.profile.rotary and assigned.profile.rotary.wrap == "modulo":
                program = cam_post.wrap_rotary_output(
                    program, assigned.profile.rotary.axes[0].letter.upper()
                )
            result["machine_id"] = assigned.machine_id
        staged.write_text(program, encoding="utf-8", newline="\n")
    result.update(path=str(path), size_bytes=path.stat().st_size)
    return result


def _check_post_selection(
    job: App.DocumentObject,
    operations: list[App.DocumentObject],
    selected: str,
    assigned: cam_machine.Assignment | None,
) -> None:
    from . import cam_review

    if selected not in cam_post.CONTROLLERS or (
        assigned is None and selected != "linuxcnc"
    ):
        raise CommandError(
            "cam_post_unavailable",
            "Select a supported machine profile before posting to this controller.",
        )
    if assigned is None:
        return
    profile = assigned.profile
    cam_post.check_profile(profile)
    if profile.postprocessor != selected:
        raise CommandError(
            "cam_machine_post_mismatch",
            "The requested post differs from the machine's controller.",
        )
    if assigned.work_offset != next(iter(job.Fixtures), ""):
        raise CommandError(
            "cam_machine_offset_stale",
            "Set the machine coordinates of the current work offset again.",
        )
    bases = [cam_dressup.chain(op)[0] for op in operations]
    if (
        selected in cam_post.SINGLE_TOOL
        and len({base.ToolController.ToolNumber for base in bases}) != 1
    ):
        raise CommandError(
            "cam_post_tool_change",
            f"{selected} output supports a single tool per program. Post each tool separately.",
        )
    for base in bases:
        kind = base.CadelaOperationKind
        if (kind == "knife_profile") != (profile.toolhead == "drag_knife"):
            raise CommandError(
                "cam_machine_toolhead", f"The selected toolhead cannot run {base.Name}."
            )
        if kind in {"probe", "thread_mill", "tapping"} and selected != "linuxcnc":
            raise CommandError(
                "cam_post_operation", f"{selected} has not been verified for {kind}."
            )
        rpm = _value(base.ToolController.SpindleSpeed)
        _check_spindle(job, rpm)
        if (
            profile.toolhead == "spindle"
            and kind != "probe"
            and (rpm <= 0 or rpm < (profile.min_spindle_rpm or 0))
        ):
            raise CommandError(
                "cam_spindle_limit",
                f"{base.Name} needs a positive spindle speed within the machine's RPM range.",
            )
        if profile.max_spindle_rpm is not None and rpm > profile.max_spindle_rpm:
            raise CommandError(
                "cam_spindle_limit",
                f"{base.Name} exceeds the machine's {profile.max_spindle_rpm} RPM spindle limit.",
            )
    if profile.rotary is None:
        if any(getattr(base, "Workplane", None) for base in bases):
            raise CommandError(
                "cam_rotary_machine_required",
                "Assign a rotary machine before posting indexed paths.",
            )
        cam_review.check_post_travel(operations, assigned.travel)
    else:
        cam_rotary.check_park(job, assigned)


def _check_custom_post_feeds(
    operations: list[App.DocumentObject], units: str, precision: int
) -> None:
    scale = 60 if units == "mm" else 60 / 25.4
    for path in operations:
        base, _ = cam_dressup.chain(path)
        if base.CadelaOperationKind != "custom_motion":
            continue
        if any(
            move.Name == "G1"
            and float(f"{move.Parameters['F'] * scale:.{precision}f}") == 0
            for move in _motion(path)
        ):
            raise CommandError(
                "cam_post_zero_feed",
                f"A feed in {base.Name} rounds to zero in {units} output. Increase the feed or change units.",
            )
