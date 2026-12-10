from dataclasses import dataclass
from typing import Literal

from .arguments import (
    CommandError,
    label,
    nonempty_string,
    number,
    request_parser,
    tagged_kind,
    vector,
)
from .assembly import AssemblyTarget


@dataclass(frozen=True)
class AngularDrive:
    kind: Literal["angular"]
    delta_deg: float


@dataclass(frozen=True)
class LinearDrive:
    kind: Literal["linear"]
    delta_mm: float


@dataclass(frozen=True)
class ClearancePair:
    first_component_id: str
    second_component_id: str


@dataclass(frozen=True)
class SampleAssemblyMotion(AssemblyTarget):
    driver_joint_id: str
    drive: AngularDrive | LinearDrive
    samples: int
    track_joint_ids: tuple[str, ...] = ()
    clearance_pairs: tuple[ClearancePair, ...] = ()
    apply_final_pose: bool = False


@dataclass(frozen=True)
class SimulationDriver:
    joint_id: str
    drive: AngularDrive | LinearDrive


@dataclass(frozen=True)
class CreateAssemblySimulation(AssemblyTarget):
    duration_s: float
    samples: int
    drivers: tuple[SimulationDriver, ...]
    label: str | None = None


@dataclass(frozen=True)
class InspectAssemblySimulation(AssemblyTarget):
    simulation_id: str


@dataclass(frozen=True)
class RunAssemblySimulation(AssemblyTarget):
    simulation_id: str
    track_joint_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class CreateAssemblySnapshot(AssemblyTarget):
    label: str | None = None


@dataclass(frozen=True)
class AssemblyArtifactTarget(AssemblyTarget):
    artifact_id: str


class RestoreAssemblySnapshot(AssemblyArtifactTarget):
    pass


class MaterializeAssemblyExplodedView(AssemblyArtifactTarget):
    pass


@dataclass(frozen=True)
class ExplodedMove:
    component_id: str
    translation_mm: tuple[float, float, float]


@dataclass(frozen=True)
class CreateAssemblyExplodedView(AssemblyTarget):
    moves: tuple[ExplodedMove, ...]
    label: str | None = None


@dataclass(frozen=True)
class InspectAssemblyBom(AssemblyTarget):
    offset: int = 0
    limit: int = 25


@dataclass(frozen=True)
class ExportAssemblyBom(AssemblyTarget):
    path: str


def _batch(value: object, limit: int) -> list[object]:
    if not isinstance(value, list) or len(value) > limit:
        raise CommandError(
            "invalid_arguments", f"Use a list of at most {limit} entries."
        )
    return value


def _samples(value: object, maximum: int = 21) -> int:
    if type(value) is not int or not 2 <= value <= maximum:
        raise CommandError("invalid_arguments", f"Use 2 to {maximum} motion samples.")
    return value


_angular = request_parser(AngularDrive)
_linear = request_parser(LinearDrive)
_pair = request_parser(ClearancePair)
_move = request_parser(ExplodedMove, translation_mm=vector)


def _drive(value: object) -> AngularDrive | LinearDrive:
    return (
        _angular(value)
        if tagged_kind(value, ("angular", "linear")) == "angular"
        else _linear(value)
    )


_simulation_driver = request_parser(SimulationDriver, drive=_drive)


Mutation = (
    SampleAssemblyMotion
    | CreateAssemblySimulation
    | RunAssemblySimulation
    | CreateAssemblySnapshot
    | RestoreAssemblySnapshot
    | CreateAssemblyExplodedView
    | MaterializeAssemblyExplodedView
    | ExportAssemblyBom
)
Request = Mutation | InspectAssemblyBom | InspectAssemblySimulation
PARSERS = {
    "sample_assembly_motion": request_parser(
        SampleAssemblyMotion,
        drive=_drive,
        samples=_samples,
        track_joint_ids=lambda value: tuple(
            nonempty_string(item, "joint_id") for item in _batch(value, 12)
        ),
        clearance_pairs=lambda value: tuple(_pair(item) for item in _batch(value, 8)),
    ),
    "create_assembly_simulation": request_parser(
        CreateAssemblySimulation,
        label=label,
        duration_s=lambda value: number(value, "duration_s"),
        samples=lambda value: _samples(value, 121),
        drivers=lambda value: tuple(
            _simulation_driver(item) for item in _batch(value, 8)
        ),
    ),
    "inspect_assembly_simulation": request_parser(InspectAssemblySimulation),
    "run_assembly_simulation": request_parser(
        RunAssemblySimulation,
        track_joint_ids=lambda value: tuple(
            nonempty_string(item, "joint_id") for item in _batch(value, 12)
        ),
    ),
    "create_assembly_snapshot": request_parser(CreateAssemblySnapshot, label=label),
    "restore_assembly_snapshot": request_parser(RestoreAssemblySnapshot),
    "create_assembly_exploded_view": request_parser(
        CreateAssemblyExplodedView,
        moves=lambda value: tuple(_move(item) for item in _batch(value, 24)),
        label=label,
    ),
    "materialize_assembly_exploded_view": request_parser(
        MaterializeAssemblyExplodedView
    ),
    "inspect_assembly_bom": request_parser(InspectAssemblyBom),
    "export_assembly_bom": request_parser(ExportAssemblyBom),
}
