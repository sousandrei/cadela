import math
from pathlib import Path

from .client import Client, close_document
from .fem import FEM_STEEL, start_fem_run
from .fem_post import available, check_thermal
from .fem_structural import _nodes

INCREMENTS = {
    "duration_s": 1,
    "initial_increment_s": 0.1,
    "min_increment_s": 0.001,
    "max_increment_s": 0.2,
    "max_increments": 100,
}

AXIAL_RESTRAINTS = [
    {"kind": "displacement", "element": "Face1", "x_mm": 0},
    {"kind": "displacement", "element": "Face3", "y_mm": 0},
    {"kind": "displacement", "element": "Face5", "z_mm": 0},
]


def fem_thermal_workflow(client: Client, directory: Path) -> None:
    doc = {
        "document_id": client.call("create_document", label="Heat Transfer")[
            "document_id"
        ]
    }
    bar = client.call("create_box", **doc, length_mm=100, width_mm=10, height_mm=10)[
        "object_id"
    ]
    options = {**doc, "object_id": bar, "material": FEM_STEEL, "max_element_size_mm": 6}
    study = {
        "kind": "thermal",
        "material": {
            "conductivity_w_m_k": 10,
            "specific_heat_j_kg_k": 500,
            "expansion_per_k": 12e-6,
        },
        "initial_temperature_k": 300,
        "conditions": [
            {"kind": "temperature", "face": "Face1", "temperature_k": 300},
            {"kind": "temperature", "face": "Face2", "temperature_k": 400},
        ],
    }
    saved_coupled = None
    for mode in ("heat_transfer", "uncoupled", "coupled"):
        analysis = client.call(
            "create_fem_analysis",
            **options,
            boundaries=AXIAL_RESTRAINTS if mode != "heat_transfer" else [],
            study={**study, "coupling": mode},
        )["analysis_id"]
        run = start_fem_run(client, doc, analysis)
        nodes = _nodes(client, doc, run)
        assert all(
            abs(node["temperature_k"] - 300 - node["position_mm"][0]) < 0.01
            for node in nodes
        )
        if mode != "heat_transfer":
            actual = max(node["displacement_mm"][0] for node in nodes)
            assert math.isclose(actual, 0.06, rel_tol=0.02), actual
            print(
                f"CalculiX {mode} thermoelastic bar: {actual:.6f} mm expansion vs. 0.060000 mm analytical."
            )
            if mode == "coupled":
                saved = client.call("save_fem_result", **doc, run_id=run["run_id"])
                saved_coupled = (
                    saved["result_id"],
                    {node["node_id"]: node["temperature_k"] for node in nodes},
                )
        else:
            assert run["result"] is None and all(
                "displacement_mm" not in node for node in nodes
            )
            path = directory / "Thermal result.csv"
            client.call(
                "export_fem_results", **doc, run_id=run["run_id"], path=str(path)
            )
            assert (
                path.read_text().splitlines()[0]
                == "node_id,x_mm,y_mm,z_mm,temperature_k"
            )
            print("CalculiX steady heat: verified a 1 K/mm gradient and thermal CSV.")

    for surface, expected_cold in (
        (
            {
                "kind": "convection",
                "face": "Face2",
                "ambient_temperature_k": 300,
                "coefficient_w_m2_k": 100,
            },
            310,
        ),
        (
            {
                "kind": "radiation",
                "face": "Face2",
                "ambient_temperature_k": 300,
                "emissivity": 0.8,
            },
            (300**4 + 1000 / (0.8 * 5.670374419e-8)) ** 0.25,
        ),
    ):
        analysis = client.call(
            "create_fem_analysis",
            **options,
            boundaries=[],
            study={
                **study,
                "conditions": [
                    {"kind": "flux", "face": "Face1", "inward_w_m2": 1000},
                    surface,
                ],
            },
        )["analysis_id"]
        thermal = start_fem_run(client, doc, analysis)["thermal_solution"]
        assert math.isclose(
            thermal["min_temperature_k"], expected_cold, abs_tol=0.15
        ), thermal
        assert math.isclose(
            thermal["max_temperature_k"] - thermal["min_temperature_k"],
            10,
            abs_tol=0.02,
        ), thermal
        print(
            f"CalculiX flux and {surface['kind']}: {thermal['min_temperature_k']:.4f} K vs. {expected_cold:.4f} K."
        )

    duration = 10
    analysis = client.call(
        "create_fem_analysis",
        **options,
        boundaries=[],
        study={
            **study,
            "conditions": [{"kind": "body_heat", "total_power_w": 1}],
            "transient": {**INCREMENTS, "duration_s": duration, "max_increment_s": 1},
        },
    )["analysis_id"]
    run = start_fem_run(client, doc, analysis)
    thermal = run["thermal_solution"]
    assert (
        run["increment_progress"]["accepted"]
        and run["increment_progress"]["increment"] > 1
    ), run
    expected = 300 + duration / (1e-5 * float(FEM_STEEL["density_kg_m3"]) * 500)
    assert math.isclose(thermal["time_s"], duration, abs_tol=1e-6), thermal
    assert math.isclose(thermal["min_temperature_k"], expected, abs_tol=0.003), thermal
    assert math.isclose(thermal["max_temperature_k"], expected, abs_tol=0.003), thermal
    target = {**doc, "run_id": run["run_id"]}
    frames = client.call("list_fem_result_frames", **target)["frames"]
    assert 0 < frames[0]["time_s"] < frames[-1]["time_s"] == duration, frames
    early = client.call("read_fem_results", **target, frame=frames[0]["index"], limit=3)
    early_temperature = 300 + frames[0]["time_s"] / (
        1e-5 * float(FEM_STEEL["density_kg_m3"]) * 500
    )
    assert all(
        math.isclose(row["temperature_k"], early_temperature, abs_tol=0.003)
        for row in early["nodes"]
    ), early
    transient = client.call("save_fem_result", **target, frame=frames[0]["index"])
    assert transient["frame"] == early["frame"], transient
    post = None
    if available(client):
        final = client.call("save_fem_result", **target)
        post = check_thermal(
            client, doc, transient["result_id"], final["result_id"], expected
        )
    path = str(directory / "Thermoelastic result.FCStd")
    client.call("save_document_as", **doc, path=path)
    close_document(client, doc["document_id"])
    doc["document_id"] = client.call("open_document", path=path)["document_id"]
    if post is not None:
        pipeline = client.call("inspect_fem_result_pipeline", **doc, **post)
        assert pipeline["frame"]["time_s"] == duration and not pipeline["stale"], (
            pipeline
        )
    assert (
        client.call(
            "read_saved_fem_result", **doc, result_id=transient["result_id"], limit=3
        )
        == early
    )
    assert saved_coupled is not None
    result_id, live_temperatures = saved_coupled
    offset = 0
    restored = {}
    while True:
        page = client.call(
            "read_saved_fem_result",
            **doc,
            result_id=result_id,
            offset=offset,
            limit=100,
        )
        restored.update(
            (node["node_id"], node["temperature_k"]) for node in page["nodes"]
        )
        if page["next_offset"] is None:
            break
        offset = page["next_offset"]
    assert restored.keys() == live_temperatures.keys()
    assert all(
        math.isclose(float(value), live_temperatures[node], abs_tol=1e-8)
        for node, value in restored.items()
    )
    close_document(client, doc["document_id"])
    print(
        f"CalculiX transient body heat: {thermal['max_temperature_k']:.4f} K vs. {expected:.4f} K."
    )


