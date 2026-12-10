import math
from pathlib import Path

from .client import Client
from .fem import FEM_STEEL, start_fem_run
from .fem_structural import _nodes


def _vector(x: float, y: float, z: float) -> dict[str, float]:
    return {"x": x, "y": y, "z": z}


def fem_mechanical_workflow(client: Client, _directory: Path) -> None:
    doc = {
        "document_id": client.call("create_document", label="Mechanical Conditions")[
            "document_id"
        ]
    }
    box = client.call("create_box", **doc, length_mm=40, width_mm=8, height_mm=6)[
        "object_id"
    ]
    density = float(FEM_STEEL["density_kg_m3"])
    mass = 40 * 8 * 6 * 1e-9 * density
    settings = {
        **doc,
        "object_id": box,
        "material": FEM_STEEL,
        "max_element_size_mm": 4,
    }
    fixed = {"kind": "fixed", "element": "Face1"}
    for condition, expected_reaction in (
        (
            {
                "kind": "gravity",
                "acceleration_m_per_s2": 9.81,
                "direction": _vector(2, 0, 0),
            },
            -mass * 9.81,
        ),
        (
            {
                "kind": "centrifugal",
                "frequency_hz": 10,
                "axis_object_id": box,
                "axis_edge": "Edge1",
            },
            -mass * math.tau**2 * 10**2 * 0.020,
        ),
    ):
        analysis = client.call(
            "create_fem_analysis",
            **settings,
            boundaries=[fixed],
            mechanical_conditions=[condition],
        )["analysis_id"]
        run = start_fem_run(client, doc, analysis)
        actual = run["result"]["reactions"][0]["force_n"][0]
        assert math.isclose(actual, expected_reaction, rel_tol=0.02), (
            condition,
            actual,
            expected_reaction,
        )
        print(f"CalculiX {condition['kind']}: {actual:.6f} N axial support reaction.")

    for transform in (
        {
            "kind": "rectangular_transform",
            "element": "Face2",
            "rotation_deg": {"yaw": 90, "pitch": 0, "roll": 0},
        },
        {
            "kind": "cylindrical_transform",
            "element": "Face2",
            "origin_mm": _vector(0, 0, 0),
            "axis": _vector(0, 0, 1),
        },
    ):
        local_axis = "y_mm" if transform["kind"] == "rectangular_transform" else "x_mm"
        analysis = client.call(
            "create_fem_analysis",
            **settings,
            boundaries=[
                fixed,
                {"kind": "displacement", "element": "Face2", local_axis: 0.01},
            ],
            mechanical_conditions=[transform],
        )["analysis_id"]
        run = start_fem_run(client, doc, analysis)
        tip = [
            node
            for node in _nodes(client, doc, run)
            if abs(node["position_mm"][0] - 40) < 1e-7
        ]
        local = []
        for node in tip:
            dx, dy, _ = node["displacement_mm"]
            x, y, _ = node["position_mm"]
            local.append(
                -dx if local_axis == "y_mm" else (x * dx + y * dy) / math.hypot(x, y)
            )
        assert local and all(
            math.isclose(value, 0.01, rel_tol=1e-4) for value in local
        ), local
        print(
            f"CalculiX {transform['kind']}: 0.01 mm displacement in the requested local direction."
        )

    analysis = client.call(
        "create_fem_analysis",
        **settings,
        boundaries=[fixed],
        mechanical_conditions=[
            {
                "kind": "rigid_body_load",
                "element": "Face2",
                "reference_point_mm": _vector(40, 4, 3),
                "force_n": _vector(960, 0, 0),
                "moment_n_mm": _vector(0, 0, 0),
            },
            {"kind": "section_output", "element": "Face1"},
        ],
    )["analysis_id"]
    run = start_fem_run(client, doc, analysis)
    support_x = next(
        row["force_n"][0]
        for row in run["result"]["reactions"]
        if row["node_set"].startswith("FIXED")
    )
    assert math.isclose(support_x, -960, rel_tol=1e-4), run
    (section,) = run["result"]["sections"]
    assert math.isclose(section["force_n"][0], -960, rel_tol=0.04), section
    assert math.isclose(section["area_mm2"], 48, rel_tol=1e-6), section
    _, my, mz = section["moment_about_origin_n_mm"]
    assert math.isclose(my, -960 * 3, rel_tol=0.05), section
    assert math.isclose(mz, 960 * 4, rel_tol=0.05), section
    saved = client.call("save_fem_result", **doc, run_id=run["run_id"])
    assert saved["result"]["sections"] == [section], saved
    assert client.call("discard_document", **doc)["state"] == "closed"
    print(
        "CalculiX rigid-body connector transferred 960 N. Verified section area, force, and moments."
    )


def fem_cyclic_workflow(client: Client, _directory: Path) -> None:
    doc = {
        "document_id": client.call("create_document", label="Cyclic Symmetry")[
            "document_id"
        ]
    }
    profile = client.call("create_part_sketch", **doc, plane="xz")["object_id"]
    points = [(20, 0), (30, 0), (30, 8), (20, 8)]
    client.call(
        "add_sketch_geometry",
        **doc,
        sketch_id=profile,
        geometry=[
            {"kind": "line", "start": {"x": x1, "y": y1}, "end": {"x": x2, "y": y2}}
            for (x1, y1), (x2, y2) in zip(points, points[1:] + points[:1], strict=True)
        ],
    )
    sector = client.call(
        "revolve_shape",
        **doc,
        object_id=profile,
        direction=_vector(0, 0, 1),
        angle_deg=90,
    )["object_id"]
    boss = client.call("create_box", **doc, length_mm=4, width_mm=4, height_mm=5)[
        "object_id"
    ]
    client.call(
        "set_object_placement",
        **doc,
        object_id=boss,
        translation_mm=_vector(17, 17, -4),
    )
    stock = client.call(
        "boolean_shapes", **doc, operation="fuse", base_id=sector, tool_id=boss
    )["object_id"]
    faces = client.call("list_subelements", **doc, object_id=stock, kind="face")[
        "subelements"
    ]
    x_cut = min(faces, key=lambda face: face["center_mm"]["x"])["name"]
    y_cut = min(faces, key=lambda face: face["center_mm"]["y"])["name"]
    bottom = min(faces, key=lambda face: face["center_mm"]["z"])["name"]
    top = max(faces, key=lambda face: face["center_mm"]["z"])["name"]
    analysis = client.call(
        "create_fem_analysis",
        **doc,
        object_id=stock,
        material=FEM_STEEL,
        max_element_size_mm=2.5,
        boundaries=[
            {"kind": "fixed", "element": bottom},
            {"kind": "pressure", "element": top, "pressure_mpa": 1},
        ],
        mechanical_conditions=[
            {
                "kind": "cyclic_symmetry",
                "dependent_face": x_cut,
                "independent_face": y_cut,
                "origin_mm": _vector(0, 0, 0),
                "axis": _vector(0, 0, 1),
                "sectors": 4,
                "tolerance_mm": 1,
            }
        ],
    )["analysis_id"]
    run = start_fem_run(client, doc, analysis)
    reaction = run["result"]["reactions"][0]["force_n"][2]
    expected = math.pi / 4 * (30**2 - 20**2)
    assert math.isclose(reaction, expected, rel_tol=0.015), (reaction, expected)
    assert client.call("discard_document", **doc)["state"] == "closed"
    print(
        f"CalculiX four-sector cyclic symmetry: {reaction:.3f} N vs. {expected:.3f} N pressure resultant."
    )
