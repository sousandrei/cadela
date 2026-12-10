from __future__ import annotations

import csv
import re
import subprocess
from dataclasses import dataclass, field
from hashlib import sha256
from importlib.util import find_spec
from math import hypot, isfinite
from pathlib import Path
from shutil import which
from tempfile import TemporaryDirectory
from time import monotonic
from typing import Any, Literal, TypedDict
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile

import FreeCAD as App

from . import document_files, fem_frames, fem_studies
from .interchange import _export_file
from .native import (
    private_documents,
    require_document,
    require_object,
    require_shape,
    require_subelement,
    shape_in_document,
    undoable_transaction,
)
from .protocol import CommandError, fem

State = Literal["running", "completed", "failed", "canceled"]
Phase = Literal["meshing", "converting", "solving"]
Vector = tuple[float, float, float]
Backend = Literal["calculix", "calculix_native", "elmer"]
MAX_NODES = 150_000
MAX_RETAINED_RUNS = 4
PHASE_TIMEOUT_SECONDS = 600


class Analysis(TypedDict):
    document_id: str
    analysis_id: str
    mesh_id: str
    solver_id: str


class AnalysisReference(TypedDict):
    member_id: str
    member_label: str
    property_name: str
    object_id: str | None
    element: str | None
    valid: bool


class MeshRegionInfo(TypedDict):
    region_id: str
    element_size_mm: float


class MeshSettings(TypedDict):
    min_element_size_mm: float
    max_element_size_mm: float
    element_order: int
    hex_divisions: int | None
    element_dimension: str
    model_space: str
    regions: list[MeshRegionInfo]


class AnalysisInspection(Analysis):
    analysis_type: str
    solver: str
    source_id: str
    region_object_ids: list[str]
    references: list[AnalysisReference]
    missing_reference_count: int
    truncated: bool
    mesh_settings: MeshSettings
    saved_result_ids: list[str]


class MeshQuality(TypedDict, total=False):
    min_tetra_mean_ratio: float
    min_hexa_scaled_jacobian: float
    surface_elements: int
    line_elements: int
    min_triangle_mean_ratio: float


class MeshSummary(MeshQuality):
    nodes: int
    volume_elements: int


class Reaction(TypedDict):
    node_set: str
    force_n: Vector


class SectionResult(TypedDict):
    surface_set: str
    force_n: Vector
    moment_about_origin_n_mm: Vector
    area_mm2: float


class Summary(TypedDict):
    max_displacement_mm: float
    max_von_mises_mpa: float
    reactions: list[Reaction]
    sections: list[SectionResult]


class Run(TypedDict):
    document_id: str
    analysis_id: str | None
    source_id: str | None
    mesher: str
    run_id: str
    input_revision: str
    max_element_size_mm: float
    element_order: int
    mesh_revision: str | None
    hex_divisions: int | None
    state: State
    phase: Phase
    stale: bool
    gmsh_version: str | None
    calculix_version: str | None
    solver: str | None
    solver_version: str | None
    mesh: MeshSummary | None
    result: Summary | None
    analysis_type: str | None
    eigen_solution: fem_studies.EigenSolution | None
    thermal_solution: fem_studies.ThermalSolution | None
    increment_progress: fem_studies.IncrementProgress | None
    diagnostic: str | None
    log_tail: str


class NodeFields(TypedDict, total=False):
    displacement_mm: Vector
    mode_shape: Vector
    von_mises_mpa: float
    temperature_k: float


class Node(NodeFields):
    node_id: int
    position_mm: Vector


class Results(TypedDict):
    stale: bool
    frame: fem_frames.Frame | None
    total: int
    next_offset: int | None
    nodes: list[Node]


class ResultsFile(TypedDict):
    path: str
    size_bytes: int
    stale: bool


@dataclass
class Setup:
    analysis: App.DocumentObject
    mesh: App.DocumentObject
    solver: App.DocumentObject
    source: App.DocumentObject

    @property
    def is_elmer(self) -> bool:
        return self.solver.Proxy.Type == "Fem::SolverElmer"

    @property
    def backend(self) -> Backend:
        if self.is_elmer:
            return "elmer"
        if self.solver.Proxy.Type == "Fem::SolverCalculiX":
            return "calculix_native"
        return "calculix"

    @property
    def analysis_type(self) -> str:
        return "static" if self.is_elmer else self.solver.AnalysisType


@dataclass
class Job:
    run_id: str
    document: App.Document
    document_id: str
    analysis_id: str | None
    analysis_token: str | None
    revision: str
    max_element_size_mm: float
    snapshot_id: str | None
    directory: TemporaryDirectory[str]
    mesh_driver: Any
    solver_executable: str | None
    gmsh_version: str | None
    calculix_version: str | None
    solver: Backend | None = None
    solver_version: str | None = None
    elmer_grid: str | None = None
    source_id: str | None = None
    mesher: Literal["gmsh", "netgen"] = "gmsh"
    hex_divisions: int | None = None
    expected_hex_count: int | None = None
    surface_mesh: bool = False
    state: State = "running"
    phase: Phase = "meshing"
    process: subprocess.Popen[bytes] | None = None
    log_path: Path | None = None
    started: float = 0.0
    deck: Path | None = None
    element_order: int = 2
    mesh_revision: str | None = None
    mesh_snapshot: Any = None
    mesh: MeshSummary | None = None
    summary: Summary | None = None
    analysis_type: str | None = None
    eigen_solution: fem_studies.EigenSolution | None = None
    thermal_solution: fem_studies.ThermalSolution | None = None
    pure_heat: bool = False
    track_increments: bool = False
    increment_progress: fem_studies.IncrementProgress | None = None
    diagnostic: str | None = None
    log_tail: str = ""
    nodes: list[Node] = field(default_factory=list)
    frames: list[fem_frames.Frame] = field(default_factory=list)
    cached_frame: tuple[int, list[Node]] | None = None


_jobs: dict[str, Job] = {}


def available() -> bool:
    return find_spec("Fem") is not None and find_spec("ObjectsFem") is not None


def _validate_solid(obj: App.DocumentObject) -> None:
    shape = require_shape(obj)
    if len(shape.Solids) != 1 or not shape.isValid():
        raise CommandError("invalid_fem_geometry", "Choose one valid, closed solid.")


