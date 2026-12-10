import math
from pathlib import Path
from typing import Any

from .clamp import build_clamp_jaw
from .client import Client, close_document
from .fem import configure_clamp_fem, start_fem_run


def _call_error(client: Client, name: str, code: str, **args: Any) -> None:
    result = client.request("tools/call", {"name": name, "arguments": args})
    assert result["isError"] and code in result["content"][0]["text"], result


def _bore_faces(client: Client, doc: dict[str, str], obj: str) -> list[dict[str, Any]]:
    faces = client.call("list_subelements", **doc, object_id=obj, kind="face")[
        "subelements"
    ]
    bores = sorted(
        (
            face
            for face in faces
            if not face["planar"]
            and face["axis"]
            and abs(face["axis"]["z"]) > 0.99
            and math.isclose(face["center_mm"]["z"], 4.5, abs_tol=0.01)
        ),
        key=lambda face: face["center_mm"]["x"],
    )
    assert len(bores) == 2, faces
    return bores


def _cam_settings(second: bool) -> dict[str, Any]:
    return {
        "origin_mm": [0, 24, 0] if second else [0, 0, 12],
        "work_offset": "G55" if second else "G54",
        "flip_z": second,
        "stock_side_mm": 0,
        "stock_top_mm": 1,
        "safe_above_stock_mm": 3,
        "clearance_above_stock_mm": 5,
    }


def _drill(
    client: Client,
    target: dict[str, str],
    tool: str,
    face: str,
    second: bool,
    operation: str | None = None,
) -> str:
    return client.call(
        "set_cam_operation",
        **target,
        **({"operation_id": operation} if operation else {}),
        kind="drill",
        faces=[face],
        tool_id=tool,
        start_z_mm=0 if second else 1,
        final_z_mm=-12,
    )["operation_id"]


def _initial_cam(
    client: Client, doc: dict[str, str], source: str
) -> tuple[tuple[str, str, str], tuple[str, str, str]]:
    first_bore, second_bore = _bore_faces(client, doc, source)
    first_id = client.call(
        "create_cam_job", **doc, object_id=source, **_cam_settings(False)
    )["job_id"]
    first = {**doc, "job_id": first_id}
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
    )["tool_id"]
    op = _drill(client, first, tool, first_bore["name"], False)
    client.call("generate_cam_paths", **first)
    stock = client.call("simulate_cam_stock", **first)
    second = client.call(
        "create_cam_job",
        **doc,
        object_id=source,
        stock_object_id=stock["stock_object_id"],
        template_job_id=first_id,
        **_cam_settings(True),
    )
    other_tool = second["tools"][0]["tool_id"]
    second_target = {**doc, "job_id": second["job_id"]}
    other_op = _drill(client, second_target, other_tool, second_bore["name"], True)
    client.call("generate_cam_paths", **second_target)
    return (first_id, tool, op), (second["job_id"], other_tool, other_op)


def _regenerate_cam(
    client: Client,
    directory: Path,
    doc: dict[str, str],
    source: str,
    jobs: tuple[tuple[str, str, str], tuple[str, str, str]],
) -> None:
    stock = None
    for index, (job, bore) in enumerate(
        zip(jobs, _bore_faces(client, doc, source), strict=True)
    ):
        job_id, tool, op = job
        target = {**doc, "job_id": job_id}
        original_job = client.call("inspect_cam_job", **target)
        assert original_job["stale"], original_job
        review = client.call("review_cam_job", **target)
        assert not review["path_current"] and any(
            item["code"] == "stale_cam_geometry" and item["operation_id"] == op
            for item in review["findings"]
        ), review
        stale = directory / f"Stale clamp setup {index + 1}.ngc"
        _call_error(
            client,
            "postprocess_cam_job",
            "stale_cam_path",
            **target,
            path=str(stale),
            units="mm",
            postprocessor="linuxcnc",
        )
        assert not stale.exists()
        history = client.call("get_document", **doc)
        error = "stale_cam_stock" if stock is not None else "stale_cam_geometry"
        _call_error(client, "generate_cam_paths", error, **target)
        assert client.call("inspect_cam_job", **target) == original_job
        restored = client.call("get_document", **doc)
        for field in ("undo_count", "redo_count"):
            assert history[field] == restored[field], (history, restored)
        if stock is not None:
            configured = client.call(
                "configure_cam_setup",
                **target,
                stock_object_id=stock["stock_object_id"],
                **_cam_settings(True),
            )
            assert configured["stock_object_id"] == stock["stock_object_id"]
        _drill(client, target, tool, bore["name"], bool(index), op)
        generated = client.call("generate_cam_paths", **target)
        assert not generated["stale"], generated
        review = client.call("review_cam_job", **target)
        assert review["work_offset"] == generated["work_offset"], review
        assert review["review_complete"] and not review["findings"], review
        preview = client.call("inspect_cam_path", **target, operation_id=op)
        (drill,) = [
            move["coordinates_mm"] for move in preview["moves"] if move["code"] == "G81"
        ]
        assert math.isclose(drill["X"], bore["center_mm"]["x"], abs_tol=0.001), drill
        remaining = client.call("simulate_cam_stock", **target)
        if stock is not None:
            assert math.isclose(
                remaining["input_volume_mm3"],
                stock["remaining_volume_mm3"],
                rel_tol=1e-8,
            ), remaining
        assert remaining["removed_volume_mm3"] > 0, remaining
        stock = remaining
        path = directory / f"Revised clamp setup {index + 1}.ngc"
        output = client.call(
            "postprocess_cam_job",
            **target,
            path=str(path),
            units="mm",
            postprocessor="linuxcnc",
        )
        assert generated["work_offset"] in path.read_text(encoding="utf-8").splitlines()
        assert output["size_bytes"] == path.stat().st_size


