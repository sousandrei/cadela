import math
from collections import Counter
from pathlib import Path
from struct import iter_unpack, unpack_from

from .client import Client, close_document


def interchange_workflow(
    client: Client, directory: Path, plate: tuple[str, str]
) -> None:
    document, pocket = plate
    body = next(
        item["object_id"]
        for item in client.call("list_objects", document_id=document)["objects"]
        if item["type_id"] == "PartDesign::Body"
    )
    offset = {"x": 12, "y": -7, "z": 3}
    client.call(
        "set_object_placement",
        document_id=document,
        object_id=body,
        translation_mm=offset,
    )

    step = directory / "Plate Round Trip.STP"
    stl = directory / "Plate Mesh.stl"
    exported_step = client.call(
        "export_step", document_id=document, object_id=pocket, path=str(step)
    )
    assert exported_step["size_bytes"] == step.stat().st_size
    saved_step = step.read_bytes()
    repeat = client.request(
        "tools/call",
        {
            "name": "export_step",
            "arguments": {
                "document_id": document,
                "object_id": pocket,
                "path": str(step),
            },
        },
    )
    assert repeat.get("isError") and "file_exists" in repeat["content"][0]["text"], (
        repeat
    )
    assert step.read_bytes() == saved_step

    imported_document = client.call("create_document", label="STEP Round Trip")[
        "document_id"
    ]
    malformed = directory / "Invalid.step"
    malformed.write_text("Not a STEP file.", encoding="utf-8")
    failed_import = client.request(
        "tools/call",
        {
            "name": "import_step",
            "arguments": {"document_id": imported_document, "path": str(malformed)},
        },
    )
    assert failed_import.get("isError"), failed_import
    assert not client.call("list_objects", document_id=imported_document)["objects"]
    imported = client.call("import_step", document_id=imported_document, path=str(step))
    assert imported["solid_count"] == 1, imported
    dimensions = client.call(
        "measure_object", document_id=imported_document, object_id=imported["object_id"]
    )
    assert math.isclose(
        dimensions["volume_mm3"], (600 - 9 * math.pi) * 5, abs_tol=1e-5
    ), dimensions
    for axis, extent in zip("xyz", (30, 20, 5), strict=True):
        assert math.isclose(
            dimensions["bounds_mm"]["minimum"][axis], offset[axis], abs_tol=1e-7
        ), dimensions
        assert math.isclose(
            dimensions["bounds_mm"]["size"][axis], extent, abs_tol=1e-7
        ), dimensions
    client.call("undo_document", document_id=imported_document)
    assert not client.call("list_objects", document_id=imported_document)["objects"]
    client.call("redo_document", document_id=imported_document)

    mesh = client.call(
        "export_stl",
        document_id=document,
        object_id=pocket,
        path=str(stl),
        linear_deflection_mm=0.1,
        angular_deflection_deg=15,
    )
    data = stl.read_bytes()
    assert mesh["closed"] and mesh["size_bytes"] == len(data), mesh
    assert mesh["triangle_count"] == unpack_from("<I", data, 80)[0] > 12, mesh
    edges = Counter()
    for facet in iter_unpack("<12fH", data[84:]):
        vertices = (facet[3:6], facet[6:9], facet[9:12])
        for start, end in zip(vertices, vertices[1:] + vertices[:1], strict=True):
            assert start != end, vertices
            edges[tuple(sorted((start, end)))] += 1
    assert edges and set(edges.values()) == {2}, (
        "STL contains open or non-manifold edges"
    )

    client.call(
        "save_document_as",
        document_id=imported_document,
        path=str(directory / "STEP Round Trip.FCStd"),
    )
    close_document(client, imported_document)
    client.call("save_document", document_id=document)
