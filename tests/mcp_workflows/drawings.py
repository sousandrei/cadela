import math
from pathlib import Path

from .client import Client, close_document


def check_parameter_table_exchange(
    client: Client, directory: Path, sheet: dict[str, str]
) -> None:
    csv = directory / "Clamp Values.csv"
    written = client.call("export_spreadsheet_csv", **sheet, path=str(csv))
    assert written["size_bytes"] == csv.stat().st_size
    assert csv.read_text(encoding="utf-8").strip() == "40,46"
    destination = client.call("create_document", label="Reusable Clamp Table")[
        "document_id"
    ]
    imported = client.call(
        "import_spreadsheet_csv", document_id=destination, path=str(csv)
    )
    copied = client.call(
        "copy_parameter_table", **sheet, destination_document_id=destination
    )
    for obj, expect_alias in ((imported, None), (copied, "BlankWidth")):
        cells = client.call(
            "read_spreadsheet_cells",
            document_id=destination,
            sheet_id=obj["object_id"],
            addresses=["B1"],
        )["cells"]
        assert cells[0]["alias"] == expect_alias, cells
        assert float(cells[0]["value"].split()[0]) == 46, cells
        assert cells[0]["content"].startswith("=") == (expect_alias is not None), cells
    path = str(directory / "Reusable Clamp Table.FCStd")
    client.call("save_document_as", document_id=destination, path=path)
    close_document(client, destination)


def check_broken_drawing_reference(client: Client, doc: dict[str, str]) -> None:
    cylinder = client.call(
        "create_part_primitive",
        **doc,
        primitive={"kind": "cylinder", "radius_mm": 10, "height_mm": 5},
    )["object_id"]
    target = {**doc, "object_id": cylinder}
    client.call("set_property", **target, property_name="Angle", value=90)
    page_id = client.call("create_drawing_page", **doc, size="a3")["object_id"]
    page = {**doc, "page_id": page_id}
    view = client.call(
        "create_drawing_view",
        **page,
        position_mm={"x": 80, "y": 120},
        view={"kind": "projection", "object_id": cylinder, "orientation": "top"},
    )["object_id"]
    edges = client.call("inspect_drawing_view", **doc, view_id=view)["edges"]
    reference = next(
        edge["reference"]
        for edge in edges
        if edge["reference"] != "Edge0" and math.isclose(edge["length_mm"], 10)
    )
    dim = client.call(
        "add_drawing_dimension",
        **page,
        view_id=view,
        kind="distance",
        references=[reference],
        position_mm={"x": 100, "y": 140},
    )
    assert math.isclose(dim["value_mm"], 10)
    client.call("set_property", **target, property_name="Angle", value=360)
    report = client.call("inspect_drawing_page", **page)["dimensions"][0]
    assert not report["valid"] and report["broken_references"] == [reference], report
    circle = client.call("inspect_drawing_view", **doc, view_id=view)["edges"][0]
    diameter = client.call(
        "add_drawing_dimension",
        **page,
        view_id=view,
        kind="diameter",
        references=[circle["reference"]],
        position_mm={"x": 100, "y": 120},
    )
    assert diameter["valid"] and math.isclose(diameter["value_mm"], 20), diameter


