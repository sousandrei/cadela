from pathlib import Path

from .cam_helix import _failure
from .cam_milling import milling_tool
from .client import Client, close_document


def _bowl_fixture(client: Client, *, stock_side_mm: float = 0):
    doc = {
        "document_id": client.call("create_document", label="Three axis")["document_id"]
    }
    blank = client.call("create_box", **doc, length_mm=20, width_mm=20, height_mm=8)[
        "object_id"
    ]
    sphere = client.call(
        "create_part_primitive", **doc, primitive={"kind": "sphere", "radius_mm": 6}
    )["object_id"]
    client.call(
        "set_object_placement",
        **doc,
        object_id=sphere,
        translation_mm={"x": 10, "y": 10, "z": 10},
    )
    model = client.call(
        "boolean_shapes", **doc, base_id=blank, tool_id=sphere, operation="cut"
    )["object_id"]
    setup_options = {
        "origin_mm": [0, 0, 8],
        "stock_side_mm": stock_side_mm,
        "stock_top_mm": 0.0,
        "safe_above_stock_mm": 2,
        "clearance_above_stock_mm": 3,
        "work_offset": "G54",
    }
    job = client.call("create_cam_job", **doc, object_id=model, **setup_options)
    setup = {**doc, "job_id": job["job_id"]}
    rougher = milling_tool(client, setup)
    rest_tool = milling_tool(client, setup, tool_number=3, diameter_mm=2)
    finisher = milling_tool(
        client, setup, kind="ball_end_mill", tool_number=2, diameter_mm=2
    )
    (bowl,) = [
        face["name"]
        for face in client.call(
            "list_subelements", **doc, object_id=model, kind="face"
        )["subelements"]
        if not face["planar"]
    ]
    return doc, setup, setup_options, rougher, rest_tool, finisher, bowl


def cam_three_axis_workflow(client: Client, directory: Path) -> None:
    doc, setup, setup_options, rougher, rest_tool, finisher, bowl = _bowl_fixture(
        client
    )
    stock_options = {
        "chord_error_mm": 0.5,
        "compare_model": True,
        "deviation_samples_xy_mm": [[10, 10], [10, 12], [2, 2]],
    }
    rough_stock = None
    for kind, tool, options in (
        ("rough_3d", rougher, {"radial_stock_mm": 0.3, "axial_stock_mm": 0.3}),
        (
            "pocket_3d",
            rest_tool,
            {"radial_stock_mm": 0.2, "axial_stock_mm": 0.2, "rest_machining": True},
        ),
        (
            "surface_3d",
            finisher,
            {"surface_pattern": "zigzag", "sample_interval_mm": 0.5},
        ),
        (
            "waterline",
            finisher,
            {"waterline_algorithm": "drop_cutter", "sample_interval_mm": 0.5},
        ),
    ):
        operation = client.call(
            "set_cam_operation",
            **setup,
            kind=kind,
            tool_id=tool,
            faces=[bowl] if kind in ("pocket_3d", "surface_3d") else [],
            start_z_mm=0,
            final_z_mm=-4,
            step_down_mm=1,
            step_over_percent=25 if kind == "surface_3d" else 50,
            three_axis=options,
        )
        assert operation["three_axis"].items() >= options.items(), operation
        if kind == "pocket_3d":
            client.call("generate_cam_paths", **setup)
            rough_stock = client.call("simulate_cam_stock", **setup, **stock_options)
    job = client.call("generate_cam_paths", **setup)
    for op in job["operations"]:
        assert op["command_count"] > 5, op
        path = client.call("inspect_cam_path", **setup, operation_id=op["operation_id"])
        assert path["bounds_mm"]["minimum"][2] >= -4.01, path["bounds_mm"]
    finished = client.call("simulate_cam_stock", **setup, **stock_options)
    assert rough_stock is not None, job
    assert finished["excess_volume_mm3"] < rough_stock["excess_volume_mm3"], (
        rough_stock,
        finished,
    )
    assert finished["gouge_volume_mm3"] < 1, finished
    assert finished["gouge_estimate"] == "lower_bound_at_sampling_resolution", finished
    for sample in finished["deviation_samples"]:
        assert -0.02 <= sample["deviation_mm"] <= 0.75, finished
    print(
        f"3D CAM excess stock: {rough_stock['excess_volume_mm3']:.2f} to "
        f"{finished['excess_volume_mm3']:.2f} mm³. "
        f"Maximum sampled finish deviation: "
        f"{max(sample['deviation_mm'] for sample in finished['deviation_samples']):.3f} mm."
    )
    document = directory / "Three axis.FCStd"
    client.call("save_document_as", **doc, path=str(document))
    close_document(client, doc["document_id"])
    doc = {
        "document_id": client.call("open_document", path=str(document))["document_id"]
    }
    setup.update(doc)
    job = client.call("inspect_cam_job", **setup)
    assert not job["stale"], job
    output = {
        **setup,
        "postprocessor": "linuxcnc",
        "units": "mm",
        "path": str(directory / "Three axis.ngc"),
    }
    client.call("postprocess_cam_job", **output)
    setup_options["stock_top_mm"] = 0.5
    client.call("configure_cam_setup", **setup, **setup_options)
    _failure(client, "postprocess_cam_job", output, "stale_cam_path")
    client.call("generate_cam_paths", **setup)
    output["path"] = str(directory / "Three axis revised.ngc")
    client.call("postprocess_cam_job", **output)
    assert "M6 T2" in Path(output["path"]).read_text(encoding="utf-8")
    client.call("save_document", **doc)
    close_document(client, doc["document_id"])


