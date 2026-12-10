from __future__ import annotations

from importlib import import_module
from typing import TypedDict

import FreeCAD as App

from .interchange import (
    _STEP_SUFFIXES,
    _absolute_path,
    _export_file,
    _regular_file_size,
)
from .native import (
    ObjectIdentity,
    object_identity,
    require_document,
    require_object,
    require_shape,
    require_subelement,
    shape_in_document,
    undoable_transaction,
)
from .protocol import CommandError
from .protocol import part as requests

_IGES_SUFFIXES = (".iges", ".igs", ".ige")
_BREP_SUFFIXES = (".brep", ".brp")
_PRIMITIVES = {
    "box": ("Box", ("Length", "Width", "Height")),
    "cylinder": ("Cylinder", ("Radius", "Height")),
    "cone": ("Cone", ("Radius1", "Radius2", "Height")),
    "sphere": ("Sphere", ("Radius",)),
    "plane": ("Plane", ("Length", "Width")),
}


class ImportedParts(TypedDict):
    document_id: str
    path: str
    objects: list[ObjectIdentity]
    object_count: int
    truncated: bool


class PartExport(TypedDict):
    document_id: str
    path: str
    size_bytes: int


def _finish(
    document: App.Document,
    obj: App.DocumentObject,
    *,
    solid: bool = False,
) -> App.DocumentObject:
    document.recompute()
    if not obj.isValid() or obj.Shape.isNull() or not obj.Shape.isValid():
        raise CommandError(
            "feature_failed",
            f"{obj.Name}: FreeCAD did not produce valid geometry ({obj.getStatusString()}).",
        )
    if solid and not obj.Shape.Solids:
        raise CommandError("solid_required", f"{obj.Name} did not produce a solid.")
    return obj


def _direction(values: tuple[float, float, float]) -> App.Vector:
    scale = max(abs(value) for value in values)
    if scale == 0:
        raise CommandError("invalid_arguments", "Use a nonzero direction vector.")
    return App.Vector(*(value / scale for value in values)).normalize()


def _objects(document: App.Document, ids: tuple[str, ...]) -> list[App.DocumentObject]:
    return [require_object(document, object_id) for object_id in ids]


def _operands(
    document: App.Document, base_id: str, tool_id: str
) -> tuple[App.DocumentObject, App.DocumentObject]:
    if base_id == tool_id:
        raise CommandError("invalid_arguments", "Choose distinct operands.")
    base, tool = _objects(document, (base_id, tool_id))
    require_shape(base)
    require_shape(tool)
    return base, tool


def create_part_primitive(
    document: App.Document, request: requests.CreatePartPrimitive
) -> App.DocumentObject:
    import_module("Part")
    kind, names = _PRIMITIVES[request.primitive.kind]
    obj = document.addObject(f"Part::{kind}", kind)
    for name, value in zip(names, request.primitive.dimensions, strict=True):
        setattr(obj, name, value)
    if request.label is not None:
        obj.Label = request.label
    return _finish(document, obj, solid=kind != "Plane")


def create_part_sketch(
    document: App.Document, request: requests.CreatePartSketch
) -> App.DocumentObject:
    import_module("Sketcher")
    rotations = {
        "xy": App.Rotation(),
        "xz": App.Rotation(App.Vector(1, 0, 0), 90),
        "yz": App.Rotation(
            App.Vector(0, 1, 0), App.Vector(0, 0, 1), App.Vector(1, 0, 0), "ZXY"
        ),
    }
    rotation = rotations[request.plane]
    sketch = document.addObject("Sketcher::SketchObject", "Sketch")
    sketch.Placement = App.Placement(
        rotation.multVec(App.Vector(0, 0, request.offset_mm)), rotation
    )
    if request.label is not None:
        sketch.Label = request.label
    document.recompute()
    return sketch


