from pathlib import Path

from .cam_milling import milling_fixture, milling_tool
from .client import Client, close_document


def cam_path_utilities_workflow(client: Client, directory: Path) -> None:
    doc, model, setup = milling_fixture(client, "Path utilities")
    tool = milling_tool(client, setup)
    faces = client.call("list_subelements", **doc, object_id=model, kind="face")[
        "subelements"
    ]
    (floor,) = [
        face["name"]
        for face in faces
        if face["center_mm"]["z"] == 4 and face["axis"] and face["axis"]["z"] > 0.99
    ]
    operation = client.call(
        "set_cam_operation",
        **setup,
        kind="profile",
        profile_side="inside",
        tool_id=tool,
        faces=[floor],
        start_z_mm=0,
        final_z_mm=-4,
        step_down_mm=4,
    )
    target = {**setup, "operation_id": operation["operation_id"]}
    client.call("generate_cam_paths", **setup)
    plain = client.call("inspect_cam_path", **target, limit=100)
    bones = {"style": "dogbone"}
    client.call("set_cam_dressups", **target, dogbone=bones)
    bone_path = client.call("inspect_cam_path", **target, limit=100)
    assert bone_path["total"] > plain["total"], bone_path
    pattern = {"count": 2, "step_xy_mm": [45, 0]}
    configured = client.call("set_cam_dressups", **target, dogbone=bones, array=pattern)
    assert (
        configured["operation_id"] == target["operation_id"]
        and configured["dressups"]["array"] == pattern
    ), configured
    client.call("generate_cam_paths", **setup)
    path = client.call("inspect_cam_path", **target, limit=100)
    assert path["next_offset"] is None and path["total"] == 2 * bone_path["total"], path
    half = bone_path["total"]
    for a, b in zip(path["moves"][:half], path["moves"][half:], strict=True):
        assert a["code"] == b["code"], (a, b)
        if "X" in a["coordinates_mm"]:
            assert (
                abs((b["coordinates_mm"]["X"] - a["coordinates_mm"]["X"]) - 45) < 1e-6
            ), (a, b)
    export = directory / "Dogbone array.ngc"
    client.call(
        "postprocess_cam_job",
        **setup,
        path=str(export),
        units="mm",
        postprocessor="linuxcnc",
    )
    assert "Z-4.000" in export.read_text(encoding="utf-8")
    file = str(directory / "Dogbone array.FCStd")
    client.call("save_document_as", **doc, path=file)
    close_document(client, doc["document_id"])
    reopened = client.call("open_document", path=file)["document_id"]
    current = client.call(
        "inspect_cam_path", **dict(target, document_id=reopened), limit=100
    )
    assert not current["operation"]["stale"], current
    for saved, original in zip(current["moves"], path["moves"], strict=True):
        assert saved["code"] == original["code"], (saved, original)
        assert saved["coordinates_mm"].keys() == original["coordinates_mm"].keys()
        assert all(
            abs(value - saved["coordinates_mm"][axis]) <= 2e-6
            for axis, value in original["coordinates_mm"].items()
        ), (saved, original)
    doc = {"document_id": reopened}
    setup.update(doc)
    target.update(doc)
    mirror = {"axis": "x", "center_mm": 30.0, "keep_original": False}
    client.call("set_cam_dressups", **target, mirror=mirror)
    mirrored = client.call("inspect_cam_path", **target, limit=100)
    assert mirrored["operation"]["dressups"]["mirror"] == mirror, mirrored
    assert any(
        abs(move["coordinates_mm"].get("X", 0) - 49) < 1e-6
        for move in mirrored["moves"]
    ), mirrored
    client.call("set_cam_dressups", **target, plunge_step_mm=3)
    plunges = client.call("inspect_cam_path", **target, limit=100)
    assert (
        sum(
            move["code"] == "G1" and move["coordinates_mm"].get("Z", 0) < -3.99
            for move in plunges["moves"]
        )
        > 4
    ), plunges

    limit = client.call("create_box", **doc, length_mm=20, width_mm=30, height_mm=12)[
        "object_id"
    ]
    client.call("set_cam_dressups", **target, boundary_object_id=limit)
    client.call("generate_cam_paths", **setup)
    bounded = client.call("inspect_cam_path", **target, limit=100)
    assert bounded["operation"]["dressups"]["boundary_object_id"] == limit, bounded
    assert abs(bounded["bounds_mm"]["minimum"][2] + 4) < 1e-5, bounded
    assert (
        max(
            move["coordinates_mm"].get("X", 0)
            for move in bounded["moves"]
            if move["code"] == "G1"
        )
        <= 20.001
    ), bounded
    client.call(
        "set_object_placement",
        **doc,
        object_id=limit,
        translation_mm={"x": 1, "y": 0, "z": 0},
    )
    assert client.call("inspect_cam_path", **target)["operation"]["stale"]
    copied = client.call("copy_cam_operation", **target)
    assert copied["operation_id"] != target["operation_id"] and copied["faces"] == [
        floor
    ], copied
    client.call("generate_cam_paths", **setup)
    operations = client.call("inspect_cam_job", **setup)["operations"]
    assert [item["operation_id"] for item in operations] == [
        target["operation_id"],
        copied["operation_id"],
    ], operations
    program_path = directory / "Copy with supplemental commands.ngc"
    client.call(
        "postprocess_cam_job",
        **setup,
        path=str(program_path),
        units="mm",
        postprocessor="linuxcnc",
        program_comment="Inspect profile after milling",
        pause_after="optional",
        tail_nc="G4 P2.5\nM9",
    )
    program = program_path.read_text(encoding="utf-8")
    assert (
        "(Cadela: Inspect profile after milling)" in program
        and "\nG4 P2.5\nM9\nM1\nM2" in program
    ), program
    nc = client.call("inspect_cam_nc", program=program)
    assert "M1" in nc["codes"] and "G1" in nc["codes"], nc
    invalid_path = directory / "Rejected tail.ngc"
    rejected = client.request(
        "tools/call",
        {
            "name": "postprocess_cam_job",
            "arguments": {
                **setup,
                "path": str(invalid_path),
                "units": "mm",
                "postprocessor": "linuxcnc",
                "tail_nc": "G0 X20",
            },
        },
    )
    assert (
        rejected["isError"]
        and "non-motion" in str(rejected)
        and not invalid_path.exists()
    ), rejected
    from_shape = client.call(
        "set_cam_operation",
        **setup,
        kind="from_shape",
        tool_id=tool,
        faces=[floor],
        start_z_mm=0,
        final_z_mm=-4,
        step_down_mm=4,
    )
    client.call("generate_cam_paths", **setup)
    traced = client.call(
        "inspect_cam_path", **setup, operation_id=from_shape["operation_id"], limit=100
    )
    assert abs(traced["bounds_mm"]["minimum"][2] + 4) < 1e-5, traced
    assert any(
        move["coordinates_mm"].get("X") == 9
        for move in traced["moves"]
        if move["code"] == "G1"
    ), traced
    client.call("discard_document", **doc)


