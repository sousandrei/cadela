from __future__ import annotations

from importlib import import_module

import FreeCAD as App

from . import part_design, properties, sketcher
from .measurement import validate_subelement
from .native import (
    ObjectIdentity,
    object_identity,
    require_document,
    require_object,
    require_subelement,
    undoable_transaction,
)
from .protocol import CommandError
from .protocol import mechanical as requests
from .spreadsheet import require_sheet

_SHEET = "CadelaParameters"
_POINTS = {"start": 1, "end": 2, "center": 3}


def _origin_plane(body: App.DocumentObject, plane: str) -> App.DocumentObject:
    role = f"{plane.upper()}_Plane"
    for item in body.Origin.OriginFeatures:
        if item.Role == role:
            return item
    raise CommandError(
        "plane_unavailable", f"The Body has no {plane.upper()} origin plane."
    )


def _support(
    document: App.Document,
    reference: requests.Support,
) -> tuple[App.DocumentObject, str]:
    obj = require_object(document, reference.object_id)
    name = reference.subelement or ""
    if name:
        name = validate_subelement(obj, name, reference.signature)
        require_subelement(obj, name)
    return obj, name


def _plane_support(
    document: App.Document,
    body: App.DocumentObject,
    reference: requests.Support,
) -> tuple[App.DocumentObject, str]:
    import Part

    obj, name = _support(document, reference)
    if obj in body.Group:
        if not name and obj.TypeId == "PartDesign::Plane":
            return obj, name
        if name.startswith("Face") and isinstance(
            require_subelement(obj, name).Surface, Part.Plane
        ):
            return obj, name
    raise CommandError(
        "invalid_support", "Choose a planar face or datum plane in the same Body."
    )


def _attach(
    obj: App.DocumentObject, source: App.DocumentObject, name: str, offset: float
) -> None:
    obj.AttachmentSupport = (source, [name])
    obj.MapMode = "FlatFace"
    obj.AttachmentOffset = App.Placement(App.Vector(0, 0, offset), App.Rotation())


def _check(obj: App.DocumentObject) -> None:
    if not obj.isValid():
        raise CommandError("feature_failed", f"{obj.Name}: {obj.getStatusString()}")


def _update(document: App.Document, obj: App.DocumentObject) -> None:
    dependents = [dependent for dependent in obj.InListRecursive if dependent.isValid()]
    document.recompute()
    _check(obj)
    for dependent in dependents:
        _check(dependent)


def _finish_datum(
    document: App.Document, datum: App.DocumentObject, label: str | None
) -> None:
    if label is not None:
        datum.Label = label
    document.recompute()
    _check(datum)
    datum.ViewObject.Visibility = False


def create_datum_plane(
    document: App.Document, request: requests.CreateDatumPlane
) -> App.DocumentObject:
    body = part_design.require_body(document, request.body_id)
    if request.plane is not None and request.support is None:
        source, name = _origin_plane(body, request.plane), ""
    elif request.plane is None and request.support is not None:
        source, name = _plane_support(document, body, request.support)
    else:
        raise CommandError(
            "invalid_arguments", "Supply exactly one of plane or support."
        )
    datum = body.newObject("PartDesign::Plane", "DatumPlane")
    _attach(datum, source, name, request.offset_mm)
    _finish_datum(document, datum, request.label)
    return datum


def create_datum_axis(
    document: App.Document, request: requests.CreateDatumAxis
) -> App.DocumentObject:
    body = part_design.require_body(document, request.body_id)
    direction = {"x": (1, 0, 0), "y": (0, 1, 0), "z": (0, 0, 1)}[request.axis]
    datum = body.newObject("PartDesign::Line", "DatumAxis")
    datum.Placement = App.Placement(
        App.Vector(*(request.offset_mm or (0, 0, 0))),
        App.Rotation(App.Vector(0, 0, 1), App.Vector(*direction)),
    )
    _finish_datum(document, datum, request.label)
    return datum


def _body_for(obj: App.DocumentObject) -> App.DocumentObject:
    for parent in obj.InList:
        if parent.isDerivedFrom("PartDesign::Body") and obj in parent.Group:
            return parent
    raise CommandError(
        "body_required", f"{obj.Name} must belong to a Part Design Body."
    )


