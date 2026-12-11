from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from importlib import import_module
from itertools import pairwise
from math import asin, ceil, pi, sqrt
from typing import TYPE_CHECKING, Any, TypedDict

import FreeCAD as App

from . import cam, cam_3d, cam_dressup, cam_rotary, document_files
from .native import require_object, undoable_transaction
from .protocol import CommandError
from .protocol import cam as requests

if TYPE_CHECKING:
    import Part

MAX_SWEEPS = 1600
MAX_LAYERED_SWEEPS = 8000
MAX_LAYER_FOOTPRINTS = 100_000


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
    stock_object_id: str
    input_volume_mm3: float
    remaining_volume_mm3: float
    removed_volume_mm3: float
    chord_error_mm: float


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


def _layered_cuts(
    operations: list[LayeredCut],
    top: float,
    error: float,
) -> Iterator[list[Part.Shape]]:
    import Part

    try:
        geometry = import_module("shapely")
        orient = import_module("shapely.geometry.polygon").orient
        union_all = geometry.union_all
    except (ImportError, AttributeError) as cause:
        raise CommandError(
            "unsupported_cam_simulation",
            "Layered stock simulation requires Shapely 2 in FreeCAD.",
        ) from cause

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

    for layer, polygons in sorted(layers.items(), reverse=True):
        z = layer * z_step
        merged = union_all(polygons)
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


def simulate(args: requests.SimulateCamStock) -> StockResult:
    job = cam._job(args)
    document = job.Document
    document_files._ensure_idle(document)
    if cam._stale(job):
        raise CommandError(
            "stale_cam_path", "Generate current paths before simulating stock."
        )
    stock = job.Stock.Shape.copy()
    initial = stock.Volume
    top = stock.BoundBox.ZMax
    fixtures = [
        cam._local_shape(job, require_object(document, name))
        for name in cam._fixture_ids(job)
    ]
    fixture_top = max((fixture.BoundBox.ZMax for fixture in fixtures), default=top)
    operations = cam._active_operations(job)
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
        if cam_rotary.uses_rotary(base):
            raise CommandError(
                "unsupported_cam_simulation",
                f"Stock simulation does not support rotary motion in {base.Name}.",
            )
        if base.ToolController.CadelaToolKind not in (
            "end_mill",
            "ball_end_mill",
            "drill",
        ):
            raise CommandError(
                "unsupported_cam_simulation",
                f"Stock simulation does not support the tool geometry for {base.Name}.",
            )
    layered_count = exact_count = 0
    layered_cuts = []
    for op in operations:
        base, _ = cam_dressup.chain(op)
        radius = cam._value(base.ToolController.Tool.Diameter) / 2
        ball_end = base.ToolController.CadelaToolKind == "ball_end_mill"
        layered = ball_end or base.CadelaOperationKind in cam_3d.ROUGHING | {"adaptive"}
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
            elif (cut := _sweep(start, end, radius, top)) is not None:
                cuts.append(cut)
            envelope = (
                _sweep(start, end, radius, fixture_top, fixture=True)
                if fixtures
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
        if layered:
            layered_cuts.append(LayeredCut(segments, radius, ball_end))
        elif cuts:
            stock = _remove(stock, cuts)
            if stock.isNull() or not stock.Solids:
                break
    if layered_cuts and not stock.isNull() and stock.Solids:
        for batch in _layered_cuts(layered_cuts, top, args.chord_error_mm):
            stock = _remove(stock, batch)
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
    stock = stock.removeSplitter()
    stock.Placement = cam.setup_frame(job) * stock.Placement
    with undoable_transaction(document, "Save simulated milling stock"):
        result = document.addObject("Part::Feature", "RemainingStock")
        result.Label = f"{job.Label} remaining stock"
        result.Shape = stock
        cam._property(result, "String", "CadelaSimulationJob", job.Name)
        cam._property(
            result, "String", "CadelaSimulationRevision", job.CadelaGeneratedRevision
        )
        if result.ViewObject:
            result.ViewObject.Visibility = False
        document.recompute()
    return {
        "document_id": document.Name,
        "job_id": job.Name,
        "stock_object_id": result.Name,
        "input_volume_mm3": initial,
        "remaining_volume_mm3": remaining,
        "removed_volume_mm3": max(0, initial - remaining),
        "chord_error_mm": args.chord_error_mm,
        **comparison,
    }
