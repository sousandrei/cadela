from importlib import import_module
from importlib.util import find_spec
from typing import TypedDict

import FreeCAD as App

from . import (
    advanced_design,
    assembly,
    assembly_simulation,
    assembly_workflows,
    body,
    cam,
    cam_3d,
    cam_dressup,
    cam_library,
    cam_machine,
    cam_post,
    cam_review,
    cam_rotary,
    cam_stock,
    components,
    document_files,
    fem,
    fem_assembly,
    fem_elmer,
    fem_frames,
    fem_mesh,
    fem_meshing,
    fem_post,
    fem_post_data,
    fem_results,
    interchange,
    material,
    measurement,
    mechanical,
    objects,
    part,
    part_design,
    scripting,
    sketcher,
    specialty_design,
    spreadsheet,
    techdraw,
    view,
)
from .native import ObjectIdentity
from .protocol import Command, Request, documents, viewport
from .protocol import advanced_design as advanced_requests
from .protocol import assembly as assembly_requests
from .protocol import assembly_workflows as workflow_requests
from .protocol import body as body_requests
from .protocol import cam as cam_requests
from .protocol import cam_dressup as dressup_requests
from .protocol import cam_machine as machine_requests
from .protocol import cam_review as review_requests
from .protocol import components as component_requests
from .protocol import fem as fem_requests
from .protocol import fem_mesh as fem_mesh_requests
from .protocol import fem_post as fem_post_requests
from .protocol import interchange as interchange_requests
from .protocol import material as material_requests
from .protocol import measurement as measurement_requests
from .protocol import mechanical as mechanical_requests
from .protocol import objects as object_requests
from .protocol import part as standalone_requests
from .protocol import part_design as part_requests
from .protocol import part_design_specialty as specialty_requests
from .protocol import scripting as scripting_requests
from .protocol import sketcher as sketch_requests
from .protocol import spreadsheet as sheet_requests
from .protocol import techdraw as drawing_requests


class CamOperation(TypedDict):
    available: bool
    requires: list[str]
    experimental: bool


class CamSimulation(TypedDict):
    stock_modes: list[str]
    fixture_review_modes: list[str]
    installed_native_viewers: list[str]
    background_cancellation: bool


class Capabilities(TypedDict):
    freecad_build: list[str]
    available_modules: list[str]
    dependency_executables: dict[str, str | None]
    static_fem: bool
    cam_milling: bool
    cam_setups: bool
    cam_3d_finishing: list[str]
    cam_rotary_routes: list[str]
    cam_operations: dict[str, CamOperation]
    cam_simulation: CamSimulation
    fem_interfaces: bool
    fem_result_pipelines: bool


def _cam_coverage(
    finishing: list[str], rotary: list[str]
) -> tuple[dict[str, CamOperation], CamSimulation]:
    if not cam.available():
        return {}, {
            "stock_modes": [],
            "fixture_review_modes": [],
            "installed_native_viewers": [],
            "background_cancellation": False,
        }
    path = import_module("Path")
    operations: dict[str, CamOperation] = {}
    for kind, module in {
        **{kind: f"Path.Op.{factory}" for kind, factory in cam.FACTORIES.items()},
        "from_shape": "Path.Op.Gui.PathShape",
        "custom_motion": "Path",
        "rotary_surface": "Path.Op.RotarySurface",
    }.items():
        present = find_spec(module) is not None
        requires = ["FreeCAD CAM"]
        if kind == "v_carve":
            present &= hasattr(getattr(path, "Voronoi", None), "Diagram")
            requires.append("OpenVoronoi")
        if kind in {"surface_3d", "waterline", "rotary_surface"}:
            requires.append("OpenCAMLib")
            if kind == "rotary_surface":
                present &= "continuous_4_axis_rings" in rotary
            else:
                present &= any(mode.startswith(kind) for mode in finishing)
        operations[kind] = {
            "available": present,
            "requires": requires,
            "experimental": False,
        }
    operations["waterline_experimental"] = {
        "available": "waterline_experimental" in finishing,
        "requires": ["FreeCAD CAM", "OpenCAMLib"],
        "experimental": True,
    }
    stock_modes = ["flat"]
    review_modes = ["flat"]
    if "indexed_3_plus_1" in rotary:
        stock_modes.append("indexed")
        review_modes.append("indexed")
    if "continuous_4_axis_rings" in rotary:
        review_modes.append("continuous_rotary")
        try:
            cam_stock._shapely()
        except cam.CommandError:
            pass
        else:
            stock_modes.append("continuous_rotary_ball_end")
    return operations, {
        "stock_modes": stock_modes,
        "fixture_review_modes": review_modes,
        "background_cancellation": True,
        "installed_native_viewers": [
            label
            for label, module in (
                ("legacy", "PathSimulator"),
                ("opengl", "CAMSimulator"),
            )
            if find_spec(module) is not None
        ],
    }


