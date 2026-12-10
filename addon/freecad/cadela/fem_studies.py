from __future__ import annotations

from importlib import import_module
from math import isfinite
from typing import TYPE_CHECKING, TypedDict

from .native import require_subelement
from .protocol import fem as requests

if TYPE_CHECKING:
    from pathlib import Path

    import FreeCAD as App

    from .fem import Setup


class ModalFrequency(TypedDict):
    mode: int
    frequency_hz: float


class BucklingFactor(TypedDict):
    mode: int
    load_factor: float


class EigenSolution(TypedDict, total=False):
    frequencies: list[ModalFrequency]
    buckling_factors: list[BucklingFactor]


class ThermalSolution(TypedDict):
    time_s: float
    min_temperature_k: float
    max_temperature_k: float


class IncrementProgress(TypedDict):
    step: int
    increment: int
    attempt: int
    iterations: int
    total_time_s: float
    increment_size_s: float
    accepted: bool


def read_increment(path: Path) -> IncrementProgress | None:
    try:
        with path.open("rb") as stream:
            size = stream.seek(0, 2)
            stream.seek(max(0, size - 4096))
            if size > 4096:
                stream.readline()
            lines = stream.read().decode("ascii", errors="replace").splitlines()
    except OSError:
        return None
    for line in reversed(lines):
        fields = line.split()
        if len(fields) != 7:
            continue
        step, increment, attempt, iterations = fields[:4]
        if not all(
            token.isdecimal()
            for token in (step, increment, attempt.removesuffix("U"), iterations)
        ):
            continue
        try:
            total, _, size = (float(field) for field in fields[4:])
        except ValueError:
            continue
        if not isfinite(total) or not isfinite(size):
            continue
        return {
            "step": int(step),
            "increment": int(increment),
            "attempt": int(attempt.removesuffix("U")),
            "iterations": int(iterations),
            "total_time_s": total,
            "increment_size_s": size,
            "accepted": not attempt.endswith("U"),
        }
    return None


def configure(
    setup: Setup, material: App.DocumentObject, study: requests.Study
) -> None:
    solver = setup.solver
    if isinstance(study, requests.ThermalStudy):
        _thermal(setup, material, study)
        return
    if isinstance(study, requests.NonlinearStudy):
        _nonlinear(setup, material, study)
        return
    if study.kind == "modal":
        solver.AnalysisType = "frequency"
        solver.EigenmodesCount = study.modes
        solver.EigenmodeLowLimit = "0 Hz"
        solver.EigenmodeHighLimit = "0 Hz"
    else:
        solver.AnalysisType = "buckling"
        solver.BucklingFactors = study.modes


def _increments(solver: App.DocumentObject, settings: requests.Increments) -> None:
    solver.TimePeriod = f"{settings.duration_s} s"
    solver.TimeInitialIncrement = f"{settings.initial_increment_s} s"
    solver.TimeMinimumIncrement = f"{settings.min_increment_s} s"
    solver.TimeMaximumIncrement = f"{settings.max_increment_s} s"
    solver.IncrementsMaximum = settings.max_increments
    solver.AutomaticIncrementation = True