def _boundary_member(
    document: App.Document,
    source: App.DocumentObject,
    args: fem.Boundary,
    factories: Any,
) -> App.DocumentObject:
    require_subelement(source, args.element)
    if isinstance(args, fem.Displacement):
        member = factories.makeConstraintDisplacement(document)
        for axis, value in zip("xyz", (args.x_mm, args.y_mm, args.z_mm), strict=True):
            setattr(member, f"{axis}Free", value is None)
            if value is not None:
                setattr(member, f"{axis}Displacement", f"{value} mm")
        for axis, value in zip(
            "xyz", (args.x_deg, args.y_deg, args.z_deg), strict=True
        ):
            if value is not None:
                setattr(member, f"rot{axis}Free", False)
                setattr(member, f"{axis}Rotation", f"{value} deg")
    elif isinstance(args, fem.Force):
        import Part

        direction_source = (
            source
            if args.direction_object_id is None
            else require_object(document, args.direction_object_id)
        )
        direction = require_subelement(direction_source, args.direction_element)
        if not (
            isinstance(getattr(direction, "Surface", None), Part.Plane)
            or isinstance(getattr(direction, "Curve", None), Part.Line)
        ):
            raise CommandError(
                "invalid_fem_direction",
                "Choose a planar face or straight edge for force direction.",
            )
        member = factories.makeConstraintForce(document)
        member.References = [(source, (args.element,))]
        member.Direction = (direction_source, [args.direction_element])
        member.Reversed = args.reversed
        member.Force = f"{args.force_n} N"
        return member
    elif isinstance(args, fem.Pressure):
        member = factories.makeConstraintPressure(document)
        member.Pressure = f"{args.pressure_mpa} MPa"
        member.Reversed = args.reversed
    else:
        member = factories.makeConstraintFixed(document)
    member.References = [(source, (args.element,))]
    return member


def create_analysis(args: fem.CreateFemAnalysis) -> Analysis:
    import ObjectsFem

    from .fem_structural import configure, configure_condition

    document = require_document(args.document_id)
    source = require_object(document, args.object_id)
    document_files._ensure_idle(document)
    if args.geometry is None:
        _validate_solid(source)
    with undoable_transaction(document, "Create FEM analysis"):
        setup = create_setup(document, source, args.max_element_size_mm, args.solver)
        if args.geometry is not None:
            configure(setup, args.geometry)
        material = ObjectsFem.makeMaterialSolid(document)
        material.Material = elastic_values(args.material)
        if setup.is_elmer:
            material.References = [(source, ["Solid1"])]
        setup.analysis.addObject(material)
        if args.study is not None:
            fem_studies.configure(setup, material, args.study)
        for boundary in args.boundaries:
            setup.analysis.addObject(
                _boundary_member(document, source, boundary, ObjectsFem)
            )
        for condition in args.mechanical_conditions:
            configure_condition(setup, condition)
        document.recompute()
    return analysis_identity(setup)


def create_setup(
    document: App.Document,
    source: App.DocumentObject,
    size_mm: float,
    backend: Backend = "calculix",
) -> Setup:
    import ObjectsFem

    analysis = ObjectsFem.makeAnalysis(document, "StaticAnalysis")
    analysis.addProperty("App::PropertyString", "CadelaFemId", "Cadela")
    analysis.CadelaFemId = str(uuid4())
    analysis.setEditorMode("CadelaFemId", 1)
    if backend == "elmer":
        from .fem_elmer import create_solver

        solver = create_solver(document)
    else:
        solver = (
            ObjectsFem.makeSolverCalculiX(document)
            if backend == "calculix_native"
            else ObjectsFem.makeSolverCalculiXCcxTools(document)
        )
        solver.AnalysisType = "static"
        solver.GeometricalNonlinearity = False
        solver.MaterialNonlinearity = False
        solver.SplitInputWriter = False
    mesh = ObjectsFem.makeMeshGmsh(document)
    mesh.Shape = source
    mesh.ElementDimension = "3D"
    mesh.ElementOrder = "2nd"
    mesh.SecondOrderLinear = False
    mesh.CharacteristicLengthMax = f"{size_mm} mm"
    analysis.addObject(solver)
    analysis.addObject(mesh)
    return Setup(analysis, mesh, solver, source)


def elastic_values(material: fem.ElasticMaterial) -> dict[str, str]:
    return {
        "Name": material.name,
        "Density": f"{material.density_kg_m3} kg/m^3",
        "YoungsModulus": f"{material.youngs_modulus_mpa} MPa",
        "PoissonRatio": str(material.poisson_ratio),
    }


def analysis_identity(setup: Setup) -> Analysis:
    return {
        "document_id": setup.analysis.Document.Name,
        "analysis_id": setup.analysis.Name,
        "mesh_id": setup.mesh.Name,
        "solver_id": setup.solver.Name,
    }


def _setup(analysis: App.DocumentObject) -> Setup:
    if analysis.TypeId not in (
        "Fem::FemAnalysis",
        "Fem::FemAnalysisPython",
    ) or not getattr(analysis, "CadelaFemId", ""):
        raise CommandError(
            "invalid_fem_analysis", "Choose an analysis created by create_fem_analysis."
        )
    group = analysis.Group
    meshes = [
        obj
        for obj in group
        if getattr(getattr(obj, "Proxy", None), "Type", "") == "Fem::FemMeshGmsh"
    ]
    solvers = [
        obj
        for obj in group
        if getattr(getattr(obj, "Proxy", None), "Type", "")
        in {"Fem::SolverCcxTools", "Fem::SolverCalculiX", "Fem::SolverElmer"}
    ]
    if len(meshes) != 1 or len(solvers) != 1 or meshes[0].Shape is None:
        raise CommandError(
            "invalid_fem_analysis",
            "Keep one native Gmsh mesh and one supported solver.",
        )
    mesh, solver = meshes[0], solvers[0]
    setup = Setup(analysis, mesh, solver, mesh.Shape)
    if setup.analysis_type not in {"static", "frequency", "buckling", "thermomech"}:
        raise CommandError(
            "invalid_fem_analysis", "Use a supported CalculiX analysis type."
        )
    if setup.is_elmer and (
        mesh.ElementDimension != "3D"
        or solver.SimulationType != "Steady State"
        or len(solver.Group) != 1
        or solver.Group[0].Proxy.Type != "Fem::EquationElmerElasticity"
        or solver.Group[0].EigenAnalysis
    ):
        raise CommandError(
            "invalid_fem_analysis",
            "Use one steady Elmer elasticity equation on a solid mesh.",
        )
    return setup


