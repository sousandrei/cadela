from __future__ import annotations

from importlib import import_module
from math import atan2, cos, degrees, radians
from typing import TYPE_CHECKING, TypedDict

import FreeCAD as App

from .measurement import validate_subelement
from .native import (
    ObjectIdentity,
    object_identity,
    require_document,
    require_object,
    require_shape,
    require_subelement,
    undoable_transaction,
)
from .objects import Placement, placement_info
from .protocol import CommandError
from .protocol import assembly as requests

if TYPE_CHECKING:
    from types import ModuleType

_JOINT_DOF = {"Fixed": 0, "Revolute": 1, "Slider": 1, "Cylindrical": 2}
_COUPLINGS = ("Screw", "Gears", "RackPinion", "Belt")
_GEOMETRIC_JOINTS = ("Ball", "Distance", "Parallel", "Perpendicular", "Angle")
_VERIFIED_JOINTS = (*_JOINT_DOF, "Ball", "Parallel", "Perpendicular", "Angle")
_SOLVER_FAILURES = {
    -1: "solver_error",
    -2: "redundant_constraints",
    -3: "conflicting_constraints",
    -4: "overconstrained",
    -5: "malformed_constraints",
    -6: "no_grounded_component",
}
_LIMITS = ("EnableAngleMax", "EnableAngleMin", "EnableLengthMax", "EnableLengthMin")
_LIMIT_PROPERTIES = {
    "minimum_mm": "LengthMin",
    "maximum_mm": "LengthMax",
    "minimum_deg": "AngleMin",
    "maximum_deg": "AngleMax",
}
_PAGE_MAX = 50


class AssemblyComponent(ObjectIdentity):
    source: ObjectIdentity | None
    placement: Placement
    grounded: bool


class JointEndpoint(TypedDict):
    component_id: str | None
    subelement: str | None
    frame: Placement
    offset: Placement


class AssemblyJoint(ObjectIdentity):
    assembly_id: str
    kind: str
    first: JointEndpoint
    second: JointEndpoint
    suppressed: bool
    valid: bool
    coupling: CouplingInfo | None
    limits: LimitInfo
    distance_mm: float | None
    angle_deg: float | None


class LimitInfo(TypedDict):
    minimum_mm: float | None
    maximum_mm: float | None
    minimum_deg: float | None
    maximum_deg: float | None


class ScrewInfo(TypedDict):
    kind: str
    lead_mm_per_turn: float


class GearInfo(TypedDict):
    kind: str
    first_radius_mm: float
    second_radius_mm: float
    same_direction: bool


class RackPinionInfo(TypedDict):
    kind: str
    pitch_radius_mm: float


class BeltInfo(TypedDict):
    kind: str
    first_radius_mm: float
    second_radius_mm: float


CouplingInfo = ScrewInfo | GearInfo | RackPinionInfo | BeltInfo


class AssemblyInfo(ObjectIdentity):
    components: list[AssemblyComponent]
    joints: list[ObjectIdentity]
    simulations: list[ObjectIdentity]
    component_count: int
    joint_count: int
    simulation_count: int
    next_offset: int | None


class AssemblySolve(TypedDict):
    document_id: str
    assembly_id: str
    solver_code: int
    status: str
    applied: bool
    degrees_of_freedom: int | None
    freedom_source: str | None
    unconnected_component_ids: list[str]
    invalid_joint_ids: list[str]
    unsatisfied_joint_ids: list[str]
    diagnostics_truncated: bool


class AssemblyMotion(TypedDict):
    joint: AssemblyJoint
    position_mm: float
    angle_deg: float
    solve: AssemblySolve


class _SolveRejected(Exception):
    def __init__(self, report: AssemblySolve) -> None:
        super().__init__(report["status"])
        self.report = report


def _joint_module() -> ModuleType:
    try:
        import_module("Assembly")
        return import_module("JointObject")
    except ImportError as error:
        raise CommandError(
            "assembly_unavailable",
            "The installed FreeCAD build has no usable native Assembly workbench.",
        ) from error


