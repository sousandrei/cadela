from __future__ import annotations

from collections.abc import Generator, Iterator
from dataclasses import dataclass
from importlib import import_module
from itertools import pairwise
from logging import getLogger
from math import asin, ceil, pi, sqrt
from typing import TYPE_CHECKING, Any, Literal, TypedDict

import FreeCAD as App

from . import cam, cam_3d, cam_dressup, cam_rotary, cam_rotary_motion, document_files
from .native import require_object, undoable_transaction
from .protocol import CommandError
from .protocol import cam as requests

if TYPE_CHECKING:
    import Part

MAX_SWEEPS = 1600
MAX_LAYERED_SWEEPS = 8000
MAX_LAYER_FOOTPRINTS = 100_000
logger = getLogger(__name__)


@dataclass(frozen=True)
class LayeredCut:
    segments: list[tuple[App.Vector, App.Vector]]
    radius: float
    ball_end: bool


class StockSample(TypedDict):
    xy_mm: tuple[float, float]
    model_z_mm: float | None
    stock_z_mm: float | None
    deviation_mm: float | None


class ModelComparison(TypedDict, total=False):
    excess_volume_mm3: float
    gouge_volume_mm3: float
    gouge_estimate: str
    deviation_samples: list[StockSample]


class StockResult(ModelComparison):
    document_id: str
    job_id: str
    stock_object_id: str | None
    operation_ids: list[str]
    input_volume_mm3: float
    remaining_volume_mm3: float
    removed_volume_mm3: float
    chord_error_mm: float


class SimulationRun(TypedDict):
    document_id: str
    job_id: str
    state: Literal["running", "completed", "cancelled", "failed"]
    phase: str
    result: StockResult | None
    error: str | None


@dataclass
class _Run:
    job: App.DocumentObject
    steps: Generator[str, None, StockResult]
    reply: SimulationRun


_runs: dict[tuple[str, str], _Run] = {}


def _sweep(
    start: App.Vector,
    end: App.Vector,
    radius: float,
    top: float,
    *,
    fixture: bool = False,
) -> Part.Shape | None:
    import Part

    vertical = (
        abs(start.x - end.x) <= cam.TOLERANCE and abs(start.y - end.y) <= cam.TOLERANCE
    )
    z = min(start.z, end.z) if vertical or fixture else max(start.z, end.z)
    height = top - z
    if height <= cam.TOLERANCE:
        return None
    a, b = App.Vector(start.x, start.y, z), App.Vector(end.x, end.y, z)
    heading = b - a
    if heading.Length <= cam.TOLERANCE:
        return Part.makeCylinder(radius, height, a)
    heading.normalize()
    side = App.Vector(-heading.y, heading.x, 0) * radius
    tangent = heading * radius
    edges = [
        Part.makeLine(a + side, b + side),
        Part.Arc(b + side, b + tangent, b - side).toShape(),
        Part.makeLine(b - side, a - side),
        Part.Arc(a - side, a - tangent, a + side).toShape(),
    ]
    return Part.Face(Part.Wire(edges)).extrude(App.Vector(0, 0, height))


def _segments(
    op: App.DocumentObject, chord_error: float
) -> Iterator[tuple[App.Vector, App.Vector]]:
    import Path.Geom

    base, _ = cam_dressup.chain(op)
    position = App.Vector(0, 0, cam._value(base.ClearanceHeight))
    for command in cam._motion(op):
        params = command.Parameters
        endpoint = App.Vector(
            *(params.get(axis, getattr(position, axis.lower())) for axis in "XYZ")
        )
        if command.Name == "G0":
            position = endpoint
            continue
        if command.Name in cam.DRILL_CYCLES:
            retract = App.Vector(endpoint.x, endpoint.y, params["R"])
            yield retract, endpoint
            position = retract
            continue
        if command.Name in ("G2", "G3"):
            edge = Path.Geom.edgeForCmd(command, position)
            if edge is None:
                raise CommandError(
                    "invalid_cam_path", "Cannot simulate an invalid arc."
                )
            points = edge.discretize(Deflection=chord_error)
            yield from pairwise(points)
        else:
            span = endpoint - position
            if (
                abs(span.z) > cam.TOLERANCE
                and App.Vector(span.x, span.y, 0).Length > cam.TOLERANCE
            ):
                # The upper endpoint leaves stock behind rather than cutting deeper than the ramp.
                count = ceil(abs(span.z) / chord_error)
                previous = position
                for step in range(1, count + 1):
                    point = position + span * (step / count)
                    yield previous, point
                    previous = point
            else:
                yield position, endpoint
        position = endpoint