def cam_probing_workflow(client: Client, directory: Path) -> None:
    doc, model, setup = milling_fixture(client, "Probe and correct")
    tool = milling_tool(client, setup)
    probe_tool = milling_tool(
        client,
        setup,
        kind="probe",
        diameter_mm=6,
        length_mm=50,
        tool_number=2,
        tool_asset_id="probe",
        spindle_rpm=0,
    )
    grid = {"columns": 3, "rows": 3, "log_name": "stock_probe.txt"}
    probe = client.call(
        "set_cam_operation",
        **setup,
        kind="probe",
        tool_id=probe_tool,
        start_z_mm=1,
        final_z_mm=-1,
        probe_grid=grid,
    )
    assert probe["probe_grid"] == grid, probe
    faces = client.call("list_subelements", **doc, object_id=model, kind="face")[
        "subelements"
    ]
    (floor,) = [
        face["name"]
        for face in faces
        if face["center_mm"]["z"] == 4 and face["axis"] and face["axis"]["z"] > 0.99
    ]
    profile = client.call(
        "set_cam_operation",
        **setup,
        kind="profile",
        profile_side="inside",
        tool_id=tool,
        faces=[floor],
        start_z_mm=0,
        final_z_mm=-4,
        step_down_mm=4,
    )
    target = {**setup, "operation_id": profile["operation_id"]}
    client.call("generate_cam_paths", **setup)
    probe_path = client.call(
        "inspect_cam_path", **setup, operation_id=probe["operation_id"], limit=100
    )
    assert sum(move["code"] == "G38.2" for move in probe_path["moves"]) == 9, probe_path

    grid_map = {"x_mm": [0, 40], "y_mm": [0, 30], "offsets_mm": [0.25] * 4}
    corrected = client.call("set_cam_dressups", **target, probe_map=grid_map)
    assert corrected["dressups"]["probe_map_size"] == [2, 2], corrected
    client.call("generate_cam_paths", **setup)
    corrected_path = client.call("inspect_cam_path", **target, limit=100)
    assert abs(corrected_path["bounds_mm"]["minimum"][2] + 3.75) < 1e-4, corrected_path
    posted = directory / "Probe and Correct.ngc"
    client.call(
        "postprocess_cam_job",
        **setup,
        path=str(posted),
        units="mm",
        postprocessor="linuxcnc",
    )
    program = posted.read_text(encoding="utf-8")
    assert (
        program.count("G38.2") == 9
        and "stock_probe.txt" in program
        and "Z-3.750" in program
    ), program
    before_probe, _, after_first_contact = program.partition("G38.2")
    assert "M6 T2" in before_probe and "M6 T1" in after_first_contact, program
    assert not any(
        line.startswith(("M3 ", "M4 ")) for line in before_probe.splitlines()
    ), program

    project = str(directory / "Probe and Correct.FCStd")
    client.call("save_document_as", **doc, path=project)
    close_document(client, doc["document_id"])
    reopened = client.call("open_document", path=project)["document_id"]
    path = client.call("inspect_cam_path", **dict(target, document_id=reopened))
    assert path["operation"]["dressups"]["probe_map_size"] == [2, 2], path
    client.call("generate_cam_paths", **dict(setup, document_id=reopened))
    client.call("discard_document", document_id=reopened)
