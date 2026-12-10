from __future__ import annotations

from importlib import import_module
from typing import TypedDict

import FreeCAD as App

from . import document_files, fem
from .native import require_document, require_object, undoable_transaction
from .protocol import CommandError
from .protocol import fem as requests


class SavedResult(TypedDict):
    document_id: str
    result_id: str
    analysis_id: str
    mesh_id: str
    run_id: str
    input_revision: str
    mesh_revision: str
    max_element_size_mm: float
    element_order: int
    gmsh_version: str
    calculix_version: str
    mesh: fem.MeshSummary
    result: fem.Summary
    stale: bool


def _stale(result: App.DocumentObject) -> bool:
    analysis = result.CadelaFemAnalysis
    if analysis is None or analysis.Name != result.CadelaAnalysisId:
        return True
    try:
        return fem._revision(fem._setup(analysis)) != result.CadelaInputRevision
    except (CommandError, RuntimeError):
        return True


def _info(result: App.DocumentObject) -> SavedResult:
    mesh: fem.MeshSummary = {
        "nodes": result.CadelaMeshNodes,
        "volume_elements": result.CadelaMeshVolumes,
    }
    if getattr(result, "CadelaMeshLines", 0):
        mesh["line_elements"] = result.CadelaMeshLines
    elif getattr(result, "CadelaMeshFaces", 0):
        mesh["surface_elements"] = result.CadelaMeshFaces
        mesh["min_triangle_mean_ratio"] = result.CadelaMeshQuality
    elif getattr(result, "CadelaHexMesh", False):
        mesh["min_hexa_scaled_jacobian"] = result.CadelaMeshQuality
    else:
        mesh["min_tetra_mean_ratio"] = result.CadelaMeshQuality
    return {
        "document_id": result.Document.Name,
        "result_id": result.Name,
        "analysis_id": result.CadelaAnalysisId,
        "mesh_id": result.Mesh.Name,
        "run_id": result.CadelaRunId,
        "input_revision": result.CadelaInputRevision,
        "mesh_revision": result.CadelaMeshRevision,
        "max_element_size_mm": result.CadelaMaxElementSize.Value,
        "element_order": result.CadelaElementOrder,
        "gmsh_version": result.CadelaGmshVersion,
        "calculix_version": result.CadelaCalculixVersion,
        "mesh": mesh,
        "result": {
            "max_displacement_mm": result.CadelaMaxDisplacement.Value,
            "max_von_mises_mpa": result.CadelaMaxStress,
            "reactions": [
                {"node_set": name, "force_n": fem._vector(force)}
                for name, force in zip(
                    result.CadelaReactionSets, result.CadelaReactionForces, strict=True
                )
            ],
            "sections": [
                {
                    "surface_set": name,
                    "force_n": fem._vector(force),
                    "moment_about_origin_n_mm": fem._vector(moment),
                    "area_mm2": area,
                }
                for name, force, moment, area in zip(
                    getattr(result, "CadelaSectionSets", []),
                    getattr(result, "CadelaSectionForces", []),
                    getattr(result, "CadelaSectionMoments", []),
                    getattr(result, "CadelaSectionAreas", []),
                    strict=True,
                )
            ],
        },
        "stale": _stale(result),
    }


def _saved(args: requests.InspectSavedFemResult) -> App.DocumentObject:
    result = require_object(require_document(args.document_id), args.result_id)
    if not getattr(result, "CadelaRunId", "") or not getattr(result, "Mesh", None):
        raise CommandError(
            "invalid_saved_fem_result",
            "Choose a saved Cadela FEM result with its native mesh.",
        )
    return result


def _write_provenance(
    result: App.DocumentObject,
    analysis: App.DocumentObject,
    job: fem.Job,
    mesh: fem.MeshSummary,
    summary: fem.Summary,
    mesh_revision: str,
) -> None:
    properties = (
        ("Link", "CadelaFemAnalysis", analysis),
        ("String", "CadelaAnalysisId", analysis.Name),
        ("String", "CadelaRunId", job.run_id),
        ("String", "CadelaInputRevision", job.revision),
        ("String", "CadelaMeshRevision", mesh_revision),
        ("Length", "CadelaMaxElementSize", job.max_element_size_mm),
        ("Integer", "CadelaElementOrder", job.element_order),
        ("String", "CadelaGmshVersion", job.gmsh_version),
        ("String", "CadelaCalculixVersion", job.calculix_version),
        ("Integer", "CadelaMeshNodes", mesh["nodes"]),
        ("Integer", "CadelaMeshVolumes", mesh["volume_elements"]),
        ("Integer", "CadelaMeshLines", mesh.get("line_elements", 0)),
        ("Integer", "CadelaMeshFaces", mesh.get("surface_elements", 0)),
        ("Bool", "CadelaHexMesh", "min_hexa_scaled_jacobian" in mesh),
        (
            "Float",
            "CadelaMeshQuality",
            mesh.get(
                "min_hexa_scaled_jacobian",
                mesh.get(
                    "min_tetra_mean_ratio", mesh.get("min_triangle_mean_ratio", 0)
                ),
            ),
        ),
        ("Length", "CadelaMaxDisplacement", summary["max_displacement_mm"]),
        ("Float", "CadelaMaxStress", summary["max_von_mises_mpa"]),
        (
            "StringList",
            "CadelaReactionSets",
            [row["node_set"] for row in summary["reactions"]],
        ),
        (
            "VectorList",
            "CadelaReactionForces",
            [App.Vector(*row["force_n"]) for row in summary["reactions"]],
        ),
        (
            "StringList",
            "CadelaSectionSets",
            [row["surface_set"] for row in summary["sections"]],
        ),
        (
            "VectorList",
            "CadelaSectionForces",
            [App.Vector(*row["force_n"]) for row in summary["sections"]],
        ),
        (
            "VectorList",
            "CadelaSectionMoments",
            [
                App.Vector(*row["moment_about_origin_n_mm"])
                for row in summary["sections"]
            ],
        ),
        (
            "FloatList",
            "CadelaSectionAreas",
            [row["area_mm2"] for row in summary["sections"]],
        ),
    )
    for kind, name, value in properties:
        result.addProperty(f"App::Property{kind}", name, "Cadela")
        setattr(result, name, value)
        result.setEditorMode(name, 1)


