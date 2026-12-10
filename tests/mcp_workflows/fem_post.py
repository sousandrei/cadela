import math
import xml.etree.ElementTree as ET
from pathlib import Path
from time import monotonic, sleep
from typing import Any

from .client import Client


def available(client: Client) -> bool:
    return client.call("inspect_capabilities")["fem_result_pipelines"]


def check_refinement(
    client: Client,
    directory: Path,
    doc: dict[str, str],
    fine: dict[str, Any],
    coarse_run: str,
) -> dict[str, str]:
    fine_pipeline = client.call(
        "create_fem_result_pipeline",
        **doc,
        result_ids=[fine["result_id"]],
        field="displacement",
    )
    coarse = client.call("save_fem_result", **doc, run_id=coarse_run)
    coarse_pipeline = client.call(
        "create_fem_result_pipeline",
        **doc,
        result_ids=[coarse["result_id"]],
        field="displacement",
    )
    report = client.call(
        "query_fem_result_pipeline",
        **doc,
        pipeline_id=fine_pipeline["pipeline_id"],
        reference_pipeline_id=coarse_pipeline["pipeline_id"],
        points_mm=[[10, 5, 5], [30, 5, 5], [150, 5, 5]],
        integrate=True,
    )
    first, second, outside = report["samples"]
    assert 0 < first["value"][0] < second["value"][0], report
    assert report["rms_difference"] < 0.0001, report
    assert outside["value"] is outside["reference_value"] is None, report
    assert report["integral"]["measure"] == "mm^3", report
    assert math.isclose(report["integral"]["size"], 4000, rel_tol=0.005), report
    assert math.isclose(
        report["maximum"]["magnitude"],
        fine["result"]["max_displacement_mm"],
        rel_tol=1e-6,
    ), report
    assert math.isclose(
        report["source_summary"]["reactions"][0]["force_n"][0], -1000, abs_tol=0.1
    ), report
    unfiltered_stress = client.call(
        "create_fem_result_pipeline",
        **doc,
        result_ids=[fine["result_id"]],
        field="von_mises",
    )
    stress_range = client.call(
        "query_fem_result_pipeline", **doc, pipeline_id=unfiltered_stress["pipeline_id"]
    )
    low, high = (stress_range[key]["magnitude"] for key in ("minimum", "maximum"))
    threshold = round((low + high) / 2)
    assert low < threshold < high, stress_range
    stress = client.call(
        "create_fem_result_pipeline",
        **doc,
        result_ids=[fine["result_id"]],
        field="von_mises",
        scalar_minimum=threshold,
    )
    clipped = client.call(
        "query_fem_result_pipeline", **doc, pipeline_id=stress["pipeline_id"]
    )
    assert clipped["pipeline"]["unit"] == "MPa", clipped
    assert clipped["minimum"]["magnitude"] >= threshold - 1e-5, clipped

    section = client.call(
        "create_fem_result_pipeline",
        **doc,
        result_ids=[fine["result_id"]],
        field="displacement",
        warp_scale=10,
        plane={"origin_mm": [30, 5, 5], "normal": [1, 0, 0], "mode": "section"},
    )
    section_target = {"pipeline_id": section["pipeline_id"]}
    query = client.call(
        "query_fem_result_pipeline", **doc, **section_target, integrate=True
    )
    assert len(section["filter_ids"]) == 2 and section["cell_count"] > 0, section
    assert all(math.isclose(x, 30, abs_tol=1e-5) for x in section["bounds_mm"][:2]), (
        section
    )
    assert query["integral"]["measure"] == "mm^2", query
    assert math.isclose(query["integral"]["size"], 100, rel_tol=0.01), query
    path = directory / "Warped section.vtu"
    exported = client.call(
        "export_fem_result_pipeline", **doc, **section_target, path=str(path)
    )
    assert exported["pipeline"]["mesh_revision"] == fine["mesh_revision"], exported
    root = ET.parse(path).getroot()
    assert root.attrib["type"] == "UnstructuredGrid", root.attrib
    piece = root.find("./UnstructuredGrid/Piece")
    assert (
        piece is not None
        and int(piece.attrib["NumberOfCells"]) == section["cell_count"]
    )
    names = {node.attrib.get("Name") for node in root.iter()}
    assert {
        "Cadela_RunId",
        "Cadela_MeshRevision",
        "Cadela_FieldUnit",
        "Displacement",
    } <= names, names
    print(
        "FEM postprocessing verified a warped 100 mm² section, mesh comparison and native VTU export."
    )
    return section_target


def check_mode_playback(
    client: Client, doc: dict[str, str], saved: str, second: str
) -> dict[str, str]:
    pipeline = client.call(
        "create_fem_result_pipeline",
        **doc,
        result_ids=[second, saved],
        field="mode_shape",
        warp_scale=0.002,
    )
    target = {"pipeline_id": pipeline["pipeline_id"]}
    assert pipeline["frame"]["mode"] == 1 and pipeline["frame_count"] == 2, pipeline
    playing = client.call(
        "set_fem_result_frame", **doc, **target, index=0, playback_interval_ms=500
    )
    assert playing["playing"], playing
    deadline = monotonic() + 8
    while monotonic() < deadline:
        final = client.call("inspect_fem_result_pipeline", **doc, **target)
        if not final["playing"]:
            break
        sleep(0.1)
    assert final["frame"]["mode"] == 2 and not final["playing"], final
    assert final["bounds_mm"] != pipeline["bounds_mm"], (pipeline, final)
    oscillating = client.call(
        "set_fem_result_frame", **doc, **target, index=1, mode_period_ms=1500
    )
    assert oscillating["playing"], oscillating
    changed = False
    deadline = monotonic() + 8
    while monotonic() < deadline:
        state = client.call("inspect_fem_result_pipeline", **doc, **target)
        changed |= state["bounds_mm"] != final["bounds_mm"] and state["playing"]
        if not state["playing"]:
            break
        sleep(0.1)
    assert (
        changed and state["bounds_mm"] == final["bounds_mm"] and not state["playing"]
    ), state
    return target


def check_thermal(
    client: Client, doc: dict[str, str], first: str, last: str, expected: float
) -> dict[str, str]:
    pipeline = client.call(
        "create_fem_result_pipeline",
        **doc,
        result_ids=[first, last],
        field="temperature",
        plane={"origin_mm": [50, 5, 5], "normal": [1, 0, 0], "mode": "clip_positive"},
    )
    target = {"pipeline_id": pipeline["pipeline_id"]}
    final = client.call("set_fem_result_frame", **doc, **target, index=1)
    assert final["frame"]["time_s"] == 10 and final["bounds_mm"][:2] == [50, 100], final
    query = client.call(
        "query_fem_result_pipeline",
        **doc,
        **target,
        points_mm=[[75, 5, 5], [25, 5, 5]],
        integrate=True,
    )
    assert math.isclose(query["samples"][0]["value"][0], expected, abs_tol=0.003), query
    assert query["samples"][1]["value"] is None, query
    assert math.isclose(query["integral"]["size"], 5000, rel_tol=0.005), query
    assert math.isclose(
        query["integral"]["value"][0] / query["integral"]["size"],
        expected,
        abs_tol=0.003,
    ), query
    return target
