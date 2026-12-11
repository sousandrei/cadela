import re
from pathlib import Path

from .cam_helix import _failure
from .cam_milling import milling_fixture, milling_tool
from .client import Client, close_document


def cam_custom_motion_workflow(client: Client, directory: Path) -> None:
    doc, _, setup = milling_fixture(client, "Custom CAM motion")
    tool = milling_tool(client, setup)
    face = client.call(
        "set_cam_operation",
        **setup,
        kind="face",
        tool_id=tool,
        start_z_mm=1,
        final_z_mm=0,
        step_down_mm=1,
    )
    target = {
        **setup,
        "kind": "custom_motion",
        "tool_id": tool,
        "start_z_mm": 1,
        "final_z_mm": -1,
    }
    block = "G0 Z6\nG0 X10 Y10\nG1 Z-1 F60\nG1 X20 Y10 F120\nG0 Z6"
    operation = client.call("set_cam_operation", **target, motion_nc=block)
    for bad, expected in (
        (block.replace("G0 X10", "G91 X10"), "custom motion line 2"),
        (block.replace("X20 Y10", "X20 X10"), "custom motion line 4"),
        (block.replace("G1 X20 Y10 F120", "G0 X20 Y10"), "lateral rapid"),
        (block.replace("Z-1", "Z-2"), "invalid custom move"),
    ):
        try:
            client.call(
                "set_cam_operation",
                **target,
                motion_nc=bad,
                operation_id=operation["operation_id"],
            )
        except RuntimeError as error:
            assert expected in str(error), error
        else:
            raise AssertionError(f"Accepted invalid custom motion: {bad}")
    model_path = directory / "Custom motion.FCStd"
    client.call("save_document_as", **doc, path=str(model_path))
    close_document(client, doc["document_id"])
    doc = {
        "document_id": client.call("open_document", path=str(model_path))["document_id"]
    }
    setup.update(doc)
    target.update(doc)
    job = client.call("generate_cam_paths", **setup)
    assert [entry["operation_id"] for entry in job["operations"]] == [
        face["operation_id"],
        operation["operation_id"],
    ], job
    path = client.call(
        "inspect_cam_path", **setup, operation_id=operation["operation_id"]
    )
    assert [move["code"] for move in path["moves"]] == ["G0", "G0", "G1", "G1", "G0"], (
        path
    )
    assert [move["feed_mm_min"] for move in path["moves"][2:4]] == [60, 120], path
    program = _post(client, setup, directory / "Custom motion.ngc")
    assert re.search(r"G21\b", program) and re.search(r"G90\b", program), program
    assert re.search(
        r"M6 T1[\s\S]*Z0\.000 F60\.00[\s\S]*Z-1\.000 F60\.00[\s\S]*X20\.000[ \w.]*F120\.00",
        program,
    ), program
    client.call(
        "set_cam_operation",
        **target,
        operation_id=operation["operation_id"],
        motion_nc=block.replace("F60", "F0.01"),
    )
    client.call("generate_cam_paths", **setup)
    assert "F0.010" in _post(client, setup, directory / "Low feed metric.ngc")
    rejected = directory / "Low feed inch.ngc"
    _failure(
        client,
        "postprocess_cam_job",
        {**setup, "path": str(rejected), "units": "inch", "postprocessor": "linuxcnc"},
        "cam_post_zero_feed",
    )
    assert not rejected.exists()
    client.call("save_document", **doc)
    close_document(client, doc["document_id"])


def cam_drag_knife_workflow(client: Client, directory: Path) -> None:
    doc, _, setup = milling_fixture(client, "Drag knife")
    mill = milling_tool(client, setup)
    knife = milling_tool(client, setup, kind="drag_knife", tool_number=2, spindle_rpm=0)
    face = client.call(
        "set_cam_operation",
        **setup,
        kind="face",
        tool_id=mill,
        start_z_mm=1,
        final_z_mm=0,
        step_down_mm=1,
    )
    profile = client.call(
        "set_cam_operation",
        **setup,
        kind="knife_profile",
        tool_id=knife,
        whole_model=True,
        start_z_mm=0,
        final_z_mm=-1,
        step_down_mm=1,
    )
    target = {**setup, "operation_id": profile["operation_id"]}
    settings = {"blade_offset_mm": 0.6, "pivot_lift_mm": 0.25, "corner_angle_deg": 30}
    layer = client.call("set_cam_dressups", **target, drag_knife=settings)
    assert layer["dressups"]["drag_knife"] == settings, layer
    client.call("generate_cam_paths", **setup)
    path = client.call("inspect_cam_path", **target, limit=100)
    assert any(move["code"] in ("G2", "G3") for move in path["moves"]), path
    knife_only = _post(
        client, setup, directory / "Knife only.ngc", [profile["operation_id"]]
    )
    assert "Z1.250" in knife_only, knife_only
    assert re.search(r"(?m)^M0?5\b", knife_only.split("M6 T2", 1)[0]), knife_only
    assert not re.search(r"(?m)^M0?[34]\b", knife_only), knife_only
    model_path = directory / "Drag knife.FCStd"
    client.call("save_document_as", **doc, path=str(model_path))
    close_document(client, doc["document_id"])
    doc = {
        "document_id": client.call("open_document", path=str(model_path))["document_id"]
    }
    setup.update(doc)
    client.call("generate_cam_paths", **setup)
    program = _post(
        client,
        setup,
        directory / "Mixed knife.ngc",
        [face["operation_id"], profile["operation_id"]],
    )
    milling, change, cutting = program.partition("M6 T2")
    assert change and re.search(r"(?m)^M0?[34]\b", milling), program
    assert re.search(r"(?m)^M0?5\b", milling[milling.index("M6 T1") :]), program
    assert not re.search(r"(?m)^M0?[34]\b", cutting), program
    assert "Z1.250" in cutting and re.search(r"(?m)^G0?[23]\b", cutting), program
    client.call("save_document", **doc)
    close_document(client, doc["document_id"])


def _post(
    client: Client,
    setup: dict[str, str],
    path: Path,
    operation_ids: list[str] | None = None,
) -> str:
    options = {} if operation_ids is None else {"operation_ids": operation_ids}
    client.call(
        "postprocess_cam_job",
        **setup,
        **options,
        path=str(path),
        units="mm",
        postprocessor="linuxcnc",
    )
    return path.read_text(encoding="utf-8")
