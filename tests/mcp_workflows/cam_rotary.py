import json
import re
from math import isclose, sqrt
from pathlib import Path
from time import monotonic, sleep

from .cam_helix import _failure
from .cam_milling import milling_tool
from .client import Client, close_document


def _machine(client, doc, setup, *, axes=None, wrap="unwound"):
    profile = {
        "label": "Rotary fixture",
        "postprocessor": "linuxcnc",
        "toolhead": "spindle",
        "minimum_mm": [-40, -40, -40],
        "maximum_mm": [100, 100, 80],
        "max_spindle_rpm": 12000,
        "rotary": {
            "axes": axes or [{"letter": "a", "minimum_deg": -120, "maximum_deg": 120}],
            "park_machine_z_mm": 60,
            "wrap": wrap,
        },
    }
    key = client.call("set_cam_machine", **doc, profile=profile)["machine_id"]
    client.call(
        "select_cam_machine", **setup, machine_id=key, work_origin_machine_mm=[0, 0, 0]
    )
    return key, profile


def cam_indexed_workflow(client: Client, directory: Path) -> None:
    _indexed_workflow(client, directory, tilted=False)


def cam_tilted_workflow(client: Client, directory: Path) -> None:
    _indexed_workflow(client, directory, tilted=True)


def _indexed_workflow(client: Client, directory: Path, *, tilted: bool) -> None:
    doc = {
        "document_id": client.call("create_document", label="Indexed fixture")[
            "document_id"
        ]
    }
    model = client.call("create_box", **doc, length_mm=24, width_mm=12, height_mm=12)[
        "object_id"
    ]
    client.call(
        "set_object_placement",
        **doc,
        object_id=model,
        translation_mm={"x": 0, "y": -6, "z": -6},
    )
    for x, side in ((6, False), (16, True)):
        hole = client.call(
            "create_part_primitive",
            **doc,
            primitive={"kind": "cylinder", "radius_mm": 2, "height_mm": 7},
        )["object_id"]
        client.call(
            "set_object_placement",
            **doc,
            object_id=hole,
            translation_mm={
                "x": x,
                "y": 2 if side else 0,
                "z": 2 if not side or tilted else 0,
            },
            **(
                {
                    "rotation_deg": {
                        "yaw": 0,
                        "pitch": 30 if tilted else 0,
                        "roll": -40 if tilted else -90,
                    }
                }
                if side
                else {}
            ),
        )
        model = client.call(
            "boolean_shapes", **doc, base_id=model, tool_id=hole, operation="cut"
        )["object_id"]
    walls = sorted(
        (
            face
            for face in client.call(
                "list_subelements", **doc, object_id=model, kind="face"
            )["subelements"]
            if not face["planar"]
        ),
        key=lambda face: face["center_mm"]["x"],
    )
    job = client.call(
        "create_cam_job",
        **doc,
        object_id=model,
        origin_mm=[0, 0, 0],
        work_offset="G55",
        stock_side_mm=0,
        stock_top_mm=0,
        safe_above_stock_mm=2,
        clearance_above_stock_mm=4,
    )
    setup = {**doc, "job_id": job["job_id"]}
    axes = [
        {"letter": letter, "minimum_deg": -120, "maximum_deg": 120}
        for letter in ("ab" if tilted else "a")
    ]
    identifier, profile = _machine(client, doc, setup, axes=axes)
    if not tilted:
        native = directory / "A-axis fixture.fcm"
        client.call(
            "export_cam_machine", **doc, machine_id=identifier, path=str(native)
        )
        imported = client.call("import_cam_machine", **doc, path=str(native))
        assert imported["profile"]["rotary"] == profile["rotary"], imported
        config = json.loads(native.read_text(encoding="utf-8"))
        config["machine"]["units"] = "imperial"
        for letter in "XYZ":
            limits = config["machine"]["axes"][letter]["limits"]
            limits.update({key: value / 25.4 for key, value in limits.items()})
        config["output"]["units"] = "imperial"
        config["postprocessor"]["properties"]["pre_rotary_move"] = (
            f"G53 G0 Z{60 / 25.4}"
        )
        imperial = directory / "Imperial A-axis fixture.fcm"
        imperial.write_text(json.dumps(config), encoding="utf-8")
        imported = client.call("import_cam_machine", **doc, path=str(imperial))[
            "profile"
        ]
        for key in ("minimum_mm", "maximum_mm"):
            assert all(
                isclose(a, b) for a, b in zip(imported[key], profile[key], strict=True)
            ), imported
        assert isclose(imported["rotary"]["park_machine_z_mm"], 60), imported
    tool = milling_tool(client, setup, kind="drill")
    if not tilted:
        _failure(
            client,
            "set_cam_operation",
            {
                **setup,
                "kind": "drill",
                "tool_id": tool,
                "faces": [walls[1]["name"]],
                "start_z_mm": 6,
                "final_z_mm": 3,
                "indexed_tool_axis": [1, 0, 0],
            },
            "cam_rotary_limit",
        )
    side_axis = [0.38302222156, 0.642787609687, 0.663413948169] if tilted else [0, 1, 0]
    assert abs(sum(v * v for v in side_axis) - 1) < 1e-8
    for face, tool_axis in zip(walls, (None, side_axis), strict=True):
        client.call(
            "set_cam_operation",
            **setup,
            kind="drill",
            tool_id=tool,
            faces=[face["name"]],
            start_z_mm=6 if tool_axis is None or not tilted else 9,
            final_z_mm=3,
            **({"indexed_tool_axis": tool_axis} if tool_axis else {}),
        )
    compiled = client.call("generate_cam_paths", **setup)
    assert (
        abs(compiled["operations"][1]["indexed_tool_axis"][1] - side_axis[1]) < 1e-6
    ), compiled
    name = "Tilted fixture" if tilted else "Indexed fixture"
    output = directory / f"{name}.ngc"
    client.call("postprocess_cam_job", **setup, units="mm", path=str(output))
    program = output.read_text(encoding="utf-8")
    assert client.call("inspect_cam_nc", program=program)["unsupported_blocks"] == 0
    assert "G55" in program and re.search(r"G53\s+G0\s+Z60\b", program), program
    assert re.search(
        r"G0[^\n]*\bA90\b" if not tilted else r"G0 A44\.095\s+G0 B-22\.521",
        program,
    ), program
    assert re.search(r"G81[^\n]*X6[.0]*", program), program
    if not tilted:
        assert re.search(r"G81[^\n]*X16\.000[^\n]*Z3\.000[^\n]*R8\.000", program), (
            program
        )
    else:
        assert re.search(r"G81 X13\.697 Y0\.045", program), program
        _machine(
            client,
            doc,
            setup,
            axes=[
                {"letter": letter, "minimum_deg": -180, "maximum_deg": 180}
                for letter in "ac"
            ],
        )
        client.call("generate_cam_paths", **setup)
        alternative = directory / "Tilted fixture AC.ngc"
        client.call("postprocess_cam_job", **setup, units="mm", path=str(alternative))
        posted = alternative.read_text(encoding="utf-8")
        for letter in "AC":
            assert re.search(rf"G0 {letter}-?[1-9]", posted), posted
        client.call(
            "select_cam_machine",
            **setup,
            machine_id=identifier,
            work_origin_machine_mm=[0, 0, 0],
        )
        client.call("generate_cam_paths", **setup)
    saved = directory / f"{name}.FCStd"
    client.call("save_document_as", **doc, path=str(saved))
    close_document(client, doc["document_id"])
    doc["document_id"] = client.call("open_document", path=str(saved))["document_id"]
    setup.update(doc)
    reopened = client.call("inspect_cam_job", **setup)
    assert abs(reopened["operations"][1]["indexed_tool_axis"][1] - side_axis[1]) < 1e-6
    client.call("generate_cam_paths", **setup)
    review = client.call("review_cam_job", **setup)
    assert (
        review["review_complete"]
        and review["travel_checked"]
        and not review["findings"]
    ), review
    side_operation = reopened["operations"][1]["operation_id"]
    stock = client.call(
        "simulate_cam_stock",
        **setup,
        through_operation_id=side_operation,
        save_stock=False,
        compare_model=True,
    )
    assert stock["stock_object_id"] is None and len(stock["operation_ids"]) == 2, stock
    assert stock["removed_volume_mm3"] > 30, stock
    if not tilted:
        fixture = client.call(
            "create_box", **doc, length_mm=2, width_mm=2, height_mm=2
        )["object_id"]
        client.call(
            "set_object_placement",
            **doc,
            object_id=fixture,
            translation_mm={"x": 15, "y": 7, "z": -1},
        )
        client.call(
            "configure_cam_setup",
            **setup,
            origin_mm=[0, 0, 0],
            work_offset="G55",
            stock_side_mm=0,
            stock_top_mm=0,
            safe_above_stock_mm=2,
            clearance_above_stock_mm=4,
            fixture_ids=[fixture],
        )
        client.call("generate_cam_paths", **setup)
        review = client.call(
            "review_cam_job",
            **setup,
            holder={"diameter_mm": 6, "length_mm": 4, "tip_to_holder_mm": 5},
        )
        holder_moves = [
            (item["operation_id"], item["fixture_id"], item["move_index"])
            for item in review["findings"]
            if item["code"] == "cam_holder_collision"
        ]
        assert len(holder_moves) == len(set(holder_moves)), review
        for code in ("cam_fixture_collision", "cam_holder_collision"):
            assert any(
                item["code"] == code
                and item["operation_id"] == side_operation
                and item["fixture_id"] == fixture
                and item["move_index"] > 0
                for item in review["findings"]
            ), review
        _failure(client, "simulate_cam_stock", setup, "cam_fixture_interference")
    profile["rotary"]["axes"][0].update(minimum_deg=-5, maximum_deg=5)
    client.call("set_cam_machine", **doc, machine_id=identifier, profile=profile)
    _failure(client, "generate_cam_paths", setup, "cam_rotary_limit")
    client.call("save_document", **doc)
    close_document(client, doc["document_id"])


