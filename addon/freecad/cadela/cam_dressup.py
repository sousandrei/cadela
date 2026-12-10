from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, TypedDict

import FreeCAD as App

from . import document_files
from .native import require_object, require_shape, undoable_transaction
from .protocol import CommandError
from .protocol import cam_dressup as requests

if TYPE_CHECKING:
    from . import cam

BONE_STYLES = {
    "dogbone": "Dogbone",
    "tbone_horizontal": "T-bone horizontal",
    "tbone_vertical": "T-bone vertical",
    "tbone_long_edge": "T-bone long edge",
    "tbone_short_edge": "T-bone short edge",
}


class LeadInfo(TypedDict):
    in_mm: float | None
    out_mm: float | None


class TabsInfo(TypedDict):
    width_mm: float
    height_mm: float
    positions_xy_mm: list[tuple[float, float]]


class ExtraDressups(TypedDict, total=False):
    dogbone: dict[str, str]
    array: dict[str, int | tuple[float, float]]
    mirror: dict[str, str | float | bool]
    boundary_object_id: str
    plunge_step_mm: float
    probe_map_size: tuple[int, int]
    drag_knife: dict[str, float]


class Dressups(ExtraDressups):
    ramp_angle_deg: float | None
    lead: LeadInfo | None
    tabs: TabsInfo | None


def chain(
    operation: App.DocumentObject,
) -> tuple[App.DocumentObject, list[App.DocumentObject]]:
    layers = []
    while getattr(operation, "CadelaDressupKind", ""):
        layers.append(operation)
        operation = operation.Base
        if operation is None or len(layers) > 10:
            raise CommandError(
                "invalid_cam_dressup", "The operation's dress-up chain is incomplete."
            )
    return operation, layers


def operation_member(job: App.DocumentObject, operation_id: str) -> App.DocumentObject:
    for operation in job.Operations.Group:
        if chain(operation)[0].Name == operation_id:
            return operation
    raise CommandError(
        "cam_member_not_found", f"Operation '{operation_id}' is not in this job."
    )


def settings(layers: list[App.DocumentObject]) -> Dressups:
    result: Dressups = {"ramp_angle_deg": None, "lead": None, "tabs": None}
    for layer in layers:
        kind = layer.CadelaDressupKind
        if kind == "ramp":
            result["ramp_angle_deg"] = layer.Angle.Value
        elif kind == "lead":
            result["lead"] = {
                "in_mm": layer.RadiusIn.Value if layer.LeadIn else None,
                "out_mm": layer.RadiusOut.Value if layer.LeadOut else None,
            }
        elif kind == "tabs":
            result["tabs"] = {
                "width_mm": layer.Width.Value,
                "height_mm": layer.Height.Value,
                "positions_xy_mm": [
                    (position.x, position.y) for position in layer.Positions
                ],
            }
        elif kind == "dogbone":
            result["dogbone"] = {
                "style": next(
                    key for key, name in BONE_STYLES.items() if name == layer.Style
                ),
                "side": layer.Side.lower(),
            }
        elif kind == "array":
            result["array"] = {
                "count": layer.Copies + 1,
                "step_xy_mm": (layer.Offset.x, layer.Offset.y),
            }
        elif kind == "mirror":
            axis = "x" if layer.MirrorAxis == "Y" else "y"
            result["mirror"] = {
                "axis": axis,
                "center_mm": getattr(layer.Offset, axis) / 2,
                "keep_original": layer.KeepBasePath,
            }
        elif kind == "boundary" and layer.Boundary is not None:
            source = getattr(layer, "CadelaBoundarySource", layer.Boundary)
            if source is not None:
                result["boundary_object_id"] = source.Name
        elif kind == "plunge":
            result["plunge_step_mm"] = layer.StepOver.Value
        elif kind == "probe_map":
            result["probe_map_size"] = (len(layer.GridX), len(layer.GridY))
        elif kind == "drag_knife":
            result["drag_knife"] = {
                "blade_offset_mm": layer.offset,
                "pivot_lift_mm": layer.CadelaPivotLift,
                "corner_angle_deg": layer.filterAngle.Value,
            }
    return result


