from pathlib import Path

from .client import Client


def milling_fixture(client: Client, label: str):
    doc = {"document_id": client.call("create_document", label=label)["document_id"]}
    blank = client.call("create_box", **doc, length_mm=40, width_mm=30, height_mm=8)[
        "object_id"
    ]
    cavity = client.call("create_box", **doc, length_mm=22, width_mm=16, height_mm=4)[
        "object_id"
    ]
    client.call(
        "set_object_placement",
        **doc,
        object_id=cavity,
        translation_mm={"x": 9, "y": 7, "z": 4},
    )
    model = client.call(
        "boolean_shapes", **doc, base_id=blank, tool_id=cavity, operation="cut"
    )["object_id"]
    job = client.call(
        "create_cam_job",
        **doc,
        object_id=model,
        origin_mm=[0, 0, 8],
        stock_side_mm=1,
        stock_top_mm=1,
        safe_above_stock_mm=3,
        clearance_above_stock_mm=5,
    )
    return doc, model, {**doc, "job_id": job["job_id"]}


def milling_tool(client: Client, setup: dict[str, str], **options) -> str:
    tool = {
        "kind": "end_mill",
        "tool_number": 1,
        "diameter_mm": 4,
        "cut_length_mm": 12,
        "length_mm": 40,
        "feed_mm_min": 150,
        "plunge_mm_min": 60,
        "rapid_mm_min": 800,
        "spindle_rpm": 4000,
    }
    tool.update(options)
    return client.call("add_cam_tool", **setup, **tool)["tool_id"]


def cam_core_milling_workflow(client: Client, directory: Path) -> None:
    doc, model, setup = milling_fixture(client, "Core milling")
    tool = milling_tool(client, setup)
    (floor,) = [
        face["name"]
        for face in client.call(
            "list_subelements", **doc, object_id=model, kind="face"
        )["subelements"]
        if face["center_mm"]["z"] == 4 and face["axis"] and face["axis"]["z"] > 0.99
    ]
    edges = [
        edge["name"]
        for edge in client.call(
            "list_subelements", **doc, object_id=model, kind="edge"
        )["subelements"]
        if edge["center_mm"]["z"] == 4 and edge["length_mm"] in (16, 22)
    ]
    assert len(edges) == 4, edges
    invalid = client.request(
        "tools/call",
        {
            "name": "set_cam_operation",
            "arguments": {
                **setup,
                "kind": "adaptive",
                "tool_id": tool,
                "faces": [floor],
                "start_z_mm": 0,
                "final_z_mm": -4,
                "step_down_mm": 1e-8,
            },
        },
    )
    assert invalid["isError"] and "depth passes" in str(invalid), invalid
    operations = [
        (
            "face",
            {
                "start_z_mm": 1,
                "final_z_mm": 0,
                "facing_pattern": "directional",
                "step_over_percent": 40,
            },
        ),
        ("adaptive", {"faces": [floor], "step_over_percent": 30}),
        ("slot", {"slot_points_mm": [[12, 15], [28, 15]]}),
        ("slot", {"faces": [floor]}),
        ("pocket_shape", {"edges": edges}),
        ("pocket", {"whole_model": True}),
        ("profile", {"edges": edges}),
        ("profile", {"whole_model": True}),
    ]
    ids = []
    for kind, options in operations:
        args = {"start_z_mm": 0, "final_z_mm": -4, "step_down_mm": 4, **options}
        operation = client.call(
            "set_cam_operation", **setup, kind=kind, tool_id=tool, **args
        )
        assert operation["kind"] == kind, operation
        ids.append(operation["operation_id"])
        for key in (
            "edges",
            "whole_model",
            "slot_points_mm",
            "step_over_percent",
            "facing_pattern",
        ):
            if key in options:
                assert operation[key] == options[key], operation
        if kind == "adaptive":
            client.call("generate_cam_paths", **setup)
            reply = client.request(
                "tools/call",
                {
                    "name": "simulate_cam_stock",
                    "arguments": {**setup, "chord_error_mm": 0.25},
                },
            )
            if reply.get("isError"):
                assert "requires Shapely 2" in str(reply), reply
            else:
                assert (
                    42 * 32 < reply["structuredContent"]["removed_volume_mm3"] < 3000
                ), reply
    client.call("generate_cam_paths", **setup)
    for (kind, options), operation_id in zip(operations, ids, strict=True):
        path = client.call("inspect_cam_path", **setup, operation_id=operation_id)
        assert path["total"] > 2 and path["bounds_mm"], path
        assert (
            abs(path["bounds_mm"]["minimum"][2] - options.get("final_z_mm", -4)) < 0.001
        ), path
        if kind == "slot" and options.get("faces"):
            for move in path["moves"]:
                if move["code"] == "G1":
                    coordinates = move["coordinates_mm"]
                    assert 11 <= coordinates.get("X", 20) <= 29, move
                    assert 9 <= coordinates.get("Y", 15) <= 21, move
    output = directory / "Core Milling.ngc"
    client.call(
        "postprocess_cam_job",
        **setup,
        postprocessor="linuxcnc",
        units="mm",
        path=str(output),
    )
    program = output.read_text(encoding="utf-8")
    assert "Z-4.000" in program and "G54" in program, program
    report = client.call(
        "review_cam_job",
        **setup,
        travel={
            "minimum_mm": [-10, -10, -8],
            "maximum_mm": [50, 40, 20],
            "work_origin_machine_mm": [0, 0, 0],
        },
    )
    assert (
        report["review_complete"]
        and report["travel_checked"]
        and not report["findings"]
    ), report
    facing = client.call(
        "set_cam_operation",
        **setup,
        kind="face",
        tool_id=tool,
        operation_id=ids[0],
        start_z_mm=1,
        final_z_mm=0,
        step_down_mm=1,
        facing_pattern="zigzag",
        step_over_percent=30,
    )
    assert facing["facing_pattern"] == "zigzag" and facing["step_over_percent"] == 30, (
        facing
    )
    client.call("discard_document", **doc)
