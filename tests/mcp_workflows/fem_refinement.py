import math
from pathlib import Path

from .client import Client, close_document
from .fem import FEM_STEEL, start_fem_run
from .fem_post import available, check_refinement


def fem_refinement_workflow(client: Client, directory: Path) -> None:
    doc = {
        "document_id": client.call("create_document", label="FEM Refinement Study")[
            "document_id"
        ]
    }
    left, right = [
        client.call("create_box", **doc, length_mm=20, width_mm=10, height_mm=10)[
            "object_id"
        ]
        for _ in range(2)
    ]
    client.call(
        "set_object_placement",
        **doc,
        object_id=right,
        translation_mm={"x": 20.001, "y": 0, "z": 0},
    )
    setup = client.call(
        "create_multipart_fem_analysis",
        **doc,
        regions=[
            {
                "object_id": left,
                "material": {"kind": "values", "properties": FEM_STEEL},
            },
            {
                "object_id": right,
                "material": {
                    "kind": "values",
                    "properties": {
                        "name": "Aluminum",
                        "density_kg_m3": 2700,
                        "youngs_modulus_mpa": 70000,
                        "poisson_ratio": 0.3,
                    },
                },
            },
        ],
        max_element_size_mm=6,
        boundaries=[
            {"object_id": left, "boundary": {"kind": "fixed", "face": "Face1"}},
            {
                "object_id": right,
                "boundary": {
                    "kind": "force",
                    "face": "Face2",
                    "force_n": 1000,
                    "direction_element": "Face2",
                },
            },
        ],
        interfaces=[
            {
                "kind": "tie",
                "tolerance_mm": 0.05,
                "dependent": {"object_id": right, "face": "Face1"},
                "independent": {"object_id": left, "face": "Face2"},
            }
        ],
    )
    target = {**doc, "analysis_id": setup["analysis_id"]}
    configure = {"max_element_size_mm": 6, "min_element_size_mm": 0}
    linear = client.call("configure_fem_mesh", **target, **configure, element_order=1)
    assert linear["mesh_settings"]["element_order"] == 1
    linear_run = start_fem_run(client, doc, setup["analysis_id"])
    assert linear_run["element_order"] == 1, linear_run
    second_order = client.call(
        "configure_fem_mesh", **target, **configure, element_order=2
    )
    assert second_order["mesh_settings"]["element_order"] == 2
    assert client.call("inspect_fem_run", **doc, run_id=linear_run["run_id"])["stale"]
    uniform = start_fem_run(client, doc, setup["analysis_id"])

    face = next(
        entry["element"]
        for entry in second_order["references"]
        if entry["property_name"] == "Direction"
    )
    local = client.call(
        "set_fem_mesh_region", **target, element=face, element_size_mm=4
    )
    (region,) = local["mesh_settings"]["regions"]
    local = client.call(
        "set_fem_mesh_region",
        **target,
        element=face,
        element_size_mm=3,
        region_id=region["region_id"],
    )
    assert local["mesh_settings"]["regions"] == [
        {"region_id": region["region_id"], "element_size_mm": 3}
    ], local
    coarse = start_fem_run(client, doc, setup["analysis_id"])
    assert coarse["mesh"]["volume_elements"] > uniform["mesh"]["volume_elements"], (
        coarse,
        uniform,
    )
    fine = start_fem_run(client, doc, setup["analysis_id"], max_element_size_mm=2)
    comparison = client.call(
        "compare_fem_runs", **doc, run_ids=[fine["run_id"], coarse["run_id"]]
    )
    first, second = comparison["steps"]
    assert (
        comparison["input_revision"]
        == fine["input_revision"]
        == coarse["input_revision"]
    ), comparison
    assert first["run_id"] == coarse["run_id"] and second["run_id"] == fine["run_id"], (
        comparison
    )
    assert second["mesh"]["volume_elements"] > first["mesh"]["volume_elements"], (
        comparison
    )
    assert second["mesh_revision"] != first["mesh_revision"], comparison
    assert abs(second["displacement_change_percent"]) < 5, comparison
    expected = 1000 * 20 / 100 * (1 / 210000 + 1 / 70000)
    for step in (first, second):
        assert math.isclose(
            step["result"]["max_displacement_mm"], expected, rel_tol=0.06
        ), step
        assert math.isclose(
            step["result"]["reactions"][0]["force_n"][0], -1000, rel_tol=1e-4
        ), step
        assert 0 < step["mesh"]["min_tetra_mean_ratio"] <= 1, step

    live_page = client.call("read_fem_results", **doc, run_id=fine["run_id"], limit=3)
    saved = client.call("save_fem_result", **doc, run_id=fine["run_id"])
    assert not saved["stale"] and saved["mesh_revision"] == fine["mesh_revision"], saved
    assert saved["result"] == fine["result"] and saved["mesh"] == fine["mesh"], saved
    assert client.call("save_fem_result", **doc, run_id=fine["run_id"]) == saved
    post = (
        check_refinement(client, directory, doc, saved, coarse["run_id"])
        if available(client)
        else None
    )
    path = str(directory / "Two-material FEM Refinement.FCStd")
    client.call("save_document_as", **doc, path=path)
    close_document(client, doc["document_id"])
    doc["document_id"] = client.call("open_document", path=path)["document_id"]
    result = {**doc, "result_id": saved["result_id"]}
    restored = client.call("inspect_saved_fem_result", **result)
    expected_metadata = {**saved, **doc}
    for field in expected_metadata.keys() - {"result", "mesh"}:
        assert restored[field] == expected_metadata[field], (field, restored)
    for field in ("max_displacement_mm", "max_von_mises_mpa"):
        assert math.isclose(
            restored["result"][field], saved["result"][field], rel_tol=1e-10
        )
    for old_reaction, new_reaction in zip(
        saved["result"]["reactions"], restored["result"]["reactions"], strict=True
    ):
        assert old_reaction["node_set"] == new_reaction["node_set"]
        assert math.dist(old_reaction["force_n"], new_reaction["force_n"]) < 1e-8
    assert restored["mesh"]["nodes"] == saved["mesh"]["nodes"]
    assert restored["mesh"]["volume_elements"] == saved["mesh"]["volume_elements"]
    assert math.isclose(
        restored["mesh"]["min_tetra_mean_ratio"], saved["mesh"]["min_tetra_mean_ratio"]
    )
    after = client.call("read_saved_fem_result", **result, limit=3)
    assert all("temperature_k" not in row for row in after["nodes"]), after
    assert after["total"] == live_page["total"] and after["next_offset"] == 3
    for new, old in zip(after["nodes"], live_page["nodes"], strict=True):
        assert new["node_id"] == old["node_id"], (new, old)
        assert math.dist(new["position_mm"], old["position_mm"]) < 1e-6
        assert math.dist(new["displacement_mm"], old["displacement_mm"]) < 1e-8
        assert math.isclose(new["von_mises_mpa"], old["von_mises_mpa"], abs_tol=1e-5)
    result_ids = client.call(
        "inspect_fem_analysis", **doc, analysis_id=setup["analysis_id"]
    )["saved_result_ids"]
    assert saved["result_id"] in result_ids
    if post is not None:
        report = client.call("inspect_fem_result_pipeline", **doc, **post)
        assert not report["stale"] and report["cell_count"] > 0, report
        assert report["visible"] and report["displayed_field"] == "Displacement", report
    client.call(
        "set_object_placement",
        **doc,
        object_id=right,
        translation_mm={"x": 20.002, "y": 0, "z": 0},
    )
    assert client.call("inspect_saved_fem_result", **result)["stale"]
    if post is not None:
        assert client.call("inspect_fem_result_pipeline", **doc, **post)["stale"]
    assert client.call("discard_document", **doc)["state"] == "closed"
    print(
        f"FEM refinement: {first['mesh']['volume_elements']} to {second['mesh']['volume_elements']} "
        f"tetrahedra, displacement change {second['displacement_change_percent']:.3f}%, "
        "1000 N reaction and native result save/reopen verified."
    )
