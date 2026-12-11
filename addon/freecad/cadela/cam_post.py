from __future__ import annotations

import re
from collections.abc import Iterator
from importlib import import_module
from pathlib import Path
from pkgutil import iter_modules
from typing import TYPE_CHECKING, Any, TypedDict

import FreeCAD as App

from .protocol import CommandError

if TYPE_CHECKING:
    from .cam_machine import Assignment
    from .protocol.cam_machine import MachineProfile

CONTROLLERS = {
    "linuxcnc": "Linuxcnc",
    "grbl": "Grbl",
    "fanuc": "FanucPost",
    "haas": "HaasPost",
    "centroid": "Centroid",
    "mach3_mach4": "Mach3_Mach4",
    "masso_g3": "Masso_G3",
    "dynapath": "DynapathPost",
    "smoothie": "Smoothie",
    "marlin": "Marlin",
    "generic": "Generic",
}
DRAWINGS = {"dxf", "svg"}
SINGLE_TOOL = {"grbl", "marlin"}
DEFAULT_EXPANDED_DRILL = SINGLE_TOOL | {"smoothie"}
SHEET_CUTTING = {"generic_sheet_cutting", "fangling", "jtech", "wedm"}
INDUSTRIAL = {"fanuc", "haas", "generic_multi_axis_industrial"}
NC_SUFFIXES = (".ngc", ".nc", ".gcode", ".tap")


class PostEntry(TypedDict):
    postprocessor: str
    process: str
    interface: str
    status: str
    prerequisites: list[str]


class PostInventory(TypedDict):
    postprocessors: list[PostEntry]


def inventory() -> PostInventory:
    try:
        package = import_module("Path.Post.scripts")
    except ImportError:
        return {"postprocessors": []}
    entries: list[PostEntry] = []
    for module in iter_modules(package.__path__):
        if not module.name.endswith("_post"):
            continue
        name = module.name.removesuffix("_post")
        base = name.removesuffix("_legacy")
        legacy = name != base or base == "dxf"
        supported = name in CONTROLLERS or name in DRAWINGS
        if base in DRAWINGS:
            process = "drawing"
        elif base in SHEET_CUTTING:
            process = "sheet_cutting"
        elif base == "test":
            process = "diagnostics"
        else:
            process = "milling"
        prerequisites = ["FreeCAD CAM"]
        if name == "dxf":
            prerequisites.append("FreeCAD DXF exporter")
        if name == "generic_sheet_cutting":
            prerequisites.append(
                "Native sheet-cutting toolhead and process configuration"
            )
        if name in CONTROLLERS and name != "linuxcnc":
            prerequisites.append("Cadela three-axis machine profile")
        if base == "estlcam":
            prerequisites.append("Controller-side units and work zero")
        if name == "marlin":
            prerequisites.append("Marlin spindle and CNC work-coordinate support")
        if name == "smoothie":
            prerequisites.append("Smoothieware CNC/grbl mode")
        status = "offline_verified" if supported else "unverified"
        if supported:
            try:
                _module(name)
            except CommandError:
                status = "dependency_unavailable"
        entries.append(
            {
                "postprocessor": name,
                "process": process,
                "interface": "legacy" if legacy else "machine",
                "status": status,
                "prerequisites": prerequisites,
            }
        )
    return {"postprocessors": sorted(entries, key=lambda entry: entry["postprocessor"])}


def _module(name: str) -> Any:
    try:
        return import_module(f"Path.Post.scripts.{name}_post")
    except (ImportError, OSError) as error:
        raise CommandError(
            "cam_post_unavailable",
            f"FreeCAD cannot load the {name} postprocessor or one of its dependencies.",
        ) from error