def _assembly(
    client: Client, doc: dict[str, str], frame: str, body: str
) -> tuple[str, str]:
    assembly = client.call("create_assembly", **doc)["object_id"]
    target = {**doc, "assembly_id": assembly}
    base, jaw = (
        client.call("insert_assembly_component", **target, source_object_id=source)[
            "object_id"
        ]
        for source in (frame, body)
    )
    client.call("set_component_grounded", **target, component_id=base, grounded=True)
    joint = client.call(
        "create_assembly_joint",
        **target,
        joint={
            "kind": "fixed",
            "first": {"component_id": base},
            "second": {"component_id": jaw},
        },
    )
    assert client.call("solve_assembly", **target)["applied"]
    return assembly, joint["object_id"]


def _drawing(client: Client, doc: dict[str, str], body: str) -> tuple[str, str]:
    page = client.call("create_drawing_page", **doc, size="a4", label="Clamp Revision")[
        "object_id"
    ]
    target = {**doc, "page_id": page}
    view = client.call(
        "create_drawing_view",
        **target,
        position_mm={"x": 75, "y": 93},
        view={
            "kind": "projection_group",
            "object_id": body,
            "projections": ["top", "right"],
        },
    )["projection_ids"][0]
    dim = client.call(
        "add_drawing_dimension",
        **target,
        view_id=view,
        kind="extent_x",
        position_mm={"x": 75, "y": 71},
    )["object_id"]
    return page, dim


def clamp_revision_workflow(client: Client, directory: Path) -> None:
    doc, body, _, _, mirror = build_clamp_jaw(client)
    analysis, frame = configure_clamp_fem(client, doc, body)
    base_fem = start_fem_run(client, doc, analysis)
    assembly, joint = _assembly(client, doc, frame, body)
    page, dimension = _drawing(client, doc, body)
    jobs = _initial_cam(client, doc, mirror)
    refs = client.call("inspect_fem_analysis", **doc, analysis_id=analysis)
    assert refs["missing_reference_count"] == 0, refs
    assignments = [
        {
            "material_id": row["member_id"],
            "object_id": refs["region_object_ids"][int(row["element"][5:]) - 1],
        }
        for row in refs["references"]
        if row["element"] and row["element"].startswith("Solid")
    ]
    assert len(assignments) == 2, assignments

    path = str(directory / "Clamp Project Revision.FCStd")
    client.call("save_document_as", **doc, path=path)
    client.call("set_named_parameter", **doc, alias="JawWidth", value=46, unit="mm")
    client.call("set_named_parameter", **doc, alias="FirstHole", value=10, unit="mm")
    assert client.call("inspect_fem_run", **doc, run_id=base_fem["run_id"])["stale"]
    client.call("save_document", **doc)
    close_document(client, doc["document_id"])
    doc["document_id"] = client.call("open_document", path=path)["document_id"]
    assert client.call("recompute_document", **doc)["failure_count"] == 0
    size = client.call("measure_object", **doc, object_id=mirror)["bounds_mm"]["size"]
    assert math.isclose(size["x"], 46), size
    solved = client.call(
        "inspect_assembly_joint", **doc, assembly_id=assembly, joint_id=joint
    )
    assert (
        solved["valid"]
        and solved["first"]["component_id"]
        and solved["second"]["component_id"]
    ), solved

    fem_target = {**doc, "analysis_id": analysis}
    reopened = client.call("inspect_fem_analysis", **fem_target)
    assert all(
        row["valid"]
        or row["member_id"] in {item["material_id"] for item in assignments}
        for row in reopened["references"]
    ), reopened
    if reopened["missing_reference_count"]:
        _call_error(client, "start_fem_analysis", "invalid_fem_reference", **fem_target)
    print(
        f"Clamp revision found {reopened['missing_reference_count']} unresolved FEM references on reopen."
    )
    before = client.call("get_document", **doc)
    wrong = [{**assignments[0], "material_id": "UnknownMaterial"}, assignments[1]]
    _call_error(
        client,
        "repair_fem_material_regions",
        "invalid_fem_regions",
        **fem_target,
        assignments=wrong,
    )
    assert client.call("get_document", **doc) == before
    assert client.call("inspect_fem_analysis", **fem_target) == reopened

    repaired = client.call(
        "repair_fem_material_regions", **fem_target, assignments=assignments
    )
    assert repaired["missing_reference_count"] == 0, repaired
    client.call("save_document", **doc)
    close_document(client, doc["document_id"])
    doc["document_id"] = client.call("open_document", path=path)["document_id"]
    assert (
        client.call("inspect_fem_analysis", **doc, analysis_id=analysis)[
            "missing_reference_count"
        ]
        == 0
    )
    run = start_fem_run(client, doc, analysis, max_element_size_mm=4)
    assert run["input_revision"] != base_fem["input_revision"]
    support = next(
        row for row in run["result"]["reactions"] if row["node_set"].startswith("FIXED")
    )
    assert math.isclose(support["force_n"][0], -100, rel_tol=1e-4), support

    drawing = client.call("inspect_drawing_page", **doc, page_id=page)
    dim = next(item for item in drawing["dimensions"] if item["object_id"] == dimension)
    assert dim["valid"] and math.isclose(dim["value_mm"], 46), dim
    pdf = directory / "Revised Clamp.pdf"
    client.call("export_drawing", **doc, page_id=page, path=str(pdf))
    assert pdf.read_bytes().startswith(b"%PDF-")
    _regenerate_cam(client, directory, doc, mirror, jobs)
    client.call("save_document", **doc)
    close_document(client, doc["document_id"])
    print(
        "Clamp revision recovered FEM regions, reproduced the 100 N reaction, and exported the 46 mm drawing and both CAM setups."
    )
