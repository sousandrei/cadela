import math
from pathlib import Path
from typing import Any

from .client import Client, close_document


def sketch_refinement_workflow(client: Client, directory: Path) -> None:
    document = client.call("create_document", label="Face Attachment")["document_id"]
    body = client.call("create_body", document_id=document)["object_id"]
    args = {"document_id": document, "body_id": body}
    profile = client.call("create_rectangle_sketch", **args, width_mm=40, height_mm=24)
    pad = client.call(
        "pad_sketch", **args, sketch_id=profile["object_id"], thickness_mm=8
    )
    pad_target = {"document_id": document, "object_id": pad["object_id"]}
    faces = client.call("list_subelements", **pad_target, kind="face", limit=2)
    assert faces["total"] == 6 and faces["next_offset"] == 2, faces
    rest = client.call("list_subelements", **pad_target, kind="face", offset=2)
    top = next(
        face
        for face in faces["subelements"] + rest["subelements"]
        if face["planar"] and face["normal"]["z"] > 0.99
    )
    assert math.isclose(top["center_mm"]["z"], 8), top
    bottom = next(
        face
        for face in faces["subelements"] + rest["subelements"]
        if face["planar"] and face["normal"]["z"] < -0.99
    )
    assert faces["coordinate_frame"] == "document"
    assert client.call(
        "resolve_subelement", **pad_target, kind="face", signature=top["signature"]
    )["candidates"] == [top["name"]]
    shape = client.call("inspect_shape", **pad_target, density_kg_m3=7800)
    assert shape["valid"] and shape["solids"] == 1
    assert math.isclose(shape["mass_kg"], 40 * 24 * 8 * 7800 / 1e9)
    edges = client.call("list_subelements", **pad_target, kind="edge")
    assert edges["total"] == 12 and edges["subelements"][0]["length_mm"] > 0, edges

    attached = client.call(
        "create_sketch",
        **args,
        support={
            "object_id": pad["object_id"],
            "face": top["name"],
            "signature": top["signature"],
        },
    )
    target = {"document_id": document, "sketch_id": attached["object_id"]}
    client.call(
        "add_sketch_geometry",
        **target,
        geometry=[{"kind": "line", "start": {"x": 1, "y": 1}, "end": {"x": 4, "y": 1}}],
    )
    added = client.call(
        "add_sketch_constraints",
        **target,
        constraints=[{"kind": "horizontal", "geometry_index": 0}],
    )
    client.call("set_property", **pad_target, property_name="Length", value=11)
    stale = client.call(
        "resolve_subelement", **pad_target, kind="face", signature=top["signature"]
    )
    assert stale["status"] == "missing" and not stale["candidates"], stale
    graph = client.call("inspect_document_dependencies", document_id=document)
    pad_node = next(
        node for node in graph["nodes"] if node["object_id"] == pad["object_id"]
    )
    assert {"document_id": document, "object_id": profile["object_id"]} in pad_node[
        "dependencies"
    ]
    undo_before = client.call("get_document", document_id=document)["undo_count"]
    rejected = client.request(
        "tools/call",
        {
            "name": "create_sketch",
            "arguments": {
                **args,
                "support": {
                    "object_id": pad["object_id"],
                    "face": top["name"],
                    "signature": top["signature"],
                },
            },
        },
    )
    assert (
        rejected["isError"] and "reference_stale" in rejected["content"][0]["text"]
    ), rejected
    assert (
        client.call("get_document", document_id=document)["undo_count"] == undo_before
    )
    placed = client.call(
        "measure_object", document_id=document, object_id=attached["object_id"]
    )
    assert math.isclose(placed["bounds_mm"]["minimum"]["z"], 11), placed

    removed = client.call(
        "remove_sketch_constraints", **target, indices=added["constraint_indices"]
    )
    assert removed["sketch"]["constraint_count"] == 0, removed
    removed = client.call("remove_sketch_geometry", **target, indices=[0])
    assert removed["sketch"]["geometry_count"] == 0, removed
    client.call("undo_document", document_id=document)
    assert client.call("inspect_sketch", **target)["geometry_count"] == 1
    path = str(directory / "Face Attachment.FCStd")
    client.call(
        "save_document_as",
        document_id=document,
        path=path,
    )
    close_document(client, document)
    reopened = client.call("open_document", path=path)["document_id"]
    preserved = client.call(
        "resolve_subelement",
        document_id=reopened,
        object_id=pad["object_id"],
        kind="face",
        signature=bottom["signature"],
    )
    assert preserved["status"] == "resolved", preserved
    close_document(client, reopened)


