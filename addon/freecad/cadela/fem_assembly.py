from __future__ import annotations

from dataclasses import dataclass, replace
from importlib import import_module
from math import isclose
from typing import TYPE_CHECKING

import FreeCAD as App

from . import document_files, fem, material
from .measurement import _element_signature
from .native import (
    require_document,
    require_object,
    require_shape,
    shape_in_document,
    undoable_transaction,
)
from .protocol import CommandError
from .protocol import fem as requests

if TYPE_CHECKING:
    import Part


@dataclass(frozen=True)
class Region:
    source: App.DocumentObject
    shape: Part.Shape
    solid_index: int
    values: requests.ElasticMaterial
    card_id: str | None


def _material(
    value: requests.MaterialValues | requests.MaterialCard,
) -> tuple[requests.ElasticMaterial, str | None]:
    if isinstance(value, requests.MaterialValues):
        return value.properties, None
    manager = import_module("Materials").MaterialManager()
    try:
        card = material._card(manager.getMaterial(value.material_uuid))
    except LookupError as error:
        raise CommandError(
            "material_not_found",
            "Select an installed material UUID from list_materials.",
        ) from error
    density, modulus, poisson = (
        card["density_kg_m3"],
        card["youngs_modulus_mpa"],
        card["poisson_ratio"],
    )
    if (
        density is None
        or modulus is None
        or modulus <= 0
        or poisson is None
        or not -1 < poisson < 0.5
    ):
        raise CommandError(
            "invalid_fem_material",
            "The material card needs density, Young's modulus, and Poisson's ratio.",
        )
    return requests.ElasticMaterial(card["name"], density, modulus, poisson), card[
        "material_uuid"
    ]


def _check_region_overlap(
    name: str, shape: Part.Shape, earlier: dict[str, Part.Shape]
) -> None:
    for other_name, other in earlier.items():
        if (
            shape.BoundBox.intersect(other.BoundBox)
            and shape.common(other).Volume > 1e-8
        ):
            raise CommandError(
                "overlapping_fem_regions", f"{other_name} and {name} overlap."
            )


def _regions(
    document: App.Document, configured: tuple[requests.SolidRegion, ...]
) -> dict[str, Region]:
    regions = {}
    shapes: dict[str, Part.Shape] = {}
    for index, item in enumerate(configured, 1):
        obj = require_object(document, item.object_id)
        shape = shape_in_document(obj)
        if len(shape.Solids) != 1 or not shape.isValid():
            raise CommandError(
                "invalid_fem_geometry",
                f"{obj.Name} must resolve to one valid closed solid.",
            )
        _check_region_overlap(obj.Name, shape, shapes)
        shapes[obj.Name] = shape
        values, card_id = _material(item.material)
        regions[obj.Name] = Region(obj, shape.Solids[0], index, values, card_id)
    return regions


def _mapped_element(shape: Part.Shape, region: Region, name: str) -> str:
    kind = "face" if name.startswith("Face") else "edge"
    try:
        element = region.shape.getElement(name)
    except (AttributeError, IndexError, RuntimeError, ValueError) as error:
        raise CommandError(
            "invalid_fem_reference", f"{region.source.Name} has no {name}."
        ) from error
    if element is None or element.isNull():
        raise CommandError(
            "invalid_fem_reference", f"{region.source.Name} has no {name}."
        )
    signature = _element_signature(element, kind)
    solid = shape.Solids[region.solid_index - 1]
    region_elements = solid.Faces if kind == "face" else solid.Edges
    all_elements = shape.Faces if kind == "face" else shape.Edges
    matches = [
        item for item in region_elements if _element_signature(item, kind) == signature
    ]
    if len(matches) == 1:
        for index, item in enumerate(all_elements, 1):
            if item.isSame(matches[0]):
                return f"{kind.title()}{index}"
    raise CommandError(
        "ambiguous_fem_reference",
        f"Could not map {region.source.Name} {name} to the meshed solid.",
    )


