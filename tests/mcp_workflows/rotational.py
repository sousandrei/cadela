import math
from pathlib import Path
from typing import Any

from .client import Client, close_document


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
