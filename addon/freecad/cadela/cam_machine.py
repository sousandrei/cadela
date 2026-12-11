from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from math import isclose, isfinite
from pathlib import Path
from typing import TYPE_CHECKING, Any, TypedDict

import FreeCAD as App

from . import document_files
from .interchange import ExportedFile, _absolute_path, _export_file
from .native import require_document, undoable_transaction
from .protocol import CommandError
from .protocol import cam_machine as requests
from .protocol.cam_review import Travel

if TYPE_CHECKING:
    from .cam import Job


class MachineEntry(TypedDict):
    machine_id: str
    profile: dict[str, object]


class MachineLibrary(TypedDict):
    machines: list[MachineEntry]
    native_machine_names: list[str]


@dataclass(frozen=True)
class Assignment:
    machine_id: str
    profile: requests.MachineProfile
    travel: Travel
    work_offset: str


def _read(obj: App.DocumentObject) -> requests.MachineProfile:
    try:
        data = json.loads(obj.CadelaMachineProfile)
        if not isinstance(data, dict):
            raise TypeError("Expected a machine profile object.")
        return requests.parse_profile(
            {key: value for key, value in data.items() if value is not None}
        )
    except (TypeError, ValueError, CommandError) as error:
        raise CommandError(
            "invalid_cam_machine", f"{obj.Name} has an invalid Cadela machine profile."
        ) from error


def _entry(obj: App.DocumentObject) -> MachineEntry:
    return {"machine_id": obj.Name, "profile": asdict(_read(obj))}


def _machines(document: App.Document) -> list[App.DocumentObject]:
    return [obj for obj in document.Objects if hasattr(obj, "CadelaMachineProfile")]


def list_machines(args: requests.ListCamMachines) -> MachineLibrary:
    document = require_document(args.document_id)
    document_files._ensure_idle(document)
    from Machine.models.machine import MachineFactory

    return {
        "machines": [_entry(obj) for obj in _machines(document)],
        "native_machine_names": sorted(MachineFactory.list_configurations())[:128],
    }


def set_machine(args: requests.SetCamMachine) -> MachineEntry:
    from . import cam, cam_post

    document = require_document(args.document_id)
    document_files._ensure_idle(document)
    cam_post.check_profile(args.profile)
    machines = _machines(document)
    obj = next((item for item in machines if item.Name == args.machine_id), None)
    if obj is None and (args.machine_id is not None or len(machines) >= 32):
        raise CommandError(
            "invalid_cam_machine",
            "Choose an existing machine or use fewer than 32 profiles.",
        )
    with undoable_transaction(document, "Set CAM machine"):
        if obj is None:
            obj = document.addObject("App::FeaturePython", "CadelaMachine")
        obj.Label = args.profile.label
        cam._property(
            obj, "String", "CadelaMachineProfile", json.dumps(asdict(args.profile))
        )
    return _entry(obj)


def select_machine(args: requests.SelectCamMachine) -> Job:
    from . import cam

    job = cam._job(args)
    document = job.Document
    document_files._ensure_idle(document)
    machine = next(
        (item for item in _machines(document) if item.Name == args.machine_id), None
    )
    if args.machine_id is not None and (
        machine is None or args.work_origin_machine_mm is None
    ):
        raise CommandError(
            "invalid_cam_machine",
            "Choose a machine in this document and supply the machine work origin.",
        )
    with undoable_transaction(document, "Select CAM machine"):
        cam._property(job, "Link", "CadelaMachine", machine)
        cam._property(job, "Bool", "CadelaMachineAssigned", machine is not None)
        cam._property(
            job,
            "Vector",
            "CadelaMachineWorkOrigin",
            App.Vector(*(args.work_origin_machine_mm or (0, 0, 0))),
        )
        cam._property(
            job, "String", "CadelaMachineWorkOffset", next(iter(job.Fixtures), "")
        )
    return cam._job_info(job)


def assignment(job: App.DocumentObject) -> Assignment | None:
    obj = getattr(job, "CadelaMachine", None)
    if obj is None:
        if getattr(job, "CadelaMachineAssigned", False):
            raise CommandError(
                "cam_machine_missing",
                "The assigned machine was removed. Select another machine or explicitly detach it.",
            )
        return None
    profile = _read(obj)
    zero = job.CadelaMachineWorkOrigin
    return Assignment(
        obj.Name,
        profile,
        Travel(profile.minimum_mm, profile.maximum_mm, (zero.x, zero.y, zero.z)),
        job.CadelaMachineWorkOffset,
    )


def export_machine(args: requests.ExportCamMachine) -> ExportedFile:
    from . import cam_post

    document = require_document(args.document_id)
    document_files._ensure_idle(document)
    obj = next(
        (item for item in _machines(document) if item.Name == args.machine_id), None
    )
    if obj is None:
        raise CommandError(
            "invalid_cam_machine", "Choose a Cadela machine profile in the document."
        )
    profile = _read(obj)
    if profile.toolhead != "spindle":
        raise CommandError(
            "invalid_cam_machine",
            "The native FreeCAD format has no drag-knife toolhead type.",
        )
    cam_post.check_profile(profile)
    config = cam_post.machine_config(profile.postprocessor, "mm", profile)
    with _export_file(args.path, (".fcm",)) as (staged, path):
        config.save(staged)
    return {
        "document_id": document.Name,
        "object_id": obj.Name,
        "path": str(path),
        "size_bytes": path.stat().st_size,
    }