def _new(
    job: App.DocumentObject, base: App.DocumentObject, kind: str
) -> App.DocumentObject:
    from . import cam

    if kind == "drag_knife":
        from . import cam_drag_knife

        path = job.Document.addObject("Path::FeaturePython", "DressupDragKnife")
        cam_drag_knife.DragKnife(path)
        path.Base = base
        cam._property(path, "String", "CadelaDressupKind", kind)
        cam._property(path, "Link", "ToolController", chain(base)[0].ToolController)
        job.Proxy.addOperation(path, base, True)
        cam_drag_knife.native.ViewProviderDressup(path.ViewObject)
        base.ViewObject.Visibility = False
        return path

    if kind == "probe_map":
        from . import cam_probe_map

        path = job.Document.addObject("Path::FeaturePython", "DressupProbeMap")
        cam_probe_map.ProbeMap(path)
        path.Base = base
        cam._property(path, "String", "CadelaDressupKind", kind)
        cam._property(path, "Link", "ToolController", chain(base)[0].ToolController)
        job.Proxy.addOperation(path, base, True)
        cam_probe_map.native.ViewProviderDressup(path.ViewObject)
        base.ViewObject.Visibility = False
        return path

    if kind in ("dogbone", "array"):
        module = "DogboneII" if kind == "dogbone" else "Array"
        path = import_module(f"Path.Dressup.{module}").Create(base)
        gui = import_module(f"Path.Dressup.Gui.{module}")
        if kind == "dogbone":
            job.Proxy.addOperation(path, base, True)
            path.ViewObject.Proxy = gui.ViewProviderDressup(path.ViewObject)
        else:
            path.ViewObject.Proxy = gui.DressupArrayViewProvider(path.ViewObject)
        cam._property(path, "String", "CadelaDressupKind", kind)
        base.ViewObject.Visibility = False
        return path

    if kind in ("boundary", "mirror", "plunge"):
        module = {
            "boundary": "Boundary2",
            "mirror": "Mirror",
            "plunge": "PlungeMilling",
        }[kind]
        native = import_module(f"Path.Dressup.Gui.{module}")
        path = job.Document.addObject("Path::FeaturePython", f"Dressup{module}")
        native.ObjectDressup(path, base)
        cam._property(path, "String", "CadelaDressupKind", kind)
        job.Proxy.addOperation(path, base, True)
        native.ViewProviderDressup(path.ViewObject)
        base.ViewObject.Visibility = False
        return path

    module, factory, name = {
        "ramp": ("Gui.RampEntry", "ObjectDressup", "DressupRampEntry"),
        "lead": ("Gui.LeadInOut", "ObjectDressup", "DressupLeadInOut"),
        "tabs": ("Tags", "ObjectTagDressup", "DressupTag"),
    }[kind]
    native = import_module(f"Path.Dressup.{module}")
    path = job.Document.addObject("Path::FeaturePython", name)
    proxy = getattr(native, factory)(path, base)
    cam._property(path, "String", "CadelaDressupKind", kind)
    job.Proxy.addOperation(path, base, True)
    proxy.setup(path)
    if kind == "tabs":
        gui = import_module("Path.Dressup.Gui.Tags")
        path.ViewObject.Proxy = gui.PathDressupTagViewProvider(path.ViewObject)
    else:
        native.ViewProviderDressup(path.ViewObject)
    base.ViewObject.Visibility = False
    return path


def _remove(
    job: App.DocumentObject,
    top: App.DocumentObject,
    base: App.DocumentObject,
    layers: list[App.DocumentObject],
) -> None:
    group = job.Operations
    for layer in layers:
        if any(parent != group and parent not in layers for parent in layer.InList):
            raise CommandError(
                "cam_dressup_in_use",
                f"{layer.Name} is referenced outside this job's dress-up chain.",
            )
    group.Group = [base if obj == top else obj for obj in group.Group]
    for layer in layers:
        helper = layer.Boundary if hasattr(layer, "CadelaBoundarySource") else None
        if helper is not None and any(parent != layer for parent in helper.InList):
            raise CommandError(
                "cam_dressup_in_use",
                "The setup boundary is referenced outside its dress-up.",
            )
        job.Document.removeObject(layer.Name)
        if helper is not None:
            job.Document.removeObject(helper.Name)
    base.ViewObject.Visibility = True