def cam_continuous_workflow(client: Client, directory: Path) -> None:
    _continuous_workflow(client, directory, "a", ("rings", "parallel", "spiral"))
    _continuous_workflow(client, directory, "b", ("rings",))


def _continuous_workflow(
    client: Client, directory: Path, axis: str, patterns: tuple[str, ...]
) -> None:
    label = f"{axis.upper()} rotary surface"
    doc = {"document_id": client.call("create_document", label=label)["document_id"]}
    model = client.call(
        "create_part_primitive",
        **doc,
        primitive={"kind": "cylinder", "radius_mm": 4, "height_mm": 12},
    )["object_id"]
    client.call(
        "set_object_placement",
        **doc,
        object_id=model,
        translation_mm={
            "x": -6 if axis == "a" else 0,
            "y": -6 if axis == "b" else 0,
            "z": 0,
        },
        rotation_deg={
            "yaw": 0,
            "pitch": 90 if axis == "a" else 0,
            "roll": -90 if axis == "b" else 0,
        },
    )
    fixtures = []
    if axis == "a":
        fixture = client.call(
            "create_box", **doc, length_mm=2, width_mm=2, height_mm=2
        )["object_id"]
        client.call(
            "set_object_placement",
            **doc,
            object_id=fixture,
            translation_mm={"x": 7, "y": 8, "z": 0},
        )
        fixtures.append(fixture)
    job = client.call(
        "create_cam_job",
        **doc,
        object_id=model,
        origin_mm=[0, 0, 0],
        stock_side_mm=0,
        stock_top_mm=0,
        safe_above_stock_mm=2,
        clearance_above_stock_mm=4,
        fixture_ids=fixtures,
        rotary_stock={"axis": axis, "radius_mm": 5, "length_mm": 12, "start_mm": -6},
    )
    assert job["rotary_stock"]["radius_mm"] == 5, job
    setup = {**doc, "job_id": job["job_id"]}
    machine, profile = _machine(
        client,
        doc,
        setup,
        axes=[{"letter": axis, "minimum_deg": -1800, "maximum_deg": 1800}],
    )
    tool = milling_tool(client, setup, kind="ball_end_mill", diameter_mm=2)
    remaining = None
    _failure(
        client,
        "set_cam_operation",
        {
            **setup,
            "kind": "rotary_surface",
            "tool_id": tool,
            "start_z_mm": 5,
            "final_z_mm": 3,
            "step_down_mm": 1,
            "rotary_surface": {
                "pattern": "rings",
                "axial_range_mm": [-4, 4],
                "angular_range_deg": [0, 90],
                "axial_stepover_mm": 4,
                "angular_step_deg": 15,
            },
        },
        "rotary rings require a full 360-degree sweep",
    )
    for index, pattern in enumerate(patterns):
        operation = client.call(
            "set_cam_operation",
            **setup,
            kind="rotary_surface",
            tool_id=tool,
            start_z_mm=5,
            final_z_mm=3,
            step_down_mm=1,
            rotary_surface={
                "pattern": pattern,
                "axial_range_mm": [-4, 4],
                "angular_range_deg": [0, 720 if pattern == "spiral" else 360],
                "axial_stepover_mm": 4,
                "angular_step_deg": 15,
                "radial_stock_mm": 0,
            },
        )
        assert operation["rotary_surface"]["pattern"] == pattern, operation
        if fixtures:
            assert isclose(operation["safe_z_mm"], sqrt(104) + 2), operation
        client.call("generate_cam_paths", **setup)
        if pattern == "rings":
            review = client.call("review_cam_job", **setup)
            assert review["review_complete"] and not review["findings"], review
            restricted = client.call(
                "review_cam_job",
                **setup,
                travel={
                    "minimum_mm": [-40, -40, -40],
                    "maximum_mm": [100, 100, 55],
                    "work_origin_machine_mm": [0, 0, 0],
                },
            )
            assert not restricted["travel_checked"] and any(
                finding["code"] == "cam_travel_exceeded"
                and "Machine-Z park" in finding["message"]
                for finding in restricted["findings"]
            ), restricted
            if axis == "b":
                before = client.call("list_objects", **doc)["objects"]
                assert (
                    client.call(
                        "start_cam_stock_simulation", **setup, chord_error_mm=0.75
                    )["state"]
                    == "running"
                )
                cancelled = client.call("cancel_cam_stock_simulation", **setup)
                assert (
                    cancelled["state"] == "cancelled" and cancelled["result"] is None
                ), cancelled
                assert client.call("list_objects", **doc)["objects"] == before
                run = client.call(
                    "start_cam_stock_simulation",
                    **setup,
                    chord_error_mm=0.75,
                    compare_model=True,
                )
                deadline = monotonic() + 120
                while run["state"] == "running" and monotonic() < deadline:
                    sleep(0.1)
                    run = client.call("inspect_cam_stock_simulation", **setup)
                assert run["state"] == "completed", run
                stock = run["result"]
                assert (
                    stock["stock_object_id"] and 20 < stock["removed_volume_mm3"] < 340
                ), stock
                assert stock["remaining_volume_mm3"] < stock["input_volume_mm3"], stock
                remaining = stock
                print(
                    f"Rotary stock removed {stock['removed_volume_mm3']:.2f} mm3.",
                    flush=True,
                )
        path = client.call(
            "inspect_cam_path", **setup, operation_id=operation["operation_id"]
        )
        assert any(
            axis.upper() in move.get("rotary_deg", {}) for move in path["moves"]
        ), path
        output = directory / f"{label} {pattern}.ngc"
        client.call(
            "postprocess_cam_job",
            **setup,
            units="mm" if index != 1 else "inch",
            operation_ids=[operation["operation_id"]],
            path=str(output),
        )
        program = output.read_text(encoding="utf-8")
        review = client.call("inspect_cam_nc", program=program)
        assert review["unsupported_blocks"] == 0 and not review["findings"], review
        assert (
            review["rotary_axes"] == [axis.upper()] and review["motion_blocks"] > 0
        ), review
        assert re.search(rf"G0?1[^\n]*\b{axis.upper()}-?[1-9]", program), program
        assert ("G93" in program) == (pattern != "parallel"), program
        if pattern == "parallel":
            profile["rotary"]["wrap"] = "modulo"
            client.call("set_cam_machine", **doc, machine_id=machine, profile=profile)
            client.call("generate_cam_paths", **setup)
            wrapped = directory / "Wrapped parallel.ngc"
            client.call(
                "postprocess_cam_job",
                **setup,
                units="mm",
                operation_ids=[operation["operation_id"]],
                path=str(wrapped),
            )
            wrapped_words = re.findall(
                r"(?m)^[^;(\n]*\bA(-?[0-9.]+)", wrapped.read_text(encoding="utf-8")
            )
            assert wrapped_words and all(
                abs(float(value)) < 360.0 for value in wrapped_words
            )
            profile["rotary"]["wrap"] = "unwound"
            client.call("set_cam_machine", **doc, machine_id=machine, profile=profile)
    if fixtures:
        client.call(
            "set_object_placement",
            **doc,
            object_id=fixtures[0],
            translation_mm={"x": 1, "y": 6, "z": -1},
        )
        client.call("generate_cam_paths", **setup)
        review = client.call("review_cam_job", **setup)
        assert any(
            finding["code"] == "cam_fixture_collision"
            and finding["fixture_id"] == fixtures[0]
            and finding["move_index"] > 0
            for finding in review["findings"]
        ), review
    saved = directory / f"{label}.FCStd"
    client.call("save_document_as", **doc, path=str(saved))
    close_document(client, doc["document_id"])
    if remaining:
        reopened = client.call("open_document", path=str(saved))["document_id"]
        target = {"document_id": reopened, "object_id": remaining["stock_object_id"]}
        assert client.call("inspect_shape", **target)["valid"]
        volume = client.call("measure_object", **target)["volume_mm3"]
        assert isclose(volume, remaining["remaining_volume_mm3"], rel_tol=1e-6), volume
        close_document(client, reopened)
