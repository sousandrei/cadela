from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from .arguments import (
    CommandError,
    dimension,
    element_name,
    label,
    number,
    parameters,
    request_parser,
    vector,
)
from .measurement import geometry_signature

JointKind = Literal[
    "fixed",
    "revolute",
    "slider",
    "cylindrical",
    "ball",
    "distance",
    "parallel",
    "perpendicular",
    "angle",
    "rack_pinion",
    "screw",
    "gears",
    "belt",
]


@dataclass(frozen=True)
class AssemblyTarget:
    document_id: str
    assembly_id: str


@dataclass(frozen=True)
class CreateAssembly:
    document_id: str
    label: str | None = None


@dataclass(frozen=True)
class InspectAssembly(AssemblyTarget):
    offset: int = 0
    limit: int = 25


@dataclass(frozen=True)
class InsertAssemblyComponent(AssemblyTarget):
    source_object_id: str
    source_document_id: str | None = None
    label: str | None = None


@dataclass(frozen=True)
class RelinkAssemblyComponent(AssemblyTarget):
    component_id: str
    source_object_id: str
    source_document_id: str | None = None
    repairs: tuple[ConnectorRepair, ...] = ()


@dataclass(frozen=True)
class SetComponentGrounded(AssemblyTarget):
    component_id: str
    grounded: bool


@dataclass(frozen=True)
class Connector:
    component_id: str
    subelement: str | None = None
    signature: str | None = None
    translation_mm: tuple[float, float, float] = (0, 0, 0)
    rotation_deg: tuple[float, float, float] = (0, 0, 0)


@dataclass(frozen=True)
class ConnectorRepair:
    joint_id: str
    subelement: str | None = None
    signature: str | None = None


@dataclass(frozen=True)
class JointLimits:
    minimum_mm: float | None = None
    maximum_mm: float | None = None
    minimum_deg: float | None = None
    maximum_deg: float | None = None


@dataclass(frozen=True)
class ScrewCoupling:
    kind: Literal["screw"]
    lead_mm_per_turn: float


@dataclass(frozen=True)
class GearCoupling:
    kind: Literal["gears"]
    first_radius_mm: float
    second_radius_mm: float
    same_direction: bool = False


@dataclass(frozen=True)
class RackPinionCoupling:
    kind: Literal["rack_pinion"]
    pitch_radius_mm: float


@dataclass(frozen=True)
class BeltCoupling:
    kind: Literal["belt"]
    first_radius_mm: float
    second_radius_mm: float


Coupling = ScrewCoupling | GearCoupling | RackPinionCoupling | BeltCoupling


@dataclass(frozen=True)
class JointDefinition:
    kind: JointKind
    first: Connector
    second: Connector
    label: str | None = None
    coupling: Coupling | None = None
    limits: JointLimits | None = None
    distance_mm: float | None = None
    angle_deg: float | None = None


@dataclass(frozen=True)
class CreateAssemblyJoint(AssemblyTarget):
    joint: JointDefinition


@dataclass(frozen=True)
class EditAssemblyJoint(AssemblyTarget):
    joint_id: str
    joint: JointDefinition


@dataclass(frozen=True)
class InspectAssemblyJoint(AssemblyTarget):
    joint_id: str


@dataclass(frozen=True)
class SolveAssembly(AssemblyTarget):
    pass


@dataclass(frozen=True)
class SetAssemblyJointPosition(AssemblyTarget):
    joint_id: str
    position_mm: float | None = None
    angle_deg: float | None = None


def _rotation(value: object) -> tuple[float, float, float]:
    args = parameters(value, "yaw", "pitch", "roll")
    return (
        number(args["yaw"], "yaw"),
        number(args["pitch"], "pitch"),
        number(args["roll"], "roll"),
    )


def _page_limit(value: object) -> int:
    if type(value) is not int or not 1 <= value <= 50:
        raise CommandError(
            "invalid_arguments", "limit must be an integer from 1 to 50."
        )
    return value


