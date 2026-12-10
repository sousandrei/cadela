from __future__ import annotations

from collections.abc import Iterator
from importlib import import_module
from itertools import pairwise
from math import asin, ceil, pi, sqrt
from typing import TYPE_CHECKING, Any, TypedDict

import FreeCAD as App

from . import cam, cam_dressup, document_files
from .native import require_object, undoable_transaction
from .protocol import CommandError
from .protocol import cam as requests

if TYPE_CHECKING:
    import Part

MAX_SWEEPS = 1600


class StockResult(TypedDict):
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


def _adaptive_cuts(
    segments: list[tuple[App.Vector, App.Vector]],
    radius: float,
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
            "Adaptive stock simulation requires Shapely 2 in FreeCAD.",
        ) from cause

    z_step = error / 2
    # Quantize upward and inscribe the footprint so the simulation leaves material behind.
    quadrants = max(4, ceil(pi / (8 * asin(sqrt(min(z_step / radius, 1) / 2)))))
    if quadrants > 128:
        raise CommandError(
            "cam_simulation_limit", "Use a larger chord error for this cutter radius."
        )
    layers: dict[float, list[Any]] = {}
    for start, end in segments:
        a, b = (start.x, start.y), (end.x, end.y)
        depth = min(start.z, end.z) if a == b else max(start.z, end.z)
        z = ceil((depth - cam.TOLERANCE) / z_step) * z_step
        if z < top - cam.TOLERANCE:
            centerline = geometry.Point(a) if a == b else geometry.LineString((a, b))
            layers.setdefault(z, []).append(
                centerline.buffer(radius, quad_segs=quadrants)
            )
    if len(layers) > 128:
        raise CommandError(
            "cam_simulation_limit",
            "Use a larger chord error or split the adaptive depth range into setups.",
        )

    for z, polygons in sorted(layers.items(), reverse=True):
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
    for op in operations:
        cam._audit(op)
        base, _ = cam_dressup.chain(op)
        if base.ToolController.CadelaToolKind not in ("end_mill", "drill"):
            raise CommandError(
                "unsupported_cam_simulation",
                f"Cylindrical stock simulation does not support the tool geometry for {base.Name}.",
            )
    count = 0
    for op in operations:
        base, _ = cam_dressup.chain(op)
        radius = cam._value(base.ToolController.Tool.Diameter) / 2
        adaptive = base.CadelaOperationKind == "adaptive"
        segments = []
        cuts = []
        for start, end in _segments(
            op, args.chord_error_mm / 2 if adaptive else args.chord_error_mm
        ):
            count += 1
            if count > MAX_SWEEPS:
                raise CommandError(
                    "cam_simulation_limit",
                    "Use a larger arc chord error or split the machining setup.",
                )
            if adaptive:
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
        batches = (
            _adaptive_cuts(segments, radius, top, args.chord_error_mm)
            if adaptive
            else (cuts,)
        )
        for batch in batches:
            if batch:
                stock = _remove(stock, batch)
            if stock.isNull() or not stock.Solids:
                raise CommandError(
                    "cam_simulation_failed", "The simulation removed the entire blank."
                )
    remaining = stock.Volume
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
    }
