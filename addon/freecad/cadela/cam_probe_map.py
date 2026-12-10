from __future__ import annotations

from importlib import import_module

import FreeCAD as App

from .protocol import CommandError

native = import_module("Path.Dressup.Gui.ZCorrect")


class ProbeMap(native.ObjectDressup):
    def __init__(self, obj: App.DocumentObject) -> None:
        super().__init__(obj)
        for name in ("GridX", "GridY", "Offsets"):
            obj.addProperty("App::PropertyFloatList", name, "Probe data")
            obj.setEditorMode(name, 1)
        obj.setEditorMode("probefile", 2)

    def _getinterpSurface(self, obj: App.DocumentObject) -> None:
        import Part

        x_values, y_values, offsets = obj.GridX, obj.GridY, obj.Offsets
        width = len(x_values)
        if width < 2 or len(y_values) < 2 or len(offsets) != width * len(y_values):
            raise CommandError(
                "invalid_cam_probe_map", "The embedded probe grid is incomplete."
            )
        points = [
            [
                App.Vector(x, y, offsets[row * width + col])
                for col, x in enumerate(x_values)
            ]
            for row, y in enumerate(y_values)
        ]
        surface = Part.BSplineSurface()
        surface.interpolate(points)
        obj.interpSurface = surface.toShape()