def _remove(stock: Part.Shape, cuts: list[Part.Shape]) -> Part.Shape:
    result = stock.cut(cuts, 1e-7)
    if not result.isNull() and not result.isValid():
        raise CommandError(
            "cam_simulation_failed",
            "The swept tools did not produce valid remaining stock.",
        )
    return result


def _shapely():
    try:
        geometry = import_module("shapely")
    except ImportError as cause:
        raise CommandError(
            "unsupported_cam_simulation",
            "Layered stock simulation requires Shapely 2 in FreeCAD.",
        ) from cause
    if not callable(getattr(geometry, "union_all", None)):
        raise CommandError(
            "unsupported_cam_simulation",
            "Layered stock simulation requires Shapely 2 in FreeCAD.",
        )
    return geometry


def _layered_cuts(
    operations: list[LayeredCut],
    top: float,
    error: float,
) -> Iterator[list[Part.Shape]]:
    geometry = _shapely()

    z_step = error / 2
    layers: dict[int, list[Any]] = {}
    footprints = 0
    for operation in operations:
        radius = operation.radius
        # Quantize upward and inscribe the footprint so the simulation leaves material behind.
        quadrants = max(4, ceil(pi / (8 * asin(sqrt(min(z_step / radius, 1) / 2)))))
        if quadrants > 128:
            raise CommandError(
                "cam_simulation_limit",
                "Use a larger chord error for this cutter radius.",
            )
        for start, end in operation.segments:
            a, b = (start.x, start.y), (end.x, end.y)
            depth = min(start.z, end.z) if a == b else max(start.z, end.z)
            first = ceil((depth - cam.TOLERANCE) / z_step)
            full_width = (
                ceil((depth + radius) / z_step) if operation.ball_end else first
            )
            last = min(full_width, ceil((top - cam.TOLERANCE) / z_step) - 1)
            if last < first:
                continue
            centerline = geometry.Point(a) if a == b else geometry.LineString((a, b))
            for layer in range(first, last + 1):
                height = layer * z_step - depth
                width = radius
                if operation.ball_end and height < radius:
                    # Use the lower cross-section for each strip of the ball tip.
                    width = sqrt(max(0, height * (2 * radius - height)))
                if width > cam.TOLERANCE:
                    layers.setdefault(layer, []).append(
                        centerline.buffer(width, quad_segs=quadrants)
                    )
                    footprints += 1
                if len(layers) > 128 or footprints > MAX_LAYER_FOOTPRINTS:
                    raise CommandError(
                        "cam_simulation_limit",
                        "Use a larger chord error or split the depth range into setups.",
                    )

    yield from _layer_shapes(layers, z_step, top, geometry)


def _layer_shapes(layers, z_step, top, geometry) -> Iterator[list[Part.Shape]]:
    import Part

    orient = import_module("shapely.geometry.polygon").orient
    for layer, polygons in sorted(layers.items(), reverse=True):
        z = layer * z_step
        merged = geometry.union_all(polygons)
        islands = (merged,) if merged.geom_type == "Polygon" else merged.geoms
        cuts = []
        for island in islands:
            polygon = orient(island, sign=1)
            wires = [
                Part.makePolygon([App.Vector(x, y, z) for x, y in ring.coords])
                for ring in (polygon.exterior, *polygon.interiors)
            ]
            cuts.append(Part.Face(wires).extrude(App.Vector(0, 0, top - z)))
        if cuts:
            yield cuts