def _earlier(
    body: App.DocumentObject, obj: App.DocumentObject, source: App.DocumentObject
) -> None:
    members = list(body.Group)
    if source not in members or members.index(source) >= members.index(obj):
        raise CommandError(
            "invalid_support", "Choose a preceding reference in the Body."
        )


def attach_sketch(
    document: App.Document, request: requests.AttachSketch
) -> App.DocumentObject:
    obj = sketcher._require_sketch(document, request.sketch_id)
    body = _body_for(obj)
    source, name = _plane_support(document, body, request.support)
    _earlier(body, obj, source)
    _attach(obj, source, name, request.offset_mm)
    _update(document, obj)
    return obj


def create_shape_binder(
    document: App.Document, request: requests.CreateShapeBinder
) -> App.DocumentObject:
    body = part_design.require_body(document, request.body_id)
    source, name = _support(document, request.support)
    if source == body or body in source.OutListRecursive:
        raise CommandError(
            "cyclic_support", "Choose a source independent of the destination Body."
        )
    kind = "ShapeBinder" if request.kind == "shape" else "SubShapeBinder"
    binder = body.newObject(f"PartDesign::{kind}", kind)
    binder.Support = [(source, [name])]
    document.recompute()
    _check(binder)
    if binder.Shape.isNull():
        raise CommandError("feature_failed", "The binder produced no shape.")
    binder.ViewObject.Visibility = False
    return binder


def create_hole(
    document: App.Document, request: requests.CreateHole
) -> App.DocumentObject:
    import Part

    body = part_design.require_body(document, request.body_id)
    profile = sketcher._require_sketch(document, request.sketch_id)
    base = part_design._profile_base(body, profile)
    circles = [
        item
        for index, item in enumerate(profile.Geometry)
        if not profile.getConstruction(index)
    ]
    if (
        base is None
        or not circles
        or not all(isinstance(item, Part.Circle) for item in circles)
    ):
        raise CommandError(
            "invalid_profile", "Create a solid and a sketch containing only circles."
        )
    feature = body.newObject("PartDesign::Hole", "Hole")
    feature.Profile = profile
    feature.Diameter = request.diameter_mm
    feature.DrillPoint = "Flat"
    feature.Reversed = request.reversed
    if request.depth_mm is None:
        feature.DepthType = "ThroughAll"
    else:
        feature.DepthType = "Dimension"
        feature.Depth = request.depth_mm
    if (recess := request.recess) is not None:
        if recess.diameter_mm <= request.diameter_mm:
            raise CommandError(
                "invalid_arguments",
                "The recess diameter must exceed the hole diameter.",
            )
        feature.HoleCutType = recess.kind.capitalize()
        feature.HoleCutCustomValues = True
        feature.HoleCutDiameter = recess.diameter_mm
        if recess.kind == "counterbore":
            feature.HoleCutDepth = recess.depth_or_angle
        else:
            feature.HoleCutCountersinkAngle = recess.depth_or_angle
    part_design._finish_feature(document, body, base, feature)
    if feature.Shape.Volume >= base.Shape.Volume:
        raise CommandError("empty_cut", "The hole did not remove material.")
    profile.ViewObject.Visibility = False
    return feature


def _set_profile_limit(
    body: App.DocumentObject,
    feature: App.DocumentObject,
    extent: requests.Extent,
    suffix: str = "",
) -> None:
    type_name = "Type" + suffix
    up_to_face = "UpToFace" + suffix
    up_to_shape = "UpToShape" + suffix
    if extent.support is not None:
        source, name = _plane_support(body.Document, body, extent.support)
        _earlier(body, feature, source)
        native_extent = "UpToFace"
        setattr(feature, up_to_face, (source, [name]))
    elif extent.supports:
        native_extent = "UpToShape"
        sources = []
        for reference in extent.supports:
            source, name = _support(body.Document, reference)
            _earlier(body, feature, source)
            sources.append((source, [name]))
        if up_to_shape in feature.PropertiesList:
            setattr(feature, up_to_shape, sources)
    elif extent.length_mm is not None:
        native_extent = "Length"
        setattr(feature, "Length" + suffix, extent.length_mm)
    else:
        native_extent = {
            "up_to_first": "UpToFirst",
            "up_to_last": "UpToLast",
            "through_all": "ThroughAll",
        }[extent.kind]
    if native_extent not in feature.getEnumerationsOfProperty(type_name):
        raise CommandError(
            "unsupported_extent", f"{feature.TypeId} does not support {extent.kind}."
        )
    setattr(feature, type_name, native_extent)
    if native_extent != "UpToFace":
        setattr(feature, up_to_face, None)
    if native_extent != "UpToShape" and up_to_shape in feature.PropertiesList:
        setattr(feature, up_to_shape, [])
    if native_extent in ("UpToFace", "UpToShape"):
        setattr(feature, "Offset" + suffix, extent.offset_mm)