def create_part_group(
    document: App.Document, request: requests.CreatePartGroup
) -> App.DocumentObject:
    objects = _objects(document, request.object_ids)
    for obj in objects:
        if any(
            "Group" in owner.PropertiesList and obj in owner.Group
            for owner in obj.InList
        ):
            raise CommandError(
                "nested_member", f"{obj.Name} already belongs to a container."
            )
    group = document.addObject("App::Part", "Part")
    group.Group = objects
    if len(group.Group) != len(objects):
        raise CommandError(
            "group_failed", "FreeCAD did not preserve every requested group member."
        )
    if request.label is not None:
        group.Label = request.label
    document.recompute()
    return group


def make_compound(
    document: App.Document, request: requests.MakeCompound
) -> App.DocumentObject:
    shapes = _objects(document, request.object_ids)
    for obj in shapes:
        require_shape(obj)
    compound = document.addObject("Part::Compound", "Compound")
    compound.Links = shapes
    return _finish(document, compound)


def extrude_shape(
    document: App.Document, request: requests.ExtrudeShape
) -> App.DocumentObject:
    source = require_object(document, request.object_id)
    require_shape(source)
    obj = document.addObject("Part::Extrusion", "Extrude")
    obj.Base = source
    obj.DirMode = "Custom"
    obj.Dir = _direction(request.direction)
    obj.LengthFwd = request.length_mm
    obj.Solid = request.solid
    _finish(document, obj, solid=request.solid)
    source.ViewObject.Visibility = False
    return obj


def revolve_shape(
    document: App.Document, request: requests.RevolveShape
) -> App.DocumentObject:
    source = require_object(document, request.object_id)
    require_shape(source)
    obj = document.addObject("Part::Revolution", "Revolve")
    obj.Source = source
    obj.Axis = _direction(request.direction)
    obj.Base = App.Vector(*(request.center_mm or (0, 0, 0)))
    obj.Angle = request.angle_deg
    obj.Solid = request.solid
    _finish(document, obj, solid=request.solid)
    source.ViewObject.Visibility = False
    return obj


def boolean_shapes(
    document: App.Document, request: requests.BooleanShapes
) -> App.DocumentObject:
    base, tool = _operands(document, request.base_id, request.tool_id)
    if not require_shape(base).Solids or not require_shape(tool).Solids:
        raise CommandError("solid_required", "Boolean operands must contain solids.")
    kind = request.operation.capitalize()
    obj = document.addObject(f"Part::{kind}", kind)
    obj.Base = base
    obj.Tool = tool
    _finish(document, obj, solid=True)
    base.ViewObject.Visibility = tool.ViewObject.Visibility = False
    return obj


def section_shapes(
    document: App.Document, request: requests.SectionShapes
) -> App.DocumentObject:
    base, tool = _operands(document, request.base_id, request.tool_id)
    obj = document.addObject("Part::Section", "Section")
    obj.Base = base
    obj.Tool = tool
    _finish(document, obj)
    if not obj.Shape.Edges:
        raise CommandError("empty_section", "The shapes have no section curves.")
    return obj


def slice_shape(
    document: App.Document, request: requests.SliceShape
) -> App.DocumentObject:
    split = import_module("BOPTools.SplitFeatures")

    base, tool = _operands(document, request.base_id, request.tool_id)
    obj = document.addObject("Part::FeaturePython", "Slice")
    split.FeatureSlice(obj)
    split.ViewProviderSlice(obj.ViewObject)
    obj.Base = base
    obj.Tools = [tool]
    obj.Mode = "Split"
    _finish(document, obj)
    shape = obj.Shape
    if len(shape.childShapes()) < 2:
        raise CommandError(
            "empty_split", "The tool did not split the shape into multiple pieces."
        )
    base.ViewObject.Visibility = tool.ViewObject.Visibility = False
    return obj


def refine_shape(
    document: App.Document, request: requests.RefineShape
) -> App.DocumentObject:
    source = require_object(document, request.object_id)
    require_shape(source)
    obj = document.addObject("Part::Refine", "Refine")
    obj.Source = source
    _finish(document, obj)
    source.ViewObject.Visibility = False
    return obj


