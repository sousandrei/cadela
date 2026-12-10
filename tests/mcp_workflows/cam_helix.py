import math
import re
from pathlib import Path
from typing import Any

from .client import Client, close_document


def _failure(client: Client, name: str, arguments: dict[str, Any], reason: str) -> None:
    reply = client.request("tools/call", {"name": name, "arguments": arguments})
    assert reply["isError"] and reason in str(reply), reply


def cam_helical_bore_workflow(client: Client, directory: Path) -> None:
    doc = {
        "document_id": client.call("create_document", label="Helical Bore")[
            "document_id"
        ]
    }
    blank = client.call("create_box", **doc, length_mm=30, width_mm=24, height_mm=8)[
        "object_id"
    ]
    hole = client.call(
        "create_part_primitive",
        **doc,
        primitive={"kind": "cylinder", "radius_mm": 6, "height_mm": 6},
    )["object_id"]
    client.call(
        "set_object_placement",
        **doc,
        object_id=hole,
        translation_mm={"x": 15, "y": 12, "z": 2},
    )
    source = client.call(
        "boolean_shapes", **doc, base_id=blank, tool_id=hole, operation="cut"
    )["object_id"]
    faces = client.call("list_subelements", **doc, object_id=source, kind="face")[
        "subelements"
    ]
    (wall,) = [face["name"] for face in faces if not face["planar"]]
    options = {
        "origin_mm": [0, 0, 8],
        "stock_side_mm": 0,
        "stock_top_mm": 0,
        "safe_above_stock_mm": 3,
        "clearance_above_stock_mm": 5,
    }
    job = client.call("create_cam_job", **doc, object_id=source, **options)
    setup = {**doc, "job_id": job["job_id"]}
    tool = {
        "kind": "end_mill",
        "cut_length_mm": 12,
        "length_mm": 40,
        "feed_mm_min": 150,
        "plunge_mm_min": 60,
        "rapid_mm_min": 800,
        "spindle_rpm": 4000,
    }
    cutter = client.call("add_cam_tool", **setup, **tool, tool_number=1, diameter_mm=8)[
        "tool_id"
    ]
    oversized = client.call(
        "add_cam_tool", **setup, **tool, tool_number=2, diameter_mm=12
    )["tool_id"]
    settings = {
        **setup,
        "kind": "helical_bore",
        "faces": [wall],
        "tool_id": cutter,
        "start_z_mm": 0,
        "final_z_mm": -6,
        "step_down_mm": 6,
        "helix_pitch_mm": 2,
    }
    _failure(
        client,
        "set_cam_operation",
        dict(settings, tool_id=oversized),
        "invalid_cam_tool",
    )
    _failure(
        client, "set_cam_operation", dict(settings, final_z_mm=-7), "invalid_cam_depth"
    )
    _failure(client, "set_cam_operation", dict(settings, helix_pitch_mm=7), "pitch")
    operation = client.call("set_cam_operation", **settings)
    assert operation["kind"] == "helical_bore" and operation["helix_pitch_mm"] == 2, (
        operation
    )
    target = {**setup, "operation_id": operation["operation_id"]}
    client.call("generate_cam_paths", **setup)
    path = client.call("inspect_cam_path", **target, limit=100)
    assert path["next_offset"] is None, path
    # Derive the bore size from the cutter-center arcs and the measured cutter radius.
    position = {axis: 0.0 for axis in "XYZ"}
    descending = []
    for move in path["moves"]:
        coordinates = move["coordinates_mm"]
        end = {axis: coordinates.get(axis, position[axis]) for axis in "XYZ"}
        if move["code"] in ("G2", "G3") and end["Z"] < position["Z"]:
            i, j = coordinates.get("I", 0), coordinates.get("J", 0)
            assert math.isclose(2 * math.hypot(i, j) + 8, 12, abs_tol=1e-6), move
            assert math.isclose(position["X"] + i, 15, abs_tol=1e-6), move
            assert math.isclose(position["Y"] + j, 12, abs_tol=1e-6), move
            assert 0 < position["Z"] - end["Z"] <= 1 + 1e-6, move
            descending.append(end["Z"])
        position = end
    assert descending and math.isclose(min(descending), -6, abs_tol=1e-6), path

    travel = {
        "minimum_mm": [0, 0, 0],
        "maximum_mm": [40, 40, 30],
        "work_origin_machine_mm": [2, 3, 10],
    }
    report = client.call("review_cam_job", **setup, travel=travel)
    assert (
        report["review_complete"]
        and report["travel_checked"]
        and not report["findings"]
    ), report
    constrained = client.call(
        "review_cam_job", **setup, travel=dict(travel, minimum_mm=[0, 0, 5])
    )
    assert any(
        item["code"] == "cam_travel_exceeded"
        and item["operation_id"] == target["operation_id"]
        and path["moves"][item["move_index"] - 1]["code"] in ("G2", "G3")
        for item in constrained["findings"]
    ), constrained
    simulated = client.call("simulate_cam_stock", **setup, chord_error_mm=0.1)
    bore_volume = math.pi * 6**2 * 6
    assert 0.9 * bore_volume <= simulated["removed_volume_mm3"] <= bore_volume, (
        simulated
    )

    posted = directory / "Helical Bore.ngc"
    client.call(
        "postprocess_cam_job",
        **setup,
        path=str(posted),
        units="mm",
        postprocessor="linuxcnc",
    )
    program = posted.read_text(encoding="utf-8")
    assert "G17" in program and "G54" in program, program
    at_bottom = re.findall(r"(?m)^G[23] [^\r\n]*\bZ-6(?:\.0+)?\b[^\r\n]*", program)
    assert at_bottom, program
    for arc in at_bottom:
        offsets = dict(re.findall(r"([IJ])(-?\d+(?:\.\d+)?)", arc))
        assert math.isclose(
            math.hypot(*(float(value) for value in offsets.values())), 2, abs_tol=0.001
        ), arc

    fixture = client.call(
        "create_box", **doc, length_mm=0.5, width_mm=0.5, height_mm=1
    )["object_id"]
    client.call(
        "set_object_placement",
        **doc,
        object_id=fixture,
        translation_mm={"x": 15, "y": 17, "z": 9},
    )
    client.call(
        "configure_cam_setup",
        **setup,
        **options,
        work_offset="G54",
        fixture_ids=[fixture],
    )
    client.call("generate_cam_paths", **setup)
    blocked = client.call("review_cam_job", **setup)
    assert blocked["review_complete"] and blocked["fixtures_checked"], blocked
    assert any(
        item["code"] == "cam_fixture_collision"
        and item["fixture_id"] == fixture
        and path["moves"][item["move_index"] - 1]["code"] in ("G2", "G3")
        for item in blocked["findings"]
    ), blocked
    client.call("configure_cam_setup", **setup, **options, work_offset="G54")
    client.call("generate_cam_paths", **setup)
    saved = str(directory / "Helical Bore.FCStd")
    client.call("save_document_as", **doc, path=saved)
    close_document(client, doc["document_id"])
    reopened = client.call("open_document", path=saved)["document_id"]
    report = client.call(
        "review_cam_job", **dict(setup, document_id=reopened), travel=travel
    )
    assert report["review_complete"] and not report["findings"], report
    edited = client.call(
        "set_cam_operation",
        **dict(
            settings,
            document_id=reopened,
            operation_id=target["operation_id"],
            step_down_mm=3,
            helix_pitch_mm=1,
        ),
    )
    assert (
        edited["operation_id"] == target["operation_id"]
        and edited["helix_pitch_mm"] == 1
    ), edited
    client.call("generate_cam_paths", **dict(setup, document_id=reopened))
    edited_path = client.call(
        "inspect_cam_path", **dict(target, document_id=reopened), limit=100
    )
    assert edited_path["total"] > path["total"], edited_path
    client.call("discard_document", document_id=reopened)
    print(
        "CAM verified a 12 mm native helical bore at 6 mm depth, travel and fixture findings, and LinuxCNC arcs."
    )
