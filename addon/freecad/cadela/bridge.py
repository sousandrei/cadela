from __future__ import annotations

import json
import os
import secrets
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory

import FreeCAD as App
import FreeCADGui as Gui

try:
    from PySide6.QtCore import QCoreApplication, QTimer
    from PySide6.QtNetwork import QLocalServer, QLocalSocket
except ImportError:
    from PySide2.QtCore import QCoreApplication, QTimer
    from PySide2.QtNetwork import QLocalServer, QLocalSocket

from . import cam as cam_runtime
from . import document_files, model
from . import fem as fem_runtime
from . import fem_post as fem_post_runtime
from .protocol import (
    MAX_REQUEST_BYTES,
    PROTOCOL,
    Command,
    CommandError,
    Request,
    advanced_design,
    assembly,
    assembly_workflows,
    cam,
    cam_dressup,
    decode_request,
    fem,
    fem_mesh,
    fem_post,
    material,
    mechanical,
    part,
    scripting,
    spreadsheet,
    techdraw,
)
from .protocol.components import CreateLinkedComponent
from .protocol.documents import (
    ActivateDocument,
    CloseDocument,
    CreateDocument,
    DiscardDocument,
    OpenDocument,
    RecomputeDocument,
    RedoDocument,
    SaveDocument,
    SaveDocumentAs,
    UndoDocument,
)
from .protocol.interchange import ExportStep, ExportStl, ImportStep
from .protocol.objects import (
    CreateBox,
    DeleteObject,
    SetObjectPlacement,
    SetObjectVisibility,
    SetProperty,
)
from .protocol.part_design import (
    ChamferEdges,
    CreateBody,
    CreatePad,
    FilletEdges,
    HelicalProfile,
    LinearPattern,
    PocketSketch,
    PocketThroughAll,
    PolarPattern,
    RotateProfile,
)
from .protocol.sketcher import (
    AddSketchConstraints,
    AddSketchGeometry,
    CreateCircleSketch,
    CreateRectangleSketch,
    CreateSketch,
    ExternalProjection,
    NameSketchConstraint,
    RemoveSketchConstraints,
    RemoveSketchGeometry,
    SetSketchConstraint,
)
from .protocol.viewport import ClearSelection, FitView, SetSelection, SetViewOrientation

_bridge: Bridge | None = None


