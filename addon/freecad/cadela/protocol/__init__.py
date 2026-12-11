import json
from collections.abc import Callable
from enum import Enum
from functools import partial

from . import advanced_design as advanced_design
from . import assembly as assembly
from . import assembly_workflows as assembly_workflows
from . import body as body
from . import cam as cam
from . import cam_dressup as cam_dressup
from . import cam_machine as cam_machine
from . import cam_review as cam_review
from . import components as components
from . import documents as documents
from . import fem as fem
from . import fem_mesh as fem_mesh
from . import fem_post as fem_post
from . import interchange as interchange
from . import material as material
from . import measurement as measurement
from . import mechanical as mechanical
from . import objects as objects
from . import part as part
from . import part_design as part_design
from . import part_design_specialty as part_design_specialty
from . import scripting as scripting
from . import sketcher as sketcher
from . import spreadsheet as spreadsheet
from . import techdraw as techdraw
from . import viewport as viewport
from .arguments import CommandError as CommandError
from .objects import MAX_PROPERTY_NAMES as MAX_PROPERTY_NAMES
from .objects import Scalar as Scalar

PROTOCOL = 1
MAX_REQUEST_BYTES = 32 * 1024


class Command(Enum):
    PING = "ping"
    CLOSE = "close"
    LIST_DOCUMENTS = "list_documents"
    INSPECT_CAPABILITIES = "inspect_capabilities"
    LIST_CAM_POSTPROCESSORS = "list_cam_postprocessors"


Request = (
    Command
    | advanced_design.Request
    | assembly.Request
    | assembly_workflows.Request
    | spreadsheet.Request
    | material.Request
    | fem.Request
    | fem_mesh.Request
    | fem_post.Request
    | cam.Request
    | cam_dressup.SetCamDressups
    | cam_machine.SetCamMachine
    | cam_machine.SelectCamMachine
    | cam_machine.ListCamMachines
    | cam_machine.ExportCamMachine
    | cam_machine.ImportCamMachine
    | cam_review.ReviewCamJob
    | scripting.RunPython
    | techdraw.Request
    | mechanical.Request
    | body.Request
    | part_design_specialty.Request
    | part.Request
    | documents.CreateDocument
    | documents.OpenDocument
    | documents.SaveDocument
    | documents.SaveDocumentAs
    | documents.GetDocument
    | documents.ActivateDocument
    | documents.CloseDocument
    | documents.DiscardDocument
    | documents.UndoDocument
    | documents.RedoDocument
    | documents.RecomputeDocument
    | objects.CreateBox
    | objects.InspectObject
    | objects.ListObjects
    | objects.SetProperty
    | viewport.CaptureView
    | viewport.GetSelection
    | measurement.MeasureObject
    | measurement.ListSubelements
    | measurement.ResolveSubelement
    | measurement.InspectShape
    | objects.ObjectTarget
    | viewport.SetSelection
    | viewport.ClearSelection
    | viewport.FitView
    | viewport.SetViewOrientation
    | interchange.ImportStep
    | interchange.ExportStep
    | interchange.ExportStl
    | sketcher.CreateRectangleSketch
    | sketcher.CreateCircleSketch
    | sketcher.CreateSketch
    | sketcher.SketchTarget
    | sketcher.NameSketchConstraint
    | part_design.CreateBody
    | part_design.CreatePad
    | part_design.PocketThroughAll
    | part_design.InspectBody
    | part_design.PocketSketch
    | part_design.LinearPattern
    | part_design.RotateProfile
    | part_design.HelicalProfile
    | part_design.PolarPattern
    | part_design.ChamferEdges
    | part_design.FilletEdges
    | components.CreateLinkedComponent
    | components.InspectLinkedComponent
    | components.MeasureClearance
)


