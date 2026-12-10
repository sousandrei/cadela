from pathlib import Path
from typing import Any

from .cam_milling import milling_fixture, milling_tool
from .client import Client


def cam_finishing_workflow(client: Client, directory: Path) -> None:
    doc, model, setup = milling_fixture(client, "Specialty finishing")
    faces = client.call("list_subelements", **doc, object_id=model, kind="face")[
        "subelements"
    ]
    (floor,) = [
        face["name"]
        for face in faces
        if face["center_mm"]["z"] == 4 and face["axis"] and face["axis"]["z"] > 0.99
    ]
    edges = client.call("list_subelements", **doc, object_id=model, kind="edge")[
        "subelements"
    ]
    (edge,) = [
        item["name"] for item in edges if item["center_mm"] == {"x": 20, "y": 7, "z": 8}
    ]
    rim = [
        item["name"]
        for item in edges
        if item["center_mm"]["z"] == 8 and item["length_mm"] in (16, 22)
    ]
    assert len(rim) == 4, rim
    mill = milling_tool(client, setup)
    vbit = milling_tool(
        client,
        setup,
        kind="v_bit",
        tool_number=2,
        diameter_mm=10,
        tool_asset_id="60degree_Vbit",
    )
    chamfer = milling_tool(
        client,
        setup,
        kind="chamfer",
        tool_number=3,
        diameter_mm=12.3323,
        tool_asset_id="45degree_chamfer",
    )
    operations: list[tuple[str, str, dict[str, Any]]] = [
        (
            "engrave",
            vbit,
            {"edges": [edge], "start_z_mm": 0, "final_z_mm": -0.5, "step_down_mm": 0.5},
        ),
        ("deburr", chamfer, {"edges": rim, "chamfer_width_mm": 0.7}),
        (
            "v_carve",
            vbit,
            {"faces": [floor], "start_z_mm": -4, "final_z_mm": -6, "step_down_mm": 2},
        ),
        (
            "flute",
            mill,
            {"edges": [edge], "start_z_mm": 0, "final_z_mm": -2, "step_down_mm": 2},
        ),
        (
            "planar_surface",
            mill,
            {
                "faces": [floor],
                "start_z_mm": 0,
                "final_z_mm": -4,
                "step_down_mm": 4,
                "step_over_percent": 40,
            },
        ),
    ]
    for kind, tool, settings in operations:
        operation = client.call(
            "set_cam_operation", **setup, kind=kind, tool_id=tool, **settings
        )
        assert operation["kind"] == kind, operation
        client.call("generate_cam_paths", **setup)
        target = {**setup, "operation_id": operation["operation_id"]}
        path = client.call("inspect_cam_path", **target, limit=100)
        assert path["total"] > 3 and path["bounds_mm"], path
        bottom = path["bounds_mm"]["minimum"][2]
        if kind == "deburr":
            assert -8 <= bottom < 0 and operation["chamfer_width_mm"] == 0.7, path
            assert "start_z_mm" not in operation and "final_z_mm" not in operation, (
                operation
            )
        else:
            assert settings["final_z_mm"] - 0.001 <= bottom < settings["start_z_mm"], (
                path
            )
        post = directory / f"{kind}.ngc"
        client.call(
            "postprocess_cam_job",
            **setup,
            operation_ids=[target["operation_id"]],
            postprocessor="linuxcnc",
            units="mm",
            path=str(post),
        )
        text = post.read_text(encoding="utf-8")
        assert "G54" in text and any(
            line.startswith(("G1 ", "G2 ", "G3 ")) for line in text.splitlines()
        ), text
    report = client.call("review_cam_job", **setup)
    assert report["review_complete"] and not report["findings"], report
    client.call("discard_document", **doc)
