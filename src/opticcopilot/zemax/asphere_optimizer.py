"""Aspheric surface optimization — find best surface for asphere, optimize coefficients.

Official ZOS-API: Even asphere coefficients can be set as variables and optimized.
TheSystem.LDE.GetSurfaceAt(i).GetAsphericData() for coefficients.
"""

from __future__ import annotations
from typing import Any
from opticcopilot.core.logging_config import get_logger

logger = get_logger(__name__)

def find_best_asphere_surface(system: Any) -> int:
    """Find the surface where adding an asphere would have the most impact.
    Criteria: largest ray height, highest sensitivity to spherical aberration.
    """
    try:
        lde = system.LDE
        n = lde.NumberOfSurfaces
        best_surface = 1
        best_ray_height = 0
        
        for i in range(1, n - 1):
            surf = lde.GetSurfaceAt(i)
            try:
                sd = surf.SemiDiameter
                if sd > best_ray_height:
                    best_ray_height = sd
                    best_surface = i
            except Exception:
                continue
        return best_surface
    except Exception:
        return 2

def make_aspheric(system: Any, surface: int, conic: float = 0.0, 
                  max_order: int = 8) -> bool:
    """Enable aspheric coefficients on a surface up to specified order."""
    try:
        surf = system.LDE.GetSurfaceAt(surface)
        surf.SurfaceType = 3  # Even Asphere
        surf.Conic = conic
        # Set coefficients as variables for orders 4, 6, 8
        for order in [4, 6, 8]:
            if order <= max_order:
                try:
                    # Par 4 = cell 13, Par 6 = cell 14
                    cell_idx = 13 + (order - 4) // 2
                    coef_cell = surf.GetCellAt(cell_idx)
                    coef_cell.MakeSolveVariable()
                except Exception:
                    pass
        logger.info(f"Surface {surface}: enabled even asphere (max order {max_order})")
        return True
    except Exception as e:
        logger.warning(f"Failed to make surface {surface} aspheric: {e}")
        return False

def optimize_aspheres(system: Any, max_surfaces: int = 3, timeout: int = 20) -> dict:
    """Find best surfaces for aspherization and optimize.
    
    Strategy: 
    1. Find top N surfaces by ray height
    2. Add even asphere to each
    3. Run optimization (Hammer)
    4. Report improvement
    """
    from opticcopilot.zemax.merit import get_merit_function_value
    from opticcopilot.zemax.glass_optimizer import run_glass_hammer
    
    initial = get_merit_function_value(system)
    results = {"initial_merit": initial, "aspherized_surfaces": []}
    
    lde = system.LDE
    n = lde.NumberOfSurfaces
    
    # Rank surfaces by semi-diameter (ray height ≈ where asphere helps most)
    surfaces_ranked = []
    for i in range(1, n - 1):
        try:
            sd = lde.GetSurfaceAt(i).SemiDiameter
            surfaces_ranked.append((i, sd))
        except Exception:
            pass
    surfaces_ranked.sort(key=lambda x: x[1], reverse=True)
    
    for surf_idx, _ in surfaces_ranked[:max_surfaces]:
        if make_aspheric(system, surf_idx):
            results["aspherized_surfaces"].append(surf_idx)
    
    if results["aspherized_surfaces"]:
        run_glass_hammer(system, timeout_seconds=timeout)
        final = get_merit_function_value(system)
        results["final_merit"] = final
        results["improvement"] = initial - final
        results["improved"] = final < initial
    
    return results

def remove_asphere(system: Any, surface: int) -> bool:
    """Revert surface back to Standard (spherical)."""
    try:
        surf = system.LDE.GetSurfaceAt(surface)
        surf.SurfaceType = 0  # Standard
        return True
    except Exception:
        return False

def set_conic_optimize(system: Any, surface: int) -> bool:
    """Set conic constant as variable (simpler than full asphere, often enough)."""
    try:
        surf = system.LDE.GetSurfaceAt(surface)
        surf.SurfaceType = 1  # Conic
        surf.ConicCell.MakeSolveVariable()
        logger.info(f"Surface {surface}: conic set as variable")
        return True
    except Exception as e:
        logger.warning(f"Failed to set conic variable: {e}")
        return False
