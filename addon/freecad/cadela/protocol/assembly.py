from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from .arguments import (
    CommandError,
    element_name,
    label,
    number,
    parameters,
    request_parser,
    vector,
)
from .measurement import geometry_signature

JointKind = Literal["fixed", "revolute", "slider", "cylindrical"]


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
class JointDefinition:
    kind: JointKind
    first: Connector
    second: Connector
    label: str | None = None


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
_joint = request_parser(
    JointDefinition, first=_connector, second=_connector, label=label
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
    "relink_assembly_component": request_parser(RelinkAssemblyComponent),
    "set_component_grounded": request_parser(SetComponentGrounded),
    "create_assembly_joint": request_parser(CreateAssemblyJoint, joint=_joint),
    "edit_assembly_joint": request_parser(EditAssemblyJoint, joint=_joint),
    "inspect_assembly_joint": request_parser(InspectAssemblyJoint),
    "solve_assembly": request_parser(SolveAssembly),
    "set_assembly_joint_position": request_parser(SetAssemblyJointPosition),
}
