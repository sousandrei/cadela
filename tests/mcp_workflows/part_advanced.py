import math
from pathlib import Path

from .client import Client


def _document(client: Client, label: str) -> dict[str, str]:
    return {"document_id": client.call("create_document", label=label)["document_id"]}


def _box(client: Client, doc: dict[str, str]) -> str:
    return client.call(
        "create_part_primitive",
        **doc,
        primitive={"kind": "box", "length_mm": 20, "width_mm": 10, "height_mm": 8},
    )["object_id"]


def _solid_volume(client: Client, doc: dict[str, str], obj: str) -> float:
    assert client.call("inspect_shape", **doc, object_id=obj)["valid"]
    return client.call("measure_object", **doc, object_id=obj)["volume_mm3"]


def _sketch(
    client: Client,
    doc: dict[str, str],
    plane: str,
    points: list[tuple[int, int]],
    *,
    offset: int = 0,
    closed: bool = True,
) -> str:
    sketch = client.call("create_part_sketch", **doc, plane=plane, offset_mm=offset)
    client.call(
        "add_sketch_geometry",
        **doc,
        sketch_id=sketch["object_id"],
        geometry=[
            {"kind": "line", "start": {"x": x1, "y": y1}, "end": {"x": x2, "y": y2}}
            for (x1, y1), (x2, y2) in zip(
                points, points[1:] + (points[:1] if closed else [])
            )
        ],
    )
    return sketch["object_id"]


def imported_finishing_workflow(client: Client, directory: Path) -> None:
    fixture_doc = _document(client, "Finishing Fixture")
    fixture = client.call(
        "finish_shape_edges",
        **fixture_doc,
        object_id=_box(client, fixture_doc),
        operation="fillet",
        edges=["Edge1"],
        size_mm=1,
    )["object_id"]
    assert _solid_volume(client, fixture_doc, fixture) < 1600
    source_path = str(directory / "Filleted Fixture.step")
    client.call("export_step", **fixture_doc, object_id=fixture, path=source_path)

    doc = _document(client, "Imported Finishing")
    imported = client.call("import_step", **doc, path=source_path)["object_id"]
    faces = client.call("list_subelements", **doc, object_id=imported, kind="face")
    curved = [face["name"] for face in faces["subelements"] if not face["planar"]]
    assert len(curved) == 1, faces
    healed = client.call("defeature_shape", **doc, object_id=imported, faces=curved)[
        "object_id"
    ]
    assert math.isclose(_solid_volume(client, doc, healed), 1600)
    chamfer = client.call(
        "finish_shape_edges",
        **doc,
        object_id=healed,
        operation="chamfer",
        edges=["Edge1"],
        size_mm=0.5,
    )["object_id"]
    assert 1590 < _solid_volume(client, doc, chamfer) < 1600
    spatial = client.call(
        "offset_shape",
        **doc,
        object_id=healed,
        kind="spatial",
        distance_mm=1,
        join="intersection",
    )["object_id"]
    assert math.isclose(_solid_volume(client, doc, spatial), 22 * 12 * 10)
    path = str(directory / "Finished.step")
    client.call("export_step", **doc, object_id=chamfer, path=path)
    reopened = client.call("import_step", **doc, path=path)["object_id"]
    assert math.isclose(
        _solid_volume(client, doc, reopened), _solid_volume(client, doc, chamfer)
    )

    profile = _sketch(client, doc, "xy", [(0, 0), (10, 0), (10, 6), (0, 6)])
    planar = client.call(
        "offset_shape",
        **doc,
        object_id=profile,
        kind="planar",
        distance_mm=1,
        join="intersection",
    )["object_id"]
    inspected = client.call("inspect_shape", **doc, object_id=planar)
    assert inspected["valid"] and inspected["solids"] == 0, inspected
    size = client.call("measure_object", **doc, object_id=planar)["bounds_mm"]["size"]
    assert math.isclose(size["x"], 12) and math.isclose(size["y"], 8), size
    for scratch in (doc, fixture_doc):
        assert client.call("discard_document", **scratch)["state"] == "closed"


def part_construction_workflow(client: Client, directory: Path) -> None:
    doc = _document(client, "Standalone Construction")
    square = _sketch(client, doc, "xy", [(-2, -2), (2, -2), (2, 2), (-2, 2)])
    top = _sketch(client, doc, "xy", [(-1, -1), (1, -1), (1, 1), (-1, 1)], offset=9)
    loft = client.call("loft_part", **doc, profile_ids=[square, top], ruled=True)[
        "object_id"
    ]
    assert math.isclose(_solid_volume(client, doc, loft), 84)
    spine = _sketch(client, doc, "xz", [(0, 0), (0, 9)], closed=False)
    for path_edges in ({}, {"path_edges": ["Edge1"]}):
        sweep = client.call(
            "sweep_part", **doc, profile_ids=[square], path_id=spine, **path_edges
        )["object_id"]
        assert math.isclose(_solid_volume(client, doc, sweep), 144)

    a, b = _box(client, doc), _box(client, doc)
    client.call(
        "set_object_placement",
        **doc,
        object_id=b,
        translation_mm={"x": 5, "y": 0, "z": 0},
    )
    fragments = client.call("boolean_fragments", **doc, object_ids=[a, b])["object_id"]
    inspected = client.call("inspect_shape", **doc, object_id=fragments)
    assert inspected["valid"] and inspected["solids"] == 3, inspected
    for i in range(3):
        part = client.call(
            "filter_compound", **doc, object_id=fragments, child_indices=[i]
        )["object_id"]
        volume = _solid_volume(client, doc, part)
        if math.isclose(volume, 1200):
            break
    else:
        raise AssertionError("The overlap fragment was not found.")
    path = str(directory / "Overlap.brep")
    client.call("export_brep", **doc, object_id=part, path=path)
    imported = client.call("import_brep", **doc, path=path)["objects"][0]["object_id"]
    assert math.isclose(_solid_volume(client, doc, imported), 1200)
    bounds = client.call("measure_object", **doc, object_id=imported)["bounds_mm"]
    assert math.isclose(bounds["minimum"]["x"], 5), bounds
    assert math.isclose(bounds["size"]["x"], 15), bounds
    assert client.call("discard_document", **doc)["state"] == "closed"