class Bridge:
    def __init__(self) -> None:
        addon = Path(__file__).resolve().parents[2]
        self.marker = addon / ".cadela-installation"
        self.generation = self.marker.read_text(encoding="utf-8")
        runtime = addon.parents[1] / "Cadela"
        self.record = runtime / f"session-{os.getpid()}.json"
        self.server = QLocalServer()
        self.server.setSocketOptions(QLocalServer.UserAccessOption)
        self.directory: TemporaryDirectory[str] | None = None
        self.watch: QTimer | None = None
        self.closing = False
        self.executing = False
        self.native_assembly = find_spec("Assembly") is not None
        self.assembly_saved_simulations = self.native_assembly and (
            find_spec("CommandCreateSimulation") is not None
        )
        self.fem_static = fem_runtime.available()
        self.cam_milling = cam_runtime.available()

    def start(self) -> None:
        if os.name == "nt":
            address = "cadela-" + secrets.token_hex(16)
        else:
            self.directory = TemporaryDirectory(prefix="cadela-", dir="/tmp")
            address = str(Path(self.directory.name) / "bridge")
        if not self.server.listen(address):
            raise RuntimeError(self.server.errorString())
        self.server.newConnection.connect(self.accept)
        temporary = self.record.with_suffix(".tmp")
        temporary.write_text(
            json.dumps(
                {
                    "address": self.server.fullServerName(),
                    "generation": self.generation,
                }
            ),
            encoding="utf-8",
        )
        temporary.replace(self.record)
        QCoreApplication.instance().aboutToQuit.connect(self.stop)
        self.watch = QTimer(self.server)
        self.watch.timeout.connect(self.maintain)
        self.watch.start(1000)

    def installation_current(self) -> bool | None:
        try:
            return self.marker.read_text(encoding="utf-8") == self.generation
        except FileNotFoundError:
            return False
        except (OSError, UnicodeError):
            return None

    def check_installation(self) -> None:
        if self.installation_current() is False:
            self.stop()

    def maintain(self) -> None:
        self.check_installation()
        if (
            self.watch is not None
            and self.watch.isActive()
            and not self.executing
            and not self.closing
        ):
            self.executing = True
            try:
                fem_runtime.advance_runs()
            finally:
                self.executing = False

    def stop(self) -> None:
        if self.watch is not None:
            self.watch.stop()
        self.server.close()
        fem_runtime.stop_runs()
        fem_post_runtime.stop_animations()
        for path in (self.record, self.record.with_suffix(".tmp")):
            try:
                path.unlink(missing_ok=True)
            except OSError as error:
                App.Console.PrintError(
                    f"Cadela could not remove {path.name}: {error}\n"
                )
        if self.directory is not None:
            self.directory.cleanup()

    def accept(self) -> None:
        while self.server.hasPendingConnections():
            peer = self.server.nextPendingConnection()
            peer.setReadBufferSize(MAX_REQUEST_BYTES)
            # PySide may not have a Python wrapper for the accepted socket's Qt slots.
            peer.disconnected.connect(lambda peer=peer: peer.deleteLater())
            deadline = QTimer(peer)
            deadline.setSingleShot(True)
            deadline.timeout.connect(lambda peer=peer: peer.abort())
            peer.readyRead.connect(
                lambda peer=peer, deadline=deadline: self.read(peer, deadline)
            )
            deadline.start(2000)
            if peer.bytesAvailable():
                self.read(peer, deadline)

    def read(self, peer: QLocalSocket, deadline: QTimer) -> None:
        if self.installation_current() is not True:
            peer.abort()
            return
        if not peer.canReadLine():
            if peer.bytesAvailable() >= MAX_REQUEST_BYTES:
                peer.abort()
            return
        deadline.stop()
        peer.readyRead.disconnect()

        response: dict[str, object] = {
            "protocol": PROTOCOL,
            "pid": os.getpid(),
            "version": ".".join(App.Version()[:3]),
            "native_diagnostics": True,
            "freecad_log": App.ConfigGet("LoggingFileName") or None
            if App.ConfigGet("LoggingFile") == "1"
            else None,
            "modeling": True,
            "property_editing": True,
            "document_files": True,
            "bounded_results": True,
            "viewport_tools": True,
            "part_design": True,
            "through_pocket": True,
            "document_control": True,
            "object_view_control": True,
            "interchange": True,
            "sketch_editing": True,
            "sketch_refinement": True,
            "advanced_part_design": True,
            "part_design_revision": True,
            "part_design_feature_options": True,
            "part_design_specialty": True,
            "model_refinement": True,
            "linked_components": True,
            "view_orientation": True,
            "document_discard": True,
            "rotational_features": True,
            "engineering_inspection": True,
            "mechanical_design": True,
            "part_modeling": True,
            "native_assembly": self.native_assembly,
            "assembly_workflows": self.native_assembly,
            "assembly_extended_joints": self.native_assembly,
            "assembly_saved_simulations": self.assembly_saved_simulations,
            "parametric_advanced": True,
            "spreadsheet_editing": True,
            "spreadsheet_exchange": True,
            "material_cards": find_spec("Materials") is not None,
            "fem_static": self.fem_static,
            "fem_reference_repair": self.fem_static,
            "fem_mesh_results": self.fem_static,
            "fem_mesh_exchange": self.fem_static,
            "fem_mesh_generation": self.fem_static,
            "cam_milling": self.cam_milling,
            "python_scripting": True,
            "techdraw_pages": find_spec("TechDraw") is not None
            and find_spec("TechDrawGui") is not None,
        }
        close = False
        try:
            request = decode_request(bytes(peer.readLine(MAX_REQUEST_BYTES)))
            result = self._execute(request)
            if result is not None:
                response["result"] = result
            close = request is Command.CLOSE
        except CommandError as error:
            response["error"] = {"code": error.code, "message": str(error)}
        except Exception as error:  # noqa: BLE001 -- Report FreeCAD exceptions at the RPC boundary.
            App.Console.PrintError(f"Cadela FreeCAD operation failed: {error}\n")
            response["error"] = {"code": "freecad_error", "message": str(error)}
        peer.write((json.dumps(response) + "\n").encode("utf-8"))
        peer.disconnectFromServer()
        if close and not self.closing:
            self.closing = True
            QTimer.singleShot(0, self.close_freecad)

    def _execute(self, request: Request) -> model.Result | None:
        if request is Command.PING:
            return None
        if self.executing:
            raise CommandError(
                "freecad_busy", "FreeCAD is already processing a Cadela command."
            )
        if request is Command.CLOSE:
            if self.closing:
                raise CommandError(
                    "freecad_busy", "A FreeCAD close request is already in progress."
                )
            return None
        if self.closing and isinstance(
            request,
            (
                CreateBox,
                advanced_design.Request,
                spreadsheet.Mutation,
                spreadsheet.ExportSpreadsheetCsv,
                material.AssignMaterial,
                fem.CreateFemAnalysis,
                fem.CreateMultipartFemAnalysis,
                fem.RepairFemMaterialRegions,
                fem.ConfigureFemMesh,
                fem.SetFemMeshRegion,
                fem.SaveFemResult,
                fem_post.Create,
                fem_post.SetFrame,
                fem_post.Export,
                fem_mesh.Mutation,
                fem_mesh.ExportFemMesh,
                fem.StartFemAnalysis,
                fem.ExportFemResults,
                fem.ExportFemSolverFiles,
                cam.CreateCamJob,
                cam.ConfigureCamSetup,
                cam.SimulateCamStock,
                cam.AddCamTool,
                cam.ExportCamToolBit,
                cam.SetCamOperation,
                cam_dressup.SetCamDressups,
                cam.OrderCamOperations,
                cam.GenerateCamPaths,
                cam.PostprocessCamJob,
                scripting.RunPython,
                techdraw.Mutation,
                mechanical.Request,
                assembly.Mutation,
                assembly_workflows.Mutation,
                part.Request,
                DeleteObject,
                CreateLinkedComponent,
                ExternalProjection,
                CreateBody,
                CreateCircleSketch,
                CreateDocument,
                CreatePad,
                CreateRectangleSketch,
                CreateSketch,
                AddSketchGeometry,
                NameSketchConstraint,
                AddSketchConstraints,
                SetSketchConstraint,
                RemoveSketchGeometry,
                RemoveSketchConstraints,
                PocketThroughAll,
                PocketSketch,
                LinearPattern,
                HelicalProfile,
                RotateProfile,
                PolarPattern,
                ChamferEdges,
                FilletEdges,
                RecomputeDocument,
                SetProperty,
                SetObjectPlacement,
                SetObjectVisibility,
                SetSelection,
                ClearSelection,
                FitView,
                SetViewOrientation,
                ImportStep,
                ExportStep,
                ExportStl,
                OpenDocument,
                SaveDocument,
                SaveDocumentAs,
                ActivateDocument,
                CloseDocument,
                DiscardDocument,
                UndoDocument,
                RedoDocument,
            ),
        ):
            raise CommandError(
                "freecad_busy", "Resolve the FreeCAD close prompt before editing."
            )

        self.executing = True
        try:
            if isinstance(request, CloseDocument):
                document = document_files.prepare_close(request)
                self.closing = True
                QTimer.singleShot(
                    0, lambda: self.close_document(document, request.document_id)
                )
                return {"document_id": request.document_id, "state": "close_requested"}
            return model.execute(request)
        finally:
            self.executing = False

    def close_freecad(self) -> None:
        try:
            Gui.getMainWindow().close()
        finally:
            self.closing = False

    def close_document(self, document: App.Document, document_id: str) -> None:
        try:
            if App.listDocuments().get(document_id) == document:
                document_files.close_document(document)
        except (CommandError, RuntimeError) as error:
            App.Console.PrintError(f"Cadela could not close {document_id!r}: {error}\n")
        finally:
            self.closing = False


def start() -> None:
    global _bridge
    if _bridge is not None:
        return
    bridge = None
    try:
        bridge = Bridge()
        bridge.start()
    except (OSError, RuntimeError) as error:
        App.Console.PrintError(f"Cadela bridge could not start: {error}\n")
        if bridge is not None:
            try:
                bridge.stop()
            except (OSError, RuntimeError) as cleanup_error:
                App.Console.PrintError(
                    f"Cadela bridge cleanup failed: {cleanup_error}\n"
                )
        return
    _bridge = bridge
