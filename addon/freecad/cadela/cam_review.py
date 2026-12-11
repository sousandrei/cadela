from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, replace
from itertools import pairwise
from math import ceil
from typing import TYPE_CHECKING, Any, TypedDict

import FreeCAD as App

from . import (
    cam,
    cam_dressup,
    cam_machine,
    cam_rotary,
    cam_rotary_motion,
    cam_stock,
    document_files,
)
from .native import require_object
from .protocol import CommandError
from .protocol.cam_review import ReviewCamJob, Travel

if TYPE_CHECKING:
    import Part

Point = tuple[float | None, float | None, float | None]
UNKNOWN_POSITION: Point = (None, None, None)
CHORD_ERROR_MM = 0.05
MAX_FINDINGS = 50
ROTARY_REVIEW_STEP_MM = 0.75


class Finding(TypedDict):
    code: str
    message: str
    operation_id: str | None
    move_index: int | None
    fixture_id: str | None


class TravelLimits(TypedDict):
    minimum_mm: cam.Vector
    maximum_mm: cam.Vector
    work_origin_machine_mm: cam.Vector


class Review(TypedDict):
    document_id: str
    job_id: str
    work_offset: str
    stock_object_id: str | None
    stock_source_job_id: str | None
    path_current: bool
    travel: TravelLimits | None
    travel_checked: bool
    fixtures_checked: bool
    review_complete: bool
    findings: list[Finding]


@dataclass(frozen=True)
class Movement:
    index: int
    start: Point
    end: Point
    retract: float | None
    arc: Part.Edge | None
    final_position: Point


def _finding(
    code: str,
    message: str,
    operation: str | None = None,
    move: int | None = None,
    fixture: str | None = None,
) -> Finding:
    return {
        "code": code,
        "message": message,
        "operation_id": operation,
        "move_index": move,
        "fixture_id": fixture,
    }


def _vector(point: Point) -> App.Vector | None:
    x, y, z = point
    return (
        App.Vector(x, y, z)
        if x is not None and y is not None and z is not None
        else None
    )


def _moves(op: App.DocumentObject, position: Point) -> Iterator[Movement]:
    import Path.Geom

    for index, command in enumerate(cam._motion(op), 1):
        x, y, z = position
        x, y, z = end = (
            command.Parameters.get("X", x),
            command.Parameters.get("Y", y),
            command.Parameters.get("Z", z),
        )
        arc = None
        if command.Name in ("G2", "G3"):
            start = _vector(position)
            arc = Path.Geom.edgeForCmd(command, start) if start is not None else None
            if arc is None:
                raise CommandError(
                    "invalid_cam_path", f"Move {index} has an unresolved arc."
                )
        retract = command.Parameters["R"] if command.Name in cam.DRILL_CYCLES else None
        final_position = end
        if retract is not None:
            mode = getattr(command, "Annotations", {}).get("RetractMode", "G98")
            initial_z = position[2]
            final_z = (
                retract
                if mode == "G99" or initial_z is None
                else max(retract, initial_z)
            )
            final_position = (x, y, final_z)
        yield Movement(index, position, end, retract, arc, final_position)
        position = final_position


def _travel(move: Movement, limits: Travel, name: str) -> Iterator[Finding]:
    box = move.arc.optimalBoundingBox(False, False) if move.arc is not None else None
    for index, axis in enumerate("XYZ"):
        values = [
            value for value in (move.start[index], move.end[index]) if value is not None
        ]
        if box is not None:
            values.extend((getattr(box, f"{axis}Min"), getattr(box, f"{axis}Max")))
        if index == 2 and move.retract is not None:
            values.append(move.retract)
        if not values:
            continue
        zero = limits.work_origin_machine_mm[index]
        for extent, limit, below in (
            (min(values) + zero, limits.minimum_mm[index], True),
            (max(values) + zero, limits.maximum_mm[index], False),
        ):
            if (below and extent < limit - cam.TOLERANCE) or (
                not below and extent > limit + cam.TOLERANCE
            ):
                side = "minimum" if below else "maximum"
                yield _finding(
                    "cam_travel_exceeded",
                    f"Machine {axis} reaches {extent:g} mm beyond the {side} of {limit:g} mm.",
                    name,
                    move.index,
                )


def check_post_travel(operations: list[App.DocumentObject], travel: Travel) -> None:
    position = UNKNOWN_POSITION
    for path in operations:
        for move in _moves(path, position):
            position = move.final_position
            finding = next(_travel(move, travel, path.Name), None)
            if finding is not None:
                raise CommandError(
                    finding["code"],
                    f"{path.Name} move {move.index}: {finding['message']}",
                )


