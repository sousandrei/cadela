import math
from pathlib import Path
from time import monotonic, sleep
from typing import Any

from .client import Client, close_document

FEM_STEEL = {
    "name": "Steel",
    "density_kg_m3": 7850,
    "youngs_modulus_mpa": 210_000,
    "poisson_ratio": 0.3,
}


def start_fem_run(
    client: Client, doc: dict[str, str], analysis_id: str, **settings: Any
) -> dict[str, Any]:
    run = client.call("start_fem_analysis", **doc, analysis_id=analysis_id, **settings)
    assert run["state"] == "running" and run["phase"] == "meshing", run
    assert all(
        not entry["document_id"].startswith("CadelaFem")
        for entry in client.call("list_documents")["documents"]
    )
    deadline = monotonic() + 60
    while run["state"] == "running" and monotonic() < deadline:
        sleep(0.25)
        run = client.call("inspect_fem_run", **doc, run_id=run["run_id"])
    assert run["state"] == "completed" and not run["stale"], run
    return run


def configure_clamp_fem(
    client: Client, doc: dict[str, str], jaw: str
) -> tuple[str, str]:
    faces = client.call("list_subelements", **doc, object_id=jaw, kind="face")[
        "subelements"
    ]
    ends = [
        face for face in faces if face["normal"] and abs(face["normal"]["x"]) > 0.99
    ]
    joint = min(ends, key=lambda face: face["center_mm"]["x"])
    load = max(ends, key=lambda face: face["center_mm"]["x"])
    frame = client.call("create_box", **doc, length_mm=12, width_mm=24, height_mm=12)[
        "object_id"
    ]
    client.call(
        "set_object_placement",
        **doc,
        object_id=frame,
        translation_mm={
            "x": joint["center_mm"]["x"] - 12.001,
            "y": joint["center_mm"]["y"] - 12,
            "z": joint["center_mm"]["z"] - 6,
        },
    )
    steel = {"kind": "values", "properties": FEM_STEEL}
    cards = client.call("list_materials", query="Steel")["materials"]
    card = next(
        (
            item
            for item in cards
            if item["density_kg_m3"]
            and item["youngs_modulus_mpa"]
            and item["poisson_ratio"] is not None
        ),
        None,
    )
    frame_material = (
        {"kind": "card", "material_uuid": card["material_uuid"]} if card else steel
    )
    dependent = {"object_id": jaw, "face": joint["name"]}
    setup = client.call(
        "create_multipart_fem_analysis",
        **doc,
        max_element_size_mm=5,
        regions=[
            {"object_id": frame, "material": frame_material},
            {"object_id": jaw, "material": steel},
        ],
        boundaries=[
            {"object_id": frame, "boundary": {"kind": "fixed", "face": "Face1"}},
            {
                "object_id": jaw,
                "boundary": {
                    "kind": "force",
                    "face": load["name"],
                    "direction_element": load["name"],
                    "force_n": 100,
                    "reversed": True,
                },
            },
        ],
        interfaces=[
            {
                "kind": "tie",
                "dependent": dependent,
                "independent": {"object_id": frame, "face": "Face2"},
                "tolerance_mm": 0.05,
            },
        ],
        mesh_regions=[{"target": dependent, "element_size_mm": 3}],
    )
    return setup["analysis_id"], frame


def clamp_fem_assembly(client: Client, doc: dict[str, str], jaw: str) -> str:
    analysis, _ = configure_clamp_fem(client, doc, jaw)
    run = start_fem_run(client, doc, analysis)
    support = next(
        item
        for item in run["result"]["reactions"]
        if item["node_set"].startswith("FIXED")
    )
    assert math.isclose(support["force_n"][0], -100, rel_tol=1e-4), support
    print("FEM clamp jaw and frame transferred the 100 N load.")
    return run["run_id"]


