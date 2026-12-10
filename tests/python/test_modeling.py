from unittest.mock import Mock, patch

from addon.freecad.cadela.protocol import CommandError
from addon.freecad.cadela.protocol.objects import (
    CreateBox,
)
from addon.freecad.cadela.protocol.part_design import CreatePad, PocketThroughAll

from tests.python.bridge_fixture import BridgeTestCase


class ModelingTests(BridgeTestCase):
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