def defeature_shape(
    document: App.Document, request: requests.DefeatureShape
) -> App.DocumentObject:
    import Part

    source = require_object(document, request.object_id)
    shape = shape_in_document(source)
    if not shape.Solids:
        raise CommandError("solid_required", "Select a solid to remove features from.")
    for name in request.faces:
        require_subelement(source, name)
    try:
        cleaned = shape.defeaturing([shape.getElement(name) for name in request.faces])
    except (RuntimeError, ValueError, Part.OCCError) as error:
        raise CommandError(
            "feature_failed", f"FreeCAD could not remove those faces: {error}"
        ) from error
    if cleaned.isNull() or cleaned.isSame(shape):
        raise CommandError(
            "feature_failed", "FreeCAD did not remove the selected detail."
        )
    result = document.addObject("Part::Feature", "Defeature")
    result.Shape = cleaned
    _finish(document, result, solid=True)
    source.ViewObject.Visibility = False
    return result


def finish_shape_edges(
    document: App.Document, request: requests.FinishShapeEdges
) -> App.DocumentObject:
    source = require_object(document, request.object_id)
    if not require_shape(source).Solids:
        raise CommandError("solid_required", "Select a solid to finish.")
    for name in request.edges:
        require_subelement(source, name)
    kind = request.operation.capitalize()
    result = document.addObject(f"Part::{kind}", kind)
    result.Base = source
    result.Edges = [
        (int(name[4:]), request.size_mm, request.size_mm) for name in request.edges
    ]
    _finish(document, result, solid=True)
    source.ViewObject.Visibility = False
    return result


def offset_shape(
    document: App.Document, request: requests.OffsetShape
) -> App.DocumentObject:
    source = require_object(document, request.object_id)
    shape = require_shape(source)
    planar = request.kind == "planar"
    kind = "Offset2D" if planar else "Offset"
    result = document.addObject(f"Part::{kind}", kind)
    result.Source = source
    result.Value = request.distance_mm
    result.Join = request.join.capitalize()
    result.Fill = request.fill
    _finish(document, result, solid=bool(not planar and shape.Solids))
    source.ViewObject.Visibility = False
    return result


def _profiles(
    document: App.Document, object_ids: tuple[str, ...], minimum: int
) -> list[App.DocumentObject]:
    if len(object_ids) < minimum:
        raise CommandError("invalid_arguments", f"Supply at least {minimum} profiles.")
    profiles = _objects(document, object_ids)
    for profile in profiles:
        shape = require_shape(profile)
        if shape.Solids or not (shape.Edges or shape.Vertexes):
            raise CommandError(
                "invalid_profile", f"{profile.Name} is not a wire or vertex profile."
            )
    return profiles


def loft_part(document: App.Document, request: requests.LoftPart) -> App.DocumentObject:
    profiles = _profiles(document, request.profile_ids, 2)
    result = document.addObject("Part::Loft", "Loft")
    result.Sections = profiles
    result.Ruled = request.ruled
    result.Closed = request.closed
    result.Solid = request.solid
    _finish(document, result, solid=request.solid)
    for profile in profiles:
        profile.ViewObject.Visibility = False
    return result


def sweep_part(
    document: App.Document, request: requests.SweepPart
) -> App.DocumentObject:
    profiles = _profiles(document, request.profile_ids, 1)
    path = require_object(document, request.path_id)
    if path in profiles or not require_shape(path).Edges:
        raise CommandError(
            "invalid_spine", "Select a path with edges distinct from the profiles."
        )
    for edge in request.path_edges:
        require_subelement(path, edge)
    result = document.addObject("Part::Sweep", "Sweep")
    result.Sections = profiles
    result.Spine = (path, list(request.path_edges))
    result.Solid = request.solid
    result.Frenet = request.frenet
    _finish(document, result, solid=request.solid)
    for source in [path, *profiles]:
        source.ViewObject.Visibility = False
    return result