def _capabilities() -> Capabilities:
    modules = (
        "Part",
        "PartDesign",
        "Sketcher",
        "Spreadsheet",
        "Materials",
        "Assembly",
        "Path",
        "Fem",
        "TechDraw",
        "ifcopenshell",
    )
    finishing = cam_3d.finishing_strategies()
    rotary = cam_rotary.routes()
    operations, simulation = _cam_coverage(finishing, rotary)
    return {
        "freecad_build": App.Version(),
        "available_modules": [name for name in modules if find_spec(name) is not None],
        "dependency_executables": {
            "gmsh": fem.dependency_path("Gmsh", "gmsh"),
            "ccx": fem.dependency_path("Ccx", "ccx"),
            "netgen_console": fem_meshing.netgen_console(),
            **fem_elmer.dependencies(),
        },
        "static_fem": fem.available(),
        "cam_milling": cam.available(),
        "cam_setups": cam.available(),
        "cam_3d_finishing": finishing,
        "cam_rotary_routes": rotary,
        "cam_operations": operations,
        "cam_simulation": simulation,
        "fem_interfaces": fem.available(),
        "fem_result_pipelines": fem_post.available(),
    }


Result = (
    document_files.DocumentList
    | document_files.DocumentInfo
    | document_files.DocumentState
    | document_files.DocumentClose
    | document_files.DiscardedDocument
    | document_files.RecomputeReport
    | objects.ObjectInfo
    | objects.ObjectList
    | objects.ObjectInspection
    | objects.PropertyChange
    | objects.ObjectDependencies
    | objects.DocumentDependencies
    | objects.PlacementChange
    | objects.VisibilityChange
    | view.FittedView
    | view.OrientedView
    | measurement.FaceMeasurement
    | measurement.EdgeMeasurement
    | interchange.StepImport
    | interchange.ExportedFile
    | interchange.StlExport
    | view.Capture
    | measurement.Measurement
    | view.Selection
    | ObjectIdentity
    | sketcher.RectangleSketch
    | part_design.Pad
    | sketcher.CircleSketch
    | sketcher.SketchState
    | sketcher.GeometryAddition
    | sketcher.ConstraintAddition
    | sketcher.ConstraintChange
    | sketcher.SketchRemoval
    | sketcher.ExternalAddition
    | measurement.SubelementPage
    | measurement.ResolvedSubelement
    | measurement.ShapeInspection
    | Capabilities
    | part_design.Pocket
    | specialty_design.Shaft
    | specialty_design.ShaftAnalysis
    | part_design.BodyState
    | part_design.DepthPocket
    | part_design.Pattern
    | part_design.RotationalFeature
    | part_design.HelicalFeature
    | part_design.PolarPattern
    | part_design.Chamfer
    | part_design.Fillet
    | components.LinkedComponent
    | measurement.Clearance
    | part.ImportedParts
    | part.PartExport
    | assembly.AssemblyInfo
    | assembly.AssemblyComponent
    | assembly.AssemblyJoint
    | assembly.AssemblySolve
    | assembly.AssemblyMotion
    | assembly_workflows.AssemblyMotionStudy
    | assembly_simulation.AssemblySimulation
    | assembly_simulation.SimulationRun
    | assembly_workflows.AssemblyBom
    | advanced_design.FeatureState
    | spreadsheet.Cells
    | material.MaterialPage
    | material.ObjectMaterial
    | fem.Analysis
    | fem.AnalysisInspection
    | fem.Run
    | fem.Results
    | fem_frames.Frames
    | fem.ResultsFile
    | fem_mesh.MeshInfo
    | fem_mesh.GroupPage
    | fem_mesh.MeshImport
    | fem_mesh.MeshExport
    | fem_mesh.GeometryGroup
    | fem_mesh.MeshWithSet
    | fem_results.SavedResult
    | fem_post.Pipeline
    | fem_post_data.Query
    | fem_post_data.Exported
    | cam.Job
    | cam.Tool
    | cam.Operation
    | cam.PathPage
    | cam.Program
    | cam_machine.MachineEntry
    | cam_machine.MachineLibrary
    | cam_post.PostInventory
    | cam_stock.StockResult
    | cam_stock.SimulationRun
    | scripting.ScriptResult
    | cam_review.Review
    | cam_library.AssetPage
    | cam_library.ToolFile
    | techdraw.DrawingPage
    | techdraw.DrawingView
    | techdraw.DrawingEdges
    | techdraw.DrawingDimension
)


