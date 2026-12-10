import math
from pathlib import Path
from typing import Any

from .client import Client, close_document


def compound_body_workflow(client: Client, directory: Path) -> None:
    document = client.call("create_document", label="Compound Body")["document_id"]
    doc = {"document_id": document}
    primitive = {"kind": "box", "width_mm": 8, "length_mm": 8, "height_mm": 8}
    position = {"x": 20, "y": 0, "z": 0}
    single = client.call("create_body", **doc)["object_id"]
    compound = client.call("create_body", **doc, allow_compound=True)["object_id"]
    for body in (single, compound):
        client.call(
            "create_body_primitive",
            **doc,
            body_id=body,
            mode="additive",
            primitive=primitive,
        )
    rejected = client.request(
        "tools/call",
        {
            "name": "create_body_primitive",
            "arguments": {
                **doc,
                "body_id": single,
                "mode": "additive",
                "primitive": primitive,
                "position_mm": position,
            },
        },
    )
    assert rejected["isError"], rejected
    assert client.call("inspect_body", **doc, body_id=single)["feature_count"] == 1
    second = client.call(
        "create_body_primitive",
        **doc,
        body_id=compound,
        mode="additive",
        primitive=primitive,
        position_mm=position,
    )["object_id"]
    assert client.call("inspect_shape", **doc, object_id=compound)["solids"] == 2
    clone = client.call("clone_body", **doc, source_id=compound)["object_id"]
    assert client.call("inspect_shape", **doc, object_id=clone)["solids"] == 2
    path = str(directory / "Compound Body.FCStd")
    client.call("save_document_as", **doc, path=path)
    close_document(client, document)
    doc["document_id"] = client.call("open_document", path=path)["document_id"]
    assert client.call("inspect_body", **doc, body_id=compound)["allow_compound"]
    client.call(
        "set_property", **doc, object_id=second, property_name="Height", value=10
    )
    assert math.isclose(
        client.call("measure_object", **doc, object_id=clone)["volume_mm3"], 1152
    )
    client.call("discard_document", **doc)


