from __future__ import annotations

from math import hypot
from typing import TYPE_CHECKING

import FreeCAD as App

from .native import require_object, require_shape, require_subelement
from .protocol import CommandError
from .protocol import fem as requests

if TYPE_CHECKING:
    from .fem import Setup


def validate_source(
    source: App.DocumentObject, dimension: str, model_space: str
) -> None:
    shape = require_shape(source)
    if (
        not shape.isValid()
        or shape.Solids
        or not shape.Edges
        or (
            (dimension == "1D" and shape.Faces)
            or (dimension == "2D" and not shape.Faces)
        )
    ):
        raise CommandError(
            "invalid_fem_geometry",
            "Choose valid centerline edges for 1D or faces without solids for 2D.",
        )
    bounds = shape.BoundBox
    if model_space != "3D" and max(abs(bounds.ZMin), abs(bounds.ZMax)) > 1e-7:
        raise CommandError(
            "invalid_fem_geometry", "Choose faces on the global XY plane."
        )
    if model_space == "axisymmetric" and bounds.XMin < -1e-7:
        raise CommandError(
            "invalid_fem_geometry",
            "Choose faces on or to the right of the global Y axis.",
        )


def configure(setup: Setup, geometry: requests.StructuralGeometry) -> None:
    import ObjectsFem

    document = setup.analysis.Document
    if isinstance(geometry, requests.Surface):
        setup.mesh.ElementDimension = "2D"
        setup.solver.ModelSpace = (
            "3D" if geometry.model == "shell" else geometry.model.replace("_", " ")
        )
        feature = ObjectsFem.makeElementGeometry2D(document, geometry.thickness_mm)
    else:
        setup.mesh.ElementDimension = "1D"
        feature = ObjectsFem.makeElementGeometry1D(document)
        if isinstance(geometry, requests.Truss):
            setup.solver.ExcludeBendingStiffness = True
            setup.mesh.ElementOrder = "1st"
            feature.TrussArea = f"{geometry.area_mm2} mm^2"
        else:
            _configure_beam_section(setup, feature, geometry.section)
            if geometry.rotation_deg:
                rotation = ObjectsFem.makeElementRotation1D(document)
                rotation.Rotation = f"{geometry.rotation_deg} deg"
                setup.analysis.addObject(rotation)
    validate_source(setup.source, setup.mesh.ElementDimension, setup.solver.ModelSpace)
    if "Output3d" in setup.solver.PropertiesList:
        setup.solver.Output3d = False
    else:
        setup.solver.BeamShellResultOutput3D = False
    setup.analysis.addObject(feature)


def validate_element_order(setup: Setup, element_order: int) -> None:
    if setup.mesh.ElementDimension != "1D":
        return
    if setup.solver.ExcludeBendingStiffness:
        if element_order != 1:
            raise CommandError(
                "invalid_fem_mesh", "Use first-order elements for trusses."
            )
        return
    section_types = {
        member.SectionType
        for member in setup.analysis.Group
        if getattr(getattr(member, "Proxy", None), "Type", "")
        == "Fem::ElementGeometry1D"
    }
    if section_types - {"Rectangular"} and element_order != 2:
        raise CommandError(
            "invalid_fem_mesh",
            "Use second-order elements for circular, elliptical, pipe, and box beam sections.",
        )
    if section_types & {"Pipe", "Box"} and not setup.solver.ReducedIntegration:
        raise CommandError(
            "invalid_fem_mesh",
            "Enable reduced integration for pipe and box beam sections.",
        )


def _configure_beam_section(
    setup: Setup, feature: App.DocumentObject, section: requests.BeamSection
) -> None:
    feature.SectionType = section.kind.capitalize()
    match section:
        case requests.RectangularSection(width_mm=width, height_mm=height):
            feature.RectWidth = f"{width} mm"
            feature.RectHeight = f"{height} mm"
        case requests.CircularSection(diameter_mm=diameter):
            feature.CircDiameter = f"{diameter} mm"
            setup.solver.ReducedIntegration = True
        case requests.EllipticalSection(axis1_mm=axis1, axis2_mm=axis2):
            feature.Axis1Length = f"{axis1} mm"
            feature.Axis2Length = f"{axis2} mm"
            setup.solver.ReducedIntegration = True
        case requests.PipeSection(diameter_mm=diameter, thickness_mm=thickness):
            feature.PipeDiameter = f"{diameter} mm"
            feature.PipeThickness = f"{thickness} mm"
            setup.solver.ReducedIntegration = True
        case requests.BoxSection(
            width_mm=width, height_mm=height, thickness_mm=thickness
        ):
            feature.BoxWidth = f"{width} mm"
            feature.BoxHeight = f"{height} mm"
            for side in range(1, 5):
                setattr(feature, f"BoxT{side}", f"{thickness} mm")
            setup.solver.ReducedIntegration = True


