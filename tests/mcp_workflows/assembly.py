import math
from pathlib import Path

from .client import Client, close_document


def native_assembly_workflow(client: Client, directory: Path) -> None:
    source = client.call("create_document", label="Clamp Jaw Component")["document_id"]
    body = client.call("create_body", document_id=source, label="Guided Jaw")[
        "object_id"
    ]
    profile = client.call(
        "create_rectangle_sketch",
        document_id=source,
        body_id=body,
        width_mm=12,
        height_mm=10,
    )["object_id"]
    client.call(
        "pad_sketch",
        document_id=source,
        body_id=body,
        sketch_id=profile,
        thickness_mm=5,
    )
    client.call(
        "save_document_as",
        document_id=source,
        path=str(directory / "Clamp Jaw Component.FCStd"),
    )
    document = client.call("create_document", label="Native Clamp")["document_id"]
    doc = {"document_id": document}
    path = str(directory / "Native Clamp.FCStd")
    client.call("save_document_as", **doc, path=path)
    base_source = client.call(
        "create_box", **doc, length_mm=30, width_mm=10, height_mm=8
    )["object_id"]
    jaw_placeholder = client.call(
        "create_box", **doc, length_mm=12, width_mm=10, height_mm=5
    )["object_id"]
    assembly = client.call("create_assembly", **doc, label="Guided Clamp")
    assert assembly["type_id"] == "Assembly::AssemblyObject", assembly
    scope = {**doc, "assembly_id": assembly["object_id"]}
    initial = client.call("solve_assembly", **scope)
    assert initial["status"] == "no_grounded_component" and not initial["applied"], (
        initial
    )
    base = client.call(
        "insert_assembly_component",
        **scope,
        source_object_id=base_source,
        label="Grounded base",
    )["object_id"]
    jaw = client.call(
        "insert_assembly_component",
        **scope,
        source_object_id=jaw_placeholder,
        label="Moving jaw",
    )["object_id"]
    client.call(
        "set_object_placement",
        **doc,
        object_id=jaw,
        translation_mm={"x": 0, "y": 0, "z": 14},
    )
    grounded = client.call(
        "set_component_grounded", **scope, component_id=base, grounded=True
    )
    assert grounded["grounded"], grounded
    joint = client.call(
        "create_assembly_joint",
        **scope,
        joint={
            "kind": "slider",
            "first": {"component_id": base},
            "second": {"component_id": jaw},
        },
    )
    definition = {**scope, "joint_id": joint["object_id"]}
    replacement = client.call(
        "relink_assembly_component",
        **scope,
        component_id=jaw,
        source_document_id=source,
        source_object_id=body,
    )
    assert (
        replacement["source"]["object_id"] == body
        and replacement["source"]["document_id"] == source
    )
    assert replacement["placement"]["translation_mm"]["z"] == 14, replacement
    solved = client.call("solve_assembly", **scope)
    assert (
        solved["status"] == "underconstrained" and solved["degrees_of_freedom"] == 1
    ), solved
    assert not solved["unconnected_component_ids"], solved

    def drive(position: float, gap: float) -> None:
        moved = client.call(
            "set_assembly_joint_position", **definition, position_mm=position
        )
        assert math.isclose(moved["position_mm"], position, abs_tol=1e-5), moved
        clearance = client.call(
            "measure_clearance", **doc, first_object_id=base, second_object_id=jaw
        )
        assert clearance["status"] == "separated" and math.isclose(
            clearance["clearance_mm"], gap
        ), clearance

    drive(18, 10)
    drive(24, 16)
    client.call("undo_document", **doc)
    undo_placement = client.call(
        "inspect_object", **doc, object_id=jaw, property_names=[]
    )["placement"]
    assert math.isclose(undo_placement["translation_mm"]["z"], 18), undo_placement
    drive(24, 16)
    state = client.call("inspect_assembly", **scope, limit=1)
    assert (
        state["component_count"] == 2
        and state["joint_count"] == 1
        and state["next_offset"] == 1
    )
    client.call("save_document", **doc)
    close_document(client, document)
    reopened = client.call("open_document", path=path)["document_id"]
    reopened_scope = {**scope, "document_id": reopened}
    state = client.call("inspect_assembly", **reopened_scope)
    assert state["components"][0]["grounded"], state
    restored = client.call(
        "inspect_assembly_joint", **reopened_scope, joint_id=joint["object_id"]
    )
    assert restored["kind"] == "slider" and restored["second"]["component_id"] == jaw, (
        restored
    )
    position = next(item for item in state["components"] if item["object_id"] == jaw)
    assert math.isclose(position["placement"]["translation_mm"]["z"], 24), position

    doc = {"document_id": reopened}
    secondary = client.call("create_assembly", **doc, label="Joint Checks")["object_id"]
    check = {**doc, "assembly_id": secondary}
    fixed = client.call(
        "insert_assembly_component", **check, source_object_id=base_source
    )["object_id"]
    moving = client.call(
        "insert_assembly_component", **check, source_object_id=jaw_placeholder
    )["object_id"]
    client.call("set_component_grounded", **check, component_id=fixed, grounded=True)
    faces = client.call("list_subelements", **doc, object_id=fixed, kind="face")
    top = next(
        face
        for face in faces["subelements"]
        if face["planar"] and face["normal"]["z"] > 0.99
    )
    endpoints = {
        "first": {
            "component_id": fixed,
            "subelement": top["name"],
            "signature": top["signature"],
            "translation_mm": {"x": 0, "y": 0, "z": 2},
        },
        "second": {"component_id": moving},
    }
    fixed_joint = client.call(
        "create_assembly_joint", **check, joint={"kind": "fixed", **endpoints}
    )
    assert fixed_joint["first"]["subelement"] == top["name"], fixed_joint
    assert math.isclose(fixed_joint["first"]["offset"]["translation_mm"]["z"], 2), (
        fixed_joint
    )
    assert client.call("solve_assembly", **check)["degrees_of_freedom"] == 0
    fixed_target = {**check, "joint_id": fixed_joint["object_id"]}
    conflict = client.call(
        "create_assembly_joint",
        **check,
        joint={
            "kind": "fixed",
            "first": {**endpoints["first"], "translation_mm": {"x": 0, "y": 0, "z": 7}},
            "second": endpoints["second"],
        },
    )
    before_solve = client.call("get_document", **doc)["undo_count"]
    before_pose = client.call(
        "inspect_object", **doc, object_id=moving, property_names=[]
    )["placement"]
    rejected = client.call("solve_assembly", **check)
    assert not rejected["applied"], rejected
    assert rejected["solver_code"] < 0 or (
        rejected["status"] == "unsatisfied_joints"
        and {conflict["object_id"], fixed_joint["object_id"]}.intersection(
            rejected["unsatisfied_joint_ids"]
        )
    ), rejected
    assert client.call("get_document", **doc)["undo_count"] == before_solve
    after_pose = client.call(
        "inspect_object", **doc, object_id=moving, property_names=[]
    )["placement"]
    assert before_pose == after_pose, (before_pose, after_pose)
    client.call("undo_document", **doc)
    assert conflict["object_id"] not in {
        obj["object_id"] for obj in client.call("inspect_assembly", **check)["joints"]
    }
    for kind, dof, pose in (
        ("revolute", 1, {"angle_deg": 35}),
        ("cylindrical", 2, {"position_mm": 6, "angle_deg": 60}),
    ):
        edited = client.call(
            "edit_assembly_joint", **fixed_target, joint={"kind": kind, **endpoints}
        )
        assert edited["kind"] == kind, edited
        motion = client.call("set_assembly_joint_position", **fixed_target, **pose)
        assert motion["solve"]["degrees_of_freedom"] == dof, motion
        for field, value in pose.items():
            assert math.isclose(motion[field], value, abs_tol=1e-5), motion
    ungrounded = client.call(
        "set_component_grounded", **check, component_id=fixed, grounded=False
    )
    assert not ungrounded["grounded"], ungrounded
    assert not client.call("solve_assembly", **check)["applied"]
    client.call("discard_document", **doc)
    close_document(client, source)
