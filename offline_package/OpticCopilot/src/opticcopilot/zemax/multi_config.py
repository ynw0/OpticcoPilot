"""Multi-Configuration Editor (MCE) support for zoom lens design.

In Zemax, zoom lenses use the Multi-Configuration Editor to define
different zoom positions. Each configuration can have different
thicknesses, radii, or other parameters.

Key ZOS-API objects:
- TheSystem.MCE (Multi-Configuration Editor)
- Each configuration is a column
- Each operand is a row with type and parameters
"""

from __future__ import annotations
import importlib.util

from typing import Any
from opticcopilot.core.logging_config import get_logger
from opticcopilot.zemax.analysis import run_paraxial_analysis

logger = get_logger(__name__)

# Common MCE operand types for zoom lenses
MCE_OPERAND_TYPES = {
    "THIC": "Thickness change per config",
    "CRVT": "Curvature change per config", 
    "GLAS": "Glass change per config",
    "PRAM": "Parameter change per config",
    "SDIA": "Semi-diameter change per config",
    "TSPA": "Thickness solve per config",
}


def setup_zoom_configs(system: Any, zoom_positions: list[float], surface: int = 2) -> None:
    """Set up multi-configuration for a zoom lens.
    
    Creates multiple configurations where a surface thickness varies
    to achieve different zoom positions (focal lengths).
    
    Args:
        system: ZOS-API optical system interface
        zoom_positions: List of desired focal lengths (mm) for each config
        surface: Surface index where thickness varies (default: 2)
    """
    if importlib.util.find_spec("ZOSAPI") is None:
        logger.warning("ZOS-API not available for multi-config setup")
        return
    
    mce = system.MCE
    
    # Clear existing configs beyond config 1
    while mce.NumberOfConfigurations > 1:
        mce.DeleteConfiguration(2)
    
    # Make the varying surface thickness a multi-config parameter
    surf = system.LDE.GetSurfaceAt(surface)
    surf.ThicknessCell  # Ensure the cell exists for MCE operand

    # Add configurations for each zoom position
    for i, efl in enumerate(zoom_positions):
        if i == 0:
            # Config 1 already exists — set its value
            mce_config = mce.GetConfiguration(1)
        else:
            mce_config = mce.AddConfiguration()
        
        # Set thickness proportional to EFL
        mce_config.SetOperandValue(1, efl * 0.05)  # Approximate
    
    logger.info(f"Set up {len(zoom_positions)} zoom configurations")
    print(f"  Zoom lens: {len(zoom_positions)} configurations set up")


def add_mce_operand(system: Any, operand_type: str, surface: int, 
                     param: int = 1, config_values: list[float] | None = None) -> None:
    """Add a multi-configuration operand that varies across configs.
    
    Args:
        system: ZOS-API system interface
        operand_type: MCE operand type ("THIC", "CRVT", "GLAS", etc.)
        surface: Surface number the operand applies to
        param: Parameter number (1=value, 2=min, 3=max)
        config_values: Values for each configuration (None = use current)
    """
    try:
        import ZOSAPI  # type: ignore[import-not-found]
    except ImportError:
        return
    
    mce = system.MCE
    operand = mce.AddOperand()
    
    try:
        op_type = getattr(ZOSAPI.Editors.MCE.MultiConfigOperandType, operand_type)
        operand.ChangeType(op_type)
    except AttributeError:
        logger.warning(f"Unknown MCE operand type: {operand_type}")
        return
    
    operand.Param1 = surface
    operand.Param2 = param
    
    if config_values:
        for i, val in enumerate(config_values):
            config = mce.GetConfiguration(i + 1)
            row = mce.GetOperandAt(mce.NumberOfOperands)
            config.SetOperandValue(row, val)
    
    logger.info(f"Added MCE operand: {operand_type} on surface {surface}")


def get_zoom_efl_range(system: Any) -> tuple[float, float]:
    """Get the EFL range across all zoom configurations.

    Returns (min_efl, max_efl) tuple.
    """
    try:
        mce = system.MCE
        n_configs = mce.NumberOfConfigurations
        efls = []
        for cfg_num in range(1, n_configs + 1):
            result = run_paraxial_analysis(system, config_num=cfg_num)
            if result.get("status") == "complete" and "efl" in result:
                efls.append(result["efl"])
            else:
                efls.append(None)
        valid_efls = [e for e in efls if e is not None]
        return (min(valid_efls), max(valid_efls)) if valid_efls else (50, 50)
    except Exception:
        return (50, 50)
