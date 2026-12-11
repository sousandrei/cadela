import re
from pathlib import Path
from xml.etree import ElementTree

from .cam_helix import _failure
from .cam_milling import milling_tool
from .client import Client, close_document


def cam_machine_workflow(client: Client, directory: Path) -> None:
    doc = {
        "document_id": client.call("create_document", label="Machine fixture")[
            "document_id"
        ]
    }
    box = client.call("create_box", **doc, length_mm=20, width_mm=20, height_mm=8)[
        "object_id"
    ]
    cylinder = client.call(
        "create_part_primitive",
        **doc,
        primitive={"kind": "cylinder", "radius_mm": 2, "height_mm": 8},
    )["object_id"]
    client.call(
        "set_object_placement",
        **doc,
        object_id=cylinder,
        translation_mm={"x": 10, "y": 10, "z": 2},
    )
    model = client.call(
        "boolean_shapes", **doc, base_id=box, tool_id=cylinder, operation="cut"
    )["object_id"]
    (wall,) = [
        item["name"]
        for item in client.call(
            "list_subelements", **doc, object_id=model, kind="face"
        )["subelements"]
        if not item["planar"]
    ]
    job_options = {
        "origin_mm": [0, 0, 8],
        "work_offset": "G55",
        "stock_side_mm": 1,
        "stock_top_mm": 1,
        "safe_above_stock_mm": 2,
        "clearance_above_stock_mm": 4,
    }
    job = client.call("create_cam_job", **doc, object_id=model, **job_options)
    target = {**doc, "job_id": job["job_id"]}
    mill = milling_tool(client, target)
    drill = milling_tool(client, target, kind="drill", tool_number=2)
    client.call(
        "set_cam_operation",
        **target,
        kind="face",
        tool_id=mill,
        start_z_mm=1,
        final_z_mm=0,
        step_down_mm=1,
    )
    bore = client.call(
        "set_cam_operation",
        **target,
        kind="drill",
        tool_id=drill,
        faces=[wall],
        start_z_mm=0,
        final_z_mm=-4,
        peck_depth_mm=2,
    )["operation_id"]
    client.call("generate_cam_paths", **target)
    profile = {
        "label": "Fixture router",
        "toolhead": "spindle",
        "postprocessor": "linuxcnc",
        "minimum_mm": [0, 0, -40],
        "maximum_mm": [100, 100, 40],
        "max_spindle_rpm": 8000,
        "min_spindle_rpm": 1000,
    }
    machine = client.call("set_cam_machine", **doc, profile=profile)["machine_id"]
    binding = {"machine_id": machine, "work_origin_machine_mm": [10, 10, 0]}
    selected = client.call("select_cam_machine", **target, **binding)
    assert (
        selected["machine_id"] == machine and selected["machine_work_offset"] == "G55"
    ), selected
    report = client.call("review_cam_job", **target)
    assert report["travel_checked"] and report["travel"]["work_origin_machine_mm"] == [
        10,
        10,
        0,
    ], report
    library = client.call("list_cam_machines", **doc)
    assert [entry["machine_id"] for entry in library["machines"]] == [machine], library
    portable = directory / "Fixture router.fcm"
    client.call("export_cam_machine", **doc, machine_id=machine, path=str(portable))
    restored = client.call("import_cam_machine", **doc, path=str(portable))
    assert (
        restored["machine_id"] != machine
        and restored["profile"].items() >= profile.items()
    ), restored
    inventory = {
        item["postprocessor"]: item
        for item in client.call("list_cam_postprocessors")["postprocessors"]
    }
    assert inventory["grbl_legacy"]["interface"] == "legacy", inventory
    assert inventory["generic_sheet_cutting"]["process"] == "sheet_cutting", inventory
    assert inventory["svg"]["status"] == "offline_verified", inventory
    saved = directory / "Machine fixture.FCStd"
    client.call("save_document_as", **doc, path=str(saved))
    close_document(client, doc["document_id"])
    doc = {"document_id": client.call("open_document", path=str(saved))["document_id"]}
    target.update(doc)
    assert client.call("inspect_cam_job", **target)["machine_id"] == machine
    client.call("generate_cam_paths", **target)

    def post(name: str, units: str = "mm", **options) -> str:
        path = directory / f"{name}-{units}.nc"
        result = client.call(
            "postprocess_cam_job", **target, units=units, path=str(path), **options
        )
        assert result["machine_id"] == machine, result
        return path.read_text(encoding="utf-8")

    failures = []
    for controller in (
        "linuxcnc",
        "grbl",
        "fanuc",
        "haas",
        "centroid",
        "mach3_mach4",
        "masso_g3",
        "dynapath",
        "smoothie",
        "marlin",
        "generic",
    ):
        try:
            profile["postprocessor"] = controller
            profile["tool_length_compensation"] = controller == "linuxcnc"
            client.call("set_cam_machine", **doc, machine_id=machine, profile=profile)
            print(f"Posting {controller}", flush=True)
            unit_codes = ("G71", "G70") if controller == "dynapath" else ("G21", "G20")
            for units, code in zip(("mm", "inch"), unit_codes, strict=True):
                program = post(
                    controller,
                    units,
                    tail_nc="G4 P1.25"
                    if controller in ("marlin", "dynapath")
                    else None,
                    **(
                        {"operation_ids": [bore]}
                        if controller in ("grbl", "marlin")
                        else {}
                    ),
                )
                code_text = re.sub(r"\([^()]*\)", "", program)
                offset = "E02" if controller == "dynapath" else "G55"
                assert (
                    code in code_text and offset in code_text and "G90" in code_text
                ), program
                if controller in ("grbl", "marlin", "smoothie"):
                    assert "G83" not in code_text and "Z-" in code_text, program
                else:
                    assert (
                        re.search(r"\bM0?6(?=T|\s|$)", code_text) and "G83" in code_text
                    ), program
                    assert ("G43" in code_text) == (controller == "linuxcnc"), program
                if controller in ("grbl", "marlin"):
                    assert re.search(r"\bM0?6(?=T|\s|$)", code_text) is None, program
                if controller == "marlin":
                    assert re.search(r"G4\s*S1\.25", code_text), program
                if controller == "dynapath":
                    assert re.search(r"(?m)^L1\.25", code_text), program
                assert re.search(r"\bM(?:0?2|30)\b", code_text), program
        except (RuntimeError, AssertionError) as error:
            failures.append((controller, str(error)))
    assert not failures, failures

    profile["postprocessor"] = "linuxcnc"
    profile["max_spindle_rpm"] = 1000
    client.call("set_cam_machine", **doc, machine_id=machine, profile=profile)
    destination = directory / "Rejected.nc"
    export = {**target, "units": "mm", "path": str(destination)}
    _failure(client, "postprocess_cam_job", export, "cam_spindle_limit")
    profile["max_spindle_rpm"] = 8000
    profile["min_spindle_rpm"] = 5000
    client.call("set_cam_machine", **doc, machine_id=machine, profile=profile)
    _failure(client, "postprocess_cam_job", export, "cam_spindle_limit")
    profile["min_spindle_rpm"] = 1000
    client.call("set_cam_machine", **doc, machine_id=machine, profile=profile)
    client.call(
        "select_cam_machine",
        **target,
        **{**binding, "work_origin_machine_mm": [99, 10, 0]},
    )
    _failure(client, "postprocess_cam_job", export, "cam_travel_exceeded")
    _failure(
        client,
        "postprocess_cam_job",
        {**export, "postprocessor": "grbl"},
        "cam_machine_post_mismatch",
    )
    client.call("select_cam_machine", **target, **binding)
    job_options["work_offset"] = "G56"
    client.call("configure_cam_setup", **target, **job_options)
    client.call("generate_cam_paths", **target)
    _failure(client, "postprocess_cam_job", export, "cam_machine_offset_stale")
    review = client.call(
        "review_cam_job",
        **target,
        travel={
            "minimum_mm": profile["minimum_mm"],
            "maximum_mm": profile["maximum_mm"],
            "work_origin_machine_mm": binding["work_origin_machine_mm"],
        },
    )
    assert not review["review_complete"] and any(
        finding["code"] == "cam_machine_offset_stale" for finding in review["findings"]
    ), review
    client.call("select_cam_machine", **target, **binding)
    profile["axis_precision"] = 4
    profile["expand_drill_cycles"] = True
    client.call("set_cam_machine", **doc, machine_id=machine, profile=profile)
    program = post("configured-expanded")
    assert (
        "G56" in program
        and "G83" not in re.sub(r"\([^()]*\)", "", program)
        and re.search(r"Z-4\.0000\b", program)
    ), program
    assert not destination.exists()
    client.call("save_document", **doc)
    close_document(client, doc["document_id"])


def cam_drawing_posts_workflow(client: Client, directory: Path) -> None:
    from .cam_milling import milling_fixture

    doc, _, setup = milling_fixture(client, "Drawing posts")
    tool = milling_tool(client, setup)
    client.call(
        "set_cam_operation",
        **setup,
        kind="profile",
        tool_id=tool,
        whole_model=True,
        start_z_mm=0,
        final_z_mm=-1,
        step_down_mm=1,
    )
    client.call("generate_cam_paths", **setup)
    for kind in ("svg", "dxf"):
        path = directory / f"Toolpath.{kind}"
        client.call(
            "postprocess_cam_job",
            **setup,
            postprocessor=kind,
            units="mm",
            path=str(path),
        )
        if kind == "svg":
            svg = ElementTree.parse(path).getroot()
            assert svg.findall("{http://www.w3.org/2000/svg}path")
        else:
            data = path.read_bytes()
            assert b"ENTITIES" in data and b"LINE" in data, data[:200]
    client.call("save_document_as", **doc, path=str(directory / "Drawing posts.FCStd"))
    close_document(client, doc["document_id"])