def _segments(move: Movement) -> Iterator[tuple[App.Vector, App.Vector]]:
    start, end = _vector(move.start), _vector(move.end)
    if end is None:
        return
    if move.arc is not None:
        yield from pairwise(move.arc.discretize(Deflection=CHORD_ERROR_MM))
    elif move.retract is not None:
        initial_z = move.start[2]
        approach_z = move.retract if initial_z is None else max(initial_z, move.retract)
        approach = App.Vector(end.x, end.y, approach_z)
        if start is not None:
            raised = App.Vector(start.x, start.y, approach_z)
            if initial_z != approach_z:
                yield start, raised
            yield raised, approach
        yield approach, end
    else:
        yield start or end, end


def _fixture_hits(
    segment: tuple[App.Vector, App.Vector],
    cutter_radius: float,
    fixtures: list[tuple[str, Part.Shape, Any]],
) -> Iterator[str]:
    start, end = segment
    bounds = App.BoundBox(start, end)
    bounds.enlarge(cutter_radius)
    candidates = [
        (name, shape, box.ZMax)
        for name, shape, box in fixtures
        if bounds.XMax > box.XMin
        and bounds.XMin < box.XMax
        and bounds.YMax > box.YMin
        and bounds.YMin < box.YMax
        and min(start.z, end.z) < box.ZMax - cam.TOLERANCE
    ]
    if not candidates:
        return
    sweep = cam_stock._sweep(
        start, end, cutter_radius, max(top for _, _, top in candidates), fixture=True
    )
    if sweep is not None:
        for name, shape, _ in candidates:
            if sweep.common(shape).Volume > cam.TOLERANCE:
                yield name


def _cylinder_hits(poses, radius, length, offset, padding, fixtures) -> set[str]:
    import Part

    hits: set[str] = set()
    for tip, up in poses:
        start = tip + up * (offset - padding)
        height = length + 2 * padding
        bounds = App.BoundBox(start, start + up * height)
        bounds.enlarge(radius + padding)
        candidates = [
            (name, shape)
            for name, shape, box in fixtures
            if name not in hits and bounds.intersect(box)
        ]
        if candidates:
            envelope = Part.makeCylinder(radius + padding, height, start, up)
            hits.update(
                name
                for name, shape in candidates
                if envelope.common(shape).Volume > cam.TOLERANCE
            )
    return hits


def _holder_findings(holder, poses, fixtures, op, index, padding):
    if holder is None:
        return []
    return [
        _finding(
            "cam_holder_collision",
            f"The holder envelope intersects {name or 'the initial stock'}.",
            op,
            index,
            name or None,
        )
        for name in sorted(
            _cylinder_hits(
                poses,
                holder.diameter_mm / 2,
                holder.length_mm,
                holder.tip_to_holder_mm,
                padding,
                fixtures,
            )
        )
    ]


def _continuous_review(
    job, effective, base, assigned, args, fixtures, findings
) -> bool:
    axis = assigned.profile.rotary.axes[0]
    stock_definition = cam_rotary.stock_definition(job)
    if stock_definition is None or stock_definition.axis != axis.letter:
        raise CommandError(
            "cam_rotary_machine_required",
            "The continuous rotary profile must use the stock axis.",
        )
    tool = cam._tool_info(base.ToolController)
    radius = tool["diameter_mm"] / 2
    holder = args.holder
    extent = max(
        tool["length_mm"] + radius,
        holder.tip_to_holder_mm + holder.length_mm + holder.diameter_mm / 2
        if holder
        else 0,
    )
    step = ROTARY_REVIEW_STEP_MM
    stock = job.Stock.Shape
    holder_targets = [*fixtures, ("", stock, stock.BoundBox)] if holder else []
    safe = max(
        cam._value(base.SafeHeight),
        cam_rotary.surface_clearance_base(job) + job.CadelaSafeOffset,
    )
    start = UNKNOWN_POSITION
    for move in cam_rotary_motion.continuous_moves(
        effective,
        cam._value(base.ClearanceHeight),
        axis.letter,
        step if fixtures or holder else None,
        extent if fixtures or holder else 0,
    ):
        end = tuple(move.target)
        if args.travel is not None:
            findings.extend(
                _travel(
                    Movement(move.index, start, end, None, None, end),
                    args.travel,
                    base.Name,
                )
            )
        start = end
        if (
            move.rapid
            and abs(move.angles[1] - move.angles[0]) > cam.TOLERANCE
            and min(move.start.z, move.target.z) < safe - cam.TOLERANCE
        ):
            findings.append(
                _finding(
                    "cam_rotary_clearance",
                    "Rapid rotary travel falls below the fixture clearance plane.",
                    base.Name,
                    move.index,
                )
            )
        if (
            not axis.minimum_deg - cam.TOLERANCE
            <= move.angles[1]
            <= axis.maximum_deg + cam.TOLERANCE
        ):
            findings.append(
                _finding(
                    "cam_rotary_limit",
                    f"{axis.letter.upper()} reaches {move.angles[1]:g}°.",
                    base.Name,
                    move.index,
                )
            )
        if fixtures:
            hits = _cylinder_hits(
                move.poses, radius, tool["length_mm"], 0, step / 2, fixtures
            )
            findings.extend(
                _finding(
                    "cam_fixture_collision",
                    f"The cutter envelope intersects fixture {name}.",
                    base.Name,
                    move.index,
                    name,
                )
                for name in sorted(hits)
            )
        findings.extend(
            _holder_findings(
                holder, move.poses, holder_targets, base.Name, move.index, step / 2
            )
        )
        if len(findings) >= MAX_FINDINGS:
            return False
    return True


