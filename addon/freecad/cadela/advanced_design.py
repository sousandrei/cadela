from __future__ import annotations

import FreeCAD as App

from .mechanical import _origin_plane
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
    _finish_feature,
    _origin_axis,
    _profile_base,
    _solid_tip,
    has_body_solid,
    require_body,
)
from .protocol import CommandError
from .protocol import advanced_design as requests


class FeatureState(ObjectIdentity):
    body_id: str
    volume_mm3: float
    updated: bool


def _edit_target(
    body: App.DocumentObject, feature_id: str | None, kind: str
) -> App.DocumentObject | None:
    if feature_id is None:
        return None
    obj = require_object(body.Document, feature_id)
    if obj.TypeId != f"PartDesign::{kind}" or obj not in body.Group:
        raise CommandError("invalid_feature", f"Choose a {kind} in the specified Body.")
    if getattr(obj, "Suppressed", False):
        raise CommandError(
            "invalid_feature", "Unsuppress the feature before editing it."
        )
    return obj


def _feature_state(
    body: App.DocumentObject, feature: App.DocumentObject, *, updated: bool
) -> FeatureState:
    return {
        **object_identity(body.Document, feature),
        "body_id": body.Name,
        "volume_mm3": feature.Shape.Volume,
        "updated": updated,
    }


def _check_shape(body: App.DocumentObject, feature: App.DocumentObject) -> None:
    if (
        not has_body_solid(body, feature)
        or not feature.Shape.isValid()
        or feature.Shape.Volume <= 0
    ):
        raise CommandError(
            "feature_failed",
            f"{feature.Name} did not recompute to a valid solid result: {feature.getStatusString()}",
        )


def _configure(
    body: App.DocumentObject,
    existing: App.DocumentObject | None,
    base: App.DocumentObject | None,
    kind: str,
    properties: dict[str, object],
    *,
    sketches: list[App.DocumentObject] | None = None,
    volume_direction: int = 0,
) -> FeatureState:
    document = body.Document
    tip = body.Tip
    if existing is not None and any(
        expression.lstrip(".").split(".", 1)[0] in properties
        for expression, _ in existing.ExpressionEngine
    ):
        raise CommandError(
            "expression_driven",
            "Edit the driving expressions before replacing these properties.",
        )
    invalid_before = {obj.Name for obj in document.Objects if not obj.isValid()}
    base_volume = base.Shape.Volume if base is not None else 0
    with undoable_transaction(document, f"Cadela: {kind}"):
        feature = (
            existing
            if existing is not None
            else body.newObject(f"PartDesign::{kind}", kind)
        )
        for name, value in properties.items():
            setattr(feature, name, value)
        if existing is None:
            _finish_feature(document, body, base, feature)
        else:
            feature.touch()
            document.recompute()
            if body.Tip != tip:
                raise CommandError("feature_failed", "The edit changed the Body tip.")
        _check_shape(body, feature)
        if (
            volume_direction
            and (feature.Shape.Volume - base_volume) * volume_direction <= 1e-9
        ):
            raise CommandError(
                "empty_feature",
                "The feature did not add or remove material as requested.",
            )
        if (
            kind == "Thickness"
            and volume_direction == 0
            and base is not None
            and feature.Shape.cut(base.Shape).Volume <= 1e-9
        ):
            raise CommandError(
                "empty_feature", "The shell has no material outside the base solid."
            )
        for obj in document.Objects:
            if obj.Name not in invalid_before and not obj.isValid():
                raise CommandError(
                    "dependent_failed",
                    f"{obj.Name} failed to recompute: {obj.getStatusString()}",
                )
        if existing is None and sketches is not None:
            for sketch in sketches:
                sketch.ViewObject.Visibility = False
        return _feature_state(body, feature, updated=existing is not None)


def _sketches(
    body: App.DocumentObject,
    ids: tuple[str, ...],
    existing: App.DocumentObject | None,
    *,
    profiles: bool,
) -> list[App.DocumentObject]:
    members = list(body.Group)
    eligible = members if existing is None else members[: members.index(existing)]
    if len(ids) != len(set(ids)):
        raise CommandError("invalid_reference", "Choose distinct sketches.")
    sketches = []
    for object_id in ids:
        obj = require_object(body.Document, object_id)
        if obj not in eligible or not obj.isDerivedFrom("Sketcher::SketchObject"):
            raise CommandError(
                "invalid_reference", "Use earlier sketches in the same Body."
            )
        shape = require_shape(obj)
        if (
            not obj.isValid()
            or not shape.isValid()
            or (
                not shape.Wires
                or (not shape.isClosed() if profiles else len(shape.Wires) != 1)
            )
        ):
            expected = "a closed profile" if profiles else "one connected path wire"
            raise CommandError("invalid_sketch", f"{obj.Name} must contain {expected}.")
        sketches.append(obj)
    return sketches


def _profile_base_for(
    body: App.DocumentObject,
    first: App.DocumentObject,
    existing: App.DocumentObject | None,
    *,
    subtractive: bool,
) -> App.DocumentObject | None:
    base = _profile_base(body, first) if existing is None else existing.BaseFeature
    if base is not None:
        _check_shape(body, base)
    elif subtractive:
        raise CommandError(
            "no_base_solid", "Create a solid in the Body before cutting material."
        )
    return base