def set_profile_extent(
    document: App.Document, request: requests.SetProfileExtent
) -> App.DocumentObject:
    feature = require_object(document, request.object_id)
    if feature.TypeId not in ("PartDesign::Pad", "PartDesign::Pocket"):
        raise CommandError("invalid_feature", "Select an existing Pad or Pocket.")
    body = _body_for(feature)
    extent = request.extent
    if extent.kind in ("two_sided", "two_limits"):
        if "SideType" not in feature.PropertiesList:
            raise CommandError(
                "unsupported_extent",
                "This FreeCAD build does not expose two-sided extents.",
            )
        feature.SideType = "Two sides"
        if extent.limits is not None:
            forward, reverse = extent.limits
        else:
            forward, reverse = (
                extent,
                requests.Extent("length", extent.reverse_length_mm),
            )
        _set_profile_limit(body, feature, forward)
        _set_profile_limit(body, feature, reverse, "2")
    elif "SideType" in feature.PropertiesList:
        feature.SideType = "Symmetric" if extent.kind == "symmetric" else "One side"
        _set_profile_limit(body, feature, extent)
    else:
        feature.Midplane = extent.kind == "symmetric"
        _set_profile_limit(body, feature, extent)
    _update(document, feature)
    if not part_design.has_body_solid(body, feature):
        raise CommandError(
            "feature_failed",
            "The selected extent did not produce a valid solid result.",
        )
    return feature


def mirror_feature(
    document: App.Document, request: requests.MirrorFeature
) -> App.DocumentObject:
    body = part_design.require_body(document, request.body_id)
    source = part_design._solid_tip(body, request.feature_id)
    if request.plane is not None and request.datum_id is None:
        plane = _origin_plane(body, request.plane)
    elif request.plane is None and request.datum_id is not None:
        plane, _ = _plane_support(
            document, body, requests.Support(request.datum_id, None, None)
        )
        _earlier(body, source, plane)
    else:
        raise CommandError(
            "invalid_arguments", "Supply exactly one of plane or datum_id."
        )
    mirrored = body.newObject("PartDesign::Mirrored", "Mirrored")
    mirrored.Originals = [source]
    mirrored.MirrorPlane = (plane, [""])
    part_design._finish_feature(document, body, source, mirrored)
    if abs(mirrored.Shape.Volume - source.Shape.Volume) < 1e-9:
        raise CommandError(
            "empty_feature", "The mirror did not change the solid volume."
        )
    return mirrored


def _parameters(document: App.Document, *, create: bool) -> App.DocumentObject:
    sheet = document.getObject(_SHEET)
    if sheet is None and create:
        import_module("Spreadsheet")
        sheet = document.addObject("Spreadsheet::Sheet", _SHEET)
    if sheet is None or sheet.TypeId != "Spreadsheet::Sheet":
        raise CommandError(
            "parameter_sheet_unavailable",
            "The Cadela parameter spreadsheet is unavailable.",
        )
    return sheet


def set_named_parameter(
    document: App.Document, request: requests.SetNamedParameter
) -> App.DocumentObject:
    sheet = _parameters(document, create=True)
    cell = sheet.getCellFromAlias(request.alias)
    if cell is None:
        used = set(sheet.getNonEmptyCells())
        cell = next(
            (f"A{row}" for row in range(1, 10001) if f"A{row}" not in used), None
        )
        if cell is None:
            raise CommandError(
                "parameter_sheet_full",
                "The parameter sheet has no free cell in column A.",
            )
    unit = "" if request.unit == "unitless" else f" {request.unit}"
    sheet.set(cell, f"{request.value:.17g}{unit}")
    if sheet.getCellFromAlias(request.alias) != cell:
        sheet.setAlias(cell, request.alias)
    if sheet.getCellFromAlias(request.alias) != cell:
        raise CommandError(
            "invalid_alias", "FreeCAD did not accept the requested alias."
        )
    _update(document, sheet)
    return sheet