def check_profile(profile: MachineProfile) -> None:
    selected = profile.postprocessor
    if selected not in CONTROLLERS:
        raise CommandError("invalid_cam_machine", "Choose a supported CNC controller.")
    if (
        not profile.label.strip()
        or re.fullmatch(r"[ -~]{1,80}", profile.label) is None
        or any(char in profile.label for char in "();")
    ):
        raise CommandError(
            "invalid_cam_machine",
            "Use a printable machine label without NC comment delimiters.",
        )
    if any(
        not -1e6 <= low < high <= 1e6
        for low, high in zip(profile.minimum_mm, profile.maximum_mm, strict=True)
    ):
        raise CommandError(
            "invalid_cam_machine", "Set increasing finite XYZ limits in millimeters."
        )
    if any(
        value is not None and not 3 <= value <= 6
        for value in (profile.feed_precision, profile.axis_precision)
    ):
        raise CommandError(
            "invalid_cam_machine", "Use 3 to 6 digits for axis and feed precision."
        )
    _module(selected)
    if selected in SINGLE_TOOL and (
        profile.tool_length_compensation or profile.expand_drill_cycles is False
    ):
        raise CommandError(
            "invalid_cam_machine",
            f"{selected} profiles require expanded drill cycles and omit G43 tool length offsets.",
        )
    if profile.toolhead == "drag_knife" and selected != "linuxcnc":
        raise CommandError(
            "invalid_cam_machine", "Use the LinuxCNC post for a drag-knife profile."
        )


def controller(
    job: App.DocumentObject,
    operations: list[App.DocumentObject],
    selected: str,
    units: str,
    assignment: Assignment | None,
) -> Any:
    cls = getattr(_module(selected), CONTROLLERS[selected])
    post = cls({"job": job, "operations": operations})
    post._machine = machine_config(
        selected, units, assignment.profile if assignment else None
    )
    return post


def machine_config(selected: str, units: str, profile: MachineProfile | None) -> Any:
    from Machine.models.machine import Machine, OutputUnits

    machine = Machine.create_3axis_config()
    machine.output.units = OutputUnits.METRIC if units == "mm" else OutputUnits.IMPERIAL
    if profile is not None:
        machine.name = profile.label
        machine.postprocessor_file_name = selected
        for index, axis in enumerate("XYZ"):
            machine.linear_axes[axis].min_limit = profile.minimum_mm[index]
            machine.linear_axes[axis].max_limit = profile.maximum_mm[index]
        if profile.toolhead == "spindle":
            machine.add_toolhead(
                "Spindle",
                max_rpm=profile.max_spindle_rpm or 0,
                min_rpm=profile.min_spindle_rpm or 0,
            )
        machine.output.output_tool_length_offset = (
            profile.tool_length_compensation is True
        )
        machine.output.precision.axis = profile.axis_precision or 3
        machine.output.precision.feed = profile.feed_precision or 3
        machine.processing.translate_drill_cycles = (
            profile.expand_drill_cycles
            if profile.expand_drill_cycles is not None
            else selected in DEFAULT_EXPANDED_DRILL
        )
        machine.postprocessor_properties.update(
            preamble="G17 G90" if selected == "marlin" else "G17 G40 G49 G80 G90",
            postamble="M5\nM30" if selected in INDUSTRIAL | {"centroid"} else "M5\nM2",
            pre_tool_change="M5",
            post_tool_change="",
            tool_return="",
        )
        if selected in SINGLE_TOOL:
            machine.processing.tool_change_format = import_module(
                "Constants"
            ).ToolChangeFormat.NO_TOOL_CHANGE
    return machine


def write_drawing(
    selected: str,
    job: App.DocumentObject,
    operations: list[App.DocumentObject],
    staged: Path,
) -> None:
    module = _module(selected)
    if selected == "svg":
        post = module.Svg({"job": job, "operations": operations})
        drawing = post.create_svg_section(("Cadela", operations), 0, False)
        if "<path " not in drawing:
            raise CommandError(
                "cam_post_failed", "The selected paths did not produce SVG geometry."
            )
        staged.write_text(drawing, encoding="utf-8")
        return
    from PathScripts import PathUtils

    scratch = App.newDocument("CadelaDxfExport")
    try:
        paths = []
        for operation in operations:
            obj = scratch.addObject("Path::Feature", "Toolpath")
            obj.Path = PathUtils.getPathWithPlacement(operation)
            paths.append(obj)
        module.export(paths, str(staged), "")
        if not staged.is_file() or staged.stat().st_size == 0:
            raise CommandError(
                "cam_post_failed", "The selected paths did not produce a DXF file."
            )
    finally:
        App.closeDocument(scratch.Name)
        App.setActiveDocument(job.Document.Name)