def _native_machine(args: requests.ImportCamMachine) -> Any:
    from Machine.models.machine import Machine, MachineFactory

    try:
        if args.path is not None:
            path = _absolute_path(args.path, (".fcm",))
        else:
            candidates = [
                *MachineFactory.list_configuration_files(),
                *(
                    (name, file)
                    for _, name, file in MachineFactory.list_addon_templates()
                ),
            ]
            path = next(
                (
                    Path(file)
                    for name, file in candidates
                    if file is not None and name == args.native_name
                ),
                None,
            )
            if path is None:
                raise ValueError("Choose an installed machine from list_cam_machines.")
        with path.open(encoding="utf-8-sig") as file:
            text = file.read(262_145)
        if len(text) > 262_144:
            raise ValueError("The .fcm configuration exceeds 256 KiB.")
        return Machine.from_dict(json.loads(text))
    except (AttributeError, KeyError, OSError, TypeError, ValueError) as error:
        raise CommandError(
            "invalid_cam_machine", f"Could not load a compatible .fcm machine: {error}"
        ) from error


def import_machine(args: requests.ImportCamMachine) -> MachineEntry:
    from . import cam_post

    native = _native_machine(args)
    if set(native.linear_axes) != set("XYZ"):
        raise CommandError(
            "invalid_cam_machine", "Import requires Cartesian XYZ linear axes."
        )
    heads = native.toolheads
    if len(heads) > 1 or (heads and not heads[0].is_rotary()):
        raise CommandError(
            "invalid_cam_machine", "Import requires one native rotary spindle."
        )
    minimum = []
    maximum = []
    linear_scale = 25.4 if native.configuration_units == "imperial" else 1.0
    for index, name in enumerate("XYZ"):
        axis = native.linear_axes[name]
        if not all(
            isclose(value, float(index == component), abs_tol=1e-8)
            for component, value in enumerate(axis.direction_vector)
        ):
            raise CommandError(
                "invalid_cam_machine",
                "The native axes must align with positive XYZ directions.",
            )
        minimum.append(axis.min_limit * linear_scale)
        maximum.append(axis.max_limit * linear_scale)
    rpm = args.max_spindle_rpm or (heads[0].max_rpm if heads else 0)
    minimum_rpm = heads[0].min_rpm if heads else 0
    if not (
        isfinite(rpm)
        and int(rpm) == rpm
        and 0 < rpm <= 2**32 - 1
        and isfinite(minimum_rpm)
        and int(minimum_rpm) == minimum_rpm
        and 0 <= minimum_rpm <= rpm
    ):
        raise CommandError(
            "invalid_cam_machine",
            "Use increasing spindle limits in whole RPM.",
        )
    selected = (
        Path(native.postprocessor_file_name).stem.removesuffix("_post").casefold()
    )
    options = native.output
    settings = {
        "label": native.name,
        "postprocessor": selected,
        "toolhead": "spindle",
        "minimum_mm": minimum,
        "maximum_mm": maximum,
        "max_spindle_rpm": int(rpm),
        "min_spindle_rpm": int(minimum_rpm),
        "axis_precision": options.precision.axis,
        "feed_precision": options.precision.feed,
        "tool_length_compensation": options.output_tool_length_offset,
        "expand_drill_cycles": native.processing.translate_drill_cycles,
    }
    if native.rotary_axes:
        settings["rotary"] = _import_rotary(native)
    profile = requests.parse_profile(settings)
    if profile.rotary:
        expected = cam_post.machine_config(selected, "mm", profile)
        actual_axes = native.to_dict(keep_unknown=False)["machine"]["axes"]
        expected_axes = expected.to_dict(keep_unknown=False)["machine"]["axes"]
        keys = (
            "role",
            "parent",
            "sequence",
            "joint",
            "solution_preference",
            "allow_flip",
        )
        if (
            native.kinematics.base_frame != expected.kinematics.base_frame
            or native.kinematics.rotation_strategy
            != expected.kinematics.rotation_strategy
            or any(
                any(actual_axes[name].get(key) != axis.get(key) for key in keys)
                for name, axis in expected_axes.items()
            )
        ):
            raise CommandError(
                "invalid_cam_machine",
                "The native rotary chain must match a supported centered Cadela layout.",
            )
    return set_machine(requests.SetCamMachine(args.document_id, profile))


def _import_rotary(native: Any) -> dict[str, object]:
    layout = "".join(sorted(native.rotary_axes))
    park = re.fullmatch(
        r"G53\s+G0\s+Z([-+]?(?:\d+(?:\.\d*)?|\.\d+))",
        str(native.postprocessor_properties.get("pre_rotary_move", "")).strip(),
        flags=re.IGNORECASE,
    )
    wraps = {axis.wrap_strategy.value for axis in native.rotary_axes.values()}
    if layout not in {"A", "B", "AB", "AC"} or park is None or len(wraps) != 1:
        raise CommandError(
            "invalid_cam_machine",
            "Import a centered rotary layout with a machine-Z park and one wrap mode.",
        )
    return {
        "axes": [
            {
                "letter": letter.lower(),
                "minimum_deg": native.rotary_axes[letter].min_limit,
                "maximum_deg": native.rotary_axes[letter].max_limit,
            }
            for letter in layout
        ],
        "park_machine_z_mm": float(park[1])
        * (1 if native.output.units.value == "metric" else 25.4),
        "wrap": wraps.pop(),
    }
