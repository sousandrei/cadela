from unittest.mock import Mock, patch

from addon.freecad.cadela.protocol import CommandError
from addon.freecad.cadela.protocol.advanced_design import LoftProfiles
from addon.freecad.cadela.protocol.documents import (
    CloseDocument,
    UndoDocument,
)
from addon.freecad.cadela.protocol.objects import (
    CreateBox,
)
from addon.freecad.cadela.protocol.sketcher import (
    NameSketchConstraint,
)

from tests.python.bridge_fixture import BridgeTestCase


class BridgeTests(BridgeTestCase):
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

    def test_nested_modeling_command_is_rejected(self) -> None:
        bridge = object.__new__(self.bridge_module.Bridge)
        bridge.executing = True
        with self.assertRaisesRegex(CommandError, "already processing"):
            bridge._execute(CreateBox("Doc", 1, 2, 3))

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
