from __future__ import annotations

import FreeCAD as App

from .mechanical import _earlier, _plane_support, _support
from .native import (
    ObjectIdentity,
    object_identity,
    require_document,
    require_object,
    require_shape,
    require_subelement,
    undoable_transaction,
)
from .part_design import (
    BodyState,
    _finish_feature,
    _origin_axis,
    _solid_tip,
    body_state,
    create_body,
    require_body,
)
from .protocol import CommandError
from .protocol import body as requests


def _member(body: App.DocumentObject, feature_id: str) -> App.DocumentObject:
    feature = require_object(body.Document, feature_id)
    if feature not in body.Group:
        raise CommandError(
            "invalid_feature", f"{feature_id!r} is not a member of Body {body.Name!r}."
        )
    return feature


def _check_features(document: App.Document, features: list[App.DocumentObject]) -> None:
    document.recompute(None, False, True)
    for feature in features:
        if not feature.isValid():
            raise CommandError(
                "feature_failed", f"{feature.Name}: {feature.getStatusString()}"
            )


def _reorder(
    body: App.DocumentObject,
    feature: App.DocumentObject,
    after: App.DocumentObject | None,
) -> None:
    previous_order = list(body.Group)
    order = [member for member in previous_order if member != feature]
    order.insert(order.index(after) + 1 if after is not None else 0, feature)
    if order == previous_order:
        return

    def solid_members(members: list[App.DocumentObject]) -> list[App.DocumentObject]:
        return [
            member
            for member in members
            if member.isDerivedFrom("PartDesign::Feature")
            and "BaseFeature" in member.PropertiesList
            and (member.BaseFeature is not None or not member.Shape.isNull())
        ]

    solids = solid_members(order)
    previous_solids = solid_members(previous_order)
    if solids != previous_solids:
        original_base = previous_solids[0].BaseFeature
        if original_base is not None and solids[0] != previous_solids[0]:
            raise CommandError(
                "invalid_feature_order",
                "Keep the linked base as the first solid feature.",
            )
        if any(
            solid.BaseFeature != base
            for solid, base in zip(
                previous_solids, [original_base, *previous_solids[:-1]], strict=True
            )
        ):
            raise CommandError(
                "invalid_feature_order", "Reordering requires a linear solid history."
            )
        changes = [
            (solid, base)
            for solid, base in zip(solids, [original_base, *solids[:-1]], strict=True)
            if solid.BaseFeature != base
        ]
        for solid, _ in changes:
            solid.BaseFeature = None
        for solid, base in changes:
            if base is not None and solid in base.OutListRecursive:
                raise CommandError(
                    "invalid_feature_order",
                    f"Moving {solid.Name} would create a cycle.",
                )
            solid.BaseFeature = base

    positions = {member.Name: index for index, member in enumerate(order)}
    for member in order:
        for dependency in member.OutList:
            if positions.get(dependency.Name, -1) >= positions[member.Name]:
                raise CommandError(
                    "invalid_feature_order",
                    f"{member.Name} needs to stay after {dependency.Name}.",
                )
    body.Group = order
    if previous_solids and body.Tip == previous_solids[-1]:
        _set_tip(body, solids[-1])


def _set_tip(body: App.DocumentObject, feature: App.DocumentObject) -> None:
    previous = body.Tip
    body.Tip = feature
    if previous != feature:
        if previous is not None:
            previous.Visibility = False
        feature.Visibility = True


def _placement(
    position: tuple[float, float, float] | None,
    rotation: tuple[float, float, float] | None,
) -> App.Placement:
    return App.Placement(
        App.Vector(*(position or (0, 0, 0))), App.Rotation(*(rotation or (0, 0, 0)))
    )


def _clone(document: App.Document, request: requests.CloneBody) -> BodyState:
    source = require_object(document, request.source_id)
    if not source.isDerivedFrom("Part::Feature") or not require_shape(source).Solids:
        raise CommandError(
            "invalid_source", "Choose a Part solid or a Body containing a solid."
        )
    with undoable_transaction(document, "Cadela: Clone Body"):
        body = create_body(document, request.label)
        clone = body.newObject("PartDesign::FeatureBase", "Clone")
        clone.BaseFeature = source
        clone.Placement = source.getGlobalPlacement()
        clone.setEditorMode("Placement", 0)
        _finish_feature(document, body, None, clone)
        return body_state(document, body)