def fem_nonlinear_workflow(client: Client, _directory: Path) -> None:
    doc = {
        "document_id": client.call("create_document", label="Plastic Bar")[
            "document_id"
        ]
    }
    bar = client.call("create_box", **doc, length_mm=100, width_mm=10, height_mm=10)[
        "object_id"
    ]
    analysis = client.call(
        "create_fem_analysis",
        **doc,
        object_id=bar,
        material=FEM_STEEL,
        max_element_size_mm=6,
        boundaries=[
            *AXIAL_RESTRAINTS,
            {
                "kind": "pressure",
                "element": "Face2",
                "pressure_mpa": 150,
                "reversed": True,
            },
        ],
        study={
            "kind": "nonlinear",
            "increments": INCREMENTS,
            "plasticity": {
                "hardening": "isotropic",
                "points": [
                    {"stress_mpa": 100, "plastic_strain": 0},
                    {"stress_mpa": 200, "plastic_strain": 0.02},
                ],
            },
        },
    )["analysis_id"]
    run = start_fem_run(client, doc, analysis)
    progress = run["increment_progress"]
    assert (
        progress["accepted"]
        and progress["increment"] > 1
        and progress["total_time_s"] == 1
    ), run
    actual = max(node["displacement_mm"][0] for node in _nodes(client, doc, run))
    expected = 100 * (150 / float(FEM_STEEL["youngs_modulus_mpa"]) + 0.01)
    assert math.isclose(actual, expected, rel_tol=0.01), (actual, expected)
    print(
        f"CalculiX elastoplastic bar: {actual:.6f} mm vs. {expected:.6f} mm analytical after {progress['increment']} increments."
    )
    arguments = {
        **doc,
        "object_id": bar,
        "material": FEM_STEEL,
        "max_element_size_mm": 6,
        "boundaries": [
            *AXIAL_RESTRAINTS,
            {
                "kind": "pressure",
                "element": "Face2",
                "pressure_mpa": 150,
                "reversed": True,
            },
        ],
    }
    bad = client.request(
        "tools/call",
        {
            "name": "create_fem_analysis",
            "arguments": {
                **arguments,
                "study": {
                    "kind": "nonlinear",
                    "geometric_nonlinearity": True,
                    "increments": {**INCREMENTS, "min_increment_s": 0.3},
                },
            },
        },
    )
    assert bad["isError"] and "ordered positive" in bad["content"][0]["text"], bad
    analysis = client.call(
        "create_fem_analysis",
        **arguments,
        study={
            "kind": "nonlinear",
            "increments": INCREMENTS,
            "geometric_nonlinearity": True,
        },
    )["analysis_id"]
    run = start_fem_run(client, doc, analysis)
    expected = 100 * 150 / float(FEM_STEEL["youngs_modulus_mpa"])
    actual = max(node["displacement_mm"][0] for node in _nodes(client, doc, run))
    assert math.isclose(actual, expected, rel_tol=0.01), (actual, expected)
    assert (
        run["increment_progress"]["accepted"]
        and run["increment_progress"]["total_time_s"] == 1
    ), run
    assert client.call("discard_document", **doc)["state"] == "closed"
    print(f"CalculiX geometrically nonlinear bar: {actual:.6f} mm at full load.")
