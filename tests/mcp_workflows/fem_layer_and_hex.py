import math
from pathlib import Path

from .client import Client
from .fem import FEM_STEEL, start_fem_run
from .fem_mesh_exchange import _groups, _members
from .fem_meshing import _mesh_run


def fem_boundary_layer_workflow(client: Client, _directory: Path) -> None:
    doc = {
        "document_id": client.call("create_document", label="Gmsh Boundary Layer")[
            "document_id"
        ]
    }
    plane = client.call(
        "create_part_primitive",
        **doc,
        primitive={"kind": "plane", "length_mm": 20, "width_mm": 8},
    )["object_id"]
    edges = client.call("list_subelements", **doc, object_id=plane, kind="edge")[
        "subelements"
    ]
    wall = min(edges, key=lambda edge: edge["center_mm"]["y"])["name"]
    run = _mesh_run(
        client,
        doc,
        plane,
        max_element_size_mm=1.5,
        groups=[{"name": "Panel", "elements": ["Face1"]}],
        boundary_layer={
            "edges": [wall],
            "layers": 3,
            "first_thickness_mm": 0.2,
            "growth_ratio": 1.5,
        },
    )
    assert run["mesh"]["volume_elements"] == 0
    assert run["mesh"]["surface_elements"] > 0
    assert 0 < run["mesh"]["min_triangle_mean_ratio"] <= 1
    target = {**doc, "source": {"kind": "run", "run_id": run["run_id"]}}
    mesh = client.call("inspect_fem_mesh", **target)
    assert mesh["elements"]["faces"] == run["mesh"]["surface_elements"]
    rows = {
        round(y, 7)
        for member in _members(client, target, _groups(mesh)["Panel"])
        for x, y, _ in member["positions_mm"]
        if 5 < x < 15 and y < 1
    }
    assert rows == {0, 0.2, 0.5, 0.95}, rows
    assert client.call("discard_document", **doc)["state"] == "closed"
    print("Gmsh boundary layer: measured row thicknesses of 0.20, 0.30, and 0.45 mm.")


def fem_hexahedral_solver_workflow(client: Client, _directory: Path) -> None:
    doc = {
        "document_id": client.call("create_document", label="CalculiX Hexahedral Bar")[
            "document_id"
        ]
    }
    bar = client.call("create_box", **doc, length_mm=40, width_mm=8, height_mm=6)[
        "object_id"
    ]
    analysis = client.call(
        "create_fem_analysis",
        **doc,
        object_id=bar,
        material=FEM_STEEL,
        max_element_size_mm=8,
        boundaries=[
            {"kind": "displacement", "face": "Face1", "x_mm": 0},
            {"kind": "displacement", "face": "Face3", "y_mm": 0},
            {"kind": "displacement", "face": "Face5", "z_mm": 0},
            {"kind": "pressure", "face": "Face2", "pressure_mpa": 20, "reversed": True},
        ],
    )["analysis_id"]
    target = {**doc, "analysis_id": analysis}
    settings = client.call(
        "configure_fem_mesh",
        **target,
        max_element_size_mm=8,
        element_order=1,
        hex_divisions=4,
    )["mesh_settings"]
    assert settings["hex_divisions"] == 4, settings
    run = start_fem_run(client, doc, analysis)
    assert run["hex_divisions"] == 4 and run["mesh"]["volume_elements"] == 64, run
    assert math.isclose(run["mesh"]["min_hexa_scaled_jacobian"], 1, abs_tol=1e-8), run
    mesh = client.call(
        "inspect_fem_mesh", **doc, source={"kind": "run", "run_id": run["run_id"]}
    )
    assert (
        mesh["elements"]["hexahedra"] == 64 and mesh["elements"]["tetrahedra"] == 0
    ), mesh
    page = client.call("read_fem_results", **doc, run_id=run["run_id"], limit=100)
    remaining = client.call(
        "read_fem_results", **doc, run_id=run["run_id"], offset=page["next_offset"]
    )
    assert remaining["next_offset"] is None, remaining.keys()
    expected = 20 * 40 / float(FEM_STEEL["youngs_modulus_mpa"])
    tip = max(node["displacement_mm"][0] for node in page["nodes"] + remaining["nodes"])
    assert math.isclose(tip, expected, rel_tol=1e-4), tip
    assert math.isclose(run["result"]["max_von_mises_mpa"], 20, rel_tol=1e-4), run
    support_x = min(row["force_n"][0] for row in run["result"]["reactions"])
    assert math.isclose(support_x, -960, rel_tol=1e-4), support_x
    saved = client.call("save_fem_result", **doc, run_id=run["run_id"])
    assert saved["mesh"] == run["mesh"] and not saved["stale"], saved
    reset = client.call("configure_fem_mesh", **target, max_element_size_mm=8)
    assert reset["mesh_settings"].get("hex_divisions") is None, reset
    assert client.call("inspect_fem_run", **doc, run_id=run["run_id"])["stale"]
    assert client.call("discard_document", **doc)["state"] == "closed"
    print(
        f"CalculiX: 64 hexahedra, {tip:.8f} mm axial displacement vs. {expected:.8f} mm analytical, 20 MPa, and {support_x:.0f} N reaction."
    )
