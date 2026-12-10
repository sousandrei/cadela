import math
from pathlib import Path

from .cam import clamp_cam_workflow
from .client import Client, close_document
from .fem import FEM_STEEL, clamp_fem_assembly, start_fem_run
from .fem_post import available


def build_clamp_jaw(client: Client) -> tuple[dict[str, str], str, str, str, str]:
    document = client.call("create_document", label="Guided Clamp Jaw")["document_id"]
    doc = {"document_id": document}
    body = client.call("create_body", **doc, label="Clamp Jaw")["object_id"]
    target = {**doc, "body_id": body}
    bottom = client.call("create_datum_plane", **target, plane="xy")["object_id"]
    top = client.call("create_datum_plane", **target, plane="xy", offset_mm=12)[
        "object_id"
    ]
    center = client.call("create_datum_plane", **target, plane="yz", offset_mm=20)[
        "object_id"
    ]
    axis = client.call(
        "create_datum_axis", **target, axis="z", offset_mm={"x": 20, "y": 12, "z": 0}
    )
    assert axis["type_id"] == "PartDesign::Line"
    jaw = client.call("create_rectangle_sketch", **target, width_mm=40, height_mm=24)[
        "object_id"
    ]
    client.call("attach_sketch", **doc, sketch_id=jaw, support={"object_id": bottom})
    client.call("set_named_parameter", **doc, alias="JawWidth", value=40, unit="mm")
    client.call(
        "bind_parameter",
        **doc,
        object_id=jaw,
        property_name="Constraints.Width",
        alias="JawWidth",
    )
    pad = client.call("pad_sketch", **target, sketch_id=jaw, thickness_mm=12)[
        "object_id"
    ]
    client.call(
        "set_profile_extent",
        **doc,
        object_id=pad,
        extent={"kind": "symmetric", "length_mm": 12},
    )
    symmetric = client.call("measure_object", **doc, object_id=pad)["bounds_mm"]
    assert math.isclose(symmetric["minimum"]["z"], -6, abs_tol=1e-6), symmetric
    client.call(
        "set_profile_extent",
        **doc,
        object_id=pad,
        extent={"kind": "up_to_face", "support": {"object_id": top}},
    )
    bounds = client.call("measure_object", **doc, object_id=pad)["bounds_mm"]
    assert math.isclose(bounds["maximum"]["z"], 12, abs_tol=1e-6), bounds
    holes = client.call("create_sketch", **target, plane="xy")["object_id"]
    client.call("attach_sketch", **doc, sketch_id=holes, support={"object_id": top})
    client.call(
        "add_sketch_geometry",
        **doc,
        sketch_id=holes,
        geometry=[{"kind": "circle", "center": {"x": 8, "y": 12}, "radius_mm": 2}],
    )
    client.call(
        "add_sketch_constraints",
        **doc,
        sketch_id=holes,
        constraints=[
            {
                "kind": "distance_x",
                "first": {"point": "origin"},
                "second": {"point": "center", "geometry_index": 0},
                "name": "HoleOffset",
                "value_mm": 8,
            }
        ],
    )
    client.call("set_named_parameter", **doc, alias="FirstHole", value=8, unit="mm")
    client.call(
        "bind_parameter",
        **doc,
        object_id=holes,
        property_name="Constraints.HoleOffset",
        alias="FirstHole",
    )
    hole = client.call(
        "create_hole",
        **target,
        sketch_id=holes,
        diameter_mm=4,
        recess={"kind": "counterbore", "diameter_mm": 8, "depth_mm": 3},
    )["object_id"]
    mirror = client.call("mirror_feature", **target, feature_id=hole, datum_id=center)[
        "object_id"
    ]
    measured = client.call("measure_object", **doc, object_id=mirror)
    removed = (40 * 24 * 12) - measured["volume_mm3"]
    assert math.isclose(
        removed, 2 * math.pi * (2**2 * 12 + (4**2 - 2**2) * 3), abs_tol=1e-5
    ), measured
    return doc, body, holes, hole, mirror