def analysis_setup(args: fem.InspectFemAnalysis) -> Setup:
    return _setup(require_object(require_document(args.document_id), args.analysis_id))


def _reference_valid(obj: App.DocumentObject | None, name: str | None) -> bool:
    if obj is None or not name or name.startswith("?"):
        return False
    try:
        require_subelement(obj, name)
    except CommandError:
        return False
    return True


def _analysis_references(setup: Setup) -> list[AnalysisReference]:
    from .fem_assembly import material_references

    references: list[AnalysisReference] = []
    multipart = getattr(setup.analysis, "CadelaFemComponentCount", 1) > 1
    for member in [*setup.analysis.Group, *setup.mesh.MeshGroupList]:
        if not hasattr(member, "References"):
            continue
        is_material = member.isDerivedFrom("App::MaterialObjectPython")
        if is_material and not (multipart or setup.is_elmer):
            continue
        proxy_type = getattr(getattr(member, "Proxy", None), "Type", "")
        links = (
            material_references(setup, member)
            if multipart and is_material
            else member.References
        )
        properties = [("References", links)]
        if not member.References and proxy_type in {
            "Fem::ElementGeometry1D",
            "Fem::ElementGeometry2D",
            "Fem::ElementRotation1D",
            "Fem::ConstraintSelfWeight",
            "Fem::ConstraintCentrif",
        }:
            properties.clear()
        if (
            member.TypeId == "Fem::ConstraintInitialTemperature"
            and not member.References
        ):
            properties.clear()
        if proxy_type == "Fem::ConstraintCentrif":
            properties.append(("RotationAxis", member.RotationAxis))
        if member.TypeId == "Fem::ConstraintForce":
            properties.append(
                ("Direction", [member.Direction] if member.Direction else [])
            )
        for property_name, links in properties:
            for obj, names in links or [(None, [])]:
                for name in names or [None]:
                    references.append(
                        {
                            "member_id": member.Name,
                            "member_label": member.Label[:256],
                            "property_name": property_name,
                            "object_id": obj.Name if obj is not None else None,
                            "element": name,
                            "valid": _reference_valid(obj, name),
                        }
                    )
    return references


def inspect_analysis(args: fem.InspectFemAnalysis) -> AnalysisInspection:
    setup = analysis_setup(args)
    references = _analysis_references(setup)
    return {
        **analysis_identity(setup),
        "source_id": setup.source.Name,
        "region_object_ids": [
            member.Name for member in getattr(setup.source, "Links", ())
        ]
        if getattr(setup.analysis, "CadelaFemComponentCount", 1) > 1
        else [setup.source.Name],
        "references": references[:256],
        "missing_reference_count": sum(
            not reference["valid"] for reference in references
        ),
        "truncated": len(references) > 256,
        "mesh_settings": _mesh_settings(setup),
        "analysis_type": setup.analysis_type,
        "solver": setup.backend,
        "saved_result_ids": [
            item.Name
            for item in setup.analysis.InList
            if getattr(item, "CadelaFemAnalysis", None) == setup.analysis
        ][:100],
    }


def _mesh_regions(mesh: App.DocumentObject) -> list[App.DocumentObject]:
    members: list[App.DocumentObject] = getattr(
        mesh, "MeshRefinementList", getattr(mesh, "MeshRegionList", [])
    )
    return [
        member
        for member in members
        if getattr(getattr(member, "Proxy", None), "Type", "") == "Fem::MeshRegion"
    ]


def _mesh_settings(setup: Setup) -> MeshSettings:
    from .fem_meshing import transfinite_divisions

    return {
        "min_element_size_mm": setup.mesh.CharacteristicLengthMin.Value,
        "max_element_size_mm": setup.mesh.CharacteristicLengthMax.Value,
        "element_order": 1 if setup.mesh.ElementOrder == "1st" else 2,
        "hex_divisions": transfinite_divisions(setup.mesh),
        "element_dimension": setup.mesh.ElementDimension,
        "model_space": "3D" if setup.is_elmer else setup.solver.ModelSpace,
        "regions": [
            {
                "region_id": member.Name,
                "element_size_mm": member.CharacteristicLength.Value,
            }
            for member in _mesh_regions(setup.mesh)
        ],
    }


def configure_mesh(args: fem.ConfigureFemMesh) -> AnalysisInspection:
    from .fem_meshing import configure_transfinite
    from .fem_structural import validate_element_order

    setup = analysis_setup(args)
    if setup.is_elmer and args.hex_divisions is not None:
        raise CommandError("invalid_fem_mesh", "Use tetrahedral elements for Elmer.")
    if args.hex_divisions is not None and setup.mesh.ElementDimension != "3D":
        raise CommandError(
            "invalid_hexa_geometry", "Choose a solid analysis for hexahedra."
        )
    validate_element_order(setup, args.element_order)
    document = setup.analysis.Document
    document_files._ensure_idle(document)
    if not 0 <= args.min_element_size_mm <= args.max_element_size_mm:
        raise CommandError(
            "invalid_fem_mesh_size", "Use a minimum size no greater than the maximum."
        )
    with undoable_transaction(document, "Configure FEM mesh"):
        setup.mesh.CharacteristicLengthMin = f"{args.min_element_size_mm} mm"
        setup.mesh.CharacteristicLengthMax = f"{args.max_element_size_mm} mm"
        setup.mesh.ElementOrder = "1st" if args.element_order == 1 else "2nd"
        transfinite = configure_transfinite(
            setup.mesh, setup.source, args.hex_divisions
        )
        if transfinite is not None and transfinite not in setup.analysis.Group:
            setup.analysis.addObject(transfinite)
        document.recompute()
        return inspect_analysis(args)


def set_mesh_region(args: fem.SetFemMeshRegion) -> AnalysisInspection:
    import ObjectsFem

    setup = analysis_setup(args)
    document = setup.analysis.Document
    document_files._ensure_idle(document)
    require_subelement(setup.source, args.element)
    regions = _mesh_regions(setup.mesh)
    existing = next(
        (region for region in regions if region.Name == args.region_id), None
    )
    if args.region_id is not None and existing is None:
        raise CommandError(
            "invalid_fem_mesh_region",
            "Choose a mesh region belonging to this analysis.",
        )
    if existing is None and len(regions) >= 32:
        raise CommandError(
            "invalid_fem_mesh_region",
            "An analysis supports up to 32 local mesh regions.",
        )
    with undoable_transaction(document, "Set FEM mesh region"):
        region = (
            existing
            if existing is not None
            else ObjectsFem.makeMeshRegion(document, setup.mesh)
        )
        region.CharacteristicLength = f"{args.element_size_mm} mm"
        region.References = [(setup.source, [args.element])]
        setup.analysis.addObject(region)
        document.recompute()
        return inspect_analysis(args)