def multipart_fem_workflow(client: Client, directory: Path) -> None:
    doc = {
        "document_id": client.call("create_document", label="FEM Interfaces")[
            "document_id"
        ]
    }
    left = client.call("create_box", **doc, length_mm=20, width_mm=10, height_mm=10)[
        "object_id"
    ]
    source = client.call("create_box", **doc, length_mm=20, width_mm=10, height_mm=10)[
        "object_id"
    ]
    right = client.call(
        "create_linked_component",
        **doc,
        source_document_id=doc["document_id"],
        source_object_id=source,
    )["object_id"]
    target = {**doc, "object_id": right}
    client.call(
        "set_object_placement", **target, translation_mm={"x": 20.001, "y": 0, "z": 0}
    )

    def values(name: str, density: int, modulus: int) -> dict[str, Any]:
        return {
            "kind": "values",
            "properties": {
                "name": name,
                "density_kg_m3": density,
                "youngs_modulus_mpa": modulus,
                "poisson_ratio": 0.3,
            },
        }

    dependent, independent = (
        {"object_id": right, "face": "Face1"},
        {"object_id": left, "face": "Face2"},
    )
    expected_mm = 1000 * 20 / 100 * (1 / 200_000 + 1 / 70_000)
    for kind in ("tie", "contact"):
        contact = kind == "contact"
        interface = (
            {
                "kind": "contact",
                "normal_stiffness_mpa_per_mm": 10_000,
                "adjust_mm": 0.01,
            }
            if contact
            else {"kind": "tie", "tolerance_mm": 0.05}
        )
        boundaries: list[dict[str, Any]] = [
            {"object_id": left, "boundary": {"kind": "fixed", "face": "Face1"}},
            {
                "object_id": right,
                "boundary": {
                    "kind": "force",
                    "face": "Face2",
                    "force_n": 1000,
                    "direction_element": "Face2",
                    "reversed": contact,
                },
            },
        ]
        if contact:
            boundaries.extend(
                [
                    {
                        "object_id": right,
                        "boundary": {
                            "kind": "displacement",
                            "face": "Face3",
                            "y_mm": 0,
                        },
                    },
                    {
                        "object_id": right,
                        "boundary": {
                            "kind": "displacement",
                            "face": "Face5",
                            "z_mm": 0,
                        },
                    },
                ]
            )
        setup = client.call(
            "create_multipart_fem_analysis",
            **doc,
            regions=[
                {"object_id": left, "material": values("Steel", 7850, 200_000)},
                {"object_id": right, "material": values("Aluminum", 2700, 70_000)},
            ],
            max_element_size_mm=4,
            boundaries=boundaries,
            interfaces=[
                {**interface, "dependent": dependent, "independent": independent}
            ],
            mesh_regions=[{"target": dependent, "element_size_mm": 3}],
        )
        run = start_fem_run(client, doc, setup["analysis_id"])
        expected = expected_mm + (1000 / (100 * 10_000) if contact else 0)
        assert math.isclose(
            run["result"]["max_displacement_mm"], expected, rel_tol=0.06
        ), run
        support = next(
            item
            for item in run["result"]["reactions"]
            if item["node_set"].startswith("FIXED")
        )
        assert math.isclose(
            support["force_n"][0], 1000 if contact else -1000, rel_tol=1e-4
        ), support
        client.call(
            "set_object_placement",
            **target,
            translation_mm={"x": 20.002, "y": 0, "z": 0},
        )
        assert client.call("inspect_fem_run", **doc, run_id=run["run_id"])["stale"]
        client.call(
            "set_object_placement",
            **target,
            translation_mm={"x": 20.001, "y": 0, "z": 0},
        )
        print(
            f"FEM {kind}: displacement {run['result']['max_displacement_mm']:.6f} mm, support reaction 1000 N."
        )
    path = str(directory / "FEM Interfaces.FCStd")
    client.call("save_document_as", **doc, path=path)
    close_document(client, doc["document_id"])
    reopened = client.call("open_document", path=path)["document_id"]
    rerun = start_fem_run(client, {"document_id": reopened}, setup["analysis_id"])
    assert math.isclose(
        rerun["result"]["max_displacement_mm"], expected, rel_tol=0.06
    ), rerun
    client.call(
        "set_object_placement",
        document_id=reopened,
        object_id=right,
        translation_mm={"x": 19.5, "y": 0, "z": 0},
    )
    overlap = client.request(
        "tools/call",
        {
            "name": "start_fem_analysis",
            "arguments": {"document_id": reopened, "analysis_id": setup["analysis_id"]},
        },
    )
    assert overlap["isError"] and "overlapping_fem_regions" in str(overlap), overlap
    client.call("discard_document", document_id=reopened)


