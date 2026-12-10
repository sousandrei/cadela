import math
from pathlib import Path
from typing import Any

from .client import Client, close_document
from .fem import FEM_STEEL, start_fem_run


def _groups(info: dict[str, Any]) -> dict[str, Any]:
    return {group["name"]: group for group in info["groups"]}


def _members(
    client: Client, target: dict[str, Any], group: dict[str, Any]
) -> list[dict[str, Any]]:
    offset = 0
    rows = []
    while True:
        page = client.call(
            "read_fem_mesh_group",
            **target,
            group_id=group["group_id"],
            offset=offset,
            limit=3,
        )
        rows.extend(page["members"])
        if page["next_offset"] is None:
            break
        assert page["next_offset"] > offset, page
        offset = page["next_offset"]
    assert len(rows) == group["entity_count"], group
    return rows


def _geometry(rows: list[dict[str, Any]]) -> list[tuple[tuple[float, ...], ...]]:
    return sorted(
        tuple(
            sorted(
                tuple(round(coordinate, 8) for coordinate in point)
                for point in row["positions_mm"]
            )
        )
        for row in rows
    )


def fem_mesh_exchange_workflow(client: Client, directory: Path) -> None:
    doc = {
        "document_id": client.call("create_document", label="FEM UNV Exchange")[
            "document_id"
        ]
    }
    box = client.call("create_box", **doc, length_mm=20, width_mm=10, height_mm=8)[
        "object_id"
    ]
    analysis = client.call(
        "create_fem_analysis",
        **doc,
        object_id=box,
        material=FEM_STEEL,
        max_element_size_mm=5,
        boundaries=[
            {"kind": "fixed", "face": "Face1"},
            {"kind": "pressure", "face": "Face2", "pressure_mpa": 1},
        ],
    )["analysis_id"]
    configured = client.call("inspect_fem_analysis", **doc, analysis_id=analysis)
    assert configured["source_id"] == box
    for name, element in (
        ("DatumNode", "Vertex1"),
        ("SupportEdge", "Edge1"),
        ("LoadedFace", "Face2"),
        ("StockVolume", "Solid1"),
    ):
        group = client.call(
            "set_fem_mesh_group",
            **doc,
            analysis_id=analysis,
            name=name,
            elements=[element],
        )
        assert group["source_id"] == box and group["elements"] == [element], group
        if name == "LoadedFace":
            edited = client.call(
                "set_fem_mesh_group",
                **doc,
                analysis_id=analysis,
                name=name,
                elements=[element, "Face6"],
                group_id=group["group_id"],
            )
            assert edited["group_id"] == group["group_id"]
            assert edited["elements"] == [element, "Face6"]
    run = start_fem_run(client, doc, analysis)
    assert math.isclose(
        abs(run["result"]["reactions"][0]["force_n"][0]), 80, rel_tol=1e-4
    )
    source = {"kind": "run", "run_id": run["run_id"]}
    run_target = {**doc, "source": source}
    original = client.call("inspect_fem_mesh", **run_target)
    assert original["bounds_mm"] == {"minimum": [0, 0, 0], "maximum": [20, 10, 8]}
    assert original["elements"]["tetrahedra"] == run["mesh"]["volume_elements"], (
        original
    )
    original_groups = _groups(original)
    expected_kinds = {
        "DatumNode": "node",
        "SupportEdge": "edge",
        "LoadedFace": "face",
        "StockVolume": "volume",
    }
    expected_geometry = {}
    for name, kind in expected_kinds.items():
        group = original_groups[name]
        assert group["kind"] == kind and group["entity_count"] > 0, group
        expected_geometry[name] = _geometry(_members(client, run_target, group))

    path = directory / "Grouped specimen.unv"
    exported = client.call("export_fem_mesh", **run_target, path=str(path))
    assert exported["size_bytes"] == path.stat().st_size
    imported = client.call("import_fem_mesh", **doc, path=str(path))["mesh"]
    assert (
        imported["nodes"] == original["nodes"]
        and imported["elements"] == original["elements"]
    ), imported
    assert imported["bounds_mm"] == original["bounds_mm"]
    mesh_id = imported["mesh_id"]
    target = {**doc, "source": {"kind": "object", "mesh_id": mesh_id}}
    groups = _groups(imported)
    for name, kind in expected_kinds.items():
        group = groups[name]
        assert group["kind"] == kind
        assert _geometry(_members(client, target, group)) == expected_geometry[name]

    datum = _members(client, target, groups["DatumNode"])[0]
    stock = _members(client, target, groups["StockVolume"])[0]
    original_mesh_id = mesh_id
    for name, kind, member in (
        ("PointSet", "node", datum),
        ("CellSet", "volume", stock),
    ):
        derived = client.call(
            "add_fem_mesh_set",
            **doc,
            mesh_id=mesh_id,
            name=name,
            kind=kind,
            entity_ids=[member["entity_id"]],
        )
        assert derived["group"]["entity_count"] == 1
        mesh_id = derived["mesh_id"]
        target["source"]["mesh_id"] = mesh_id
        expected_geometry[name] = _geometry([member])
    assert "PointSet" not in _groups(
        client.call(
            "inspect_fem_mesh",
            **doc,
            source={"kind": "object", "mesh_id": original_mesh_id},
        )
    )
    client.call("undo_document", **doc)
    absent = client.request(
        "tools/call", {"name": "inspect_fem_mesh", "arguments": target}
    )
    assert absent["isError"] and "object_not_found" in absent["content"][0]["text"], (
        absent
    )
    client.call("redo_document", **doc)
    assert "CellSet" in _groups(client.call("inspect_fem_mesh", **target))
    before = client.call("get_document", **doc)
    rejected = client.request(
        "tools/call",
        {
            "name": "add_fem_mesh_set",
            "arguments": {
                **doc,
                "mesh_id": mesh_id,
                "name": "UnknownCell",
                "kind": "volume",
                "entity_ids": [2_000_000_000],
            },
        },
    )
    assert (
        rejected["isError"]
        and "mesh_entity_not_found" in rejected["content"][0]["text"]
    ), rejected
    assert client.call("get_document", **doc) == before

    updated = directory / "Explicit specimen sets.unv"
    client.call("export_fem_mesh", **target, path=str(updated))
    second = client.call("import_fem_mesh", **doc, path=str(updated))["mesh"]
    target["source"]["mesh_id"] = second["mesh_id"]
    for name, geometry in expected_geometry.items():
        assert _geometry(_members(client, target, _groups(second)[name])) == geometry
    saved = str(directory / "FEM UNV Exchange.FCStd")
    client.call("save_document_as", **doc, path=saved)
    close_document(client, doc["document_id"])
    reopened = client.call("open_document", path=saved)["document_id"]
    target["document_id"] = reopened
    restored = client.call("inspect_fem_mesh", **target)
    assert restored["bounds_mm"] == original["bounds_mm"], restored
    for name, geometry in expected_geometry.items():
        assert _geometry(_members(client, target, _groups(restored)[name])) == geometry
    close_document(client, reopened)
    print(
        "FEM UNV verified 20 x 10 x 8 mm bounds and node, edge, face, and volume membership after exchange and reopen."
    )
