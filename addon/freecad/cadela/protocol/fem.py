from dataclasses import dataclass
from uuid import UUID

from .arguments import (
    CommandError,
    dimension,
    element_name,
    number,
    request_parser,
    tagged_kind,
)


@dataclass(frozen=True)
class ElasticMaterial:
    name: str
    density_kg_m3: float
    youngs_modulus_mpa: float
    poisson_ratio: float


@dataclass(frozen=True)
class Boundary:
    kind: str
    face: str


@dataclass(frozen=True)
class Displacement(Boundary):
    x_mm: float | None = None
    y_mm: float | None = None
    z_mm: float | None = None


@dataclass(frozen=True)
class Force(Boundary):
    force_n: float
    direction_element: str
    reversed: bool = False


@dataclass(frozen=True)
class Pressure(Boundary):
    pressure_mpa: float
    reversed: bool = False


@dataclass(frozen=True)
class CreateFemAnalysis:
    document_id: str
    object_id: str
    material: ElasticMaterial
    max_element_size_mm: float
    boundaries: list[Boundary]


@dataclass(frozen=True)
class StartFemAnalysis:
    document_id: str
    analysis_id: str
    max_element_size_mm: float | None = None


@dataclass(frozen=True)
class RunTarget:
    document_id: str
    run_id: str


class InspectFemRun(RunTarget):
    pass


class CancelFemRun(RunTarget):
    pass


@dataclass(frozen=True)
class ReadFemResults(RunTarget):
    offset: int = 0
    limit: int = 25


@dataclass(frozen=True)
class ExportFemResults(RunTarget):
    path: str


def _positive(name: str):
    return lambda value: dimension(value, name)


def _optional_displacement(name: str):
    return lambda value: None if value is None else number(value, name)


def _face(value: object) -> str:
    face = element_name(value)
    if not face.startswith("Face"):
        raise CommandError("invalid_arguments", "Use a numbered face for the boundary.")
    return face


def _boundaries(value: object) -> list[Boundary]:
    if not isinstance(value, list) or not 2 <= len(value) <= 32:
        raise CommandError("invalid_arguments", "Supply 2 to 32 FEM boundaries.")
    return [_BOUNDARIES[tagged_kind(item, tuple(_BOUNDARIES))](item) for item in value]


def _run_id(value: object) -> str:
    if isinstance(value, str):
        try:
            return str(UUID(value))
        except ValueError:
            pass
    raise CommandError("invalid_arguments", "Supply a FEM run UUID.")


_BOUNDARIES = {
    "fixed": request_parser(Boundary, face=_face),
    "displacement": request_parser(
        Displacement,
        face=_face,
        x_mm=_optional_displacement("x_mm"),
        y_mm=_optional_displacement("y_mm"),
        z_mm=_optional_displacement("z_mm"),
    ),
    "force": request_parser(
        Force, face=_face, force_n=_positive("force_n"), direction_element=element_name
    ),
    "pressure": request_parser(
        Pressure, face=_face, pressure_mpa=_positive("pressure_mpa")
    ),
}

Request = (
    CreateFemAnalysis
    | StartFemAnalysis
    | InspectFemRun
    | CancelFemRun
    | ReadFemResults
    | ExportFemResults
)

PARSERS = {
    "create_fem_analysis": request_parser(
        CreateFemAnalysis,
        material=request_parser(ElasticMaterial),
        max_element_size_mm=_positive("max_element_size_mm"),
        boundaries=_boundaries,
    ),
    "start_fem_analysis": request_parser(
        StartFemAnalysis, max_element_size_mm=_positive("max_element_size_mm")
    ),
    "inspect_fem_run": request_parser(InspectFemRun, run_id=_run_id),
    "cancel_fem_run": request_parser(CancelFemRun, run_id=_run_id),
    "read_fem_results": request_parser(ReadFemResults, run_id=_run_id),
    "export_fem_results": request_parser(ExportFemResults, run_id=_run_id),
}