def boolean_fragments(
    document: App.Document, request: requests.BooleanFragments
) -> App.DocumentObject:
    if len(request.object_ids) < 2:
        raise CommandError("invalid_arguments", "Supply at least two shapes to split.")
    objects = _objects(document, request.object_ids)
    for obj in objects:
        require_shape(obj)
    split = import_module("BOPTools.SplitFeatures")
    result = document.addObject("Part::FeaturePython", "BooleanFragments")
    split.FeatureBooleanFragments(result)
    split.ViewProviderBooleanFragments(result.ViewObject)
    result.Objects = objects
    result.Mode = "Split"
    _finish(document, result)
    for obj in objects:
        obj.ViewObject.Visibility = False
    return result


def filter_compound(
    document: App.Document, request: requests.FilterCompound
) -> App.DocumentObject:
    source = require_object(document, request.object_id)
    shape = require_shape(source)
    if shape.ShapeType not in ("Compound", "CompSolid"):
        raise CommandError("compound_required", "Select a compound to filter.")
    if max(request.child_indices) >= len(shape.childShapes()):
        raise CommandError("child_not_found", "A child index is outside the compound.")
    module = import_module("CompoundTools.CompoundFilter")
    result = module.makeCompoundFilter("CompoundFilter", into_group=document)
    result.Base = source
    result.FilterType = "specific items"
    result.items = ";".join(map(str, request.child_indices))
    _finish(document, result)
    source.ViewObject.Visibility = False
    return result


def _input_file(value: str, suffixes: tuple[str, ...]):
    path = _absolute_path(value, suffixes)
    try:
        _regular_file_size(path)
    except OSError as error:
        raise CommandError(
            "file_open_failed", f"Could not read {path}: {error}"
        ) from error
    return path


def _import_result(
    document: App.Document, path: str, objects: list[App.DocumentObject]
) -> ImportedParts:
    if not objects:
        raise CommandError("import_failed", "FreeCAD did not import any objects.")
    return {
        "document_id": document.Name,
        "path": path,
        "objects": [object_identity(document, obj) for obj in objects[:50]],
        "object_count": len(objects),
        "truncated": len(objects) > 50,
    }


def import_step_objects(
    document: App.Document, request: requests.ImportStepObjects
) -> ImportedParts:
    path = _input_file(request.path, _STEP_SUFFIXES)
    prior = {obj.Name for obj in document.Objects}
    import_module("Import").insert(
        str(path), document.Name, merge=False, useLinkGroup=False
    )
    document.recompute()
    created = [obj for obj in document.Objects if obj.Name not in prior]
    if any(not obj.isValid() for obj in created):
        raise CommandError(
            "import_failed", "FreeCAD reported invalid imported objects."
        )
    return _import_result(document, str(path), created)


def export_step_objects(
    document: App.Document, request: requests.ExportStepObjects
) -> PartExport:
    objects = _objects(document, request.object_ids)
    for obj in objects:
        _check_step_source(obj)
    with _export_file(request.path, _STEP_SUFFIXES) as (staged, destination):
        import_module("Import").export(
            objects, str(staged), exportHidden=True, legacy=False, keepPlacement=True
        )
        size = _regular_file_size(staged)
        with staged.open("rb") as stream:
            header = stream.read(13)
            stream.seek(max(0, size - 128))
            if header != b"ISO-10303-21;" or not stream.read().rstrip().endswith(
                b"END-ISO-10303-21;"
            ):
                raise OSError("FreeCAD produced an incomplete STEP file.")
    return {"document_id": document.Name, "path": str(destination), "size_bytes": size}


def _check_step_source(obj: App.DocumentObject) -> None:
    if obj.TypeId in ("App::Part", "App::DocumentObjectGroup"):
        if not obj.Group:
            raise CommandError(
                "shape_unavailable", f"{obj.Name} has no group members to export."
            )
        for member in obj.Group:
            _check_step_source(member)
        if obj.TypeId == "App::Part":
            try:
                require_shape(obj)
            except CommandError as error:
                raise CommandError(
                    "shape_unavailable",
                    f"{obj.Name} has no visible exportable geometry. Show the group members and retry.",
                ) from error
    else:
        require_shape(obj)