def prepare(job: App.DocumentObject, layer: App.DocumentObject) -> None:
    from . import cam

    if layer.CadelaDressupKind == "drag_knife":
        if not (
            0.01 <= layer.CadelaPivotLift < job.CadelaSafeOffset
            and 0.01 <= layer.offset <= 10
            and 1 <= layer.filterAngle.Value <= 179
        ):
            raise CommandError(
                "invalid_cam_drag_knife",
                "Use a blade offset from 0.01 to 10 mm, a corner angle from 1 to 179 degrees, and a positive pivot lift below the safe plane.",
            )
        pivot = job.Stock.Shape.BoundBox.ZMax + layer.CadelaPivotLift
        if layer.pivotheight != pivot:
            layer.pivotheight = pivot
        if layer.ToolController != layer.Base.ToolController:
            layer.ToolController = layer.Base.ToolController
        return
    if layer.CadelaDressupKind == "probe_map":
        tool = chain(layer.Base)[0].ToolController
        if not hasattr(layer, "ToolController"):
            cam._property(layer, "Link", "ToolController", tool)
        elif layer.ToolController != tool:
            layer.ToolController = tool
        return
    if layer.CadelaDressupKind != "boundary" or not hasattr(
        layer, "CadelaBoundarySource"
    ):
        return
    source = layer.CadelaBoundarySource
    if source is None or layer.Boundary is None:
        raise CommandError(
            "invalid_cam_boundary",
            "Choose a current boundary solid before regenerating paths.",
        )
    shape = cam._local_shape(job, source)
    if not shape.Solids or not shape.isValid():
        raise CommandError("invalid_cam_boundary", "Use a valid solid as the boundary.")
    layer.Boundary.Shape = shape


def verify(layer: App.DocumentObject) -> None:
    if "Invalid" in layer.State or "Error" in layer.State or not layer.Path.Commands:
        raise CommandError(
            "cam_dressup_failed", f"FreeCAD could not generate {layer.Name}."
        )
    if layer.CadelaDressupKind == "tabs" and (
        layer.Disabled or layer.Path.toGCode() == layer.Base.Path.toGCode()
    ):
        raise CommandError(
            "invalid_cam_tabs",
            "Select distinct tab positions on the final contour away from the entry point.",
        )
    if layer.CadelaDressupKind == "probe_map" and (
        layer.interpSurface.isNull()
        or layer.Path.toGCode() == layer.Base.Path.toGCode()
    ):
        raise CommandError(
            "invalid_cam_probe_map",
            "The probe map must cover and correct the cutting path.",
        )
    if layer.CadelaDressupKind == "probe_map":
        from PathScripts import PathUtils

        from . import cam

        job = PathUtils.findParentJob(layer)
        if layer.Path.BoundBox.ZMin < job.Stock.Shape.BoundBox.ZMin - cam.TOLERANCE:
            raise CommandError(
                "invalid_cam_probe_map", "Corrected Z would cut below the stock."
            )