def _assembly(request: requests.AssemblyTarget) -> App.DocumentObject:
    document = require_document(request.document_id)
    assembly = require_object(document, request.assembly_id)
    if assembly.TypeId != "Assembly::AssemblyObject":
        raise CommandError("invalid_assembly", "Select a native FreeCAD Assembly.")
    return assembly


def _joint_group(assembly: App.DocumentObject) -> App.DocumentObject:
    for obj in assembly.Group:
        if obj.TypeId == "Assembly::JointGroup":
            return obj
    raise CommandError("invalid_assembly", "The Assembly has no native joint group.")


def _members(assembly: App.DocumentObject) -> list[App.DocumentObject]:
    return [
        obj
        for obj in assembly.Group
        if obj.isDerivedFrom("App::Link")
        or obj.isDerivedFrom("Part::Feature")
        or obj.TypeId
        in ("App::Part", "Assembly::AssemblyLink", "Assembly::AssemblyObject")
    ]


def _component(assembly: App.DocumentObject, name: str) -> App.DocumentObject:
    for obj in _members(assembly):
        if obj.Name == name:
            return obj
    raise CommandError(
        "invalid_component", f"{name!r} is not a direct component of this Assembly."
    )


def _component_info(
    assembly: App.DocumentObject, obj: App.DocumentObject
) -> AssemblyComponent:
    source = _linked_source(obj)
    return {
        **object_identity(assembly.Document, obj),
        "source": object_identity(source.Document, source)
        if source is not None and source != obj
        else None,
        "placement": placement_info(obj.Placement),
        "grounded": assembly.isPartGrounded(obj),
    }


def _linked_source(obj: App.DocumentObject) -> App.DocumentObject | None:
    if obj.TypeId == "Assembly::AssemblyLink":
        return obj.LinkedObject
    if obj.isDerivedFrom("App::Link"):
        return obj.getLinkedObject(False)
    return None


def _joints(assembly: App.DocumentObject) -> list[App.DocumentObject]:
    return [obj for obj in _joint_group(assembly).Group if hasattr(obj, "JointType")]


def _joint(assembly: App.DocumentObject, name: str) -> App.DocumentObject:
    for obj in _joints(assembly):
        if obj.Name == name:
            return obj
    raise CommandError("invalid_joint", f"{name!r} is not a joint in this Assembly.")


def _endpoint(
    ref: tuple[App.DocumentObject, list[str]] | None,
    frame: App.Placement,
    offset: App.Placement,
) -> JointEndpoint:
    return {
        "component_id": ref[0].Name if ref and ref[0] is not None else None,
        "subelement": ref[1][0] or None if ref and ref[1] else None,
        "frame": placement_info(frame),
        "offset": placement_info(offset),
    }


def _joint_info(
    assembly: App.DocumentObject, joint: App.DocumentObject
) -> AssemblyJoint:
    return {
        **object_identity(assembly.Document, joint),
        "assembly_id": assembly.Name,
        "kind": "rack_pinion"
        if joint.JointType == "RackPinion"
        else joint.JointType.lower(),
        "first": _endpoint(joint.Reference1, joint.Placement1, joint.Offset1),
        "second": _endpoint(joint.Reference2, joint.Placement2, joint.Offset2),
        "suppressed": joint.Suppressed,
        "valid": joint.isValid(),
        "coupling": _coupling_info(joint),
        "limits": _limit_info(joint),
        "distance_mm": _native_number(joint, "Distance")
        if joint.JointType == "Distance"
        else None,
        "angle_deg": _native_number(joint, "Angle")
        if joint.JointType == "Angle"
        else None,
    }


def _native_number(obj: App.DocumentObject, name: str) -> float:
    quantity = getattr(obj, name)
    return float(getattr(quantity, "Value", quantity))


