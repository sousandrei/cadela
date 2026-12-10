import json
import math
import re
from pathlib import Path

from .client import Client, close_document


def clamp_cam_workflow(
    client: Client, directory: Path, doc: dict[str, str], object_id: str
) -> dict[str, str]:
    faces = client.call("list_subelements", **doc, object_id=object_id, kind="face")[
        "subelements"
    ]
    top = max(
        (face for face in faces if face["normal"] and face["normal"]["z"] > 0.99),
        key=lambda face: face["center_mm"]["z"],
    )
    pockets = [
        face
        for face in faces
        if face["normal"]
        and face["normal"]["z"] > 0.99
        and math.isclose(face["center_mm"]["z"], 9, abs_tol=0.01)
    ]
    drills = [
        face
        for face in faces
        if not face["planar"]
        and face["axis"]
        and abs(face["axis"]["z"]) > 0.99
        and math.isclose(face["center_mm"]["z"], 4.5, abs_tol=0.01)
    ]
    assert len(pockets) == len(drills) == 2, faces
    origin = [2, 3, 12]
    rotation = 10
    job = client.call(
        "create_cam_job",
        **doc,
        object_id=object_id,
        origin_mm=origin,
        rotation_deg=rotation,
        stock_side_mm=1,
        stock_top_mm=1,
        safe_above_stock_mm=3,
        clearance_above_stock_mm=5,
    )
    target = {**doc, "job_id": job["job_id"]}
    assert job["origin_mm"] == origin and job["rotation_deg"] == rotation, job
    stock = job["stock_bounds_mm"]
    assert math.isclose(stock["minimum"][2], -12) and math.isclose(
        stock["maximum"][2], 1
    ), stock
    theta = math.radians(rotation)
    assert math.isclose(
        stock["maximum"][0] - stock["minimum"][0],
        40 * math.cos(theta) + 24 * math.sin(theta) + 2,
    ), stock

    def tool(kind: str, number: int, diameter: float) -> str:
        report = client.call(
            "add_cam_tool",
            **target,
            kind=kind,
            tool_number=number,
            diameter_mm=diameter,
            cut_length_mm=15,
            length_mm=45,
            feed_mm_min=200,
            plunge_mm_min=80,
            rapid_mm_min=1000,
            spindle_rpm=4000,
        )
        assert report["feed_mm_min"] == 200 and report["plunge_mm_min"] == 80, report
        return report["tool_id"]

    mill, drill = tool("end_mill", 1, 1.5), tool("drill", 2, 4)
    operations: dict[str, str] = {}
    for kind, cutter, geometry, start, finish, step in (
        ("face", mill, [], 1, 0, 1),
        ("pocket", mill, pockets, 0, -3, 1),
        ("drill", drill, drills, 0, -12, None),
        ("profile", mill, [top], 0, -12, 2),
    ):
        settings = {"step_down_mm": step} if step is not None else {}
        op = client.call(
            "set_cam_operation",
            **target,
            tool_id=cutter,
            kind=kind,
            faces=[face["name"] for face in geometry],
            start_z_mm=start,
            final_z_mm=finish,
            **settings,
        )
        operations[kind] = op["operation_id"]
    order = [operations[kind] for kind in ("face", "drill", "pocket", "profile")]
    client.call("order_cam_operations", **target, operation_ids=order)
    current = client.call("generate_cam_paths", **target)
    assert (
        not current["stale"]
        and [op["operation_id"] for op in current["operations"]] == order
    ), current
    for operation in current["operations"]:
        preview = client.call(
            "inspect_cam_path", **target, operation_id=operation["operation_id"]
        )
        assert (
            preview["total"] > 4
            and preview["bounds_mm"]
            and not preview["operation"]["stale"]
        ), preview
        assert preview["moves"][0]["coordinates_mm"]["Z"] == 6, preview
        assert preview["bounds_mm"]["minimum"][2] <= operation["final_z_mm"] + 1e-4, (
            preview
        )
        if operation["kind"] == "drill":
            assert all(
                math.isclose(move["feed_mm_min"], 80)
                for move in preview["moves"]
                if move["code"] == "G81"
            ), preview
            holes = [
                move["coordinates_mm"]
                for move in preview["moves"]
                if move["code"] == "G81"
            ]
            expected = []
            for face in drills:
                x = face["center_mm"]["x"] - origin[0]
                y = face["center_mm"]["y"] - origin[1]
                expected.append(
                    (
                        x * math.cos(theta) + y * math.sin(theta),
                        -x * math.sin(theta) + y * math.cos(theta),
                    )
                )
            assert len(holes) == 2 and all(hole["R"] == 4 for hole in holes), holes
            for hole, (x, y) in zip(
                sorted(holes, key=lambda hole: hole["X"]), sorted(expected), strict=True
            ):
                assert math.dist((hole["X"], hole["Y"]), (x, y)) < 0.001, holes

    for units, code, name in (("mm", "G21", "Metric"), ("inch", "G20", "Imperial")):
        path = directory / f"Clamp {name}.ngc"
        program = client.call(
            "postprocess_cam_job",
            **target,
            postprocessor="linuxcnc",
            units=units,
            path=str(path),
        )
        gcode = path.read_text(encoding="utf-8")
        lines = gcode.splitlines()
        moves = [line for line in lines if not line.startswith("(")]
        assert code in moves and any("M6 T2" in line for line in moves), gcode[:1000]
        assert (
            program["size_bytes"] == path.stat().st_size
            and program["operation_count"] == 4
        )
        operation_order = [
            next(
                index
                for index, line in enumerate(lines)
                if re.fullmatch(rf"\({kind}\d*\)", line)
            )
            for kind in ("Face", "Drill", "Pocket", "Profile")
        ]
        assert operation_order == sorted(operation_order), gcode[:1000]
        if units == "mm":
            assert any(re.search(r"\bF200(?:\.0+)?\b", line) for line in moves), gcode[
                :1000
            ]
    print(
        "CAM: four clamp operations, rotated G54 setup, drill positions, safe moves, and both post units verified."
    )
    return target


