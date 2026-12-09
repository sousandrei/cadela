from __future__ import annotations

import re
from collections.abc import Generator
from contextlib import contextmanager
from hashlib import sha256
from importlib import import_module
from importlib.util import find_spec
from math import isclose, isfinite
from typing import Any, TypedDict

import FreeCAD as App

from . import document_files
from .interchange import _export_file
from .native import (
    require_document,
    require_object,
    require_subelement,
    shape_in_document,
    undoable_transaction,
)
from .protocol import CommandError, cam

Vector = tuple[float, float, float]
MOTION_CODES = {"G0", "G1", "G2", "G3", "G81"}
FACTORIES = {
    "face": "MillFacing",
    "drill": "Drilling",
    "pocket": "Pocket",
    "profile": "Profile",
}
POSTS = ("linuxcnc",)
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


class Operation(TypedDict):
    operation_id: str
    kind: str
    tool_id: str
    faces: list[str]
    command_count: int
    stale: bool
    start_z_mm: float
    final_z_mm: float
    safe_z_mm: float
    clearance_z_mm: float


class Job(TypedDict):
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


class Move(TypedDict):
    code: str
    coordinates_mm: dict[str, float]
    feed_mm_min: float | None


class PathPage(TypedDict):
    operation: Operation
    bounds_mm: Bounds | None
    total: int
    next_offset: int | None
    moves: list[Move]


class Program(TypedDict):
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
    if not getattr(obj, "CadelaMillingJob", False) or len(obj.Model.Group) != 1:
        raise CommandError(
            "invalid_cam_job", "Choose a Cadela milling job with one source model."
        )
    return obj


def _member(group: Any, object_id: str, label: str) -> App.DocumentObject:
    for obj in group.Group:
        if obj.Name == object_id:
            return obj
    raise CommandError(
        "cam_member_not_found", f"No {label} {object_id!r} belongs to this job."
    )


def _source_revision(job: App.DocumentObject) -> str:
    model = shape_in_document(_source(job))
    return sha256(model.exportBrepToString().encode()).hexdigest()


def _source(job: App.DocumentObject) -> App.DocumentObject:
    return job.Proxy.baseObject(job, job.Model.Group[0])


def _stock_target(job: App.DocumentObject) -> tuple[App.Vector, App.Vector]:
    clone = job.Model.Group[0]
    bb = clone.Shape.BoundBox
    side = job.CadelaStockSide
    top = job.CadelaStockTop
    origin = App.Vector(bb.XMin - side, bb.YMin - side, bb.ZMin)
    extent = App.Vector(bb.XLength + 2 * side, bb.YLength + 2 * side, bb.ZLength + top)
    return origin, extent


def _sync_stock(job: App.DocumentObject) -> None:
    origin, extent = _stock_target(job)
    stock = job.Stock
    stock.Placement = App.Placement(origin, App.Rotation())
    stock.Length, stock.Width, stock.Height = _xyz(extent)
    job.Document.recompute()


