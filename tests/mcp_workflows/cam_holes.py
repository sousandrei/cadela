import math
import re
from itertools import pairwise
from pathlib import Path

from .cam_milling import milling_tool
from .client import Client


def cam_hole_variants_workflow(client: Client, directory: Path) -> None:
    doc = {
        "document_id": client.call("create_document", label="Hole making")[
            "document_id"
        ]
    }
    model = client.call("create_box", **doc, length_mm=40, width_mm=24, height_mm=10)[
        "object_id"
    ]
    for x, radius in ((10, 2), (30, 4)):
        cylinder = client.call(
            "create_part_primitive",
            **doc,
            primitive={"kind": "cylinder", "radius_mm": radius, "height_mm": 8},
        )["object_id"]
        client.call(
            "set_object_placement",
            **doc,
            object_id=cylinder,
            translation_mm={"x": x, "y": 12, "z": 2},
        )
        model = client.call(
            "boolean_shapes", **doc, base_id=model, tool_id=cylinder, operation="cut"
        )["object_id"]
    faces = client.call("list_subelements", **doc, object_id=model, kind="face")[
        "subelements"
    ]
    pilot, threaded = [
        face["name"]
        for face in sorted(faces, key=lambda face: face["center_mm"]["x"])
        if not face["planar"]
    ]
    job = client.call(
        "create_cam_job",
        **doc,
        object_id=model,
        origin_mm=[0, 0, 10],
        stock_side_mm=0,
        stock_top_mm=0,
        safe_above_stock_mm=3,
        clearance_above_stock_mm=5,
    )
    setup = {**doc, "job_id": job["job_id"]}
    drill = milling_tool(client, setup, kind="drill")
    tap = milling_tool(
        client,
        setup,
        kind="tap",
        tool_number=2,
        diameter_mm=9.25,
        tool_asset_id="M8x1.25_Tap",
        spindle_rpm=400,
    )
    thread_mill = milling_tool(
        client,
        setup,
        kind="thread_mill",
        tool_number=3,
        diameter_mm=5,
        tool_asset_id="5mm-thread-cutter",
    )
    inputs = [
        ("G73", "drill", drill, pilot, {"peck_depth_mm": 2, "chip_break": True}),
        ("G82", "drill", drill, pilot, {"dwell_s": 0.4}),
        ("G85", "drill", drill, pilot, {"feed_retract": True}),
        ("G84", "tapping", tap, threaded, {"dwell_s": 0.15}),
        (
            "G3",
            "thread_mill",
            thread_mill,
            threaded,
            {"thread": {"major_diameter_mm": 9.5, "pitch_mm": 1.25, "passes": 2}},
        ),
    ]
    ids = []
    for _, kind, tool_id, wall, options in inputs:
        item = client.call(
            "set_cam_operation",
            **setup,
            kind=kind,
            tool_id=tool_id,
            faces=[wall],
            start_z_mm=0,
            final_z_mm=-6,
            **options,
        )
        ids.append(item["operation_id"])
    client.call("generate_cam_paths", **setup)
    for (code, _, _, _, _), op in zip(inputs, ids, strict=True):
        path = client.call("inspect_cam_path", **setup, operation_id=op, limit=100)
        cycles = [move for move in path["moves"] if move["code"] == code]
        assert cycles, path
        if code == "G82":
            assert cycles[0]["dwell_s"] == 0.4, cycles
        if code == "G84":
            assert cycles[0]["feed_mm_min"] == 500, cycles
        if code == "G3":
            depths = [move["coordinates_mm"].get("Z") for move in cycles]
            assert any(
                a is not None
                and b is not None
                and math.isclose(abs(b - a), 1.25 / 2, abs_tol=0.001)
                for a, b in pairwise(depths)
            ), cycles
    output = directory / "Hole Variants.ngc"
    client.call(
        "postprocess_cam_job",
        **setup,
        postprocessor="linuxcnc",
        units="mm",
        path=str(output),
    )
    program = output.read_text(encoding="utf-8")
    for code, *_ in inputs:
        assert re.search(rf"(?m)^\s*{code}\b", program), (code, program)
    assert re.search(r"(?m)^\s*G84\b[^\r\n]*\bF500(?:\.0+)?\b", program), program
    report = client.call("review_cam_job", **setup)
    assert report["review_complete"] and not report["findings"], report
    client.call("discard_document", **doc)
