import math
from pathlib import Path

from .client import Client, close_document
from .fem import FEM_STEEL, start_fem_run
from .fem_post import available, check_mode_playback


def fem_eigen_workflow(client: Client, directory: Path) -> None:
    doc = {
        "document_id": client.call("create_document", label="Modal and Buckling")[
            "document_id"
        ]
    }
    length, width, height = 150, 8, 6
    beam = client.call(
        "create_box", **doc, length_mm=length, width_mm=width, height_mm=height
    )["object_id"]
    setup = {**doc, "object_id": beam, "material": FEM_STEEL, "max_element_size_mm": 4}
    fixed = {"kind": "fixed", "element": "Face1"}
    modulus = float(FEM_STEEL["youngs_modulus_mpa"])
    density = float(FEM_STEEL["density_kg_m3"])
    pressure = {"kind": "pressure", "element": "Face2", "pressure_mpa": 1}
    invalid = client.request(
        "tools/call",
        {
            "name": "create_fem_analysis",
            "arguments": {
                **setup,
                "study": {"kind": "modal", "modes": 2},
                "boundaries": [fixed, pressure],
            },
        },
    )
    assert invalid["isError"] and "unloaded modal" in invalid["content"][0]["text"], (
        invalid
    )
    saved_frames = []
    post = None
    for kind, boundaries in (("modal", [fixed]), ("buckling", [fixed, pressure])):
        analysis = client.call(
            "create_fem_analysis",
            **setup,
            study={"kind": kind, "modes": 2},
            boundaries=boundaries,
        )["analysis_id"]
        run = start_fem_run(client, doc, analysis)
        assert run["result"] is None
        first = run["eigen_solution"]
        if kind == "modal":
            expected = (
                1.875104**2
                / (2 * math.pi)
                * math.sqrt(modulus * 1e6 / density / 12)
                * (height / 1000)
                / (length / 1000) ** 2
            )
            modes = first["frequencies"]
            values = [mode["frequency_hz"] for mode in modes]
            assert math.isclose(values[1], expected * width / height, rel_tol=0.035), (
                values
            )
            unit = "Hz"
        else:
            expected = math.pi**2 * modulus * height**2 / (12 * (2 * length) ** 2)
            modes = first["buckling_factors"]
            values = [mode["load_factor"] for mode in modes]
            unit = "load factor"
        assert [mode["mode"] for mode in modes] == [1, 2], modes
        assert math.isclose(values[0], expected, rel_tol=0.035), (
            kind,
            values,
            expected,
        )
        target = {**doc, "run_id": run["run_id"]}
        first_page = client.call("list_fem_result_frames", **target, limit=1)
        assert first_page["total"] == 2 and first_page["next_offset"] == 1, first_page
        last_page = client.call("list_fem_result_frames", **target, offset=1)
        assert last_page["next_offset"] is None, last_page
        frame, last = first_page["frames"][0], last_page["frames"][0]
        assert [frame["mode"], last["mode"]] == [1, 2], (frame, last)
        assert frame["kind"] == last["kind"] == kind, (frame, last)
        scalar = "frequency_hz" if kind == "modal" else "load_factor"
        assert [frame[scalar], last[scalar]] == values, (frame, last)
        page = client.call("read_fem_results", **target, frame=frame["index"], limit=12)
        final = client.call("read_fem_results", **target, limit=12)
        assert final["frame"] == last and final["nodes"] != page["nodes"], (page, final)
        assert all(
            "mode_shape" in row and "displacement_mm" not in row
            for row in page["nodes"]
        )
        rejected = client.request(
            "tools/call",
            {"name": "read_fem_results", "arguments": {**target, "frame": 12345}},
        )
        assert rejected["isError"] and "invalid_fem_result_frame" in str(rejected), (
            rejected
        )
        save = client.call("save_fem_result", **target, frame=frame["index"])
        assert save["frame"] == frame and save["result"] is None, save
        assert client.call("save_fem_result", **target, frame=frame["index"]) == save
        saved_frames.append((save["result_id"], page))
        if kind == "modal" and available(client):
            last_saved = client.call("save_fem_result", **target, frame=last["index"])
            post = check_mode_playback(
                client, doc, save["result_id"], last_saved["result_id"]
            )
        csv_path = directory / f"{kind} mode.csv"
        client.call(
            "export_fem_results", **target, frame=frame["index"], path=str(csv_path)
        )
        assert (
            csv_path.read_text().splitlines()[0]
            == "node_id,x_mm,y_mm,z_mm,mode_x,mode_y,mode_z"
        )
        print(f"CalculiX {kind}: {values[0]:.5f} {unit} vs. {expected:.5f} analytical.")
    path = str(directory / "Mode shapes.FCStd")
    before_save = None
    if post is not None:
        before_save = client.call("inspect_fem_result_pipeline", **doc, **post)
        assert client.call(
            "set_fem_result_frame", **doc, **post, index=1, mode_period_ms=5000
        )["playing"]
    client.call("save_document_as", **doc, path=path)
    close_document(client, doc["document_id"])
    doc["document_id"] = client.call("open_document", path=path)["document_id"]
    if post is not None and before_save is not None:
        pipeline = client.call("inspect_fem_result_pipeline", **doc, **post)
        assert pipeline["frame"]["mode"] == 2 and not pipeline["stale"], pipeline
        assert (
            not pipeline["playing"]
            and pipeline["bounds_mm"] == before_save["bounds_mm"]
        ), pipeline
    for result_id, live in saved_frames:
        result = client.call("inspect_saved_fem_result", **doc, result_id=result_id)
        assert result["frame"] == live["frame"] and not result["stale"], result
        assert (
            client.call("read_saved_fem_result", **doc, result_id=result_id, limit=12)
            == live
        )
    client.call(
        "set_object_placement",
        **doc,
        object_id=beam,
        translation_mm={"x": 1, "y": 0, "z": 0},
    )
    for result_id, _ in saved_frames:
        assert client.call("inspect_saved_fem_result", **doc, result_id=result_id)[
            "stale"
        ]
    assert client.call("discard_document", **doc)["state"] == "closed"
