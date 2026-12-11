import argparse
import json
import os
import subprocess
from contextlib import suppress
from pathlib import Path
from tempfile import TemporaryDirectory

from .advanced_design import advanced_design_workflow
from .assembly import native_assembly_workflow
from .assembly_extended import (
    assembly_extended_joints_workflow,
    assembly_saved_simulation_workflow,
)
from .cam import cam_setup_workflow
from .cam_3d import cam_three_axis_strategies_workflow, cam_three_axis_workflow
from .cam_dressup import cam_dressup_workflow
from .cam_finishing import cam_finishing_workflow
from .cam_helix import cam_helical_bore_workflow
from .cam_holes import cam_hole_variants_workflow
from .cam_machine import cam_drawing_posts_workflow, cam_machine_workflow
from .cam_milling import cam_core_milling_workflow
from .cam_motion import cam_custom_motion_workflow, cam_drag_knife_workflow
from .cam_path_utilities import cam_path_utilities_workflow, cam_probing_workflow
from .cam_rotary import (
    cam_continuous_workflow,
    cam_indexed_workflow,
    cam_tilted_workflow,
)
from .clamp import clamp_jaw_workflow
from .client import LEGACY, MODERN, Client
from .components import components_workflow
from .documents import document_workflow
from .drawings import spreadsheet_workflow
from .feature_options import compound_body_workflow, native_feature_options_workflow
from .fem import fem_workflow, multipart_fem_workflow
from .fem_elmer import fem_elmer_workflow, fem_spring_workflow
from .fem_layer_and_hex import (
    fem_boundary_layer_workflow,
    fem_hexahedral_solver_workflow,
)
from .fem_mechanical import fem_cyclic_workflow, fem_mechanical_workflow
from .fem_mesh_exchange import fem_mesh_exchange_workflow
from .fem_meshing import fem_meshing_workflow
from .fem_refinement import fem_refinement_workflow
from .fem_structural import fem_beam_workflow, fem_surface_workflow
from .fem_studies import fem_eigen_workflow
from .fem_thermal import fem_nonlinear_workflow, fem_thermal_workflow
from .interchange import interchange_workflow
from .mechanisms import assembly_mechanism_workflow
from .part import plate_workflow, standalone_part_workflow
from .part_advanced import imported_finishing_workflow, part_construction_workflow
from .part_design import (
    body_revision_workflow,
    part_design_26_3_workflow,
    part_design_workflow,
)
from .project_revision import clamp_revision_workflow
from .rotational import rotational_workflow
from .sketch_references import (
    projection_and_deletion_workflow,
    sketch_refinement_workflow,
)
from .sketches import sketch_workflow
from .specialty_design import specialty_design_workflow
from .tooling import tooling_workflow
from .viewport import viewport_workflow


def _cam_workflows(client: Client, directory: Path, capabilities: dict) -> None:
    workflows = [
        cam_setup_workflow,
        cam_dressup_workflow,
        cam_helical_bore_workflow,
        cam_core_milling_workflow,
        cam_hole_variants_workflow,
        cam_finishing_workflow,
        cam_path_utilities_workflow,
        cam_probing_workflow,
        cam_custom_motion_workflow,
        cam_drag_knife_workflow,
        cam_machine_workflow,
        cam_drawing_posts_workflow,
    ]
    if "indexed_3_plus_1" in capabilities["cam_rotary_routes"]:
        workflows.extend((cam_indexed_workflow, cam_tilted_workflow))
    if "continuous_4_axis_rings" in capabilities["cam_rotary_routes"]:
        workflows.append(cam_continuous_workflow)
    if "surface_3d" in capabilities["cam_3d_finishing"]:
        workflows.append(cam_three_axis_workflow)
    if capabilities["cam_3d_finishing"]:
        workflows.append(cam_three_axis_strategies_workflow)
    for workflow in workflows:
        workflow(client, directory)
        print(f"PASS {workflow.__name__}", flush=True)


