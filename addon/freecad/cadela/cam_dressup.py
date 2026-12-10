from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, TypedDict

import FreeCAD as App

from . import document_files
from .native import undoable_transaction
from .protocol import CommandError
from .protocol import cam_dressup as requests

if TYPE_CHECKING:
    from . import cam


class LeadInfo(TypedDict):
    in_mm: float | None
    out_mm: float | None


class TabsInfo(TypedDict):
    width_mm: float
    height_mm: float
    positions_xy_mm: list[tuple[float, float]]


class Dressups(TypedDict):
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
        if operation is None or len(layers) > 3:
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
    return result


def _new(
    job: App.DocumentObject, base: App.DocumentObject, kind: str
) -> App.DocumentObject:
    from . import cam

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
        job.Document.removeObject(layer.Name)
    base.ViewObject.Visibility = True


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


def configure(args: requests.SetCamDressups) -> cam.Operation:
    from . import cam

    job = cam._job(args)
    document = job.Document
    document_files._ensure_idle(document)
    top = operation_member(job, args.operation_id)
    base, layers = chain(top)
    kind = getattr(base, "CadelaOperationKind", "")
    if kind not in {"profile", "pocket"} or (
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
    current = base
    with cam._active(document), undoable_transaction(document, "Set CAM dress-ups"):
        if layers:
            _remove(job, top, base, layers)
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
        job.CadelaGeneratedRevision = ""
        document.recompute()
        if base.Active:
            for layer in chain(current)[1]:
                verify(layer)
            cam._audit(current)
    return cam._operation(current, stale=True)
