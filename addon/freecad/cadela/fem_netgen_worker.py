import json
from pathlib import Path

import FreeCAD as App
import ObjectsFem
import Part


def run() -> None:
    work = Path.cwd()
    settings = json.loads((work / "netgen-settings.json").read_text(encoding="utf-8"))
    document = App.newDocument("CadelaNetgen")
    try:
        source = document.addObject("Part::Feature", "MeshSource")
        source.Shape = Part.read(str(work / "source.brep"))
        mesh = ObjectsFem.makeMeshNetgenLegacy(document)
        mesh.Shape = source
        mesh.MaxSize = settings["size_mm"]
        mesh.SecondOrder = settings["second_order"]
        document.recompute()
        if not mesh.isValid() or mesh.FemMesh.VolumeCount == 0:
            raise RuntimeError("The native Netgen mesher produced no valid volumes.")
        mesh.FemMesh.write(str(work / "netgen.unv"), False)
    finally:
        App.closeDocument(document.Name)


if __name__ == "__main__":
    run()