def _same_region(source: Part.Shape, compound_solid: Part.Shape) -> bool:
    return (
        isclose(source.Volume, compound_solid.Volume, rel_tol=1e-8)
        and (source.CenterOfMass - compound_solid.CenterOfMass).Length <= 1e-5
    )


def material_references(
    setup: fem.Setup, member: App.DocumentObject
) -> list[tuple[App.DocumentObject, tuple[str, ...]]]:
    references = member.References
    if len(references) == 1:
        obj, names = references[0]
        if obj is not None and tuple(names) == ("",):
            for index, component in enumerate(getattr(setup.source, "Links", []), 1):
                if obj == component:
                    return [(setup.source, (f"Solid{index}",))]
    return references


def _material_members(setup: fem.Setup) -> dict[str, App.DocumentObject]:
    return {
        member.Name: member
        for member in setup.analysis.Group
        if member.isDerivedFrom("App::MaterialObjectPython")
    }


def _current_components(setup: fem.Setup) -> dict[str, App.DocumentObject]:
    components: list[App.DocumentObject] = getattr(setup.source, "Links", [])
    by_name = {obj.Name: obj for obj in components if obj is not None}
    count = getattr(setup.analysis, "CadelaFemComponentCount", 1)
    shape = require_shape(setup.source)
    if not (
        2 <= count == len(by_name) == len(components) == len(shape.Solids)
        and shape.isValid()
    ):
        raise CommandError(
            "invalid_fem_regions",
            "The multipart analysis needs distinct, valid linked solids.",
        )
    shapes: dict[str, Part.Shape] = {}
    for obj, solid in zip(components, shape.Solids, strict=True):
        source = shape_in_document(obj)
        if len(source.Solids) != 1 or not _same_region(source, solid):
            raise CommandError(
                "invalid_fem_regions",
                f"Could not verify the current compound solid for {obj.Name}.",
            )
        _check_region_overlap(obj.Name, source, shapes)
        shapes[obj.Name] = source
    return by_name


def prepare_material_references(setup: fem.Setup) -> None:
    components = _current_components(setup)
    members = _material_members(setup)
    expected = {f"Solid{index}" for index in range(1, len(components) + 1)}
    assigned: set[str] = set()
    for member in members.values():
        references = material_references(setup, member)
        if len(references) != 1:
            break
        obj, names = references[0]
        if (
            obj != setup.source
            or len(names) != 1
            or names[0] not in expected - assigned
        ):
            break
        assigned.add(names[0])
        member.References = [(obj, list(names))]
    else:
        if assigned == expected:
            return
    raise CommandError(
        "invalid_fem_regions",
        "Assign one material to each linked solid in the multipart analysis.",
    )


def _interface(
    document: App.Document,
    item: requests.Tie | requests.Contact,
    compound: App.DocumentObject,
    refs: tuple[str, str],
) -> App.DocumentObject:
    import ObjectsFem

    if isinstance(item, requests.Tie):
        member = ObjectsFem.makeConstraintTie(document)
        member.Tolerance = f"{item.tolerance_mm} mm"
    else:
        member = ObjectsFem.makeConstraintContact(document)
        member.SurfaceBehavior = "Linear"
        member.Slope = f"{item.normal_stiffness_mpa_per_mm} MPa/mm"
        member.Adjust = f"{item.adjust_mm} mm"
        member.Friction = item.friction_coefficient is not None
        if member.Friction:
            member.FrictionCoefficient = item.friction_coefficient
            member.StickSlope = f"{item.tangential_stiffness_mpa_per_mm} MPa/mm"
    member.References = [(compound, [name]) for name in refs]
    return member