def native_feature_options_workflow(client: Client, directory: Path) -> None:
    doc = {
        "document_id": client.call("create_document", label="Native Feature Options")[
            "document_id"
        ]
    }
    body = client.call("create_body", **doc)["object_id"]
    target = {**doc, "body_id": body}

    def option(feature_id: str, **settings: Any) -> None:
        client.call(
            "set_body_feature_option", **target, feature_id=feature_id, option=settings
        )

    def properties(object_id: str, *names: str) -> dict[str, Any]:
        inspected = client.call(
            "inspect_object", **doc, object_id=object_id, property_names=list(names)
        )
        return {prop["name"]: prop["value"] for prop in inspected["properties"]}

    def volume(object_id: str) -> float:
        return client.call("measure_object", **doc, object_id=object_id)["volume_mm3"]

    points = [
        client.call(
            "create_body_datum",
            **target,
            kind="point",
            position_mm={"x": x, "y": 4, "z": 5},
        )["object_id"]
        for x in (3, 10)
    ]
    axis = client.call("create_datum_axis", **target, axis="z")["object_id"]
    option(
        axis,
        kind="datum_attachment",
        mode="TwoPointLine",
        supports=[{"object_id": point} for point in points],
    )
    assert properties(axis, "MapMode")["MapMode"] == "TwoPointLine"
    plane = client.call("create_datum_plane", **target, plane="xy", offset_mm=7)[
        "object_id"
    ]
    sketch = client.call(
        "create_rectangle_sketch", **target, width_mm=30, height_mm=20
    )["object_id"]
    pad = client.call("pad_sketch", **target, sketch_id=sketch, thickness_mm=10)[
        "object_id"
    ]
    client.call(
        "set_profile_extent",
        **doc,
        object_id=pad,
        extent={
            "kind": "two_limits",
            "forward": {"kind": "up_to_face", "support": {"object_id": plane}},
            "reverse": {"kind": "length", "length_mm": 2},
        },
    )
    bounds = client.call("measure_object", **doc, object_id=pad)["bounds_mm"]
    assert math.isclose(bounds["minimum"]["z"], -2)
    assert math.isclose(bounds["maximum"]["z"], 7)
    path = str(directory / "Two Sided Pad.FCStd")
    client.call("save_document_as", **doc, path=path)
    close_document(client, doc["document_id"])
    doc["document_id"] = client.call("open_document", path=path)["document_id"]
    target["document_id"] = doc["document_id"]
    assert client.call("measure_object", **doc, object_id=pad)["bounds_mm"] == bounds
    client.call(
        "set_profile_extent",
        **doc,
        object_id=pad,
        extent={"kind": "length", "length_mm": 10},
    )
    client.call(
        "set_profile_extent",
        **doc,
        object_id=pad,
        extent={
            "kind": "up_to_shape",
            "supports": [{"object_id": plane, "subelement": "Face1"}],
        },
    )
    assert math.isclose(
        client.call("measure_object", **doc, object_id=pad)["bounds_mm"]["maximum"][
            "z"
        ],
        7,
    )
    client.call("undo_document", **doc)

    circle = client.call(
        "create_circle_sketch", **target, center_x_mm=5, center_y_mm=10, diameter_mm=6
    )["object_id"]
    hole = client.call(
        "create_hole",
        **target,
        sketch_id=circle,
        diameter_mm=6,
        depth_mm=8,
        reversed=True,
    )["object_id"]
    option(hole, kind="hole_drill", point_angle_deg=120, include_tip_in_depth=True)
    assert properties(hole, "DrillPoint")["DrillPoint"] == "Angled"
    option(
        hole,
        kind="hole_thread",
        standard="ISOMetricProfile",
        size="M6x1.0",
        thread_class="6H",
        representation="cosmetic",
        depth_mm=5,
    )
    thread = properties(hole, "Threaded", "ThreadSize", "CosmeticThread")
    assert thread == {"Threaded": True, "ThreadSize": "M6x1.0", "CosmeticThread": True}
    hole_volume = volume(hole)
    pattern = client.call(
        "linear_pattern",
        **target,
        feature_id=hole,
        axis="x",
        spacing_mm=7,
        occurrences=3,
    )["object_id"]
    option(pattern, kind="pattern_spacing", gaps=[8, 9])
    before = volume(pattern)
    option(pattern, kind="pattern_suppression", indices=[1])
    assert math.isclose(
        volume(pattern) - before, volume(pad) - hole_volume, abs_tol=0.01
    )
    option(pattern, kind="pattern_suppression", indices=[])
    assert math.isclose(volume(pattern), before, abs_tol=0.01)
    option(pattern, kind="pattern_spacing", axis="y", second_direction=True, gaps=[5])
    two_directions = volume(pattern)
    assert math.isclose(
        before - two_directions, 3 * (volume(pad) - hole_volume), abs_tol=0.01
    )
    edges = client.call("list_subelements", **doc, object_id=pattern, kind="edge")[
        "subelements"
    ]
    edge = next(edge["name"] for edge in edges if edge["length_mm"] > 19)
    chamfer = client.call(
        "chamfer_edges", **target, base_id=pattern, edges=[edge], size_mm=0.3
    )["object_id"]
    option(chamfer, kind="chamfer", size_mm=0.3, second_size_mm=0.4)
    assert properties(chamfer, "ChamferType")["ChamferType"] == "Two distances"
    option(chamfer, kind="chamfer", size_mm=0.3, angle_deg=30)
    assert properties(chamfer, "ChamferType")["ChamferType"] == "Distance and Angle"
    assert client.call("inspect_shape", **doc, object_id=chamfer)["valid"]
    client.call("discard_document", **doc)
