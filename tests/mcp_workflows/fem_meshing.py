import math
from pathlib import Path
from time import monotonic, sleep
from typing import Any

from .client import Client
from .fem_mesh_exchange import _geometry, _groups, _members


def _mesh_run(
    client: Client,
    doc: dict[str, str],
    obj: str,
    *,
    max_element_size_mm: float = 4,
    **settings: Any,
) -> dict[str, Any]:
    run = client.call(
        "start_fem_mesh",
        **doc,
        object_id=obj,
        max_element_size_mm=max_element_size_mm,
        **settings,
    )
    assert run["state"] == "running" and run["phase"] == "meshing", run
    assert run["analysis_id"] is None and run["source_id"] == obj, run
    deadline = monotonic() + 40
    while run["state"] == "running" and monotonic() < deadline:
        sleep(0.15)
        run = client.call("inspect_fem_run", **doc, run_id=run["run_id"])
    assert run["state"] == "completed" and not run["stale"], run
    assert run["phase"] == "meshing" and run["result"] is None, run
    assert run["calculix_version"] is None and run["mesh_revision"], run
    return run


def fem_meshing_workflow(client: Client, directory: Path) -> None:
    doc = {
        "document_id": client.call("create_document", label="Standalone FEM Meshes")[
            "document_id"
        ]
    }
    outer = client.call("create_box", **doc, length_mm=20, width_mm=8, height_mm=6)[
        "object_id"
    ]
    half = client.call("create_box", **doc, length_mm=10, width_mm=8, height_mm=6)[
        "object_id"
    ]
    client.call(
        "set_object_placement",
        **doc,
        object_id=half,
        translation_mm={"x": 10, "y": 0, "z": 0},
    )
    partition = client.call("boolean_fragments", **doc, object_ids=[outer, half])[
        "object_id"
    ]
    shape = client.call("inspect_shape", **doc, object_id=partition)
    assert shape["valid"] and shape["solids"] == 2, shape
    before = client.call("get_document", **doc)

    tetra = _mesh_run(client, doc, outer, element_order=2)
    assert (
        tetra["mesher"] == "gmsh"
        and tetra["element_order"] == 2
        and tetra["gmsh_version"]
    )
    assert tetra["mesh"]["min_tetra_mean_ratio"] > 0
    tetra_target = {**doc, "source": {"kind": "run", "run_id": tetra["run_id"]}}
    tetra_info = client.call("inspect_fem_mesh", **tetra_target)
    assert tetra_info["elements"]["tetrahedra"] == tetra["mesh"]["volume_elements"], (
        tetra_info
    )

    hex_run = _mesh_run(
        client,
        doc,
        partition,
        hex_divisions=3,
        groups=[
            {"name": "FirstBlock", "elements": ["Solid1"]},
            {"name": "SecondBlock", "elements": ["Solid2"]},
        ],
    )
    assert hex_run["hex_divisions"] == 3 and hex_run["element_order"] == 1
    assert (
        hex_run["mesh"]["nodes"] == 112 and hex_run["mesh"]["volume_elements"] == 54
    ), hex_run
    assert math.isclose(hex_run["mesh"]["min_hexa_scaled_jacobian"], 1, abs_tol=1e-8), (
        hex_run
    )
    target = {**doc, "source": {"kind": "run", "run_id": hex_run["run_id"]}}
    mesh = client.call("inspect_fem_mesh", **target)
    assert (
        mesh["elements"]["hexahedra"] == 54 and mesh["elements"]["tetrahedra"] == 0
    ), mesh
    bounds = {"minimum": [0, 0, 0], "maximum": [20, 8, 6]}
    assert mesh["bounds_mm"] == bounds
    groups = _groups(mesh)
    first, second = (
        _members(client, target, groups[name]) for name in ("FirstBlock", "SecondBlock")
    )
    assert len(first) == len(second) == 27
    assert (
        len(
            {node for row in first for node in row["node_ids"]}
            & {node for row in second for node in row["node_ids"]}
        )
        == 16
    )

    no_solution = client.request(
        "tools/call",
        {"name": "read_fem_results", "arguments": {**doc, "run_id": hex_run["run_id"]}},
    )
    assert (
        no_solution["isError"]
        and "fem_results_unavailable" in no_solution["content"][0]["text"]
    ), no_solution
    path = str(directory / "Structured partition.unv")
    client.call("export_fem_mesh", **target, path=path)
    imported = client.call("import_fem_mesh", **doc, path=path)["mesh"]
    assert imported["bounds_mm"] == bounds and imported["elements"]["hexahedra"] == 54
    imported_target = {
        **doc,
        "source": {"kind": "object", "mesh_id": imported["mesh_id"]},
    }
    for name, members in (("FirstBlock", first), ("SecondBlock", second)):
        assert _geometry(
            _members(client, imported_target, _groups(imported)[name])
        ) == _geometry(members)

    if client.call("inspect_capabilities")["dependency_executables"]["netgen_console"]:
        pre_netgen = client.call("get_document", **doc)
        netgen = _mesh_run(client, doc, partition, mesher="netgen")
        assert netgen["mesher"] == "netgen" and netgen["gmsh_version"] is None
        netgen_target = {**doc, "source": {"kind": "run", "run_id": netgen["run_id"]}}
        netgen_info = client.call("inspect_fem_mesh", **netgen_target)
        assert (
            netgen_info["elements"]["tetrahedra"] == netgen["mesh"]["volume_elements"]
        ), netgen_info
        assert netgen_info["bounds_mm"] == bounds
        assert client.call("get_document", **doc) == pre_netgen
        print(
            f"Native Netgen: {netgen_info['elements']['tetrahedra']} tetrahedra on the same partitioned solid."
        )
    else:
        response = client.request(
            "tools/call",
            {
                "name": "start_fem_mesh",
                "arguments": {
                    **doc,
                    "object_id": partition,
                    "mesher": "netgen",
                    "max_element_size_mm": 4,
                },
            },
        )
        assert (
            response["isError"]
            and "netgen_unavailable" in response["content"][0]["text"]
        ), response

    assert client.call("get_document", **doc)["undo_count"] == before["undo_count"] + 1
    client.call(
        "set_object_placement",
        **doc,
        object_id=partition,
        translation_mm={"x": 1, "y": 0, "z": 0},
    )
    assert client.call("inspect_fem_run", **doc, run_id=hex_run["run_id"])["stale"]
    assert client.call("discard_document", **doc)["state"] == "closed"
    print(
        "Gmsh: mesh-only tetrahedra and 54 transfinite hexahedra, 16 shared interface nodes, and UNV group round-trip verified."
    )
