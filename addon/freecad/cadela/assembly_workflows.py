from __future__ import annotations

import csv
from importlib import import_module
from itertools import pairwise
from math import radians
from typing import TypedDict

import FreeCAD as App
import FreeCADGui as Gui

from . import assembly as native
from .interchange import ExportedFile, _export_file, _regular_file_size
from .measurement import Clearance, measure_clearance
from .native import (
    ObjectIdentity,
    object_identity,
    require_object,
    undoable_transaction,
)
from .protocol import CommandError
from .protocol import assembly_workflows as requests
from .protocol.components import MeasureClearance


class JointPose(TypedDict):
    joint_id: str
    position_mm: float
    angle_deg: float


class MotionFrame(TypedDict):
    fraction: float
    joints: list[JointPose]
    clearances: list[Clearance]


class AssemblyMotionStudy(TypedDict):
    document_id: str
    assembly_id: str
    driver_joint_id: str
    applied: bool
    frames: list[MotionFrame]


class BomRow(TypedDict):
    source: ObjectIdentity
    quantity: int


class AssemblyBom(TypedDict):
    document_id: str
    assembly_id: str
    total_rows: int
    rows: list[BomRow]
    next_offset: int | None


class _StudyPreview(Exception):
    def __init__(self, report: AssemblyMotionStudy) -> None:
        super().__init__("Restore the sampled assembly.")
        self.report = report


def _drive(
    drive: requests.AngularDrive | requests.LinearDrive,
    samples: int,
    driver: App.DocumentObject,
) -> tuple[str, float, float]:
    if isinstance(drive, requests.AngularDrive):
        delta = drive.delta_deg
        if driver.JointType not in ("Revolute", "Cylindrical") or abs(delta) > 90 * (
            samples - 1
        ):
            raise CommandError(
                "invalid_motion",
                "Use a rotational guide and at most 90 degrees between poses.",
            )
        if abs(delta) >= 1e-6:
            return "Angular", radians(delta), delta
    else:
        delta = drive.delta_mm
        if driver.JointType not in ("Slider", "Cylindrical"):
            raise CommandError(
                "invalid_motion", "Use a guide that supports axial travel."
            )
        if abs(delta) >= 1e-6:
            return "Linear", delta, delta
    raise CommandError("invalid_motion", "Supply a nonzero drive displacement.")


def _pose(joint: App.DocumentObject) -> JointPose:
    position, angle = native._axial_pose(native._relative_frame(joint))
    return {"joint_id": joint.Name, "position_mm": position, "angle_deg": angle}


def _angle_step(first: float, second: float) -> float:
    return (second - first + 180) % 360 - 180


def _verify_frames(frames: list[MotionFrame], mode: str, expected: float) -> None:
    driver = [frame["joints"][0] for frame in frames]
    if mode == "Linear":
        actual = driver[-1]["position_mm"] - driver[0]["position_mm"]
    else:
        actual = sum(
            _angle_step(first["angle_deg"], second["angle_deg"])
            for first, second in pairwise(driver)
        )
    if abs(actual - expected) > 1e-4:
        raise CommandError(
            "motion_unreachable",
            "FreeCAD did not reach the requested drive displacement.",
        )


