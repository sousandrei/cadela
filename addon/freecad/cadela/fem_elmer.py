from __future__ import annotations

import os
from importlib import import_module
from math import hypot, isfinite
from pathlib import Path
from shutil import which
from typing import TYPE_CHECKING

import FreeCAD as App

from . import fem
from .protocol import CommandError

if TYPE_CHECKING:
    from .fem import Job, Setup


def _dependency(name: str) -> str | None:
    if not fem.available():
        return None
    settings = import_module("femsolver.settings")
    candidate = settings.get_binary(name, silent=True)
    if not candidate:
        return None
    return which(str(candidate)) or which(
        str(candidate), path=str(Path(App.getHomePath()) / "bin")
    )


def dependencies() -> dict[str, str | None]:
    return {
        name: _dependency(name)
        for name in ("ElmerSolver", "ElmerGrid", "Mystran", "Z88")
    }


def require_dependencies() -> tuple[str, str]:
    solver, grid = _dependency("ElmerSolver"), _dependency("ElmerGrid")
    if solver is None or grid is None:
        raise CommandError(
            "fem_dependency_unavailable",
            "Set both ElmerSolver and ElmerGrid in FreeCAD FEM preferences or on PATH.",
        )
    return solver, grid


def create_solver(document: App.Document) -> App.DocumentObject:
    import ObjectsFem

    solver = ObjectsFem.makeSolverElmer(document)
    equation = ObjectsFem.makeEquationElasticity(document, solver)
    equation.CalculateStresses = True
    equation.DisplaceMesh = False
    return solver


def convert_mesh(job: Job, setup: Setup) -> None:
    if job.elmer_grid is None:
        raise RuntimeError("The Elmer run has no ElmerGrid executable.")
    native_writer = import_module("femsolver.elmer.writer")
    membertools = import_module("femtools.membertools")
    for spring in membertools.get_member(setup.analysis, "Fem::ConstraintSpring"):
        coefficient = spring.NormalStiffness.getValueAs("N/m").Value
        if (
            spring.ElmerStiffness != "Normal Stiffness"
            or not isfinite(coefficient)
            or coefficient >= 0
        ):
            raise RuntimeError(
                "Use a normal spring with a negative native traction coefficient for a restoring Elmer support."
            )
    work = Path(job.directory.name)
    writer = native_writer.Writer(setup.solver, str(work))
    writer.write_solver_input()
    unused = (
        set(membertools.get_member(setup.analysis, "Fem::Constraint"))
        - writer.getHandledConstraints()
    )
    if unused:
        labels = ", ".join(sorted(obj.Label for obj in unused))
        raise RuntimeError(
            f"The native Elmer writer ignored these constraints: {labels}."
        )
    deck = work / "case.sif"
    if not deck.is_file() or deck.stat().st_size == 0:
        raise RuntimeError("FreeCAD did not produce an Elmer input deck.")
    setup.mesh.FemMesh.write(str(work / "mesh.unv"))
    job.deck = deck
    job.phase = "converting"
    fem._launch(job, job.elmer_grid, ["8", "2", "mesh.unv", "-out", str(work)])


def start_solver(job: Job) -> None:
    if job.solver_executable is None:
        raise RuntimeError("The Elmer run has no solver executable.")
    work = Path(job.directory.name)
    if not all(
        (work / f"mesh.{name}").is_file()
        for name in ("header", "nodes", "elements", "boundary", "names")
    ):
        raise RuntimeError("ElmerGrid did not produce the named solver mesh.")
    env = {**os.environ, "OMP_NUM_THREADS": "1"}
    root = Path(job.solver_executable).resolve().parent.parent
    if (root / "share" / "elmersolver" / "lib").is_dir():
        env.setdefault("ELMER_HOME", str(root))
    job.phase = "solving"
    fem._launch(job, job.solver_executable, [], env)


def solver_files(work: Path, kind: str) -> list[Path]:
    if kind == "input":
        return [
            work / name
            for name in (
                "case.sif",
                "ELMERSOLVER_STARTINFO",
                "mesh.header",
                "mesh.nodes",
                "mesh.elements",
                "mesh.boundary",
                "mesh.names",
            )
        ]
    return sorted(
        file for file in (work / "Result").glob("*") if file.suffix in {".vtu", ".pvd"}
    )


def read_solution(job: Job) -> None:
    if job.log_path is not None:
        with job.log_path.open(encoding="utf-8", errors="replace") as log:
            if any(
                "linear iteration did not converge to tolerance" in line.casefold()
                for line in log
            ):
                raise RuntimeError(
                    "Elmer's linear solver did not converge. Review the solver tolerance and iteration settings."
                )
    vtk = import_module("vtkmodules.vtkIOXML")
    results = sorted((Path(job.directory.name) / "Result").glob("*.vtu"))
    if not results or "ELMER SOLVER FINISHED" not in job.log_tail:
        raise RuntimeError("Elmer did not complete successfully. See the solver log.")
    reader = vtk.vtkXMLUnstructuredGridReader()
    reader.SetFileName(str(results[-1]))
    reader.Update()
    data = reader.GetOutput()
    count = data.GetNumberOfPoints()
    if not 0 < count <= fem.MAX_NODES:
        raise RuntimeError("Elmer did not produce a usable nodal result.")
    point_data = data.GetPointData()
    arrays = {
        point_data.GetArrayName(index).lower().replace(" ", ""): point_data.GetArray(
            index
        )
        for index in range(point_data.GetNumberOfArrays())
    }
    displacements = arrays.get("displacement")
    von_mises = arrays.get("vonmises")
    if (
        displacements is None
        or von_mises is None
        or displacements.GetNumberOfComponents() != 3
        or von_mises.GetNumberOfComponents() != 1
    ):
        raise RuntimeError(
            f"Elmer did not return displacement and stress fields. Found: {', '.join(arrays)}."
        )
    nodes: list[fem.Node] = []
    for index in range(count):
        x, y, z = data.GetPoint(index)
        dx, dy, dz = displacements.GetTuple3(index)
        stress = von_mises.GetTuple1(index) / 1e6
        if not all(isfinite(value) for value in (x, y, z, dx, dy, dz, stress)):
            raise RuntimeError("Elmer returned nonfinite nodal displacement or stress.")
        nodes.append(
            {
                "node_id": index + 1,
                "position_mm": (x, y, z),
                "displacement_mm": (dx * 1000, dy * 1000, dz * 1000),
                "von_mises_mpa": stress,
            }
        )
    job.nodes = nodes
    job.summary = {
        "max_displacement_mm": max(hypot(*node["displacement_mm"]) for node in nodes),
        "max_von_mises_mpa": max(node["von_mises_mpa"] for node in nodes),
        "reactions": [],
        "sections": [],
    }