def save(args: requests.SaveFemResult) -> SavedResult:
    import ObjectsFem
    from feminout.importCcxFrdResults import read_frd_result

    import_tools = import_module("feminout.importToolsFem")
    resulttools = import_module("femresult.resulttools")

    job = fem._completed(args)
    if job.solver == "elmer":
        raise CommandError(
            "fem_results_unavailable",
            "Use the Elmer nodal or native result export for this run.",
        )
    document = require_document(args.document_id)
    document_files._ensure_idle(document)
    if document != job.document or job.deck is None or job.analysis_id is None:
        raise CommandError(
            "fem_results_unavailable", "Save the run from the original open document."
        )
    analysis = require_object(document, job.analysis_id)
    if getattr(analysis, "CadelaFemId", None) != job.analysis_token:
        raise CommandError(
            "invalid_fem_analysis", "The original analysis is no longer available."
        )
    for item in analysis.InList:
        if getattr(item, "CadelaRunId", None) == job.run_id and getattr(
            item, "Mesh", None
        ):
            return _info(item)
    mesh_summary, summary, revision = job.mesh, job.summary, job.mesh_revision
    path = job.deck.with_suffix(".frd")
    if (
        mesh_summary is None
        or summary is None
        or revision is None
        or not path.is_file()
    ):
        raise CommandError(
            "fem_results_unavailable",
            "The retained run no longer has a complete native result.",
        )
    parsed = read_frd_result(str(path))
    fields = parsed["Results"][-1]
    nodes = sorted(fields["disp"])
    for name in ("disp", "stress", "strain", "temp"):
        if name in fields and fields[name].keys() == fields["disp"].keys():
            fields[name] = {node: fields[name][node] for node in nodes}
    with undoable_transaction(document, "Save native FEM result"):
        result = ObjectsFem.makeResultMechanical(document, "CadelaFemResult")
        mesh = ObjectsFem.makeMeshResult(document, "CadelaFemResultMesh")
        mesh.FemMesh = import_tools.make_femmesh(parsed)
        result.Mesh = mesh
        import_tools.fill_femresult_mechanical(result, fields)
        resulttools.add_disp_apps(result)
        resulttools.add_von_mises(result)
        resulttools.add_principal_stress_std(result)
        resulttools.fill_femresult_stats(result)
        if (
            len(result.NodeNumbers) != len(job.nodes)
            or mesh.FemMesh.VolumeCount != mesh_summary["volume_elements"]
            or (
                "line_elements" in mesh_summary
                and mesh.FemMesh.EdgeCount != mesh_summary["line_elements"]
            )
            or (
                "surface_elements" in mesh_summary
                and mesh.FemMesh.FaceCount != mesh_summary["surface_elements"]
            )
        ):
            raise CommandError(
                "invalid_saved_fem_result",
                "FreeCAD did not produce the expected nodes and volumes.",
            )
        _write_provenance(result, analysis, job, mesh_summary, summary, revision)
        mesh.ViewObject.Visibility = False
        document.recompute()
        return _info(result)


def inspect(args: requests.InspectSavedFemResult) -> SavedResult:
    return _info(_saved(args))


def read(args: requests.ReadSavedFemResult) -> fem.Results:
    result = _saved(args)
    ids = result.NodeNumbers
    displacement = result.DisplacementVectors
    stress = result.vonMises
    temperature = getattr(result, "Temperature", [])
    positions = result.Mesh.FemMesh.Nodes
    total = len(ids)
    if (
        not total
        or len(displacement) != total
        or len(stress) != total
        or (temperature and len(temperature) != total)
    ):
        raise CommandError(
            "invalid_saved_fem_result",
            "The saved mesh and nodal fields have different lengths.",
        )
    end = min(total, args.offset + min(100, max(1, args.limit)))
    rows: list[fem.Node] = []
    for index in range(args.offset, end):
        node = ids[index]
        if node not in positions:
            raise CommandError(
                "invalid_saved_fem_result",
                "A result node is missing from its native mesh.",
            )
        row: fem.Node = {
            "node_id": node,
            "position_mm": fem._vector(positions[node]),
            "displacement_mm": fem._vector(displacement[index]),
            "von_mises_mpa": stress[index],
        }
        if temperature:
            row["temperature_k"] = temperature[index]
        rows.append(row)
    return {
        "stale": _stale(result),
        "total": total,
        "next_offset": end if end < total else None,
        "nodes": rows,
    }
