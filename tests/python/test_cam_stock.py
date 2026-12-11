from types import SimpleNamespace
from unittest.mock import patch

from tests.python.bridge_fixture import BridgeTestCase


class CamStockTests(BridgeTestCase):
    def test_queued_simulation_rejects_a_replacement_path_revision(self) -> None:
        stock = self.bridge_module.model.cam_stock
        args = SimpleNamespace(document_id="Doc", job_id="Job")
        key = ("Doc", "Job")
        document = SimpleNamespace()
        job = SimpleNamespace(Document=document, CadelaGeneratedRevision="first")
        document.getObject = lambda _name: job
        with (
            patch.object(stock, "_runs", {}),
            patch.object(stock, "_schedule"),
            patch.object(stock.cam, "_job", return_value=job),
            patch.object(stock.cam, "_stale", return_value=False),
            patch.object(stock.document_files, "_ensure_idle"),
            patch.object(stock.App, "listDocuments", return_value={"Doc": document}),
        ):
            self.assertEqual(stock.start(args)["state"], "running")
            job.CadelaGeneratedRevision = "newly generated"
            stock._advance(key, stock._runs[key])
            status = stock.status(args)
            self.assertEqual(status["state"], "failed")
            self.assertIn("stale_cam_path", status["error"])
            self.assertIsNone(status["result"])