def _revision(setup: Setup) -> str:
    signature = sha256(require_shape(setup.source).exportBrepToString().encode())
    signature.update(setup.source.Name.encode())
    external_objects = {
        reference["object_id"]
        for reference in _analysis_references(setup)
        if reference["valid"]
        and reference["property_name"] in {"Direction", "RotationAxis"}
        and reference["object_id"] not in (None, setup.source.Name)
    }
    for name in sorted(name for name in external_objects if name is not None):
        obj = setup.analysis.Document.getObject(name)
        signature.update(shape_in_document(obj).exportBrepToString().encode())
    for group in setup.mesh.MeshGroupList:
        references = [
            (obj.Name if obj is not None else None, names)
            for obj, names in group.References
        ]
        signature.update(
            repr(
                (group.Name, group.Label, group.UseLabel, group.Suppressed, references)
            ).encode()
        )
    members = [*setup.analysis.Group, *(setup.solver.Group if setup.is_elmer else [])]
    for obj in sorted(members, key=lambda member: member.Name):
        signature.update(repr((obj.Name, obj.TypeId)).encode())
        if (plasticity := getattr(obj, "Nonlinear", None)) is not None:
            signature.update(
                repr(
                    (
                        plasticity.MaterialModelNonlinearity,
                        plasticity.Suppressed,
                        plasticity.YieldPoints,
                    )
                ).encode()
            )
        for name in sorted(obj.PropertiesList):
            if name in {
                "FemMesh",
                "Label",
                "Label2",
                "Normals",
                "Points",
                "Proxy",
                "Results",
                "Tool",
                "Visibility",
                "WorkingDir",
                "WorkingDirectory",
                "_ElementMapVersion",
            }:
                continue
            value = getattr(obj, name)
            if (
                name == "References"
                and obj.isDerivedFrom("App::MaterialObjectPython")
                and getattr(setup.analysis, "CadelaFemComponentCount", 1) > 1
                and any(
                    ref is not None and tuple(names) == ("",) for ref, names in value
                )
            ):
                value = [
                    (ref.Name if ref is not None else None, names)
                    for ref, names in value
                ]
            signature.update(repr((name, value)).encode())
    return signature.hexdigest()


def dependency_path(module: str, name: str) -> str | None:
    configured: str = App.ParamGet(
        f"User parameter:BaseApp/Preferences/Mod/Fem/{module}"
    ).GetString(f"{name}BinaryPath", "")
    return (
        which(configured)
        if configured
        else which(name, path=str(Path(App.getHomePath()) / "bin")) or which(name)
    )


def _binary(module: str, name: str) -> str:
    binary = dependency_path(module, name)
    if binary is None:
        raise CommandError(
            "fem_dependency_unavailable",
            f"Install {module} or select its executable in FreeCAD FEM preferences.",
        )
    return binary


