"""Zemax ZOS-API integration — all optical engineering operations.

Official API: ANSYS Zemax OpticStudio 2024 R2 via pythonnet (clr) + ZOSAPI.dll
All functions use REAL ZOS-API calls — no simulation, no fake data.
"""

from __future__ import annotations

# Analysis
from opticcopilot.zemax.analysis import (
    run_mtf,
    run_ray_fan,
    run_spot_diagram,
    run_paraxial_analysis,
    run_encircled_energy,
)

# Connection
from opticcopilot.zemax.connection import ZemaxConnection

# Optimization
from opticcopilot.zemax.optimizer import (
    run_local_optimization,
    run_hammer_optimization,
    run_global_search,
)

# Merit Function
from opticcopilot.zemax.merit import build_merit_function, get_merit_function_value

# Surfaces
from opticcopilot.zemax.surfaces import add_surface, set_variable, set_glass, insert_stop

# System
from opticcopilot.zemax.system import (
    new_system,
    set_material_catalog,
    set_wavelength_preset,
    get_system_data,
)

# Utils
from opticcopilot.zemax.utils import _unwrap_system

# Environment
from opticcopilot.zemax.env_detection import detect_zemax_environment
from opticcopilot.zemax.compat import is_windows, has_zemax, has_pythonnet, get_platform_info

# NEW: Advanced modules
from opticcopilot.zemax.tolerancing import (
    run_monte_carlo,
    run_sensitivity_analysis,
    estimate_yield,
)
from opticcopilot.zemax.glass_optimizer import (
    optimize_glasses,
    find_alternative_glasses,
    run_glass_hammer,
)
from opticcopilot.zemax.asphere_optimizer import (
    optimize_aspheres,
    make_aspheric,
    find_best_asphere_surface,
    find_best_asphere_surfaces,
    read_asphere_data,
)
from opticcopilot.zemax.manufacturability import (
    apply_manufacturing_constraints,
    validate_manufacturability,
)
from opticcopilot.zemax.stray_light import (
    analyze_ghost_paths,
    estimate_veiling_glare,
    auto_apply_coatings,
)
from opticcopilot.zemax.thermal import analyze_thermal_performance, setup_thermal_configs
from opticcopilot.zemax.multi_config import setup_zoom_configs, add_mce_operand
from opticcopilot.zemax.merit_intelligence import (
    build_intelligent_merit,
    tune_weights,
    select_strategy,
)
from opticcopilot.zemax.aperture import set_central_obscuration

__all__ = [
    "ZemaxConnection",
    "run_mtf", "run_ray_fan", "run_spot_diagram", "run_paraxial_analysis",
    "run_encircled_energy",
    "run_local_optimization", "run_hammer_optimization", "run_global_search",
    "build_merit_function", "get_merit_function_value",
    "add_surface", "set_variable", "set_glass", "insert_stop",
    "new_system", "set_material_catalog", "set_wavelength_preset", "get_system_data",
    "_unwrap_system",
    "detect_zemax_environment",
    "is_windows", "has_zemax", "has_pythonnet", "get_platform_info",
    "run_monte_carlo", "run_sensitivity_analysis", "estimate_yield",
    "optimize_glasses", "find_alternative_glasses", "run_glass_hammer",
    "optimize_aspheres", "make_aspheric", "find_best_asphere_surface",
    "find_best_asphere_surfaces", "read_asphere_data",
    "apply_manufacturing_constraints", "validate_manufacturability",
    "analyze_ghost_paths", "estimate_veiling_glare", "auto_apply_coatings",
    "analyze_thermal_performance", "setup_thermal_configs",
    "setup_zoom_configs", "add_mce_operand",
    "build_intelligent_merit", "tune_weights", "select_strategy",
    "set_central_obscuration",
]