def check_units(program: str, selected: str, units: str) -> None:
    codes = ("G71", "G70") if selected == "dynapath" else ("G21", "G20")
    expected = codes[0] if units == "mm" else codes[1]
    emitted = {
        word
        for block in _blocks(program, selected)
        for word in re.findall(r"G\d+(?:\.\d+)?", block)
        if word in codes
    }
    if emitted != {expected}:
        raise CommandError(
            "cam_post_failed", "Posted units do not match the requested units."
        )


def format_tail(post: Any, lines: list[str]) -> list[str]:
    path = import_module("Path")
    return [
        post._convert_dwell(path.Command("G4", {"P": float(line[4:])}))
        if line.startswith("G4 P")
        else line
        for line in lines
    ]


def _blocks(program: str, selected: str) -> Iterator[str]:
    for line in program.splitlines():
        if (
            selected == "dynapath"
            and line.lstrip().startswith("(T)")
            and line.rstrip().endswith("$")
        ):
            continue
        yield re.sub(r"\([^()]*\)", "", line).partition(";")[0].upper()


def check_modal_output(
    program: str, selected: str, units: str, assigned: Assignment
) -> None:
    absolute = False
    active_offset = None
    work_offset = assigned.work_offset
    scale = 1 if units == "mm" else 25.4
    limits = assigned.travel
    moved = False
    drill_cycle = False
    for block in _blocks(program, selected):
        codes = [
            word.lstrip("0") or "0" for word in re.findall(r"G(\d+(?:\.\d+)?)", block)
        ]
        if any(
            code in ("10", "28", "30", "52", "53", "68", "69", "91", "92")
            for code in codes
        ):
            raise CommandError(
                "cam_post_unchecked_motion",
                "The controller emitted a coordinate change or machine move outside the checked job path.",
            )
        absolute |= "90" in codes
        for code in codes:
            if code in {"0", "1", "2", "3", "80"}:
                drill_cycle = False
            elif code in {"73", "74", "81", "82", "83", "84", "85"}:
                drill_cycle = True
            if code in {"54", "55", "56", "57", "58", "59"}:
                active_offset = f"G{code}"
        if selected == "dynapath":
            for offset in re.findall(r"E0?([1-6])(?![0-9.])", block):
                active_offset = f"G{53 + int(offset)}"
        axes = re.findall(r"([XYZ])([-+]?(?:\d+(?:\.\d*)?|\.\d+))", block)
        if drill_cycle:
            retract_words = "RO" if selected == "dynapath" else "R"
            axes.extend(
                ("Z", value)
                for value in re.findall(
                    rf"[{retract_words}]([-+]?(?:\d+(?:\.\d*)?|\.\d+))", block
                )
            )
        if axes and (not absolute or active_offset != work_offset):
            raise CommandError(
                "cam_post_work_offset",
                "The controller did not select the configured work offset in absolute mode before motion.",
            )
        for axis, value in axes:
            moved = True
            index = "XYZ".index(axis)
            coordinate = float(value) * scale + limits.work_origin_machine_mm[index]
            if (
                not limits.minimum_mm[index] - 1e-5
                <= coordinate
                <= limits.maximum_mm[index] + 1e-5
            ):
                raise CommandError(
                    "cam_travel_exceeded",
                    f"Posted machine {axis} reaches {coordinate:g} mm beyond the configured limits.",
                )
    if not moved:
        raise CommandError(
            "cam_post_failed", "The controller did not emit any XYZ motion."
        )
