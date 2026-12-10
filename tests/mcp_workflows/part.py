import math
from pathlib import Path

from .client import Client


def plate_workflow(client: Client, directory: Path) -> tuple[str, str]:
    plate = directory / "Smoke Plate.FCStd"
    document = client.call("create_document", label="Smoke Plate")
    document_id = document["document_id"]
    body = client.call("create_body", document_id=document_id)
    args = {"document_id": document_id, "body_id": body["object_id"]}
    rectangle = client.call(
        "create_rectangle_sketch", **args, width_mm=30, height_mm=20
    )
    assert rectangle["fully_constrained"], rectangle
    client.call("pad_sketch", **args, sketch_id=rectangle["object_id"], thickness_mm=5)
    circle = client.call(
        "create_circle_sketch",
        **args,
        center_x_mm=15,
        center_y_mm=10,
        diameter_mm=6,
    )
    assert circle["fully_constrained"], circle
    pocket = client.call("pocket_through_all", **args, sketch_id=circle["object_id"])
    pocket_links = client.call(
        "get_object_dependencies",
        document_id=document_id,
        object_id=pocket["object_id"],
    )
    assert circle["object_id"] in {
        item["object_id"] for item in pocket_links["dependencies"]
    }, pocket_links
    circle_links = client.call(
        "get_object_dependencies",
        document_id=document_id,
        object_id=circle["object_id"],
    )
    assert pocket["object_id"] in {
        item["object_id"] for item in circle_links["dependents"]
    }, circle_links
    measurement = client.call(
        "measure_object", document_id=document_id, object_id=pocket["object_id"]
    )
    assert math.isclose(
        measurement["volume_mm3"], (600 - 9 * math.pi) * 5, abs_tol=1e-5
    ), measurement
    client.call("save_document_as", document_id=document_id, path=str(plate))
    assert plate.is_file(), plate
    return document_id, pocket["object_id"]