def loft_profiles(request: requests.LoftProfiles) -> FeatureState:
    body = require_body(require_document(request.document_id), request.body_id)
    kind = "SubtractiveLoft" if request.subtractive else "AdditiveLoft"
    existing = _edit_target(body, request.feature_id, kind)
    profiles = _sketches(body, request.profile_ids, existing, profiles=True)
    base = _profile_base_for(
        body, profiles[0], existing, subtractive=request.subtractive
    )
    return _configure(
        body,
        existing,
        base,
        kind,
        {
            "Profile": profiles[0],
            "Sections": [(obj, [""]) for obj in profiles[1:]],
            "Ruled": request.ruled,
        },
        sketches=profiles,
        volume_direction=-1 if request.subtractive else 1,
    )


def sweep_profile(request: requests.SweepProfile) -> FeatureState:
    body = require_body(require_document(request.document_id), request.body_id)
    kind = "SubtractivePipe" if request.subtractive else "AdditivePipe"
    existing = _edit_target(body, request.feature_id, kind)
    profiles = _sketches(
        body, (request.profile_id, *request.section_ids), existing, profiles=True
    )
    ids = (
        (request.path_id,)
        if request.guide_id is None
        else (request.path_id, request.guide_id)
    )
    paths = _sketches(body, ids, existing, profiles=False)
    if any(path in profiles for path in paths):
        raise CommandError(
            "invalid_reference", "Choose separate sketches for profiles and paths."
        )
    base = _profile_base_for(
        body, profiles[0], existing, subtractive=request.subtractive
    )
    return _configure(
        body,
        existing,
        base,
        kind,
        {
            "Profile": profiles[0],
            "Sections": [(obj, [""]) for obj in profiles[1:]],
            "Spine": (paths[0], [""]),
            "Mode": "Auxiliary" if request.guide_id is not None else "Standard",
            "AuxiliarySpine": (paths[1], [""])
            if request.guide_id is not None
            else None,
            "Transformation": "Multisection" if request.section_ids else "Constant",
        },
        sketches=profiles + paths,
        volume_direction=-1 if request.subtractive else 1,
    )


def _dressup_base(
    body: App.DocumentObject,
    existing: App.DocumentObject | None,
    base_id: str,
    faces: tuple[str, ...],
) -> App.DocumentObject:
    if existing is None:
        base = _solid_tip(body, base_id)
    else:
        base = existing.BaseFeature
        if base is None or base.Name != base_id:
            raise CommandError(
                "invalid_reference", "Choose the feature's original base."
            )
        _check_shape(body, base)
    for face in faces:
        require_subelement(base, face)
    return base


def shell_thickness(request: requests.ShellThickness) -> FeatureState:
    body = require_body(require_document(request.document_id), request.body_id)
    existing = _edit_target(body, request.feature_id, "Thickness")
    base = _dressup_base(body, existing, request.base_id, request.faces)
    return _configure(
        body,
        existing,
        base,
        "Thickness",
        {
            "Base": (base, list(request.faces)),
            "Value": request.thickness_mm,
            "Reversed": not request.outward,
        },
        volume_direction=0 if request.outward else -1,
    )


def draft_faces(request: requests.DraftFaces) -> FeatureState:
    import Part

    body = require_body(require_document(request.document_id), request.body_id)
    existing = _edit_target(body, request.feature_id, "Draft")
    base = _dressup_base(body, existing, request.base_id, request.faces)
    neutral = require_subelement(base, request.neutral_face)
    if request.neutral_face in request.faces or not isinstance(
        neutral.Surface, Part.Plane
    ):
        raise CommandError(
            "invalid_reference",
            "Choose a planar neutral face outside the drafted faces.",
        )
    return _configure(
        body,
        existing,
        base,
        "Draft",
        {
            "Base": (base, list(request.faces)),
            "NeutralPlane": (base, [request.neutral_face]),
            "Angle": request.angle_deg,
            "Reversed": request.reversed,
        },
    )


def multi_transform(request: requests.MultiTransform) -> FeatureState:
    document = require_document(request.document_id)
    body = require_body(document, request.body_id)
    source = _solid_tip(body, request.feature_id)
    with undoable_transaction(document, "Cadela: Multi-transform"):
        feature = body.newObject("PartDesign::MultiTransform", "MultiTransform")
        feature.Originals = [source]
        transformations = []
        for step in request.steps:
            if isinstance(step, requests.LinearStep):
                transform = body.newObject("PartDesign::LinearPattern", "LinearPattern")
                transform.Direction = (_origin_axis(body, step.axis), [""])
                transform.Length = step.spacing_mm * (step.occurrences - 1)
                transform.Occurrences = step.occurrences
                transform.Reversed = step.reversed
            elif isinstance(step, requests.PolarStep):
                transform = body.newObject("PartDesign::PolarPattern", "PolarPattern")
                transform.Axis = (_origin_axis(body, step.axis), [""])
                transform.Angle = step.angle_deg
                transform.Occurrences = step.occurrences
                transform.Reversed = step.reversed
            elif isinstance(step, requests.MirrorStep):
                transform = body.newObject("PartDesign::Mirrored", "Mirrored")
                transform.MirrorPlane = (_origin_plane(body, step.plane), [""])
            else:
                transform = body.newObject("PartDesign::Scaled", "Scaled")
                transform.Factor = step.factor
                transform.Occurrences = step.occurrences
            transformations.append(transform)
        feature.Transformations = transformations
        body.Tip = feature
        _finish_feature(document, body, source, feature)
        _check_shape(body, feature)
        if abs(feature.Shape.Volume - source.Shape.Volume) < 1e-9:
            raise CommandError(
                "empty_feature", "The pattern did not change the solid volume."
            )
        for transform in transformations:
            transform.ViewObject.Visibility = False
        return _feature_state(body, feature, updated=False)
