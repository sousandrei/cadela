from __future__ import annotations

import json
import os
from math import isfinite, sqrt
from pathlib import Path
from shutil import which
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING, Any
from uuid import uuid4

import FreeCAD as App

from . import document_files, fem, fem_mesh
from .native import (
    private_documents,
    require_document,
    require_object,
    require_subelement,
    shape_in_document,
)
from .protocol import CommandError
from .protocol import fem_mesh as requests

if TYPE_CHECKING:
    import Part


_HEXA_CORNERS = (
    (1, 3, 4),
    (2, 0, 5),
    (3, 1, 6),
    (0, 2, 7),
    (7, 5, 0),
    (4, 6, 1),
    (5, 7, 2),
    (6, 4, 3),
)


def netgen_console() -> str | None:
    bin_dir = str(Path(App.getHomePath()) / "bin")
    return which("freecadcmd", path=bin_dir) or which("FreeCADCmd", path=bin_dir)


def hexa_summary(mesh: Any, expected: int) -> fem.MeshSummary:
    if (
        mesh.VolumeCount != expected
        or mesh.HexaCount != expected
        or not 0 < mesh.NodeCount <= fem.MAX_NODES
    ):
        raise CommandError(
            "invalid_hexa_mesh",
            f"Expected {expected} hexahedra, got {mesh.HexaCount} hexahedra among {mesh.VolumeCount} volumes.",
        )
    positions = mesh.Nodes
    minimum = 1.0
    for element in mesh.Volumes:
        nodes = [positions[node] for node in mesh.getElementNodes(element)]
        if len(nodes) != 8:
            raise CommandError(
                "invalid_hexa_mesh", "Expected an eight-node hexahedron."
            )
        for origin, adjacent in enumerate(_HEXA_CORNERS):
            a, b, c = (nodes[index] - nodes[origin] for index in adjacent)
            scale = a.Length * b.Length * c.Length
            # FreeCAD's hexahedron node ordering gives a negative determinant at a regular corner.
            quality = -a.dot(b.cross(c)) / scale if scale else 0
            if not isfinite(quality) or quality <= 0:
                raise CommandError(
                    "invalid_hexa_mesh",
                    f"Hexahedron {element} has a nonpositive corner Jacobian.",
                )
            minimum = min(minimum, quality)
    return {
        "nodes": mesh.NodeCount,
        "volume_elements": mesh.VolumeCount,
        "min_hexa_scaled_jacobian": minimum,
    }


def expected_hexahedra(shape: Part.Shape, divisions: int | None) -> int | None:
    if divisions is None:
        return None
    if (
        not shape.Solids
        or not 1 <= divisions <= 32
        or len(shape.Solids) * (divisions + 1) ** 3 > fem.MAX_NODES
    ):
        raise CommandError(
            "invalid_hexa_mesh", "Reduce the number of divisions or mesh fewer volumes."
        )
    if any(
        len(solid.Faces) != 6
        or len(solid.Edges) != 12
        or any(len(face.Edges) != 4 for face in solid.Faces)
        for solid in shape.Solids
    ):
        raise CommandError(
            "invalid_hexa_geometry",
            "Use volumes with six quadrilateral faces for the transfinite mesh.",
        )
    return len(shape.Solids) * divisions**3


def _transfinite(mesh: App.DocumentObject) -> App.DocumentObject | None:
    return next(
        (
            item
            for item in getattr(mesh, "MeshRefinementList", ())
            if getattr(item, "CadelaTransfinite", False)
        ),
        None,
    )


def transfinite_divisions(mesh: App.DocumentObject) -> int | None:
    feature = _transfinite(mesh)
    return None if feature is None else feature.Nodes - 1


