from unittest.mock import Mock, patch

from addon.freecad.cadela.protocol import CommandError
from addon.freecad.cadela.protocol.objects import (
    ListObjects,
    SetProperty,
)

from tests.python.bridge_fixture import BridgeTestCase


class InspectionTests(BridgeTestCase):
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