def create_job(args: cam.CreateCamJob) -> Job:
    from Path.Main import Job as NativeJob
    from Path.Main import Stock

    document = require_document(args.document_id)
    source = require_object(document, args.object_id)
    shape = shape_in_document(source)
    if len(shape.Solids) != 1 or not shape.isValid():
        raise CommandError("invalid_cam_geometry", "Choose one valid closed solid.")
    document_files._ensure_idle(document)
    with _active(document), undoable_transaction(document, "Create milling job"):
        job = NativeJob.Create("MillingJob", [source])
        _property(job, "Bool", "CadelaMillingJob", True)
        _property(job, "Vector", "CadelaOrigin", App.Vector(*args.origin_mm))
        _property(job, "Float", "CadelaRotation", args.rotation_deg)
        _property(job, "Float", "CadelaStockSide", args.stock_side_mm)
        _property(job, "Float", "CadelaStockTop", args.stock_top_mm)
        _property(job, "Float", "CadelaSafeOffset", args.safe_above_stock_mm)
        _property(job, "Float", "CadelaClearanceOffset", args.clearance_above_stock_mm)
        _property(job, "String", "CadelaGeneratedRevision", "")
        frame = App.Placement(
            job.CadelaOrigin, App.Rotation(App.Vector(0, 0, 1), args.rotation_deg)
        )
        clone = job.Model.Group[0]
        clone.Placement = frame.inverse() * clone.Placement
        document.recompute()
        origin, extent = _stock_target(job)
        stock = job.Stock
        job.Stock = Stock.CreateBox(job, extent, App.Placement(origin, App.Rotation()))
        document.removeObject(stock.Name)
        for controller in list(job.Tools.Group):
            tool = controller.Tool
            document.removeObject(controller.Name)
            if tool is not None and not tool.InList:
                document.removeObject(tool.Name)
        job.Fixtures = ["G54"]
        job.OrderOutputBy = "Operation"
        job.SplitOutput = False
        if App.GuiUp and job.ViewObject is not None:
            from Path.Main.Gui.Job import ViewProvider

            job.ViewObject.Proxy = ViewProvider(job.ViewObject)
        document.recompute()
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
        name = "drill" if args.kind == "drill" else "endmill"
        bit = ToolBit.from_shape_id(f"{name}.fcstd").attach_to_doc(doc=document)
        bit.Diameter = f"{args.diameter_mm} mm"
        bit.Length = f"{args.length_mm} mm"
        if hasattr(bit, "CuttingEdgeHeight"):
            bit.CuttingEdgeHeight = f"{args.cut_length_mm} mm"
        else:
            _property(bit, "Float", "CadelaCutLength", args.cut_length_mm)
        if hasattr(bit, "ShankDiameter"):
            bit.ShankDiameter = f"{args.diameter_mm} mm"
        controller = Controller.Create(
            f"{name.title()} T{args.tool_number}", bit, args.tool_number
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


def _faces(job: App.DocumentObject, kind: str, names: list[str]) -> None:
    import Part

    if kind == "face":
        if names:
            raise CommandError("invalid_cam_face", "Use the full stock for facing.")
        return
    if not names or (kind == "profile" and len(names) != 1):
        raise CommandError("invalid_cam_face", "Select the required machining faces.")
    clone = job.Model.Group[0]
    for name in names:
        face = require_subelement(clone, name)
        surface = face.Surface
        if kind == "drill":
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
                f"{name} must be a vertical cylinder for drilling or an upward planar face for milling.",
            )


def _depths(
    job: App.DocumentObject,
    kind: str,
    names: list[str],
    start: float,
    final: float,
    tool: App.DocumentObject,
) -> None:
    clone = job.Model.Group[0]
    bb = clone.Shape.BoundBox
    stock_top = bb.ZMax + job.CadelaStockTop
    edge = _tool_info(tool)["cut_length_mm"]
    if (
        not bb.ZMin - TOLERANCE <= final < start <= stock_top + TOLERANCE
        or start - final > edge + TOLERANCE
    ):
        raise CommandError(
            "invalid_cam_depth",
            "Set cut depths within the stock and the tool's cutting length.",
        )
    if kind == "face" and (
        not isclose(start, stock_top, abs_tol=TOLERANCE)
        or not isclose(final, bb.ZMax, abs_tol=TOLERANCE)
    ):
        raise CommandError(
            "invalid_cam_depth",
            "Start facing at the stock top and finish at the model top.",
        )
    if kind == "pocket":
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


def set_operation(args: cam.SetCamOperation) -> Operation:
    job = _job(args)
    document = job.Document
    document_files._ensure_idle(document)
    tool = _member(job.Tools, args.tool_id, "tool")
    if (args.kind == "drill" and tool.CadelaToolKind != "drill") or (
        args.kind != "drill" and tool.CadelaToolKind != "end_mill"
    ):
        raise CommandError(
            "invalid_cam_tool",
            "Choose a drill for drilling or an end mill for milling.",
        )
    op = None
    if args.operation_id is not None:
        op = _member(job.Operations, args.operation_id, "operation")
        if getattr(op, "CadelaOperationKind", None) != args.kind:
            raise CommandError(
                "invalid_cam_operation", "Choose an operation of the same kind to edit."
            )
    elif len(job.Operations.Group) >= 64:
        raise CommandError(
            "cam_operation_limit", "The job supports up to 64 operations."
        )
    with _active(document), undoable_transaction(document, "Set milling operation"):
        _faces(job, args.kind, args.faces)
        _depths(job, args.kind, args.faces, args.start_z_mm, args.final_z_mm, tool)
        if op is None:
            op = _create_operation(job, args.kind)
            _property(op, "String", "CadelaOperationKind", args.kind)
            _property(op, "String", "CadelaReviewedGeometry", "")
        op.ToolController = tool
        if args.faces:
            op.Base = [(job.Model.Group[0], args.faces)]
        if args.kind == "drill":
            op.Strategy = "Drilling"
            op.PeckEnabled = False
            op.KeepToolDown = False
        elif args.kind == "profile":
            op.processPerimeter = True
            op.processHoles = False
            op.processCircles = False
            op.Side = "Outside"
        elif args.kind == "pocket":
            op.UseRestMachining = False
        op.setExpression("StartDepth", None)
        op.setExpression("FinalDepth", None)
        op.StartDepth = args.start_z_mm
        op.FinalDepth = args.final_z_mm
        if args.step_down_mm is not None:
            op.setExpression("StepDown", None)
            op.StepDown = args.step_down_mm
        _heights(job, op)
        op.CadelaReviewedGeometry = _source_revision(job)
        job.CadelaGeneratedRevision = ""
        document.recompute()
    return _operation(op, stale=True)


