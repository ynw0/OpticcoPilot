"""Thermal analysis — multi-temperature performance, athermalization.

Official ZOS-API: TheSystem.SystemData.Temperature to set temperature.
Use Multi-Configuration Editor (MCE) for thermal configs.
"""

from __future__ import annotations
import importlib.util
from typing import Any
from opticcopilot.core.logging_config import get_logger

logger = get_logger(__name__)

def _hardcoded_athermal_glasses() -> list[dict]:
    """Fallback list of low-CTE glasses for athermalization."""
    return [
        {"glass": "Fused Silica", "CTE": 0.55, "note": "Best thermal stability, excellent for windows"},
        {"glass": "N-FK5", "CTE": 9.2, "note": "Low dispersion, good thermal"},
        {"glass": "N-PK51", "CTE": 7.2, "note": "Phosphate crown, very low CTE"},
        {"glass": "N-BK7", "CTE": 7.1, "note": "Standard crown, decent thermal"},
    ]

def set_temperature(system: Any, temperature_c: float) -> bool:
    """Set the system temperature in Celsius."""
    try:
        system.SystemData.Temperature = temperature_c
        return True
    except Exception as e:
        logger.warning(f"Failed to set temperature: {e}")
        return False

def setup_thermal_configs(system: Any, temperatures: list[float]) -> dict:
    """Set up multi-configuration for thermal analysis.

    Creates configs at different temperatures for athermalization analysis.
    Typical range: -40°C to +80°C for automotive, -20°C to +60°C for consumer.
    """
    if importlib.util.find_spec("ZOSAPI") is None:
        return {"status": "unavailable", "error": "ZOS-API not available"}

    mce = system.MCE
    # Clear existing beyond config 1
    while mce.NumberOfConfigurations > 1:
        mce.DeleteConfiguration(2)

    for i, temp in enumerate(temperatures):
        if i == 0:
            set_temperature(system, temp)
            continue
        mce.AddConfiguration()
        mce.MakeConfigurationCurrent(i + 1)
        set_temperature(system, temp)

    logger.info(f"Set up {len(temperatures)} thermal configurations: {temperatures}")
    return {"configs": len(temperatures), "temperatures": temperatures}

def analyze_thermal_performance(system: Any, temperatures: list[float] = None) -> dict:
    """Analyze MTF across temperature range. Returns thermal sensitivity."""
    if temperatures is None:
        temperatures = [-40, -20, 0, 20, 40, 60, 80]  # Full automotive range
    
    results = []
    for temp in temperatures:
        try:
            set_temperature(system, temp)
            # Quick MTF check at each temperature
            from opticcopilot.zemax.analysis import run_mtf
            mtf = run_mtf(system)
            results.append({
                "temperature": temp,
                "mtf": getattr(mtf, "average_mtf", 0),
            })
        except Exception as e:
            results.append({"temperature": temp, "error": str(e)})
    
    # Calculate thermal drift
    if len(results) >= 2 and results[0].get("mtf") and results[-1].get("mtf"):
        drift = results[-1]["mtf"] - results[0]["mtf"]
    else:
        drift = 0
    
    return {
        "temperatures_tested": len(results),
        "mtf_drift": drift,
        "temperature_range": f"{temperatures[0]} to {temperatures[-1]}°C",
        "details": results,
        "athermal_assessment": (
            "Good" if abs(drift) < 0.1
            else "Needs athermalization" if abs(drift) < 0.2
            else "Critical — requires thermal compensation"
        )
    }

def recommend_athermal_glasses(system: Any) -> list[dict]:
    """Recommend low-CTE glasses for athermalization.

    Queries the ZOS-API glass catalog when available; otherwise falls back
    to a hardcoded list of low-expansion glasses.

    Key low-expansion glasses:
    - Fused Silica: CTE 0.55 ppm/°C (best thermal stability)
    - N-FK5: CTE 9.2 ppm/°C (low dispersion + moderate CTE)
    - N-PK51: CTE 7.2 ppm/°C
    """
    if importlib.util.find_spec("ZOSAPI") is None:
        return _hardcoded_athermal_glasses()

    try:
        glass_names = ["Fused Silica", "N-FK5", "N-PK51", "N-BK7"]
        results = []
        for glass_name in glass_names:
            catalog = system.SystemData.GlassCatalogs.GetGlassData(glass_name)
            cte = catalog.CTE
            results.append({"glass": glass_name, "CTE": cte, "note": "from ZOS-API catalog"})
        return results
    except (AttributeError, ImportError, Exception):
        return _hardcoded_athermal_glasses()