def configure(args: requests.SetCamDressups) -> cam.Operation:
    from . import cam

    job = cam._job(args)
    document = job.Document
    document_files._ensure_idle(document)
    top = operation_member(job, args.operation_id)
    base, layers = chain(top)
    kind = getattr(base, "CadelaOperationKind", "")
    if args.drag_knife is not None and kind != "knife_profile":
        raise CommandError("invalid_cam_dressup", "Choose a knife profile operation.")
    if kind in ("knife_profile", "custom_motion") and any(
        option is not None
        for option in (
            args.ramp_angle_deg,
            args.lead,
            args.tabs,
            args.dogbone,
            args.array,
            args.mirror,
            args.boundary_object_id,
            args.plunge_step_mm,
            args.probe_map,
        )
    ):
        raise CommandError(
            "invalid_cam_dressup",
            "Use the dedicated drag-knife dress-up for knife profiles and keep custom motion unmodified.",
        )
    contour = any(
        item is not None
        for item in (
            args.tabs,
            args.lead,
            args.ramp_angle_deg,
            args.dogbone,
            args.plunge_step_mm,
        )
    )
    if (contour and kind not in {"profile", "pocket", "pocket_shape"}) or (
        args.tabs is not None and kind != "profile"
    ):
        raise CommandError(
            "invalid_cam_dressup",
            "Use a profile or pocket operation, and apply holding tabs to a profile.",
        )
    if args.tabs is not None and not 0 < args.tabs.height_mm < cam._value(
        base.StartDepth - base.FinalDepth
    ):
        raise CommandError(
            "invalid_cam_tabs",
            "Tab height must be smaller than the live cutting depth.",
        )
    if args.probe_map is not None and kind == "probe":
        raise CommandError(
            "invalid_cam_probe_map",
            "Apply measured Z correction to a cutting operation.",
        )
    current = base
    boundary = None
    if args.boundary_object_id is not None:
        boundary = require_object(document, args.boundary_object_id)
        shape = require_shape(boundary)
        if not shape.Solids or not shape.isValid():
            raise CommandError(
                "invalid_cam_boundary", "Use a valid solid as the boundary."
            )
    with cam._active(document), undoable_transaction(document, "Set CAM dress-ups"):
        if layers:
            _remove(job, top, base, layers)
        if args.drag_knife is not None:
            current = _new(job, current, "drag_knife")
            current.offset = args.drag_knife.blade_offset_mm
            current.filterAngle = args.drag_knife.corner_angle_deg
            cam._property(
                current, "Float", "CadelaPivotLift", args.drag_knife.pivot_lift_mm
            )
            prepare(job, current)
        if args.dogbone is not None:
            current = _new(job, current, "dogbone")
            current.Style = BONE_STYLES[args.dogbone.style]
            if args.dogbone.side is not None:
                current.Side = args.dogbone.side.title()
            current.Incision = "fixed"
            document.recompute()
            if base.Active and current.Path.toGCode() == base.Path.toGCode():
                raise CommandError(
                    "invalid_cam_dogbone",
                    "No eligible corners were found on the chosen side.",
                )
        if args.tabs is not None:
            current = _new(job, current, "tabs")
            current.Width = args.tabs.width_mm
            current.Height = args.tabs.height_mm
            current.Angle = 45
            current.Radius = 0
            current.Positions = [
                App.Vector(x, y, cam._value(base.FinalDepth))
                for x, y in args.tabs.positions_xy_mm
            ]
            document.recompute()
            if base.Active:
                verify(current)
        if args.lead is not None:
            current = _new(job, current, "lead")
            current.StyleIn = current.StyleOut = "Tangent"
            for suffix, length in (("In", args.lead.in_mm), ("Out", args.lead.out_mm)):
                prop = f"Radius{suffix}"
                current.setExpression(prop, None)
                setattr(current, f"Lead{suffix}", length is not None)
                setattr(current, prop, length or 0)
        if args.ramp_angle_deg is not None:
            current = _new(job, current, "ramp")
            current.Angle = args.ramp_angle_deg
            current.Method = "RampMethod3"
            current.UseStartDepth = True
        if args.plunge_step_mm is not None:
            current = _new(job, current, "plunge")
            current.setExpression("StepOver", None)
            current.StepOver = args.plunge_step_mm
            current.UseDrillingCycle = False
        if args.mirror is not None:
            current = _new(job, current, "mirror")
            along_x = args.mirror.axis == "x"
            offset = 2 * args.mirror.center_mm
            current.MirrorAxis = "Y" if along_x else "X"
            current.Offset = App.Vector(
                offset if along_x else 0, 0 if along_x else offset, 0
            )
            current.CenterModel = False
            current.KeepBasePath = args.mirror.keep_original
        if args.array is not None:
            document.recompute()
            if len(current.Path.Commands) * args.array.count > cam.MAX_COMMANDS:
                raise CommandError(
                    "cam_array_limit",
                    "Reduce the number of copies or the source path size.",
                )
            current = _new(job, current, "array")
            current.Type = "Linear1D"
            current.Copies = args.array.count - 1
            current.Offset = App.Vector(*args.array.step_xy_mm, 0)
            current.JitterPercent = 0
        if boundary is not None:
            current = _new(job, current, "boundary")
            helper = document.addObject("Part::Feature", "CadelaSetupBoundary")
            helper.ViewObject.Visibility = False
            cam._property(current, "Link", "CadelaBoundarySource", boundary)
            current.Boundary = helper
            prepare(job, current)
            current.Side = "Inside"
        if args.probe_map is not None:
            current = _new(job, current, "probe_map")
            current.GridX = list(args.probe_map.x_mm)
            current.GridY = list(args.probe_map.y_mm)
            current.Offsets = list(args.probe_map.offsets_mm)
        job.CadelaGeneratedRevision = ""
        document.recompute()
        if base.Active:
            for layer in chain(current)[1]:
                verify(layer)
            if kind != "knife_profile" or args.drag_knife is not None:
                cam._audit(current)
    return cam._operation(current, stale=True)