def freecad_workflow(
    client: Client, directory: Path, *, cam_only: bool = False
) -> None:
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
        tooling_workflow(client, directory)
        if cam_only:
            assert capabilities["cam_milling"], capabilities
            print(
                json.dumps(
                    {
                        key: value
                        for key, value in capabilities.items()
                        if key == "freecad_build" or key.startswith("cam_")
                    },
                    sort_keys=True,
                ),
                flush=True,
            )
            assert capabilities["cam_simulation"]["background_cancellation"], (
                capabilities
            )
            assert capabilities["cam_operations"]["drill"]["available"], capabilities
            assert capabilities["cam_operations"]["waterline_experimental"][
                "experimental"
            ]
            clamp_jaw_workflow(client, directory, machine=True)
            print("PASS clamp_jaw_workflow", flush=True)
            _cam_workflows(client, directory, capabilities)
            assert client.call("read_freecad_diagnostics")["logging_enabled"]
            assert client.call("close_session")["state"] == "closed"
            return
        assert {"Part", "Sketcher"}.issubset(capabilities["available_modules"]), (
            capabilities
        )
        plate = plate_workflow(client, directory)
        document_workflow(client, directory)
        viewport_workflow(client, directory, plate)
        interchange_workflow(client, directory, plate)
        diagnostics = client.call("read_freecad_diagnostics")
        assert diagnostics["logging_enabled"], diagnostics
        assert any(
            entry["level"] == "error" and "Invalid.step" in entry["message"]
            for entry in diagnostics["entries"]
        ), diagnostics
        sketch_workflow(client, directory)
        sketch_refinement_workflow(client, directory)
        part_design_workflow(client, directory)
        body_revision_workflow(client, directory)
        if tuple(map(int, session["version"].split(".")[:2])) >= (26, 3):
            part_design_26_3_workflow(client)
            compound_body_workflow(client, directory)
            native_feature_options_workflow(client, directory)
            specialty_design_workflow(client, directory)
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
            if session["fem_mesh_results"]:
                fem_refinement_workflow(client, directory)
            if session["fem_mesh_exchange"]:
                fem_mesh_exchange_workflow(client, directory)
        if session["fem_mesh_generation"] and fem_dependencies["gmsh"]:
            fem_meshing_workflow(client, directory)
            fem_boundary_layer_workflow(client, directory)
            if run_fem:
                fem_hexahedral_solver_workflow(client, directory)
                fem_beam_workflow(client, directory)
                fem_surface_workflow(client, directory)
                fem_mechanical_workflow(client, directory)
                fem_cyclic_workflow(client, directory)
                fem_eigen_workflow(client, directory)
                fem_thermal_workflow(client, directory)
                fem_nonlinear_workflow(client, directory)
                fem_elmer_workflow(client, directory)
                fem_spring_workflow(client, directory)
        clamp_jaw_workflow(
            client,
            directory,
            analyze=run_fem,
            machine=capabilities["cam_milling"],
            analyze_assembly=run_fem,
        )
        if capabilities["cam_milling"]:
            _cam_workflows(client, directory, capabilities)
            if run_fem and session["fem_reference_repair"]:
                clamp_revision_workflow(client, directory)
        standalone_part_workflow(client, directory)
        imported_finishing_workflow(client, directory)
        part_construction_workflow(client, directory)
        native_assembly_workflow(client, directory)
        advanced_design_workflow(client, directory)
        spreadsheet_workflow(client, directory)
        assembly_mechanism_workflow(client, directory)
        if session["assembly_extended_joints"]:
            assembly_extended_joints_workflow(client, directory)
        if session["assembly_saved_simulations"]:
            assembly_saved_simulation_workflow(client, directory)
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
        "--cam-only",
        action="store_true",
        help="Run the CAM coverage and clamp regression workflows.",
    )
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
                if arguments.cam_only:
                    freecad_workflow(client, directory, cam_only=True)
                else:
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