def configure_transfinite(
    mesh: App.DocumentObject, source: App.DocumentObject, divisions: int | None
) -> App.DocumentObject | None:
    import ObjectsFem

    feature = _transfinite(mesh)
    if divisions is None:
        if feature is not None:
            mesh.MeshRefinementList = [
                item for item in mesh.MeshRefinementList if item != feature
            ]
            mesh.Document.removeObject(feature.Name)
        return None

    shape = shape_in_document(source)
    expected_hexahedra(shape, divisions)
    if feature is None:
        if not hasattr(ObjectsFem, "makeMeshTransfiniteVolume"):
            raise CommandError(
                "transfinite_unavailable",
                "This FreeCAD build does not expose native Gmsh transfinite volumes.",
            )
        feature = ObjectsFem.makeMeshTransfiniteVolume(mesh.Document, mesh)
        feature.addProperty("App::PropertyBool", "CadelaTransfinite", "Cadela")
        feature.CadelaTransfinite = True
        feature.setEditorMode("CadelaTransfinite", 1)
    feature.References = [
        (source, [f"Solid{index}" for index in range(1, len(shape.Solids) + 1)])
    ]
    feature.Nodes = divisions + 1
    feature.UseAutomation = True
    feature.Recombine = True
    return feature


def _configure_boundary_layer(
    mesh: App.DocumentObject, source: App.DocumentObject, layer: requests.BoundaryLayer
) -> None:
    import ObjectsFem

    if not hasattr(ObjectsFem, "makeMeshBoundaryLayer"):
        raise CommandError(
            "boundary_layer_unavailable",
            "This FreeCAD build does not expose native Gmsh boundary layers.",
        )
    face_edges = source.Shape.Faces[0].Edges
    for name in layer.edges:
        edge = require_subelement(source, name)
        if not any(edge.isSame(candidate) for candidate in face_edges):
            raise CommandError(
                "invalid_boundary_layer", "Select edges of the planar face."
            )
    mesh.ElementDimension = "2D"
    feature = ObjectsFem.makeMeshBoundaryLayer(mesh.Document, mesh)
    feature.References = [(source, list(layer.edges))]
    feature.NumberOfLayers = layer.layers
    feature.MinimumThickness = f"{layer.first_thickness_mm} mm"
    feature.GrowthRate = layer.growth_ratio


def triangle_summary(mesh: Any) -> fem.MeshSummary:
    if (
        mesh.VolumeCount
        or not mesh.FaceCount
        or not 0 < mesh.NodeCount <= fem.MAX_NODES
    ):
        raise CommandError(
            "invalid_surface_mesh", "Expected a bounded triangular surface mesh."
        )
    positions = mesh.Nodes
    minimum = 1.0
    for element in mesh.Faces:
        nodes = mesh.getElementNodes(element)
        if len(nodes) not in (3, 6):
            raise CommandError("invalid_surface_mesh", "Expected triangular faces.")
        a, b, c = (positions[node] for node in nodes[:3])
        ab, ac, bc = b - a, c - a, c - b
        scale = ab.dot(ab) + ac.dot(ac) + bc.dot(bc)
        quality = 2 * sqrt(3) * ab.cross(ac).Length / scale if scale else 0
        if not isfinite(quality) or quality <= 0:
            raise CommandError(
                "invalid_surface_mesh", f"Triangle {element} has zero area."
            )
        minimum = min(minimum, quality)
    return {
        "nodes": mesh.NodeCount,
        "volume_elements": 0,
        "surface_elements": mesh.FaceCount,
        "min_triangle_mean_ratio": minimum,
    }


def _start_gmsh(job: fem.Job, args: requests.StartFemMesh, shape: Part.Shape) -> None:
    import ObjectsFem

    gmsh = fem._binary("Gmsh", "gmsh")
    job.gmsh_version = fem._version(gmsh, "--version", "Gmsh")
    previous = App.ActiveDocument
    try:
        document = App.newDocument(
            f"CadelaFem{job.run_id.replace('-', '')}", hidden=True, temp=True
        )
        job.snapshot_id = document.Name
        private_documents.add(document.Name)
        source = document.addObject("Part::Feature", "MeshSource")
        source.Shape = shape
        document.recompute()
        mesh = ObjectsFem.makeMeshGmsh(document)
        mesh.Shape = source
        mesh.CharacteristicLengthMax = f"{args.max_element_size_mm} mm"
        mesh.ElementOrder = "1st" if args.element_order == 1 else "2nd"
        for group in args.groups:
            for element in group.elements:
                require_subelement(source, element)
            fem_mesh.configure_geometry_group(mesh, source, group.name, group.elements)
        configure_transfinite(mesh, source, args.hex_divisions)
        if args.boundary_layer is not None:
            _configure_boundary_layer(mesh, source, args.boundary_layer)
        driver = fem.prepare_gmsh(mesh, job.directory.name)
        job.mesh_driver = driver
        fem._launch(job, gmsh, ["-v", "3", "-", driver.model_file])
    finally:
        if previous is not None:
            App.setActiveDocument(previous.Name)


