from __future__ import annotations

import FreeCAD as App

from .mechanical import _earlier, _plane_support, _support
from .native import require_shape, require_subelement
from .part_design import _origin_axis
from .protocol import CommandError
from .protocol import body as requests


def placement(
    position: tuple[float, float, float] | None,
    rotation: tuple[float, float, float] | None,
) -> App.Placement:
    return App.Placement(
        App.Vector(*(position or (0, 0, 0))), App.Rotation(*(rotation or (0, 0, 0)))
    )


def _set_enum(feature: App.DocumentObject, property_name: str, choice: str) -> None:
    options = feature.getEnumerationsOfProperty(property_name)
    if choice not in options:
        raise CommandError(
            "invalid_feature_option",
            f"{choice!r} is unavailable for {property_name}. Available: {', '.join(options[:32])}.",
        )
    setattr(feature, property_name, choice)


def _set_hole_thread(feature: App.DocumentObject, option: requests.HoleThread) -> None:
    _set_enum(feature, "ThreadType", option.standard)
    _set_enum(feature, "ThreadSize", option.size)
    feature.Threaded = True
    if option.thread_class is not None:
        _set_enum(feature, "ThreadClass", option.thread_class)
    if option.fit is not None:
        _set_enum(feature, "ThreadFit", option.fit.capitalize())
    feature.ThreadDirection = "Left" if option.left_handed else "Right"
    feature.ModelThread = option.representation == "modeled"
    if "CosmeticThread" in feature.PropertiesList:
        feature.CosmeticThread = option.representation == "cosmetic"
    elif option.representation == "cosmetic":
        raise CommandError(
            "unsupported_feature_option",
            "This FreeCAD build does not provide cosmetic threads.",
        )
    if option.depth_mm is not None:
        feature.ThreadDepthType = "Dimension"
        feature.ThreadDepth = option.depth_mm
    else:
        feature.ThreadDepthType = "Tapped (DIN76)" if option.tapped else "Hole Depth"


def _set_pattern_spacing(
    body: App.DocumentObject,
    feature: App.DocumentObject,
    option: requests.PatternSpacing,
) -> None:
    suffix = "2" if option.second_direction else ""
    count_property = "Occurrences" + suffix
    count = getattr(feature, count_property)
    if option.axis is not None:
        reference = (_origin_axis(body, option.axis), [""])
        if feature.TypeId == "PartDesign::LinearPattern":
            other_count = (
                feature.Occurrences if option.second_direction else feature.Occurrences2
            )
            count = len(option.gaps) + 1
            if count * other_count > 100:
                raise CommandError(
                    "invalid_pattern_spacing",
                    "Use at most 100 combined linear instances.",
                )
            setattr(feature, "Direction" + suffix, reference)
            setattr(feature, count_property, count)
        else:
            feature.Axis = reference
    if len(option.gaps) != count - 1:
        raise CommandError(
            "invalid_pattern_spacing",
            f"Use {count - 1} gaps for the selected direction.",
        )
    setattr(feature, "Mode" + suffix, "Spacing")
    setattr(feature, "Offset" + suffix, option.gaps[0])
    setattr(feature, "Spacings" + suffix, list(option.gaps))


def _set_path_spacing(
    feature: App.DocumentObject, option: requests.PathSpacing
) -> None:
    route, names = feature.Path
    length = (
        require_subelement(route, names[0]).Length
        if names and names[0]
        else require_shape(route).Length
    )
    remaining = length - option.start_offset_mm - option.end_offset_mm
    if remaining <= 0 or (
        option.count is None and remaining / option.spacing_mm >= 100
    ):
        raise CommandError(
            "invalid_pattern_spacing",
            "Use offsets within the path and spacing for at most 100 instances.",
        )
    feature.StartOffset = option.start_offset_mm
    feature.EndOffset = option.end_offset_mm
    feature.Spacing = option.spacing_mm
    if option.count is not None:
        feature.Count = option.count
    feature.SpacingMode = (
        "Fixed spacing" if option.count is None else "Fixed count and spacing"
    )


def _set_datum_attachment(
    body: App.DocumentObject,
    feature: App.DocumentObject,
    option: requests.DatumAttachment,
) -> None:
    supports = []
    for reference in option.supports:
        source, name = _support(body.Document, reference)
        if source not in body.Origin.OriginFeatures:
            _earlier(body, feature, source)
        supports.append((source, name))
    feature.AttachmentSupport = supports
    if option.mode == "Deactivated":
        raise CommandError(
            "invalid_feature_option",
            "Choose an attachment mode that uses the supplied references.",
        )
    _set_enum(feature, "MapMode", option.mode)
    feature.MapReversed = option.reversed
    feature.AttachmentOffset = placement(option.position_mm, option.rotation_deg)


def set_feature_option(
    body: App.DocumentObject,
    feature: App.DocumentObject,
    option: requests.FeatureOption,
) -> None:
    properties = feature.PropertiesList
    if isinstance(option, requests.HoleThread) and feature.TypeId == "PartDesign::Hole":
        _set_hole_thread(feature, option)
        return
    if isinstance(option, requests.HoleDrill) and feature.TypeId == "PartDesign::Hole":
        feature.DrillPoint = "Flat" if option.point_angle_deg is None else "Angled"
        if option.point_angle_deg is not None:
            feature.DrillPointAngle = option.point_angle_deg
        feature.DrillForDepth = option.include_tip_in_depth
        feature.Tapered = option.taper_angle_deg is not None
        if option.taper_angle_deg is not None:
            feature.TaperedAngle = option.taper_angle_deg
        return
    if isinstance(option, requests.Chamfer) and feature.TypeId == "PartDesign::Chamfer":
        feature.Size = option.size_mm
        if option.second_size_mm is not None:
            feature.ChamferType = "Two distances"
            feature.Size2 = option.second_size_mm
        elif option.angle_deg is not None:
            feature.ChamferType = "Distance and Angle"
            feature.Angle = option.angle_deg
        else:
            feature.ChamferType = "Equal distance"
        feature.FlipDirection = option.reversed
        return
    if (
        isinstance(option, requests.PatternSuppression)
        and "SuppressedIndices" in properties
    ):
        if option.grid_positions and "SuppressedPositions" not in properties:
            raise CommandError(
                "unsupported_feature_option",
                "Grid positions require a two-direction linear pattern.",
            )
        if "SuppressedPositions" in properties:
            feature.SuppressedPositions = list(option.grid_positions)
        feature.SuppressedIndices = list(option.indices)
        return
    if isinstance(option, requests.PatternSpacing):
        supported = feature.TypeId == "PartDesign::LinearPattern" or (
            feature.TypeId == "PartDesign::PolarPattern" and not option.second_direction
        )
        if supported:
            _set_pattern_spacing(body, feature, option)
            return
    if (
        isinstance(option, requests.PathSpacing)
        and feature.TypeId == "PartDesign::PathPattern"
    ):
        _set_path_spacing(feature, option)
        return
    if isinstance(option, requests.DatumAttachment) and feature.TypeId in (
        "PartDesign::Point",
        "PartDesign::Line",
        "PartDesign::Plane",
        "PartDesign::CoordinateSystem",
    ):
        _set_datum_attachment(body, feature, option)
        return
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