def _thermal(
    setup: Setup, material: App.DocumentObject, study: requests.ThermalStudy
) -> None:
    import ObjectsFem

    document = setup.analysis.Document
    solver = setup.solver
    solver.AnalysisType = "thermomech"
    solver.ThermoMechType = (
        "pure heat transfer" if study.coupling == "heat_transfer" else study.coupling
    )
    solver.ThermoMechSteadyState = study.transient is None
    if study.transient is not None:
        _increments(solver, study.transient)
    material.Material = {
        **material.Material,
        "ThermalConductivity": f"{study.material.conductivity_w_m_k} W/m/K",
        "SpecificHeat": f"{study.material.specific_heat_j_kg_k} J/kg/K",
        "ThermalExpansionCoefficient": f"{study.material.expansion_per_k} mm/mm/K",
        "ThermalExpansionReferenceTemperature": f"{study.initial_temperature_k} K",
    }
    initial = ObjectsFem.makeConstraintInitialTemperature(document)
    initial.InitialTemperature = f"{study.initial_temperature_k} K"
    setup.analysis.addObject(initial)
    for boundary in study.conditions:
        if isinstance(boundary, requests.BodyHeat):
            member = ObjectsFem.makeConstraintBodyHeatSource(document)
            member.Mode = "Total Power"
            member.TotalPower = f"{boundary.total_power_w} W"
            member.References = [(setup.source, ["Solid1"])]
        else:
            require_subelement(setup.source, boundary.face)
            member = _surface_heat(document, boundary)
            member.References = [(setup.source, [boundary.face])]
        setup.analysis.addObject(member)


def _surface_heat(
    document: App.Document,
    boundary: requests.Temperature
    | requests.Flux
    | requests.Convection
    | requests.Radiation,
) -> App.DocumentObject:
    import ObjectsFem

    if isinstance(boundary, requests.Temperature):
        member = ObjectsFem.makeConstraintTemperature(document)
        member.Temperature = f"{boundary.temperature_k} K"
        return member
    member = ObjectsFem.makeConstraintHeatflux(document)
    member.ConstraintType = boundary.kind.capitalize()
    if isinstance(boundary, requests.Flux):
        member.DistributedHeatFlux = f"{boundary.inward_w_m2} W/m^2"
    else:
        member.AmbientTemp = f"{boundary.ambient_temperature_k} K"
        if isinstance(boundary, requests.Convection):
            member.FilmCoef = f"{boundary.coefficient_w_m2_k} W/m^2/K"
        else:
            member.Emissivity = boundary.emissivity
    return member


def _nonlinear(
    setup: Setup, material: App.DocumentObject, study: requests.NonlinearStudy
) -> None:
    import ObjectsFem

    setup.solver.GeometricalNonlinearity = study.geometric_nonlinearity
    setup.solver.MaterialNonlinearity = study.plasticity is not None
    _increments(setup.solver, study.increments)
    if study.plasticity is not None:
        feature = ObjectsFem.makeMaterialMechanicalNonlinear(
            setup.analysis.Document, material
        )
        feature.MaterialModelNonlinearity = f"{study.plasticity.hardening} hardening"
        feature.YieldPoints = [
            f"{point.stress_mpa}, {point.plastic_strain}"
            for point in study.plasticity.points
        ]


def read_eigen_solution(path: Path, analysis_type: str) -> EigenSolution:
    if analysis_type == "frequency":
        read_result = import_module("feminout.importCcxDatResults").readResult

        frequencies: list[ModalFrequency] = [
            {"mode": int(row["eigenmode"]), "frequency_hz": float(row["frequency"])}
            for row in read_result(str(path))
        ]
        if not frequencies or any(
            row["mode"] < 1 or not isfinite(row["frequency_hz"]) for row in frequencies
        ):
            raise RuntimeError("CalculiX did not return usable natural frequencies.")
        return {"frequencies": frequencies}

    factors: list[BucklingFactor] = []
    section = False
    with path.open(encoding="ascii", errors="replace") as stream:
        for line in stream:
            if "B U C K L I N G   F A C T O R   O U T P U T" in line:
                section = True
            elif section:
                fields = line.split()
                if len(fields) == 2 and fields[0].isdigit():
                    mode, factor = int(fields[0]), float(fields[1])
                    if mode < 1 or not isfinite(factor):
                        raise RuntimeError(
                            "CalculiX returned an invalid buckling factor."
                        )
                    factors.append({"mode": mode, "load_factor": factor})
                elif factors:
                    break
    if not factors:
        raise RuntimeError("CalculiX did not return usable buckling factors.")
    return {"buckling_factors": factors}
