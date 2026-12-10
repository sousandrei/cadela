import math
from pathlib import Path

from .client import Client, close_document


def specialty_design_workflow(client: Client, directory: Path) -> None:
    document = client.call("create_document", label="Part Design Specialty")[
        "document_id"
    ]
    doc = {"document_id": document}
    gear_body = client.call("create_body", **doc, label="Outer Gear")["object_id"]
    gear = client.call(
        "create_involute_gear", **doc, body_id=gear_body, teeth=24, module_mm=1.5
    )["object_id"]
    gear_pad = client.call(
        "pad_sketch", **doc, body_id=gear_body, sketch_id=gear, thickness_mm=6
    )["object_id"]

    inner_body = client.call("create_body", **doc, label="Inner Gear")["object_id"]
    client.call(
        "create_body_primitive",
        **doc,
        body_id=inner_body,
        mode="additive",
        primitive={"kind": "cylinder", "radius_mm": 26, "height_mm": 6},
    )
    inner = client.call(
        "create_involute_gear",
        **doc,
        body_id=inner_body,
        teeth=24,
        module_mm=1.5,
        internal=True,
    )["object_id"]
    pocket = client.call(
        "pocket_through_all", **doc, body_id=inner_body, sketch_id=inner, reversed=True
    )["object_id"]
    assert (
        0
        < client.call("measure_object", **doc, object_id=pocket)["volume_mm3"]
        < 6 * math.pi * 26**2
    )

    sprocket_body = client.call("create_body", **doc, label="Sprocket")["object_id"]
    sprocket = client.call(
        "create_sprocket",
        **doc,
        body_id=sprocket_body,
        teeth=18,
        pitch_mm=12.7,
        roller_diameter_mm=7.75,
        thickness_mm=3,
    )["object_id"]
    sprocket_pad = client.call(
        "pad_sketch", **doc, body_id=sprocket_body, sketch_id=sprocket, thickness_mm=3
    )["object_id"]

    shaft = client.call(
        "create_stepped_shaft",
        **doc,
        bore_mm=4,
        segments=[
            {"length_mm": 20, "diameter_mm": 10},
            {"length_mm": 30, "diameter_mm": 16},
        ],
    )
    shaft_id = shaft["object_id"]
    assert shaft["type_id"] == "PartDesign::Revolution"
    assert shaft["length_mm"] == 50
    assert math.isclose(
        client.call("measure_object", **doc, object_id=shaft_id)["volume_mm3"],
        2220 * math.pi,
    )
    path = str(directory / "Part Design Specialty.FCStd")
    client.call("save_document_as", **doc, path=path)
    close_document(client, document)

    doc["document_id"] = client.call("open_document", path=path)["document_id"]
    for object_id in (gear_pad, pocket, sprocket_pad, shaft_id):
        state = client.call("inspect_shape", **doc, object_id=object_id)
        assert state["valid"] and state["solids"] == 1, state
    original = client.call("measure_object", **doc, object_id=gear_pad)["volume_mm3"]
    client.call(
        "set_property", **doc, object_id=gear, property_name="NumberOfTeeth", value=26
    )
    assert (
        client.call("measure_object", **doc, object_id=gear_pad)["volume_mm3"]
        > original
    )

    loads = [{"segment": 1, "force_n": {"x": 0, "y": 0, "z": 100}}]
    analysis = client.call(
        "analyze_stepped_shaft",
        **doc,
        shaft_id=shaft_id,
        fixed_end="start",
        loads=loads,
        samples_mm=[5, 45],
    )
    loaded, free = analysis["samples"]
    assert math.isclose(loaded["force_n"][2], 100)
    assert math.isclose(loaded["moment_nm"][1], -3)
    assert free["force_n"] == [0, 0, 0] and free["moment_nm"] == [0, 0, 0]
    client.call(
        "set_sketch_constraint",
        **doc,
        sketch_id=shaft["profile_id"],
        name="Length2",
        value=40,
        unit="mm",
    )
    edited = client.call(
        "analyze_stepped_shaft",
        **doc,
        shaft_id=shaft_id,
        fixed_end="start",
        loads=loads,
        samples_mm=[5],
    )
    assert edited["length_mm"] == 60
    assert math.isclose(edited["samples"][0]["moment_nm"][1], -3.5)
    client.call("discard_document", **doc)
