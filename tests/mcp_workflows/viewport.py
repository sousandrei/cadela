import math
from pathlib import Path

from .client import Client, close_document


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
