import math
from pathlib import Path

from .client import Client, close_document


def sketch_workflow(client: Client, directory: Path) -> None:
    document = client.call("create_document", label="Editable Sketches")["document_id"]

    def point(x: float, y: float) -> dict[str, float]:
        return {"x": x, "y": y}

    def ref(index: int, name: str) -> dict[str, str | int]:
        return {"geometry_index": index, "point": name}

    for plane, normal in (("xz", "y"), ("yz", "x")):
        body = client.call("create_body", document_id=document)["object_id"]
        sketch = client.call(
            "create_sketch", document_id=document, body_id=body, plane=plane
        )
        assert sketch["solver_status"] == "empty", sketch
        added = client.call(
            "add_sketch_geometry",
            document_id=document,
            sketch_id=sketch["object_id"],
            geometry=[
                {"kind": "line", "start": point(0, 0), "end": point(4, 3)},
                {
                    "kind": "circle",
                    "center": point(2, 2),
                    "radius_mm": 1,
                    "construction": True,
                },
            ],
        )
        assert added["geometry_indices"] == [0, 1], added
        assert added["sketch"]["geometry"][1]["construction"], added
        size = client.call(
            "measure_object", document_id=document, object_id=sketch["object_id"]
        )["bounds_mm"]["size"]
        assert math.isclose(size[normal], 0, abs_tol=1e-7) and math.isclose(
            size["z"], 3
        ), size
        if plane == "xz":
            target = {"document_id": document, "sketch_id": sketch["object_id"]}
            client.call(
                "add_sketch_constraints",
                **target,
                constraints=[
                    {
                        "kind": "angle",
                        "geometry_index": 0,
                        "name": "Slope",
                        "value_deg": 36.87,
                    }
                ],
            )
            angle = client.call(
                "set_sketch_constraint", **target, name="Slope", value=45, unit="deg"
            )
            assert angle["constraint"]["unit"] == "deg" and math.isclose(
                angle["constraint"]["value"], 45
            ), angle

    body = client.call("create_body", document_id=document)["object_id"]
    slot = client.call(
        "create_sketch", document_id=document, body_id=body, plane="xy", label="Slot"
    )
    target = {"document_id": document, "sketch_id": slot["object_id"]}
    added = client.call(
        "add_sketch_geometry",
        **target,
        geometry=[
            {"kind": "line", "start": point(0, -3), "end": point(20, -3)},
            {
                "kind": "arc",
                "start": point(20, -3),
                "through": point(23, 0),
                "end": point(20, 3),
            },
            {"kind": "line", "start": point(20, 3), "end": point(0, 3)},
            {
                "kind": "arc",
                "start": point(0, 3),
                "through": point(-3, 0),
                "end": point(0, -3),
            },
        ],
    )
    assert added["geometry_indices"] == [0, 1, 2, 3], added
    assert added["sketch"]["degrees_of_freedom"] == 18, added
    constrained = client.call(
        "add_sketch_constraints",
        **target,
        constraints=[
            *(
                {
                    "kind": "tangent",
                    "first": ref(i, "end"),
                    "second": ref((i + 1) % 4, "start"),
                }
                for i in range(4)
            ),
            {"kind": "horizontal", "geometry_index": 0},
            {"kind": "equal", "first_index": 1, "second_index": 3},
            {
                "kind": "coincident",
                "first": ref(3, "center"),
                "second": {"point": "origin"},
            },
            {
                "kind": "distance_x",
                "first": ref(3, "center"),
                "second": ref(1, "center"),
                "name": "SlotLength",
                "value_mm": 20,
            },
            {
                "kind": "radius",
                "geometry_index": 1,
                "name": "SlotRadius",
                "value_mm": 3,
            },
        ],
    )["sketch"]
    assert (
        constrained["solver_status"] == "fully_constrained"
        and constrained["degrees_of_freedom"] == 0
    ), constrained
    conflicting = client.request(
        "tools/call",
        {
            "name": "add_sketch_constraints",
            "arguments": {
                **target,
                "constraints": [{"kind": "horizontal", "geometry_index": 0}],
            },
        },
    )
    assert conflicting.get("isError"), conflicting
    assert client.call("inspect_sketch", **target) == constrained

    pad = client.call("pad_sketch", **target, body_id=body, thickness_mm=5)
    solid = {"document_id": document, "object_id": pad["object_id"]}
    edited = client.call(
        "set_sketch_constraint", **target, name="SlotLength", value=26, unit="mm"
    )
    assert edited["changed"] and edited["constraint"]["value"] == 26, edited
    assert edited["sketch"]["degrees_of_freedom"] == 0, edited
    assert math.isclose(
        client.call("measure_object", **solid)["volume_mm3"],
        5 * (26 * 6 + 9 * math.pi),
        abs_tol=1e-5,
    )
    client.call("undo_document", document_id=document)
    restored = client.call("inspect_sketch", **target)
    assert (
        next(
            item["value"]
            for item in restored["constraints"]
            if item["name"] == "SlotLength"
        )
        == 20
    ), restored
    assert math.isclose(
        client.call("measure_object", **solid)["volume_mm3"],
        5 * (20 * 6 + 9 * math.pi),
        abs_tol=1e-5,
    )

    client.call(
        "save_document_as",
        document_id=document,
        path=str(directory / "Editable Sketches.FCStd"),
    )
    close_document(client, document)