def _sample_frames(
    assembly: App.DocumentObject,
    document: App.Document,
    request: requests.SampleAssemblyMotion,
    joints: list[App.DocumentObject],
    guides: list[App.DocumentObject],
) -> list[MotionFrame]:
    simulation_api = import_module("CommandCreateSimulation")
    mode, rate, expected = _drive(request.drive, request.samples, joints[0])
    simulation = document.addObject("App::FeaturePython", "CadelaMotionStudy")
    simulation_api.Simulation(simulation)
    simulation.cTimeStepOutput = 1 / (request.samples - 1)
    motion = document.addObject("App::FeaturePython", "CadelaMotionDriver")
    # FreeCAD's native motion expressions use radians for angular drives and millimeters for linear drives.
    simulation_api.Motion(
        motion, mode, (joints[0], [""]), f"initialValue + ({rate:.12f})*time"
    )
    simulation.Group = [motion]
    document.recompute()
    code = assembly.generateSimulation(simulation)
    if code != 0:
        raise CommandError(
            "motion_failed",
            f"FreeCAD could not simulate this motion (solver code {code}).",
        )
    count = assembly.numberOfFrames()
    if count not in (request.samples, request.samples + 1):
        raise CommandError(
            "motion_failed",
            f"FreeCAD returned {count} frames for {request.samples} requested samples.",
        )
    frames: list[MotionFrame] = []
    for index, frame in enumerate(range(count - request.samples, count)):
        if assembly.updateForFrame(frame) not in (None, 0):
            raise CommandError(
                "motion_failed", f"FreeCAD could not apply motion frame {index}."
            )
        for guide in guides:
            if not native._joint_satisfied(guide):
                raise CommandError(
                    "motion_unreachable",
                    f"Sample {index} violates joint {guide.Name} or its limits.",
                )
        frames.append(
            {
                "fraction": index / (request.samples - 1),
                "joints": [_pose(joint) for joint in joints],
                "clearances": [
                    measure_clearance(
                        MeasureClearance(
                            document.Name,
                            pair.first_component_id,
                            pair.second_component_id,
                        )
                    )
                    for pair in request.clearance_pairs
                ],
            }
        )
    _verify_frames(frames, mode, expected)
    if request.apply_final_pose:
        document.removeObject(motion.Name)
        document.removeObject(simulation.Name)
        document.recompute()
        for joint, expected_pose in zip(joints, frames[-1]["joints"], strict=True):
            actual_pose = _pose(joint)
            if (
                abs(actual_pose["position_mm"] - expected_pose["position_mm"]) > 1e-5
                or abs(
                    _angle_step(expected_pose["angle_deg"], actual_pose["angle_deg"])
                )
                > 1e-5
            ):
                raise CommandError(
                    "motion_unreachable",
                    "Recomputing changed the requested final pose.",
                )
        if any(not native._joint_satisfied(guide) for guide in guides):
            raise CommandError(
                "motion_unreachable", "The final pose could not be committed."
            )
    return frames


def _motion_joints(
    assembly: App.DocumentObject, names: tuple[str, ...]
) -> tuple[list[App.DocumentObject], list[App.DocumentObject]]:
    points, grounded, active, invalid = native._connections(assembly)
    if not grounded or invalid:
        raise CommandError(
            "motion_unavailable",
            "Ground the assembly and repair invalid joints before simulating.",
        )
    reached = native._reachable(points, grounded)
    joints = [native._joint(assembly, name) for name in names]
    if any(
        joint not in active
        or joint.JointType not in ("Revolute", "Slider", "Cylindrical")
        or joint.Reference1[0].Name not in reached
        for joint in joints
    ):
        raise CommandError(
            "motion_unavailable",
            "Choose active guide joints connected to the grounded mechanism.",
        )
    guides = [
        joint
        for joint in active
        if joint.JointType in native._VERIFIED_JOINTS
        and joint.Reference1[0].Name in reached
    ]
    return joints, guides


def sample_assembly_motion(
    request: requests.SampleAssemblyMotion,
) -> AssemblyMotionStudy:
    assembly = native._assembly(request)
    document = assembly.Document
    joints, guides = _motion_joints(
        assembly, (request.driver_joint_id, *request.track_joint_ids)
    )
    for pair in request.clearance_pairs:
        native._component(assembly, pair.first_component_id)
        native._component(assembly, pair.second_component_id)
        if pair.first_component_id == pair.second_component_id:
            raise CommandError(
                "invalid_arguments",
                "A clearance pair requires two different components.",
            )
    gui_document = Gui.getDocument(document.Name)
    modified = gui_document.Modified
    object_ids = {obj.Name for obj in document.Objects}
    placements = [(obj, obj.Placement) for obj in native._members(assembly)]
    try:
        with undoable_transaction(document, "Cadela: Sample assembly motion"):
            report: AssemblyMotionStudy = {
                "document_id": document.Name,
                "assembly_id": assembly.Name,
                "driver_joint_id": joints[0].Name,
                "applied": request.apply_final_pose,
                "frames": _sample_frames(assembly, document, request, joints, guides),
            }
            if not request.apply_final_pose:
                # Abort the native placements and temporary simulation objects without adding an Undo step.
                raise _StudyPreview(report)
            return report
    except _StudyPreview as preview:
        if object_ids != {obj.Name for obj in document.Objects} or any(
            obj.Placement != before for obj, before in placements
        ):
            raise CommandError(
                "motion_rollback_failed",
                "FreeCAD did not restore the starting assembly state.",
            ) from preview
        gui_document.Modified = modified
        return preview.report


