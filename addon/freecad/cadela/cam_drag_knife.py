from __future__ import annotations

from importlib import import_module

import FreeCAD as App

native = import_module("Path.Dressup.Gui.Dragknife")


class DragKnife(native.ObjectDressup):
    def execute(self, obj: App.DocumentObject) -> None:
        super().execute(obj)
        if obj.Base is None:
            return
        path = import_module("Path")
        base = obj.Base
        tool = base.ToolController
        if tool is None:
            return
        safe = base.SafeHeight.Value
        commands = []
        z = None
        position: dict[str, float] = {}
        for move in obj.Path.Commands:
            if move.Name not in {"G0", "G1", "G2", "G3"}:
                commands.append(move)
                continue
            parameters = move.Parameters
            xy = {axis: parameters[axis] for axis in "XY" if axis in parameters}
            lateral = any(position.get(axis) != value for axis, value in xy.items())
            target_z = parameters.get("Z", z)
            if (
                move.Name == "G0"
                and lateral
                and target_z is not None
                and target_z >= safe
                and (z is None or z < safe)
            ):
                # The native dress-up puts the base XY on its retract after extending a cut.
                commands.append(path.Command("G0", {"Z": target_z}))
            elif move.Name != "G0" and "F" not in parameters:
                parameters["F"] = (
                    tool.HorizFeed.Value
                    if lateral or move.Name != "G1"
                    else tool.VertFeed.Value
                )
                move = path.Command(move.Name, parameters, move.Annotations)
            commands.append(move)
            position.update(xy)
            z = target_z
        obj.Path = path.Path(commands)