def execute(request: Request) -> Result | None:
    if isinstance(request, scripting_requests.RunPython):
        return scripting.run(request)
    if isinstance(request, fem_mesh_requests.StartFemMesh):
        return fem_meshing.start(request)
    if isinstance(request, fem_mesh_requests.ReadFemMeshGroup):
        return fem_mesh.read_group(request)
    if isinstance(request, fem_mesh_requests.ExportFemMesh):
        return fem_mesh.export_mesh(request)
    if isinstance(request, fem_mesh_requests.InspectFemMesh):
        return fem_mesh.inspect(request)
    if isinstance(request, fem_mesh_requests.ImportFemMesh):
        return fem_mesh.import_mesh(request)
    if isinstance(request, fem_mesh_requests.SetFemMeshGroup):
        return fem_mesh.set_geometry_group(request)
    if isinstance(request, fem_mesh_requests.AddFemMeshSet):
        return fem_mesh.add_set(request)
    if isinstance(request, cam_requests.ListCamToolAssets):
        return cam_library.list_assets(request)
    if isinstance(request, cam_requests.ExportCamToolBit):
        return cam_library.export_tool(request)
    if isinstance(request, cam_requests.ConfigureCamSetup):
        return cam.configure_setup(request)
    if isinstance(request, machine_requests.SetCamMachine):
        return cam_machine.set_machine(request)
    if isinstance(request, machine_requests.ListCamMachines):
        return cam_machine.list_machines(request)
    if isinstance(request, machine_requests.SelectCamMachine):
        return cam_machine.select_machine(request)
    if isinstance(request, machine_requests.ImportCamMachine):
        return cam_machine.import_machine(request)
    if isinstance(request, machine_requests.ExportCamMachine):
        return cam_machine.export_machine(request)
    if isinstance(request, cam_requests.StartCamStockSimulation):
        return cam_stock.start(request)
    if isinstance(request, cam_requests.InspectCamStockSimulation):
        return cam_stock.status(request)
    if isinstance(request, cam_requests.CancelCamStockSimulation):
        return cam_stock.cancel(request)
    if isinstance(request, cam_requests.SimulateCamStock):
        return cam_stock.simulate(request)
    if isinstance(request, fem_requests.CreateMultipartFemAnalysis):
        return fem_assembly.create_analysis(request)
    if isinstance(request, cam_requests.CreateCamJob):
        return cam.create_job(request)
    if isinstance(request, cam_requests.InspectCamJob):
        return cam.inspect_job(request)
    if isinstance(request, cam_requests.AddCamTool):
        return cam.add_tool(request)
    if isinstance(request, cam_requests.SetCamOperation):
        return cam.set_operation(request)
    if isinstance(request, dressup_requests.SetCamDressups):
        return cam_dressup.configure(request)
    if isinstance(request, review_requests.ReviewCamJob):
        return cam_review.review(request)
    if isinstance(request, cam_requests.OrderCamOperations):
        return cam.order_operations(request)
    if isinstance(request, cam_requests.CopyCamOperation):
        return cam.copy_operation(request)
    if isinstance(request, cam_requests.GenerateCamPaths):
        return cam.generate_paths(request)
    if isinstance(request, cam_requests.InspectCamPath):
        return cam.inspect_path(request)
    if isinstance(request, cam_requests.PostprocessCamJob):
        return cam.postprocess(request)
    if isinstance(request, fem_requests.CreateFemAnalysis):
        return fem.create_analysis(request)
    if isinstance(request, fem_requests.RepairFemMaterialRegions):
        return fem_assembly.repair_material_regions(request)
    if isinstance(request, fem_requests.ConfigureFemMesh):
        return fem.configure_mesh(request)
    if isinstance(request, fem_requests.SetFemMeshRegion):
        return fem.set_mesh_region(request)
    if isinstance(request, fem_requests.InspectFemAnalysis):
        return fem.inspect_analysis(request)
    if isinstance(request, fem_requests.StartFemAnalysis):
        return fem.start_analysis(request)
    if isinstance(request, fem_requests.InspectFemRun):
        return fem.inspect_run(request)
    if isinstance(request, fem_requests.CancelFemRun):
        return fem.cancel_run(request)
    if isinstance(request, fem_requests.ListFemResultFrames):
        return fem.list_result_frames(request)
    if isinstance(request, fem_requests.ReadFemResults):
        return fem.read_results(request)
    if isinstance(request, fem_requests.ExportFemResults):
        return fem.export_results(request)
    if isinstance(request, fem_requests.ExportFemSolverFiles):
        return fem.export_solver_files(request)
    if isinstance(request, fem_requests.SaveFemResult):
        return fem_results.save(request)
    if isinstance(request, fem_requests.ReadSavedFemResult):
        return fem_results.read(request)
    if isinstance(request, fem_requests.InspectSavedFemResult):
        return fem_results.inspect(request)
    if isinstance(request, fem_post_requests.Create):
        return fem_post.create(request)
    if isinstance(request, fem_post_requests.SetFrame):
        return fem_post.set_frame(request)
    if isinstance(request, fem_post_requests.Query):
        return fem_post_data.query(request)
    if isinstance(request, fem_post_requests.Export):
        return fem_post_data.export(request)
    if isinstance(request, fem_post_requests.Inspect):
        return fem_post.inspect(request)
    if isinstance(request, workflow_requests.SampleAssemblyMotion):
        return assembly_workflows.sample_assembly_motion(request)
    if isinstance(request, workflow_requests.CreateAssemblySimulation):
        return assembly_simulation.create_assembly_simulation(request)
    if isinstance(request, workflow_requests.InspectAssemblySimulation):
        return assembly_simulation.inspect_assembly_simulation(request)
    if isinstance(request, workflow_requests.RunAssemblySimulation):
        return assembly_simulation.run_assembly_simulation(request)
    if isinstance(request, workflow_requests.CreateAssemblySnapshot):
        return assembly_workflows.create_assembly_snapshot(request)
    if isinstance(request, workflow_requests.RestoreAssemblySnapshot):
        return assembly_workflows.restore_assembly_snapshot(request)
    if isinstance(request, workflow_requests.CreateAssemblyExplodedView):
        return assembly_workflows.create_assembly_exploded_view(request)
    if isinstance(request, workflow_requests.MaterializeAssemblyExplodedView):
        return assembly_workflows.materialize_assembly_exploded_view(request)
    if isinstance(request, workflow_requests.InspectAssemblyBom):
        return assembly_workflows.inspect_assembly_bom(request)
    if isinstance(request, workflow_requests.ExportAssemblyBom):
        return assembly_workflows.export_assembly_bom(request)
    if isinstance(request, drawing_requests.CreateDrawingPage):
        return techdraw.create_drawing_page(request)
    if isinstance(request, drawing_requests.SetDrawingTitleBlock):
        return techdraw.set_drawing_title_block(request)
    if isinstance(request, drawing_requests.CreateDrawingView):
        return techdraw.create_drawing_view(request)
    if isinstance(request, drawing_requests.InspectDrawingView):
        return techdraw.inspect_drawing_view(request)
    if isinstance(request, drawing_requests.AddDrawingDimension):
        return techdraw.add_drawing_dimension(request)
    if isinstance(request, drawing_requests.AddDrawingAnnotation):
        return techdraw.add_drawing_annotation(request)
    if isinstance(request, drawing_requests.ExportDrawing):
        return techdraw.export_drawing(request)
    if isinstance(request, drawing_requests.DrawingPageTarget):
        return techdraw.inspect_drawing_page(request)
    if isinstance(request, material_requests.ListMaterials):
        return material.list_materials(request)
    if isinstance(request, material_requests.AssignMaterial):
        return material.assign_material(request)
    if isinstance(request, material_requests.InspectMaterial):
        return material.inspect_material(request)
    if isinstance(request, sheet_requests.ImportSpreadsheetCsv):
        return spreadsheet.import_spreadsheet_csv(request)
    if isinstance(request, sheet_requests.ExportSpreadsheetCsv):
        return spreadsheet.export_spreadsheet_csv(request)
    if isinstance(request, sheet_requests.CopyParameterTable):
        return spreadsheet.copy_parameter_table(request)
    if isinstance(request, sheet_requests.CreateSpreadsheet):
        return spreadsheet.create_spreadsheet(request)
    if isinstance(request, sheet_requests.ReadSpreadsheetCells):
        return spreadsheet.read_spreadsheet_cells(request)
    if isinstance(request, sheet_requests.SetSpreadsheetCells):
        return spreadsheet.set_spreadsheet_cells(request)
    if isinstance(request, advanced_requests.LoftProfiles):
        return advanced_design.loft_profiles(request)
    if isinstance(request, advanced_requests.SweepProfile):
        return advanced_design.sweep_profile(request)
    if isinstance(request, advanced_requests.ShellThickness):
        return advanced_design.shell_thickness(request)
    if isinstance(request, advanced_requests.DraftFaces):
        return advanced_design.draft_faces(request)
    if isinstance(request, advanced_requests.MultiTransform):
        return advanced_design.multi_transform(request)
    if isinstance(request, sketch_requests.NameSketchConstraint):
        return sketcher.name_sketch_constraint(request)
    if isinstance(request, assembly_requests.CreateAssembly):
        return assembly.create_assembly(request)
    if isinstance(request, assembly_requests.InspectAssembly):
        return assembly.inspect_assembly(request)
    if isinstance(request, assembly_requests.InsertAssemblyComponent):
        return assembly.insert_assembly_component(request)
    if isinstance(request, assembly_requests.RelinkAssemblyComponent):
        return assembly.relink_assembly_component(request)
    if isinstance(request, assembly_requests.SetComponentGrounded):
        return assembly.set_component_grounded(request)
    if isinstance(request, assembly_requests.CreateAssemblyJoint):
        return assembly.create_assembly_joint(request)
    if isinstance(request, assembly_requests.EditAssemblyJoint):
        return assembly.edit_assembly_joint(request)
    if isinstance(request, assembly_requests.InspectAssemblyJoint):
        return assembly.inspect_assembly_joint(request)
    if isinstance(request, assembly_requests.SolveAssembly):
        return assembly.solve_assembly(request)
    if isinstance(request, assembly_requests.SetAssemblyJointPosition):
        return assembly.set_assembly_joint_position(request)
    if isinstance(request, standalone_requests.Request):
        return part.execute(request)
    if isinstance(request, mechanical_requests.Request):
        return mechanical.execute(request)
    if isinstance(request, body_requests.Request):
        return body.execute(request)
    if isinstance(request, specialty_requests.Request):
        return specialty_design.execute(request)
    if request is Command.INSPECT_CAPABILITIES:
        return _capabilities()
    if request is Command.LIST_CAM_POSTPROCESSORS:
        return cam_post.inventory()
    if request is Command.LIST_DOCUMENTS:
        return document_files.list_documents()
    if isinstance(request, documents.GetDocument):
        return document_files.get_document(request)
    if isinstance(request, documents.ActivateDocument):
        return document_files.activate_document(request)
    if isinstance(request, documents.DiscardDocument):
        return document_files.discard_document(request)
    if isinstance(request, (documents.UndoDocument, documents.RedoDocument)):
        return document_files.change_history(request)
    if isinstance(request, documents.RecomputeDocument):
        return document_files.recompute_document(request)
    if isinstance(request, documents.CreateDocument):
        return document_files.create_document(request)
    if isinstance(request, documents.OpenDocument):
        return document_files.open_request(request)
    if isinstance(request, documents.SaveDocument):
        return document_files.save_request(request)
    if isinstance(request, documents.SaveDocumentAs):
        return document_files.save_as_request(request)
    if isinstance(request, object_requests.CreateBox):
        return objects.create_box(request)
    if isinstance(request, object_requests.InspectDocumentDependencies):
        return objects.inspect_document_dependencies(request)
    if isinstance(request, object_requests.ListObjects):
        return objects.list_objects(request)
    if isinstance(request, object_requests.InspectObject):
        return objects.inspect_object(request)
    if isinstance(request, object_requests.SetProperty):
        return objects.set_property(request)
    if isinstance(request, object_requests.SetObjectPlacement):
        return objects.set_object_placement(request)
    if isinstance(request, object_requests.SetObjectVisibility):
        return objects.set_object_visibility(request)
    if isinstance(request, object_requests.DeleteObject):
        return objects.delete_object(request)
    if isinstance(request, object_requests.ObjectTarget):
        return objects.get_object_dependencies(request)
    if isinstance(request, viewport.SetSelection):
        return view.set_selection(request)
    if isinstance(request, viewport.ClearSelection):
        return view.clear_selection(request)
    if isinstance(request, viewport.FitView):
        return view.fit_view(request)
    if isinstance(request, viewport.SetViewOrientation):
        return view.set_view_orientation(request)
    if isinstance(request, viewport.CaptureView):
        return view.capture_view(request)
    if isinstance(request, measurement_requests.MeasureSubelement):
        return measurement.measure_subelement(request)
    if isinstance(request, measurement_requests.ListSubelements):
        return measurement.list_subelements(request)
    if isinstance(request, measurement_requests.ResolveSubelement):
        return measurement.resolve_subelement(request)
    if isinstance(request, measurement_requests.InspectShape):
        return measurement.inspect_shape(request)
    if isinstance(request, measurement_requests.MeasureObject):
        return measurement.measure_object(request)
    if isinstance(request, interchange_requests.ImportStep):
        return interchange.import_step(request)
    if isinstance(request, interchange_requests.ExportStep):
        return interchange.export_step(request)
    if isinstance(request, interchange_requests.ExportStl):
        return interchange.export_stl(request)
    if isinstance(request, viewport.GetSelection):
        return view.get_selection(request)
    if isinstance(request, part_requests.CreateBody):
        return part_design.new_body(request)
    if isinstance(request, sketch_requests.CreateRectangleSketch):
        return sketcher.rectangle_sketch(request)
    if isinstance(request, part_requests.CreatePad):
        return part_design.pad_sketch(request)
    if isinstance(request, sketch_requests.CreateCircleSketch):
        return sketcher.circle_sketch(request)
    if isinstance(request, sketch_requests.CreateSketch):
        return sketcher.create_sketch(request)
    if isinstance(request, sketch_requests.AddSketchGeometry):
        return sketcher.add_sketch_geometry(request)
    if isinstance(request, sketch_requests.AddSketchConstraints):
        return sketcher.add_sketch_constraints(request)
    if isinstance(request, sketch_requests.SetSketchConstraint):
        return sketcher.set_sketch_constraint(request)
    if isinstance(
        request,
        (sketch_requests.RemoveSketchGeometry, sketch_requests.RemoveSketchConstraints),
    ):
        return sketcher.remove_entries(request)
    if isinstance(request, sketch_requests.ExternalProjection):
        return sketcher.add_external_geometry(request)
    if isinstance(request, sketch_requests.SketchTarget):
        return sketcher.inspect_sketch(request)
    if isinstance(request, part_requests.PocketThroughAll):
        return part_design.cut_through_all(request)
    if isinstance(request, part_requests.InspectBody):
        return part_design.inspect_body(request)
    if isinstance(request, part_requests.PocketSketch):
        return part_design.pocket_sketch(request)
    if isinstance(request, part_requests.LinearPattern):
        return part_design.linear_pattern(request)
    if isinstance(request, part_requests.RotateProfile):
        return part_design.rotate_profile(request)
    if isinstance(request, part_requests.HelicalProfile):
        return part_design.helical_profile(request)
    if isinstance(request, part_requests.PolarPattern):
        return part_design.polar_pattern(request)
    if isinstance(request, part_requests.ChamferEdges):
        return part_design.chamfer_edges(request)
    if isinstance(request, part_requests.FilletEdges):
        return part_design.fillet_edges(request)
    if isinstance(request, component_requests.CreateLinkedComponent):
        return components.create_linked_component(request)
    if isinstance(request, component_requests.InspectLinkedComponent):
        return components.inspect_linked_component(request)
    if isinstance(request, component_requests.MeasureClearance):
        return measurement.measure_clearance(request)
    return None