def _limit_value(joint: App.DocumentObject, name: str) -> float | None:
    return (
        _native_number(joint, name) if getattr(joint, f"Enable{name}", False) else None
    )


def _limit_info(joint: App.DocumentObject) -> LimitInfo:
    return {
        "minimum_mm": _limit_value(joint, "LengthMin"),
        "maximum_mm": _limit_value(joint, "LengthMax"),
        "minimum_deg": _limit_value(joint, "AngleMin"),
        "maximum_deg": _limit_value(joint, "AngleMax"),
    }


def _coupling_info(joint: App.DocumentObject) -> CouplingInfo | None:
    if joint.JointType == "Screw":
        return {"kind": "screw", "lead_mm_per_turn": _native_number(joint, "Distance")}
    if joint.JointType == "Gears":
        second = _native_number(joint, "Distance2")
        return {
            "kind": "gears",
            "first_radius_mm": _native_number(joint, "Distance"),
            "second_radius_mm": abs(second),
            "same_direction": second < 0,
        }
    if joint.JointType == "RackPinion":
        return {
            "kind": "rack_pinion",
            "pitch_radius_mm": _native_number(joint, "Distance"),
        }
    if joint.JointType == "Belt":
        return {
            "kind": "belt",
            "first_radius_mm": _native_number(joint, "Distance"),
            "second_radius_mm": _native_number(joint, "Distance2"),
        }
    return None


def _info(
    assembly: App.DocumentObject, offset: int = 0, limit: int = 25
) -> AssemblyInfo:
    components = _members(assembly)
    joints = _joints(assembly)
    simulations = [
        obj
        for group in assembly.Group
        if group.TypeId == "Assembly::SimulationGroup"
        for obj in group.Group
        if hasattr(obj, "aTimeStart")
    ]
    end = offset + limit
    return {
        **object_identity(assembly.Document, assembly),
        "components": [
            _component_info(assembly, obj) for obj in components[offset:end]
        ],
        "joints": [
            object_identity(assembly.Document, obj) for obj in joints[offset:end]
        ],
        "simulations": [
            object_identity(assembly.Document, obj) for obj in simulations[offset:end]
        ],
        "component_count": len(components),
        "joint_count": len(joints),
        "simulation_count": len(simulations),
        "next_offset": end
        if end < max(len(components), len(joints), len(simulations))
        else None,
    }


def create_assembly(request: requests.CreateAssembly) -> AssemblyInfo:
    document = require_document(request.document_id)
    _joint_module()
    with undoable_transaction(document, "Cadela: Create assembly"):
        assembly = document.addObject("Assembly::AssemblyObject", "Assembly")
        assembly.newObject("Assembly::JointGroup", "Joints")
        if request.label is not None:
            assembly.Label = request.label
        document.recompute()
        return _info(assembly)


def inspect_assembly(request: requests.InspectAssembly) -> AssemblyInfo:
    return _info(_assembly(request), request.offset, request.limit)


def _source(
    assembly: App.DocumentObject, document_id: str | None, object_id: str
) -> App.DocumentObject:
    document = (
        require_document(document_id) if document_id is not None else assembly.Document
    )
    if document != assembly.Document and not document.FileName:
        raise CommandError(
            "source_document_unsaved",
            "Save the external component document before linking it.",
        )
    source = require_object(document, object_id)
    if (
        source == assembly
        or source in assembly.Group
        or assembly in source.OutListRecursive
        or source.TypeId == "Assembly::AssemblyLink"
    ):
        raise CommandError(
            "invalid_source", "Choose an independent component outside this Assembly."
        )
    require_shape(source)
    return source


def _set_link(
    assembly: App.DocumentObject,
    link: App.DocumentObject,
    source: App.DocumentObject,
    placement: App.Placement | None = None,
) -> None:
    if link.TypeId == "Assembly::AssemblyLink":
        link.LinkedObject = source
        if placement is not None:
            link.Placement = placement
    else:
        link.setLink(source)
        if placement is not None:
            link.LinkPlacement = placement
    assembly.Document.recompute()
    if not link.isValid() or _linked_source(link) != source:
        raise CommandError(
            "link_failed",
            f"FreeCAD did not resolve the component: {link.getStatusString()}",
        )
    require_shape(link)