def standalone_part_workflow(client: Client, directory: Path) -> None:
    def new_doc(label: str) -> dict[str, str]:
        return {
            "document_id": client.call("create_document", label=label)["document_id"]
        }

    def rectangle(
        doc: dict[str, str], plane: str, points: list[tuple[int, int]]
    ) -> str:
        sketch = client.call("create_part_sketch", **doc, plane=plane)["object_id"]
        geometry = [
            {"kind": "line", "start": {"x": x1, "y": y1}, "end": {"x": x2, "y": y2}}
            for (x1, y1), (x2, y2) in zip(points, points[1:] + points[:1], strict=True)
        ]
        state = client.call(
            "add_sketch_geometry", **doc, sketch_id=sketch, geometry=geometry
        )["sketch"]
        assert state["closed_wire_count"] == 1, state
        return sketch

    z_axis = {"x": 0, "y": 0, "z": 1}
    original = new_doc("Part Stock")
    blank = client.call(
        "create_part_primitive",
        **original,
        label="Stock Blank",
        primitive={"kind": "box", "length_mm": 50, "width_mm": 30, "height_mm": 8},
    )
    stock_path = str(directory / "Stock.FCStd.step")
    client.call(
        "export_step", **original, object_id=blank["object_id"], path=stock_path
    )
    doc = new_doc("Part Machining")
    stock = client.call("import_step", **doc, path=stock_path)["object_id"]
    profile = rectangle(doc, "xy", [(10, 10), (32, 10), (32, 14), (10, 14)])
    cutter = client.call(
        "extrude_shape", **doc, object_id=profile, direction=z_axis, length_mm=8
    )["object_id"]
    cut = client.call(
        "boolean_shapes", **doc, base_id=stock, tool_id=cutter, operation="cut"
    )["object_id"]
    links = client.call("get_object_dependencies", **doc, object_id=cut)["dependencies"]
    assert {item["object_id"] for item in links} == {stock, cutter}, links
    expected_volume = (50 * 30 - 22 * 4) * 8
    measured = client.call("measure_object", **doc, object_id=cut)
    assert math.isclose(measured["volume_mm3"], expected_volume, abs_tol=1e-5), measured
    assert math.isclose(
        client.call("measure_object", **doc, object_id=stock)["volume_mm3"], 12000
    )
    plane = client.call(
        "create_part_primitive",
        **doc,
        primitive={"kind": "plane", "length_mm": 52, "width_mm": 32},
    )["object_id"]
    client.call(
        "set_object_placement",
        **doc,
        object_id=plane,
        translation_mm={"x": -1, "y": -1, "z": 4},
    )
    section = client.call("section_shapes", **doc, base_id=cut, tool_id=plane)[
        "object_id"
    ]
    edges = client.call("list_subelements", **doc, object_id=section, kind="edge")
    assert edges["total"] == 8 and all(
        math.isclose(edge["center_mm"]["z"], 4) for edge in edges["subelements"]
    ), edges
    sliced = client.call("slice_shape", **doc, base_id=cut, tool_id=plane)["object_id"]
    sliced_shape = client.call(
        "inspect_shape", **doc, object_id=sliced, density_kg_m3=7800
    )
    assert sliced_shape["valid"] and sliced_shape["solids"] == 2, sliced_shape
    assert math.isclose(
        sliced_shape["mass_kg"], expected_volume * 7800 / 1e9, abs_tol=1e-9
    )
    refined = client.call("refine_shape", **doc, object_id=cut)["object_id"]
    assert math.isclose(
        client.call("measure_object", **doc, object_id=refined)["volume_mm3"],
        expected_volume,
    )
    collar_profile = rectangle(doc, "xz", [(2, 0), (4, 0), (4, 5), (2, 5)])
    collar = client.call(
        "revolve_shape",
        **doc,
        object_id=collar_profile,
        direction=z_axis,
        angle_deg=360,
    )["object_id"]
    assert math.isclose(
        client.call("measure_object", **doc, object_id=collar)["volume_mm3"],
        60 * math.pi,
    )
    compound = client.call("make_compound", **doc, object_ids=[refined, collar])[
        "object_id"
    ]
    assert client.call("inspect_shape", **doc, object_id=compound)["solids"] == 2
    group = client.call(
        "create_part_group",
        **doc,
        object_ids=[refined, collar],
        label="Machined Components",
    )
    for selected in (group["object_id"], refined, collar):
        client.call("set_object_visibility", **doc, object_id=selected, visible=True)
    step = str(directory / "Machined Components.step")
    client.call(
        "export_step_objects", **doc, object_ids=[group["object_id"]], path=step
    )
    exchange = new_doc("Round-trip")
    imported_scene = client.call("import_step_objects", **exchange, path=step)
    assert imported_scene["object_count"] >= 2, imported_scene
    assembly = next(
        obj
        for obj in imported_scene["objects"]
        if obj["type_id"] == "App::Part" and obj["label"] == "Machined Components"
    )
    assembly_links = client.call(
        "get_object_dependencies", **exchange, object_id=assembly["object_id"]
    )
    assert {"Refine", "Revolve"}.issubset(
        {item["label"] for item in assembly_links["dependencies"]}
    ), assembly_links
    assert client.call("recompute_document", **exchange)["failure_count"] == 0
    solid_dims = [
        client.call("measure_object", **exchange, object_id=obj["object_id"])
        for obj in imported_scene["objects"]
        if obj["type_id"] == "Part::Feature"
    ]
    assert any(
        math.isclose(item["volume_mm3"], expected_volume)
        and math.isclose(item["bounds_mm"]["size"]["x"], 50)
        for item in solid_dims
    ), solid_dims
    iges = str(directory / "Machined Jaw.iges")
    client.call("export_iges", **doc, object_id=refined, path=iges)
    iges_obj = client.call("import_iges", **exchange, path=iges)["objects"][0][
        "object_id"
    ]
    iges_shape = client.call("inspect_shape", **exchange, object_id=iges_obj)
    assert iges_shape["valid"] and iges_shape["faces"] > 0, iges_shape
    iges_bounds = client.call("measure_object", **exchange, object_id=iges_obj)[
        "bounds_mm"
    ]["size"]
    assert math.isclose(iges_bounds["x"], 50) and math.isclose(iges_bounds["z"], 8), (
        iges_bounds
    )
    for item in (exchange, doc, original):
        closed = client.call("discard_document", **item)
        assert closed["state"] == "closed", closed
