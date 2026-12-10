import math
import subprocess
from pathlib import Path
from zipfile import ZipFile

from .client import Client
from .fem import FEM_STEEL, start_fem_run
from .fem_structural import _nodes
from .fem_thermal import AXIAL_RESTRAINTS


def fem_elmer_workflow(client: Client, directory: Path) -> None:
    doc = {
        "document_id": client.call("create_document", label="Elmer Elasticity")[
            "document_id"
        ]
    }
    bar = client.call("create_box", **doc, length_mm=40, width_mm=8, height_mm=6)[
        "object_id"
    ]
    options = {
        **doc,
        "object_id": bar,
        "material": FEM_STEEL,
        "max_element_size_mm": 4,
        "boundaries": [
            *AXIAL_RESTRAINTS,
            {
                "kind": "pressure",
                "element": "Face2",
                "pressure_mpa": 20,
                "reversed": True,
            },
        ],
    }
    analysis = client.call("create_fem_analysis", **options, solver="elmer")[
        "analysis_id"
    ]
    target = {**doc, "analysis_id": analysis}
    assert client.call("inspect_fem_analysis", **target)["solver"] == "elmer"
    dependencies = client.call("inspect_capabilities")["dependency_executables"]
    if not (dependencies["ElmerSolver"] and dependencies["ElmerGrid"]):
        error = client.request(
            "tools/call", {"name": "start_fem_analysis", "arguments": target}
        )
        assert (
            error["isError"]
            and "Set both ElmerSolver and ElmerGrid" in error["content"][0]["text"]
        ), error
        assert client.call("discard_document", **doc)["state"] == "closed"
        print("Elmer dependency preflight named both required executables.")
        return
    pending = client.call("start_fem_analysis", **target)
    cancellation = {**doc, "run_id": pending["run_id"]}
    canceled = client.call("cancel_fem_run", **cancellation)
    assert canceled["state"] == "canceled", canceled
    assert client.call("cancel_fem_run", **cancellation)["state"] == "canceled"
    run = start_fem_run(client, doc, analysis)
    assert (
        run["solver"] == "elmer"
        and run["solver_version"]
        and run["calculix_version"] is None
    ), run
    nodes = _nodes(client, doc, run)
    assert math.isclose(max(node["position_mm"][0] for node in nodes), 40, abs_tol=1e-4)
    displacement = max(node["displacement_mm"][0] for node in nodes)
    expected = 20 * 40 / float(FEM_STEEL["youngs_modulus_mpa"])
    assert math.isclose(displacement, expected, rel_tol=0.005), (displacement, expected)
    assert math.isclose(run["result"]["max_von_mises_mpa"], 20, rel_tol=0.005), run
    finer = start_fem_run(client, doc, analysis, max_element_size_mm=3)
    comparison = client.call(
        "compare_fem_runs", **doc, run_ids=[finer["run_id"], run["run_id"]]
    )
    assert comparison["solver"] == "elmer"
    assert comparison["solver_version"] == run["solver_version"]
    assert "calculix_version" not in comparison
    assert [step["run_id"] for step in comparison["steps"]] == [
        run["run_id"],
        finer["run_id"],
    ]
    input_path = directory / "Elmer input.zip"
    result_path = directory / "Elmer result.zip"
    for kind, path in (("input", input_path), ("result", result_path)):
        report = client.call(
            "export_fem_solver_files",
            **doc,
            run_id=run["run_id"],
            kind=kind,
            path=str(path),
        )
        assert report["size_bytes"] == path.stat().st_size and not report["stale"], (
            report
        )
    external = directory / "Elmer external"
    external.mkdir()
    with ZipFile(input_path) as archive:
        assert set(archive.namelist()) == {
            "case.sif",
            "ELMERSOLVER_STARTINFO",
            "mesh.header",
            "mesh.nodes",
            "mesh.elements",
            "mesh.boundary",
            "mesh.names",
        }
        archive.extractall(external)
    with ZipFile(result_path) as archive:
        assert any(name.endswith(".vtu") for name in archive.namelist())
    executed = subprocess.run(
        [dependencies["ElmerSolver"]],
        cwd=external,
        capture_output=True,
        timeout=30,
        check=False,
    )
    assert executed.returncode == 0 and list((external / "Result").glob("*.vtu")), (
        executed.stdout[-4000:]
    )
    reference = client.call("create_fem_analysis", **options)["analysis_id"]
    ccx = start_fem_run(client, doc, reference)
    ccx_displacement = max(
        node["displacement_mm"][0] for node in _nodes(client, doc, ccx)
    )
    assert math.isclose(displacement, ccx_displacement, rel_tol=0.005)
    modern = client.call("create_fem_analysis", **options, solver="calculix_native")[
        "analysis_id"
    ]
    modern_run = start_fem_run(client, doc, modern)
    native_displacement = max(
        node["displacement_mm"][0] for node in _nodes(client, doc, modern_run)
    )
    assert modern_run["solver"] == "calculix_native"
    assert math.isclose(displacement, native_displacement, rel_tol=0.005)
    client.call(
        "set_object_placement",
        **doc,
        object_id=bar,
        translation_mm={"x": 1, "y": 0, "z": 0},
    )
    assert client.call("inspect_fem_run", **doc, run_id=run["run_id"])["stale"]
    assert client.call("discard_document", **doc)["state"] == "closed"
    print(
        f"Elmer {run['solver_version']} and both CalculiX adapters: {displacement:.8f}, {ccx_displacement:.8f}, and {native_displacement:.8f} mm."
    )