def _version(binary: str, flag: str, product: str) -> str:
    try:
        version = subprocess.run(
            [binary, flag],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=5,
            check=False,
            text=True,
            errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise CommandError(
            "fem_dependency_unavailable", f"Could not run {product}: {error}"
        ) from error
    match = re.search(r"\b(\d+\.\d+(?:\.\d+)?)\b", version.stdout)
    if (
        match is None
        or (product == "Gmsh" and version.returncode != 0)
        or (
            product == "CalculiX"
            and not any(
                text in version.stdout for text in ("CalculiX", "This is Version")
            )
        )
    ):
        raise CommandError(
            "fem_dependency_unavailable", f"Could not verify the {product} version."
        )
    return match[1]


def _launch(
    job: Job, binary: str, arguments: list[str], env: dict[str, str] | None = None
) -> None:
    work = Path(job.directory.name)
    job.log_path = work / f"{job.phase}.log"
    with job.log_path.open("wb") as stream:
        job.process = subprocess.Popen(
            [binary, *arguments],
            cwd=work,
            env=env,
            stdout=stream,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    job.started = monotonic()


def prepare_gmsh(mesh: App.DocumentObject, work: str) -> Any:
    from femmesh.gmshtools import GmshTools

    mesh.WorkingDirectory = work
    mesh.Document.recompute()
    driver = GmshTools(mesh)
    driver.load_properties()
    driver.update_mesh_data()
    driver.get_tmp_file_paths()
    driver.write_gmsh_input_files()
    return driver


def ensure_run_available() -> None:
    if any(job.state == "running" for job in _jobs.values()):
        raise CommandError(
            "fem_busy", "Wait for the current FEM run or cancel it first."
        )


def register_run(job: Job) -> Run:
    _jobs[job.run_id] = job
    while len(_jobs) > MAX_RETAINED_RUNS:
        _jobs.pop(next(iter(_jobs))).directory.cleanup()
    return _report(job)


def start_analysis(args: fem.StartFemAnalysis) -> Run:
    from . import fem_elmer
    from .fem_assembly import prepare_material_references
    from .fem_meshing import expected_hexahedra
    from .fem_structural import validate_element_order, validate_source

    document = require_document(args.document_id)
    document_files._ensure_idle(document)
    setup = _setup(require_object(document, args.analysis_id))
    if any(
        getattr(getattr(member, "Proxy", None), "Type", "") == "Fem::MaterialReinforced"
        for member in setup.analysis.Group
    ):
        raise CommandError(
            "fem_reinforcement_unavailable",
            "The native CalculiX writer does not emit a reinforcement model. Choose a verified material model.",
        )
    shape = require_shape(setup.source)
    settings = _mesh_settings(setup)
    validate_element_order(setup, settings["element_order"])
    if (
        args.max_element_size_mm is not None
        and args.max_element_size_mm < settings["min_element_size_mm"]
    ):
        raise CommandError(
            "invalid_fem_mesh_size",
            "Use a maximum mesh size at least as large as the configured minimum.",
        )
    component_count = getattr(setup.analysis, "CadelaFemComponentCount", 1)
    if setup.mesh.ElementDimension != "3D":
        validate_source(
            setup.source, setup.mesh.ElementDimension, setup.solver.ModelSpace
        )
    elif len(shape.Solids) != component_count or not shape.isValid():
        raise CommandError(
            "invalid_fem_geometry",
            "The analysis no longer has the expected valid solids.",
        )
    divisions = settings["hex_divisions"]
    if divisions is not None and settings["element_order"] != 1:
        raise CommandError(
            "invalid_hexa_mesh",
            "Use first-order elements for transfinite Gmsh hexahedra.",
        )
    expected_hex_count = expected_hexahedra(shape, divisions)
    missing = list(
        dict.fromkeys(
            reference["member_id"]
            for reference in _analysis_references(setup)
            if not reference["valid"]
        )
    )
    if missing:
        raise CommandError(
            "invalid_fem_reference",
            f"Inspect the FEM analysis and repair unresolved references on {', '.join(missing[:8])}.",
        )
    ensure_run_available()
    gmsh = _binary("Gmsh", "gmsh")
    gmsh_version = _version(gmsh, "--version", "Gmsh")
    if setup.is_elmer:
        executable, grid = fem_elmer.require_dependencies()
        version = _version(executable, "-v", "Elmer")
    else:
        executable, grid = _binary("Ccx", "ccx"), None
        version = _version(executable, "-v", "CalculiX")
    revision = _revision(setup)
    run_id = str(uuid4())
    work = TemporaryDirectory(prefix="cadela-fem-")
    previous = App.ActiveDocument
    snapshot_id = None
    try:
        snapshot = App.newDocument(
            f"CadelaFem{run_id.replace('-', '')}", hidden=True, temp=True
        )
        snapshot_id = snapshot.Name
        private_documents.add(snapshot_id)
        cloned = _setup(snapshot.copyObject(setup.analysis, True))
        if cloned.source.Document != snapshot:
            raise CommandError(
                "invalid_fem_geometry",
                "The FEM source could not be copied into the snapshot.",
            )
        if component_count > 1:
            prepare_material_references(cloned)
        if not cloned.is_elmer:
            cloned.solver.SplitInputWriter = False
        if args.max_element_size_mm is not None:
            cloned.mesh.CharacteristicLengthMax = f"{args.max_element_size_mm} mm"
        driver = prepare_gmsh(cloned.mesh, work.name)
        element_size = cloned.mesh.getPropertyByName("CharacteristicLengthMax")
        job = Job(
            run_id,
            document,
            document.Name,
            setup.analysis.Name,
            setup.analysis.CadelaFemId,
            revision,
            element_size.Value,
            snapshot_id,
            work,
            driver,
            executable,
            gmsh_version,
            None if setup.is_elmer else version,
            solver=setup.backend,
            solver_version=version,
            elmer_grid=grid,
            element_order=settings["element_order"],
            hex_divisions=divisions,
            expected_hex_count=expected_hex_count,
            analysis_type=setup.analysis_type,
            pure_heat=setup.analysis_type == "thermomech"
            and setup.solver.ThermoMechType == "pure heat transfer",
            track_increments=not setup.is_elmer
            and (
                setup.solver.GeometricalNonlinearity
                or setup.solver.MaterialNonlinearity
                or setup.solver.AnalysisType == "thermomech"
            ),
        )
        _launch(job, gmsh, ["-v", "3", "-", driver.model_file])
    except Exception:
        try:
            if snapshot_id is not None:
                _close_snapshot(snapshot_id)
        finally:
            work.cleanup()
        raise
    finally:
        if previous is not None:
            App.setActiveDocument(previous.Name)
    return register_run(job)


def _mesh_summary(mesh: Any) -> MeshSummary:
    nodes, volumes = mesh.NodeCount, mesh.VolumeCount
    if not 0 < nodes <= MAX_NODES or not volumes or volumes != mesh.TetraCount:
        raise RuntimeError(
            f"Expected a tetrahedral mesh with 1 to {MAX_NODES} nodes; "
            f"got {nodes} nodes and {volumes} volume elements."
        )
    positions = mesh.Nodes
    minimum = 1.0
    for element in mesh.Volumes:
        a, b, c, d = (positions[node] for node in mesh.getElementNodes(element)[:4])
        ab, ac, ad, bc, bd, cd = b - a, c - a, d - a, c - b, d - b, d - c
        volume_times_six = abs(ab.dot(ac.cross(ad)))
        edge_squares = sum(edge.dot(edge) for edge in (ab, ac, ad, bc, bd, cd))
        if (
            volume_times_six <= 0
            or not isfinite(volume_times_six)
            or not isfinite(edge_squares)
            or edge_squares <= 0
        ):
            raise RuntimeError(
                f"Gmsh produced a degenerate tetrahedron at element {element}."
            )
        # Tetrahedral mean ratio from the four corner nodes, with 1 for a regular tetrahedron.
        ratio = 12 * (volume_times_six / 2) ** (2 / 3) / edge_squares
        minimum = min(minimum, ratio)
    return {
        "nodes": nodes,
        "volume_elements": volumes,
        "min_tetra_mean_ratio": minimum,
    }


def _start_solver(job: Job) -> None:
    from femtools.ccxtools import FemToolsCcx

    from .fem_mesh import snapshot_mesh
    from .fem_meshing import hexa_summary, triangle_summary

    if (
        job.snapshot_id is None
        or job.analysis_id is None
        or job.solver_executable is None
    ):
        raise RuntimeError("The FEM run has no solver snapshot.")
    driver = job.mesh_driver
    driver.update_properties()
    snapshot = App.getDocument(job.snapshot_id)
    snapshot.recompute()
    mesh = driver.obj.FemMesh
    if driver.obj.ElementDimension == "1D":
        if (
            mesh.VolumeCount
            or mesh.FaceCount
            or not mesh.EdgeCount
            or not 0 < mesh.NodeCount <= MAX_NODES
        ):
            raise RuntimeError("Expected a bounded line mesh.")
        job.mesh = {
            "nodes": mesh.NodeCount,
            "volume_elements": 0,
            "line_elements": mesh.EdgeCount,
        }
    elif driver.obj.ElementDimension == "2D":
        job.mesh = triangle_summary(mesh)
    elif job.expected_hex_count is not None:
        job.mesh = hexa_summary(mesh, job.expected_hex_count)
    else:
        job.mesh = _mesh_summary(mesh)
    job.mesh_revision = mesh_file_revision(Path(driver.temp_file_mesh))
    analysis = snapshot.getObject(job.analysis_id)
    setup = _setup(analysis)
    multipart = getattr(analysis, "CadelaFemComponentCount", 1) > 1
    material_elements = _prepare_material_groups(setup) if multipart else {}
    job.mesh_snapshot = snapshot_mesh(setup.mesh, setup.source)
    if setup.is_elmer:
        from .fem_elmer import convert_mesh

        convert_mesh(job, setup)
        return
    if setup.backend == "calculix_native":
        deck = _prepare_native_calculix(setup, job.directory.name)
    else:
        solver = FemToolsCcx(analysis, setup.solver)
        solver.setup_working_dir(job.directory.name)
        solver.update_objects()
        if diagnostic := solver.check_prerequisites():
            raise RuntimeError(diagnostic)
        if multipart:
            deck = _write_multipart_deck(solver, material_elements)
        else:
            solver.write_inp_file()
            deck = Path(solver.inp_file_name)
    if not deck.is_file() or deck.stat().st_size == 0:
        raise RuntimeError("FreeCAD did not produce a CalculiX input deck.")
    job.deck = deck
    job.phase = "solving"
    _launch(job, job.solver_executable, ["-i", deck.stem])


def _prepare_native_calculix(setup: Setup, work: str) -> Path:
    from importlib import import_module

    checks = import_module("femtools.checksanalysis")
    members = import_module("femtools.membertools")
    tools = import_module("femsolver.calculix.calculixtools")
    if diagnostic := checks.check_member_for_solver_calculix(
        setup.analysis, setup.solver, setup.mesh, members.AnalysisMember(setup.analysis)
    ):
        raise RuntimeError(diagnostic)
    setup.solver.WorkingDirectory = work
    driver = tools.CalculiXTools(setup.solver)
    driver.prepare()
    return Path(driver.model_file)


def mesh_file_revision(path: Path) -> str:
    digest = sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def mesh_source_revision(source: App.DocumentObject) -> str:
    return sha256(shape_in_document(source).exportBrepToString().encode()).hexdigest()


def _prepare_material_groups(setup: Setup) -> dict[str, list[int]]:
    mesh = setup.mesh.FemMesh
    volume_groups = {
        mesh.getGroupName(group): mesh.getGroupElements(group)
        for group in mesh.Groups
        if mesh.getGroupElementType(group) == "Volume"
    }
    assigned: set[int] = set()
    material_elements = {}
    for member in setup.analysis.Group:
        if not member.isDerivedFrom("App::MaterialObjectPython"):
            continue
        elements = {
            index
            for ref, names in member.References
            if ref == setup.source
            for name in names
            for index in volume_groups.get(name, ())
        }
        if not elements or not assigned.isdisjoint(elements):
            raise RuntimeError(
                f"Gmsh did not produce a unique volume group for {member.Label}."
            )
        # The CalculiX writer looks up volume groups by the material object's name.
        group = mesh.addGroup(f"{member.Name}_Cadela", "Volume")
        ordered = sorted(elements)
        mesh.addGroupElements(group, ordered)
        material_elements[member.Name] = ordered
        assigned.update(elements)
    if assigned != set(mesh.Volumes):
        raise RuntimeError(
            "The material volume groups do not cover the generated mesh."
        )
    setup.mesh.FemMesh = mesh
    return material_elements


def _write_multipart_deck(solver: Any, material_elements: dict[str, list[int]]) -> Path:
    from femmesh.meshsetsgetter import MeshSetsGetter
    from femsolver.calculix.writer import FemInputWriterCcx
    from femtools.ccxtools import define_masks
    from femtools.membertools import AnalysisMember

    class GroupedMaterials(MeshSetsGetter):
        def get_materials_elements(self) -> None:
            # Use mesher-owned volume IDs instead of repeating native solid classification.
            for entry in self.member.mats_linear:
                obj = entry["Object"]
                entry["MaterialElements"] = [
                    (obj.References[0], material_elements[obj.Name], False)
                ]

    getter = GroupedMaterials(
        solver.analysis, solver.solver, solver.mesh, AnalysisMember(solver.analysis)
    )
    for kind, value in define_masks(solver.solver).items():
        name = f"mask_{kind}"
        if hasattr(type(getter), name):
            setattr(getter, name, value)
    getter.get_mesh_sets()
    writer = FemInputWriterCcx(
        solver.analysis,
        solver.solver,
        solver.mesh,
        getter.member,
        solver.working_dir,
        getter.mat_geo_sets,
    )
    return Path(writer.write_solver_input())


def _vector(value: Any) -> Vector:
    return (value.x, value.y, value.z)


def _reactions(path: Path) -> list[Reaction]:
    if not path.is_file():
        return []
    reactions: dict[str, Vector] = {}
    pending = None
    with path.open(encoding="ascii", errors="replace") as stream:
        for line in stream:
            if match := re.search(
                r"total force \(fx,fy,fz\) for set (\S+) and time", line
            ):
                pending = match[1]
            elif pending is not None and line.strip():
                values = line.split()
                if len(values) == 3:
                    x, y, z = (float(value) for value in values)
                    if all(isfinite(value) for value in (x, y, z)):
                        reactions[pending] = (x, y, z)
                pending = None
    return [{"node_set": name, "force_n": vector} for name, vector in reactions.items()]


def _section_results(path: Path) -> list[SectionResult]:
    if not path.is_file():
        return []
    sections: dict[str, SectionResult] = {}
    name = None
    force_and_moment: list[float] = []
    expected = 0
    with path.open(encoding="ascii", errors="replace") as stream:
        for line in stream:
            if match := re.search(r"statistics for surface set (\S+) and time", line):
                name = match[1]
                force_and_moment = []
                expected = 0
            elif name is None:
                continue
            elif "total surface force (fx,fy,fz) and moment about the origin" in line:
                expected = 6
            elif "area, normal force (+ = tension)" in line:
                expected = 5
            elif expected and line.strip():
                fields = line.split()
                if len(fields) == expected:
                    values = [float(field) for field in fields]
                    if all(isfinite(value) for value in values):
                        if expected == 6:
                            force_and_moment = values
                        elif force_and_moment and values[0] > 0:
                            fx, fy, fz, mx, my, mz = force_and_moment
                            sections[name] = {
                                "surface_set": name,
                                "force_n": (fx, fy, fz),
                                "moment_about_origin_n_mm": (mx, my, mz),
                                "area_mm2": values[0],
                            }
                expected = 0
    return list(sections.values())


def _read_solution(job: Job) -> None:
    from feminout.importCcxFrdResults import read_frd_result

    deck = job.deck
    if deck is None or "Job finished" not in job.log_tail or "*ERROR" in job.log_tail:
        raise RuntimeError(
            "CalculiX did not complete successfully. See the solver log."
        )
    if job.analysis_type in {"frequency", "buckling"}:
        job.eigen_solution = fem_studies.read_eigen_solution(
            deck.with_suffix(".dat"), job.analysis_type
        )
    path = deck.with_suffix(".frd")
    if not path.is_file():
        if job.eigen_solution is not None:
            return
        raise RuntimeError("CalculiX did not produce an FRD result.")
    parsed = read_frd_result(str(path))
    job.frames = fem_frames.describe(job, parsed["Results"])
    if job.eigen_solution is not None:
        return
    if not job.frames or job.frames[-1]["index"] != len(parsed["Results"]) - 1:
        raise RuntimeError("CalculiX did not produce a usable nodal result.")
    frame = job.frames[-1]
    fields = frame["fields"]
    job.nodes = _frame_nodes(job, frame, parsed)
    job.cached_frame = None
    if job.analysis_type == "thermomech":
        time = frame["time_s"]
        if "temperature_k" not in fields or time is None:
            raise RuntimeError(
                "CalculiX returned incomplete or invalid nodal temperatures."
            )
        job.thermal_solution = {
            "time_s": time,
            "min_temperature_k": min(node["temperature_k"] for node in job.nodes),
            "max_temperature_k": max(node["temperature_k"] for node in job.nodes),
        }
    if job.pure_heat:
        return
    if not {"displacement_mm", "von_mises_mpa"}.issubset(fields):
        raise RuntimeError(
            "CalculiX returned incomplete nodal displacements or stresses."
        )
    job.summary = {
        "max_displacement_mm": max(
            hypot(*node["displacement_mm"]) for node in job.nodes
        ),
        "max_von_mises_mpa": max(node["von_mises_mpa"] for node in job.nodes),
        "reactions": _reactions(deck.with_suffix(".dat")),
        "sections": _section_results(deck.with_suffix(".dat")),
    }


def _tail(path: Path | None) -> str:
    if path is None or not path.is_file():
        return ""
    with path.open("rb") as stream:
        stream.seek(max(0, path.stat().st_size - 4096))
        return stream.read(4096).decode("utf-8", errors="replace")


def _close_snapshot(name: str) -> None:
    try:
        if name in App.listDocuments():
            App.closeDocument(name)
    finally:
        private_documents.discard(name)


def _finish(job: Job, state: State) -> None:
    if job.process is not None and job.process.poll() is None:
        job.process.kill()
        job.process.wait(timeout=5)
    job.log_tail = _tail(job.log_path)
    if job.track_increments and job.deck is not None:
        job.increment_progress = fem_studies.read_increment(
            job.deck.with_suffix(".sta")
        )
    job.state = state
    job.mesh_driver = None
    try:
        if job.snapshot_id is not None:
            _close_snapshot(job.snapshot_id)
    finally:
        if state != "completed":
            job.directory.cleanup()


def advance_runs() -> None:
    for job in _jobs.values():
        if job.state != "running" or job.process is None:
            continue
        try:
            if App.listDocuments().get(job.document_id) != job.document:
                _finish(job, "canceled")
                continue
            code = job.process.poll()
            if code is None:
                if monotonic() - job.started > PHASE_TIMEOUT_SECONDS:
                    raise RuntimeError(f"FEM {job.phase} exceeded its time limit.")
                continue
            job.log_tail = _tail(job.log_path)
            if code != 0:
                raise RuntimeError(
                    f"FEM {job.phase} exited with code {code}. See the job log."
                )
            if job.source_id is not None:
                from .fem_meshing import complete_mesh

                complete_mesh(job)
                _finish(job, "completed")
            elif job.phase == "meshing":
                _start_solver(job)
            elif job.phase == "converting":
                from .fem_elmer import start_solver

                start_solver(job)
            else:
                if job.solver == "elmer":
                    from .fem_elmer import read_solution

                    read_solution(job)
                else:
                    _read_solution(job)
                _finish(job, "completed")
        except Exception as error:  # noqa: BLE001 -- Isolate native and process errors to the job.
            job.diagnostic = str(error)[:2048]
            job.nodes.clear()
            job.summary = None
            job.thermal_solution = None
            _finish(job, "failed")


def stop_runs() -> None:
    for job in _jobs.values():
        if job.state == "running":
            _finish(job, "canceled")
        else:
            job.directory.cleanup()
    _jobs.clear()


def _stale(job: Job) -> bool:
    document = App.listDocuments().get(job.document_id)
    if document != job.document or document is None:
        return True
    if job.source_id is not None:
        source = document.getObject(job.source_id)
        try:
            return source is None or mesh_source_revision(source) != job.revision
        except (CommandError, RuntimeError):
            return True
    if job.analysis_id is None:
        return True
    analysis = document.getObject(job.analysis_id)
    if getattr(analysis, "CadelaFemId", None) != job.analysis_token:
        return True
    try:
        return _revision(_setup(analysis)) != job.revision
    except (CommandError, RuntimeError):
        return True


def _report(job: Job) -> Run:
    if (
        job.track_increments
        and job.state == "running"
        and job.deck is not None
        and (progress := fem_studies.read_increment(job.deck.with_suffix(".sta")))
    ):
        job.increment_progress = progress
    return {
        "document_id": job.document_id,
        "analysis_id": job.analysis_id,
        "source_id": job.source_id,
        "mesher": job.mesher,
        "run_id": job.run_id,
        "input_revision": job.revision,
        "max_element_size_mm": job.max_element_size_mm,
        "element_order": job.element_order,
        "mesh_revision": job.mesh_revision,
        "hex_divisions": job.hex_divisions,
        "state": job.state,
        "phase": job.phase,
        "stale": _stale(job),
        "gmsh_version": job.gmsh_version,
        "calculix_version": job.calculix_version,
        "solver": job.solver,
        "solver_version": job.solver_version,
        "mesh": job.mesh,
        "result": job.summary,
        "analysis_type": job.analysis_type,
        "eigen_solution": job.eigen_solution,
        "thermal_solution": job.thermal_solution,
        "increment_progress": job.increment_progress,
        "diagnostic": job.diagnostic,
        "log_tail": _tail(job.log_path) if job.state == "running" else job.log_tail,
    }


def _job(args: fem.RunTarget) -> Job:
    job = _jobs.get(args.run_id)
    if job is None or job.document_id != args.document_id:
        raise CommandError(
            "fem_run_not_found", "No retained FEM run matches that document and run ID."
        )
    return job


def inspect_run(args: fem.InspectFemRun) -> Run:
    return _report(_job(args))


def cancel_run(args: fem.CancelFemRun) -> Run:
    job = _job(args)
    if job.state == "running":
        _finish(job, "canceled")
    return _report(job)


def result_frame(
    args: fem.RunTarget, index: int | None
) -> tuple[Job, fem_frames.Frame]:
    job = _job(args)
    if job.state != "completed" or not fem_frames.catalog(job):
        raise CommandError(
            "fem_results_unavailable", "Choose a completed FEM run with nodal fields."
        )
    return job, fem_frames.select(job, index)


def _frame_nodes(job: Job, frame: fem_frames.Frame, parsed: Any = None) -> list[Node]:
    index = frame["index"]
    if job.nodes and index == fem_frames.catalog(job)[-1]["index"]:
        return job.nodes
    if job.cached_frame is not None and job.cached_frame[0] == index:
        return job.cached_frame[1]
    from femresult.resulttools import calculate_von_mises

    if parsed is None:
        parsed = fem_frames.read_native(job)
    positions = parsed["Nodes"]
    if not 0 < len(positions) <= MAX_NODES:
        raise CommandError(
            "fem_results_unavailable", "The frame has no usable nodal mesh."
        )
    fields = parsed["Results"][index]
    displacement = fields.get("disp")
    stress = fields.get("stress") if "von_mises_mpa" in frame["fields"] else None
    temperature = fields.get("temp")
    if any(
        field is not None and field.keys() != positions.keys()
        for field in (displacement, stress, temperature)
    ):
        raise CommandError(
            "fem_results_unavailable", "The frame contains incomplete nodal fields."
        )
    is_mode = frame["mode"] is not None
    rows: list[Node] = []
    for node in sorted(positions):
        row: Node = {"node_id": node, "position_mm": _vector(positions[node])}
        if displacement:
            vector = _vector(displacement[node])
            if is_mode:
                row["mode_shape"] = vector
            else:
                row["displacement_mm"] = vector
        if stress:
            row["von_mises_mpa"] = float(calculate_von_mises(stress[node]))
        if temperature:
            row["temperature_k"] = temperature[node]
        if not all(
            isfinite(value)
            for value in (
                *row["position_mm"],
                *row.get("mode_shape", ()),
                *row.get("displacement_mm", ()),
                row.get("von_mises_mpa", 0),
                row.get("temperature_k", 0),
            )
        ):
            raise CommandError(
                "fem_results_unavailable", "The frame contains nonfinite nodal values."
            )
        rows.append(row)
    job.cached_frame = (index, rows)
    return rows


def list_result_frames(args: fem.ListFemResultFrames) -> fem_frames.Frames:
    job, _ = result_frame(args, None)
    frames = fem_frames.catalog(job)
    end = args.offset + args.limit
    return {
        "stale": _stale(job),
        "total": len(frames),
        "next_offset": end if end < len(frames) else None,
        "frames": frames[args.offset : end],
    }


def read_results(args: fem.ReadFemResults) -> Results:
    job, frame = result_frame(args, args.frame)
    nodes = _frame_nodes(job, frame)
    end = args.offset + min(100, max(1, args.limit))
    return {
        "stale": _stale(job),
        "frame": frame,
        "total": len(nodes),
        "next_offset": end if end < len(nodes) else None,
        "nodes": nodes[args.offset : end],
    }


def export_results(args: fem.ExportFemResults) -> ResultsFile:
    job, frame = result_frame(args, args.frame)
    nodes = _frame_nodes(job, frame)
    columns = ["node_id", "x_mm", "y_mm", "z_mm"]
    fields = frame["fields"]
    if "displacement_mm" in fields:
        columns.extend(("ux_mm", "uy_mm", "uz_mm"))
    if "mode_shape" in fields:
        columns.extend(("mode_x", "mode_y", "mode_z"))
    if "von_mises_mpa" in fields:
        columns.append("von_mises_mpa")
    if "temperature_k" in fields:
        columns.append("temperature_k")
    with (
        _export_file(args.path, (".csv",)) as (staged, path),
        staged.open("w", encoding="utf-8", newline="") as stream,
    ):
        writer = csv.writer(stream)
        writer.writerow(columns)
        for node in nodes:
            row = [node["node_id"], *node["position_mm"]]
            if "displacement_mm" in fields:
                row.extend(node["displacement_mm"])
            if "mode_shape" in fields:
                row.extend(node["mode_shape"])
            if "von_mises_mpa" in fields:
                row.append(node["von_mises_mpa"])
            if "temperature_k" in fields:
                row.append(node["temperature_k"])
            writer.writerow(row)
    return {"path": str(path), "size_bytes": path.stat().st_size, "stale": _stale(job)}


def export_solver_files(args: fem.ExportFemSolverFiles) -> ResultsFile:
    job = _job(args)
    if job.state != "completed" or job.deck is None:
        raise CommandError(
            "fem_results_unavailable", "Choose a completed native solver run."
        )
    work = Path(job.directory.name)
    if job.solver == "elmer":
        from .fem_elmer import solver_files

        files = solver_files(work, args.kind)
    elif args.kind == "input":
        files = [job.deck]
    else:
        files = [job.deck.with_suffix(ext) for ext in (".frd", ".dat", ".sta")]
    files = [file for file in files if file.is_file()]
    if not files:
        raise CommandError(
            "fem_results_unavailable", "The requested native files are unavailable."
        )
    with (
        _export_file(args.path, (".zip",)) as (staged, path),
        ZipFile(staged, "w", compression=ZIP_DEFLATED, compresslevel=1) as archive,
    ):
        for file in files:
            archive.write(file, file.relative_to(work).as_posix())
    return {"path": str(path), "size_bytes": path.stat().st_size, "stale": _stale(job)}