def _connector(value: object) -> Connector:
    connector = _parse_connector(value)
    if connector.signature is not None and not (connector.subelement or "").startswith(
        ("Face", "Edge")
    ):
        raise CommandError("invalid_arguments", "A signature requires a face or edge.")
    return connector


_parse_connector = request_parser(
    Connector,
    subelement=lambda value: element_name(value, allow_vertex=True),
    signature=geometry_signature,
    translation_mm=vector,
    rotation_deg=_rotation,
)
_parse_repair = request_parser(
    ConnectorRepair,
    subelement=lambda value: element_name(value, allow_vertex=True),
    signature=geometry_signature,
)


def _repairs(value: object) -> tuple[ConnectorRepair, ...]:
    if not isinstance(value, list) or len(value) > 16:
        raise CommandError("invalid_arguments", "Supply at most 16 connector repairs.")
    repairs = tuple(_parse_repair(item) for item in value)
    if len({repair.joint_id for repair in repairs}) != len(repairs):
        raise CommandError("invalid_arguments", "Use each joint ID once.")
    if any(
        repair.signature is not None
        and not (repair.subelement or "").startswith(("Face", "Edge"))
        for repair in repairs
    ):
        raise CommandError("invalid_arguments", "A signature requires a face or edge.")
    return repairs


_screw = request_parser(ScrewCoupling)
_gears = request_parser(
    GearCoupling,
    first_radius_mm=lambda value: dimension(value, "first_radius_mm"),
    second_radius_mm=lambda value: dimension(value, "second_radius_mm"),
)


_rack_pinion = request_parser(
    RackPinionCoupling,
    pitch_radius_mm=lambda value: dimension(value, "pitch_radius_mm"),
)
_belt = request_parser(
    BeltCoupling,
    first_radius_mm=lambda value: dimension(value, "first_radius_mm"),
    second_radius_mm=lambda value: dimension(value, "second_radius_mm"),
)


def _coupling(value: object) -> Coupling:
    args = parameters(
        value,
        "kind",
        optional=(
            "lead_mm_per_turn",
            "pitch_radius_mm",
            "first_radius_mm",
            "second_radius_mm",
            "same_direction",
        ),
    )
    if args["kind"] == "screw":
        result = _screw(value)
        if result.lead_mm_per_turn != 0:
            return result
    elif args["kind"] == "gears":
        return _gears(value)
    elif args["kind"] == "rack_pinion":
        return _rack_pinion(value)
    elif args["kind"] == "belt":
        return _belt(value)
    raise CommandError(
        "invalid_arguments", "Supply the matching joint coupling settings."
    )


_joint = request_parser(
    JointDefinition,
    first=_connector,
    second=_connector,
    label=label,
    coupling=_coupling,
    limits=request_parser(JointLimits),
)

Mutation = (
    CreateAssembly
    | InsertAssemblyComponent
    | RelinkAssemblyComponent
    | SetComponentGrounded
    | CreateAssemblyJoint
    | EditAssemblyJoint
    | SolveAssembly
    | SetAssemblyJointPosition
)
Request = Mutation | InspectAssembly | InspectAssemblyJoint

PARSERS: dict[str, Callable[[object], Request]] = {
    "create_assembly": request_parser(CreateAssembly, label=label),
    "inspect_assembly": request_parser(InspectAssembly, limit=_page_limit),
    "insert_assembly_component": request_parser(InsertAssemblyComponent, label=label),
    "relink_assembly_component": request_parser(
        RelinkAssemblyComponent, repairs=_repairs
    ),
    "set_component_grounded": request_parser(SetComponentGrounded),
    "create_assembly_joint": request_parser(CreateAssemblyJoint, joint=_joint),
    "edit_assembly_joint": request_parser(EditAssemblyJoint, joint=_joint),
    "inspect_assembly_joint": request_parser(InspectAssemblyJoint),
    "solve_assembly": request_parser(SolveAssembly),
    "set_assembly_joint_position": request_parser(SetAssemblyJointPosition),
}
