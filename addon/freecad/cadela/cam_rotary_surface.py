from importlib import import_module

from . import cam_machine
from .protocol import CommandError

native = import_module("Path.Op.RotarySurface")


class RotarySurface(native.ObjectRotarySurface):
    def _resolve_rotary(self, obj, job):
        bound = cam_machine.assignment(job)
        rotary = bound.profile.rotary if bound else None
        if rotary is None or len(rotary.axes) != 1:
            raise ValueError("Assign a single-axis rotary table to the job.")
        axis = rotary.axes[0]
        letter = axis.letter.upper()
        vector = (
            native.FreeCAD.Vector(1, 0, 0)
            if letter == "A"
            else native.FreeCAD.Vector(0, 1, 0)
        )
        return (
            "X" if letter == "A" else "Y",
            letter,
            vector,
            axis.minimum_deg,
            axis.maximum_deg,
            "unwound",
        )

    def _validate_stock(self, stock, axis_label):
        if getattr(stock, "CadelaRotaryAxis", "") != {"X": "a", "Y": "b"}[axis_label]:
            raise ValueError("Set cylindrical stock along the configured rotary axis.")
        super()._validate_stock(stock, axis_label)

    def opExecute(self, obj):
        super().opExecute(obj)
        if any(command.Name == "G1" for command in self.commandlist):
            path = import_module("Path")
            self.commandlist.append(
                path.Command("G0", {"Z": obj.ClearanceHeight.Value})
            )


def create(job, name):
    if not getattr(job.Stock, "CadelaRotaryAxis", ""):
        raise CommandError(
            "invalid_cam_stock", "Set cylindrical rotary stock in this setup."
        )
    obj = job.Document.addObject("Path::FeaturePython", name)
    obj.Proxy = RotarySurface(obj, name, job)
    return obj
