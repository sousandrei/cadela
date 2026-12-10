import argparse
import json
import math
import os
import re
import subprocess
from collections import Counter
from contextlib import suppress
from pathlib import Path
from queue import Empty, Queue
from struct import iter_unpack, unpack_from
from tempfile import TemporaryDirectory
from threading import Thread
from time import monotonic, sleep
from typing import IO, Any

LEGACY = "2025-11-25"
MODERN = "2026-07-28"


class Client:
    def __init__(self, process: subprocess.Popen[str], version: str) -> None:
        if process.stdin is None or process.stdout is None:
            raise RuntimeError("Cadela stdio was not captured.")
        self.input = process.stdin
        self.version = version
        self.client_info = {"name": "cadela-smoke", "version": "0.1.0"}
        self.request_id = 0
        self.replies: Queue[str] = Queue()
        Thread(target=self._read, args=(process.stdout,), daemon=True).start()

    def _read(self, stream: IO[str]) -> None:
        for line in stream:
            self.replies.put(line)
        self.replies.put("")

    def request(
        self, method: str, params: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        self.request_id += 1
        message: dict[str, Any] = {
            "jsonrpc": "2.0",
            "id": self.request_id,
            "method": method,
        }
        if self.version == MODERN:
            params = {
                "_meta": {
                    "io.modelcontextprotocol/protocolVersion": self.version,
                    "io.modelcontextprotocol/clientInfo": self.client_info,
                    "io.modelcontextprotocol/clientCapabilities": {},
                },
                **(params or {}),
            }
        if params is not None:
            message["params"] = params
        self._send(message)
        try:
            line = self.replies.get(timeout=45)
        except Empty as error:
            raise RuntimeError(
                f"Cadela did not answer {method} in 45 seconds."
            ) from error
        if not line:
            raise RuntimeError(f"Cadela closed stdout while handling {method}.")
        reply = json.loads(line)
        if reply.get("id") != self.request_id or "error" in reply:
            raise RuntimeError(f"Unexpected {method} response: {reply}")
        return reply["result"]

    def _send(self, message: dict[str, Any]) -> None:
        self.input.write(json.dumps(message) + "\n")
        self.input.flush()

    def initialize(self) -> None:
        if self.version == MODERN:
            self.request("server/discover")
            return
        result = self.request(
            "initialize",
            {
                "protocolVersion": self.version,
                "capabilities": {},
                "clientInfo": self.client_info,
            },
        )
        if result["protocolVersion"] != self.version:
            raise RuntimeError(
                f"Unexpected protocol version: {result['protocolVersion']}"
            )
        self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def tools(self) -> list[dict[str, Any]]:
        return sorted(
            self.request("tools/list")["tools"], key=lambda tool: tool["name"]
        )

    def call(self, name: str, /, **arguments: Any) -> dict[str, Any]:
        reply = self.request("tools/call", {"name": name, "arguments": arguments})
        if reply.get("isError"):
            raise RuntimeError(f"{name}: {reply['content']}")
        return reply["structuredContent"]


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


def close_document(client: Client, document_id: str) -> None:
    response = client.call("close_document", document_id=document_id)
    assert response == {"document_id": document_id, "state": "close_requested"}, (
        response
    )
    deadline = monotonic() + 5
    while monotonic() < deadline:
        documents = client.call("list_documents")["documents"]
        if all(doc["document_id"] != document_id for doc in documents):
            return
        sleep(0.1)
    raise RuntimeError(f"FreeCAD did not close the saved document {document_id!r}.")


def document_workflow(client: Client, directory: Path) -> None:
    first = client.call("create_document", label="History A")["document_id"]
    second = client.call("create_document", label="History B")["document_id"]
    for document_id in (first, second):
        client.call(
            "create_box", document_id=document_id, length_mm=3, width_mm=4, height_mm=5
        )
    assert client.call("get_document")["document_id"] == second
    initial = client.call("get_document", document_id=first)
    assert initial["modified"] and initial["undo_count"] > 0, initial
    unchanged = client.call("list_objects", document_id=second)

    undone = client.call("undo_document", document_id=first)
    assert undone["undo_count"] == initial["undo_count"] - 1, undone
    assert undone["redo_count"] == initial["redo_count"] + 1, undone
    assert client.call("list_objects", document_id=first)["objects"] == []
    assert client.call("get_document")["document_id"] == second

    redone = client.call("redo_document", document_id=first)
    assert redone["undo_count"] == initial["undo_count"], redone
    assert redone["redo_count"] == initial["redo_count"], redone
    assert len(client.call("list_objects", document_id=first)["objects"]) == 1
    assert client.call("list_objects", document_id=second) == unchanged

    activated = client.call("activate_document", document_id=first)
    assert activated["active"] and client.call("get_document")["document_id"] == first
    client.call(
        "save_document_as", document_id=first, path=str(directory / "History A.FCStd")
    )
    assert client.call("get_document", document_id=first)["modified"] is False
    assert client.call("undo_document", document_id=first)["modified"] is True
    client.call("redo_document", document_id=first)
    client.call("save_document", document_id=first)
    close_document(client, first)
    assert client.call("list_objects", document_id=second) == unchanged
    first_path = str(directory / "History A.FCStd")
    reopened = client.call("open_document", path=first_path)["document_id"]
    client.call(
        "create_box", document_id=reopened, length_mm=9, width_mm=9, height_mm=9
    )
    assert client.call("get_document", document_id=reopened)["modified"]
    closed = client.call("discard_document", document_id=reopened)
    assert closed == {"document_id": reopened, "state": "closed"}, closed
    assert client.call("get_document", document_id=second)["modified"]
    assert client.call("list_objects", document_id=second) == unchanged
    reopened = client.call("open_document", path=first_path)["document_id"]
    assert len(client.call("list_objects", document_id=reopened)["objects"]) == 1
    close_document(client, reopened)
    client.call(
        "save_document_as", document_id=second, path=str(directory / "History B.FCStd")
    )
    close_document(client, second)


def viewport_workflow(client: Client, directory: Path, plate: tuple[str, str]) -> None:
    document = client.call("create_document", label="Viewport Checks")["document_id"]
    box = client.call(
        "create_box", document_id=document, length_mm=30, width_mm=20, height_mm=5
    )
    target = {"document_id": document, "object_id": box["object_id"]}
    position = {"x": 40, "y": -10, "z": 2}
    rotation = {"yaw": 90, "pitch": 0, "roll": 0}
    placement = client.call(
        "set_object_placement", **target, translation_mm=position, rotation_deg=rotation
    )
    assert placement["changed"], placement
    repeated = client.call(
        "set_object_placement", **target, translation_mm=position, rotation_deg=rotation
    )
    assert not repeated["changed"], repeated
    client.call("undo_document", document_id=document)
    original = client.call("inspect_object", **target, property_names=[])
    assert original["placement"]["translation_mm"] == {"x": 0, "y": 0, "z": 0}, original
    client.call("redo_document", document_id=document)
    bounds = client.call("measure_object", **target)["bounds_mm"]
    assert all(
        math.isclose(bounds["size"][axis], size)
        for axis, size in zip("xyz", (20, 30, 5), strict=True)
    ), bounds
    assert math.isclose(bounds["minimum"]["x"], 20), bounds

    hidden = client.call("set_object_visibility", **target, visible=False)
    assert hidden["changed"] and not hidden["visible"], hidden
    inspection = client.call("inspect_object", **target, property_names=[])
    assert inspection["visible"] is False, inspection
    assert inspection["placement"]["translation_mm"] == position, inspection
    visible = client.call("set_object_visibility", **target, visible=True)
    assert visible["changed"] and visible["visible"], visible

    plate_document, plate_object = plate
    plate_selection = client.call(
        "set_selection",
        document_id=plate_document,
        targets=[{"object_id": plate_object}],
    )
    picked = client.call(
        "set_selection",
        document_id=document,
        targets=[{"object_id": box["object_id"], "subelement": "Face1"}],
    )
    assert picked["selection"][0]["subelements"] == ["Face1"], picked
    rejected = client.request(
        "tools/call",
        {
            "name": "set_selection",
            "arguments": {
                "document_id": document,
                "targets": [{"object_id": box["object_id"], "subelement": "Face99999"}],
            },
        },
    )
    assert rejected.get("isError"), rejected
    assert "subelement_not_found" in rejected["content"][0]["text"], rejected
    assert client.call("get_selection", document_id=document) == picked
    face = client.call("measure_subelement", **target, subelement="Face1")
    assert face["kind"] == "face" and math.isclose(face["area_mm2"], 100), face
    edge = client.call("measure_subelement", **target, subelement="Edge1")
    assert edge["kind"] == "edge" and math.isclose(edge["length_mm"], 5), edge
    cleared = client.call("clear_selection", document_id=document)
    assert not cleared["selection"], cleared
    assert client.call("get_selection", document_id=plate_document) == plate_selection

    top = client.call("set_view_orientation", document_id=document, orientation="top")
    assert top == {"document_id": document, "orientation": "top"}, top
    capture = {
        "name": "capture_view",
        "arguments": {"document_id": document, "width": 320, "height": 240},
    }
    client.call("fit_view", document_id=document)
    top_view = client.request("tools/call", capture)
    isometric = client.call(
        "set_view_orientation", document_id=document, orientation="isometric"
    )
    assert isometric == {"document_id": document, "orientation": "isometric"}, isometric
    client.call("fit_view", document_id=document)
    screenshot = client.request("tools/call", capture)
    assert not screenshot.get("isError"), screenshot
    metadata = screenshot["structuredContent"]
    assert (metadata["width"], metadata["height"]) == (320, 240), metadata
    top_png, isometric_png = (
        next(
            item["data"]
            for item in reply["content"]
            if item["type"] == "image" and item["mimeType"] == "image/png"
        )
        for reply in (top_view, screenshot)
    )
    assert top_png != isometric_png
    client.call(
        "save_document_as",
        document_id=document,
        path=str(directory / "Viewport Checks.FCStd"),
    )
    close_document(client, document)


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


def part_design_workflow(client: Client, directory: Path) -> None:
    document = client.call("create_document", label="Mounting Plate")["document_id"]
    body = client.call("create_body", document_id=document)["object_id"]
    args = {"document_id": document, "body_id": body}
    profile = client.call("create_rectangle_sketch", **args, width_mm=60, height_mm=30)
    pad = client.call(
        "pad_sketch", **args, sketch_id=profile["object_id"], thickness_mm=8
    )
    faces = client.call(
        "list_subelements",
        document_id=document,
        object_id=pad["object_id"],
        kind="face",
    )
    top = next(
        face
        for face in faces["subelements"]
        if face["planar"] and face["normal"]["z"] > 0.99
    )
    hole = client.call(
        "create_sketch",
        **args,
        support={"object_id": pad["object_id"], "face": top["name"]},
    )
    placement = client.call(
        "inspect_object",
        document_id=document,
        object_id=hole["object_id"],
        property_names=[],
    )["placement"]
    offset, yaw = (
        placement["translation_mm"],
        math.radians(placement["rotation_deg"]["yaw"]),
    )
    x, y = 12 - offset["x"], 15 - offset["y"]
    center = {
        "x": x * math.cos(yaw) + y * math.sin(yaw),
        "y": -x * math.sin(yaw) + y * math.cos(yaw),
    }
    client.call(
        "add_sketch_geometry",
        document_id=document,
        sketch_id=hole["object_id"],
        geometry=[{"kind": "circle", "center": center, "radius_mm": 2}],
    )
    pocket = client.call(
        "pocket_sketch", **args, sketch_id=hole["object_id"], depth_mm=3
    )
    assert pocket["depth_mm"] == 3, pocket

    def volume(object_id: str) -> float:
        return client.call("measure_object", document_id=document, object_id=object_id)[
            "volume_mm3"
        ]

    full_volume, hole_volume = 60 * 30 * 8, math.pi * 4 * 3
    assert math.isclose(
        volume(pocket["object_id"]), full_volume - hole_volume, abs_tol=1e-5
    ), pocket
    pattern = client.call(
        "linear_pattern",
        **args,
        feature_id=pocket["object_id"],
        axis="x",
        spacing_mm=16,
        occurrences=3,
    )
    pattern_id = pattern["object_id"]
    assert math.isclose(
        volume(pattern_id), full_volume - 3 * hole_volume, abs_tol=1e-5
    ), pattern

    def hole_centers() -> list[float]:
        faces = client.call(
            "list_subelements", document_id=document, object_id=pattern_id, kind="face"
        )["subelements"]
        return sorted(
            round(face["center_mm"]["x"], 6) for face in faces if not face["planar"]
        )

    assert hole_centers() == [12, 28, 44]
    client.call(
        "set_property",
        document_id=document,
        object_id=pattern_id,
        property_name=pattern["spacing_property"],
        value=18 if pattern["spacing_property"] == "Offset" else 36,
    )
    recomputed = client.call("recompute_document", document_id=document)
    assert recomputed["failure_count"] == 0 and not recomputed["error"], recomputed
    assert hole_centers() == [12, 30, 48]

    def corner_edge(object_id: str, x: float, y: float) -> str:
        edges = client.call(
            "list_subelements", document_id=document, object_id=object_id, kind="edge"
        )["subelements"]
        return next(
            edge["name"]
            for edge in edges
            if abs(edge["center_mm"]["x"] - x) < 1e-6
            and abs(edge["center_mm"]["y"] - y) < 1e-6
            and math.isclose(edge["length_mm"], 8)
        )

    chamfer = client.call(
        "chamfer_edges",
        **args,
        base_id=pattern_id,
        edges=[corner_edge(pattern_id, 0, 0)],
        size_mm=1,
    )
    chamfer_id = chamfer["object_id"]
    assert volume(chamfer_id) < volume(pattern_id)
    fillet = client.call(
        "fillet_edges",
        **args,
        base_id=chamfer_id,
        edges=[corner_edge(chamfer_id, 60, 30)],
        radius_mm=0.8,
    )
    assert volume(fillet["object_id"]) < volume(chamfer_id)
    history = client.call("inspect_body", **args)
    assert history["tip_id"] == fillet["object_id"], history
    assert [feature["object_id"] for feature in history["features"]] == [
        item["object_id"]
        for item in (profile, pad, hole, pocket, pattern, chamfer, fillet)
    ], history
    client.call(
        "save_document_as",
        document_id=document,
        path=str(directory / "Mounting Plate.FCStd"),
    )
    close_document(client, document)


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


def components_workflow(client: Client, directory: Path) -> None:
    source = client.call("create_document", label="Component Sources")["document_id"]
    bracket = client.call("create_body", document_id=source, label="Bracket")[
        "object_id"
    ]
    profile = client.call(
        "create_sketch", document_id=source, body_id=bracket, plane="xy"
    )["object_id"]
    corners = [
        {"x": x, "y": y}
        for x, y in ((0, 0), (20, 0), (20, 4), (4, 4), (4, 12), (0, 12))
    ]
    client.call(
        "add_sketch_geometry",
        document_id=source,
        sketch_id=profile,
        geometry=[
            {"kind": "line", "start": start, "end": end}
            for start, end in zip(corners, corners[1:] + corners[:1], strict=True)
        ],
    )
    pad = client.call(
        "pad_sketch",
        document_id=source,
        body_id=bracket,
        sketch_id=profile,
        thickness_mm=5,
    )
    spacer = client.call(
        "create_box", document_id=source, length_mm=5, width_mm=4, height_mm=5
    )["object_id"]
    client.call(
        "set_object_placement",
        document_id=source,
        object_id=spacer,
        translation_mm={"x": 100, "y": 0, "z": 0},
    )
    client.call(
        "save_document_as",
        document_id=source,
        path=str(directory / "Component Sources.FCStd"),
    )

    assembly = client.call("create_document", label="Bracket Assembly")["document_id"]
    client.call(
        "save_document_as",
        document_id=assembly,
        path=str(directory / "Bracket Assembly.FCStd"),
    )
    first = client.call(
        "create_linked_component",
        document_id=assembly,
        source_document_id=source,
        source_object_id=bracket,
        label="Bracket",
    )
    second = client.call(
        "create_linked_component",
        document_id=assembly,
        source_document_id=source,
        source_object_id=spacer,
        label="Spacer",
    )
    assert (
        first["source"]["document_id"] == source
        and first["source"]["object_id"] == bracket
    ), first
    assert (
        second["source"]["document_id"] == source
        and second["source"]["object_id"] == spacer
    ), second
    assert not second["inherits_source_placement"], second

    def move_and_measure(x: float) -> dict[str, Any]:
        client.call(
            "set_object_placement",
            document_id=assembly,
            object_id=second["object_id"],
            translation_mm={"x": x, "y": 0, "z": 0},
        )
        return client.call(
            "measure_clearance",
            document_id=assembly,
            first_object_id=first["object_id"],
            second_object_id=second["object_id"],
        )

    gap = move_and_measure(25)
    assert gap["status"] == "separated" and math.isclose(gap["clearance_mm"], 5), gap
    assert math.isclose(gap["closest_points_mm"]["first"]["x"], 20), gap
    farther = move_and_measure(28)
    assert farther["status"] == "separated" and math.isclose(
        farther["clearance_mm"], 8
    ), farther
    touching = move_and_measure(20)
    assert touching["status"] == "touching" and touching["clearance_mm"] == 0, touching
    overlap = move_and_measure(18)
    assert overlap["status"] == "overlapping" and math.isclose(
        overlap["overlap_volume_mm3"], 40
    ), overlap

    inspected = client.call(
        "inspect_linked_component", document_id=assembly, object_id=second["object_id"]
    )
    assert inspected["source"]["object_id"] == spacer, inspected
    assert inspected["placement"]["translation_mm"]["x"] == 18, inspected
    original = client.call(
        "inspect_object", document_id=source, object_id=spacer, property_names=[]
    )
    assert original["placement"]["translation_mm"]["x"] == 100, original
    client.call(
        "set_property",
        document_id=source,
        object_id=pad["object_id"],
        property_name="Length",
        value=4,
    )
    report = client.call("recompute_document", document_id=assembly)
    assert report["failure_count"] == 0 and not report["error"], report
    updated = client.call(
        "measure_clearance",
        document_id=assembly,
        first_object_id=first["object_id"],
        second_object_id=second["object_id"],
    )
    assert updated["status"] == "overlapping" and math.isclose(
        updated["overlap_volume_mm3"], 32
    ), updated
    assert math.isclose(move_and_measure(28)["clearance_mm"], 8)

    client.call("save_document", document_id=assembly)
    close_document(client, assembly)
    client.call("save_document", document_id=source)
    close_document(client, source)


def rotational_workflow(client: Client, directory: Path) -> None:
    document = client.call("create_document", label="Threaded Bottle")["document_id"]
    doc = {"document_id": document}
    bottle = client.call("create_body", **doc, label="Rounded Bottle")["object_id"]
    cap = client.call("create_body", **doc, label="Screw Lid")["object_id"]

    def point(coords: tuple[float, float]) -> dict[str, float]:
        return {"x": coords[0], "y": coords[1]}

    def line(start: tuple[float, float], end: tuple[float, float]) -> dict[str, Any]:
        return {"kind": "line", "start": point(start), "end": point(end)}

    def polygon(*points: tuple[float, float]) -> list[dict[str, Any]]:
        return [
            line(start, end)
            for start, end in zip(points, (*points[1:], points[0]), strict=True)
        ]

    def profile(
        tool: str, body: str, geometry: list[dict[str, Any]], **parameters: Any
    ) -> str:
        target = {**doc, "body_id": body}
        sketch = client.call("create_sketch", **target, plane="xz")["object_id"]
        client.call("add_sketch_geometry", **doc, sketch_id=sketch, geometry=geometry)
        feature = client.call(tool, **target, sketch_id=sketch, axis="z", **parameters)
        assert feature["sketch_id"] == sketch and feature["axis"] == "z", feature
        assert client.call("inspect_body", **target)["tip_id"] == feature["object_id"]
        return feature["object_id"]

    def volume(feature: str) -> float:
        return client.call("measure_object", **doc, object_id=feature)["volume_mm3"]

    arc_offset = 10 / math.sqrt(2)
    outer = profile(
        "revolve_sketch",
        bottle,
        [
            line((0, 0), (10, 0)),
            {
                "kind": "arc",
                "start": point((10, 0)),
                "through": point((10 + arc_offset, 10 - arc_offset)),
                "end": point((20, 10)),
            },
            line((20, 10), (20, 65)),
            {
                "kind": "arc",
                "start": point((20, 65)),
                "through": point((10 + arc_offset, 65 + arc_offset)),
                "end": point((10, 75)),
            },
            line((10, 75), (10, 83)),
            line((10, 83), (0, 83)),
            line((0, 83), (0, 0)),
        ],
        angle_deg=360,
    )
    hollow = profile(
        "groove_sketch",
        bottle,
        polygon((0, 3), (16, 3), (17, 12), (17, 64), (8, 73), (8, 85), (0, 85)),
        angle_deg=360,
    )
    assert 0 < volume(hollow) < volume(outer)
    threaded_bottle = profile(
        "additive_helix",
        bottle,
        polygon((9.75, 76), (11, 76.3), (11, 76.7), (9.75, 77)),
        pitch_mm=2.5,
        height_mm=5.5,
    )
    assert volume(threaded_bottle) > volume(hollow)

    cap_blank = profile(
        "revolve_sketch",
        cap,
        polygon((10.25, 75.2), (13, 75.2), (13, 86.5), (0, 86.5), (0, 84), (10.25, 84)),
        angle_deg=360,
    )
    threaded_cap = profile(
        "subtractive_helix",
        cap,
        polygon((9.5, 75.8), (11.4, 76.1), (11.4, 76.9), (9.5, 77.2)),
        pitch_mm=2.5,
        height_mm=5.5,
    )
    assert 0 < volume(threaded_cap) < volume(cap_blank)
    faces = client.call("list_subelements", **doc, object_id=threaded_cap, kind="face")
    top = next(
        face["name"]
        for face in faces["subelements"]
        if face["planar"] and math.isclose(face["center_mm"]["z"], 86.5)
    )
    grip = client.call(
        "create_sketch",
        **doc,
        body_id=cap,
        support={"object_id": threaded_cap, "face": top},
    )["object_id"]
    placement = client.call("inspect_object", **doc, object_id=grip, property_names=[])[
        "placement"
    ]
    offset, yaw = (
        placement["translation_mm"],
        math.radians(placement["rotation_deg"]["yaw"]),
    )
    x, y = 13.3 - offset["x"], -offset["y"]
    center = {
        "x": x * math.cos(yaw) + y * math.sin(yaw),
        "y": -x * math.sin(yaw) + y * math.cos(yaw),
    }
    client.call(
        "add_sketch_geometry",
        **doc,
        sketch_id=grip,
        geometry=[{"kind": "circle", "center": center, "radius_mm": 1.35}],
    )
    pocket = client.call(
        "pocket_sketch", **doc, body_id=cap, sketch_id=grip, depth_mm=9
    )["object_id"]
    fluted = client.call(
        "polar_pattern",
        **doc,
        body_id=cap,
        feature_id=pocket,
        axis="z",
        angle_deg=360,
        occurrences=12,
    )
    assert fluted["occurrences"] == 12, fluted
    pattern = fluted["object_id"]

    def top_area(feature: str) -> float:
        faces = client.call("list_subelements", **doc, object_id=feature, kind="face")
        return sum(
            face["area_mm2"]
            for face in faces["subelements"]
            if face["planar"] and math.isclose(face["center_mm"]["z"], 86.5)
        )

    grip_area = top_area(threaded_cap) - top_area(pocket)
    patterned_area = top_area(threaded_cap) - top_area(pattern)
    assert grip_area > 0 and math.isclose(
        patterned_area, 12 * grip_area, abs_tol=1e-4
    ), (patterned_area, grip_area)
    clearance = client.call(
        "measure_clearance",
        **doc,
        first_object_id=threaded_bottle,
        second_object_id=pattern,
    )
    assert clearance["status"] in ("separated", "touching"), clearance
    assert clearance["overlap_volume_mm3"] == 0, clearance
    client.call("undo_document", **doc)
    assert client.call("inspect_body", **doc, body_id=cap)["tip_id"] == pocket
    client.call("redo_document", **doc)
    assert client.call("inspect_body", **doc, body_id=cap)["tip_id"] == pattern
    report = client.call("recompute_document", **doc)
    assert report["failure_count"] == 0 and not report["error"], report
    client.call(
        "save_document_as", **doc, path=str(directory / "Threaded Bottle.FCStd")
    )
    close_document(client, document)


def clamp_jaw_workflow(
    client: Client,
    directory: Path,
    *,
    analyze: bool = False,
    machine: bool = False,
    analyze_assembly: bool = False,
) -> None:
    document = client.call("create_document", label="Guided Clamp Jaw")["document_id"]
    doc = {"document_id": document}
    body = client.call("create_body", **doc, label="Clamp Jaw")["object_id"]
    target = {**doc, "body_id": body}
    bottom = client.call("create_datum_plane", **target, plane="xy")["object_id"]
    top = client.call("create_datum_plane", **target, plane="xy", offset_mm=12)[
        "object_id"
    ]
    center = client.call("create_datum_plane", **target, plane="yz", offset_mm=20)[
        "object_id"
    ]
    axis = client.call(
        "create_datum_axis", **target, axis="z", offset_mm={"x": 20, "y": 12, "z": 0}
    )
    assert axis["type_id"] == "PartDesign::Line"
    jaw = client.call("create_rectangle_sketch", **target, width_mm=40, height_mm=24)[
        "object_id"
    ]
    client.call("attach_sketch", **doc, sketch_id=jaw, support={"object_id": bottom})
    client.call("set_named_parameter", **doc, alias="JawWidth", value=40, unit="mm")
    client.call(
        "bind_parameter",
        **doc,
        object_id=jaw,
        property_name="Constraints.Width",
        alias="JawWidth",
    )
    pad = client.call("pad_sketch", **target, sketch_id=jaw, thickness_mm=12)[
        "object_id"
    ]
    client.call(
        "set_profile_extent",
        **doc,
        object_id=pad,
        extent={"kind": "symmetric", "length_mm": 12},
    )
    symmetric = client.call("measure_object", **doc, object_id=pad)["bounds_mm"]
    assert math.isclose(symmetric["minimum"]["z"], -6, abs_tol=1e-6), symmetric
    client.call(
        "set_profile_extent",
        **doc,
        object_id=pad,
        extent={"kind": "up_to_face", "support": {"object_id": top}},
    )
    bounds = client.call("measure_object", **doc, object_id=pad)["bounds_mm"]
    assert math.isclose(bounds["maximum"]["z"], 12, abs_tol=1e-6), bounds
    holes = client.call("create_sketch", **target, plane="xy")["object_id"]
    client.call("attach_sketch", **doc, sketch_id=holes, support={"object_id": top})
    client.call(
        "add_sketch_geometry",
        **doc,
        sketch_id=holes,
        geometry=[{"kind": "circle", "center": {"x": 8, "y": 12}, "radius_mm": 2}],
    )
    client.call(
        "add_sketch_constraints",
        **doc,
        sketch_id=holes,
        constraints=[
            {
                "kind": "distance_x",
                "first": {"point": "origin"},
                "second": {"point": "center", "geometry_index": 0},
                "name": "HoleOffset",
                "value_mm": 8,
            }
        ],
    )
    client.call("set_named_parameter", **doc, alias="FirstHole", value=8, unit="mm")
    client.call(
        "bind_parameter",
        **doc,
        object_id=holes,
        property_name="Constraints.HoleOffset",
        alias="FirstHole",
    )
    hole = client.call(
        "create_hole",
        **target,
        sketch_id=holes,
        diameter_mm=4,
        recess={"kind": "counterbore", "diameter_mm": 8, "depth_mm": 3},
    )["object_id"]
    mirror = client.call("mirror_feature", **target, feature_id=hole, datum_id=center)[
        "object_id"
    ]
    measured = client.call("measure_object", **doc, object_id=mirror)
    removed = (40 * 24 * 12) - measured["volume_mm3"]
    assert math.isclose(
        removed, 2 * math.pi * (2**2 * 12 + (4**2 - 2**2) * 3), abs_tol=1e-5
    ), measured
    other = client.call("create_body", **doc, label="Shared Reference")["object_id"]
    binders = []
    for kind in ("shape", "subshape"):
        binder = client.call(
            "create_shape_binder",
            **doc,
            body_id=other,
            support={"object_id": mirror},
            kind=kind,
        )
        assert client.call("inspect_shape", **doc, object_id=binder["object_id"])[
            "valid"
        ]
        binders.append(binder["object_id"])
    assert client.call("set_body_tip", **target, feature_id=hole)["tip_id"] == hole
    for binder_id in binders:
        assert client.call("inspect_shape", **doc, object_id=binder_id)["valid"]
    client.call("undo_document", **doc)
    assert client.call("inspect_body", **target)["tip_id"] == mirror
    guide = client.call("create_sketch", **doc, body_id=other, plane="xy")["object_id"]
    guide_target = {**doc, "sketch_id": guide}
    client.call(
        "add_sketch_geometry",
        **guide_target,
        geometry=[{"kind": "line", "start": {"x": 1, "y": 1}, "end": {"x": 3, "y": 2}}],
    )
    client.call(
        "move_sketch_point",
        **guide_target,
        geometry_index=0,
        point="end",
        x_mm=4,
        y_mm=3,
    )
    client.call(
        "set_sketch_element_mode",
        **guide_target,
        mode={"kind": "construction", "geometry_index": 0, "enabled": True},
    )
    fem_run = None
    if analyze:
        faces = client.call("list_subelements", **doc, object_id=mirror, kind="face")[
            "subelements"
        ]
        end_faces = [
            face for face in faces if face["normal"] and abs(face["normal"]["x"]) > 0.99
        ]
        fixed = min(end_faces, key=lambda face: face["center_mm"]["x"])
        loaded = max(end_faces, key=lambda face: face["center_mm"]["x"])
        setup = client.call(
            "create_fem_analysis",
            **doc,
            object_id=mirror,
            material=FEM_STEEL,
            max_element_size_mm=5,
            boundaries=[
                {"kind": "fixed", "face": fixed["name"]},
                {"kind": "pressure", "face": loaded["name"], "pressure_mpa": 1},
            ],
        )
        fem_run = start_fem_run(client, doc, setup["analysis_id"])
    cam_job = clamp_cam_workflow(client, directory, doc, mirror) if machine else None
    assembly_run = clamp_fem_assembly(client, doc, body) if analyze_assembly else None
    client.call("set_named_parameter", **doc, alias="JawWidth", value=46, unit="mm")
    if assembly_run is not None:
        assert client.call("inspect_fem_run", **doc, run_id=assembly_run)["stale"]
    if cam_job is not None:
        assert client.call("inspect_cam_job", **cam_job)["stale"]
        response = client.request(
            "tools/call",
            {
                "name": "postprocess_cam_job",
                "arguments": {
                    **cam_job,
                    "postprocessor": "linuxcnc",
                    "units": "mm",
                    "path": str(directory / "Stale Clamp.ngc"),
                },
            },
        )
        assert response["isError"] and not (directory / "Stale Clamp.ngc").exists(), (
            response
        )
    if fem_run is not None:
        assert client.call("inspect_fem_run", **doc, run_id=fem_run["run_id"])["stale"]
    client.call("set_named_parameter", **doc, alias="FirstHole", value=10, unit="mm")
    resized = client.call("measure_object", **doc, object_id=mirror)
    assert math.isclose(resized["bounds_mm"]["size"]["x"], 46), resized
    state = client.call("inspect_sketch", **doc, sketch_id=holes)
    assert (
        next(item for item in state["constraints"] if item["name"] == "HoleOffset")[
            "value"
        ]
        == 10
    ), state
    client.call("undo_document", **doc)
    path = str(directory / "Guided Clamp Jaw.FCStd")
    client.call("save_document_as", **doc, path=path)
    close_document(client, document)
    reopened = client.call("open_document", path=path)["document_id"]
    assert client.call("recompute_document", document_id=reopened)["failure_count"] == 0
    assert (
        client.call("inspect_body", document_id=reopened, body_id=body)["tip_id"]
        == mirror
    )
    if analyze_assembly:
        client.call("discard_document", document_id=reopened)
    else:
        close_document(client, reopened)


def clamp_cam_workflow(
    client: Client, directory: Path, doc: dict[str, str], object_id: str
) -> dict[str, str]:
    faces = client.call("list_subelements", **doc, object_id=object_id, kind="face")[
        "subelements"
    ]
    top = max(
        (face for face in faces if face["normal"] and face["normal"]["z"] > 0.99),
        key=lambda face: face["center_mm"]["z"],
    )
    pockets = [
        face
        for face in faces
        if face["normal"]
        and face["normal"]["z"] > 0.99
        and math.isclose(face["center_mm"]["z"], 9, abs_tol=0.01)
    ]
    drills = [
        face
        for face in faces
        if not face["planar"]
        and face["axis"]
        and abs(face["axis"]["z"]) > 0.99
        and math.isclose(face["center_mm"]["z"], 4.5, abs_tol=0.01)
    ]
    assert len(pockets) == len(drills) == 2, faces
    origin = [2, 3, 12]
    rotation = 10
    job = client.call(
        "create_cam_job",
        **doc,
        object_id=object_id,
        origin_mm=origin,
        rotation_deg=rotation,
        stock_side_mm=1,
        stock_top_mm=1,
        safe_above_stock_mm=3,
        clearance_above_stock_mm=5,
    )
    target = {**doc, "job_id": job["job_id"]}
    assert job["origin_mm"] == origin and job["rotation_deg"] == rotation, job
    stock = job["stock_bounds_mm"]
    assert math.isclose(stock["minimum"][2], -12) and math.isclose(
        stock["maximum"][2], 1
    ), stock
    theta = math.radians(rotation)
    assert math.isclose(
        stock["maximum"][0] - stock["minimum"][0],
        40 * math.cos(theta) + 24 * math.sin(theta) + 2,
    ), stock

    def tool(kind: str, number: int, diameter: float) -> str:
        report = client.call(
            "add_cam_tool",
            **target,
            kind=kind,
            tool_number=number,
            diameter_mm=diameter,
            cut_length_mm=15,
            length_mm=45,
            feed_mm_min=200,
            plunge_mm_min=80,
            rapid_mm_min=1000,
            spindle_rpm=4000,
        )
        assert report["feed_mm_min"] == 200 and report["plunge_mm_min"] == 80, report
        return report["tool_id"]

    mill, drill = tool("end_mill", 1, 1.5), tool("drill", 2, 4)
    operations: dict[str, str] = {}
    for kind, cutter, geometry, start, finish, step in (
        ("face", mill, [], 1, 0, 1),
        ("pocket", mill, pockets, 0, -3, 1),
        ("drill", drill, drills, 0, -12, None),
        ("profile", mill, [top], 0, -12, 2),
    ):
        settings = {"step_down_mm": step} if step is not None else {}
        op = client.call(
            "set_cam_operation",
            **target,
            tool_id=cutter,
            kind=kind,
            faces=[face["name"] for face in geometry],
            start_z_mm=start,
            final_z_mm=finish,
            **settings,
        )
        operations[kind] = op["operation_id"]
    order = [operations[kind] for kind in ("face", "drill", "pocket", "profile")]
    client.call("order_cam_operations", **target, operation_ids=order)
    current = client.call("generate_cam_paths", **target)
    assert (
        not current["stale"]
        and [op["operation_id"] for op in current["operations"]] == order
    ), current
    for operation in current["operations"]:
        preview = client.call(
            "inspect_cam_path", **target, operation_id=operation["operation_id"]
        )
        assert (
            preview["total"] > 4
            and preview["bounds_mm"]
            and not preview["operation"]["stale"]
        ), preview
        assert preview["moves"][0]["coordinates_mm"]["Z"] == 6, preview
        assert preview["bounds_mm"]["minimum"][2] <= operation["final_z_mm"] + 1e-4, (
            preview
        )
        if operation["kind"] == "drill":
            assert all(
                math.isclose(move["feed_mm_min"], 80)
                for move in preview["moves"]
                if move["code"] == "G81"
            ), preview
            holes = [
                move["coordinates_mm"]
                for move in preview["moves"]
                if move["code"] == "G81"
            ]
            expected = []
            for face in drills:
                x = face["center_mm"]["x"] - origin[0]
                y = face["center_mm"]["y"] - origin[1]
                expected.append(
                    (
                        x * math.cos(theta) + y * math.sin(theta),
                        -x * math.sin(theta) + y * math.cos(theta),
                    )
                )
            assert len(holes) == 2 and all(hole["R"] == 4 for hole in holes), holes
            for hole, (x, y) in zip(
                sorted(holes, key=lambda hole: hole["X"]), sorted(expected), strict=True
            ):
                assert math.dist((hole["X"], hole["Y"]), (x, y)) < 0.001, holes

    for units, code, name in (("mm", "G21", "Metric"), ("inch", "G20", "Imperial")):
        path = directory / f"Clamp {name}.ngc"
        program = client.call(
            "postprocess_cam_job",
            **target,
            postprocessor="linuxcnc",
            units=units,
            path=str(path),
        )
        gcode = path.read_text(encoding="utf-8")
        lines = gcode.splitlines()
        moves = [line for line in lines if not line.startswith("(")]
        assert code in moves and any("M6 T2" in line for line in moves), gcode[:1000]
        assert (
            program["size_bytes"] == path.stat().st_size
            and program["operation_count"] == 4
        )
        operation_order = [
            next(
                index
                for index, line in enumerate(lines)
                if re.fullmatch(rf"\({kind}\d*\)", line)
            )
            for kind in ("Face", "Drill", "Pocket", "Profile")
        ]
        assert operation_order == sorted(operation_order), gcode[:1000]
        if units == "mm":
            assert any(re.search(r"\bF200(?:\.0+)?\b", line) for line in moves), gcode[
                :1000
            ]
    print(
        "CAM: four clamp operations, rotated G54 setup, drill positions, safe moves, and both post units verified."
    )
    return target


def clamp_fem_assembly(client: Client, doc: dict[str, str], jaw: str) -> str:
    faces = client.call("list_subelements", **doc, object_id=jaw, kind="face")[
        "subelements"
    ]
    ends = [
        face for face in faces if face["normal"] and abs(face["normal"]["x"]) > 0.99
    ]
    joint = min(ends, key=lambda face: face["center_mm"]["x"])
    load = max(ends, key=lambda face: face["center_mm"]["x"])
    frame = client.call("create_box", **doc, length_mm=12, width_mm=24, height_mm=12)[
        "object_id"
    ]
    client.call(
        "set_object_placement",
        **doc,
        object_id=frame,
        translation_mm={
            "x": joint["center_mm"]["x"] - 12.001,
            "y": joint["center_mm"]["y"] - 12,
            "z": joint["center_mm"]["z"] - 6,
        },
    )
    steel = {"kind": "values", "properties": FEM_STEEL}
    cards = client.call("list_materials", query="Steel")["materials"]
    card = next(
        (
            item
            for item in cards
            if item["density_kg_m3"]
            and item["youngs_modulus_mpa"]
            and item["poisson_ratio"] is not None
        ),
        None,
    )
    frame_material = (
        {"kind": "card", "material_uuid": card["material_uuid"]} if card else steel
    )
    dependent = {"object_id": jaw, "face": joint["name"]}
    setup = client.call(
        "create_multipart_fem_analysis",
        **doc,
        max_element_size_mm=5,
        regions=[
            {"object_id": frame, "material": frame_material},
            {"object_id": jaw, "material": steel},
        ],
        boundaries=[
            {"object_id": frame, "boundary": {"kind": "fixed", "face": "Face1"}},
            {
                "object_id": jaw,
                "boundary": {
                    "kind": "force",
                    "face": load["name"],
                    "direction_element": load["name"],
                    "force_n": 100,
                    "reversed": True,
                },
            },
        ],
        interfaces=[
            {
                "kind": "tie",
                "dependent": dependent,
                "independent": {"object_id": frame, "face": "Face2"},
                "tolerance_mm": 0.05,
            },
        ],
        mesh_regions=[{"target": dependent, "element_size_mm": 3}],
    )
    run = start_fem_run(client, doc, setup["analysis_id"])
    support = next(
        item
        for item in run["result"]["reactions"]
        if item["node_set"].startswith("FIXED")
    )
    assert math.isclose(support["force_n"][0], -100, rel_tol=1e-4), support
    print("FEM clamp jaw and frame transferred the 100 N load.")
    return run["run_id"]


def cam_setup_workflow(client: Client, directory: Path) -> None:
    doc = {
        "document_id": client.call("create_document", label="Two CAM Setups")[
            "document_id"
        ]
    }
    source = client.call("create_box", **doc, length_mm=40, width_mm=20, height_mm=10)[
        "object_id"
    ]
    for x in (10, 30):
        cylinder = client.call(
            "create_part_primitive",
            **doc,
            primitive={"kind": "cylinder", "radius_mm": 2, "height_mm": 10},
        )["object_id"]
        client.call(
            "set_object_placement",
            **doc,
            object_id=cylinder,
            translation_mm={"x": x, "y": 10, "z": 0},
        )
        source = client.call(
            "boolean_shapes", **doc, base_id=source, tool_id=cylinder, operation="cut"
        )["object_id"]
    faces = client.call("list_subelements", **doc, object_id=source, kind="face")[
        "subelements"
    ]
    holes = sorted(
        (
            face
            for face in faces
            if not face["planar"] and face["axis"] and abs(face["axis"]["z"]) > 0.99
        ),
        key=lambda face: face["center_mm"]["x"],
    )
    assert len(holes) == 2, faces
    settings = {
        "stock_side_mm": 0,
        "stock_top_mm": 1,
        "safe_above_stock_mm": 3,
        "clearance_above_stock_mm": 5,
        "max_spindle_rpm": 6000,
    }
    job = client.call(
        "create_cam_job", **doc, object_id=source, origin_mm=[0, 0, 10], **settings
    )
    first = {**doc, "job_id": job["job_id"]}
    library = client.call("list_cam_tool_assets", kind="toolbit", store="builtin")
    drill_asset = next(
        asset for asset in library["asset_ids"] if asset.casefold() == "5mm_drill"
    )
    tool = client.call(
        "add_cam_tool",
        **first,
        kind="drill",
        tool_number=2,
        diameter_mm=4,
        cut_length_mm=15,
        length_mm=40,
        feed_mm_min=150,
        plunge_mm_min=75,
        rapid_mm_min=1000,
        spindle_rpm=4000,
        tool_asset_id=drill_asset,
    )
    bit_file = directory / "Reusable Drill.fctb"
    exported_bit = client.call(
        "export_cam_tool_bit", **first, tool_id=tool["tool_id"], path=str(bit_file)
    )
    assert exported_bit["size_bytes"] == bit_file.stat().st_size
    assert json.loads(bit_file.read_text(encoding="utf-8"))["shape-type"] == "Drill"

    def drill(
        target: dict[str, str], tool_id: str, face: str, start: int, final: int
    ) -> str:
        return client.call(
            "set_cam_operation",
            **target,
            kind="drill",
            faces=[face],
            tool_id=tool_id,
            start_z_mm=start,
            final_z_mm=final,
        )["operation_id"]

    op = drill(first, tool["tool_id"], holes[0]["name"], 1, -10)
    client.call("generate_cam_paths", **first)
    prior = client.call("simulate_cam_stock", **first)
    assert math.isclose(prior["removed_volume_mm3"], math.pi * 4 * 11, rel_tol=1e-5), (
        prior
    )
    fixture = client.call("create_box", **doc, length_mm=2, width_mm=3, height_mm=2)[
        "object_id"
    ]
    client.call(
        "set_object_placement",
        **doc,
        object_id=fixture,
        translation_mm={"x": -5, "y": 0, "z": 0},
    )
    setup = client.call(
        "create_cam_job",
        **doc,
        object_id=source,
        origin_mm=[0, 20, 0],
        work_offset="G55",
        flip_z=True,
        stock_object_id=prior["stock_object_id"],
        template_job_id=first["job_id"],
        fixture_ids=[fixture],
        **settings,
    )
    second = {**doc, "job_id": setup["job_id"]}
    assert setup["work_offset"] == "G55" and setup["flip_z"], setup
    assert setup["stock_object_id"] == prior["stock_object_id"] and setup[
        "fixture_ids"
    ] == [fixture]
    (copied_tool,) = setup["tools"]
    assert (
        copied_tool["tool_id"] != tool["tool_id"] and copied_tool["tool_number"] == 2
    ), setup
    other_op = drill(second, copied_tool["tool_id"], holes[1]["name"], 0, -10)
    client.call("generate_cam_paths", **second)
    final = client.call("simulate_cam_stock", **second)
    assert math.isclose(
        final["input_volume_mm3"], prior["remaining_volume_mm3"], rel_tol=1e-8
    ), final
    assert math.isclose(final["removed_volume_mm3"], math.pi * 4 * 10, rel_tol=1e-5), (
        final
    )
    for target, operation, offset in ((first, op, "G54"), (second, other_op, "G55")):
        path = directory / f"Setup {offset}.ngc"
        result = client.call(
            "postprocess_cam_job",
            **target,
            path=str(path),
            units="mm",
            postprocessor="linuxcnc",
            operation_ids=[operation],
        )
        program = path.read_text(encoding="utf-8").splitlines()
        assert offset in program and result["operation_count"] == 1, program
        assert any("M6 T2" in line for line in program), program
    client.call(
        "set_object_placement",
        **doc,
        object_id=fixture,
        translation_mm={"x": 1, "y": 1, "z": 1},
    )
    result = client.request(
        "tools/call", {"name": "generate_cam_paths", "arguments": second}
    )
    assert (
        result["isError"] and "cam_fixture_interference" in result["content"][0]["text"]
    ), result
    client.call(
        "set_object_placement",
        **doc,
        object_id=fixture,
        translation_mm={"x": -5, "y": 0, "z": 0},
    )
    client.call(
        "configure_cam_setup",
        **first,
        origin_mm=[0, 0, 10],
        work_offset="G54",
        **{**settings, "stock_top_mm": 2},
    )
    assert client.call("inspect_cam_job", **second)["stale"]
    rejected = client.request(
        "tools/call", {"name": "generate_cam_paths", "arguments": second}
    )
    assert (
        rejected["isError"] and "preceding setup" in rejected["content"][0]["text"]
    ), rejected
    new_stock = client.call("inspect_cam_job", **first)["stock_bounds_mm"]
    assert math.isclose(new_stock["maximum"][2], 2), new_stock
    client.call("save_document_as", **doc, path=str(directory / "Two CAM Setups.FCStd"))
    close_document(client, doc["document_id"])
    print(
        "CAM verified G54 and flipped G55, reusable tooling, simulated stock carryover, and stale stock rejection."
    )


FEM_STEEL = {
    "name": "Steel",
    "density_kg_m3": 7850,
    "youngs_modulus_mpa": 210_000,
    "poisson_ratio": 0.3,
}


def start_fem_run(
    client: Client, doc: dict[str, str], analysis_id: str, **settings: Any
) -> dict[str, Any]:
    run = client.call("start_fem_analysis", **doc, analysis_id=analysis_id, **settings)
    assert run["state"] == "running" and run["phase"] == "meshing", run
    assert all(
        not entry["document_id"].startswith("CadelaFem")
        for entry in client.call("list_documents")["documents"]
    )
    deadline = monotonic() + 60
    while run["state"] == "running" and monotonic() < deadline:
        sleep(0.25)
        run = client.call("inspect_fem_run", **doc, run_id=run["run_id"])
    assert run["state"] == "completed" and not run["stale"], run
    return run


def multipart_fem_workflow(client: Client, directory: Path) -> None:
    doc = {
        "document_id": client.call("create_document", label="FEM Interfaces")[
            "document_id"
        ]
    }
    left = client.call("create_box", **doc, length_mm=20, width_mm=10, height_mm=10)[
        "object_id"
    ]
    source = client.call("create_box", **doc, length_mm=20, width_mm=10, height_mm=10)[
        "object_id"
    ]
    right = client.call(
        "create_linked_component",
        **doc,
        source_document_id=doc["document_id"],
        source_object_id=source,
    )["object_id"]
    target = {**doc, "object_id": right}
    client.call(
        "set_object_placement", **target, translation_mm={"x": 20.001, "y": 0, "z": 0}
    )

    def values(name: str, density: int, modulus: int) -> dict[str, Any]:
        return {
            "kind": "values",
            "properties": {
                "name": name,
                "density_kg_m3": density,
                "youngs_modulus_mpa": modulus,
                "poisson_ratio": 0.3,
            },
        }

    dependent, independent = (
        {"object_id": right, "face": "Face1"},
        {"object_id": left, "face": "Face2"},
    )
    expected_mm = 1000 * 20 / 100 * (1 / 200_000 + 1 / 70_000)
    for kind in ("tie", "contact"):
        contact = kind == "contact"
        interface = (
            {
                "kind": "contact",
                "normal_stiffness_mpa_per_mm": 10_000,
                "adjust_mm": 0.01,
            }
            if contact
            else {"kind": "tie", "tolerance_mm": 0.05}
        )
        boundaries: list[dict[str, Any]] = [
            {"object_id": left, "boundary": {"kind": "fixed", "face": "Face1"}},
            {
                "object_id": right,
                "boundary": {
                    "kind": "force",
                    "face": "Face2",
                    "force_n": 1000,
                    "direction_element": "Face2",
                    "reversed": contact,
                },
            },
        ]
        if contact:
            boundaries.extend(
                [
                    {
                        "object_id": right,
                        "boundary": {
                            "kind": "displacement",
                            "face": "Face3",
                            "y_mm": 0,
                        },
                    },
                    {
                        "object_id": right,
                        "boundary": {
                            "kind": "displacement",
                            "face": "Face5",
                            "z_mm": 0,
                        },
                    },
                ]
            )
        setup = client.call(
            "create_multipart_fem_analysis",
            **doc,
            regions=[
                {"object_id": left, "material": values("Steel", 7850, 200_000)},
                {"object_id": right, "material": values("Aluminum", 2700, 70_000)},
            ],
            max_element_size_mm=4,
            boundaries=boundaries,
            interfaces=[
                {**interface, "dependent": dependent, "independent": independent}
            ],
            mesh_regions=[{"target": dependent, "element_size_mm": 3}],
        )
        run = start_fem_run(client, doc, setup["analysis_id"])
        expected = expected_mm + (1000 / (100 * 10_000) if contact else 0)
        assert math.isclose(
            run["result"]["max_displacement_mm"], expected, rel_tol=0.06
        ), run
        support = next(
            item
            for item in run["result"]["reactions"]
            if item["node_set"].startswith("FIXED")
        )
        assert math.isclose(
            support["force_n"][0], 1000 if contact else -1000, rel_tol=1e-4
        ), support
        client.call(
            "set_object_placement",
            **target,
            translation_mm={"x": 20.002, "y": 0, "z": 0},
        )
        assert client.call("inspect_fem_run", **doc, run_id=run["run_id"])["stale"]
        client.call(
            "set_object_placement",
            **target,
            translation_mm={"x": 20.001, "y": 0, "z": 0},
        )
        print(
            f"FEM {kind}: displacement {run['result']['max_displacement_mm']:.6f} mm, support reaction 1000 N."
        )
    path = str(directory / "FEM Interfaces.FCStd")
    client.call("save_document_as", **doc, path=path)
    close_document(client, doc["document_id"])
    reopened = client.call("open_document", path=path)["document_id"]
    rerun = start_fem_run(client, {"document_id": reopened}, setup["analysis_id"])
    assert math.isclose(
        rerun["result"]["max_displacement_mm"], expected, rel_tol=0.06
    ), rerun
    client.call("discard_document", document_id=reopened)


def fem_workflow(client: Client, directory: Path) -> None:
    doc = {
        "document_id": client.call("create_document", label="FEM Cantilever")[
            "document_id"
        ]
    }
    beam = client.call("create_box", **doc, length_mm=100, width_mm=10, height_mm=10)[
        "object_id"
    ]
    setup = client.call(
        "create_fem_analysis",
        **doc,
        object_id=beam,
        material=FEM_STEEL,
        max_element_size_mm=5,
        boundaries=[
            {"kind": "fixed", "face": "Face1"},
            {
                "kind": "force",
                "face": "Face2",
                "direction_element": "Face6",
                "reversed": True,
                "force_n": 100,
            },
        ],
    )
    analysis_id = setup["analysis_id"]
    coarse = start_fem_run(client, doc, analysis_id)
    fine = start_fem_run(client, doc, analysis_id, max_element_size_mm=3)
    assert fine["mesh"]["volume_elements"] > coarse["mesh"]["volume_elements"], fine
    expected_mm = 100 * 100**3 / (3 * 210_000 * (10**4 / 12))
    for run in (coarse, fine):
        assert 0 < run["mesh"]["min_tetra_mean_ratio"] <= 1, run
        assert math.isclose(
            run["result"]["max_displacement_mm"], expected_mm, rel_tol=0.03
        ), run
        (reaction,) = run["result"]["reactions"]
        assert math.isclose(reaction["force_n"][2], 100, rel_tol=1e-5), reaction
        assert math.hypot(*reaction["force_n"][:2]) < 0.001, reaction
    assert math.isclose(
        fine["result"]["max_displacement_mm"],
        coarse["result"]["max_displacement_mm"],
        rel_tol=0.01,
    )
    run_id = fine["run_id"]
    page = client.call("read_fem_results", **doc, run_id=run_id, limit=3)
    assert page["total"] == fine["mesh"]["nodes"] and page["next_offset"] == 3, page
    assert len(page["nodes"]) == 3 and not page["stale"], page
    csv_path = directory / "Cantilever Results.csv"
    exported = client.call(
        "export_fem_results", **doc, run_id=run_id, path=str(csv_path)
    )
    assert exported["size_bytes"] == csv_path.stat().st_size and not exported["stale"]
    assert len(csv_path.read_text(encoding="utf-8").splitlines()) == page["total"] + 1
    canceled = client.call(
        "start_fem_analysis", **doc, analysis_id=analysis_id, max_element_size_mm=1
    )
    assert (
        client.call("cancel_fem_run", **doc, run_id=canceled["run_id"])["state"]
        == "canceled"
    )
    path = str(directory / "FEM Cantilever.FCStd")
    client.call("save_document_as", **doc, path=path)
    close_document(client, doc["document_id"])
    reopened = client.call("open_document", path=path)["document_id"]
    assert start_fem_run(client, {"document_id": reopened}, analysis_id)["result"]
    close_document(client, reopened)
    print(
        f"Static FEM: cantilever target {expected_mm:.6f} mm, "
        f"coarse {coarse['result']['max_displacement_mm']:.6f} mm, "
        f"fine {fine['result']['max_displacement_mm']:.6f} mm, support reaction 100 N."
    )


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


def advanced_design_workflow(client: Client, directory: Path) -> None:
    document = client.call("create_document", label="Hose Adapter")["document_id"]
    doc = {"document_id": document}

    def body(label: str) -> dict[str, str]:
        return {
            **doc,
            "body_id": client.call("create_body", **doc, label=label)["object_id"],
        }

    def point(x: float, y: float) -> dict[str, float]:
        return {"x": x, "y": y}

    def add_geometry(sketch_id: str, *geometry: dict[str, Any]) -> dict[str, Any]:
        return client.call(
            "add_sketch_geometry", **doc, sketch_id=sketch_id, geometry=geometry
        )["sketch"]

    def circle(x: float, y: float, radius: float) -> dict[str, Any]:
        return {"kind": "circle", "center": point(x, y), "radius_mm": radius}

    def line(x: float, y: float, end_x: float, end_y: float) -> dict[str, Any]:
        return {"kind": "line", "start": point(x, y), "end": point(end_x, end_y)}

    def centered_circle(target: dict[str, str], radius: float) -> str:
        return client.call(
            "create_circle_sketch",
            **target,
            center_x_mm=0,
            center_y_mm=0,
            diameter_mm=2 * radius,
        )["object_id"]

    def circle_section(target: dict[str, str], radius: float, z: float) -> str:
        datum = client.call("create_datum_plane", **target, plane="xy", offset_mm=z)[
            "object_id"
        ]
        sketch = centered_circle(target, radius)
        client.call(
            "attach_sketch", **doc, sketch_id=sketch, support={"object_id": datum}
        )
        return sketch

    def shape(object_id: str) -> dict[str, Any]:
        result = client.call("inspect_shape", **doc, object_id=object_id)
        assert result["valid"] and result["solids"] == 1, result
        return result

    def volume(object_id: str) -> float:
        return client.call("measure_object", **doc, object_id=object_id)["volume_mm3"]

    adapter = body("Angled Hose Adapter")
    flange_sketch = centered_circle(adapter, 15)
    client.call("pad_sketch", **adapter, sketch_id=flange_sketch, thickness_mm=5)
    bottom = circle_section(adapter, 10, 4)
    top = circle_section(adapter, 8, 28)
    replacement = circle_section(adapter, 8, 28)
    profiles = [bottom, top]
    loft = client.call("loft_profiles", **adapter, profile_ids=profiles)["object_id"]
    assert math.isclose(
        volume(loft),
        math.pi * (15**2 * 5 + (10**2 + 10 * 8 + 8**2) * 24 / 3 - 10**2),
        rel_tol=0.005,
    )

    path_id = client.call("create_sketch", **adapter, plane="xz")["object_id"]
    path = {**doc, "sketch_id": path_id}
    assert add_geometry(path_id, line(0, 0, 3, 35))["profile_status"] == "open"
    x_dimension = client.call(
        "add_sketch_constraints",
        **path,
        constraints=[
            {
                "kind": "coincident",
                "first": {"point": "start", "geometry_index": 0},
                "second": {"point": "origin"},
            },
            {
                "kind": "distance_x",
                "first": {"point": "origin"},
                "second": {"point": "end", "geometry_index": 0},
                "name": "Offset",
                "value_mm": 3,
            },
            {
                "kind": "distance_y",
                "first": {"point": "origin"},
                "second": {"point": "end", "geometry_index": 0},
                "name": "Rise",
                "value_mm": 35,
            },
        ],
    )["constraint_indices"][1]
    renamed = client.call(
        "name_sketch_constraint",
        **path,
        constraint_index=x_dimension,
        name="OutletOffset",
    )
    assert renamed["constraint"]["name"] == "OutletOffset" and renamed["changed"], (
        renamed
    )
    cutter = centered_circle(adapter, 4)
    sweep_args = {
        **adapter,
        "profile_id": cutter,
        "path_id": path_id,
        "subtractive": True,
    }
    passage = client.call("sweep_profile", **sweep_args)["object_id"]
    assert client.call("sweep_profile", **sweep_args, feature_id=passage)["updated"]
    assert math.isclose(
        volume(loft) - volume(passage), math.pi * 4**2 * 28, rel_tol=0.02
    )

    mounts = client.call("create_sketch", **adapter, plane="xy")["object_id"]
    add_geometry(mounts, circle(-12, 0, 1), circle(12, 0, 1))
    finished = client.call("pocket_through_all", **adapter, sketch_id=mounts)[
        "object_id"
    ]
    mounting_cut = volume(passage) - volume(finished)
    assert math.isclose(mounting_cut, 10 * math.pi, abs_tol=0.03), mounting_cut
    assert client.call(
        "loft_profiles", **adapter, profile_ids=[bottom, replacement], feature_id=loft
    )["updated"]
    assert client.call("inspect_body", **adapter)["tip_id"] == finished
    client.call(
        "set_sketch_constraint",
        **doc,
        sketch_id=replacement,
        name="Diameter",
        value=18,
        unit="mm",
    )
    client.call(
        "set_sketch_constraint", **path, name="OutletOffset", value=4, unit="mm"
    )
    assert client.call("recompute_document", **doc)["failure_count"] == 0
    shape(finished)
    faces = client.call("list_subelements", **doc, object_id=finished, kind="face")[
        "subelements"
    ]
    outlet = next(
        face
        for face in faces
        if face["planar"]
        and face["normal"]["z"] > 0.99
        and math.isclose(face["center_mm"]["z"], 28)
    )
    bore_area = math.pi * 9**2 - outlet["area_mm2"]
    bore_offset = -outlet["center_mm"]["x"] * outlet["area_mm2"] / bore_area
    assert math.isclose(bore_area, math.pi * 4**2, rel_tol=0.02), outlet
    assert math.isclose(bore_offset, 4 * (28 / 35), abs_tol=0.1), outlet
    assert 9 - bore_offset - math.sqrt(bore_area / math.pi) > 1.5, outlet
    saved_tip = volume(finished)

    loft_cutter = body("Subtractive Loft")
    stock = centered_circle(loft_cutter, 8)
    pad = client.call("pad_sketch", **loft_cutter, sketch_id=stock, thickness_mm=10)[
        "object_id"
    ]
    cut_profiles = [
        circle_section(loft_cutter, 2, 0),
        circle_section(loft_cutter, 3, 10),
    ]
    cut = client.call(
        "loft_profiles", **loft_cutter, profile_ids=cut_profiles, subtractive=True
    )
    assert math.isclose(
        volume(pad) - cut["volume_mm3"], math.pi * 10 * (4 + 6 + 9) / 3, rel_tol=1e-6
    )

    sweep_body = body("Guided Sweep")
    ellipse = client.call("create_sketch", **sweep_body, plane="xy")["object_id"]
    ellipse_state = add_geometry(
        ellipse,
        {
            "kind": "ellipse",
            "center": point(0, 0),
            "major_radius_mm": 4,
            "minor_radius_mm": 2,
            "angle_deg": 25,
        },
    )
    assert ellipse_state["profile_status"] == "closed" and math.isclose(
        ellipse_state["geometry"][0]["major_radius_mm"], 4
    )
    paths = []
    for x in (0, 8):
        spline = client.call("create_sketch", **sweep_body, plane="xz")["object_id"]
        inspected = add_geometry(
            spline,
            {
                "kind": "bspline",
                "points": [point(x, 0), point(x, 5), point(x, 10), point(x, 15)],
            },
        )
        assert (
            inspected["profile_status"] == "open"
            and inspected["geometry"][0]["spline_degree"] >= 1
        )
        paths.append(spline)
    guided_sweep = client.call(
        "sweep_profile",
        **sweep_body,
        profile_id=ellipse,
        path_id=paths[0],
        guide_id=paths[1],
    )
    assert math.isclose(
        guided_sweep["volume_mm3"], math.pi * 4 * 2 * 15, rel_tol=0.01
    ), guided_sweep
    loop = client.call("create_sketch", **sweep_body, plane="xy")["object_id"]
    closed_spline = add_geometry(
        loop,
        {
            "kind": "bspline",
            "closed": True,
            "points": [point(4, 0), point(0, 3), point(-4, 0), point(0, -3)],
        },
    )
    assert closed_spline["profile_status"] == "closed", closed_spline

    dress = body("Draft and Thickness")
    rect = client.call("create_rectangle_sketch", **dress, width_mm=40, height_mm=24)[
        "object_id"
    ]
    pad = client.call("pad_sketch", **dress, sketch_id=rect, thickness_mm=12)[
        "object_id"
    ]
    faces = client.call("list_subelements", **doc, object_id=pad, kind="face")[
        "subelements"
    ]
    side = next(face["name"] for face in faces if abs(face["normal"]["x"]) > 0.99)
    bottom_face = next(face["name"] for face in faces if face["normal"]["z"] < -0.99)
    top_face = next(face["name"] for face in faces if face["normal"]["z"] > 0.99)
    draft = client.call(
        "draft_faces",
        **dress,
        base_id=pad,
        faces=[side],
        neutral_face=bottom_face,
        angle_deg=3,
    )
    assert not math.isclose(draft["volume_mm3"], volume(pad), rel_tol=0.001)
    client.call("undo_document", **doc)
    shell_args = {**dress, "base_id": pad, "faces": [top_face]}
    shell = client.call("shell_thickness", **shell_args, thickness_mm=2)
    assert math.isclose(shell["volume_mm3"], 40 * 24 * 12 - 36 * 20 * 10, rel_tol=1e-6)
    updated = client.call(
        "shell_thickness", **shell_args, thickness_mm=3, feature_id=shell["object_id"]
    )
    assert updated["updated"] and updated["volume_mm3"] > shell["volume_mm3"]
    failed = client.request(
        "tools/call",
        {
            "name": "shell_thickness",
            "arguments": {
                **shell_args,
                "thickness_mm": 30,
                "feature_id": shell["object_id"],
            },
        },
    )
    assert failed["isError"] and math.isclose(
        volume(shell["object_id"]), updated["volume_mm3"]
    ), failed
    outward = client.call(
        "shell_thickness",
        **shell_args,
        thickness_mm=3,
        outward=True,
        feature_id=shell["object_id"],
    )
    bounds = client.call("measure_object", **doc, object_id=outward["object_id"])[
        "bounds_mm"
    ]
    assert math.isclose(bounds["size"]["x"], 46), bounds

    patterned = body("Mounting Grid")
    stock = centered_circle(patterned, 25)
    pad = client.call("pad_sketch", **patterned, sketch_id=stock, thickness_mm=5)[
        "object_id"
    ]
    hole_sketch = client.call("create_sketch", **patterned, plane="xy")["object_id"]
    add_geometry(hole_sketch, circle(4, 0, 1))
    hole = client.call("pocket_through_all", **patterned, sketch_id=hole_sketch)[
        "object_id"
    ]
    grid = client.call(
        "multi_transform",
        **patterned,
        feature_id=hole,
        steps=[
            {"kind": "linear", "axis": "x", "spacing_mm": 6, "occurrences": 3},
            {"kind": "linear", "axis": "y", "spacing_mm": 8, "occurrences": 2},
        ],
    )
    assert math.isclose(
        volume(pad) - grid["volume_mm3"], 6 * 5 * math.pi, abs_tol=1e-6
    ), grid
    client.call("undo_document", **doc)
    ring = client.call(
        "multi_transform",
        **patterned,
        feature_id=hole,
        steps=[
            {"kind": "linear", "axis": "x", "spacing_mm": 6, "occurrences": 2},
            {"kind": "polar", "axis": "z", "angle_deg": 360, "occurrences": 4},
        ],
    )
    assert math.isclose(
        volume(pad) - ring["volume_mm3"], 8 * 5 * math.pi, abs_tol=1e-6
    ), ring

    file = str(directory / "Hose Adapter.FCStd")
    client.call("save_document_as", **doc, path=file)
    close_document(client, document)
    doc["document_id"] = client.call("open_document", path=file)["document_id"]
    assert client.call("recompute_document", **doc)["failure_count"] == 0
    shape(finished)
    assert math.isclose(volume(finished), saved_tip, rel_tol=1e-8)
    assert math.isclose(volume(ring["object_id"]), ring["volume_mm3"], rel_tol=1e-8)
    close_document(client, doc["document_id"])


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


def body_revision_workflow(client: Client, directory: Path) -> None:
    document = client.call("create_document", label="Body Revision")["document_id"]
    doc = {"document_id": document}
    body = client.call("create_body", **doc)["object_id"]
    target = {"body_id": body}
    block = {"kind": "box", "length_mm": 20, "width_mm": 20, "height_mm": 10}
    base = client.call(
        "create_body_primitive", **doc, **target, mode="additive", primitive=block
    )["object_id"]
    cut = client.call(
        "create_body_primitive",
        **doc,
        **target,
        mode="subtractive",
        primitive={"kind": "cylinder", "radius_mm": 2, "height_mm": 10},
        position_mm={"x": 5, "y": 5, "z": 0},
    )["object_id"]
    frame = client.call(
        "create_body_datum",
        **doc,
        **target,
        kind="coordinate_system",
        position_mm={"x": 1, "y": 2, "z": 3},
    )
    assert frame["type_id"] == "PartDesign::CoordinateSystem"
    datum = frame["object_id"]

    def volume(object_id: str) -> float:
        return client.call("measure_object", **doc, object_id=object_id)["volume_mm3"]

    assert math.isclose(volume(body), 4000 - 40 * math.pi)
    client.call(
        "set_feature_suppressed", **doc, **target, feature_id=cut, suppressed=True
    )
    assert math.isclose(volume(body), 4000)
    client.call("undo_document", **doc)
    assert math.isclose(volume(body), 4000 - 40 * math.pi)
    client.call("set_body_tip", **doc, **target, feature_id=base)
    assert math.isclose(volume(body), 4000)
    client.call("set_body_tip", **doc, **target, feature_id=cut)
    state = client.call("reorder_body_feature", **doc, **target, feature_id=datum)
    assert [feature["object_id"] for feature in state["features"]] == [datum, base, cut]
    invalid = client.request(
        "tools/call",
        {
            "name": "reorder_body_feature",
            "arguments": {
                **doc,
                **target,
                "feature_id": cut,
            },
        },
    )
    assert invalid["isError"], invalid
    assert client.call("inspect_body", **doc, **target)["features"] == state["features"]
    assert math.isclose(volume(body), 4000 - 40 * math.pi)
    client.call("undo_document", **doc)
    assert (
        client.call("inspect_body", **doc, **target)["features"][-1]["object_id"]
        == datum
    )

    tool = client.call("create_body", **doc)["object_id"]
    client.call(
        "move_body_feature", **doc, **target, feature_id=datum, target_body_id=tool
    )
    assert (
        client.call("inspect_body", **doc, body_id=tool)["features"][0]["object_id"]
        == datum
    )
    client.call(
        "create_body_primitive",
        **doc,
        body_id=tool,
        mode="additive",
        primitive=block,
        position_mm={"x": 10, "y": 0, "z": 0},
    )
    combined = client.call(
        "boolean_body", **doc, **target, operation="fuse", tool_body_ids=[tool]
    )
    assert combined["type_id"] == "PartDesign::Boolean"
    clone = client.call("clone_body", **doc, source_id=body)["object_id"]
    assert math.isclose(volume(clone), 6000 - 40 * math.pi)
    client.call("set_property", **doc, object_id=base, property_name="Height", value=12)
    assert math.isclose(volume(clone), 6800 - 40 * math.pi)
    path = str(directory / "Body Revision.FCStd")
    client.call("save_document_as", **doc, path=path)
    close_document(client, document)
    doc["document_id"] = client.call("open_document", path=path)["document_id"]
    assert (
        client.call("inspect_body", **doc, **target)["tip_id"] == combined["object_id"]
    )
    assert math.isclose(volume(clone), 6800 - 40 * math.pi)
    close_document(client, doc["document_id"])


def part_design_26_3_workflow(client: Client) -> None:
    document = client.call("create_document", label="Part Design 26.3")["document_id"]
    doc = {"document_id": document}
    body = client.call("create_body", **doc)["object_id"]
    target = {**doc, "body_id": body}
    profile = client.call(
        "create_rectangle_sketch", **target, width_mm=30, height_mm=30
    )
    pad = client.call(
        "pad_sketch", **target, sketch_id=profile["object_id"], thickness_mm=10
    )["object_id"]
    client.call(
        "set_profile_extent",
        **doc,
        object_id=pad,
        extent={"kind": "two_sided", "length_mm": 7, "reverse_length_mm": 3},
    )
    bounds = client.call("measure_object", **doc, object_id=pad)["bounds_mm"]
    assert math.isclose(bounds["minimum"]["z"], -3)
    assert math.isclose(bounds["maximum"]["z"], 7)
    client.call("undo_document", **doc)
    client.call(
        "set_body_feature_option",
        **target,
        feature_id=pad,
        option={"kind": "start_offset_mm", "offset_mm": 3},
    )
    shape = client.call("measure_object", **doc, object_id=pad)
    assert math.isclose(shape["bounds_mm"]["minimum"]["z"], 3)
    datum = client.call(
        "create_body_datum",
        **target,
        kind="point",
        support={"object_id": pad, "subelement": "Vertex1"},
    )
    assert datum["type_id"] == "PartDesign::Point"
    client.call(
        "set_body_feature_option",
        **target,
        feature_id=pad,
        option={"kind": "profile_plane"},
    )
    path = client.call("create_sketch", **target, plane="xy")["object_id"]
    client.call(
        "add_sketch_geometry",
        **doc,
        sketch_id=path,
        geometry=[
            {"kind": "line", "start": {"x": 5, "y": 5}, "end": {"x": 15, "y": 5}}
        ],
    )
    seed = client.call(
        "create_body_primitive",
        **target,
        mode="subtractive",
        primitive={"kind": "cylinder", "height_mm": 10, "radius_mm": 2},
        position_mm={"x": 5, "y": 5, "z": 0},
    )["object_id"]

    def volume(object_id: str) -> float:
        return client.call("measure_object", **doc, object_id=object_id)["volume_mm3"]

    for spec, type_name, holes in (
        (
            {
                "kind": "points",
                "reference_id": path,
                "vertices": ["Vertex1", "Vertex2"],
            },
            "PointPattern",
            2,
        ),
        (
            {"kind": "path", "reference_id": path, "edge": "Edge1", "count": 3},
            "PathPattern",
            3,
        ),
    ):
        pattern = client.call(
            "create_body_pattern", **target, feature_id=seed, pattern=spec
        )
        assert pattern["type_id"] == f"PartDesign::{type_name}"
        assert math.isclose(volume(pattern["object_id"]), 9000 - holes * 40 * math.pi)
        client.call("undo_document", **doc)
    circular = client.call(
        "create_body_pattern",
        **target,
        feature_id=seed,
        pattern={
            "kind": "circular",
            "axis": "z",
            "circles": 1,
            "radial_distance_mm": 5,
            "tangential_distance_mm": 5,
            "start_at_shape": True,
        },
    )
    assert circular["type_id"] == "PartDesign::CircularPattern"
    assert client.call("inspect_shape", **doc, object_id=circular["object_id"])["valid"]
    client.call("undo_document", **doc)
    transformed = client.call(
        "multi_transform",
        **target,
        feature_id=seed,
        steps=[
            {"kind": "scale", "factor": 1.2, "occurrences": 2},
            {"kind": "linear", "axis": "x", "spacing_mm": 10, "occurrences": 2},
        ],
    )
    assert volume(transformed["object_id"]) < volume(seed)
    client.call("undo_document", **doc)
    faces = client.call("list_subelements", **doc, object_id=seed, kind="face")[
        "subelements"
    ]
    bore = next(face["name"] for face in faces if not face["planar"])
    healed = client.call("defeature_body", **target, base_id=seed, faces=[bore])
    assert math.isclose(volume(healed["object_id"]), 9000)
    client.call("discard_document", **doc)


def freecad_workflow(client: Client, directory: Path) -> None:
    status = client.call("get_status")
    assert status["addon"] == "missing", status
    for name in ("open_session", "connect_session", "list_documents"):
        reply = client.request("tools/call", {"name": name, "arguments": {}})
        assert reply["isError"] and "Ask the user" in reply["content"][0]["text"], reply
    assert not (directory / "profile").exists()
    installed = client.call("install_addon")
    assert installed["addon"] == "installed" and installed["changed"], installed
    assert not client.call("install_addon")["changed"]

    opened = client.call("open_session")
    session = opened["session"]
    try:
        assert opened["launched"], opened
        connected = client.call("connect_session")
        assert connected["session"]["pid"] == session["pid"], connected
        capabilities = client.call("inspect_capabilities")
        assert {"Part", "Sketcher"}.issubset(capabilities["available_modules"]), (
            capabilities
        )
        plate = plate_workflow(client, directory)
        document_workflow(client, directory)
        viewport_workflow(client, directory, plate)
        interchange_workflow(client, directory, plate)
        sketch_workflow(client, directory)
        sketch_refinement_workflow(client, directory)
        part_design_workflow(client, directory)
        body_revision_workflow(client, directory)
        if tuple(map(int, session["version"].split(".")[:2])) >= (26, 3):
            part_design_26_3_workflow(client)
        projection_and_deletion_workflow(client, directory)
        components_workflow(client, directory)
        rotational_workflow(client, directory)
        fem_dependencies = capabilities["dependency_executables"]
        run_fem = bool(
            capabilities["static_fem"]
            and fem_dependencies["gmsh"]
            and fem_dependencies["ccx"]
        )
        if run_fem:
            fem_workflow(client, directory)
            multipart_fem_workflow(client, directory)
        clamp_jaw_workflow(
            client,
            directory,
            analyze=run_fem,
            machine=capabilities["cam_milling"],
            analyze_assembly=run_fem,
        )
        if capabilities["cam_milling"]:
            cam_setup_workflow(client, directory)
        standalone_part_workflow(client, directory)
        native_assembly_workflow(client, directory)
        advanced_design_workflow(client, directory)
        spreadsheet_workflow(client, directory)
        assembly_mechanism_workflow(client, directory)
    except Exception:
        # The disposable profile may still contain dirty documents after a failed assertion.
        with suppress(Exception):
            for index, document in enumerate(
                client.call("list_documents")["documents"]
            ):
                with suppress(Exception):
                    client.call(
                        "save_document_as",
                        document_id=document["document_id"],
                        path=str(directory / f"Cleanup {index}.FCStd"),
                    )
        with suppress(Exception):
            client.call("close_session")
        raise
    closed = client.call("close_session")
    assert closed["state"] == "closed", closed
    print(
        f"FreeCAD {session['version']}: verified the threaded bottle, linked components and clearance, Part Design, sketch editing, document and viewport controls, and STEP/STL interchange."
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Exercise the Cadela MCP server over stdio."
    )
    executable = "cadela.exe" if os.name == "nt" else "cadela"
    parser.add_argument(
        "--binary", type=Path, default=Path("target/debug") / executable
    )
    parser.add_argument("--protocol", choices=(LEGACY, MODERN), default=LEGACY)
    parser.add_argument(
        "--catalog",
        action="store_true",
        help="Print tool definitions without opening FreeCAD.",
    )
    arguments = parser.parse_args()
    binary = arguments.binary.resolve(strict=True)

    with TemporaryDirectory(
        prefix="cadela-smoke-", ignore_cleanup_errors=True
    ) as temporary:
        directory = Path(temporary).resolve()
        process = subprocess.Popen(
            [str(binary), "--profile", str(directory / "profile")],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
            encoding="utf-8",
        )
        try:
            client = Client(process, arguments.protocol)
            client.initialize()
            catalog = client.tools()
            if arguments.catalog:
                print(json.dumps(catalog, indent=2, sort_keys=True))
            else:
                assert all(
                    tool["inputSchema"] and tool["outputSchema"] for tool in catalog
                )
                freecad_workflow(client, directory)
        finally:
            if process.stdin is not None:
                process.stdin.close()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
                raise
        if process.returncode:
            raise RuntimeError(f"Cadela exited with status {process.returncode}.")


if __name__ == "__main__":
    main()