def _import_geometry(
    document: App.Document, path_value: str, suffixes: tuple[str, ...], kind: str
) -> ImportedParts:
    import Part

    path = _input_file(path_value, suffixes)
    try:
        shape = Part.read(str(path))
    except (RuntimeError, ValueError, Part.OCCError) as error:
        raise CommandError(
            "import_failed", f"FreeCAD could not read {kind}: {error}"
        ) from error
    if shape.isNull() or not shape.isValid():
        raise CommandError(
            "import_failed", f"The {kind} file does not contain a valid shape."
        )
    obj = document.addObject("Part::Feature", f"{kind.capitalize()}Import")
    obj.Label = path.stem
    obj.Shape = shape
    _finish(document, obj)
    return _import_result(document, str(path), [obj])


def _export_geometry(
    document: App.Document, request: requests.ExportIges | requests.ExportBrep
) -> PartExport:
    brep = isinstance(request, requests.ExportBrep)
    shape = shape_in_document(require_object(document, request.object_id))
    with _export_file(request.path, _BREP_SUFFIXES if brep else _IGES_SUFFIXES) as (
        staged,
        destination,
    ):
        if brep:
            shape.exportBrep(str(staged))
        else:
            shape.exportIges(str(staged))
        size = _regular_file_size(staged)
    return {"document_id": document.Name, "path": str(destination), "size_bytes": size}


def execute(request: requests.Request) -> ObjectIdentity | ImportedParts | PartExport:
    document = require_document(request.document_id)
    if isinstance(request, requests.ExportStepObjects):
        return export_step_objects(document, request)
    if isinstance(request, (requests.ExportIges, requests.ExportBrep)):
        return _export_geometry(document, request)
    if getattr(document, "Partial", False):
        raise CommandError(
            "document_partial", "Open the full FreeCAD document before editing."
        )
    with undoable_transaction(document, "Cadela: Part modeling"):
        if isinstance(request, requests.ImportStepObjects):
            return import_step_objects(document, request)
        if isinstance(request, requests.ImportIges):
            return _import_geometry(document, request.path, _IGES_SUFFIXES, "IGES")
        if isinstance(request, requests.ImportBrep):
            return _import_geometry(document, request.path, _BREP_SUFFIXES, "BREP")
        if isinstance(request, requests.CreatePartPrimitive):
            obj = create_part_primitive(document, request)
        elif isinstance(request, requests.CreatePartSketch):
            obj = create_part_sketch(document, request)
        elif isinstance(request, requests.CreatePartGroup):
            obj = create_part_group(document, request)
        elif isinstance(request, requests.MakeCompound):
            obj = make_compound(document, request)
        elif isinstance(request, requests.ExtrudeShape):
            obj = extrude_shape(document, request)
        elif isinstance(request, requests.RevolveShape):
            obj = revolve_shape(document, request)
        elif isinstance(request, requests.BooleanShapes):
            obj = boolean_shapes(document, request)
        elif isinstance(request, requests.SectionShapes):
            obj = section_shapes(document, request)
        elif isinstance(request, requests.SliceShape):
            obj = slice_shape(document, request)
        elif isinstance(request, requests.RefineShape):
            obj = refine_shape(document, request)
        elif isinstance(request, requests.DefeatureShape):
            obj = defeature_shape(document, request)
        elif isinstance(request, requests.FinishShapeEdges):
            obj = finish_shape_edges(document, request)
        elif isinstance(request, requests.OffsetShape):
            obj = offset_shape(document, request)
        elif isinstance(request, requests.LoftPart):
            obj = loft_part(document, request)
        elif isinstance(request, requests.SweepPart):
            obj = sweep_part(document, request)
        elif isinstance(request, requests.BooleanFragments):
            obj = boolean_fragments(document, request)
        elif isinstance(request, requests.FilterCompound):
            obj = filter_compound(document, request)
        return object_identity(document, obj)