_PARSERS: dict[str, Callable[[object], Request]] = {
    **advanced_design.PARSERS,
    **assembly.PARSERS,
    **assembly_workflows.PARSERS,
    **spreadsheet.PARSERS,
    **material.PARSERS,
    **fem.PARSERS,
    **fem_mesh.PARSERS,
    **fem_post.PARSERS,
    **cam.PARSERS,
    **cam_machine.PARSERS,
    "set_cam_dressups": cam_dressup.parse,
    "review_cam_job": cam_review.parse,
    "run_python": scripting.parse,
    **techdraw.PARSERS,
    **part.PARSERS,
    **mechanical.PARSERS,
    **body.PARSERS,
    **part_design_specialty.PARSERS,
    "create_document": documents.parse_create_document,
    "open_document": documents.parse_open_document,
    "save_document": documents.parse_save_document,
    "save_document_as": documents.parse_save_document_as,
    "get_document": documents.parse_get_document,
    "activate_document": partial(
        documents.parse_document_target, target=documents.ActivateDocument
    ),
    "close_document": partial(
        documents.parse_document_target, target=documents.CloseDocument
    ),
    "discard_document": partial(
        documents.parse_document_target, target=documents.DiscardDocument
    ),
    "undo_document": partial(
        documents.parse_document_target, target=documents.UndoDocument
    ),
    "redo_document": partial(
        documents.parse_document_target, target=documents.RedoDocument
    ),
    "recompute_document": partial(
        documents.parse_document_target, target=documents.RecomputeDocument
    ),
    "create_box": objects.parse_create_box,
    "inspect_object": objects.parse_inspect_object,
    "list_objects": objects.parse_list_objects,
    "inspect_document_dependencies": partial(
        objects.parse_list_objects, target=objects.InspectDocumentDependencies
    ),
    "set_property": objects.parse_set_property,
    "capture_view": viewport.parse_capture_view,
    "get_selection": viewport.parse_get_selection,
    "measure_object": measurement.parse_measure_object,
    "get_object_dependencies": objects.parse_object_target,
    "delete_object": objects.parse_delete_object,
    "set_object_placement": objects.parse_set_object_placement,
    "set_object_visibility": objects.parse_set_object_visibility,
    "set_selection": viewport.parse_set_selection,
    "clear_selection": partial(
        documents.parse_document_target, target=viewport.ClearSelection
    ),
    "fit_view": partial(documents.parse_document_target, target=viewport.FitView),
    "set_view_orientation": viewport.parse_set_view_orientation,
    "measure_subelement": measurement.parse_measure_subelement,
    "list_subelements": measurement.parse_list_subelements,
    "resolve_subelement": measurement.parse_resolve_subelement,
    "inspect_shape": measurement.parse_inspect_shape,
    "remove_sketch_geometry": sketcher.parse_remove_geometry,
    "remove_sketch_constraints": sketcher.parse_remove_constraints,
    "import_step": interchange.parse_import_step,
    "export_step": interchange.parse_export_step,
    "export_stl": interchange.parse_export_stl,
    "create_rectangle_sketch": sketcher.parse_create_rectangle_sketch,
    "create_circle_sketch": sketcher.parse_create_circle_sketch,
    "create_sketch": sketcher.parse_create_sketch,
    "inspect_sketch": sketcher.parse_inspect_sketch,
    "add_sketch_geometry": sketcher.parse_add_sketch_geometry,
    "add_sketch_external_geometry": sketcher.parse_external_projection,
    "add_sketch_constraints": sketcher.parse_add_sketch_constraints,
    "set_sketch_constraint": sketcher.parse_set_sketch_constraint,
    "name_sketch_constraint": sketcher.parse_name_constraint,
    "create_body": part_design.parse_create_body,
    "create_pad": part_design.parse_create_pad,
    "pocket_through_all": part_design.parse_pocket_through_all,
    "inspect_body": part_design.parse_inspect_body,
    "pocket_sketch": part_design.parse_pocket_sketch,
    "linear_pattern": part_design.parse_linear_pattern,
    "revolve_sketch": partial(
        part_design.parse_rotation, target=part_design.RevolveSketch
    ),
    "groove_sketch": partial(
        part_design.parse_rotation, target=part_design.GrooveSketch
    ),
    "additive_helix": partial(
        part_design.parse_helix, target=part_design.AdditiveHelix
    ),
    "subtractive_helix": partial(
        part_design.parse_helix, target=part_design.SubtractiveHelix
    ),
    "polar_pattern": part_design.parse_polar_pattern,
    "chamfer_edges": part_design.parse_chamfer_edges,
    "fillet_edges": part_design.parse_fillet_edges,
    "create_linked_component": components.parse_create_linked_component,
    "inspect_linked_component": components.parse_inspect_linked_component,
    "measure_clearance": components.parse_measure_clearance,
}


def decode_request(line: bytes) -> Request:
    try:
        payload: object = json.loads(line)
    except (ValueError, RecursionError) as error:
        raise CommandError("invalid_request", "Expected a JSON request.") from error
    if not isinstance(payload, dict):
        raise CommandError("invalid_request", "Expected a JSON object.")

    version = payload.get("protocol")
    if type(version) is not int or version != PROTOCOL:
        raise CommandError("invalid_request", f"Expected protocol version {PROTOCOL}.")

    command = payload.get("command")
    if command in (
        "ping",
        "close",
        "list_documents",
        "inspect_capabilities",
        "list_cam_postprocessors",
    ):
        if "params" in payload:
            raise CommandError("invalid_arguments", f"{command} takes no parameters.")
        return Command(command)

    parser = _PARSERS.get(command) if isinstance(command, str) else None
    if parser is None:
        raise CommandError(
            "unknown_command", "The FreeCAD bridge does not support this command."
        )
    return parser(payload.get("params"))