def _rotary_ball_cuts(
    op, base, axis, stock, radius, error
) -> Iterator[list[Part.Shape]]:
    geometry = _shapely()
    z_step = error / 2
    bounds = stock.BoundBox
    layers: dict[int, list[Any]] = {}
    footprints = 0
    for move in cam_rotary_motion.continuous_moves(
        op,
        cam._value(base.ClearanceHeight),
        axis,
        max(error, radius / 4),
        radius,
        cutting_only=True,
    ):
        if move.rapid:
            continue
        for tip, up in move.poses:
            center = tip + up * radius
            first = ceil(max(bounds.ZMin, center.z - radius) / z_step)
            last = ceil(min(bounds.ZMax, center.z + radius) / z_step) - 1
            point = geometry.Point(center.x, center.y)
            for layer in range(first, last + 1):
                distance = max(
                    abs(layer * z_step - center.z), abs((layer + 1) * z_step - center.z)
                )
                if distance >= radius:
                    continue
                width = sqrt(radius * radius - distance * distance)
                layers.setdefault(layer, []).append(
                    point.buffer(
                        width,
                        quad_segs=max(
                            4,
                            min(
                                64,
                                ceil(pi / (8 * asin(sqrt(min(z_step / width, 1) / 2)))),
                            ),
                        ),
                    )
                )
                footprints += 1
                if len(layers) > 128 or footprints > MAX_LAYER_FOOTPRINTS:
                    raise CommandError(
                        "cam_simulation_limit",
                        "Use a larger chord error or smaller rotary operation.",
                    )
    if layers:
        # Extrude each inscribed slab independently so no cutter sample removes extra stock.
        for layer, polygons in sorted(layers.items(), reverse=True):
            yield from _layer_shapes(
                {layer: polygons}, z_step, (layer + 1) * z_step, geometry
            )


def _surface_height(shape: Part.Shape, x: float, y: float) -> float | None:
    import Part

    if shape.isNull():
        return None
    bounds = shape.BoundBox
    line = Part.makeLine(
        App.Vector(x, y, bounds.ZMin - 1), App.Vector(x, y, bounds.ZMax + 1)
    )
    intersection = shape.section(line)
    return max((vertex.Point.z for vertex in intersection.Vertexes), default=None)


def _deviation_samples(
    model: Part.Shape, stock: Part.Shape, points: tuple[tuple[float, float], ...]
) -> list[StockSample]:
    result: list[StockSample] = []
    for x, y in points:
        expected = _surface_height(model, x, y)
        actual = _surface_height(stock, x, y)
        result.append(
            {
                "xy_mm": (x, y),
                "model_z_mm": expected,
                "stock_z_mm": actual,
                "deviation_mm": actual - expected
                if actual is not None and expected is not None
                else None,
            }
        )
    return result


def _check_revision(job: App.DocumentObject, revision: str) -> None:
    if job.CadelaGeneratedRevision != revision or cam._stale(job):
        raise CommandError(
            "stale_cam_path", "Generate current paths before retrying stock simulation."
        )


