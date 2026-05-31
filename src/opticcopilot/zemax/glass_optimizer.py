"""Glass optimization — Hammer with Glass Substitution, glass selection intelligence.

Official ZOS-API: Hammer optimization includes glass substitution when enabled.
TheSystem.Tools.OpenHammerOptimization() with glass substitution settings.
"""

from __future__ import annotations
from typing import Any
from opticcopilot.core.logging_config import get_logger

logger = get_logger(__name__)

def run_glass_hammer(system: Any, timeout_seconds: int = 30) -> dict:
    """Run Hammer optimization with glass substitution enabled.
    Zemax will try substituting glasses to improve performance.
    """
    try:
        from opticcopilot.zemax.merit import get_merit_function_value
        initial = get_merit_function_value(system)
        
        hammer = system.Tools.OpenHammerOptimization()
        # Enable glass substitution
        try:
            hammer.UseGlassSubstitution = True
        except AttributeError:
            pass
        hammer.RunAndWaitWithTimeout(timeout_seconds)
        hammer.Cancel()
        hammer.WaitForCompletion()
        hammer.Close()
        
        final = get_merit_function_value(system)
        improved = final < initial
        return {
            "initial_merit": initial,
            "final_merit": final,
            "improvement": initial - final,
            "improved": improved,
            "status": "complete"
        }
    except Exception as e:
        return {"status": "unavailable", "error": str(e)}

def substitute_glass(system: Any, surface: int, target_glass: str) -> bool:
    """Replace glass on a specific surface. Returns True if successful."""
    try:
        lde = system.LDE
        surf = lde.GetSurfaceAt(surface)
        surf.Material = target_glass
        logger.info(f"Surface {surface}: glass → {target_glass}")
        return True
    except Exception as e:
        logger.warning(f"Glass substitution failed: {e}")
        return False

def find_alternative_glasses(glass_name: str, knowledge_base: dict | None = None) -> list[dict]:
    """Find alternative glasses with similar nd/Vd from learned glass database.
    
    First tries to read from data/learned/glass_database/glass_database.json
    (695 glasses learned from Zemax Glasscat), falls back to built-in catalog.
    """
    # Try learned database first
    import json
    import os
    db_path = os.path.join(os.path.dirname(__file__), '../../data/learned/glass_database/glass_database.json')
    db_path = os.path.abspath(db_path)
    
    if os.path.exists(db_path):
        try:
            with open(db_path) as f:
                all_glasses = json.load(f)
            # Find target glass properties
            target = None
            for g in all_glasses:
                if g.get('name', '').upper() == glass_name.upper():
                    target = g
                    break
            if target:
                nd, vd = target.get('nd'), target.get('vd')
                alternatives = []
                for g in all_glasses:
                    if g.get('name', '').upper() != glass_name.upper() and g.get('nd') and g.get('vd'):
                        nd_diff = abs(g['nd'] - nd)
                        vd_diff = abs(g['vd'] - vd)
                        if nd_diff < 0.1 and vd_diff < 15:
                            alternatives.append({
                                'glass': g['name'],
                                'nd': g['nd'],
                                'vd': g['vd'],
                                'catalog': g.get('catalog', ''),
                                'similarity': round(1 - (nd_diff * 5 + vd_diff * 0.02), 3)
                            })
                alternatives.sort(key=lambda x: x['similarity'], reverse=True)
                if alternatives:
                    return alternatives[:10]
        except Exception:
            pass
    
    # Built-in alternates are only engineering hints; they are not used as
    # measured analysis data and must never masquerade as a successful catalog
    # query. Unknown glasses return no candidates instead of a default glass.
    alternatives = {
        "N-BK7":  [{"glass": "H-K9L", "nd": 1.5168, "vd": 64.2, "note": "Chinese equivalent, 30% cheaper"},
                    {"glass": "N-BAK2", "nd": 1.5399, "vd": 59.7, "note": "Slightly higher index"},
                    {"glass": "N-SK5", "nd": 1.5891, "vd": 61.2, "note": "Higher index, similar dispersion"}],
        "N-F2":   [{"glass": "H-ZF2", "nd": 1.6727, "vd": 32.2, "note": "Chinese equivalent"},
                    {"glass": "N-BAF10", "nd": 1.6700, "vd": 47.1, "note": "Lower dispersion alternative"},
                    {"glass": "N-SF2", "nd": 1.6477, "vd": 33.8, "note": "Similar flint"}],
        "N-SF2":  [{"glass": "H-ZF3", "nd": 1.7174, "vd": 29.5, "note": "Higher index"},
                    {"glass": "N-SF5", "nd": 1.6727, "vd": 32.2, "note": "Lower index alternative"}],
        "N-SF11": [{"glass": "H-ZF7LA", "nd": 1.8052, "vd": 25.4, "note": "Chinese equivalent"},
                    {"glass": "N-SF6", "nd": 1.8052, "vd": 25.4, "note": "Identical optical properties"}],
        "N-LASF9":[{"glass": "H-LAF3B", "nd": 1.7440, "vd": 44.9, "note": "Lower index, higher Vd"},
                    {"glass": "N-LASF44","nd": 1.8042, "vd": 46.5, "note": "Similar, slightly lower index"}],
    }
    return alternatives.get(glass_name, [])

def optimize_glasses(system: Any, surfaces: list[int] | None = None, max_iterations: int = 3) -> dict:
    """Iterative glass optimization — try alternate glasses per surface.
    For each surface, try 3 alternatives, keep the best.
    """
    results = []
    lde = system.LDE
    if surfaces is None:
        n = lde.NumberOfSurfaces
        surfaces = list(range(1, n - 1))  # Skip OBJ and IMA
    
    for surf in surfaces:
        try:
            current_glass = lde.GetSurfaceAt(surf).Material
        except Exception:
            continue
        
        alternatives = find_alternative_glasses(current_glass)
        if not alternatives:
            results.append({
                "surface": surf,
                "original": current_glass,
                "optimized": current_glass,
                "status": "no_real_alternatives_found",
            })
            continue
        best_merit = float('inf')
        best_glass = current_glass
        
        for alt in alternatives[:3]:
            if substitute_glass(system, surf, alt["glass"]):
                result = run_glass_hammer(system, timeout_seconds=5)
                if result.get("status") == "complete" and result["final_merit"] < best_merit:
                    best_merit = result["final_merit"]
                    best_glass = alt["glass"]
                # Revert if not better
                if best_glass != alt["glass"]:
                    substitute_glass(system, surf, current_glass)
        
        substitute_glass(system, surf, best_glass)
        results.append({"surface": surf, "original": current_glass, "optimized": best_glass})
    
    return {"surfaces_optimized": len(results), "changes": results}
