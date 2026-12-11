from __future__ import annotations

import re
from collections.abc import Iterator
from decimal import Decimal
from importlib import import_module
from math import atan2, hypot, pi, radians, sqrt, tau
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
    if (rotary := profile.rotary) is not None and (
        selected != "linuxcnc"
        or profile.toolhead != "spindle"
        or "".join(axis.letter for axis in rotary.axes) not in {"a", "b", "ab", "ac"}
        or any(
            not -360_000 <= axis.minimum_deg <= 0 <= axis.maximum_deg <= 360_000
            or axis.minimum_deg >= axis.maximum_deg
            for axis in rotary.axes
        )
        or not profile.minimum_mm[2]
        <= rotary.park_machine_z_mm
        <= profile.maximum_mm[2]
        or rotary.wrap not in {"unwound", "modulo"}
        or (
            rotary.wrap == "modulo"
            and (
                len(rotary.axes) != 1
                or rotary.axes[0].minimum_deg > -360
                or rotary.axes[0].maximum_deg < 360
            )
        )
    ):
        raise CommandError(
            "invalid_cam_machine",
            "Choose a supported LinuxCNC rotary layout, travel, park and wrap mode.",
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
    if assignment and assignment.profile.rotary:
        from . import cam_rotary

        def solve_pose(placement, _chain, current=None):
            direction = placement.Rotation.multVec(App.Vector(0, 0, 1))
            return cam_rotary.solve_table_pose(post._machine, direction, current)

        post._solve_pose = solve_pose
    return post


def machine_config(selected: str, units: str, profile: MachineProfile | None) -> Any:
    from Machine.models.machine import (
        Machine,
        OutputUnits,
        RotationStrategy,
        WrapStrategy,
    )

    rotary = profile.rotary if profile is not None else None
    if rotary is None:
        machine = Machine.create_3axis_config()
    else:
        layout = "".join(axis.letter.upper() for axis in rotary.axes)
        suffix = {
            "A": "4axis_A",
            "B": "4axis_B",
            "AB": "AB_table",
            "AC": "AC_table",
        }[layout]
        factory = getattr(Machine, f"create_{suffix}_config")
        machine = factory(
            *((axis.minimum_deg, axis.maximum_deg) for axis in rotary.axes)
        )
        machine.kinematics.rotation_strategy = RotationStrategy.POST_TRANSFORM
        for axis in machine.rotary_axes.values():
            axis.wrap_strategy = WrapStrategy(rotary.wrap)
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
        if rotary is not None:
            scale = 1 if units == "mm" else 25.4
            machine.postprocessor_properties["pre_rotary_move"] = (
                f"G53 G0 Z{rotary.park_machine_z_mm / scale:.6f}"
            )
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


def wrap_rotary_output(program: str, axis: str) -> str:
    word = re.compile(rf"\b{axis}([-+]?(?:\d+(?:\.\d*)?|\.\d+))\b")
    previous = Decimal(0)

    def wrap(match: re.Match[str]) -> str:
        nonlocal previous
        current = Decimal(match[1])
        delta = current - previous
        previous = current
        # On LinuxCNC wrapped axes, the sign selects direction and the magnitude selects angle.
        mapped = (current % 360 + 360) % 360
        if delta < 0:
            return f"{axis}-{mapped:f}"
        return f"{axis}{mapped:f}"

    chunks = re.split(r"(\([^()]*\)|;[^\n]*)", program)
    return "".join(
        word.sub(wrap, chunk) if index % 2 == 0 else chunk
        for index, chunk in enumerate(chunks)
    )


def rotary_inverse_feed(program: str, axis: str) -> str:
    position = {axis: 0.0}
    feed = 0.0
    linear = False
    lines = []
    number = r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)"
    for line in program.splitlines():
        block = re.sub(r"\([^()]*\)", "", line).partition(";")[0]
        codes = re.findall(r"\bG(\d+)\b", block)
        if "53" in codes:
            lines.append(line)
            linear = False
            continue
        if any(code in ("0", "00", "1", "01") for code in codes):
            linear = any(code in ("1", "01") for code in codes)
        words = {
            letter: float(value)
            for letter, value in re.findall(rf"\b([XYZ{axis}F])({number})", block)
        }
        feed = words.pop("F", feed)
        travel = {
            letter: value - position.get(letter, value)
            for letter, value in words.items()
        }
        turn = travel.get(axis, 0)
        if linear and turn:
            z = position.get("Z")
            if z is None or feed <= 0 or abs(turn) >= 360:
                raise CommandError(
                    "cam_post_operation",
                    "The rotary feed requires a known radius, positive feed and sub-revolution cutting moves.",
                )
            radius = (z + words.get("Z", z)) / 2
            length = hypot(
                *(travel.get(letter, 0) for letter in "XYZ"), radius * radians(turn)
            )
            if length <= 0:
                raise CommandError(
                    "cam_post_operation",
                    "The rotary feed has no measurable cutting distance.",
                )
            # G94 measures XYZ travel or angular travel alone. G93 times the cut on the part.
            clean = re.sub(rf"\s*\bF{number}\b", "", block).rstrip()
            if not any(code in ("1", "01") for code in codes):
                clean = f"G1 {clean.strip()}"
            rate = f"{feed / length:.9f}".rstrip("0").rstrip(".")
            lines.extend(("G93", f"{clean} F{rate}", f"G94 F{feed:.9f}"))
        else:
            lines.append(line)
        position.update(words)
    return "\n".join(lines) + "\n"