def _inspect_paths(
    job: App.DocumentObject,
    args: ReviewCamJob,
    result: Review,
    operations: list[App.DocumentObject] | None = None,
) -> None:
    findings = result["findings"]
    fixtures = []
    for name in cam._fixture_ids(job):
        shape = cam._local_shape(job, require_object(job.Document, name))
        fixtures.append((name, shape, shape.BoundBox))
    sweep_count = 0
    position = UNKNOWN_POSITION
    for effective in cam._active_operations(job) if operations is None else operations:
        base, layers = cam_dressup.chain(effective)
        if (problem := cam._path_problem(effective)) is not None:
            findings.append(
                _finding("invalid_cam_path", problem[1], base.Name, problem[0])
            )
            result["review_complete"] = False
            position = UNKNOWN_POSITION
            continue
        radius = cam._value(base.ToolController.Tool.Diameter) / 2
        if base.CadelaOperationKind == "knife_profile":
            radius = max(radius, layers[0].offset)
        try:
            plane = getattr(base, "Workplane", None)
            mode = getattr(base, "CadelaOperationKind", "")
            rotary = cam_rotary.uses_rotary(base)
            assigned = cam_machine.assignment(job) if rotary else None
            if rotary and (assigned is None or assigned.profile.rotary is None):
                raise CommandError(
                    "cam_rotary_machine_required",
                    "Assign a rotary machine before reviewing the job.",
                )
            if mode == "rotary_surface" and assigned:
                if not _continuous_review(
                    job, effective, base, assigned, args, fixtures, findings
                ):
                    result["review_complete"] = False
                    return
                position = UNKNOWN_POSITION
                continue
            local_fixtures = fixtures
            stock = None
            holder = getattr(args, "holder", None)
            transform = None
            park_z = 0.0
            if plane and assigned and assigned.profile.rotary:
                inverse = plane.Placement.inverse()
                local_fixtures = []
                for name, shape, _ in fixtures:
                    local = shape.copy()
                    local.Placement = inverse * local.Placement
                    local_fixtures.append((name, local, local.BoundBox))
                machine_path, transform = cam_rotary_motion.indexed_path(
                    effective, plane.Placement, assigned
                )
                park_z = (
                    assigned.profile.rotary.park_machine_z_mm
                    - (args.travel or assigned.travel).work_origin_machine_mm[2]
                )
                parked: Point = (position[0], position[1], park_z)
                parked_point = _vector(parked)
                position = (
                    tuple(transform.inverse().multVec(parked_point))
                    if parked_point is not None
                    else UNKNOWN_POSITION
                )
                if args.travel is not None:
                    for move in _moves(machine_path, parked):
                        findings.extend(_travel(move, args.travel, base.Name))
                        if len(findings) >= MAX_FINDINGS:
                            result["review_complete"] = False
                            return
            if holder:
                stock = job.Stock.Shape.copy()
                if plane:
                    stock.Placement = plane.Placement.inverse() * stock.Placement
            holder_targets = (
                [*local_fixtures, ("", stock, stock.BoundBox)]
                if stock is not None
                else []
            )
            for move in _moves(effective, position):
                position = move.final_position
                if args.travel is not None and plane is None:
                    findings.extend(_travel(move, args.travel, base.Name))
                if local_fixtures or holder:
                    hits = set()
                    holder_hits: dict[str | None, Finding] = {}
                    allowance = CHORD_ERROR_MM if move.arc is not None else 0
                    for segment in _segments(move):
                        sweep_count += 1
                        if sweep_count > cam_stock.MAX_SWEEPS:
                            findings.append(
                                _finding(
                                    "cam_review_limit",
                                    "Fixture review reached its sweep limit.",
                                    base.Name,
                                    move.index,
                                )
                            )
                            result["review_complete"] = False
                            return
                        if local_fixtures:
                            hits.update(
                                _fixture_hits(
                                    segment, radius + allowance, local_fixtures
                                )
                            )
                        if holder:
                            start, end = segment
                            steps = max(
                                1, ceil((end - start).Length / ROTARY_REVIEW_STEP_MM)
                            )
                            sweep_count += steps + 1
                            if sweep_count > cam_stock.MAX_SWEEPS:
                                raise CommandError(
                                    "cam_review_limit",
                                    "Holder review reached its sampling limit.",
                                )
                            up = App.Vector(0, 0, 1)
                            poses = [
                                (start + (end - start) * (i / steps), up)
                                for i in range(steps + 1)
                            ]
                            for finding in _holder_findings(
                                holder,
                                poses,
                                holder_targets,
                                base.Name,
                                move.index,
                                ROTARY_REVIEW_STEP_MM / 2 + allowance,
                            ):
                                holder_hits[finding["fixture_id"]] = finding
                    findings.extend(
                        _finding(
                            "cam_fixture_collision",
                            f"The cutter envelope intersects fixture {fixture}.",
                            base.Name,
                            move.index,
                            fixture,
                        )
                        for fixture in sorted(hits)
                    )
                    findings.extend(holder_hits.values())
                if len(findings) >= MAX_FINDINGS:
                    result["review_complete"] = False
                    return
            if transform is not None:
                finished = _vector(position)
                if finished is None:
                    position = UNKNOWN_POSITION
                else:
                    machine_end = transform.multVec(finished)
                    position = (machine_end.x, machine_end.y, park_z)
        except CommandError as error:
            findings.append(_finding(error.code, str(error), base.Name))
            result["review_complete"] = False
            position = UNKNOWN_POSITION
    result["travel_checked"] = result["review_complete"] and args.travel is not None
    result["fixtures_checked"] = result["review_complete"] and bool(fixtures)


