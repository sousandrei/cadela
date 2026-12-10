from __future__ import annotations

from importlib import import_module
from math import isfinite
from typing import TypedDict

import FreeCAD as App
import FreeCADGui as Gui

from . import assembly as native
from .assembly_workflows import JointPose, _artifact, _drive, _motion_joints, _pose
from .native import ObjectIdentity, object_identity, undoable_transaction
from .protocol import CommandError
from .protocol import assembly_workflows as requests


class SimulationDriver(TypedDict):
    joint_id: str | None
    motion_type: str
    formula: str


class AssemblySimulation(ObjectIdentity):
    assembly_id: str
    start_s: float
    end_s: float
    step_s: float
    drivers: list[SimulationDriver]


class SimulationFrame(TypedDict):
    index: int
    joints: list[JointPose]


class SimulationRun(TypedDict):
    document_id: str
    assembly_id: str
    simulation_id: str
    frames: list[SimulationFrame]


class _SimulationPreview(Exception):
    def __init__(self, frames: list[SimulationFrame]) -> None:
        super().__init__("Restore the simulated assembly.")
        self.frames = frames


def _info(
    assembly: App.DocumentObject, simulation: App.DocumentObject
) -> AssemblySimulation:
    return {
        **object_identity(assembly.Document, simulation),
        "assembly_id": assembly.Name,
        "start_s": native._native_number(simulation, "aTimeStart"),
        "end_s": native._native_number(simulation, "bTimeEnd"),
        "step_s": native._native_number(simulation, "cTimeStepOutput"),
        "drivers": [
            {
                "joint_id": motion.Joint[0].Name
                if motion.Joint and motion.Joint[0]
                else None,
                "motion_type": motion.MotionType,
                "formula": motion.Formula[:512],
            }
            for motion in simulation.Group
        ],
    }


def _simulation(assembly: App.DocumentObject, simulation_id: str) -> App.DocumentObject:
    obj = _artifact(assembly, simulation_id, "Assembly::SimulationGroup")
    if (
        not hasattr(obj, "aTimeStart")
        or not hasattr(obj, "Group")
        or any(
            not all(hasattr(item, name) for name in ("Joint", "MotionType", "Formula"))
            for item in obj.Group
        )
    ):
        raise CommandError(
            "invalid_simulation",
            "Choose a native simulation with valid motion objects.",
        )
    return obj


def create_assembly_simulation(
    request: requests.CreateAssemblySimulation,
) -> AssemblySimulation:
    assembly = native._assembly(request)
    names = tuple(driver.joint_id for driver in request.drivers)
    if (
        not names
        or len(set(names)) != len(names)
        or not 0.01 <= request.duration_s <= 300
    ):
        raise CommandError(
            "invalid_simulation",
            "Use distinct drivers and a duration between 0.01 and 300 seconds.",
        )
    joints, _ = _motion_joints(assembly, names)
    drives = [
        _drive(driver.drive, request.samples, joint)
        for driver, joint in zip(request.drivers, joints, strict=True)
    ]
    rates = [delta / request.duration_s for _, delta, _ in drives]
    if not all(isfinite(rate) for rate in rates):
        raise CommandError("invalid_simulation", "Use a finite drive rate.")
    module = import_module("CommandCreateSimulation")
    utils = import_module("UtilsAssembly")
    document = assembly.Document
    with undoable_transaction(document, "Cadela: Create assembly simulation"):
        group = utils.getSimulationGroup(assembly)
        simulation = group.newObject("App::FeaturePython", "Simulation")
        module.Simulation(simulation)
        module.ViewProviderSimulation(simulation.ViewObject)
        simulation.bTimeEnd = request.duration_s
        simulation.cTimeStepOutput = request.duration_s / (request.samples - 1)
        if request.label is not None:
            simulation.Label = request.label
        motions = []
        for joint, (mode, _, _), rate in zip(joints, drives, rates, strict=True):
            motion = assembly.newObject("App::FeaturePython", "Motion")
            # The native formula uses radians for angular drives and millimeters for linear drives.
            module.Motion(
                motion,
                mode,
                (joint, [""]),
                f"initialValue + ({rate:.16f})*time",
            )
            module.ViewProviderMotion(motion.ViewObject)
            motions.append(motion)
        simulation.Group = motions
        document.recompute()
        return _info(assembly, simulation)


def inspect_assembly_simulation(
    request: requests.InspectAssemblySimulation,
) -> AssemblySimulation:
    assembly = native._assembly(request)
    return _info(assembly, _simulation(assembly, request.simulation_id))


def run_assembly_simulation(request: requests.RunAssemblySimulation) -> SimulationRun:
    assembly = native._assembly(request)
    simulation = _simulation(assembly, request.simulation_id)
    settings = _info(assembly, simulation)
    duration = settings["end_s"] - settings["start_s"]
    step = settings["step_s"]
    if not (0 < step <= duration <= 300 and duration / step <= 120.000001):
        raise CommandError(
            "invalid_simulation",
            "Use a simulation up to 300 seconds with at most 120 output intervals.",
        )
    drivers = [item["joint_id"] for item in settings["drivers"]]
    if not 1 <= len(drivers) <= 8 or any(item is None for item in drivers):
        raise CommandError(
            "invalid_simulation", "The simulation needs 1 to 8 valid motion drivers."
        )
    names = dict.fromkeys(
        [*(name for name in drivers if name is not None), *request.track_joint_ids]
    )
    joints, guides = _motion_joints(assembly, tuple(names))
    document = assembly.Document
    gui_document = Gui.getDocument(document.Name)
    modified = gui_document.Modified
    placements = [(obj, obj.Placement) for obj in native._members(assembly)]
    try:
        with undoable_transaction(document, "Cadela: Run saved assembly simulation"):
            code = assembly.generateSimulation(simulation)
            if code != 0:
                raise CommandError(
                    "motion_failed",
                    f"FreeCAD could not simulate this motion (solver code {code}).",
                )
            count = assembly.numberOfFrames()
            if not 2 <= count <= 122:
                raise CommandError(
                    "motion_failed", f"FreeCAD returned {count} simulation frames."
                )
            frames: list[SimulationFrame] = []
            for index in range(count):
                if assembly.updateForFrame(index) not in (None, 0):
                    raise CommandError(
                        "motion_failed",
                        f"FreeCAD could not apply motion frame {index}.",
                    )
                if any(not native._joint_satisfied(guide) for guide in guides):
                    raise CommandError(
                        "motion_unreachable",
                        f"Frame {index} violates an active joint or its limits.",
                    )
                frames.append(
                    {"index": index, "joints": [_pose(joint) for joint in joints]}
                )
            raise _SimulationPreview(frames)
    except _SimulationPreview as preview:
        return {
            "document_id": document.Name,
            "assembly_id": assembly.Name,
            "simulation_id": simulation.Name,
            "frames": preview.frames,
        }
    finally:
        if any(obj.Placement != before for obj, before in placements):
            raise CommandError(
                "motion_rollback_failed",
                "FreeCAD did not restore the starting assembly placements.",
            )
        gui_document.Modified = modified
