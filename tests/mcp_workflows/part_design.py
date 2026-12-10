import math
from pathlib import Path

from .client import Client, close_document


def part_design_workflow(client: Client, directory: Path) -> None:
    document = client.call("create_document", label="Mounting Plate")["document_id"]
    body = client.call("create_body", document_id=document)["object_id"]
    args = {"document_id": document, "body_id": body}
    profile = client.call("create_rectangle_sketch", **args, width_mm=60, height_mm=30)
    pad = client.call(
        "pad_sketch", **args, sketch_id=profile["object_id"], thickness_mm=8
    )
    faces = client.call(
        "list_subelements",
        document_id=document,
        object_id=pad["object_id"],
        kind="face",
    )
    top = next(
        face
        for face in faces["subelements"]
        if face["planar"] and face["normal"]["z"] > 0.99
    )
    hole = client.call(
        "create_sketch",
        **args,
        support={"object_id": pad["object_id"], "face": top["name"]},
    )
    placement = client.call(
        "inspect_object",
        document_id=document,
        object_id=hole["object_id"],
        property_names=[],
    )["placement"]
    offset, yaw = (
        placement["translation_mm"],
        math.radians(placement["rotation_deg"]["yaw"]),
    )
    x, y = 12 - offset["x"], 15 - offset["y"]
    center = {
        "x": x * math.cos(yaw) + y * math.sin(yaw),
        "y": -x * math.sin(yaw) + y * math.cos(yaw),
    }
    client.call(
        "add_sketch_geometry",
        document_id=document,
        sketch_id=hole["object_id"],
        geometry=[{"kind": "circle", "center": center, "radius_mm": 2}],
    )
    pocket = client.call(
        "pocket_sketch", **args, sketch_id=hole["object_id"], depth_mm=3
    )
    assert pocket["depth_mm"] == 3, pocket

    def volume(object_id: str) -> float:
        return client.call("measure_object", document_id=document, object_id=object_id)[
            "volume_mm3"
        ]

    full_volume, hole_volume = 60 * 30 * 8, math.pi * 4 * 3
    assert math.isclose(
        volume(pocket["object_id"]), full_volume - hole_volume, abs_tol=1e-5
    ), pocket
    pattern = client.call(
        "linear_pattern",
        **args,
        feature_id=pocket["object_id"],
        axis="x",
        spacing_mm=16,
        occurrences=3,
    )
    pattern_id = pattern["object_id"]
    assert math.isclose(
        volume(pattern_id), full_volume - 3 * hole_volume, abs_tol=1e-5
    ), pattern

    def hole_centers() -> list[float]:
        faces = client.call(
            "list_subelements", document_id=document, object_id=pattern_id, kind="face"
        )["subelements"]
        return sorted(
            round(face["center_mm"]["x"], 6) for face in faces if not face["planar"]
        )

    assert hole_centers() == [12, 28, 44]
    client.call(
        "set_property",
        document_id=document,
        object_id=pattern_id,
        property_name=pattern["spacing_property"],
        value=18 if pattern["spacing_property"] == "Offset" else 36,
    )
    recomputed = client.call("recompute_document", document_id=document)
    assert recomputed["failure_count"] == 0 and not recomputed["error"], recomputed
    assert hole_centers() == [12, 30, 48]

    def corner_edge(object_id: str, x: float, y: float) -> str:
        edges = client.call(
            "list_subelements", document_id=document, object_id=object_id, kind="edge"
        )["subelements"]
        return next(
            edge["name"]
            for edge in edges
            if abs(edge["center_mm"]["x"] - x) < 1e-6
            and abs(edge["center_mm"]["y"] - y) < 1e-6
            and math.isclose(edge["length_mm"], 8)
        )

    chamfer = client.call(
        "chamfer_edges",
        **args,
        base_id=pattern_id,
        edges=[corner_edge(pattern_id, 0, 0)],
        size_mm=1,
    )
    chamfer_id = chamfer["object_id"]
    assert volume(chamfer_id) < volume(pattern_id)
    fillet = client.call(
        "fillet_edges",
        **args,
        base_id=chamfer_id,
        edges=[corner_edge(chamfer_id, 60, 30)],
        radius_mm=0.8,
    )
    assert volume(fillet["object_id"]) < volume(chamfer_id)
    history = client.call("inspect_body", **args)
    assert history["tip_id"] == fillet["object_id"], history
    assert [feature["object_id"] for feature in history["features"]] == [
        item["object_id"]
        for item in (profile, pad, hole, pocket, pattern, chamfer, fillet)
    ], history
    client.call(
        "save_document_as",
        document_id=document,
        path=str(directory / "Mounting Plate.FCStd"),
    )
    close_document(client, document)