def insert_assembly_component(
    request: requests.InsertAssemblyComponent,
) -> AssemblyComponent:
    assembly = _assembly(request)
    source = _source(assembly, request.source_document_id, request.source_object_id)
    with undoable_transaction(assembly.Document, "Cadela: Insert assembly component"):
        if source.TypeId == "Assembly::AssemblyObject":
            link = assembly.newObject("Assembly::AssemblyLink", "Subassembly")
            link.Rigid = True
        else:
            link = assembly.newObject("App::Link", "Component")
            link.LinkTransform = False
        _set_link(assembly, link, source)
        link.Label = request.label or source.Label
        return _component_info(assembly, link)


def relink_assembly_component(
    request: requests.RelinkAssemblyComponent,
) -> AssemblyComponent:
    assembly = _assembly(request)
    link = _component(assembly, request.component_id)
    source = _source(assembly, request.source_document_id, request.source_object_id)
    if link.TypeId not in ("App::Link", "Assembly::AssemblyLink"):
        raise CommandError("invalid_link", "Relinking requires a linked component.")
    if (link.TypeId == "Assembly::AssemblyLink") != (
        source.TypeId == "Assembly::AssemblyObject"
    ):
        raise CommandError(
            "invalid_link",
            "Replace a subassembly with another assembly, or a component with another component.",
        )
    if source == _linked_source(link) and not request.repairs:
        return _component_info(assembly, link)
    affected = {
        joint.Name: (joint, side)
        for joint in _joints(assembly)
        for side in ("Reference1", "Reference2")
        if (ref := getattr(joint, side)) and ref[0] == link and any(ref[1])
    }
    if affected.keys() != {item.joint_id for item in request.repairs}:
        missing = sorted(affected.keys() - {item.joint_id for item in request.repairs})
        raise CommandError(
            "joint_reference_in_use",
            f"Supply a replacement reference for each affected geometric joint. Missing: {', '.join(missing) or 'none'}.",
        )
    placement = link.Placement
    with undoable_transaction(
        assembly.Document, "Cadela: Relink assembly component", refresh_on_abort=link
    ):
        _set_link(assembly, link, source, placement)
        for repair in request.repairs:
            joint, side = affected[repair.joint_id]
            name = repair.subelement or ""
            if name:
                name = validate_subelement(link, name, repair.signature)
                require_subelement(link, name)
            setattr(joint, side, (link, [name, name]))
            joint.recompute()
            if not joint.isValid():
                raise CommandError(
                    "invalid_joint",
                    f"FreeCAD rejected replacement reference on {joint.Name}.",
                )
        return _component_info(assembly, link)


def set_component_grounded(request: requests.SetComponentGrounded) -> AssemblyComponent:
    assembly = _assembly(request)
    obj = _component(assembly, request.component_id)
    group = _joint_group(assembly)
    existing = [
        joint for joint in group.Group if getattr(joint, "ObjectToGround", None) == obj
    ]
    if bool(existing) == request.grounded:
        return _component_info(assembly, obj)
    modules = _joint_module()
    with undoable_transaction(assembly.Document, "Cadela: Set assembly grounding"):
        if request.grounded:
            ground = group.newObject("App::FeaturePython", "GroundedJoint")
            modules.GroundedJoint(ground, obj)
            modules.ViewProviderGroundedJoint(ground.ViewObject)
            ground.ViewObject.Visibility = False
        else:
            for ground in existing:
                ground.Proxy.setReadOnly(ground, False)
                assembly.Document.removeObject(ground.Name)
        assembly.Document.recompute()
        if assembly.isPartGrounded(obj) != request.grounded:
            raise CommandError(
                "grounding_failed", "FreeCAD did not apply the requested grounding."
            )
        return _component_info(assembly, obj)


