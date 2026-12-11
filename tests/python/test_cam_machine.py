from types import SimpleNamespace

from tests.python.bridge_fixture import BridgeTestCase


class CamMachineTests(BridgeTestCase):
    def test_removed_machine_cannot_fall_back_to_implicit_post(self) -> None:
        machine = self.bridge_module.model.cam_machine
        job = SimpleNamespace(CadelaMachine=None, CadelaMachineAssigned=True)
        with self.assertRaisesRegex(
            machine.CommandError, "assigned machine was removed"
        ):
            machine.assignment(job)
        job.CadelaMachineAssigned = False
        self.assertIsNone(machine.assignment(job))

    def test_posted_axis_is_checked_after_inch_rounding(self) -> None:
        post = self.bridge_module.model.cam_post
        assigned = SimpleNamespace(
            work_offset="G55",
            travel=SimpleNamespace(
                minimum_mm=(-10, -10, -10),
                maximum_mm=(0.50, 10, 10),
                work_origin_machine_mm=(0, 0, 0),
            ),
        )
        with self.assertRaisesRegex(post.CommandError, "Posted machine X"):
            post.check_modal_output(
                "G90 G55\nG1 X0.020\nM2", "linuxcnc", "inch", assigned
            )

    def test_dynapath_text_is_not_read_as_machine_motion(self) -> None:
        post = self.bridge_module.model.cam_post
        assigned = SimpleNamespace(
            work_offset="G55",
            travel=SimpleNamespace(
                minimum_mm=(-10, -10, -10),
                maximum_mm=(10, 10, 10),
                work_origin_machine_mm=(0, 0, 0),
            ),
        )
        program = "(T)PROJECT: X1000 G28 G70$\nG90 G71\nE02\nG0X1Y2Z3\nM2"
        post.check_units(program, "dynapath", "mm")
        post.check_modal_output(program, "dynapath", "mm", assigned)
        with self.assertRaisesRegex(post.CommandError, "coordinate change"):
            post.check_modal_output(
                program.replace("G0X1", "G52 X1"), "dynapath", "mm", assigned
            )
