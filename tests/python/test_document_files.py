from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from addon.freecad.cadela.protocol import CommandError
from addon.freecad.cadela.protocol.documents import (
    RecomputeDocument,
    UndoDocument,
)

from tests.python.bridge_fixture import BridgeTestCase


class DocumentFileTests(BridgeTestCase):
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