def _connector(
    assembly: App.DocumentObject, request: requests.Connector
) -> tuple[tuple[App.DocumentObject, list[str]], App.Placement]:
    obj = _component(assembly, request.component_id)
    name = request.subelement or ""
    if name:
        name = validate_subelement(obj, name, request.signature)
        require_subelement(obj, name)
    offset = App.Placement(
        App.Vector(*request.translation_mm), App.Rotation(*request.rotation_deg)
    )
    return (obj, [name, name]), offset


def _configure_limits(joint: App.DocumentObject, limits: requests.JointLimits) -> None:
    if not all(hasattr(joint, name) for name in _LIMITS):
        raise CommandError(
            "joint_limits_unavailable",
            "This FreeCAD build does not expose native joint limits.",
        )
    for lower, upper in (
        (limits.minimum_mm, limits.maximum_mm),
        (limits.minimum_deg, limits.maximum_deg),
    ):
        if lower is not None and upper is not None and lower > upper:
            raise CommandError(
                "invalid_limits",
                "Minimum limits must not exceed the corresponding maximum.",
            )
    for field, name in _LIMIT_PROPERTIES.items():
        value = getattr(limits, field)
        if value is not None:
            kinds = (
                ("Slider", "Cylindrical")
                if field.endswith("_mm")
                else ("Revolute", "Cylindrical")
            )
            if joint.JointType not in kinds or (
                field.endswith("_deg") and not -180 <= value <= 180
            ):
                raise CommandError(
                    "invalid_limits", "The requested limits do not fit the joint axis."
                )
            setattr(joint, name, value)
        setattr(joint, f"Enable{name}", value is not None)


def _configure_coupling(
    assembly: App.DocumentObject,
    joint: App.DocumentObject,
    definition: requests.JointDefinition,
    first: App.DocumentObject,
    second: App.DocumentObject,
) -> None:
    coupling = definition.coupling
    if isinstance(coupling, requests.ScrewCoupling) and joint.JointType == "Screw":
        guides = ("Slider", "Revolute")
        joint.Distance = coupling.lead_mm_per_turn
    elif isinstance(coupling, requests.GearCoupling) and joint.JointType == "Gears":
        guides = ("Revolute", "Revolute")
        joint.Distance = coupling.first_radius_mm
        joint.Distance2 = (
            -coupling.second_radius_mm
            if coupling.same_direction
            else coupling.second_radius_mm
        )
    elif (
        isinstance(coupling, requests.RackPinionCoupling)
        and joint.JointType == "RackPinion"
    ):
        guides = ("Slider", "Revolute")
        joint.Distance = coupling.pitch_radius_mm
    elif isinstance(coupling, requests.BeltCoupling) and joint.JointType == "Belt":
        guides = ("Revolute", "Revolute")
        joint.Distance = coupling.first_radius_mm
        joint.Distance2 = coupling.second_radius_mm
    elif coupling is None and joint.JointType in (*_JOINT_DOF, *_GEOMETRIC_JOINTS):
        return
    else:
        raise CommandError(
            "invalid_coupling", "Supply the matching joint coupling settings."
        )
    candidates = _joints(assembly)
    for component, kind in zip((first, second), guides, strict=True):
        if not any(
            candidate.JointType == kind
            and candidate.isValid()
            and not candidate.Suppressed
            and any(
                ref and ref[0] == component
                for ref in (candidate.Reference1, candidate.Reference2)
            )
            for candidate in candidates
        ):
            raise CommandError(
                "missing_guide_joint",
                f"{component.Name} requires an active {kind.lower()} guide joint.",
            )


def _native_kind(kind: requests.JointKind) -> str:
    return "RackPinion" if kind == "rack_pinion" else kind.capitalize()


