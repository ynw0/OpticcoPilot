"""Design comparison — compare multiple design versions and select the best."""

from __future__ import annotations
from typing import Any
from dataclasses import dataclass, field

@dataclass
class DesignMetrics:
    name: str = ""
    efl: float = 0
    f_number: float = 0
    fov: float = 0
    mtf_on_axis: float = 0
    mtf_edge: float = 0
    spot_rms: float = 0
    distortion: float = 0
    cra: float = 0
    merit_value: float = 0
    elements: int = 0
    total_length: float = 0
    weight_score: float = 0
    extra: dict = field(default_factory=dict)

def compare_designs(designs: list[DesignMetrics], priorities: dict = None) -> dict:
    """Compare multiple designs and rank by weighted performance.
    
    Args:
        designs: List of design metrics
        priorities: Weight dict for each metric (default: balanced)
            {'mtf':0.3, 'spot':0.2, 'distortion':0.15, 'compact':0.15, 'elements':0.1, 'cra':0.1}
    
    Returns ranked list with scores.
    """
    if priorities is None:
        priorities = {'mtf':0.3, 'spot':0.2, 'distortion':0.15, 'compact':0.15, 'elements':0.1, 'cra':0.1}
    
    if not designs:
        return {"ranked": [], "best": None}
    
    # Normalize each metric (higher = better)
    scores = []
    for d in designs:
        score = 0
        if d.mtf_on_axis:
            score += priorities.get('mtf', 0.3) * d.mtf_on_axis
        if d.mtf_edge:
            score += priorities.get('edge_mtf', 0.0) * d.mtf_edge
        # spot_rms may be a list — use max or first value
        spot_val = d.spot_rms
        if isinstance(spot_val, (list, tuple)) and spot_val:
            spot_val = max(spot_val)
        if spot_val:
            score += priorities.get('spot', 0.2) * (1.0 / max(float(spot_val), 0.001))
        # distortion may be a list or dict — extract max numeric value
        dist_val = d.distortion
        if isinstance(dist_val, dict):
            dist_val = max((float(v) for v in dist_val.values() if isinstance(v, (int, float))), default=0.0)
        elif isinstance(dist_val, (list, tuple)) and dist_val:
            dist_val = max(dist_val)
        if dist_val:
            score += priorities.get('distortion', 0.15) * (1.0 / max(float(dist_val), 0.01))
        if d.total_length:
            score += priorities.get('compact', 0.15) * (1.0 / max(d.total_length, 0.1))
        if d.elements:
            score += priorities.get('elements', 0.1) * (10.0 / max(d.elements, 1))
        # cra may be a list — use max value
        cra_val = d.cra
        if isinstance(cra_val, (list, tuple)) and cra_val:
            cra_val = max(cra_val)
        if cra_val:
            score += priorities.get('cra', 0.1) * (1.0 / max(float(cra_val), 0.1))
        d.weight_score = score
        scores.append((d.name, score, d))
    
    ranked = sorted(scores, key=lambda x: x[1], reverse=True)
    
    return {
        "ranked": [{"name": name, "score": round(score, 4), "key_metrics": {
            "mtf": d.mtf_on_axis,
            "edge_mtf": d.mtf_edge,
            "worst_spot": d.spot_rms,
            "distortion": d.distortion,
        }} for name, score, d in ranked],
        "best": ranked[0][0] if ranked else None,
        "best_design": ranked[0][2] if ranked else None,
    }

def collect_design_metrics(system: Any, name: str = "") -> DesignMetrics:
    """Collect key metrics from an optical system for comparison."""
    m = DesignMetrics(name=name)
    try:
        sdata = system.SystemData
        m.efl = getattr(sdata, 'EFL', 0) or 50
        lde = system.LDE
        m.elements = (lde.NumberOfSurfaces - 2) // 2
        m.total_length = sum(
            getattr(lde.GetSurfaceAt(i), 'Thickness', 0) or 0
            for i in range(lde.NumberOfSurfaces - 1)
        )
    except Exception:
        pass
    return m

def auto_select_best(designs_dir: str, priorities: dict = None) -> dict:
    """Scan a directory of .zmx files, load each via ZOS-API, compare all designs."""
    from pathlib import Path
    from opticcopilot.zemax.connection import ZemaxConnection
    from opticcopilot.zemax.system import get_system_data
    from opticcopilot.zemax.analysis import run_mtf
    
    designs = []
    conn = ZemaxConnection()
    try:
        conn.connect()
        for zfile in sorted(Path(designs_dir).glob("*.zmx"))[:20]:
            try:
                conn.open_system(str(zfile))
                sdata = get_system_data(conn)
                mtf = run_mtf(conn)
                
                d = DesignMetrics(
                    name=zfile.stem,
                    efl=float(sdata.get('aperture', {}).get('value', 0)),
                    mtf_on_axis=getattr(mtf, 'average_mtf', 0),
                    elements=(conn.primary_system.LDE.NumberOfSurfaces - 2) // 2,
                )
                designs.append(d)
            except Exception:
                continue
    finally:
        conn.disconnect()
    
    return compare_designs(designs, priorities)