def fem_spring_workflow(client: Client, _directory: Path) -> None:
    doc = {
        "document_id": client.call("create_document", label="Elmer Normal Spring")[
            "document_id"
        ]
    }
    bar = client.call("create_box", **doc, length_mm=40, width_mm=8, height_mm=6)[
        "object_id"
    ]
    options = {
        **doc,
        "object_id": bar,
        "material": FEM_STEEL,
        "max_element_size_mm": 4,
        "boundaries": [
            *AXIAL_RESTRAINTS[1:],
            {
                "kind": "force",
                "element": "Face2",
                "force_n": 96,
                "direction_element": "Face2",
            },
        ],
    }
    spring = {"kind": "spring", "face": "Face1", "normal_stiffness_n_m3": 1e11}
    invalid = client.request(
        "tools/call",
        {
            "name": "create_fem_analysis",
            "arguments": {
                **options,
                "solver": "calculix",
                "mechanical_conditions": [spring],
            },
        },
    )
    assert invalid["isError"] and "use Elmer" in invalid["content"][0]["text"], invalid
    dependencies = client.call("inspect_capabilities")["dependency_executables"]
    if not (dependencies["ElmerSolver"] and dependencies["ElmerGrid"]):
        assert client.call("discard_document", **doc)["state"] == "closed"
        return
    elastic_extension = 2 * 40 / float(FEM_STEEL["youngs_modulus_mpa"])
    for stiffness in (1e11, 2e11):
        analysis = client.call(
            "create_fem_analysis",
            **options,
            solver="elmer",
            mechanical_conditions=[{**spring, "normal_stiffness_n_m3": stiffness}],
        )["analysis_id"]
        run = start_fem_run(client, doc, analysis)
        nodes = _nodes(client, doc, run)
        support = [
            node["displacement_mm"][0]
            for node in nodes
            if abs(node["position_mm"][0]) < 1e-6
        ]
        displacement = max(node["displacement_mm"][0] for node in nodes)
        spring_travel = 2e6 / stiffness * 1000
        assert support and all(
            math.isclose(value, spring_travel, rel_tol=0.005) for value in support
        ), (support, min(node["displacement_mm"][0] for node in nodes), displacement)
        assert math.isclose(
            displacement, spring_travel + elastic_extension, rel_tol=0.005
        )
        print(
            f"Elmer spring {stiffness:.0e} N/m³: {min(support):.8f} mm support travel vs. {spring_travel:.8f} mm."
        )
    assert client.call("discard_document", **doc)["state"] == "closed"