def review(
    args: ReviewCamJob, *, operations: list[App.DocumentObject] | None = None
) -> Review:
    job = cam._job(args)
    document_files._ensure_idle(job.Document)
    source = cam._source_revision(job)
    current = not cam._stale(job)
    findings: list[Finding] = []
    if assigned := cam_machine.assignment(job):
        if assigned.work_offset != next(iter(job.Fixtures), ""):
            findings.append(
                _finding(
                    "cam_machine_offset_stale",
                    "Set the machine coordinates of the current work offset again.",
                )
            )
        else:
            if args.travel is None:
                args = replace(args, travel=assigned.travel)
            if assigned.profile.rotary and args.travel is not None:
                try:
                    cam_rotary.check_park(job, replace(assigned, travel=args.travel))
                except CommandError as error:
                    findings.append(_finding(error.code, str(error)))
    active = cam._active_operations(job) if operations is None else operations
    if not active:
        findings.append(
            _finding(
                "empty_cam_job", "Add an active operation before reviewing this setup."
            )
        )
    if not cam._stock_is_current(job):
        findings.append(
            _finding(
                "stale_cam_stock",
                "Regenerate and simulate the preceding setup, then select its current stock.",
            )
        )
    for effective in active:
        op, _ = cam_dressup.chain(effective)
        if not cam._geometry_reviewed(job, op, source):
            findings.append(
                _finding(
                    "stale_cam_geometry",
                    "Review the selected faces before regenerating paths.",
                    op.Name,
                )
            )
    if not current and not findings:
        findings.append(
            _finding(
                "stale_cam_path",
                "Generate paths for the current model, stock, and operation settings.",
            )
        )
    try:
        cam._stock_checks(job)
    except CommandError as error:
        if not any(item["code"] == error.code for item in findings):
            findings.append(_finding(error.code, str(error)))
    stock_id = getattr(job, "CadelaStockObjectId", "")
    stock = job.Document.getObject(stock_id) if stock_id else None
    result: Review = {
        "document_id": job.Document.Name,
        "job_id": job.Name,
        "work_offset": next(iter(job.Fixtures), ""),
        "stock_object_id": stock_id or None,
        "stock_source_job_id": getattr(stock, "CadelaSimulationJob", "") or None,
        "path_current": current,
        "travel": {
            "minimum_mm": args.travel.minimum_mm,
            "maximum_mm": args.travel.maximum_mm,
            "work_origin_machine_mm": args.travel.work_origin_machine_mm,
        }
        if args.travel is not None
        else None,
        "travel_checked": False,
        "fixtures_checked": False,
        "review_complete": current and not findings,
        "findings": findings,
    }
    if result["review_complete"]:
        _inspect_paths(job, args, result, active)
    del findings[MAX_FINDINGS:]
    return result
