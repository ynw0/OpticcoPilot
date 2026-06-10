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
    """List candidate glasses near the target's nd/Vd from the real glass database.

    Reads data/learned/glass_database/glass_database.json (built from the real
    Zemax Glasscat). Returns raw nd/Vd values and deltas only — which candidate
    is "better" is the AI/user's judgment, not encoded here. Returns [] when the
    database or the target glass is unavailable; never fabricates candidates.
    """
    import json
    import os
    db_path = os.path.join(os.path.dirname(__file__), '../../data/learned/glass_database/glass_database.json')
    db_path = os.path.abspath(db_path)

    if not os.path.exists(db_path):
        logger.warning(f"Glass database not found: {db_path}; no candidates returned")
        return []
    try:
        with open(db_path) as f:
            all_glasses = json.load(f)
    except Exception as e:
        logger.warning(f"Glass database unreadable: {e}")
        return []

    target = next(
        (g for g in all_glasses if g.get('name', '').upper() == glass_name.upper()), None
    )
    if not target or target.get('nd') is None or target.get('vd') is None:
        return []
    nd, vd = target['nd'], target['vd']

    # 粗筛窗口只是检索机制；候选按 nd 接近程度排列，原始数据交给 AI 判断
    candidates = []
    for g in all_glasses:
        if g.get('name', '').upper() == glass_name.upper():
            continue
        if g.get('nd') is None or g.get('vd') is None:
            continue
        nd_diff = abs(g['nd'] - nd)
        vd_diff = abs(g['vd'] - vd)
        if nd_diff < 0.1 and vd_diff < 15:
            candidates.append({
                'glass': g['name'],
                'nd': g['nd'],
                'vd': g['vd'],
                'nd_diff': round(nd_diff, 4),
                'vd_diff': round(vd_diff, 2),
                'catalog': g.get('catalog', ''),
            })
    candidates.sort(key=lambda x: x['nd_diff'])
    return candidates[:10]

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