def _artifact(
    assembly: App.DocumentObject, artifact_id: str, group_kind: str
) -> App.DocumentObject:
    obj = require_object(assembly.Document, artifact_id)
    if not any(
        group.TypeId == group_kind and obj in group.Group for group in assembly.Group
    ):
        raise CommandError(
            "invalid_assembly_artifact",
            "Choose a saved artifact in the specified assembly.",
        )
    return obj


def create_assembly_snapshot(
    request: requests.CreateAssemblySnapshot,
) -> ObjectIdentity:
    assembly = native._assembly(request)
    document = assembly.Document
    module = import_module("CommandCreateSnapshot")
    utils = import_module("UtilsAssembly")
    with undoable_transaction(document, "Cadela: Capture assembly snapshot"):
        group = utils.getSnapshotGroup(assembly)
        snapshot = group.newObject("App::FeaturePython", "Snapshot")
        module.Snapshot(snapshot)
        module.ViewProviderSnapshot(snapshot.ViewObject)
        if not snapshot.Components:
            raise CommandError(
                "empty_assembly", "A snapshot requires assembly components."
            )
        if request.label is not None:
            snapshot.Label = request.label
        document.recompute()
        return object_identity(document, snapshot)


def restore_assembly_snapshot(
    request: requests.RestoreAssemblySnapshot,
) -> ObjectIdentity:
    assembly = native._assembly(request)
    snapshot = _artifact(assembly, request.artifact_id, "Assembly::SnapshotGroup")
    document = assembly.Document
    if not snapshot.Components or not len(snapshot.Components) == len(
        snapshot.Placements
    ) == len(snapshot.Visibilities):
        raise CommandError(
            "invalid_snapshot", "The snapshot references a removed component."
        )
    allowed = import_module("UtilsAssembly").getMovablePartsWithin(
        assembly, partsAsSolid=True
    )
    if any(component not in allowed for component in snapshot.Components):
        raise CommandError(
            "invalid_snapshot",
            "The snapshot contains components outside this assembly.",
        )
    with undoable_transaction(document, "Cadela: Restore assembly snapshot"):
        solve = snapshot.SolveOnActivation
        snapshot.SolveOnActivation = False
        snapshot.Proxy.restoreState(snapshot)
        snapshot.SolveOnActivation = solve
        document.recompute()
        return object_identity(document, snapshot)


def create_assembly_exploded_view(
    request: requests.CreateAssemblyExplodedView,
) -> ObjectIdentity:
    assembly = native._assembly(request)
    document = assembly.Document
    module = import_module("CommandCreateView")
    utils = import_module("UtilsAssembly")
    if not request.moves:
        raise CommandError(
            "invalid_exploded_view", "An exploded view needs at least one move."
        )
    with undoable_transaction(document, "Cadela: Create exploded assembly view"):
        group = utils.getViewGroup(assembly)
        view = group.newObject("App::FeaturePython", "ExplodedView")
        module.ExplodedView(view)
        module.ViewProviderExplodedView(view.ViewObject)
        if request.label is not None:
            view.Label = request.label
        steps = []
        for move in request.moves:
            component = native._component(assembly, move.component_id)
            step = assembly.newObject("App::FeaturePython", "ExplodedMove")
            module.ExplodedViewStep(step, 0)
            module.ViewProviderExplodedViewStep(step.ViewObject)
            step.References = (assembly, [f"{component.Name}."])
            step.MovementTransform = App.Placement(
                App.Vector(*move.translation_mm), App.Rotation()
            )
            step.Visibility = False
            steps.append(step)
        view.Group = steps
        document.recompute()
        return object_identity(document, view)