def initialize_rotary(program: str, assigned: Assignment, units: str) -> str:
    rotary = assigned.profile.rotary
    assert rotary is not None
    offset = re.search(
        rf"(?m)^[ \t]*(?:N[0-9]+[ \t]+)?{assigned.work_offset}[ \t]*$",
        program,
    )
    if offset is None:
        raise CommandError(
            "cam_post_work_offset", "The rotary program needs an explicit work offset."
        )
    scale = 1 if units == "mm" else 25.4
    zero = " ".join(f"{axis.letter.upper()}0" for axis in rotary.axes)
    home = f"\nG94\nG53 G0 Z{rotary.park_machine_z_mm / scale:.6f}\nG0 {zero}"
    return program[: offset.end()] + home + program[offset.end() :]


def _arc_extrema(
    start: tuple[float, float],
    end: tuple[float, float],
    words: dict[str, float],
    clockwise: bool,
    absolute_center: bool,
) -> list[tuple[str, float]]:
    x, y = start
    dx, dy = end[0] - x, end[1] - y
    direction = -1 if clockwise else 1
    if "R" in words:
        radius = abs(words["R"])
        chord = hypot(dx, dy)
        if not 0 < chord <= 2 * radius:
            raise CommandError(
                "cam_post_unchecked_motion",
                "Cannot verify the posted radius-format arc.",
            )
        distance = sqrt(max(0.0, radius**2 - (chord / 2) ** 2))
        side = direction if words["R"] > 0 else -direction
        cx = x + dx / 2 - side * dy * distance / chord
        cy = y + dy / 2 + side * dx * distance / chord
    else:
        if not words.keys() & {"I", "J"}:
            raise CommandError(
                "cam_post_unchecked_motion", "The posted arc has no center."
            )
        cx = words.get("I", x if absolute_center else 0)
        cy = words.get("J", y if absolute_center else 0)
        if not absolute_center:
            cx, cy = x + cx, y + cy
    start_angle = atan2(y - cy, x - cx)
    end_angle = atan2(end[1] - cy, end[0] - cx)
    radius = max(hypot(x - cx, y - cy), hypot(end[0] - cx, end[1] - cy))
    sweep = (
        tau
        if start == end or words.get("P", 1) > 1
        else (direction * (end_angle - start_angle)) % tau
    )
    return [
        (axis, extent)
        for angle, axis, extent in (
            (0, "X", cx + radius),
            (pi / 2, "Y", cy + radius),
            (pi, "X", cx - radius),
            (3 * pi / 2, "Y", cy - radius),
        )
        if (direction * (angle - start_angle)) % tau <= sweep + 1e-10
    ]