def body_revision_workflow(client: Client, directory: Path) -> None:
    document = client.call("create_document", label="Body Revision")["document_id"]
    doc = {"document_id": document}
    body = client.call("create_body", **doc)["object_id"]
    target = {"body_id": body}
    block = {"kind": "box", "length_mm": 20, "width_mm": 20, "height_mm": 10}
    base = client.call(
        "create_body_primitive", **doc, **target, mode="additive", primitive=block
    )["object_id"]
    cut = client.call(
        "create_body_primitive",
        **doc,
        **target,
        mode="subtractive",
        primitive={"kind": "cylinder", "radius_mm": 2, "height_mm": 10},
        position_mm={"x": 5, "y": 5, "z": 0},
    )["object_id"]
    frame = client.call(
        "create_body_datum",
        **doc,
        **target,
        kind="coordinate_system",
        position_mm={"x": 1, "y": 2, "z": 3},
    )
    assert frame["type_id"] == "PartDesign::CoordinateSystem"
    datum = frame["object_id"]

    def volume(object_id: str) -> float:
        return client.call("measure_object", **doc, object_id=object_id)["volume_mm3"]

    assert math.isclose(volume(body), 4000 - 40 * math.pi)
    client.call(
        "set_feature_suppressed", **doc, **target, feature_id=cut, suppressed=True
    )
    assert math.isclose(volume(body), 4000)
    client.call("undo_document", **doc)
    assert math.isclose(volume(body), 4000 - 40 * math.pi)
    client.call("set_body_tip", **doc, **target, feature_id=base)
    assert math.isclose(volume(body), 4000)
    client.call("set_body_tip", **doc, **target, feature_id=cut)
    state = client.call("reorder_body_feature", **doc, **target, feature_id=datum)
    assert [feature["object_id"] for feature in state["features"]] == [datum, base, cut]
    invalid = client.request(
        "tools/call",
        {
            "name": "reorder_body_feature",
            "arguments": {
                **doc,
                **target,
                "feature_id": cut,
            },
        },
    )
    assert invalid["isError"], invalid
    assert client.call("inspect_body", **doc, **target)["features"] == state["features"]
    assert math.isclose(volume(body), 4000 - 40 * math.pi)
    client.call("undo_document", **doc)
    assert (
        client.call("inspect_body", **doc, **target)["features"][-1]["object_id"]
        == datum
    )

    tool = client.call("create_body", **doc)["object_id"]
    client.call(
        "move_body_feature", **doc, **target, feature_id=datum, target_body_id=tool
    )
    assert (
        client.call("inspect_body", **doc, body_id=tool)["features"][0]["object_id"]
        == datum
    )
    client.call(
        "create_body_primitive",
        **doc,
        body_id=tool,
        mode="additive",
        primitive=block,
        position_mm={"x": 10, "y": 0, "z": 0},
    )
    combined = client.call(
        "boolean_body", **doc, **target, operation="fuse", tool_body_ids=[tool]
    )
    assert combined["type_id"] == "PartDesign::Boolean"
    clone = client.call("clone_body", **doc, source_id=body)["object_id"]
    assert math.isclose(volume(clone), 6000 - 40 * math.pi)
    client.call("set_property", **doc, object_id=base, property_name="Height", value=12)
    assert math.isclose(volume(clone), 6800 - 40 * math.pi)
    path = str(directory / "Body Revision.FCStd")
    client.call("save_document_as", **doc, path=path)
    close_document(client, document)
    doc["document_id"] = client.call("open_document", path=path)["document_id"]
    assert (
        client.call("inspect_body", **doc, **target)["tip_id"] == combined["object_id"]
    )
    assert math.isclose(volume(clone), 6800 - 40 * math.pi)
    close_document(client, doc["document_id"])