def _steps(
    args: requests.SimulateCamStock, job: App.DocumentObject, revision: str
) -> Generator[str, None, StockResult]:
    document = job.Document
    document_files._ensure_idle(document)
    _check_revision(job, revision)
    stock = job.Stock.Shape.copy()
    initial = stock.Volume
    top = stock.BoundBox.ZMax
    fixtures = [
        cam._local_shape(job, require_object(document, name))
        for name in cam._fixture_ids(job)
    ]
    fixture_top = max((fixture.BoundBox.ZMax for fixture in fixtures), default=top)
    operations = cam._active_operations(job)
    if args.through_operation_id is not None:
        for index, effective in enumerate(operations):
            if cam_dressup.chain(effective)[0].Name == args.through_operation_id:
                operations = operations[: index + 1]
                break
        else:
            raise CommandError(
                "invalid_cam_selection", "Select an active operation from this setup."
            )
    operation_ids = [cam_dressup.chain(op)[0].Name for op in operations]
    model = None
    model_in_stock = None
    if args.compare_model or args.deviation_samples_xy_mm:
        first, *others = (clone.Shape for clone in job.Model.Group)
        model = first.fuse(others) if others else first
        if args.compare_model:
            model_in_stock = model.common(stock)
    for op in operations:
        cam._audit(op)
        base, _ = cam_dressup.chain(op)
        if base.ToolController.CadelaToolKind not in (
            "end_mill",
            "ball_end_mill",
            "drill",
        ):
            raise CommandError(
                "unsupported_cam_simulation",
                f"Stock simulation does not support the tool geometry for {base.Name}.",
            )
    yield "reviewing"
    _check_revision(job, revision)
    if fixtures and any(
        cam_rotary.uses_rotary(cam_dressup.chain(op)[0]) for op in operations
    ):
        from . import cam_review
        from .protocol.cam_review import ReviewCamJob

        review = cam_review.review(
            ReviewCamJob(args.document_id, args.job_id), operations=operations
        )
        if finding := next(
            (item for item in review["findings"] if item["fixture_id"]), None
        ):
            raise CommandError("cam_fixture_interference", finding["message"])
        if not review["review_complete"]:
            raise CommandError(
                "cam_simulation_failed",
                "Complete the rotary fixture review before simulating stock.",
            )
    layered_count = exact_count = 0
    layered_cuts = []
    for op in operations:
        yield "cutting"
        _check_revision(job, revision)
        base, _ = cam_dressup.chain(op)
        radius = cam._value(base.ToolController.Tool.Diameter) / 2
        ball_end = base.ToolController.CadelaToolKind == "ball_end_mill"
        layered = ball_end or base.CadelaOperationKind in cam_3d.ROUGHING | {"adaptive"}
        workplane = getattr(base, "Workplane", None)
        plane = App.Placement(workplane.Placement) if workplane else None
        if base.CadelaOperationKind == "rotary_surface":
            definition = cam_rotary.stock_definition(job)
            if (
                definition is None
                or not ball_end
                or cam._tool_info(base.ToolController)["cut_length_mm"] < 2 * radius
            ):
                raise CommandError(
                    "unsupported_cam_simulation",
                    "Use cylindrical stock and a ball-end cutter with at least one diameter of cutting length.",
                )
            for batch in _rotary_ball_cuts(
                op, base, definition.axis, stock, radius, args.chord_error_mm
            ):
                stock = _remove(stock, batch)
                yield "cutting"
                if stock.isNull() or not stock.Solids:
                    break
            if stock.isNull() or not stock.Solids:
                break
            continue
        if plane:
            stock.Placement = plane.inverse() * stock.Placement
        local_top = stock.BoundBox.ZMax if plane else top
        segments = []
        cuts = []
        for start, end in _segments(
            op, args.chord_error_mm / 2 if layered else args.chord_error_mm
        ):
            layered_count += int(layered)
            exact_count += int(not layered or bool(fixtures))
            if exact_count > MAX_SWEEPS or layered_count > MAX_LAYERED_SWEEPS:
                raise CommandError(
                    "cam_simulation_limit",
                    "Use a larger arc chord error or split the machining setup.",
                )
            if layered:
                segments.append((start, end))
            elif (cut := _sweep(start, end, radius, local_top)) is not None:
                cuts.append(cut)
            envelope = (
                _sweep(start, end, radius, fixture_top, fixture=True)
                if fixtures and not plane
                else None
            )
            for fixture in fixtures:
                if (
                    envelope is not None
                    and envelope.BoundBox.intersect(fixture.BoundBox)
                    and envelope.common(fixture).Volume > cam.TOLERANCE
                ):
                    raise CommandError(
                        "cam_fixture_interference",
                        f"{op.Name} cuts into a setup fixture.",
                    )
        if layered and plane:
            for batch in _layered_cuts(
                [LayeredCut(segments, radius, ball_end)], local_top, args.chord_error_mm
            ):
                stock = _remove(stock, batch)
                yield "cutting"
                if stock.isNull() or not stock.Solids:
                    break
        elif layered:
            layered_cuts.append(LayeredCut(segments, radius, ball_end))
        elif cuts:
            stock = _remove(stock, cuts)
        if stock.isNull() or not stock.Solids:
            break
        if plane:
            stock.Placement = plane * stock.Placement
    if layered_cuts and not stock.isNull() and stock.Solids:
        for batch in _layered_cuts(layered_cuts, top, args.chord_error_mm):
            stock = _remove(stock, batch)
            yield "cutting"
            if stock.isNull() or not stock.Solids:
                break
    if stock.isNull() or not stock.Solids:
        raise CommandError(
            "cam_simulation_failed", "The simulation removed the entire blank."
        )
    remaining = stock.Volume
    comparison: ModelComparison = {}
    if model_in_stock is not None:
        overlap = (
            stock.common(model_in_stock).Volume if not model_in_stock.isNull() else 0
        )
        comparison = {
            "excess_volume_mm3": max(0, remaining - overlap),
            "gouge_volume_mm3": max(0, model_in_stock.Volume - overlap),
            "gouge_estimate": "lower_bound_at_sampling_resolution",
        }
    if model is not None and args.deviation_samples_xy_mm:
        comparison["deviation_samples"] = _deviation_samples(
            model, stock, args.deviation_samples_xy_mm
        )
    yield "publishing"
    _check_revision(job, revision)
    stock_id = None
    if args.save_stock:
        stock = stock.removeSplitter()
        stock.Placement = cam.setup_frame(job) * stock.Placement
        with undoable_transaction(document, "Save simulated milling stock"):
            result = document.addObject("Part::Feature", "RemainingStock")
            result.Label = f"{job.Label} remaining stock"
            result.Shape = stock
            cam._property(result, "String", "CadelaSimulationJob", job.Name)
            cam._property(
                result,
                "String",
                "CadelaSimulationRevision",
                job.CadelaGeneratedRevision,
            )
            cam._property(
                result, "StringList", "CadelaSimulationOperations", operation_ids
            )
            if result.ViewObject:
                result.ViewObject.Visibility = False
            document.recompute()
            stock_id = result.Name
    return {
        "document_id": document.Name,
        "job_id": job.Name,
        "stock_object_id": stock_id,
        "operation_ids": operation_ids,
        "input_volume_mm3": initial,
        "remaining_volume_mm3": remaining,
        "removed_volume_mm3": max(0, initial - remaining),
        "chord_error_mm": args.chord_error_mm,
        **comparison,
    }