def _configure_joint(
    assembly: App.DocumentObject,
    joint: App.DocumentObject,
    definition: requests.JointDefinition,
) -> None:
    first, first_offset = _connector(assembly, definition.first)
    second, second_offset = _connector(assembly, definition.second)
    if first[0] == second[0]:
        raise CommandError(
            "invalid_joint", "A joint requires two different components."
        )
    # Assign offsets with disconnected references to avoid FreeCAD's interactive pre-solve.
    previous_kind = joint.JointType
    joint.Reference1 = joint.Reference2 = None
    joint.Detach1 = joint.Detach2 = False
    joint.JointType = _native_kind(definition.kind)
    if joint.JointType == "Distance":
        if definition.distance_mm is None:
            raise CommandError(
                "invalid_arguments", "A distance joint requires distance_mm."
            )
        joint.Distance = definition.distance_mm
    if joint.JointType == "Angle":
        if definition.angle_deg is None:
            raise CommandError(
                "invalid_arguments", "An angle joint requires angle_deg."
            )
        joint.Angle = definition.angle_deg
    _configure_coupling(assembly, joint, definition, first[0], second[0])
    if definition.limits is not None:
        _configure_limits(joint, definition.limits)
    elif previous_kind != joint.JointType and all(
        hasattr(joint, name) for name in _LIMITS
    ):
        _configure_limits(joint, requests.JointLimits())
    joint.Offset1 = first_offset
    joint.Offset2 = second_offset
    joint.Reference1 = first
    joint.Reference2 = second
    if definition.label is not None:
        joint.Label = definition.label
    joint.recompute()
    if not joint.isValid():
        raise CommandError(
            "invalid_joint",
            f"FreeCAD rejected the connector: {joint.getStatusString()}.",
        )


def create_assembly_joint(request: requests.CreateAssemblyJoint) -> AssemblyJoint:
    assembly = _assembly(request)
    modules = _joint_module()
    kind = _native_kind(request.joint.kind)
    if kind not in modules.JointTypes:
        raise CommandError(
            "unsupported_joint", f"This FreeCAD build does not expose {kind} joints."
        )
    with undoable_transaction(assembly.Document, "Cadela: Create assembly joint"):
        joint = _joint_group(assembly).newObject("App::FeaturePython", f"{kind}Joint")
        modules.Joint(joint, modules.JointTypes.index(kind))
        modules.ViewProviderJoint(joint.ViewObject)
        _configure_joint(assembly, joint, request.joint)
        joint.ViewObject.Visibility = False
        return _joint_info(assembly, joint)


def edit_assembly_joint(request: requests.EditAssemblyJoint) -> AssemblyJoint:
    assembly = _assembly(request)
    joint = _joint(assembly, request.joint_id)
    if (
        joint.JointType not in (*_JOINT_DOF, *_COUPLINGS, *_GEOMETRIC_JOINTS)
        or _native_kind(request.joint.kind) not in _joint_module().JointTypes
    ):
        raise CommandError(
            "unsupported_joint",
            "Choose a supported native joint.",
        )
    with undoable_transaction(assembly.Document, "Cadela: Edit assembly joint"):
        _configure_joint(assembly, joint, request.joint)
        return _joint_info(assembly, joint)


def inspect_assembly_joint(request: requests.InspectAssemblyJoint) -> AssemblyJoint:
    assembly = _assembly(request)
    return _joint_info(assembly, _joint(assembly, request.joint_id))


def _connections(
    assembly: App.DocumentObject,
    omit_joint: str | None = None,
) -> tuple[dict[str, set[str]], list[str], list[App.DocumentObject], list[str]]:
    members = _members(assembly)
    points: dict[str, set[str]] = {obj.Name: set() for obj in members}
    grounded = [obj.Name for obj in members if assembly.isPartGrounded(obj)]
    active = []
    invalid = []
    for joint in _joints(assembly):
        if joint.Suppressed or joint.Name == omit_joint:
            continue
        first, second = joint.Reference1, joint.Reference2
        if (
            not joint.isValid()
            or not first
            or not second
            or first[0] is None
            or second[0] is None
        ):
            invalid.append(joint.Name)
            continue
        first_id, second_id = first[0].Name, second[0].Name
        if first_id not in points or second_id not in points or first_id == second_id:
            invalid.append(joint.Name)
            continue
        points[first_id].add(second_id)
        points[second_id].add(first_id)
        active.append(joint)
    return points, grounded, active, invalid


