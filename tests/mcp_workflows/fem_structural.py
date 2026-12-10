import math
from pathlib import Path
from typing import Any

from .client import Client
from .fem import FEM_STEEL, start_fem_run


def _nodes(
    client: Client, doc: dict[str, str], run: dict[str, Any]
) -> list[dict[str, Any]]:
    offset = 0
    nodes = []
    while True:
        page = client.call(
            "read_fem_results", **doc, run_id=run["run_id"], offset=offset, limit=100
        )
        nodes.extend(page["nodes"])
        if page["next_offset"] is None:
            return nodes
        offset = page["next_offset"]


def _bounds(
    client: Client, doc: dict[str, str], obj: str, kind: str, axis: str
) -> tuple[str, str]:
    elements = client.call("list_subelements", **doc, object_id=obj, kind=kind)[
        "subelements"
    ]
    ordered = sorted(elements, key=lambda row: row["center_mm"][axis])
    return ordered[0]["name"], ordered[-1]["name"]


def fem_beam_workflow(client: Client, _directory: Path) -> None:
    doc = {
        "document_id": client.call("create_document", label="Beam and Truss")[
            "document_id"
        ]
    }
    body = client.call("create_body", **doc)["object_id"]
    line = client.call("create_sketch", **doc, body_id=body, plane="xy")["object_id"]
    client.call(
        "add_sketch_geometry",
        **doc,
        sketch_id=line,
        geometry=[
            {"kind": "line", "start": {"x": 0, "y": 0}, "end": {"x": 150, "y": 0}}
        ],
    )
    direction = client.call(
        "create_part_primitive",
        **doc,
        primitive={"kind": "plane", "length_mm": 1, "width_mm": 1},
    )["object_id"]
    base, tip = _bounds(client, doc, line, "vertex", "x")
    material = float(FEM_STEEL["youngs_modulus_mpa"])
    for rotation, inertia in ((0, 8 * 12**3 / 12), (90, 12 * 8**3 / 12)):
        analysis = client.call(
            "create_fem_analysis",
            **doc,
            object_id=line,
            material=FEM_STEEL,
            max_element_size_mm=10,
            geometry={
                "kind": "beam",
                "section": {"kind": "rectangular", "width_mm": 8, "height_mm": 12},
                "rotation_deg": rotation,
            },
            boundaries=[
                {"kind": "fixed", "element": base},
                {
                    "kind": "force",
                    "element": tip,
                    "force_n": 100,
                    "direction_object_id": direction,
                    "direction_element": "Face1",
                },
            ],
        )["analysis_id"]
        run = start_fem_run(client, doc, analysis)
        assert (
            run["mesh"]["line_elements"] > 0 and not run["mesh"]["volume_elements"]
        ), run
        actual = run["result"]["max_displacement_mm"]
        expected = 100 * 150**3 / (3 * material * inertia)
        assert math.isclose(actual, expected, rel_tol=0.035), (
            rotation,
            actual,
            expected,
        )
        assert math.isclose(
            abs(run["result"]["reactions"][0]["force_n"][2]), 100, rel_tol=1e-4
        )
        saved = client.call("save_fem_result", **doc, run_id=run["run_id"])
        assert saved["mesh"] == run["mesh"] and not saved["stale"], saved
        print(
            f"CalculiX beam at {rotation} degrees: {actual:.6f} mm vs. {expected:.6f} mm."
        )

    analysis = client.call(
        "create_fem_analysis",
        **doc,
        object_id=line,
        material=FEM_STEEL,
        max_element_size_mm=10,
        geometry={
            "kind": "beam",
            "section": {"kind": "rectangular", "width_mm": 8, "height_mm": 12},
        },
        boundaries=[
            {"kind": "fixed", "element": base},
            {"kind": "displacement", "element": tip, "y_deg": 0.1},
        ],
    )["analysis_id"]
    run = start_fem_run(client, doc, analysis)
    expected_rotation = math.radians(0.1) * 150 / 2
    assert math.isclose(
        run["result"]["max_displacement_mm"], expected_rotation, rel_tol=0.035
    ), run
    print(
        f"CalculiX beam rotation restraint: {run['result']['max_displacement_mm']:.6f} mm vs. {expected_rotation:.6f} mm."
    )

    profile_results = []
    for section, area in (
        ({"kind": "circular", "diameter_mm": 12}, math.pi * 6**2),
        ({"kind": "elliptical", "axis1_mm": 8, "axis2_mm": 12}, math.pi * 4 * 6),
        (
            {"kind": "pipe", "diameter_mm": 12, "thickness_mm": 2},
            math.pi * (6**2 - 4**2),
        ),
        (
            {"kind": "box", "width_mm": 8, "height_mm": 12, "thickness_mm": 2},
            8 * 12 - 4 * 8,
        ),
    ):
        analysis = client.call(
            "create_fem_analysis",
            **doc,
            object_id=line,
            material=FEM_STEEL,
            max_element_size_mm=15,
            geometry={"kind": "beam", "section": section},
            boundaries=[
                {"kind": "fixed", "element": base},
                {
                    "kind": "force",
                    "element": tip,
                    "force_n": 960,
                    "direction_element": "Edge1",
                },
            ],
        )["analysis_id"]
        run = start_fem_run(client, doc, analysis)
        nodes = _nodes(client, doc, run)
        first, last = (
            min(nodes, key=lambda node: abs(node["position_mm"][0] - x))
            for x in (37.5, 112.5)
        )
        span = last["position_mm"][0] - first["position_mm"][0]
        expected = 960 * span / (area * material)
        actual = abs(last["displacement_mm"][0] - first["displacement_mm"][0])
        profile_results.append((section["kind"], actual, expected))
        print(
            f"CalculiX {section['kind']} beam section: {actual:.8f} mm vs. {expected:.8f} mm."
        )
    assert all(
        math.isclose(actual, expected, rel_tol=0.035)
        for _, actual, expected in profile_results
    ), profile_results

    analysis = client.call(
        "create_fem_analysis",
        **doc,
        object_id=line,
        material=FEM_STEEL,
        max_element_size_mm=15,
        geometry={"kind": "truss", "area_mm2": 96},
        boundaries=[
            {"kind": "fixed", "element": base},
            {"kind": "displacement", "element": "Edge1", "y_mm": 0, "z_mm": 0},
            {
                "kind": "force",
                "element": tip,
                "force_n": 960,
                "direction_element": "Edge1",
            },
        ],
    )["analysis_id"]
    run = start_fem_run(client, doc, analysis)
    expected = 960 * 150 / (96 * material)
    assert math.isclose(run["result"]["max_displacement_mm"], expected, rel_tol=1e-4), (
        run
    )
    assert client.call("discard_document", **doc)["state"] == "closed"
    print(f"CalculiX truss: axial displacement matches {expected:.8f} mm.")


