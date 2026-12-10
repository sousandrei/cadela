import math
from pathlib import Path
from typing import Any

from .client import Client, close_document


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
