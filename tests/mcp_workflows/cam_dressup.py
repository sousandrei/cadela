import math
from pathlib import Path
from typing import Any

from .client import Client, close_document


def _feeds(path: dict[str, Any]) -> list[tuple[tuple[float, ...], tuple[float, ...]]]:
    xy_z = (0.0, 0.0, 0.0)
    segments = []
    for move in path["moves"]:
        next_point = tuple(
            move["coordinates_mm"].get(axis, value)
            for axis, value in zip("XYZ", xy_z, strict=True)
        )
        if move["code"] == "G1":
            segments.append((xy_z, next_point))
        xy_z = next_point
    return segments


def cam_dressup_workflow(client: Client, directory: Path) -> None:
    doc = {
        "document_id": client.call("create_document", label="Dressed Contour")[
            "document_id"
        ]
    }
    source = client.call("create_box", **doc, length_mm=40, width_mm=20, height_mm=6)[
        "object_id"
    ]
    faces = client.call("list_subelements", **doc, object_id=source, kind="face")[
        "subelements"
    ]
    top = max(faces, key=lambda face: face["center_mm"]["z"])["name"]
    job = client.call(
        "create_cam_job",
        **doc,
        object_id=source,
        origin_mm=[0, 0, 6],
        stock_side_mm=4,
        stock_top_mm=0,
        safe_above_stock_mm=3,
        clearance_above_stock_mm=5,
    )
    setup = {**doc, "job_id": job["job_id"]}
    tool = client.call(
        "add_cam_tool",
        **setup,
        kind="end_mill",
        tool_number=1,
        diameter_mm=4,
        cut_length_mm=12,
        length_mm=40,
        feed_mm_min=150,
        plunge_mm_min=70,
        rapid_mm_min=800,
        spindle_rpm=4000,
    )
    arguments = {
        "kind": "profile",
        "tool_id": tool["tool_id"],
        "faces": [top],
        "start_z_mm": 0,
        "final_z_mm": -6,
        "step_down_mm": 3,
    }
    base = client.call("set_cam_operation", **setup, **arguments)["operation_id"]
    target = {**setup, "operation_id": base}
    client.call("generate_cam_paths", **setup)
    original = client.call("inspect_cam_path", **target, limit=100)
    assert original["next_offset"] is None, original
    stock = client.call("simulate_cam_stock", **setup)
    points = [[20, -2], [20, 22]]
    settings = {
        "ramp_angle_deg": 10,
        "lead": {"in_mm": 3, "out_mm": 2},
        "tabs": {
            "width_mm": 4,
            "height_mm": 1.5,
            "positions_xy_mm": points,
        },
    }
    client.call("set_cam_dressups", **target, lead=settings["lead"])
    entrance = client.call("inspect_cam_path", **target, limit=100)
    original_xy = {end[:2] for _, end in _feeds(original)}
    assert {end[:2] for _, end in _feeds(entrance)} - original_xy, entrance
    dressed = client.call("set_cam_dressups", **target, **settings)
    assert dressed["operation_id"] == base and dressed["dressups"] == settings, dressed
    assert client.call("inspect_cam_job", **setup)["stale"]
    client.call("generate_cam_paths", **setup)
    actual = client.call("inspect_cam_path", **target, limit=100)
    assert actual["next_offset"] is None, actual
    rejected = client.request(
        "tools/call",
        {
            "name": "set_cam_dressups",
            "arguments": {
                **target,
                **settings,
                "tabs": {
                    "width_mm": 4,
                    "height_mm": 1.5,
                    "positions_xy_mm": [[200, 200]],
                },
            },
        },
    )
    assert rejected["isError"] and "invalid_cam_tabs" in str(rejected), rejected
    retained = client.call("inspect_cam_path", **target, limit=100)
    assert retained["operation"]["dressups"] == settings, retained
    assert retained["moves"] == actual["moves"], retained
    feeds = _feeds(actual)
    assert actual["moves"] != original["moves"] and len(feeds) > len(
        _feeds(original)
    ), actual
    assert any(
        end[2] < start[2] - 0.1 and math.dist(end[:2], start[:2]) > 0.1
        for start, end in feeds
    ), actual
    for x, y in points:
        assert any(
            abs(end[0] - x) <= 3
            and abs(end[1] - y) <= 0.01
            and math.isclose(end[2], -4.5, abs_tol=0.01)
            for _, end in feeds
        ), actual
    kept = client.call("simulate_cam_stock", **setup, chord_error_mm=0.2)
    assert kept["remaining_volume_mm3"] > stock["remaining_volume_mm3"], (stock, kept)
    project = str(directory / "Dressed Contour.FCStd")
    client.call("save_document_as", **doc, path=project)
    close_document(client, doc["document_id"])
    doc["document_id"] = client.call("open_document", path=project)["document_id"]
    setup.update(doc)
    target.update(doc)
    report = client.call("inspect_cam_path", **target)
    assert report["operation"]["dressups"] == settings, report
    review = client.call("review_cam_job", **setup)
    assert (
        review["path_current"] and review["review_complete"] and not review["findings"]
    ), review
    client.call("generate_cam_paths", **setup)
    posted = directory / "Dressed Contour.ngc"
    client.call(
        "postprocess_cam_job",
        **setup,
        path=str(posted),
        units="mm",
        postprocessor="linuxcnc",
        operation_ids=[base],
    )
    assert "Z-4.500" in posted.read_text(encoding="utf-8"), posted
    fixture = client.call("create_box", **doc, length_mm=1, width_mm=1, height_mm=1)[
        "object_id"
    ]
    client.call(
        "set_object_placement",
        **doc,
        object_id=fixture,
        translation_mm={"x": 20, "y": -2, "z": 8},
    )
    setup_options = {
        "origin_mm": [0, 0, 6],
        "stock_side_mm": 4,
        "stock_top_mm": 0,
        "safe_above_stock_mm": 3,
        "clearance_above_stock_mm": 5,
        "work_offset": "G54",
    }
    client.call("configure_cam_setup", **setup, **setup_options, fixture_ids=[fixture])
    client.call("generate_cam_paths", **setup)
    before = client.call("get_document", **doc)
    collision = client.call("review_cam_job", **setup)
    assert client.call("get_document", **doc) == before
    assert collision["review_complete"] and collision["fixtures_checked"], collision
    hit = next(
        item
        for item in collision["findings"]
        if item["code"] == "cam_fixture_collision"
    )
    assert hit["fixture_id"] == fixture and hit["operation_id"] == base, hit
    assert (
        1 <= hit["move_index"] <= client.call("inspect_cam_path", **target)["total"]
    ), hit
    client.call("configure_cam_setup", **setup, **setup_options, fixture_ids=[])
    client.call("set_cam_operation", **target, **arguments)
    assert (
        client.call("inspect_cam_path", **target)["operation"]["dressups"] == settings
    )
    cleared = client.call("set_cam_dressups", **target)
    assert "dressups" not in cleared, cleared
    client.call("generate_cam_paths", **setup)
    assert len(client.call("inspect_cam_job", **setup)["operations"]) == 1
    client.call(
        "set_object_placement",
        **doc,
        object_id=source,
        translation_mm={"x": 0.25, "y": 0, "z": 0},
    )
    updated = client.call("review_cam_job", **setup)
    assert not updated["path_current"] and any(
        item["code"] == "stale_cam_geometry" and item["operation_id"] == base
        for item in updated["findings"]
    ), updated
    client.call("discard_document", **doc)
    print(
        "CAM verified ramp entry, lead-in/out, retained holding tabs, and a reopened offline program."
    )