def fem_surface_workflow(client: Client, _directory: Path) -> None:
    doc = {
        "document_id": client.call(
            "create_document", label="Shell and Axisymmetric FEM"
        )["document_id"]
    }
    plane = client.call(
        "create_part_primitive",
        **doc,
        primitive={"kind": "plane", "length_mm": 40, "width_mm": 8},
    )["object_id"]
    left, right = _bounds(client, doc, plane, "edge", "x")
    bottom, _ = _bounds(client, doc, plane, "edge", "y")
    modulus = float(FEM_STEEL["youngs_modulus_mpa"])
    poisson = float(FEM_STEEL["poisson_ratio"])
    for model in ("shell", "plane_stress", "plane_strain"):
        restraints = (
            [
                {"kind": "displacement", "element": left, "x_mm": 0, "z_mm": 0},
                {"kind": "displacement", "element": bottom, "y_mm": 0, "z_mm": 0},
            ]
            if model == "shell"
            else [
                {"kind": "displacement", "element": left, "x_mm": 0},
                {"kind": "displacement", "element": bottom, "y_mm": 0},
            ]
        )
        analysis = client.call(
            "create_fem_analysis",
            **doc,
            object_id=plane,
            material=FEM_STEEL,
            max_element_size_mm=3,
            geometry={"kind": "surface", "model": model, "thickness_mm": 2},
            boundaries=[
                *restraints,
                {
                    "kind": "force",
                    "element": right,
                    "force_n": 320,
                    "direction_element": bottom,
                },
            ],
        )["analysis_id"]
        run = start_fem_run(client, doc, analysis)
        assert (
            run["mesh"]["surface_elements"] > 0 and not run["mesh"]["volume_elements"]
        ), run
        actual = max(
            abs(node["displacement_mm"][0]) for node in _nodes(client, doc, run)
        )
        expected = (
            20 * 40 / modulus * (1 - poisson**2 if model == "plane_strain" else 1)
        )
        assert math.isclose(actual, expected, rel_tol=0.015), (model, actual, expected)
        saved = client.call("save_fem_result", **doc, run_id=run["run_id"])
        assert saved["mesh"] == run["mesh"] and not saved["stale"], saved
        print(f"CalculiX {model}: {actual:.8f} mm vs. {expected:.8f} mm.")

    ring = client.call(
        "create_part_primitive",
        **doc,
        primitive={"kind": "plane", "length_mm": 10, "width_mm": 20},
    )["object_id"]
    client.call(
        "set_object_placement",
        **doc,
        object_id=ring,
        translation_mm={"x": 10, "y": 0, "z": 0},
    )
    inner, _ = _bounds(client, doc, ring, "edge", "x")
    bottom, _ = _bounds(client, doc, ring, "edge", "y")
    analysis = client.call(
        "create_fem_analysis",
        **doc,
        object_id=ring,
        material=FEM_STEEL,
        max_element_size_mm=1.5,
        geometry={"kind": "surface", "model": "axisymmetric", "thickness_mm": 1},
        boundaries=[
            {"kind": "displacement", "element": bottom, "y_mm": 0},
            {"kind": "pressure", "element": inner, "pressure_mpa": 10},
        ],
    )["analysis_id"]
    run = start_fem_run(client, doc, analysis)
    actual = max(node["displacement_mm"][0] for node in _nodes(client, doc, run))
    expected = (
        10
        * 10
        / (modulus * (20**2 - 10**2))
        * ((1 - poisson) * 10**2 + (1 + poisson) * 20**2)
    )
    assert math.isclose(actual, expected, rel_tol=0.025), (actual, expected)
    assert client.call("discard_document", **doc)["state"] == "closed"
    print(
        f"CalculiX axisymmetric pressure: {actual:.8f} mm radial displacement vs. {expected:.8f} mm."
    )