def cam_setup_workflow(client: Client, directory: Path) -> None:
    doc = {
        "document_id": client.call("create_document", label="Two CAM Setups")[
            "document_id"
        ]
    }
    source = client.call("create_box", **doc, length_mm=40, width_mm=20, height_mm=10)[
        "object_id"
    ]
    for x in (10, 30):
        cylinder = client.call(
            "create_part_primitive",
            **doc,
            primitive={"kind": "cylinder", "radius_mm": 2, "height_mm": 10},
        )["object_id"]
        client.call(
            "set_object_placement",
            **doc,
            object_id=cylinder,
            translation_mm={"x": x, "y": 10, "z": 0},
        )
        source = client.call(
            "boolean_shapes", **doc, base_id=source, tool_id=cylinder, operation="cut"
        )["object_id"]
    faces = client.call("list_subelements", **doc, object_id=source, kind="face")[
        "subelements"
    ]
    holes = sorted(
        (
            face
            for face in faces
            if not face["planar"] and face["axis"] and abs(face["axis"]["z"]) > 0.99
        ),
        key=lambda face: face["center_mm"]["x"],
    )
    assert len(holes) == 2, faces
    settings = {
        "stock_side_mm": 0,
        "stock_top_mm": 1,
        "safe_above_stock_mm": 3,
        "clearance_above_stock_mm": 5,
        "max_spindle_rpm": 6000,
    }
    job = client.call(
        "create_cam_job", **doc, object_id=source, origin_mm=[0, 0, 10], **settings
    )
    first = {**doc, "job_id": job["job_id"]}
    library = client.call("list_cam_tool_assets", kind="toolbit", store="builtin")
    drill_asset = next(
        asset for asset in library["asset_ids"] if asset.casefold() == "5mm_drill"
    )
    tool = client.call(
        "add_cam_tool",
        **first,
        kind="drill",
        tool_number=2,
        diameter_mm=4,
        cut_length_mm=15,
        length_mm=40,
        feed_mm_min=150,
        plunge_mm_min=75,
        rapid_mm_min=1000,
        spindle_rpm=4000,
        tool_asset_id=drill_asset,
    )
    bit_file = directory / "Reusable Drill.fctb"
    exported_bit = client.call(
        "export_cam_tool_bit", **first, tool_id=tool["tool_id"], path=str(bit_file)
    )
    assert exported_bit["size_bytes"] == bit_file.stat().st_size
    assert json.loads(bit_file.read_text(encoding="utf-8"))["shape-type"] == "Drill"

    def drill(
        target: dict[str, str],
        tool_id: str,
        face: str,
        start: int,
        final: int,
        operation_id: str | None = None,
        **cycle: float,
    ) -> str:
        edit = {"operation_id": operation_id} if operation_id is not None else {}
        return client.call(
            "set_cam_operation",
            **target,
            kind="drill",
            faces=[face],
            tool_id=tool_id,
            start_z_mm=start,
            final_z_mm=final,
            **edit,
            **cycle,
        )["operation_id"]

    op = drill(first, tool["tool_id"], holes[0]["name"], 1, -10, peck_depth_mm=2)
    client.call("generate_cam_paths", **first)
    path_info = client.call("inspect_cam_path", **first, operation_id=op)
    assert path_info["operation"]["peck_depth_mm"] == 2, path_info
    (cycle,) = [
        move["coordinates_mm"] for move in path_info["moves"] if move["code"] == "G83"
    ]
    assert cycle["Q"] == 2 and cycle["Z"] == -10, cycle
    assert cycle["R"] >= path_info["operation"]["safe_z_mm"], cycle
    travel = {
        "minimum_mm": [0, 0, 0],
        "maximum_mm": [400, 300, 150],
        "work_origin_machine_mm": [200, 100, 50],
    }
    valid_review = client.call("review_cam_job", **first, travel=travel)
    assert valid_review["travel"] == travel, valid_review
    assert valid_review["path_current"] and valid_review["travel_checked"], valid_review
    assert valid_review["work_offset"] == "G54" and not valid_review["findings"], (
        valid_review
    )
    rejected_travel = client.call(
        "review_cam_job",
        **first,
        travel={**travel, "minimum_mm": [0, 0, 45]},
    )
    (violation,) = rejected_travel["findings"]
    drill_move = next(
        i for i, move in enumerate(path_info["moves"], 1) if move["code"] == "G83"
    )
    assert violation["code"] == "cam_travel_exceeded", violation
    assert (violation["operation_id"], violation["move_index"]) == (op, drill_move), (
        violation
    )
    prior = client.call("simulate_cam_stock", **first)
    assert math.isclose(prior["removed_volume_mm3"], math.pi * 4 * 11, rel_tol=1e-5), (
        prior
    )
    fixture = client.call("create_box", **doc, length_mm=2, width_mm=3, height_mm=2)[
        "object_id"
    ]
    client.call(
        "set_object_placement",
        **doc,
        object_id=fixture,
        translation_mm={"x": -5, "y": 0, "z": 0},
    )
    setup = client.call(
        "create_cam_job",
        **doc,
        object_id=source,
        origin_mm=[0, 20, 0],
        work_offset="G55",
        flip_z=True,
        stock_object_id=prior["stock_object_id"],
        template_job_id=first["job_id"],
        fixture_ids=[fixture],
        **settings,
    )
    second = {**doc, "job_id": setup["job_id"]}
    assert setup["work_offset"] == "G55" and setup["flip_z"], setup
    assert setup["stock_object_id"] == prior["stock_object_id"] and setup[
        "fixture_ids"
    ] == [fixture]
    (copied_tool,) = setup["tools"]
    assert (
        copied_tool["tool_id"] != tool["tool_id"] and copied_tool["tool_number"] == 2
    ), setup
    other_op = drill(second, copied_tool["tool_id"], holes[1]["name"], 0, -10)
    client.call("generate_cam_paths", **second)
    final = client.call("simulate_cam_stock", **second)
    assert math.isclose(
        final["input_volume_mm3"], prior["remaining_volume_mm3"], rel_tol=1e-8
    ), final
    assert math.isclose(final["removed_volume_mm3"], math.pi * 4 * 10, rel_tol=1e-5), (
        final
    )
    for target, operation, offset in ((first, op, "G54"), (second, other_op, "G55")):
        path = directory / f"Setup {offset}.ngc"
        result = client.call(
            "postprocess_cam_job",
            **target,
            path=str(path),
            units="mm",
            postprocessor="linuxcnc",
            operation_ids=[operation],
        )
        program = path.read_text(encoding="utf-8").splitlines()
        assert offset in program and result["operation_count"] == 1, program
        assert any("M6 T2" in line for line in program), program
        code = "G83" if offset == "G54" else "G81"
        assert any(line.startswith(code) for line in program), program
        if code == "G83":
            assert any(line.startswith(code) and "Q2" in line for line in program), (
                program
            )
    saved = str(directory / "Two setup peck drilling.FCStd")
    client.call("save_document_as", **doc, path=saved)
    close_document(client, doc["document_id"])
    doc["document_id"] = client.call("open_document", path=saved)["document_id"]
    first.update(doc)
    second.update(doc)
    reopened = client.call("inspect_cam_path", **first, operation_id=op)
    assert reopened["operation"]["peck_depth_mm"] == 2, reopened
    for before, after in zip(path_info["moves"], reopened["moves"], strict=True):
        assert (
            before["code"] == after["code"]
            and before["coordinates_mm"] == after["coordinates_mm"]
        ), reopened
        if before["feed_mm_min"] is not None:
            assert math.isclose(
                before["feed_mm_min"], after["feed_mm_min"], rel_tol=1e-6
            ), reopened
    for setup_target, work_offset in ((first, "G54"), (second, "G55")):
        report = client.call("review_cam_job", **setup_target, travel=travel)
        assert report["work_offset"] == work_offset and report["review_complete"], (
            report
        )
        assert not report["findings"], report
        assert report["fixtures_checked"] == (work_offset == "G55"), report
    client.call("generate_cam_paths", **first)
    restored_stock = client.call("simulate_cam_stock", **first)
    client.call(
        "configure_cam_setup",
        **second,
        origin_mm=[0, 20, 0],
        work_offset="G55",
        flip_z=True,
        stock_object_id=restored_stock["stock_object_id"],
        fixture_ids=[fixture],
        **settings,
    )
    client.call("generate_cam_paths", **second)
    restored_final = client.call("simulate_cam_stock", **second)
    assert math.isclose(
        restored_final["remaining_volume_mm3"], final["remaining_volume_mm3"]
    ), restored_final
    for target, operation, offset, units in (
        (first, op, "G54", "inch"),
        (second, other_op, "G55", "mm"),
    ):
        posted = directory / f"Reopened {offset}.ngc"
        client.call(
            "postprocess_cam_job",
            **target,
            path=str(posted),
            units=units,
            postprocessor="linuxcnc",
            operation_ids=[operation],
        )
        program = posted.read_text(encoding="utf-8")
        assert offset in program, program
        if units == "inch":
            peck = re.search(r"(?m)^G83\s+[^\r\n]*\bQ([0-9.]+)", program)
            assert peck and float(peck[1]) == round(2 / 25.4, 3), program
    client.call(
        "set_object_placement",
        **doc,
        object_id=fixture,
        translation_mm={"x": 1, "y": 1, "z": 1},
    )
    result = client.request(
        "tools/call", {"name": "generate_cam_paths", "arguments": second}
    )
    assert (
        result["isError"] and "cam_fixture_interference" in result["content"][0]["text"]
    ), result
    client.call(
        "set_object_placement",
        **doc,
        object_id=fixture,
        translation_mm={"x": -5, "y": 0, "z": 0},
    )
    client.call(
        "configure_cam_setup",
        **first,
        origin_mm=[0, 0, 10],
        work_offset="G54",
        **{**settings, "stock_top_mm": 2},
    )
    assert client.call("inspect_cam_job", **second)["stale"]
    report = client.call("review_cam_job", **second)
    assert not report["path_current"] and not report["review_complete"], report
    assert report["stock_source_job_id"] == first["job_id"], report
    assert any(item["code"] == "stale_cam_stock" for item in report["findings"]), report
    rejected = client.request(
        "tools/call", {"name": "generate_cam_paths", "arguments": second}
    )
    assert (
        rejected["isError"] and "preceding setup" in rejected["content"][0]["text"]
    ), rejected
    new_stock = client.call("inspect_cam_job", **first)["stock_bounds_mm"]
    assert math.isclose(new_stock["maximum"][2], 2), new_stock
    client.call("save_document_as", **doc, path=str(directory / "Two CAM Setups.FCStd"))
    close_document(client, doc["document_id"])
    print(
        "CAM verified G54 and flipped G55, reusable tooling, simulated stock carryover, and stale stock rejection."
    )
