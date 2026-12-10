import math
from pathlib import Path
from typing import Any

from .client import Client, close_document


def assembly_mechanism_workflow(client: Client, directory: Path) -> None:
    doc = {
        "document_id": client.call("create_document", label="Lead Screw Mechanism")[
            "document_id"
        ]
    }

    def assembly(label: str) -> dict[str, str]:
        return {
            **doc,
            "assembly_id": client.call("create_assembly", **doc, label=label)[
                "object_id"
            ],
        }

    def box(label: str, height: float) -> str:
        return client.call(
            "create_part_primitive",
            **doc,
            label=label,
            primitive={
                "kind": "box",
                "length_mm": 10,
                "width_mm": 10,
                "height_mm": height,
            },
        )["object_id"]

    def component(target: dict[str, str], source: str) -> str:
        return client.call(
            "insert_assembly_component", **target, source_object_id=source
        )["object_id"]

    def placement(target: dict[str, str], object_id: str) -> dict[str, Any]:
        components = client.call("inspect_assembly", **target)["components"]
        return next(
            item["placement"] for item in components if item["object_id"] == object_id
        )

    def ground(target: dict[str, str], object_id: str) -> None:
        client.call(
            "set_component_grounded", **target, component_id=object_id, grounded=True
        )

    def joint(
        target: dict[str, str], kind: str, first: str, second: str, **settings: Any
    ) -> dict[str, Any]:
        definition = {
            "kind": kind,
            "first": {"component_id": first},
            "second": {"component_id": second},
        }
        if offset := settings.pop("offset", None):
            definition["first"]["translation_mm"] = offset
        if subelement := settings.pop("first_face", None):
            definition["first"]["subelement"] = subelement
        return client.call(
            "create_assembly_joint", **target, joint={**definition, **settings}
        )

    mechanism = assembly("Clamp Mechanism")
    base_source = box("Base", 5)
    jaw_source = box("Jaw", 2)
    shaft_source = box("Shaft", 1)
    base = component(mechanism, base_source)
    jaw = component(mechanism, jaw_source)
    shaft = component(mechanism, shaft_source)
    wheel = component(mechanism, shaft_source)
    ground(mechanism, base)
    client.call(
        "set_object_placement",
        **doc,
        object_id=jaw,
        translation_mm={"x": 0, "y": 0, "z": 9},
    )
    client.call(
        "set_object_placement",
        **doc,
        object_id=wheel,
        translation_mm={"x": 30, "y": 0, "z": 0},
    )
    hinge = joint(mechanism, "revolute", base, shaft)["object_id"]
    rail = joint(
        mechanism, "slider", base, jaw, limits={"minimum_mm": 1, "maximum_mm": 12}
    )
    assert rail["limits"]["minimum_mm"] == 1 and rail["limits"]["maximum_mm"] == 12, (
        rail
    )
    driven_gear = joint(
        mechanism, "revolute", base, wheel, offset={"x": 30, "y": 0, "z": 0}
    )["object_id"]
    screw = joint(
        mechanism,
        "screw",
        jaw,
        shaft,
        coupling={"kind": "screw", "lead_mm_per_turn": 8},
    )
    gear = joint(
        mechanism,
        "gears",
        shaft,
        wheel,
        coupling={"kind": "gears", "first_radius_mm": 12, "second_radius_mm": 6},
    )
    assert (
        screw["coupling"]["lead_mm_per_turn"] == 8
        and not gear["coupling"]["same_direction"]
    )
    assert client.call("solve_assembly", **mechanism)["applied"]
    initial = placement(mechanism, jaw)
    assert math.isclose(initial["translation_mm"]["z"], 9, abs_tol=1e-5), initial
    snapshot = client.call(
        "create_assembly_snapshot", **mechanism, label="Clamp Start"
    )["object_id"]
    history = client.call("get_document", **doc)["undo_count"]
    study = {
        "driver_joint_id": hinge,
        "track_joint_ids": [rail["object_id"], driven_gear],
        "clearance_pairs": [{"first_component_id": base, "second_component_id": jaw}],
    }
    preview = client.call(
        "sample_assembly_motion",
        **mechanism,
        **study,
        drive={"kind": "angular", "delta_deg": 270},
        samples=7,
    )
    assert not preview["applied"] and len(preview["frames"]) == 7
    for index, frame in enumerate(preview["frames"]):
        rotation = index * 45
        assert math.isclose(
            frame["joints"][1]["position_mm"], 9 - 8 * rotation / 360, abs_tol=1e-5
        ), frame
        gear_error = (frame["joints"][2]["angle_deg"] + 2 * rotation + 180) % 360 - 180
        assert abs(gear_error) < 1e-5, frame
    assert preview["frames"][0]["clearances"][0]["status"] == "separated"
    assert preview["frames"][-1]["clearances"][0]["overlap_volume_mm3"] > 100
    assert placement(mechanism, jaw) == initial
    assert client.call("get_document", **doc)["undo_count"] == history
    failed = client.request(
        "tools/call",
        {
            "name": "sample_assembly_motion",
            "arguments": {
                **mechanism,
                "driver_joint_id": rail["object_id"],
                "samples": 5,
                "drive": {"kind": "linear", "delta_mm": 5},
                "apply_final_pose": True,
            },
        },
    )
    assert failed["isError"] and placement(mechanism, jaw) == initial, failed
    applied = client.call(
        "sample_assembly_motion",
        **mechanism,
        **study,
        drive={"kind": "angular", "delta_deg": 90},
        samples=5,
        apply_final_pose=True,
    )
    assert applied["applied"] and math.isclose(
        placement(mechanism, jaw)["translation_mm"]["z"], 7, abs_tol=1e-5
    )
    client.call("undo_document", **doc)
    assert placement(mechanism, jaw) == initial
    client.call("redo_document", **doc)
    client.call("restore_assembly_snapshot", **mechanism, artifact_id=snapshot)
    assert placement(mechanism, jaw) == initial
    limited = client.call(
        "edit_assembly_joint",
        **mechanism,
        joint_id=hinge,
        joint={
            "kind": "revolute",
            "first": {"component_id": base},
            "second": {"component_id": shaft},
            "limits": {"minimum_deg": -30, "maximum_deg": 100},
        },
    )
    assert limited["limits"]["maximum_deg"] == 100
    linear = client.call(
        "sample_assembly_motion",
        **mechanism,
        driver_joint_id=rail["object_id"],
        track_joint_ids=[hinge],
        drive={"kind": "linear", "delta_mm": -2},
        samples=5,
    )
    assert math.isclose(
        linear["frames"][-1]["joints"][0]["position_mm"], 7, abs_tol=1e-5
    )
    assert math.isclose(
        linear["frames"][-1]["joints"][1]["angle_deg"], 90, abs_tol=1e-5
    )
    beyond_angle = client.request(
        "tools/call",
        {
            "name": "sample_assembly_motion",
            "arguments": {
                **mechanism,
                "driver_joint_id": hinge,
                "samples": 5,
                "drive": {"kind": "angular", "delta_deg": 120},
                "apply_final_pose": True,
            },
        },
    )
    assert beyond_angle["isError"] and placement(mechanism, jaw) == initial, (
        beyond_angle
    )

    exploded = client.call(
        "create_assembly_exploded_view",
        **mechanism,
        moves=[{"component_id": jaw, "translation_mm": {"x": 50, "y": 0, "z": 0}}],
    )["object_id"]
    geometry = client.call(
        "materialize_assembly_exploded_view", **mechanism, artifact_id=exploded
    )["object_id"]
    measured = client.call("measure_object", **doc, object_id=geometry)
    assert (
        measured["bounds_mm"]["maximum"]["x"] >= 60
        and placement(mechanism, jaw) == initial
    ), measured

    parent = assembly("Twin Clamp Frame")
    instance = client.call(
        "insert_assembly_component", **parent, source_object_id=mechanism["assembly_id"]
    )
    assert (
        instance["type_id"] == "Assembly::AssemblyLink"
        and instance["source"]["object_id"] == mechanism["assembly_id"]
    ), instance
    component(parent, mechanism["assembly_id"])
    bom = client.call("inspect_assembly_bom", **parent)
    quantities = {row["source"]["object_id"]: row["quantity"] for row in bom["rows"]}
    assert quantities == {base_source: 2, jaw_source: 2, shaft_source: 4}, bom
    path = directory / "Twin Clamp BOM.csv"
    result = client.call("export_assembly_bom", **parent, path=str(path))
    assert result["size_bytes"] == path.stat().st_size and ",4" in path.read_text(
        encoding="utf-8"
    )

    repair = assembly("Connector Repair")
    old = component(repair, base_source)
    other = component(repair, shaft_source)
    connection = joint(repair, "fixed", old, other, first_face="Face1")["object_id"]
    target = {**repair, "component_id": old, "source_object_id": jaw_source}
    bad = client.request(
        "tools/call",
        {
            "name": "relink_assembly_component",
            "arguments": {
                **target,
                "repairs": [{"joint_id": connection, "subelement": "Face999"}],
            },
        },
    )
    assert bad["isError"], bad
    prior = next(
        obj
        for obj in client.call("inspect_assembly", **repair)["components"]
        if obj["object_id"] == old
    )
    assert prior["source"]["object_id"] == base_source, prior
    replaced = client.call(
        "relink_assembly_component",
        **target,
        repairs=[{"joint_id": connection, "subelement": "Face2"}],
    )
    assert replaced["source"]["object_id"] == jaw_source
    checked = client.call("inspect_assembly_joint", **repair, joint_id=connection)
    assert checked["first"]["subelement"] == "Face2" and checked["valid"], checked

    model_path = str(directory / "Lead Screw Mechanism.FCStd")
    client.call("save_document_as", **doc, path=model_path)
    close_document(client, doc["document_id"])
    reopened = client.call("open_document", path=model_path)["document_id"]
    parent["document_id"] = reopened
    mechanism["document_id"] = reopened
    assert client.call("inspect_assembly_bom", **parent)["total_rows"] == 3
    client.call("restore_assembly_snapshot", **mechanism, artifact_id=snapshot)
    assert placement(mechanism, jaw) == initial
    client.call("save_document", document_id=reopened)
    close_document(client, reopened)