def repair_material_regions(
    args: requests.RepairFemMaterialRegions,
) -> fem.AnalysisInspection:
    setup = fem.analysis_setup(args)
    document = setup.analysis.Document
    document_files._ensure_idle(document)
    material_members = _material_members(setup)
    components = _current_components(setup)
    if not (
        len(material_members) == len(components) == len(args.assignments)
        and {item.material_id for item in args.assignments} == set(material_members)
        and {item.object_id for item in args.assignments} == set(components)
    ):
        raise CommandError(
            "invalid_fem_regions",
            "Assign every existing material to a distinct linked solid in the multipart analysis.",
        )
    with undoable_transaction(document, "Repair FEM material regions"):
        expected = []
        for item in args.assignments:
            member = material_members[item.material_id]
            component = components[item.object_id]
            member.References = [(component, [""])]
            expected.append((member, component))
        document.recompute()
        for member, component in expected:
            if [(obj, tuple(names)) for obj, names in member.References] != [
                (component, ("",))
            ]:
                raise CommandError(
                    "invalid_fem_regions",
                    f"FreeCAD did not resolve the material reassignment for {member.Name}.",
                )
        return fem.inspect_analysis(args)


def create_analysis(args: requests.CreateMultipartFemAnalysis) -> fem.Analysis:
    import ObjectsFem

    document = require_document(args.document_id)
    document_files._ensure_idle(document)
    parts = _regions(document, args.regions)
    with undoable_transaction(document, "Create multi-part FEM analysis"):
        compound = document.addObject("Part::Compound", "FemComponents")
        compound.Links = [part.source for part in parts.values()]
        document.recompute()
        shape = require_shape(compound)
        if len(shape.Solids) != len(parts) or not shape.isValid():
            raise CommandError(
                "invalid_fem_geometry",
                "The components did not produce a valid multi-solid mesh source.",
            )
        setup = fem.create_setup(document, compound, args.max_element_size_mm)
        analysis = setup.analysis
        analysis.addProperty(
            "App::PropertyInteger", "CadelaFemComponentCount", "Cadela"
        )
        analysis.CadelaFemComponentCount = len(parts)
        analysis.setEditorMode("CadelaFemComponentCount", 1)
        for part, solid in zip(parts.values(), shape.Solids, strict=True):
            if not _same_region(part.shape, solid):
                raise CommandError(
                    "invalid_fem_geometry",
                    f"Could not verify the mesh region for {part.source.Name}.",
                )
            member = ObjectsFem.makeMaterialSolid(document, "RegionMaterial")
            member.Label = f"{part.source.Label}: {part.values.name}"
            member.Material = fem.elastic_values(
                replace(part.values, name=f"Region{part.solid_index}")
            )
            # Saving a compound subshape link can lose its mapped name after restore.
            member.References = [(part.source, [""])]
            if part.card_id is not None:
                member.UUID = part.card_id
            analysis.addObject(member)
        for scoped in args.boundaries:
            part = parts[scoped.object_id]
            boundary = replace(
                scoped.boundary,
                element=_mapped_element(shape, part, scoped.boundary.element),
            )
            if isinstance(boundary, requests.Force):
                boundary = replace(
                    boundary,
                    direction_element=_mapped_element(
                        shape, part, boundary.direction_element
                    ),
                )
            analysis.addObject(
                fem._boundary_member(document, compound, boundary, ObjectsFem)
            )
        for item in args.interfaces:
            dependent = _mapped_element(
                shape, parts[item.dependent.object_id], item.dependent.face
            )
            independent = _mapped_element(
                shape, parts[item.independent.object_id], item.independent.face
            )
            analysis.addObject(
                _interface(document, item, compound, (dependent, independent))
            )
        for region in args.mesh_regions:
            name = _mapped_element(
                shape, parts[region.target.object_id], region.target.face
            )
            member = ObjectsFem.makeMeshRegion(
                document, setup.mesh, region.element_size_mm
            )
            member.References = [(compound, [name])]
            analysis.addObject(member)
        document.recompute()
    return fem.analysis_identity(setup)