def materialize_assembly_exploded_view(
    request: requests.MaterializeAssemblyExplodedView,
) -> ObjectIdentity:
    assembly = native._assembly(request)
    view = _artifact(assembly, request.artifact_id, "Assembly::ViewGroup")
    document = assembly.Document
    with undoable_transaction(document, "Cadela: Make exploded view geometry"):
        shape = view.Proxy.getExplodedShape(view)
        if shape is None or shape.isNull():
            raise CommandError(
                "empty_exploded_view", "The exploded view has no visible shape."
            )
        shape.Placement = assembly.getGlobalPlacement() * shape.Placement
        result = document.addObject("Part::Feature", "ExplodedShape")
        result.Label = f"{view.Label} Geometry"
        result.Shape = shape
        document.recompute()
        return object_identity(document, result)


def _bom_rows(assembly: App.DocumentObject) -> list[BomRow]:
    rows: dict[tuple[str, str], BomRow] = {}
    pending = [(assembly, 1, frozenset())]
    while pending:
        current, multiplier, parents = pending.pop()
        key = (current.Document.Name, current.Name)
        if key in parents:
            raise CommandError("invalid_bom", "The assembly contains a circular link.")
        for component in native._members(current):
            if getattr(component, "Suppressed", False):
                continue
            source = native._linked_source(component)
            if source is None or source == component:
                if (
                    component.isDerivedFrom("App::Link")
                    or component.TypeId == "Assembly::AssemblyLink"
                ):
                    raise CommandError(
                        "invalid_bom", f"{component.Name} has a missing source."
                    )
                source = component
            count = getattr(component, "ElementCount", 0)
            if count > 0:
                elements = getattr(component, "ElementList", ())
                count = (
                    sum(not item.Suppressed for item in elements) if elements else count
                )
            else:
                count = 1
            quantity = count * multiplier
            if not quantity:
                continue
            if source.TypeId == "Assembly::AssemblyObject":
                pending.append((source, quantity, parents | {key}))
            else:
                source_key = (source.Document.Name, source.Name)
                if source_key not in rows:
                    rows[source_key] = {
                        "source": object_identity(source.Document, source),
                        "quantity": 0,
                    }
                rows[source_key]["quantity"] += quantity
                if rows[source_key]["quantity"] > 2**53 - 1:
                    raise CommandError(
                        "invalid_bom", "A part quantity exceeds the supported range."
                    )
    return [rows[key] for key in sorted(rows)]


def inspect_assembly_bom(request: requests.InspectAssemblyBom) -> AssemblyBom:
    assembly = native._assembly(request)
    rows = _bom_rows(assembly)
    end = request.offset + min(50, max(1, request.limit))
    return {
        "document_id": assembly.Document.Name,
        "assembly_id": assembly.Name,
        "total_rows": len(rows),
        "rows": rows[request.offset : end],
        "next_offset": end if end < len(rows) else None,
    }


def export_assembly_bom(request: requests.ExportAssemblyBom) -> ExportedFile:
    assembly = native._assembly(request)
    rows = _bom_rows(assembly)
    with _export_file(request.path, (".csv",)) as (staged, path):
        with staged.open("w", encoding="utf-8", newline="") as file:
            writer = csv.writer(file)
            writer.writerow(
                ("document_id", "object_id", "label", "type_id", "quantity")
            )
            for row in rows:
                source = row["source"]
                writer.writerow(
                    (
                        source["document_id"],
                        source["object_id"],
                        source["label"],
                        source["type_id"],
                        row["quantity"],
                    )
                )
        size = _regular_file_size(staged)
    return {
        "document_id": assembly.Document.Name,
        "object_id": assembly.Name,
        "path": str(path),
        "size_bytes": size,
    }