def clamp_jaw_workflow(
    client: Client,
    directory: Path,
    *,
    analyze: bool = False,
    machine: bool = False,
    analyze_assembly: bool = False,
) -> None:
    doc, body, holes, hole, mirror = build_clamp_jaw(client)
    document = doc["document_id"]
    target = {**doc, "body_id": body}
    other = client.call("create_body", **doc, label="Shared Reference")["object_id"]
    binders = []
    for kind in ("shape", "subshape"):
        binder = client.call(
            "create_shape_binder",
            **doc,
            body_id=other,
            support={"object_id": mirror},
            kind=kind,
        )
        assert client.call("inspect_shape", **doc, object_id=binder["object_id"])[
            "valid"
        ]
        binders.append(binder["object_id"])
    assert client.call("set_body_tip", **target, feature_id=hole)["tip_id"] == hole
    for binder_id in binders:
        assert client.call("inspect_shape", **doc, object_id=binder_id)["valid"]
    client.call("undo_document", **doc)
    assert client.call("inspect_body", **target)["tip_id"] == mirror
    guide = client.call("create_sketch", **doc, body_id=other, plane="xy")["object_id"]
    guide_target = {**doc, "sketch_id": guide}
    client.call(
        "add_sketch_geometry",
        **guide_target,
        geometry=[{"kind": "line", "start": {"x": 1, "y": 1}, "end": {"x": 3, "y": 2}}],
    )
    client.call(
        "move_sketch_point",
        **guide_target,
        geometry_index=0,
        point="end",
        x_mm=4,
        y_mm=3,
    )
    client.call(
        "set_sketch_element_mode",
        **guide_target,
        mode={"kind": "construction", "geometry_index": 0, "enabled": True},
    )
    fem_run = None
    if analyze:
        faces = client.call("list_subelements", **doc, object_id=mirror, kind="face")[
            "subelements"
        ]
        end_faces = [
            face for face in faces if face["normal"] and abs(face["normal"]["x"]) > 0.99
        ]
        fixed = min(end_faces, key=lambda face: face["center_mm"]["x"])
        loaded = max(end_faces, key=lambda face: face["center_mm"]["x"])
        setup = client.call(
            "create_fem_analysis",
            **doc,
            object_id=mirror,
            material=FEM_STEEL,
            max_element_size_mm=5,
            boundaries=[
                {"kind": "fixed", "face": fixed["name"]},
                {"kind": "pressure", "face": loaded["name"], "pressure_mpa": 1},
            ],
        )
        fem_run = start_fem_run(client, doc, setup["analysis_id"])
    cam_job = clamp_cam_workflow(client, directory, doc, mirror) if machine else None
    assembly_run = clamp_fem_assembly(client, doc, body) if analyze_assembly else None
    assembly_analysis = None
    client.call("set_named_parameter", **doc, alias="JawWidth", value=46, unit="mm")
    if assembly_run is not None:
        report = client.call("inspect_fem_run", **doc, run_id=assembly_run)
        assert report["stale"], report
        assembly_analysis = report["analysis_id"]
    if cam_job is not None:
        assert client.call("inspect_cam_job", **cam_job)["stale"]
        response = client.request(
            "tools/call",
            {
                "name": "postprocess_cam_job",
                "arguments": {
                    **cam_job,
                    "postprocessor": "linuxcnc",
                    "units": "mm",
                    "path": str(directory / "Stale Clamp.ngc"),
                },
            },
        )
        assert response["isError"] and not (directory / "Stale Clamp.ngc").exists(), (
            response
        )
    if fem_run is not None:
        assert client.call("inspect_fem_run", **doc, run_id=fem_run["run_id"])["stale"]
    client.call("set_named_parameter", **doc, alias="FirstHole", value=10, unit="mm")
    resized = client.call("measure_object", **doc, object_id=mirror)
    assert math.isclose(resized["bounds_mm"]["size"]["x"], 46), resized
    state = client.call("inspect_sketch", **doc, sketch_id=holes)
    assert (
        next(item for item in state["constraints"] if item["name"] == "HoleOffset")[
            "value"
        ]
        == 10
    ), state
    client.call("undo_document", **doc)
    path = str(directory / "Guided Clamp Jaw.FCStd")
    client.call("save_document_as", **doc, path=path)
    close_document(client, document)
    reopened = client.call("open_document", path=path)["document_id"]
    assert client.call("recompute_document", document_id=reopened)["failure_count"] == 0
    assert (
        client.call("inspect_body", document_id=reopened, body_id=body)["tip_id"]
        == mirror
    )
    if assembly_analysis is not None:
        target = {"document_id": reopened, "analysis_id": assembly_analysis}
        report = client.call("inspect_fem_analysis", **target)
        assert report["missing_reference_count"] == 0, report
        rerun = start_fem_run(client, {"document_id": reopened}, assembly_analysis)
        support = next(
            row
            for row in rerun["result"]["reactions"]
            if row["node_set"].startswith("FIXED")
        )
        assert math.isclose(support["force_n"][0], -100, rel_tol=1e-4), support
        print(
            "Reopened clamp transferred the 100 N load with its saved material regions."
        )
        if available(client):
            reopened = check_clamp_pipeline(client, reopened, rerun["run_id"], path)
        client.call("discard_document", document_id=reopened)
    else:
        close_document(client, reopened)


def check_clamp_pipeline(
    client: Client, document_id: str, run_id: str, path: str
) -> str:
    doc = {"document_id": document_id}
    result = client.call("save_fem_result", **doc, run_id=run_id)
    pipeline = client.call(
        "create_fem_result_pipeline",
        **doc,
        result_ids=[result["result_id"]],
        field="von_mises",
        warp_scale=10,
    )
    client.call("save_document", **doc)
    close_document(client, document_id)
    doc["document_id"] = client.call("open_document", path=path)["document_id"]
    query = client.call(
        "query_fem_result_pipeline", **doc, pipeline_id=pipeline["pipeline_id"]
    )
    restored = query["pipeline"]
    assert restored["visible"] and not restored["stale"], restored
    assert restored["displayed_field"] == "von Mises Stress", restored
    assert restored["bounds_mm"] == pipeline["bounds_mm"], restored
    assert math.isclose(
        query["maximum"]["magnitude"],
        result["result"]["max_von_mises_mpa"],
        rel_tol=1e-6,
    ), query
    support = next(
        row
        for row in query["source_summary"]["reactions"]
        if row["node_set"].startswith("FIXED")
    )
    assert math.isclose(support["force_n"][0], -100, rel_tol=1e-4), support
    return doc["document_id"]