def _unit_vector(components: tuple[float, float, float]) -> App.Vector:
    length = hypot(*components)
    if not length:
        raise CommandError("invalid_fem_direction", "Choose a nonzero direction.")
    return App.Vector(*(value / length for value in components))


def configure_condition(setup: Setup, condition: requests.MechanicalCondition) -> None:
    import ObjectsFem
    import Part

    document = setup.analysis.Document
    if isinstance(condition, requests.Gravity):
        member = ObjectsFem.makeConstraintSelfWeight(document)
        member.GravityAcceleration = f"{condition.acceleration_m_per_s2} m/s^2"
        member.GravityDirection = _unit_vector(condition.direction)
    elif isinstance(condition, requests.Spring):
        require_subelement(setup.source, condition.face)
        member = ObjectsFem.makeConstraintSpring(document)
        member.ElmerStiffness = "Normal Stiffness"
        # FreeCAD passes the number through as Elmer StressSolver's signed traction coefficient.
        member.NormalStiffness = f"{-condition.normal_stiffness_n_m3} N/m"
        member.References = [(setup.source, [condition.face])]
    elif isinstance(condition, requests.Centrifugal):
        axis = require_object(document, condition.axis_object_id)
        edge = require_subelement(axis, condition.axis_edge)
        if not isinstance(getattr(edge, "Curve", None), Part.Line):
            raise CommandError(
                "invalid_fem_direction", "Choose a straight centrifugal axis edge."
            )
        member = ObjectsFem.makeConstraintCentrif(document)
        member.RotationFrequency = f"{condition.frequency_hz} 1/s"
        member.RotationAxis = [(axis, [condition.axis_edge])]
    elif isinstance(condition, requests.CyclicSymmetry):
        require_subelement(setup.source, condition.dependent_face)
        require_subelement(setup.source, condition.independent_face)
        member = ObjectsFem.makeConstraintTie(document)
        member.CyclicSymmetry = True
        member.Tolerance = f"{condition.tolerance_mm} mm"
        member.Sectors = condition.sectors
        member.ConnectedSectors = 1
        member.SymmetryAxis = App.Placement(
            App.Vector(*condition.origin_mm),
            App.Rotation(App.Vector(0, 0, 1), _unit_vector(condition.axis)),
        )
        member.References = [
            (setup.source, [face])
            for face in (condition.dependent_face, condition.independent_face)
        ]
    else:
        require_subelement(setup.source, condition.element)
        if isinstance(
            condition, requests.RectangularTransform | requests.CylindricalTransform
        ):
            member = ObjectsFem.makeConstraintTransform(document)
            if isinstance(condition, requests.RectangularTransform):
                angles = condition.rotation_deg
                member.TransformType = "Rectangular"
                member.Rotation = App.Rotation(angles.yaw, angles.pitch, angles.roll)
            else:
                member.TransformType = "Cylindrical"
                member.BasePoint = App.Vector(*condition.origin_mm)
                member.Axis = _unit_vector(condition.axis)
        elif isinstance(condition, requests.RigidBodyLoad):
            member = ObjectsFem.makeConstraintRigidBody(document)
            member.ReferenceNode = App.Vector(*condition.reference_point_mm)
            for axis, force, moment in zip(
                "XYZ", condition.force_n, condition.moment_n_mm, strict=True
            ):
                setattr(member, f"TranslationalMode{axis}", "Load" if force else "Free")
                setattr(member, f"RotationalMode{axis}", "Load" if moment else "Free")
                setattr(member, f"Force{axis}", f"{force} N")
                setattr(member, f"Moment{axis}", f"{moment} N*mm")
        else:
            member = ObjectsFem.makeConstraintSectionPrint(document)
            member.Variable = "Section Force"
        member.References = [(setup.source, [condition.element])]
    setup.analysis.addObject(member)