def _create_operation(job: App.DocumentObject, kind: str) -> App.DocumentObject:
    from PathScripts import PathUtils

    factory = import_module(f"Path.Op.{FACTORIES[kind]}")
    user_input = PathUtils.UserInput
    # FreeCAD's factory can open a tool chooser before the explicit controller is assigned.
    PathUtils.UserInput = None
    try:
        return factory.Create(kind.title(), parentJob=job)
    finally:
        PathUtils.UserInput = user_input


def _heights(job: App.DocumentObject, op: App.DocumentObject) -> None:
    top = job.Model.Group[0].Shape.BoundBox.ZMax + job.CadelaStockTop
    for name, value in (
        ("SafeHeight", top + job.CadelaSafeOffset),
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


def _operation(op: App.DocumentObject, *, stale: bool) -> Operation:
    return {
        "operation_id": op.Name,
        "kind": getattr(op, "CadelaOperationKind", "external"),
        "tool_id": getattr(getattr(op, "ToolController", None), "Name", ""),
        "faces": [face for _, faces in getattr(op, "Base", []) for face in faces],
        "command_count": len(op.Path.Commands) if hasattr(op, "Path") else 0,
        "stale": stale,
        "start_z_mm": _value(getattr(op, "StartDepth", 0)),
        "final_z_mm": _value(getattr(op, "FinalDepth", 0)),
        "safe_z_mm": _value(getattr(op, "SafeHeight", 0)),
        "clearance_z_mm": _value(getattr(op, "ClearanceHeight", 0)),
    }


def _revision(job: App.DocumentObject, source: str) -> str:
    digest = sha256(source.encode())
    digest.update(
        repr(
            (
                job.Fixtures,
                job.OrderOutputBy,
                job.SplitOutput,
                job.Model.Group[0].Placement,
            )
        ).encode()
    )
    digest.update(job.Stock.Shape.exportBrepToString().encode())
    for tc in job.Tools.Group:
        digest.update(
            repr(_tool_info(tc) if hasattr(tc, "CadelaToolKind") else tc.Name).encode()
        )
        digest.update(repr((tc.SpindleDir, tc.VertRapid)).encode())
    for op in job.Operations.Group:
        digest.update(repr(_operation(op, stale=False)).encode())
        digest.update(
            repr(
                tuple(
                    getattr(op, name, None)
                    for name in ("Active", "BlockDelete", "Workplane", "Placement")
                )
            ).encode()
        )
        if hasattr(op, "Path"):
            digest.update(op.Path.toGCode().encode())
    return digest.hexdigest()


def _stale(job: App.DocumentObject) -> bool:
    generated = job.CadelaGeneratedRevision
    return (
        not generated
        or job.Document.HasPendingTransaction
        or generated != _revision(job, _source_revision(job))
    )


def _job_info(job: App.DocumentObject) -> Job:
    stale = _stale(job)
    return {
        "document_id": job.Document.Name,
        "job_id": job.Name,
        "object_id": _source(job).Name,
        "origin_mm": _xyz(job.CadelaOrigin),
        "rotation_deg": job.CadelaRotation,
        "stock_bounds_mm": _bounds(job.Stock.Shape.BoundBox),
        "stale": stale,
        "operations": [_operation(op, stale=stale) for op in job.Operations.Group],
        "tools": [
            _tool_info(tc) for tc in job.Tools.Group if hasattr(tc, "CadelaToolKind")
        ],
        "postprocessors": list(POSTS),
    }


def inspect_job(args: cam.InspectCamJob) -> Job:
    return _job_info(_job(args))


def order_operations(args: cam.OrderCamOperations) -> Job:
    job = _job(args)
    current = {op.Name: op for op in job.Operations.Group}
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


def _audit(op: App.DocumentObject) -> None:
    commands = op.Path.Commands
    moves = _motion(op)
    unsupported = {
        cmd.Name for cmd in commands if not cmd.Name.startswith("(")
    } - MOTION_CODES
    if unsupported or not moves or len(commands) > MAX_COMMANDS:
        raise CommandError(
            "invalid_cam_path",
            f"{op.Name} generated an empty, oversized, or unsupported path: {sorted(unsupported)}.",
        )
    clearance = _value(op.ClearanceHeight)
    for move in (moves[0], moves[-1]):
        if not (
            move.Name == "G0"
            and move.Parameters.get("Z", float("-inf")) >= clearance - TOLERANCE
        ):
            raise CommandError(
                "invalid_cam_path",
                f"{op.Name} must approach and end at its clearance height.",
            )
    safe = _value(op.SafeHeight)
    z = clearance
    position: dict[str, float] = {}
    cutting = False
    for index, move in enumerate(moves, 1):
        params = move.Parameters
        if not all(isfinite(value) for value in params.values()):
            raise CommandError(
                "invalid_cam_path", f"{op.Name} contains nonfinite motion."
            )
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
            raise CommandError(
                "invalid_cam_path",
                f"{op.Name} move {index} contains a lateral rapid below its safe plane.",
            )
        position.update({axis: params[axis] for axis in "XY" if axis in params})
        if move.Name == "G81":
            z = params.get("R", z)
            if z < safe - TOLERANCE:
                raise CommandError(
                    "invalid_cam_path",
                    f"{op.Name} has a drilling retract below its safe plane.",
                )
        else:
            z = params.get("Z", z)
        cutting |= move.Name != "G0"
    if not cutting:
        raise CommandError("invalid_cam_path", f"{op.Name} has no cutting moves.")


def generate_paths(args: cam.GenerateCamPaths) -> Job:
    job = _job(args)
    document = job.Document
    document_files._ensure_idle(document)
    operations = job.Operations.Group
    if not operations:
        raise CommandError(
            "empty_cam_job", "Add machining operations before generating paths."
        )
    with _active(document), undoable_transaction(document, "Generate milling paths"):
        document.recompute()
        source = _source_revision(job)
        _sync_stock(job)
        for op in operations:
            kind = getattr(op, "CadelaOperationKind", None)
            if kind is None or not op.Active or op.Workplane or op.BlockDelete:
                raise CommandError(
                    "invalid_cam_operation",
                    f"{op.Name} is outside the supported three-axis setup.",
                )
            if kind != "face" and op.CadelaReviewedGeometry != source:
                raise CommandError(
                    "stale_cam_geometry",
                    f"Review and reselect the faces for {op.Name} using set_cam_operation.",
                )
            faces = _operation(op, stale=True)["faces"]
            _faces(job, kind, faces)
            _depths(
                job,
                kind,
                faces,
                _value(op.StartDepth),
                _value(op.FinalDepth),
                op.ToolController,
            )
            _heights(job, op)
            op.touch()
        document.recompute()
        for op in operations:
            if "Invalid" in op.State or "Error" in op.State:
                raise CommandError(
                    "cam_generation_failed", f"FreeCAD could not generate {op.Name}."
                )
            _audit(op)
        job.CadelaGeneratedRevision = _revision(job, source)
    return _job_info(job)


def inspect_path(args: cam.InspectCamPath) -> PathPage:
    job = _job(args)
    op = _member(job.Operations, args.operation_id, "operation")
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
            if cmd.Name == "G81" and "R" in cmd.Parameters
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
                    if axis in "XYZIJKR"
                },
                "feed_mm_min": cmd.Parameters["F"] * 60
                if "F" in cmd.Parameters
                else None,
            }
            for cmd in commands[args.offset : end]
        ],
    }