def _move(
    body: App.DocumentObject, feature: App.DocumentObject, target: App.DocumentObject
) -> None:
    if target == body or not target.allowObject(feature):
        raise CommandError("invalid_destination", "Choose a different compatible Body.")
    if feature.TypeId == "PartDesign::FeatureBase":
        raise CommandError("invalid_feature", "A Body base feature cannot be moved.")
    base = getattr(feature, "BaseFeature", None)
    origin_objects = [body.Origin, *body.Origin.OriginFeatures]
    for dependency in feature.OutList:
        if dependency != base and (
            dependency in body.Group or dependency in origin_objects
        ):
            raise CommandError(
                "body_dependency",
                f"{feature.Name} depends on {dependency.Name} in its original Body.",
            )
    for dependent in feature.InList:
        if dependent != body:
            raise CommandError(
                "body_dependency",
                f"{dependent.Name} depends on {feature.Name} in its original Body.",
            )
    placement = feature.getGlobalPlacement()
    old_tip = target.Tip
    body.removeObject(feature)
    target.addObject(feature)
    if feature not in target.Group or feature in body.Group:
        raise CommandError(
            "feature_move_failed", f"FreeCAD could not move {feature.Name}."
        )
    if getattr(feature, "MapMode", "Deactivated") == "Deactivated":
        feature.Placement = target.getGlobalPlacement().inverse() * placement
    if target.Tip == feature and old_tip is not None:
        old_tip.Visibility = False
    if body.Tip is not None and (target.Tip == feature or base is not None):
        body.Tip.Visibility = True


def _set_feature_option(
    body: App.DocumentObject,
    feature: App.DocumentObject,
    option: requests.FeatureOption,
) -> None:
    properties = feature.PropertiesList
    if isinstance(option, requests.FeatureToggle):
        if option.kind == "cosmetic_thread":
            if "CosmeticThread" in properties and feature.Threaded:
                feature.CosmeticThread = option.enabled
                return
        elif (
            "Operation" in properties
            and "Common" in feature.getEnumerationsOfProperty("Operation")
        ):
            feature.Operation = "Common" if option.enabled else "Subtraction"
            return
    elif "StartType" in properties:
        if isinstance(option, requests.StartReference):
            source, name = _plane_support(body.Document, body, option.support)
            _earlier(body, feature, source)
            feature.StartReference = (source, [name])
            feature.StartType = "Reference"
            return
        if isinstance(option, requests.ProfilePlane):
            feature.StartType = "Profile plane"
            feature.StartReference = None
            return
        property_type = feature.getTypeIdOfProperty("StartOffset")
        if (
            isinstance(option, requests.StartOffsetMm)
            and property_type == "App::PropertyLength"
        ):
            feature.StartType = "Offset"
            feature.StartOffset = option.offset_mm
            return
        if (
            isinstance(option, requests.StartOffsetDeg)
            and property_type == "App::PropertyAngle"
        ):
            feature.StartType = "Offset"
            feature.StartOffset = option.offset_deg
            return
    raise CommandError(
        "unsupported_feature_option", f"{feature.Name} does not support {option.kind}."
    )


def _pattern(
    document: App.Document,
    body: App.DocumentObject,
    request: requests.CreateBodyPattern,
) -> ObjectIdentity:
    seed = _member(body, request.feature_id)
    if "AddSubShape" not in seed.PropertiesList or seed.AddSubShape.isNull():
        raise CommandError(
            "invalid_pattern_seed", "Choose an additive or subtractive feature."
        )
    base = body.Tip
    if base is None or seed not in body.Group[: body.Group.index(base) + 1]:
        raise CommandError(
            "invalid_pattern_seed", "Choose a feature at or before the Body tip."
        )
    pattern = request.pattern
    name = {
        "points": "PointPattern",
        "path": "PathPattern",
        "circular": "CircularPattern",
    }[pattern.kind]
    with undoable_transaction(
        document, f"Cadela: Create {name}", refresh_on_abort=body
    ):
        try:
            feature = body.newObject(f"PartDesign::{name}", name)
        except TypeError as error:
            raise CommandError(
                "unsupported_feature", f"This FreeCAD build does not provide {name}."
            ) from error
        feature.Originals = [seed]
        if isinstance(pattern, requests.CircularPattern):
            feature.Axis = (_origin_axis(body, pattern.axis), [""])
            feature.NumberCircles = pattern.circles
            feature.RadialDistance = pattern.radial_distance_mm
            feature.TangentialDistance = pattern.tangential_distance_mm
            feature.StartAtShape = pattern.start_at_shape
        else:
            reference = _member(body, pattern.reference_id)
            if reference == seed or reference == feature:
                raise CommandError(
                    "invalid_pattern_reference", "Choose separate reference geometry."
                )
            if isinstance(pattern, requests.PointPattern):
                for vertex in pattern.vertices:
                    require_subelement(reference, vertex)
                feature.PointObject = (reference, list(pattern.vertices))
            else:
                if pattern.edge is not None:
                    require_subelement(reference, pattern.edge)
                feature.Path = (reference, [pattern.edge or ""])
                feature.Count = pattern.count
                feature.Align = pattern.align
                feature.ReversePath = pattern.reverse
            feature.RelativeToFirst = True
        _finish_feature(document, body, base, feature)
        return object_identity(document, feature)