def simulate(args: requests.SimulateCamStock) -> StockResult:
    job = cam._job(args)
    if (run := _runs.get((args.document_id, args.job_id))) and run.reply[
        "state"
    ] == "running":
        raise CommandError(
            "cam_simulation_busy", "This CAM job already has a running simulation."
        )
    steps = _steps(args, job, job.CadelaGeneratedRevision)
    try:
        while True:
            next(steps)
    except StopIteration as finished:
        return finished.value


def _schedule(key: tuple[str, str], run: _Run) -> None:
    try:
        from PySide6.QtCore import QTimer
    except ImportError:
        from PySide2.QtCore import QTimer

    QTimer.singleShot(10, lambda: _advance(key, run))


def _advance(key: tuple[str, str], run: _Run) -> None:
    if _runs.get(key) is not run or run.reply["state"] != "running":
        return
    try:
        document = App.listDocuments().get(key[0])
        if document is None or document.getObject(key[1]) != run.job:
            raise CommandError(
                "cam_job_missing", "The CAM job was closed during simulation."
            )
        run.reply["phase"] = next(run.steps)
    except StopIteration as finished:
        run.reply.update(state="completed", phase="completed", result=finished.value)
    except CommandError as error:
        run.steps.close()
        run.reply.update(state="failed", phase="failed", error=f"{error.code}: {error}")
    except Exception:
        run.steps.close()
        logger.exception("FreeCAD stock simulation failed")
        run.reply.update(
            state="failed",
            phase="failed",
            error="FreeCAD could not complete the stock simulation.",
        )
    else:
        _schedule(key, run)


def start(args: requests.SimulateCamStock) -> SimulationRun:
    job = cam._job(args)
    document_files._ensure_idle(job.Document)
    if cam._stale(job):
        raise CommandError(
            "stale_cam_path", "Generate current paths before simulating stock."
        )
    key = (args.document_id, args.job_id)
    if any(run.reply["state"] == "running" for run in _runs.values()):
        raise CommandError(
            "cam_simulation_busy", "Wait for the current simulation or cancel it first."
        )
    if len(_runs) >= 32 and key not in _runs:
        del _runs[next(iter(_runs))]
    result: SimulationRun = {
        "document_id": args.document_id,
        "job_id": args.job_id,
        "state": "running",
        "phase": "queued",
        "result": None,
        "error": None,
    }
    run = _Run(job, _steps(args, job, job.CadelaGeneratedRevision), result)
    _schedule(key, run)
    _runs[key] = run
    return result


def _run(args: requests.JobTarget) -> _Run:
    job = cam._job(args)
    run = _runs.get((args.document_id, args.job_id))
    if run is None or run.job != job:
        raise CommandError(
            "cam_simulation_not_found", "Start a stock simulation for this CAM job."
        )
    return run


def status(args: requests.JobTarget) -> SimulationRun:
    return _run(args).reply


def cancel(args: requests.JobTarget) -> SimulationRun:
    run = _run(args)
    if run.reply["state"] == "running":
        run.steps.close()
        run.reply.update(state="cancelled", phase="cancelled")
    return run.reply