def bind_parameter(
    document: App.Document, request: requests.BindParameter
) -> App.DocumentObject:
    sheet = (
        _parameters(document, create=False)
        if request.sheet_id is None
        else require_sheet(document, request.sheet_id)
    )
    if not sheet.getCellFromAlias(request.alias):
        raise CommandError(
            "parameter_not_found", f"No parameter alias {request.alias!r}."
        )
    obj = require_object(document, request.object_id)
    property_name = request.property_name
    if property_name.startswith("Constraints."):
        sketch = sketcher._require_sketch(document, obj.Name)
        name = property_name.split(".", 1)[1]
        if not any(
            item.Name == name and sketch.getDriving(i)
            for i, item in enumerate(sketch.Constraints)
        ):
            raise CommandError(
                "invalid_constraint", "Choose a named driving sketch constraint."
            )
    else:
        info = properties.require_editable(obj, property_name)
        if type(info["value"]) not in (int, float):
            raise CommandError(
                "invalid_property", "Choose an editable numeric property."
            )
    obj.setExpression(property_name, f"{sheet.Name}.{request.alias}")
    _update(document, obj)
    return obj


def move_sketch_point(
    document: App.Document, request: requests.MoveSketchPoint
) -> App.DocumentObject:
    sketch = sketcher._require_sketch(document, request.sketch_id)
    position = _POINTS[request.point]
    if request.geometry_index >= sketch.GeometryCount:
        raise CommandError(
            "geometry_not_found", "The geometry index is outside the sketch."
        )
    point = App.Vector(request.x_mm, request.y_mm, 0)
    sketch.moveGeometry(request.geometry_index, position, point)
    sketcher._recompute_edit(document, sketch)
    if (sketch.getPoint(request.geometry_index, position) - point).Length > 1e-6:
        raise CommandError(
            "point_constrained", "The sketch solver could not place the point there."
        )
    return sketch


def set_sketch_element_mode(
    document: App.Document, request: requests.SetSketchElementMode
) -> App.DocumentObject:
    sketch = sketcher._require_sketch(document, request.sketch_id)
    mode = request.mode
    if mode.kind == "construction":
        if mode.index >= sketch.GeometryCount:
            raise CommandError(
                "geometry_not_found", "The geometry index is outside the sketch."
            )
        sketch.setConstruction(mode.index, mode.enabled)
    else:
        if mode.index >= sketch.ConstraintCount:
            raise CommandError(
                "constraint_not_found", "The constraint index is outside the sketch."
            )
        sketch.setDriving(mode.index, mode.enabled)
    sketcher._recompute_edit(document, sketch)
    return sketch


def execute(request: requests.Request) -> ObjectIdentity:
    document = require_document(request.document_id)
    with undoable_transaction(document, "Cadela: Mechanical design"):
        if isinstance(request, requests.CreateDatumPlane):
            obj = create_datum_plane(document, request)
        elif isinstance(request, requests.CreateDatumAxis):
            obj = create_datum_axis(document, request)
        elif isinstance(request, requests.AttachSketch):
            obj = attach_sketch(document, request)
        elif isinstance(request, requests.CreateShapeBinder):
            obj = create_shape_binder(document, request)
        elif isinstance(request, requests.CreateHole):
            obj = create_hole(document, request)
        elif isinstance(request, requests.SetProfileExtent):
            obj = set_profile_extent(document, request)
        elif isinstance(request, requests.MirrorFeature):
            obj = mirror_feature(document, request)
        elif isinstance(request, requests.SetNamedParameter):
            obj = set_named_parameter(document, request)
        elif isinstance(request, requests.BindParameter):
            obj = bind_parameter(document, request)
        elif isinstance(request, requests.MoveSketchPoint):
            obj = move_sketch_point(document, request)
        elif isinstance(request, requests.SetSketchElementMode):
            obj = set_sketch_element_mode(document, request)
        return object_identity(document, obj)
