import math
from pathlib import Path
from typing import Any

from .client import Client, close_document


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
