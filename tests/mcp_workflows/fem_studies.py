import math
from pathlib import Path

from .client import Client
from .fem import FEM_STEEL, start_fem_run


def fem_eigen_workflow(client: Client, _directory: Path) -> None:
    doc = {
        "document_id": client.call("create_document", label="Modal and Buckling")[
            "document_id"
        ]
    }
    length, width, height = 150, 8, 6
    beam = client.call(
        "create_box", **doc, length_mm=length, width_mm=width, height_mm=height
    )["object_id"]
    setup = {**doc, "object_id": beam, "material": FEM_STEEL, "max_element_size_mm": 4}
    fixed = {"kind": "fixed", "element": "Face1"}
    modulus = float(FEM_STEEL["youngs_modulus_mpa"])
    density = float(FEM_STEEL["density_kg_m3"])
    pressure = {"kind": "pressure", "element": "Face2", "pressure_mpa": 1}
    invalid = client.request(
        "tools/call",
        {
            "name": "create_fem_analysis",
            "arguments": {
                **setup,
                "study": {"kind": "modal", "modes": 2},
                "boundaries": [fixed, pressure],
            },
        },
    )
    assert invalid["isError"] and "unloaded modal" in invalid["content"][0]["text"], (
        invalid
    )
    for kind, boundaries in (("modal", [fixed]), ("buckling", [fixed, pressure])):
        analysis = client.call(
            "create_fem_analysis",
            **setup,
            study={"kind": kind, "modes": 2},
            boundaries=boundaries,
        )["analysis_id"]
        run = start_fem_run(client, doc, analysis)
        assert run["result"] is None
        first = run["eigen_solution"]
        if kind == "modal":
            expected = (
                1.875104**2
                / (2 * math.pi)
                * math.sqrt(modulus * 1e6 / density / 12)
                * (height / 1000)
                / (length / 1000) ** 2
            )
            modes = first["frequencies"]
            values = [mode["frequency_hz"] for mode in modes]
            assert math.isclose(values[1], expected * width / height, rel_tol=0.035), (
                values
            )
            unit = "Hz"
        else:
            expected = math.pi**2 * modulus * height**2 / (12 * (2 * length) ** 2)
            modes = first["buckling_factors"]
            values = [mode["load_factor"] for mode in modes]
            unit = "load factor"
        assert [mode["mode"] for mode in modes] == [1, 2], modes
        assert math.isclose(values[0], expected, rel_tol=0.035), (
            kind,
            values,
            expected,
        )
        print(f"CalculiX {kind}: {values[0]:.5f} {unit} vs. {expected:.5f} analytical.")
    assert client.call("discard_document", **doc)["state"] == "closed"
