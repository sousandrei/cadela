from __future__ import annotations

from collections.abc import Iterator
from itertools import pairwise
from math import ceil
from typing import TYPE_CHECKING, TypedDict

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
        if base.CadelaOperationKind == "adaptive":
            raise CommandError(
                "unsupported_cam_simulation",
                "Adaptive clearing is unavailable in the swept-stock simulator. Inspect the native path or simulate in FreeCAD.",
            )
        if base.ToolController.CadelaToolKind not in ("end_mill", "drill"):
            raise CommandError(
                "unsupported_cam_simulation",
                f"Cylindrical stock simulation does not support the tool geometry for {base.Name}.",
            )
    count = 0
    for op in operations:
        base, _ = cam_dressup.chain(op)
        radius = cam._value(base.ToolController.Tool.Diameter) / 2
        cuts = []
        for start, end in _segments(op, args.chord_error_mm):
            count += 1
            if count > MAX_SWEEPS:
                raise CommandError(
                    "cam_simulation_limit",
                    "Use a larger arc chord error or split the machining setup.",
                )
            cut = _sweep(start, end, radius, top)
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
            if cut is not None:
                cuts.append(cut)
        if cuts:
            stock = _remove(stock, cuts)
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