def fem_workflow(client: Client, directory: Path) -> None:
    doc = {
        "document_id": client.call("create_document", label="FEM Cantilever")[
            "document_id"
        ]
    }
    beam = client.call("create_box", **doc, length_mm=100, width_mm=10, height_mm=10)[
        "object_id"
    ]
    setup = client.call(
        "create_fem_analysis",
        **doc,
        object_id=beam,
        material=FEM_STEEL,
        max_element_size_mm=5,
        boundaries=[
            {"kind": "fixed", "face": "Face1"},
            {
                "kind": "force",
                "face": "Face2",
                "direction_element": "Face6",
                "reversed": True,
                "force_n": 100,
            },
        ],
    )
    analysis_id = setup["analysis_id"]
    coarse = start_fem_run(client, doc, analysis_id)
    fine = start_fem_run(client, doc, analysis_id, max_element_size_mm=3)
    assert fine["mesh"]["volume_elements"] > coarse["mesh"]["volume_elements"], fine
    expected_mm = 100 * 100**3 / (3 * 210_000 * (10**4 / 12))
    for run in (coarse, fine):
        assert 0 < run["mesh"]["min_tetra_mean_ratio"] <= 1, run
        assert math.isclose(
            run["result"]["max_displacement_mm"], expected_mm, rel_tol=0.03
        ), run
        (reaction,) = run["result"]["reactions"]
        assert math.isclose(reaction["force_n"][2], 100, rel_tol=1e-5), reaction
        assert math.hypot(*reaction["force_n"][:2]) < 0.001, reaction
    assert math.isclose(
        fine["result"]["max_displacement_mm"],
        coarse["result"]["max_displacement_mm"],
        rel_tol=0.01,
    )
    run_id = fine["run_id"]
    page = client.call("read_fem_results", **doc, run_id=run_id, limit=3)
    assert page["total"] == fine["mesh"]["nodes"] and page["next_offset"] == 3, page
    assert len(page["nodes"]) == 3 and not page["stale"], page
    csv_path = directory / "Cantilever Results.csv"
    exported = client.call(
        "export_fem_results", **doc, run_id=run_id, path=str(csv_path)
    )
    assert exported["size_bytes"] == csv_path.stat().st_size and not exported["stale"]
    assert len(csv_path.read_text(encoding="utf-8").splitlines()) == page["total"] + 1
    canceled = client.call(
        "start_fem_analysis", **doc, analysis_id=analysis_id, max_element_size_mm=1
    )
    assert (
        client.call("cancel_fem_run", **doc, run_id=canceled["run_id"])["state"]
        == "canceled"
    )
    path = str(directory / "FEM Cantilever.FCStd")
    client.call("save_document_as", **doc, path=path)
    close_document(client, doc["document_id"])
    reopened = client.call("open_document", path=path)["document_id"]
    assert start_fem_run(client, {"document_id": reopened}, analysis_id)["result"]
    close_document(client, reopened)
    print(
        f"Static FEM: cantilever target {expected_mm:.6f} mm, "
        f"coarse {coarse['result']['max_displacement_mm']:.6f} mm, "
        f"fine {fine['result']['max_displacement_mm']:.6f} mm, support reaction 100 N."
    )