def _reachable(points: dict[str, set[str]], roots: list[str]) -> set[str]:
    reached = set(roots)
    pending = list(roots)
    while pending:
        for target in points[pending.pop()] - reached:
            reached.add(target)
            pending.append(target)
    return reached


def _relative_frame(joint: App.DocumentObject) -> App.Placement:
    first = joint.Reference1[0].Placement * joint.Placement1
    second = joint.Reference2[0].Placement * joint.Placement2
    return first.inverse() * second


def _joint_satisfied(joint: App.DocumentObject) -> bool:
    relative = _relative_frame(joint)
    kind = joint.JointType
    if kind == "Ball":
        return relative.Base.Length <= 1e-5
    z_axis = App.Vector(0, 0, 1)
    rotated_z = relative.Rotation.multVec(z_axis)
    if kind == "Parallel":
        return z_axis.cross(rotated_z).Length <= 1e-6
    if kind == "Perpendicular":
        return abs(rotated_z.z) <= 1e-6
    if kind == "Angle":
        return abs(rotated_z.z - cos(radians(_native_number(joint, "Angle")))) <= 1e-6
    if kind in ("Fixed", "Revolute"):
        distance = relative.Base.Length
    else:
        distance = App.Vector(relative.Base.x, relative.Base.y, 0).Length
    if distance > 1e-5 or not _limits_satisfied(joint, relative):
        return False
    if kind in ("Revolute", "Cylindrical"):
        return z_axis.cross(rotated_z).Length <= 1e-6
    x_axis = App.Vector(1, 0, 0)
    return (rotated_z - z_axis).Length <= 1e-6 and (
        relative.Rotation.multVec(x_axis) - x_axis
    ).Length <= 1e-6


def _limits_satisfied(joint: App.DocumentObject, relative: App.Placement) -> bool:
    position, angle = _axial_pose(relative)
    for property_name, value, sign in (
        ("LengthMin", position, 1),
        ("LengthMax", position, -1),
        ("AngleMin", angle, 1),
        ("AngleMax", angle, -1),
    ):
        limit = _limit_value(joint, property_name)
        if limit is not None and (value - limit) * sign < -1e-5:
            return False
    return True


def _solve(assembly: App.DocumentObject) -> AssemblySolve:
    points, grounded, joints, invalid = _connections(assembly)
    reached = _reachable(points, grounded)
    unconnected = sorted(points.keys() - reached)
    nominal = None
    unsatisfied = []
    if not grounded:
        code = -6
    elif invalid:
        code = -5
    else:
        code = assembly.solve(False)
        if code == 0:
            unsatisfied = [
                joint.Name
                for joint in joints
                if joint.JointType in _VERIFIED_JOINTS
                and joint.Reference1[0].Name in reached
                and not _joint_satisfied(joint)
            ]
        if (
            code == 0
            and not unsatisfied
            and not unconnected
            and len(grounded) == 1
            and len(joints) == len(points) - 1
            and all(
                joint.JointType in _JOINT_DOF
                and not any(getattr(joint, name, False) for name in _LIMITS)
                for joint in joints
            )
        ):
            nominal = sum(_JOINT_DOF[joint.JointType] for joint in joints)
    status = _SOLVER_FAILURES.get(code, "solver_error")
    if unsatisfied:
        status = "unsatisfied_joints"
    elif code == 0:
        status = (
            "underconstrained"
            if unconnected or (nominal is not None and nominal > 0)
            else "solved"
        )
    report: AssemblySolve = {
        "document_id": assembly.Document.Name,
        "assembly_id": assembly.Name,
        "solver_code": code,
        "status": status,
        "applied": code == 0 and not unsatisfied,
        "degrees_of_freedom": nominal,
        "freedom_source": "grounded_joint_tree" if nominal is not None else None,
        "unconnected_component_ids": unconnected[:_PAGE_MAX],
        "invalid_joint_ids": invalid[:_PAGE_MAX],
        "unsatisfied_joint_ids": unsatisfied[:_PAGE_MAX],
        "diagnostics_truncated": max(len(unconnected), len(invalid), len(unsatisfied))
        > _PAGE_MAX,
    }
    if not report["applied"]:
        raise _SolveRejected(report)
    return report


