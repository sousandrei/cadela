from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal, TypeVar
from uuid import UUID

from .arguments import (
    CommandError,
    dimension,
    element_name,
    number,
    request_parser,
    tagged_kind,
    vector,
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
    element: str


@dataclass(frozen=True)
class Displacement(Boundary):
    x_mm: float | None = None
    y_mm: float | None = None
    z_mm: float | None = None
    x_deg: float | None = None
    y_deg: float | None = None
    z_deg: float | None = None


@dataclass(frozen=True)
class Force(Boundary):
    force_n: float
    direction_element: str
    reversed: bool = False
    direction_object_id: str | None = None


@dataclass(frozen=True)
class Pressure(Boundary):
    pressure_mpa: float
    reversed: bool = False


@dataclass(frozen=True)
class RectangularSection:
    kind: Literal["rectangular"]
    width_mm: float
    height_mm: float


@dataclass(frozen=True)
class CircularSection:
    kind: Literal["circular"]
    diameter_mm: float


@dataclass(frozen=True)
class EllipticalSection:
    kind: Literal["elliptical"]
    axis1_mm: float
    axis2_mm: float


@dataclass(frozen=True)
class PipeSection:
    kind: Literal["pipe"]
    diameter_mm: float
    thickness_mm: float


@dataclass(frozen=True)
class BoxSection:
    kind: Literal["box"]
    width_mm: float
    height_mm: float
    thickness_mm: float


BeamSection = (
    RectangularSection | CircularSection | EllipticalSection | PipeSection | BoxSection
)


@dataclass(frozen=True)
class Beam:
    kind: Literal["beam"]
    section: BeamSection
    rotation_deg: float = 0


@dataclass(frozen=True)
class Truss:
    kind: Literal["truss"]
    area_mm2: float


@dataclass(frozen=True)
class Surface:
    kind: Literal["surface"]
    model: Literal["shell", "plane_stress", "plane_strain", "axisymmetric"]
    thickness_mm: float


StructuralGeometry = Beam | Truss | Surface


@dataclass(frozen=True)
class Gravity:
    kind: Literal["gravity"]
    acceleration_m_per_s2: float
    direction: tuple[float, float, float]


@dataclass(frozen=True)
class Centrifugal:
    kind: Literal["centrifugal"]
    frequency_hz: float
    axis_object_id: str
    axis_edge: str


@dataclass(frozen=True)
class EulerAngles:
    yaw: float
    pitch: float
    roll: float


@dataclass(frozen=True)
class RectangularTransform:
    kind: Literal["rectangular_transform"]
    element: str
    rotation_deg: EulerAngles


@dataclass(frozen=True)
class CylindricalTransform:
    kind: Literal["cylindrical_transform"]
    element: str
    origin_mm: tuple[float, float, float]
    axis: tuple[float, float, float]


@dataclass(frozen=True)
class RigidBodyLoad:
    kind: Literal["rigid_body_load"]
    element: str
    reference_point_mm: tuple[float, float, float]
    force_n: tuple[float, float, float]
    moment_n_mm: tuple[float, float, float]


@dataclass(frozen=True)
class SectionOutput:
    kind: Literal["section_output"]
    element: str


@dataclass(frozen=True)
class CyclicSymmetry:
    kind: Literal["cyclic_symmetry"]
    dependent_face: str
    independent_face: str
    origin_mm: tuple[float, float, float]
    axis: tuple[float, float, float]
    sectors: int
    tolerance_mm: float


@dataclass(frozen=True)
class Spring:
    kind: Literal["spring"]
    face: str
    normal_stiffness_n_m3: float


MechanicalCondition = (
    Gravity
    | Centrifugal
    | RectangularTransform
    | CylindricalTransform
    | RigidBodyLoad
    | SectionOutput
    | CyclicSymmetry
    | Spring
)


@dataclass(frozen=True)
class EigenStudy:
    kind: Literal["modal", "buckling"]
    modes: int


@dataclass(frozen=True)
class Increments:
    duration_s: float
    initial_increment_s: float
    min_increment_s: float
    max_increment_s: float
    max_increments: int


@dataclass(frozen=True)
class ThermalMaterial:
    conductivity_w_m_k: float
    specific_heat_j_kg_k: float
    expansion_per_k: float


@dataclass(frozen=True)
class Temperature:
    kind: Literal["temperature"]
    face: str
    temperature_k: float


@dataclass(frozen=True)
class Flux:
    kind: Literal["flux"]
    face: str
    inward_w_m2: float


@dataclass(frozen=True)
class Convection:
    kind: Literal["convection"]
    face: str
    ambient_temperature_k: float
    coefficient_w_m2_k: float


@dataclass(frozen=True)
class Radiation:
    kind: Literal["radiation"]
    face: str
    ambient_temperature_k: float
    emissivity: float


@dataclass(frozen=True)
class BodyHeat:
    kind: Literal["body_heat"]
    total_power_w: float


ThermalCondition = Temperature | Flux | Convection | Radiation | BodyHeat


@dataclass(frozen=True)
class ThermalStudy:
    kind: Literal["thermal"]
    material: ThermalMaterial
    initial_temperature_k: float
    conditions: tuple[ThermalCondition, ...]
    coupling: Literal["heat_transfer", "coupled", "uncoupled"] = "heat_transfer"
    transient: Increments | None = None


@dataclass(frozen=True)
class YieldPoint:
    stress_mpa: float
    plastic_strain: float


@dataclass(frozen=True)
class Plasticity:
    hardening: Literal["isotropic", "kinematic"]
    points: tuple[YieldPoint, ...]


@dataclass(frozen=True)
class NonlinearStudy:
    kind: Literal["nonlinear"]
    increments: Increments
    geometric_nonlinearity: bool = False
    plasticity: Plasticity | None = None


Study = EigenStudy | ThermalStudy | NonlinearStudy


@dataclass(frozen=True)
class CreateFemAnalysis:
    document_id: str
    object_id: str
    material: ElasticMaterial
    max_element_size_mm: float
    boundaries: list[Boundary]
    geometry: StructuralGeometry | None = None
    mechanical_conditions: tuple[MechanicalCondition, ...] = ()
    study: Study | None = None
    solver: Literal["calculix", "calculix_native", "elmer"] = "calculix"


@dataclass(frozen=True)
class MaterialValues:
    kind: str
    properties: ElasticMaterial


@dataclass(frozen=True)
class MaterialCard:
    kind: str
    material_uuid: str


@dataclass(frozen=True)
class SolidRegion:
    object_id: str
    material: MaterialValues | MaterialCard


@dataclass(frozen=True)
class ScopedBoundary:
    object_id: str
    boundary: Boundary


@dataclass(frozen=True)
class ComponentFace:
    object_id: str
    face: str


@dataclass(frozen=True)
class Interface:
    kind: str
    dependent: ComponentFace
    independent: ComponentFace


@dataclass(frozen=True)
class Tie(Interface):
    tolerance_mm: float


@dataclass(frozen=True)
class Contact(Interface):
    normal_stiffness_mpa_per_mm: float
    adjust_mm: float = 0
    friction_coefficient: float | None = None
    tangential_stiffness_mpa_per_mm: float | None = None


@dataclass(frozen=True)
class MeshRegion:
    target: ComponentFace
    element_size_mm: float


@dataclass(frozen=True)
class CreateMultipartFemAnalysis:
    document_id: str
    regions: tuple[SolidRegion, ...]
    max_element_size_mm: float
    boundaries: tuple[ScopedBoundary, ...]
    interfaces: tuple[Tie | Contact, ...]
    mesh_regions: tuple[MeshRegion, ...] = ()


@dataclass(frozen=True)
class StartFemAnalysis:
    document_id: str
    analysis_id: str
    max_element_size_mm: float | None = None


@dataclass(frozen=True)
class InspectFemAnalysis:
    document_id: str
    analysis_id: str


@dataclass(frozen=True)
class MaterialRegionAssignment:
    material_id: str
    object_id: str


@dataclass(frozen=True)
class RepairFemMaterialRegions(InspectFemAnalysis):
    assignments: tuple[MaterialRegionAssignment, ...]


@dataclass(frozen=True)
class ConfigureFemMesh(InspectFemAnalysis):
    max_element_size_mm: float
    min_element_size_mm: float = 0
    element_order: Literal[1, 2] = 2
    hex_divisions: int | None = None


@dataclass(frozen=True)
class SetFemMeshRegion(InspectFemAnalysis):
    element: str
    element_size_mm: float
    region_id: str | None = None


@dataclass(frozen=True)
class RunTarget:
    document_id: str
    run_id: str


class InspectFemRun(RunTarget):
    pass


class CancelFemRun(RunTarget):
    pass


@dataclass(frozen=True)
class SaveFemResult(RunTarget):
    frame: int | None = None


@dataclass(frozen=True)
class ListFemResultFrames(RunTarget):
    offset: int = 0
    limit: int = 25


@dataclass(frozen=True)
class InspectSavedFemResult:
    document_id: str
    result_id: str


@dataclass(frozen=True)
class ReadSavedFemResult(InspectSavedFemResult):
    offset: int = 0
    limit: int = 25


@dataclass(frozen=True)
class ReadFemResults(RunTarget):
    offset: int = 0
    limit: int = 25
    frame: int | None = None


@dataclass(frozen=True)
class ExportFemResults(RunTarget):
    path: str
    frame: int | None = None


@dataclass(frozen=True)
class ExportFemSolverFiles(RunTarget):
    kind: Literal["input", "result"]
    path: str


def _positive(name: str):
    return lambda value: dimension(value, name)


def _mesh_order(value: object) -> Literal[1, 2]:
    if type(value) is int:
        if value == 1:
            return 1
        if value == 2:
            return 2
    raise CommandError("invalid_arguments", "Use mesh element order 1 or 2.")


def _optional_displacement(name: str):
    return lambda value: None if value is None else number(value, name)


def _face(value: object) -> str:
    face = element_name(value)
    if not face.startswith("Face"):
        raise CommandError("invalid_arguments", "Use a numbered face for the boundary.")
    return face


def _boundary(value: object) -> Boundary:
    if isinstance(value, dict) and "face" in value and "element" not in value:
        value = {
            ("element" if key == "face" else key): item for key, item in value.items()
        }
    return _BOUNDARIES[tagged_kind(value, tuple(_BOUNDARIES))](value)


def _boundaries(value: object) -> list[Boundary]:
    if not isinstance(value, list) or len(value) > 32:
        raise CommandError("invalid_arguments", "Supply up to 32 FEM boundaries.")
    return [_boundary(item) for item in value]


def _run_id(value: object) -> str:
    if isinstance(value, str):
        try:
            return str(UUID(value))
        except ValueError:
            pass
    raise CommandError("invalid_arguments", "Supply a FEM run UUID.")


def _boundary_element(value: object) -> str:
    return element_name(value, allow_vertex=True)


_BOUNDARIES = {
    "fixed": request_parser(Boundary, element=_boundary_element),
    "displacement": request_parser(
        Displacement,
        element=_boundary_element,
        x_mm=_optional_displacement("x_mm"),
        y_mm=_optional_displacement("y_mm"),
        z_mm=_optional_displacement("z_mm"),
    ),
    "force": request_parser(
        Force,
        element=_boundary_element,
        force_n=_positive("force_n"),
        direction_element=element_name,
    ),
    "pressure": request_parser(
        Pressure, element=element_name, pressure_mpa=_positive("pressure_mpa")
    ),
}

_SECTIONS = {
    "rectangular": request_parser(RectangularSection),
    "circular": request_parser(CircularSection),
    "elliptical": request_parser(EllipticalSection),
    "pipe": request_parser(PipeSection),
    "box": request_parser(BoxSection),
}


def _section(value: object) -> BeamSection:
    return _SECTIONS[tagged_kind(value, tuple(_SECTIONS))](value)


_GEOMETRY = {
    "beam": request_parser(Beam, section=_section),
    "truss": request_parser(Truss),
    "surface": request_parser(Surface),
}


def _geometry(value: object) -> StructuralGeometry:
    return _GEOMETRY[tagged_kind(value, tuple(_GEOMETRY))](value)


_MECHANICAL = {
    "gravity": request_parser(Gravity, direction=vector),
    "centrifugal": request_parser(Centrifugal, axis_edge=element_name),
    "rectangular_transform": request_parser(
        RectangularTransform,
        element=_boundary_element,
        rotation_deg=request_parser(EulerAngles),
    ),
    "cylindrical_transform": request_parser(
        CylindricalTransform, element=_boundary_element, origin_mm=vector, axis=vector
    ),
    "rigid_body_load": request_parser(
        RigidBodyLoad,
        element=element_name,
        reference_point_mm=vector,
        force_n=vector,
        moment_n_mm=vector,
    ),
    "section_output": request_parser(SectionOutput, element=_face),
    "cyclic_symmetry": request_parser(
        CyclicSymmetry,
        dependent_face=_face,
        independent_face=_face,
        origin_mm=vector,
        axis=vector,
    ),
    "spring": request_parser(Spring, face=_face),
}


def _mechanical(value: object) -> MechanicalCondition:
    return _MECHANICAL[tagged_kind(value, tuple(_MECHANICAL))](value)


_FACE = request_parser(ComponentFace, face=_face)
_MATERIALS = {
    "values": request_parser(
        MaterialValues, properties=request_parser(ElasticMaterial)
    ),
    "card": request_parser(MaterialCard),
}
_INTERFACES = {
    "tie": request_parser(
        Tie, dependent=_FACE, independent=_FACE, tolerance_mm=_positive("tolerance_mm")
    ),
    "contact": request_parser(
        Contact,
        dependent=_FACE,
        independent=_FACE,
        normal_stiffness_mpa_per_mm=_positive("normal_stiffness_mpa_per_mm"),
    ),
}


def _material(value: object) -> MaterialValues | MaterialCard:
    return _MATERIALS[tagged_kind(value, tuple(_MATERIALS))](value)


def _interface(value: object) -> Tie | Contact:
    return _INTERFACES[tagged_kind(value, tuple(_INTERFACES))](value)


_Item = TypeVar("_Item")


def _items(
    parser: Callable[[object], _Item], minimum: int, maximum: int
) -> Callable[[object], tuple[_Item, ...]]:
    def parse(value: object) -> tuple[_Item, ...]:
        if not isinstance(value, list) or not minimum <= len(value) <= maximum:
            raise CommandError(
                "invalid_arguments", f"Supply a list of {minimum} to {maximum} entries."
            )
        return tuple(parser(item) for item in value)

    return parse


_THERMAL_CONDITIONS = {
    "temperature": request_parser(Temperature, face=_face),
    "flux": request_parser(Flux, face=_face),
    "convection": request_parser(Convection, face=_face),
    "radiation": request_parser(Radiation, face=_face),
    "body_heat": request_parser(BodyHeat),
}


def _thermal_condition(value: object) -> ThermalCondition:
    return _THERMAL_CONDITIONS[tagged_kind(value, tuple(_THERMAL_CONDITIONS))](value)


_INCREMENTS = request_parser(Increments)
_EIGEN_STUDY = request_parser(EigenStudy)
_STUDIES = {
    "modal": _EIGEN_STUDY,
    "buckling": _EIGEN_STUDY,
    "thermal": request_parser(
        ThermalStudy,
        material=request_parser(ThermalMaterial),
        conditions=_items(_thermal_condition, 1, 32),
        transient=_INCREMENTS,
    ),
    "nonlinear": request_parser(
        NonlinearStudy,
        increments=_INCREMENTS,
        plasticity=request_parser(
            Plasticity, points=_items(request_parser(YieldPoint), 2, 64)
        ),
    ),
}


def _study(value: object) -> Study:
    return _STUDIES[tagged_kind(value, tuple(_STUDIES))](value)


Request = (
    CreateFemAnalysis
    | CreateMultipartFemAnalysis
    | StartFemAnalysis
    | InspectFemAnalysis
    | RepairFemMaterialRegions
    | ConfigureFemMesh
    | SetFemMeshRegion
    | SaveFemResult
    | InspectSavedFemResult
    | ReadSavedFemResult
    | InspectFemRun
    | CancelFemRun
    | ListFemResultFrames
    | ReadFemResults
    | ExportFemResults
    | ExportFemSolverFiles
)

PARSERS = {
    "create_multipart_fem_analysis": request_parser(
        CreateMultipartFemAnalysis,
        max_element_size_mm=_positive("max_element_size_mm"),
        regions=_items(request_parser(SolidRegion, material=_material), 2, 12),
        boundaries=_items(request_parser(ScopedBoundary, boundary=_boundary), 2, 32),
        interfaces=_items(_interface, 1, 32),
        mesh_regions=_items(
            request_parser(
                MeshRegion, target=_FACE, element_size_mm=_positive("element_size_mm")
            ),
            0,
            32,
        ),
    ),
    "create_fem_analysis": request_parser(
        CreateFemAnalysis,
        material=request_parser(ElasticMaterial),
        max_element_size_mm=_positive("max_element_size_mm"),
        boundaries=_boundaries,
        geometry=_geometry,
        mechanical_conditions=_items(_mechanical, 0, 32),
        study=_study,
    ),
    "start_fem_analysis": request_parser(
        StartFemAnalysis, max_element_size_mm=_positive("max_element_size_mm")
    ),
    "inspect_fem_analysis": request_parser(InspectFemAnalysis),
    "repair_fem_material_regions": request_parser(
        RepairFemMaterialRegions,
        assignments=_items(request_parser(MaterialRegionAssignment), 2, 12),
    ),
    "configure_fem_mesh": request_parser(
        ConfigureFemMesh,
        max_element_size_mm=_positive("max_element_size_mm"),
        element_order=_mesh_order,
    ),
    "set_fem_mesh_region": request_parser(
        SetFemMeshRegion,
        element=element_name,
        element_size_mm=_positive("element_size_mm"),
    ),
    "save_fem_result": request_parser(SaveFemResult, run_id=_run_id),
    "inspect_saved_fem_result": request_parser(InspectSavedFemResult),
    "read_saved_fem_result": request_parser(ReadSavedFemResult),
    "inspect_fem_run": request_parser(InspectFemRun, run_id=_run_id),
    "cancel_fem_run": request_parser(CancelFemRun, run_id=_run_id),
    "list_fem_result_frames": request_parser(ListFemResultFrames, run_id=_run_id),
    "read_fem_results": request_parser(ReadFemResults, run_id=_run_id),
    "export_fem_results": request_parser(ExportFemResults, run_id=_run_id),
    "export_fem_solver_files": request_parser(ExportFemSolverFiles, run_id=_run_id),
}