def check_modal_output(
    program: str,
    selected: str,
    units: str,
    assigned: Assignment,
    *,
    continuous_safe_mm: float | None = None,
) -> None:
    absolute = False
    active_offset = None
    work_offset = assigned.work_offset
    scale = 1 if units == "mm" else 25.4
    limits = assigned.travel
    moved = False
    drill_cycle = False
    rotary = getattr(getattr(assigned, "profile", None), "rotary", None)
    parked = False
    z = float("-inf")
    position = {letter: 0.0 for letter in "ABC"}
    xy: dict[str, float] = {}
    arc = None
    plane = "17"
    absolute_center = False
    rapid = False
    active_units = None
    for block in _blocks(program, selected):
        codes = [
            word.lstrip("0") or "0" for word in re.findall(r"G(\d+(?:\.\d+)?)", block)
        ]
        if any(
            code in ("10", "28", "30", "52", "68", "69", "91", "92") for code in codes
        ):
            raise CommandError(
                "cam_post_unchecked_motion",
                "The controller emitted a coordinate change or machine move outside the checked job path.",
            )
        absolute |= "90" in codes
        for code in codes:
            if code in {"17", "18", "19"}:
                plane = code
            if code in {"90.1", "91.1"}:
                absolute_center = code == "90.1"
            if code in {
                "0",
                "1",
                "2",
                "3",
                "38.2",
                "73",
                "74",
                "80",
                "81",
                "82",
                "83",
                "84",
                "85",
            }:
                arc = code if code in {"2", "3"} else None
            if code in {"20", "21"}:
                active_units = "mm" if code == "21" else "inch"
            if code in {"0", "1", "2", "3"}:
                rapid = code == "0"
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
        angles = re.findall(r"([ABC])([-+]?(?:\d+(?:\.\d*)?|\.\d+))", block)
        if rotary is not None and (axes or angles) and active_units != units:
            raise CommandError(
                "cam_post_units",
                "Select the requested units before rotary machine motion.",
            )
        if "53" in codes:
            if (
                rotary is None
                or "0" not in codes
                or angles
                or len(axes) != 1
                or axes[0][0] != "Z"
                or abs(float(axes[0][1]) * scale - rotary.park_machine_z_mm) > 2e-5
            ):
                raise CommandError(
                    "cam_post_unchecked_motion",
                    "The controller emitted an unverified machine-coordinate move.",
                )
            parked = True
            z = rotary.park_machine_z_mm - limits.work_origin_machine_mm[2]
            continue
        next_z = next((float(value) * scale for axis, value in axes if axis == "Z"), z)
        if angles:
            changes = any(
                abs(float(value) - position[letter]) > 1e-5 for letter, value in angles
            )
            unsafe = (
                not parked or bool(axes)
                if continuous_safe_mm is None
                else rapid and changes and min(z, next_z) < continuous_safe_mm - 1e-5
            )
            if rotary is None or unsafe or not absolute or active_offset != work_offset:
                raise CommandError(
                    "cam_rotary_clearance",
                    "The index must follow the configured machine-Z retract.",
                )
            limits_by_axis = {axis.letter.upper(): axis for axis in rotary.axes}
            for letter, value in angles:
                limit = limits_by_axis.get(letter)
                if (
                    limit is None
                    or not limit.minimum_deg - 1e-5
                    <= float(value)
                    <= limit.maximum_deg + 1e-5
                ):
                    raise CommandError(
                        "cam_rotary_limit",
                        f"Posted {letter}{value} exceeds configured rotary travel.",
                    )
                position[letter] = float(value)
        if drill_cycle:
            retract_words = "RO" if selected == "dynapath" else "R"
            axes.extend(
                ("Z", value)
                for value in re.findall(
                    rf"[{retract_words}]([-+]?(?:\d+(?:\.\d*)?|\.\d+))", block
                )
            )
        if rotary is not None:
            target = xy | {axis: float(value) for axis, value in axes if axis in "XY"}
            center_words = {
                letter: float(value)
                for letter, value in re.findall(
                    r"([IJRKP])([-+]?(?:\d+(?:\.\d*)?|\.\d+))", block
                )
            }
            if arc and (axes or center_words.keys() & {"I", "J", "K", "R"}):
                if plane != "17" or len(xy) != 2 or "K" in center_words:
                    raise CommandError(
                        "cam_post_unchecked_motion",
                        "Cannot verify a posted arc outside the known XY plane.",
                    )
                axes.extend(
                    (axis, str(value))
                    for axis, value in _arc_extrema(
                        (xy["X"], xy["Y"]),
                        (target["X"], target["Y"]),
                        center_words,
                        arc == "2",
                        absolute_center,
                    )
                )
            xy = target
        if axes and (not absolute or active_offset != work_offset):
            raise CommandError(
                "cam_post_work_offset",
                "The controller did not select the configured work offset in absolute mode before motion.",
            )
        for axis, value in axes:
            parked = False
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
        z = next_z
    if not moved:
        raise CommandError(
            "cam_post_failed", "The controller did not emit any XYZ motion."
        )