def postprocess(args: cam.PostprocessCamJob) -> Program:
    from Machine.models.machine import Machine, OutputUnits
    from Path.Post.scripts.linuxcnc_post import Linuxcnc

    job = _job(args)
    document_files._ensure_idle(job.Document)
    if _stale(job) or not job.Operations.Group:
        raise CommandError(
            "stale_cam_path", "Generate current paths before postprocessing."
        )
    for op in job.Operations.Group:
        _audit(op)
    with (
        _active(job.Document),
        _export_file(args.path, (".ngc", ".nc")) as (staged, path),
    ):
        post = Linuxcnc(job)
        post._machine = Machine.create_3axis_config()
        post._machine.output.units = (
            OutputUnits.METRIC if args.units == "mm" else OutputUnits.IMPERIAL
        )
        post.apply_configuration_bundle()
        sections = post.export2()
        if not sections or len(sections) != 1:
            raise CommandError(
                "cam_post_failed",
                "The postprocessor did not produce one G-code program.",
            )
        program = sections[0][1]
        units = re.findall(r"(?m)^[^;(\r\n]*?\b(G20|G21)\b", program)
        expected = "G21" if args.units == "mm" else "G20"
        if not units or set(units) != {expected}:
            raise CommandError(
                "cam_post_failed", "Posted units do not match the requested units."
            )
        staged.write_text(program, encoding="utf-8", newline="\n")
    return {
        "path": str(path),
        "size_bytes": path.stat().st_size,
        "postprocessor": args.postprocessor,
        "units": args.units,
        "operation_count": len(job.Operations.Group),
    }
