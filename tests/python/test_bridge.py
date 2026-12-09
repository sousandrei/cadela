import sys
import unittest
from importlib import import_module
from pathlib import Path
from tempfile import TemporaryDirectory
from types import ModuleType
from unittest.mock import Mock, patch

from addon.freecad.cadela.protocol import CommandError, decode_request
from addon.freecad.cadela.protocol.advanced_design import LoftProfiles
from addon.freecad.cadela.protocol.documents import (
    CloseDocument,
    GetDocument,
    RecomputeDocument,
    UndoDocument,
)
from addon.freecad.cadela.protocol.fem import ReadFemResults
from addon.freecad.cadela.protocol.mechanical import CreateDatumPlane
from addon.freecad.cadela.protocol.objects import (
    CreateBox,
    InspectObject,
    ListObjects,
    SetProperty,
)
from addon.freecad.cadela.protocol.part import ExtrudeShape
from addon.freecad.cadela.protocol.part_design import CreatePad, PocketThroughAll
from addon.freecad.cadela.protocol.sketcher import (
    CreateCircleSketch,
    CreateRectangleSketch,
    NameSketchConstraint,
)


class ProtocolTests(unittest.TestCase):
    def test_cam_origin_requires_three_numeric_coordinates(self) -> None:
        message = (
            b'{"protocol":1,"command":"create_cam_job","params":'
            b'{"document_id":"Doc","object_id":"Box","origin_mm":[0,true,12],'
            b'"stock_side_mm":1,"stock_top_mm":1,"safe_above_stock_mm":3,'
            b'"clearance_above_stock_mm":5}}'
        )
        with self.assertRaisesRegex(CommandError, "Y must be a finite number"):
            decode_request(message)

    def test_fem_run_targets_decode_and_reject_invalid_uuids(self) -> None:
        prefix = (
            b'{"protocol":1,"command":"read_fem_results","params":'
            b'{"document_id":"Doc","run_id":'
        )
        run_id = "11111111-2222-4333-8444-555555555555"
        self.assertEqual(
            decode_request(prefix + f'"{run_id}"}}}}'.encode()),
            ReadFemResults("Doc", run_id),
        )
        with self.assertRaisesRegex(CommandError, "run UUID"):
            decode_request(prefix + b'"invalid"}}')

    def test_part_requests_decode_defaults_and_checked_vectors(self) -> None:
        self.assertEqual(
            decode_request(
                b'{"protocol":1,"command":"create_datum_plane","params":'
                b'{"document_id":"Doc","body_id":"Body","plane":"xy"}}'
            ),
            CreateDatumPlane("Doc", "Body", plane="xy"),
        )
        self.assertEqual(
            decode_request(
                b'{"protocol":1,"command":"extrude_shape","params":'
                b'{"document_id":"Doc","object_id":"Sketch","direction":'
                b'{"x":0,"y":0,"z":1},"length_mm":2}}'
            ),
            ExtrudeShape("Doc", "Sketch", (0.0, 0.0, 1.0), 2.0),
        )

    def test_part_bridge_still_rejects_malformed_direct_requests(self) -> None:
        prefix = (
            b'{"protocol":1,"command":"extrude_shape","params":'
            b'{"document_id":"Doc","object_id":"Sketch","direction":{"x":0,"y":0,"z":1},'
        )
        for parameters, message in (
            (b'"length_mm":0', "positive dimension"),
            (b'"length_mm":2,"solid":0', "Boolean"),
            (b'"length_mm":2,"extra":2', "Expected parameters"),
        ):
            with (
                self.subTest(parameters=parameters),
                self.assertRaisesRegex(CommandError, message),
            ):
                decode_request(prefix + parameters + b"}}")

    def test_stl_export_rejects_invalid_tessellation_parameters(self) -> None:
        for linear, angular in (
            (b"0", b"15"),
            (b"0.1", b"0"),
            (b"0.1", b"181"),
            (b"0.1", b"true"),
        ):
            with (
                self.subTest(linear=linear, angular=angular),
                self.assertRaisesRegex(CommandError, "deflection"),
            ):
                decode_request(
                    b'{"protocol":1,"command":"export_stl","params":{"document_id":"Doc",'
                    b'"object_id":"Box","path":"test.stl","linear_deflection_mm":'
                    + linear
                    + b',"angular_deflection_deg":'
                    + angular
                    + b"}}"
                )

    def test_view_tools_reject_invalid_placement_and_subelements(self) -> None:
        invalid_requests = (
            (
                b'"command":"set_object_placement","params":{"document_id":"Doc","object_id":"Box"}',
                "Supply translation",
            ),
            (
                b'"command":"set_object_placement","params":{"document_id":"Doc","object_id":"Box","translation_mm":{"x":true,"y":0,"z":0}}',
                "x must be finite",
            ),
            (
                b'"command":"measure_subelement","params":{"document_id":"Doc","object_id":"Box","subelement":"Face0"}',
                "numbered FreeCAD face or edge",
            ),
            (
                b'"command":"set_selection","params":{"document_id":"Doc","targets":[]}',
                "1 to 16",
            ),
        )
        for request, message in invalid_requests:
            with (
                self.subTest(request=request),
                self.assertRaisesRegex(CommandError, message),
            ):
                decode_request(b'{"protocol":1,' + request + b"}")

    def test_document_control_requires_an_explicit_target_for_edits(self) -> None:
        self.assertEqual(
            decode_request(b'{"protocol":1,"command":"get_document","params":{}}'),
            GetDocument(None),
        )
        for command in (
            b"activate_document",
            b"close_document",
            b"undo_document",
            b"redo_document",
        ):
            with (
                self.subTest(command=command),
                self.assertRaisesRegex(CommandError, "document_id"),
            ):
                decode_request(
                    b'{"protocol":1,"command":"' + command + b'","params":{}}'
                )

    def test_requires_an_integer_protocol_version(self) -> None:
        for value in (b"true", b"1.0", b'"1"'):
            with (
                self.subTest(value=value),
                self.assertRaisesRegex(CommandError, "protocol version"),
            ):
                decode_request(b'{"protocol":' + value + b',"command":"ping"}')

    def test_box_command_has_typed_dimensions(self) -> None:
        request = decode_request(
            b'{"protocol":1,"command":"create_box","params":'
            b'{"document_id":"Doc","length_mm":12,"width_mm":24.5,"height_mm":36}}'
        )
        self.assertEqual(request, CreateBox("Doc", 12.0, 24.5, 36.0))

    def test_bad_dimensions_are_rejected(self) -> None:
        for value in (b"0", b"-1", b"true", b"1e309", b'"10"'):
            with (
                self.subTest(value=value),
                self.assertRaisesRegex(CommandError, "length_mm"),
            ):
                decode_request(
                    b'{"protocol":1,"command":"create_box","params":'
                    b'{"document_id":"Doc","length_mm":'
                    + value
                    + b',"width_mm":1,"height_mm":1}}'
                )

    def test_list_objects_rejects_bad_limits(self) -> None:
        for value in (b"0", b"101", b"true", b"1.0"):
            with (
                self.subTest(value=value),
                self.assertRaisesRegex(CommandError, "limit"),
            ):
                decode_request(
                    b'{"protocol":1,"command":"list_objects","params":{"document_id":"Doc","limit":'
                    + value
                    + b"}}"
                )

    def test_empty_property_filter_requests_identity_only(self) -> None:
        request = decode_request(
            b'{"protocol":1,"command":"inspect_object","params":'
            b'{"document_id":"Doc","object_id":"Box","property_names":[]}}'
        )
        self.assertEqual(request, InspectObject("Doc", "Box", ()))

    def test_view_capture_rejects_oversized_images(self) -> None:
        with self.assertRaisesRegex(CommandError, "width must be an integer"):
            decode_request(
                b'{"protocol":1,"command":"capture_view","params":{"document_id":"Doc","width":1025}}'
            )

    def test_rectangle_requires_positive_driving_dimensions(self) -> None:
        request = (
            b'{"protocol":1,"command":"create_rectangle_sketch","params":'
            b'{"document_id":"Doc","body_id":"Body","width_mm":30,"height_mm":20}}'
        )
        self.assertEqual(
            decode_request(request), CreateRectangleSketch("Doc", "Body", 30, 20)
        )
        with self.assertRaisesRegex(CommandError, "height_mm"):
            decode_request(request.replace(b'"height_mm":20', b'"height_mm":0'))

    def test_circle_accepts_signed_coordinates_and_positive_diameter(self) -> None:
        request = (
            b'{"protocol":1,"command":"create_circle_sketch","params":'
            b'{"document_id":"Doc","body_id":"Body","center_x_mm":-5,"center_y_mm":0,"diameter_mm":6}}'
        )
        self.assertEqual(
            decode_request(request), CreateCircleSketch("Doc", "Body", -5, 0, 6)
        )
        with self.assertRaisesRegex(CommandError, "diameter_mm"):
            decode_request(request.replace(b'"diameter_mm":6', b'"diameter_mm":0'))

    def test_pocket_direction_defaults_to_along_the_sketch_normal(self) -> None:
        request = (
            b'{"protocol":1,"command":"pocket_through_all","params":'
            b'{"document_id":"Doc","body_id":"Body","sketch_id":"Sketch"}}'
        )
        self.assertEqual(
            decode_request(request), PocketThroughAll("Doc", "Body", "Sketch", True)
        )
        with self.assertRaisesRegex(CommandError, "reversed must be a Boolean"):
            decode_request(
                request.replace(
                    b'"sketch_id":"Sketch"', b'"sketch_id":"Sketch","reversed":1'
                )
            )


class BridgeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        core = ModuleType("PySide6.QtCore")
        core.__dict__.update(QCoreApplication=Mock(), QTimer=Mock())
        network = ModuleType("PySide6.QtNetwork")
        network.__dict__.update(QLocalServer=Mock(), QLocalSocket=Mock())
        with patch.dict(
            sys.modules,
            {
                "FreeCAD": Mock(),
                "FreeCADGui": Mock(),
                core.__name__: core,
                network.__name__: network,
            },
        ):
            cls.bridge_module = import_module("addon.freecad.cadela.bridge")

    def test_temporary_marker_error_keeps_bridge_running(self) -> None:
        cls = self.bridge_module.Bridge
        bridge = object.__new__(cls)
        bridge.generation = "current"
        bridge.marker = Mock()
        bridge.marker.read_text.side_effect = [
            PermissionError("busy"),
            "current",
            FileNotFoundError(),
        ]
        with patch.object(bridge, "stop") as stop:
            bridge.check_installation()
            stop.assert_not_called()
            self.assertTrue(bridge.installation_current())
            bridge.check_installation()
            stop.assert_called_once()

    def test_coincident_geometry_candidates_are_ambiguous(self) -> None:
        measurement = self.bridge_module.model.measurement
        shape = Mock(Faces=[Mock(), Mock()])
        target = Mock(Name="ImportedPart")
        with (
            patch.object(measurement, "shape_in_document", return_value=shape),
            patch.object(measurement, "_element_signature", return_value="same"),
            self.assertRaisesRegex(CommandError, "Face1, Face2"),
        ):
            measurement.validate_subelement(target, "Face1", "same")

    def test_startup_and_cleanup_errors_are_both_reported(self) -> None:
        bridge = Mock()
        bridge.start.side_effect = OSError("publishing session failed")
        bridge.stop.side_effect = PermissionError("cleanup failed")
        with (
            patch.object(self.bridge_module, "_bridge", None),
            patch.object(self.bridge_module, "Bridge", return_value=bridge),
            patch.object(self.bridge_module.App.Console, "PrintError") as report,
        ):
            self.bridge_module.start()
        messages = [call.args[0] for call in report.call_args_list]
        self.assertEqual(len(messages), 2)
        self.assertIn("publishing session failed", messages[0])
        self.assertIn("cleanup failed", messages[1])

    def test_box_with_null_shape_rolls_back(self) -> None:
        document = Mock(HasPendingTransaction=False)
        document.addObject.return_value.Shape.isNull.return_value = True
        with (
            patch.object(
                self.bridge_module.App, "listDocuments", return_value={"Doc": document}
            ),
            self.assertRaisesRegex(CommandError, "could not create a solid"),
        ):
            self.bridge_module.model.execute(CreateBox("Doc", 1, 2, 3))
        document.openTransaction.assert_called_once()
        document.abortTransaction.assert_called_once()
        document.commitTransaction.assert_not_called()

    def test_nested_modeling_command_is_rejected(self) -> None:
        bridge = object.__new__(self.bridge_module.Bridge)
        bridge.executing = True
        with self.assertRaisesRegex(CommandError, "already processing"):
            bridge._execute(CreateBox("Doc", 1, 2, 3))

    def test_recompute_reports_invalid_features_and_keeps_native_diagnostics(
        self,
    ) -> None:
        files = self.bridge_module.model.document_files
        good = Mock()
        good.isValid.return_value = True
        broken = Mock(Name="Pocket", Label="Pocket", TypeId="PartDesign::Pocket")
        broken.isValid.return_value = False
        broken.getStatusString.return_value = "The profile is open."
        document = Mock(Name="Doc", Objects=[good, broken])
        document.recompute.side_effect = RuntimeError("Recompute failed.")
        document.mustExecute.return_value = True
        with (
            patch.object(files, "require_document", return_value=document),
            patch.object(files, "_ensure_idle"),
        ):
            report = files.recompute_document(RecomputeDocument("Doc"))
        self.assertEqual(report["error"], "Recompute failed.")
        self.assertTrue(report["needs_recompute"])
        self.assertEqual(report["failure_count"], 1)
        self.assertEqual(report["failures"][0]["object_id"], "Pocket")
        self.assertEqual(report["failures"][0]["status"], "The profile is open.")

    def test_export_preserves_a_file_created_while_freecad_writes(self) -> None:
        interchange = self.bridge_module.model.interchange
        with TemporaryDirectory() as directory:
            destination = Path(directory) / "part.step"
            with (
                self.assertRaisesRegex(CommandError, "requires a new filename"),
                interchange._export_file(str(destination), (".step",)) as (
                    staged,
                    path,
                ),
            ):
                staged.write_bytes(b"new export")
                path.write_bytes(b"existing data")
            self.assertEqual(destination.read_bytes(), b"existing data")
            self.assertEqual(list(destination.parent.iterdir()), [destination])

    def test_close_document_replies_before_entering_a_possible_modal_dialog(
        self,
    ) -> None:
        module = self.bridge_module
        bridge = object.__new__(module.Bridge)
        bridge.executing = bridge.closing = False
        document = Mock()
        with (
            patch.object(module.document_files, "prepare_close", return_value=document),
            patch.object(module.document_files, "close_document") as close,
            patch.object(module.App, "listDocuments", return_value={"Doc": document}),
            patch.object(module.QTimer, "singleShot") as schedule,
        ):
            self.assertEqual(
                bridge._execute(CloseDocument("Doc")),
                {"document_id": "Doc", "state": "close_requested"},
            )
            self.assertTrue(bridge.closing)
            close.assert_not_called()
            with self.assertRaisesRegex(CommandError, "close prompt"):
                bridge._execute(UndoDocument("Doc"))
            for request in (
                LoftProfiles("Doc", "Body", ("SectionA", "SectionB")),
                NameSketchConstraint("Doc", "Sketch", 0, "Diameter"),
            ):
                with self.assertRaisesRegex(CommandError, "close prompt"):
                    bridge._execute(request)
            schedule.call_args.args[1]()
            close.assert_called_once_with(document)
            self.assertFalse(bridge.closing)

    def test_document_history_respects_the_current_edit_and_empty_stack(self) -> None:
        files = self.bridge_module.document_files
        document = Mock(HasPendingTransaction=True, UndoCount=0)
        with (
            patch.object(files, "require_document", return_value=document),
            patch.object(files, "_gui_document", return_value=None),
        ):
            with self.assertRaisesRegex(CommandError, "Finish the active edit"):
                files.change_history(UndoDocument("Doc"))
            document.HasPendingTransaction = False
            with self.assertRaisesRegex(CommandError, "no step to undo"):
                files.change_history(UndoDocument("Doc"))
        document.undo.assert_not_called()

    def test_measurement_leaves_volume_empty_for_non_solid_shapes(self) -> None:
        shape = Mock(
            Solids=[],
            BoundBox=Mock(
                XMin=1,
                YMin=2,
                ZMin=3,
                XMax=5,
                YMax=6,
                ZMax=3,
                XLength=4,
                YLength=4,
                ZLength=0,
            ),
        )
        shape.isNull.return_value = False
        measurement = self.bridge_module.model.measurement.measure(
            Mock(Name="Doc"), Mock(Name="Face", Shape=shape)
        )
        self.assertEqual(measurement["bounds_mm"]["size"], {"x": 4, "y": 4, "z": 0})
        self.assertIsNone(measurement["volume_mm3"])

    def test_capture_reports_missing_3d_view(self) -> None:
        view = self.bridge_module.model.view
        with (
            patch.object(
                view.Gui,
                "getDocument",
                return_value=Mock(activeView=Mock(return_value=None)),
            ),
            self.assertRaisesRegex(CommandError, "Open a 3D view"),
        ):
            view.capture(Mock(Name="Doc"), 640, 480)

    def test_pad_rejects_a_profile_from_another_body(self) -> None:
        body = Mock(Name="Body", Group=[])
        sketch = Mock(Name="Sketch", isDerivedFrom=Mock(return_value=True))
        with self.assertRaisesRegex(CommandError, "belongs to body"):
            self.bridge_module.model.part_design.create_pad(Mock(), body, sketch, 5)
        body.newObject.assert_not_called()

    def test_pad_rejects_using_a_sketch_before_the_body_tip(self) -> None:
        sketch = Mock(Name="Sketch", isDerivedFrom=Mock(return_value=True))
        tip = Mock(Name="ExistingPad")
        body = Mock(Name="Body", Group=[sketch, tip], Tip=tip)
        with self.assertRaisesRegex(CommandError, "at or after the body's current tip"):
            self.bridge_module.model.part_design.create_pad(Mock(), body, sketch, 5)
        body.newObject.assert_not_called()

    def test_failed_pad_aborts_the_transaction(self) -> None:
        sketch = Mock(Name="Sketch", isDerivedFrom=Mock(return_value=True))
        sketch.isValid.return_value = True
        sketch.Shape.isNull.return_value = False
        sketch.Shape.isClosed.return_value = True
        body = Mock(Name="Body", Group=[sketch], Tip=None)
        body.isDerivedFrom.return_value = True
        body.newObject.return_value.isValid.return_value = False
        document = Mock(Name="Doc", HasPendingTransaction=False)
        document.getObject.side_effect = {"Body": body, "Sketch": sketch}.get
        with (
            patch.object(
                self.bridge_module.App, "listDocuments", return_value={"Doc": document}
            ),
            self.assertRaisesRegex(CommandError, "could not create one solid"),
        ):
            self.bridge_module.model.execute(CreatePad("Doc", "Body", "Sketch", 5))
        document.abortTransaction.assert_called_once()
        document.commitTransaction.assert_not_called()

    def test_pocket_requires_a_base_solid(self) -> None:
        sketch = Mock(Name="Sketch", isDerivedFrom=Mock(return_value=True))
        sketch.isValid.return_value = True
        sketch.Shape.isNull.return_value = False
        sketch.Shape.isClosed.return_value = True
        body = Mock(Name="Body", Group=[sketch], Tip=None)
        with self.assertRaisesRegex(CommandError, "Create a solid in the body"):
            self.bridge_module.model.part_design.pocket_through_all(
                Mock(), body, sketch, True
            )
        body.newObject.assert_not_called()

    def test_pocket_that_removes_no_material_aborts_the_transaction(self) -> None:
        base = Mock(Name="ExistingPad", isDerivedFrom=Mock(return_value=True))
        base.Shape.isNull.return_value = False
        base.Shape.Solids = [Mock()]
        base.Shape.Volume = 100
        sketch = Mock(Name="Sketch", isDerivedFrom=Mock(return_value=True))
        sketch.isValid.return_value = True
        sketch.Shape.isNull.return_value = False
        sketch.Shape.isClosed.return_value = True
        body = Mock(Name="Body", Group=[base, sketch], Tip=base)
        body.isDerivedFrom.return_value = True
        pocket = body.newObject.return_value
        pocket.isValid.return_value = True
        pocket.Shape.isNull.return_value = False
        pocket.Shape.Solids = [Mock()]
        pocket.Shape.Volume = 100
        document = Mock(Name="Doc", HasPendingTransaction=False)
        document.getObject.side_effect = {"Body": body, "Sketch": sketch}.get
        with (
            patch.object(
                self.bridge_module.App, "listDocuments", return_value={"Doc": document}
            ),
            self.assertRaisesRegex(CommandError, "did not remove material"),
        ):
            self.bridge_module.model.execute(PocketThroughAll("Doc", "Body", "Sketch"))
        document.abortTransaction.assert_called_once()
        document.commitTransaction.assert_not_called()

    def test_object_cursor_survives_removal_and_cannot_cross_documents(self) -> None:
        objects = [
            Mock(Name=name, Label=name, TypeId="Part::Box") for name in ("Z", "A", "B")
        ]
        document = Mock(Name="Doc", Objects=objects)
        with patch.object(
            self.bridge_module.App,
            "listDocuments",
            return_value={"Doc": document, "Other": Mock(Name="Other")},
        ):
            model = self.bridge_module.model
            first = model.objects.list_objects(ListObjects("Doc", limit=1))
            self.assertEqual(first["objects"][0]["object_id"], "A")
            cursor = first["next_cursor"]
            document.Objects = [objects[0], objects[2]]
            second = model.objects.list_objects(
                ListObjects("Doc", limit=2, cursor=cursor)
            )
            self.assertEqual(
                [obj["object_id"] for obj in second["objects"]], ["B", "Z"]
            )
            self.assertIsNone(second["next_cursor"])
            with self.assertRaisesRegex(
                CommandError, "cursor returned for this document"
            ):
                model.objects.list_objects(ListObjects("Other", limit=2, cursor=cursor))

    def test_property_preview_limits_count_and_long_strings(self) -> None:
        names = [f"Text{index}" for index in range(25)]
        obj = Mock(PropertiesList=names, ExpressionEngine=[])
        obj.getTypeIdOfProperty.return_value = "App::PropertyString"
        obj.getEditorMode.return_value = []
        obj.getPropertyStatus.return_value = []
        for name in names:
            setattr(obj, name, "x" * 800)
        properties = self.bridge_module.model.objects.properties
        preview, truncated = properties.inspect(obj, None)
        self.assertTrue(truncated)
        self.assertEqual(len(preview), 24)
        exact, truncated = properties.inspect(obj, ("Text24",))
        self.assertFalse(truncated)
        self.assertEqual([entry["name"] for entry in exact], ["Text24"])
        self.assertTrue(exact[0]["value_truncated"])
        self.assertEqual(exact[0]["value"], "x" * 512)

    def test_expression_driven_property_is_not_editable(self) -> None:
        document = Mock(Name="Doc", HasPendingTransaction=False)
        obj = document.getObject.return_value
        obj.Name = "Box"
        obj.PropertiesList = ["Length"]
        obj.ExpressionEngine = [("Length", "2 * Width")]
        obj.getEditorMode.return_value = []
        obj.getPropertyStatus.return_value = []
        obj.getTypeIdOfProperty.return_value = "App::PropertyLength"
        obj.Length.Value = 30
        with (
            patch.object(
                self.bridge_module.App, "listDocuments", return_value={"Doc": document}
            ),
            self.assertRaisesRegex(CommandError, "not editable"),
        ):
            self.bridge_module.model.execute(SetProperty("Doc", "Box", "Length", 25))
        document.openTransaction.assert_not_called()
        self.assertEqual(obj.Length.Value, 30)

    def test_property_edit_rolls_back_if_recompute_fails(self) -> None:
        document = Mock(Name="Doc", HasPendingTransaction=False)
        obj = document.getObject.return_value
        obj.Name = "Box"
        obj.Label = "Box"
        obj.PropertiesList = ["Label"]
        obj.ExpressionEngine = []
        obj.getEditorMode.return_value = []
        obj.getPropertyStatus.return_value = []
        obj.getTypeIdOfProperty.return_value = "App::PropertyString"
        obj.isValid.return_value = False
        obj.getStatusString.return_value = "Test recompute error"
        with (
            patch.object(
                self.bridge_module.App, "listDocuments", return_value={"Doc": document}
            ),
            self.assertRaisesRegex(CommandError, "Test recompute error"),
        ):
            self.bridge_module.model.execute(
                SetProperty("Doc", "Box", "Label", "Renamed")
            )
        document.abortTransaction.assert_called_once()
        document.commitTransaction.assert_not_called()

    def test_save_as_rejects_an_existing_destination(self) -> None:
        files = self.bridge_module.model.document_files
        document = Mock(HasPendingTransaction=False, Partial=False)
        with TemporaryDirectory() as temporary:
            path = Path(temporary) / "existing.FCStd"
            path.write_bytes(b"existing file")
            with self.assertRaisesRegex(CommandError, "requires a new filename"):
                files.save_as(document, str(path))
            self.assertEqual(path.read_bytes(), b"existing file")
        document.saveAs.assert_not_called()

    def test_failed_save_as_restores_the_document_identity(self) -> None:
        files = self.bridge_module.model.document_files
        document = Mock(
            FileName="Original.FCStd",
            Label="Original",
            HasPendingTransaction=False,
            Partial=False,
        )

        def fail_save(path: str) -> None:
            document.FileName = path
            document.Label = "Copy"
            raise OSError("disk full")

        document.saveAs.side_effect = fail_save
        with (
            TemporaryDirectory() as temporary,
            patch.object(files.App, "listDocuments", return_value={"Doc": document}),
            self.assertRaisesRegex(CommandError, "disk full"),
        ):
            files.save_as(document, str(Path(temporary) / "Copy.FCStd"))
        self.assertEqual(document.FileName, "Original.FCStd")
        self.assertEqual(document.Label, "Original")

    def test_open_reuses_an_existing_document_for_the_same_file(self) -> None:
        files = self.bridge_module.model.document_files
        with TemporaryDirectory() as temporary:
            path = Path(temporary) / "Open.FCStd"
            path.touch()
            document = Mock(Name="AlreadyOpen", FileName=str(path), Label="Open")
            with (
                patch.object(
                    files.App, "listDocuments", return_value={"AlreadyOpen": document}
                ),
                patch.object(files.App, "openDocument") as open_document,
            ):
                self.assertEqual(
                    files.open_document(str(path))["document_id"], "AlreadyOpen"
                )
                open_document.assert_not_called()
