from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from tests.python.bridge_fixture import BridgeTestCase


class ElmerResultTests(BridgeTestCase):
    def test_completed_job_rejects_nonconvergence_outside_log_tail(self) -> None:
        elmer = self.bridge_module.model.fem_elmer
        tail = (
            "Postprocessing results\n" * 250 + "ELMER SOLVER FINISHED AT: 2026/12/10\n"
        )
        with TemporaryDirectory() as directory:
            path = Path(directory) / "solving.log"
            path.write_text(
                "IterSolve: Linear iteration did not converge to tolerance\n" + tail,
                encoding="utf-8",
            )
            job = Mock(log_path=path, log_tail=tail[-4096:])
            with (
                patch.object(elmer, "import_module") as importer,
                self.assertRaisesRegex(RuntimeError, "linear solver did not converge"),
            ):
                elmer.read_solution(job)
            importer.assert_not_called()