def projection_and_deletion_workflow(client: Client, directory: Path) -> None:
    document = client.call("create_document", label="Linked Sketch Reference")[
        "document_id"
    ]
    body = client.call("create_body", document_id=document)["object_id"]
    args = {"document_id": document, "body_id": body}
    rectangle = client.call(
        "create_rectangle_sketch", **args, width_mm=40, height_mm=24
    )
    pad = client.call(
        "pad_sketch", **args, sketch_id=rectangle["object_id"], thickness_mm=8
    )
    pad_target = {"document_id": document, "object_id": pad["object_id"]}
    faces = client.call("list_subelements", **pad_target, kind="face")["subelements"]
    top = next(
        face["name"] for face in faces if face["planar"] and face["normal"]["z"] > 0.99
    )
    edges = client.call("list_subelements", **pad_target, kind="edge")["subelements"]
    right = next(
        edge["name"]
        for edge in edges
        if math.isclose(edge["center_mm"]["x"], 40)
        and math.isclose(edge["center_mm"]["z"], 8)
        and math.isclose(edge["length_mm"], 24)
    )
    attached = client.call(
        "create_sketch", **args, support={"object_id": pad["object_id"], "face": top}
    )
    target = {"document_id": document, "sketch_id": attached["object_id"]}
    projected = client.call(
        "add_sketch_external_geometry",
        **target,
        source_id=pad["object_id"],
        subelement=right,
    )
    index = projected["external_indices"][0]
    assert index < -2, projected
    line = projected["sketch"]["external_geometry"][0]

    def line_geometry(
        reference: dict[str, Any],
    ) -> tuple[dict[str, float], float, float, float]:
        start, end = reference["start"], reference["end"]
        x, y = end["x"] - start["x"], end["y"] - start["y"]
        return start, x, y, math.hypot(x, y)

    start, dx, dy, length = line_geometry(line)
    center = {
        "x": start["x"] + dx / 2 - 4 * dy / length,
        "y": start["y"] + dy / 2 + 4 * dx / length,
    }
    client.call(
        "add_sketch_geometry",
        **target,
        geometry=[{"kind": "circle", "center": center, "radius_mm": 2}],
    )
    client.call(
        "add_sketch_constraints",
        **target,
        constraints=[
            {
                "kind": "distance_to_line",
                "point": {"geometry_index": 0, "point": "center"},
                "line_index": index,
                "name": "EdgeOffset",
                "value_mm": 4,
            },
            {
                "kind": "radius",
                "geometry_index": 0,
                "name": "HoleRadius",
                "value_mm": 2,
            },
        ],
    )
    client.call(
        "set_sketch_constraint",
        document_id=document,
        sketch_id=rectangle["object_id"],
        name="Width",
        value=50,
        unit="mm",
    )
    updated = client.call("inspect_sketch", **target)
    new_start, dx, dy, length = line_geometry(updated["external_geometry"][0])
    assert math.hypot(new_start["x"] - start["x"], new_start["y"] - start["y"]) > 9, (
        updated
    )
    new_center = updated["geometry"][0]["center"]
    distance = (
        abs(
            dx * (new_center["y"] - new_start["y"])
            - dy * (new_center["x"] - new_start["x"])
        )
        / length
    )
    assert math.isclose(distance, 4, abs_tol=1e-6), updated

    blocked = client.request(
        "tools/call", {"name": "delete_object", "arguments": pad_target}
    )
    assert (
        blocked.get("isError") and "object_in_use" in blocked["content"][0]["text"]
    ), blocked
    deleted = client.call(
        "delete_object", document_id=document, object_id=attached["object_id"]
    )
    assert all(
        item["object_id"] != deleted["object_id"]
        for item in client.call("inspect_body", **args)["features"]
    )
    client.call("undo_document", document_id=document)
    assert client.call("inspect_sketch", **target)["external_geometry_count"] == 1
    client.call(
        "save_document_as",
        document_id=document,
        path=str(directory / "Linked Sketch Reference.FCStd"),
    )
    close_document(client, document)