def spreadsheet_workflow(client: Client, directory: Path) -> None:
    doc = {
        "document_id": client.call("create_document", label="Clamp Table")[
            "document_id"
        ]
    }
    sheet_id = client.call("create_spreadsheet", **doc, label="Clamp Parameters")[
        "object_id"
    ]
    sheet = {**doc, "sheet_id": sheet_id}
    result = client.call(
        "set_spreadsheet_cells",
        **sheet,
        cells=[
            {"address": "A1", "content": "40 mm", "alias": "JawWidth"},
            {"address": "B1", "content": "=JawWidth + 6 mm", "alias": "BlankWidth"},
        ],
    )
    assert result["valid"] and result["cells"][1]["content"].startswith("="), result
    requested = client.call("read_spreadsheet_cells", **sheet, addresses=["B1", "C1"])[
        "cells"
    ]
    assert requested[0]["alias"] == "BlankWidth"
    assert (
        float(requested[0]["value"].split()[0]) == 46 and requested[1]["value"] is None
    )
    check_parameter_table_exchange(client, directory, sheet)
    client.call("activate_document", **doc)

    body = client.call("create_body", **doc)["object_id"]
    target = {**doc, "body_id": body}
    sketch = client.call(
        "create_rectangle_sketch", **target, width_mm=46, height_mm=24
    )["object_id"]
    client.call(
        "bind_parameter",
        **sheet,
        object_id=sketch,
        property_name="Constraints.Width",
        alias="BlankWidth",
    )
    pad = client.call("pad_sketch", **target, sketch_id=sketch, thickness_mm=10)[
        "object_id"
    ]

    def width() -> float:
        return client.call("measure_object", **doc, object_id=pad)["bounds_mm"]["size"][
            "x"
        ]

    model = {**doc, "object_id": body}
    cards = client.call("list_materials", query="CalculiX-Steel")["materials"]
    card = next(card for card in cards if card["name"] == "CalculiX-Steel")
    appearance = client.call("inspect_material", **model)["appearance"]
    assigned = client.call(
        "assign_material", **model, material_uuid=card["material_uuid"]
    )
    assert assigned["appearance"] == appearance and assigned["material"] == card, (
        assigned
    )
    assert math.isclose(card["density_kg_m3"], 7900), card

    created = client.call(
        "create_drawing_page", **doc, size="a4", label="Clamp Jaw Drawing"
    )
    page = {**doc, "page_id": created["object_id"]}
    fields = {
        "title": "Parametric Clamp Jaw",
        "part_material": card["name"],
        "drawing_number": "CJ-01",
    }
    title = client.call("set_drawing_title_block", **page, fields=fields)["title_block"]
    assert all(title[key] == value for key, value in fields.items()), title
    group = client.call(
        "create_drawing_view",
        **page,
        position_mm={"x": 75, "y": 93},
        view={
            "kind": "projection_group",
            "object_id": body,
            "projections": ["top", "right"],
        },
    )
    front, _, _ = group["projection_ids"]
    client.call(
        "create_drawing_view",
        **page,
        position_mm={"x": 159, "y": 94},
        view={
            "kind": "section",
            "base_view_id": front,
            "origin_mm": {"x": 24, "y": 12, "z": 5},
            "direction": "right",
            "mark": "A",
        },
    )
    client.call(
        "create_drawing_view",
        **page,
        position_mm={"x": 235, "y": 95},
        scale=2,
        view={
            "kind": "detail",
            "base_view_id": front,
            "center_mm": {"x": 0, "y": 0},
            "radius_mm": 10,
            "mark": "B",
        },
    )
    dimension = client.call(
        "add_drawing_dimension",
        **page,
        view_id=front,
        kind="extent_x",
        position_mm={"x": 75, "y": 71},
    )["object_id"]
    client.call(
        "add_drawing_annotation",
        **page,
        text="Deburr all edges.",
        position_mm={"x": 65, "y": 47},
    )

    def check_deliverables(expected_width: float, *, export: bool = False) -> None:
        report = client.call("inspect_material", **model)
        assert math.isclose(
            report["shape"]["mass_kg"], expected_width * 24 * 10 * 7900 / 1e9
        )
        assert math.isclose(
            report["shape"]["center_of_mass_mm"]["x"], expected_width / 2
        )
        drawing = client.call("inspect_drawing_page", **page)
        dim = next(
            item for item in drawing["dimensions"] if item["object_id"] == dimension
        )
        assert dim["valid"] and math.isclose(dim["value_mm"], expected_width), dim
        if export:
            for suffix in ("svg", "pdf"):
                artifact = directory / f"Clamp {expected_width:g}.{suffix}"
                result = client.call("export_drawing", **page, path=str(artifact))
                data = artifact.read_bytes()
                assert result["size_bytes"] == len(data) and len(data) > 1024
                assert (
                    b"<svg" in data[:512]
                    if suffix == "svg"
                    else data.startswith(b"%PDF-")
                )

    assert math.isclose(width(), 46)
    check_deliverables(46, export=True)
    client.call(
        "set_spreadsheet_cells", **sheet, cells=[{"address": "A1", "content": "54 mm"}]
    )
    assert math.isclose(width(), 60)
    check_deliverables(60, export=True)
    failure = client.request(
        "tools/call",
        {
            "name": "set_spreadsheet_cells",
            "arguments": {
                **sheet,
                "cells": [
                    {"address": "A1", "content": "90 mm"},
                    {"address": "D1", "content": "=2/0"},
                ],
            },
        },
    )
    assert failure["isError"] and math.isclose(width(), 60), failure
    restored = client.call("read_spreadsheet_cells", **sheet, addresses=["A1", "D1"])
    assert restored["valid"] and restored["cells"][1]["value"] is None, restored
    client.call("undo_document", **doc)
    assert math.isclose(width(), 46)
    check_deliverables(46)
    check_broken_drawing_reference(client, doc)

    path = str(directory / "Clamp Table.FCStd")
    client.call("save_document_as", **doc, path=path)
    close_document(client, doc["document_id"])
    doc["document_id"] = client.call("open_document", path=path)["document_id"]
    assert math.isclose(width(), 46)
    model.update(doc)
    page.update(doc)
    check_deliverables(46)
    client.call("save_document", **doc)
    close_document(client, doc["document_id"])