def _start_netgen(job: fem.Job, args: requests.StartFemMesh, shape: Part.Shape) -> None:
    console = netgen_console()
    if console is None:
        raise CommandError(
            "netgen_unavailable",
            "Install a FreeCAD build with the console executable and native Netgen mesher.",
        )
    work = Path(job.directory.name)
    shape.exportBrep(str(work / "source.brep"))
    (work / "netgen-settings.json").write_text(
        json.dumps(
            {
                "size_mm": args.max_element_size_mm,
                "second_order": args.element_order == 2,
            }
        ),
        encoding="utf-8",
    )
    macro = work / "netgen.FCMacro"
    macro.write_bytes(Path(__file__).with_name("fem_netgen_worker.py").read_bytes())
    profile = work / "profile"
    profile.mkdir()
    env = {
        **os.environ,
        "FREECAD_USER_HOME": str(profile),
        "FREECAD_USER_DATA": str(profile),
    }
    fem._launch(job, console, ["--console", str(macro)], env)


def start(args: requests.StartFemMesh) -> fem.Run:
    import Part

    document = require_document(args.document_id)
    document_files._ensure_idle(document)
    fem.ensure_run_available()
    source = require_object(document, args.object_id)
    shape = shape_in_document(source)
    if args.boundary_layer is not None:
        if (
            args.mesher != "gmsh"
            or args.hex_divisions is not None
            or len(shape.Faces) != 1
            or not isinstance(shape.Faces[0].Surface, Part.Plane)
            or not shape.isValid()
        ):
            raise CommandError(
                "invalid_boundary_layer", "Choose one valid planar face with Gmsh."
            )
    elif not shape.Solids or not shape.isValid():
        raise CommandError(
            "invalid_fem_geometry", "Choose valid solid or partitioned geometry."
        )
    if args.hex_divisions is not None and (
        args.mesher != "gmsh" or args.element_order != 1
    ):
        raise CommandError(
            "invalid_hexa_mesh",
            "Use first-order Gmsh elements for transfinite hexahedra.",
        )
    if args.mesher == "netgen" and args.groups:
        raise CommandError(
            "invalid_fem_mesh_group", "Use Gmsh for named geometry groups."
        )
    expected = expected_hexahedra(shape, args.hex_divisions)
    job = fem.Job(
        run_id=str(uuid4()),
        document=document,
        document_id=document.Name,
        analysis_id=None,
        analysis_token=None,
        revision=fem.mesh_source_revision(source),
        max_element_size_mm=args.max_element_size_mm,
        snapshot_id=None,
        directory=TemporaryDirectory(prefix="cadela-mesh-"),
        mesh_driver=None,
        solver_executable=None,
        gmsh_version=None,
        calculix_version=None,
        source_id=source.Name,
        mesher=args.mesher,
        hex_divisions=args.hex_divisions,
        expected_hex_count=expected,
        element_order=args.element_order,
        surface_mesh=args.boundary_layer is not None,
    )
    try:
        if args.mesher == "gmsh":
            _start_gmsh(job, args, shape)
        else:
            _start_netgen(job, args, shape)
    except Exception:
        try:
            if job.snapshot_id is not None:
                fem._close_snapshot(job.snapshot_id)
        finally:
            job.directory.cleanup()
        raise
    return fem.register_run(job)


def complete_mesh(job: fem.Job) -> None:
    if job.mesher == "gmsh":
        driver = job.mesh_driver
        driver.update_properties()
        mesh = fem_mesh.snapshot_mesh(driver.obj, driver.part_obj)
        path = Path(driver.temp_file_mesh)
    else:
        path = Path(job.directory.name) / "netgen.unv"
        mesh = fem_mesh._read_unv(path)
    if job.surface_mesh:
        job.mesh = triangle_summary(mesh)
    elif job.expected_hex_count is not None:
        job.mesh = hexa_summary(mesh, job.expected_hex_count)
    else:
        job.mesh = fem._mesh_summary(mesh)
    job.mesh_revision = fem.mesh_file_revision(path)
    job.mesh_snapshot = mesh
