"""Thermal analysis using real ZOS-API system data."""

from __future__ import annotations

from typing import Any

from opticcopilot.core.logging_config import get_logger
from opticcopilot.zemax.exceptions import ZemaxSystemError

logger = get_logger(__name__)


def set_temperature(system: Any, temperature_c: float) -> bool:
    """Set the active Zemax system temperature in Celsius."""
    try:
        system.SystemData.Temperature = temperature_c
        return True
    except Exception as exc:
        logger.warning("Failed to set Zemax system temperature", error=str(exc))
        return False


def setup_thermal_configs(system: Any, temperatures: list[float]) -> dict:
    """Set up real ZOS-API multi-configuration thermal states."""
    mce = system.MCE
    while mce.NumberOfConfigurations > 1:
        mce.DeleteConfiguration(2)

    for index, temperature in enumerate(temperatures):
        if index == 0:
            set_temperature(system, temperature)
            continue
        mce.AddConfiguration()
        mce.MakeConfigurationCurrent(index + 1)
        set_temperature(system, temperature)

    logger.info("Set up thermal configurations", temperatures=temperatures)
    return {"configs": len(temperatures), "temperatures": temperatures}


def analyze_thermal_performance(
    system: Any,
    temperatures: list[float] | None = None,
) -> dict:
    """Analyze real MTF across a temperature range."""
    if temperatures is None:
        temperatures = [-40, -20, 0, 20, 40, 60, 80]

    results: list[dict[str, Any]] = []
    for temperature in temperatures:
        try:
            set_temperature(system, temperature)
            from opticcopilot.zemax.analysis import run_mtf

            mtf = run_mtf(system)
            value = getattr(mtf, "average_mtf", None)
            if value is None:
                raise ZemaxSystemError(
                    f"MTF analysis returned no average_mtf at {temperature} C"
                )
            results.append({"temperature": temperature, "mtf": float(value)})
        except Exception as exc:
            results.append({"temperature": temperature, "error": str(exc)})

    valid = [item for item in results if "mtf" in item]
    if len(valid) < 2:
        raise ZemaxSystemError(
            f"Thermal analysis did not produce enough real MTF data: {results}"
        )

    drift = float(valid[-1]["mtf"]) - float(valid[0]["mtf"])
    return {
        "temperatures_tested": len(results),
        "mtf_drift": drift,
        "temperature_range": f"{temperatures[0]} to {temperatures[-1]} C",
        "details": results,
        "athermal_assessment": (
            "Good"
            if abs(drift) < 0.1
            else "Needs athermalization"
            if abs(drift) < 0.2
            else "Critical: requires thermal compensation"
        ),
    }


def recommend_athermal_glasses(system: Any) -> list[dict]:
    """Recommend low-CTE glasses from the active real ZOS-API glass catalog."""
    try:
        glass_names = ["Fused Silica", "N-FK5", "N-PK51", "N-BK7"]
        results: list[dict[str, Any]] = []
        for glass_name in glass_names:
            catalog = system.SystemData.GlassCatalogs.GetGlassData(glass_name)
            results.append(
                {
                    "glass": glass_name,
                    "CTE": float(catalog.CTE),
                    "note": "from ZOS-API catalog",
                }
            )
        return results
    except Exception as exc:
        raise ZemaxSystemError(
            f"Unable to query real ZOS-API glass catalog for athermal recommendations: {exc}"
        ) from exc