def execute(request: requests.Request) -> BodyState | ObjectIdentity:
    document = require_document(request.document_id)
    if isinstance(request, requests.CloneBody):
        return _clone(document, request)
    body = require_body(document, request.body_id)
    if isinstance(request, requests.CreateBodyPattern):
        return _pattern(document, body, request)
    if isinstance(request, requests.DefeatureBody):
        base = _solid_tip(body, request.base_id)
        for face in request.faces:
            require_subelement(base, face)
        with undoable_transaction(
            document, "Cadela: Defeature Body", refresh_on_abort=body
        ):
            try:
                feature = body.newObject("PartDesign::Defeaturing", "Defeaturing")
            except TypeError as error:
                raise CommandError(
                    "unsupported_feature",
                    "This FreeCAD build does not provide Part Design Defeaturing.",
                ) from error
            feature.Base = (base, list(request.faces))
            _finish_feature(document, body, base, feature)
            return object_identity(document, feature)
    if isinstance(request, requests.CreateBodyPrimitive):
        base = body.Tip
        if base is None and request.mode != "additive":
            raise CommandError("no_base_solid", "Create a solid in the Body first.")
        name = "Additive" if request.mode == "additive" else "Subtractive"
        name += request.primitive.type_name
        with undoable_transaction(
            document, "Cadela: Create Body primitive", refresh_on_abort=body
        ):
            feature = body.newObject(f"PartDesign::{name}", name)
            for property_name, value in request.primitive.properties.items():
                setattr(feature, property_name, value)
            feature.Placement = _placement(request.position_mm, request.rotation_deg)
            if request.mode == "common":
                feature.Operation = "Common"
            if request.label is not None:
                feature.Label = request.label
            _finish_feature(document, body, base, feature)
            return object_identity(document, feature)
    if isinstance(request, requests.BodyBoolean):
        tools = [require_body(document, tool_id) for tool_id in request.tool_body_ids]
        base = body.Tip
        if base is None:
            raise CommandError(
                "no_base_solid", "Create a solid in the destination Body first."
            )
        for tool in tools:
            if tool == body or body in tool.OutListRecursive:
                raise CommandError(
                    "body_dependency", f"Using {tool.Name} would create a cycle."
                )
            if not require_shape(tool).Solids:
                raise CommandError("invalid_tool_body", f"{tool.Name} needs a solid.")
        with undoable_transaction(
            document, "Cadela: Boolean Bodies", refresh_on_abort=body
        ):
            feature = body.newObject("PartDesign::Boolean", "Boolean")
            feature.Type = {"fuse": "Fuse", "cut": "Cut", "common": "Common"}[
                request.operation
            ]
            feature.Group = tools
            _finish_feature(document, body, base, feature)
            for tool in tools:
                tool.Visibility = False
            return object_identity(document, feature)
    if isinstance(request, requests.CreateBodyDatum):
        with undoable_transaction(document, "Cadela: Create Body datum"):
            coordinate_system = request.kind == "coordinate_system"
            datum = body.newObject(
                "PartDesign::CoordinateSystem"
                if coordinate_system
                else "PartDesign::Point",
                "DatumCoordinateSystem" if coordinate_system else "DatumPoint",
            )
            placement = _placement(request.position_mm, request.rotation_deg)
            if request.support is None:
                datum.Placement = placement
            else:
                if coordinate_system and request.support.subelement is not None:
                    source, name = _plane_support(document, body, request.support)
                    mode = "FlatFace"
                else:
                    source, name = _support(document, request.support)
                    if name and (coordinate_system or not name.startswith("Vertex")):
                        raise CommandError(
                            "invalid_support", "Choose a vertex for a datum point."
                        )
                    mode = (
                        "ObjectXY"
                        if coordinate_system
                        else ("Vertex" if name else "ObjectOrigin")
                    )
                _earlier(body, datum, source)
                datum.AttachmentSupport = (source, [name])
                datum.MapMode = mode
                datum.AttachmentOffset = placement
            if request.label is not None:
                datum.Label = request.label
            _check_features(document, [datum])
            return object_identity(document, datum)

    feature = _member(body, request.feature_id)
    dependents = [obj for obj in document.Objects if obj.isValid()]
    with undoable_transaction(
        document, "Cadela: Edit Body history", refresh_on_abort=body
    ):
        if isinstance(request, requests.SetBodyTip):
            if (
                not feature.isDerivedFrom("PartDesign::Feature")
                or not feature.isValid()
                or not feature.Shape.Solids
            ):
                raise CommandError("invalid_tip", "Choose a solid feature in the Body.")
            _set_tip(body, feature)
        elif isinstance(request, requests.SetFeatureSuppressed):
            if "Suppressed" not in feature.PropertiesList:
                raise CommandError(
                    "invalid_feature", f"{feature.Name} does not support suppression."
                )
            feature.Suppressed = request.suppressed
        elif isinstance(request, requests.MoveBodyFeature):
            target = require_body(document, request.target_body_id)
            _move(body, feature, target)
            _check_features(document, dependents)
            return object_identity(document, feature)
        elif isinstance(request, requests.SetBodyFeatureOption):
            _set_feature_option(body, feature, request.option)
            _check_features(document, dependents)
            if not require_shape(feature).Solids:
                raise CommandError(
                    "feature_failed", f"{feature.Name} has no solid result."
                )
            return object_identity(document, feature)
        else:
            after = (
                _member(body, request.after_id)
                if request.after_id is not None
                else None
            )
            if after == feature:
                raise CommandError(
                    "invalid_feature_order", "Choose a different anchor feature."
                )
            _reorder(body, feature, after)
        _check_features(document, dependents)
        return body_state(document, body)