def solve_assembly(request: requests.SolveAssembly) -> AssemblySolve:
    assembly = _assembly(request)
    try:
        with undoable_transaction(assembly.Document, "Cadela: Solve assembly"):
            return _solve(assembly)
    except _SolveRejected as error:
        return error.report


def _axial_pose(relative: App.Placement) -> tuple[float, float]:
    direction = relative.Rotation.multVec(App.Vector(1, 0, 0))
    return relative.Base.z, degrees(atan2(direction.y, direction.x))


def set_assembly_joint_position(
    request: requests.SetAssemblyJointPosition,
) -> AssemblyMotion:
    assembly = _assembly(request)
    joint = _joint(assembly, request.joint_id)
    first, second = joint.Reference1, joint.Reference2
    if (
        joint.Suppressed
        or not joint.isValid()
        or not first
        or not second
        or first[0] is None
        or second[0] is None
    ):
        raise CommandError(
            "invalid_joint", "Select an active, valid joint with two references."
        )
    slide = joint.JointType in ("Slider", "Cylindrical")
    rotate = joint.JointType in ("Revolute", "Cylindrical")
    distance, angle = request.position_mm, request.angle_deg
    if (
        (distance is None and angle is None)
        or (distance is not None and not slide)
        or (angle is not None and not rotate)
    ):
        raise CommandError(
            "invalid_motion",
            "Supply a position or angle supported by the selected joint.",
        )

    fixed = _component(assembly, first[0].Name)
    moving = _component(assembly, second[0].Name)
    points, grounded, _, invalid = _connections(assembly, omit_joint=joint.Name)
    reached = _reachable(points, grounded)
    if invalid or fixed.Name not in reached or moving.Name in reached:
        raise CommandError(
            "motion_unavailable",
            "The first connector must reach ground without this joint, and the second must be free of any other path to ground.",
        )

    frame = fixed.Placement * joint.Placement1
    current_z, current_angle = _axial_pose(_relative_frame(joint))
    target_z = distance if distance is not None else (current_z if slide else 0)
    target_angle = angle if angle is not None else (current_angle if rotate else 0)
    pose = App.Placement(
        App.Vector(0, 0, target_z),
        App.Rotation(App.Vector(0, 0, 1), target_angle % 360),
    )
    try:
        with undoable_transaction(assembly.Document, "Cadela: Position assembly joint"):
            moving.Placement = frame * pose * joint.Placement2.inverse()
            report = _solve(assembly)
            actual_z, actual_angle = _axial_pose(_relative_frame(joint))
            if (distance is not None and abs(actual_z - distance) > 1e-5) or (
                angle is not None
                and abs((actual_angle - angle + 180) % 360 - 180) > 1e-5
            ):
                raise CommandError(
                    "motion_unreachable",
                    "The solver could not reach the requested joint pose.",
                )
            return {
                "joint": _joint_info(assembly, joint),
                "position_mm": actual_z,
                "angle_deg": actual_angle,
                "solve": report,
            }
    except _SolveRejected as error:
        raise CommandError(
            "solve_failed",
            f"The assembly solver rejected the motion: {error.report['status']}.",
        ) from error