def part_design_26_3_workflow(client: Client) -> None:
    document = client.call("create_document", label="Part Design 26.3")["document_id"]
    doc = {"document_id": document}
    body = client.call("create_body", **doc)["object_id"]
    target = {**doc, "body_id": body}
    profile = client.call(
        "create_rectangle_sketch", **target, width_mm=30, height_mm=30
    )
    pad = client.call(
        "pad_sketch", **target, sketch_id=profile["object_id"], thickness_mm=10
    )["object_id"]
    client.call(
        "set_profile_extent",
        **doc,
        object_id=pad,
        extent={"kind": "two_sided", "length_mm": 7, "reverse_length_mm": 3},
    )
    bounds = client.call("measure_object", **doc, object_id=pad)["bounds_mm"]
    assert math.isclose(bounds["minimum"]["z"], -3)
    assert math.isclose(bounds["maximum"]["z"], 7)
    client.call("undo_document", **doc)
    client.call(
        "set_body_feature_option",
        **target,
        feature_id=pad,
        option={"kind": "start_offset_mm", "offset_mm": 3},
    )
    shape = client.call("measure_object", **doc, object_id=pad)
    assert math.isclose(shape["bounds_mm"]["minimum"]["z"], 3)
    datum = client.call(
        "create_body_datum",
        **target,
        kind="point",
        support={"object_id": pad, "subelement": "Vertex1"},
    )
    assert datum["type_id"] == "PartDesign::Point"
    client.call(
        "set_body_feature_option",
        **target,
        feature_id=pad,
        option={"kind": "profile_plane"},
    )
    path = client.call("create_sketch", **target, plane="xy")["object_id"]
    client.call(
        "add_sketch_geometry",
        **doc,
        sketch_id=path,
        geometry=[
            {"kind": "line", "start": {"x": 5, "y": 5}, "end": {"x": 15, "y": 5}}
        ],
    )
    seed = client.call(
        "create_body_primitive",
        **target,
        mode="subtractive",
        primitive={"kind": "cylinder", "height_mm": 10, "radius_mm": 2},
        position_mm={"x": 5, "y": 5, "z": 0},
    )["object_id"]

    def volume(object_id: str) -> float:
        return client.call("measure_object", **doc, object_id=object_id)["volume_mm3"]

    for spec, type_name, holes in (
        (
            {
                "kind": "points",
                "reference_id": path,
                "vertices": ["Vertex1", "Vertex2"],
            },
            "PointPattern",
            2,
        ),
        (
            {"kind": "path", "reference_id": path, "edge": "Edge1", "count": 3},
            "PathPattern",
            3,
        ),
    ):
        pattern = client.call(
            "create_body_pattern", **target, feature_id=seed, pattern=spec
        )
        assert pattern["type_id"] == f"PartDesign::{type_name}"
        assert math.isclose(volume(pattern["object_id"]), 9000 - holes * 40 * math.pi)
        if type_name == "PathPattern":
            client.call(
                "set_body_feature_option",
                **target,
                feature_id=pattern["object_id"],
                option={"kind": "path_spacing", "spacing_mm": 8, "count": 2},
            )
            assert math.isclose(volume(pattern["object_id"]), 9000 - 80 * math.pi)
            client.call("undo_document", **doc)
        client.call("undo_document", **doc)
    circular = client.call(
        "create_body_pattern",
        **target,
        feature_id=seed,
        pattern={
            "kind": "circular",
            "axis": "z",
            "circles": 1,
            "radial_distance_mm": 5,
            "tangential_distance_mm": 5,
            "start_at_shape": True,
        },
    )
    assert circular["type_id"] == "PartDesign::CircularPattern"
    assert client.call("inspect_shape", **doc, object_id=circular["object_id"])["valid"]
    client.call("undo_document", **doc)
    transformed = client.call(
        "multi_transform",
        **target,
        feature_id=seed,
        steps=[
            {"kind": "scale", "factor": 1.2, "occurrences": 2},
            {"kind": "linear", "axis": "x", "spacing_mm": 10, "occurrences": 2},
        ],
    )
    assert volume(transformed["object_id"]) < volume(seed)
    client.call("undo_document", **doc)
    faces = client.call("list_subelements", **doc, object_id=seed, kind="face")[
        "subelements"
    ]
    bore = next(face["name"] for face in faces if not face["planar"])
    healed = client.call("defeature_body", **target, base_id=seed, faces=[bore])
    assert math.isclose(volume(healed["object_id"]), 9000)
    client.call("discard_document", **doc)