def cam_three_axis_strategies_workflow(client: Client, directory: Path) -> None:
    doc, setup, _, _, _, tool, bowl = _bowl_fixture(client, stock_side_mm=1)
    capabilities = client.call("inspect_capabilities")["cam_3d_finishing"]
    tested = []
    surface_id = None
    for kind, choices in (
        (
            "surface_3d",
            ("line", "zigzag", "circular", "circular_zigzag", "offset", "spiral"),
        ),
        ("waterline", ("drop_cutter", "adaptive", "experimental")),
    ):
        if kind == "surface_3d" and "surface_3d" not in capabilities:
            continue
        operation = {}
        for choice in choices:
            if kind == "waterline" and f"waterline_{choice}" not in capabilities:
                continue
            setting = (
                "surface_pattern" if kind == "surface_3d" else "waterline_algorithm"
            )
            updated = client.call(
                "set_cam_operation",
                **setup,
                **operation,
                kind=kind,
                tool_id=tool,
                faces=[bowl] if kind == "surface_3d" or choice == "adaptive" else [],
                start_z_mm=0,
                final_z_mm=-4,
                step_down_mm=1,
                step_over_percent=50,
                three_axis={setting: choice, "sample_interval_mm": 0.5},
            )
            operation = {"operation_id": updated["operation_id"]}
            client.call("generate_cam_paths", **setup)
            path = client.call("inspect_cam_path", **setup, **operation)
            assert path["operation"]["three_axis"][setting] == choice, path["operation"]
            assert any(move["code"] == "G1" for move in path["moves"]), (choice, path)
            tested.append(f"{kind}/{choice}")
        if kind == "surface_3d":
            surface_id = operation["operation_id"]
    print("3D CAM native strategies verified: " + ", ".join(tested))
    if surface_id is not None:
        boundary = client.call(
            "create_box", **doc, length_mm=12, width_mm=12, height_mm=15
        )["object_id"]
        client.call(
            "set_object_placement",
            **doc,
            object_id=boundary,
            translation_mm={"x": 4, "y": 4, "z": 0},
        )
        target = {**setup, "operation_id": surface_id}
        dressed = client.call("set_cam_dressups", **target, boundary_object_id=boundary)
        assert dressed["dressups"]["boundary_object_id"] == boundary, dressed
        path = client.call("inspect_cam_path", **target, limit=100)
        for move in path["moves"]:
            if move["code"] == "G0":
                continue
            for axis in "XY":
                coordinate = move["coordinates_mm"].get(axis)
                assert coordinate is None or 4 - 0.01 <= coordinate <= 16 + 0.01, move
    planar_id = {}
    for strategy in ("surface_scan", "waterline", "z_level_hybrid"):
        if f"planar_{strategy}" not in capabilities:
            continue
        operation = client.call(
            "set_cam_operation",
            **setup,
            **planar_id,
            kind="planar_surface",
            tool_id=tool,
            faces=[bowl] if strategy == "surface_scan" else [],
            start_z_mm=0,
            final_z_mm=-4,
            step_down_mm=1,
            step_over_percent=50,
            three_axis={"planar_strategy": strategy, "sample_interval_mm": 0.5},
        )
        planar_id = {"operation_id": operation["operation_id"]}
        client.call("generate_cam_paths", **setup)
        path = client.call("inspect_cam_path", **setup, **planar_id)
        assert path["operation"]["three_axis"]["planar_strategy"] == strategy, path
        assert any(move["code"] == "G1" for move in path["moves"]), (strategy, path)
        print(f"Unified Planar Surface verified: {strategy}")
    client.call(
        "save_document_as", **doc, path=str(directory / "Three axis strategies.FCStd")
    )
    close_document(client, doc["document_id"])
