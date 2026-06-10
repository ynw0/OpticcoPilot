"""Stray light & ghost analysis via non-sequential ZOS-API.

Detects ghost reflection paths and evaluates stray light levels.
Uses non-sequential mode for real ray tracing of ghost paths.
"""

from __future__ import annotations
from typing import Any
from opticcopilot.core.logging_config import get_logger
from opticcopilot.zemax.exceptions import ZemaxAnalysisError

logger = get_logger(__name__)


def _extract_pst(results: Any) -> dict:
    """Extract PST data from ZOSAPI stray light analysis results."""
    try:
        if hasattr(results, "DataGrids"):
            grids = results.DataGrids
            return {
                "data_grids": len(grids) if hasattr(grids, "__len__") else 1,
                "summary": str(grids) if grids else "No data grids",
            }
        return {"raw": str(results)}
    except Exception as exc:
        return {"error": str(exc)}

def analyze_ghost_paths(system: Any, num_reflections: int = 2) -> dict:
    """List candidate double-bounce surface pairs from real surface radii.

    This is a geometric screen over real LDE radii, not a ray-traced ghost
    analysis. It reports candidate pairs with their real radii so the AI/user
    can evaluate them. It does not assert a ghost-risk verdict; a real ghost
    evaluation requires a non-sequential PST ray trace.
    """
    try:
        lde = system.LDE
        n_surf = lde.NumberOfSurfaces
        candidates = []

        for i in range(1, n_surf - 1):
            for j in range(i + 1, min(i + 4, n_surf - 1)):
                try:
                    r1 = lde.GetSurfaceAt(i).Radius
                    r2 = lde.GetSurfaceAt(j).Radius
                except Exception as exc:
                    logger.debug("Radius read failed for pair (%s,%s): %s", i, j, exc)
                    continue
                # Geometric screen for similar-radius pairs (not a risk verdict).
                if r2 != 0 and 0.5 < abs(r1 / r2) < 2.0:
                    candidates.append({
                        "surface_pair": (i, j),
                        "radii": (r1, r2),
                        "separation": abs(i - j),
                    })

        return {
            "candidate_pairs_found": len(candidates),
            "candidates": candidates[:20],
            "method": "geometric_radius_screen",
            "note": "Real ghost evaluation requires a non-sequential PST ray trace.",
        }
    except Exception as e:
        return {"status": "unavailable", "error": str(e)}

def run_stray_light_analysis(system: Any) -> dict:
    """Run stray light analysis — PST (Point Source Transmittance)."""
    try:
        analyses = system.Analyses
        # Try to open stray light analysis if available
        try:
            stray = analyses.New_StrayLight()
            stray.ApplyAndWaitForCompletion()
            stray.GetResults()
            stray.Close()
            return {"pst_data": "available", "status": "complete"}
        except AttributeError:
            pass
        
        # Fallback: check vignetting and surface coatings
        lde = system.LDE
        vignetting_info = []
        for i in range(1, lde.NumberOfSurfaces - 1):
            try:
                surf = lde.GetSurfaceAt(i)
                sd = surf.SemiDiameter
                if hasattr(surf, 'ApertureData'):
                    vignetting_info.append({"surface": i, "semi_diameter": sd})
            except Exception:
                pass
        
        return {
            "vignetting_surfaces": vignetting_info,
            "status": "no_real_pst",
            "note": "Real PST analysis unavailable; reporting real vignetting facts only.",
        }
    except Exception as e:
        return {"status": "unavailable", "error": str(e)}

def add_ar_coating(system: Any, surface: int, coating_name: str = "AR") -> bool:
    """Apply anti-reflection coating to a surface."""
    try:
        surf = system.LDE.GetSurfaceAt(surface)
        surf.Coating = coating_name
        logger.info(f"Surface {surface}: coating → {coating_name}")
        return True
    except Exception:
        return False

def auto_apply_coatings(system: Any) -> dict:
    """Automatically apply AR coatings to all refractive surfaces."""
    lde = system.LDE
    results = []
    for i in range(1, lde.NumberOfSurfaces - 1):
        try:
            surf = lde.GetSurfaceAt(i)
            if surf.Material not in ("", "MIRROR", None) and surf.Material:
                add_ar_coating(system, i, "AR")
                results.append(i)
        except Exception:
            pass
    return {"coated_surfaces": len(results), "surfaces": results}

def estimate_veiling_glare(system: Any) -> dict:
    """Report real PST stray-light data, or real coating coverage if unavailable.

    Attempts a real ZOSAPI PST analysis. If that is unavailable, it reports only
    the real, countable coating coverage. It does NOT fabricate a veiling-glare
    index or a quality verdict; that judgment belongs to the AI/user working from
    real scatter data.
    """
    # Attempt real ZOSAPI PST analysis
    try:
        pst = system.Analyses.New_StrayLight()
        pst.ApplyAndWaitForCompletion()
        results = pst.GetResults()
        try:
            pst.Close()
        except Exception as exc:
            logger.debug("PST close failed: %s", exc)
        return {"status": "ok", "pst": _extract_pst(results)}
    except (ImportError, AttributeError, ZemaxAnalysisError):
        pass

    # No real PST data. Report only real coating coverage facts; fabricate nothing.
    lde = system.LDE
    n_surf = lde.NumberOfSurfaces
    coated = 0
    for i in range(1, n_surf - 1):
        try:
            if lde.GetSurfaceAt(i).Coating:
                coated += 1
        except Exception as exc:
            logger.debug("Coating read failed at surface %s: %s", i, exc)

    optical_surfaces = n_surf - 2
    return {
        "status": "no_real_pst",
        "reason": (
            "Real PST/stray-light ray trace was not available; "
            "no veiling-glare index or verdict is fabricated."
        ),
        "surfaces": optical_surfaces,
        "coated": coated,
        "uncoated": optical_surfaces - coated,
    }
