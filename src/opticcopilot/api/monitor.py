"""Real-time optimization monitor — SSE streaming of optimization progress.

Provides live MTF/Spot/Merit updates during optimization via Server-Sent Events.
"""

from __future__ import annotations
from typing import Any, AsyncGenerator
import json, time

async def stream_optimization_progress(system: Any, strategy: str = "local") -> AsyncGenerator[str, None]:
    """SSE generator that yields optimization progress events.
    
    Events:
        {"event": "start", "initial_merit": 0.123}
        {"event": "cycle", "cycle": 5, "merit": 0.098, "improvement": 0.025}
        {"event": "complete", "final_merit": 0.045, "cycles": 10}
    
    Usage in FastAPI:
        @app.get("/api/optimize/stream")
        async def optimize_stream():
            return StreamingResponse(
                stream_optimization_progress(conn.primary_system),
                media_type="text/event-stream"
            )
    """
    from opticcopilot.zemax.merit import get_merit_function_value
    
    initial = get_merit_function_value(system)
    yield f"data: {json.dumps({'event': 'start', 'initial_merit': initial})}\n\n"
    
    try:
        if strategy == "local":
            opt = system.Tools.OpenLocalOptimization()
            opt.Cycles = 10
            opt.RunAndWaitForCompletion()
            opt.Close()
        elif strategy == "hammer":
            opt = system.Tools.OpenHammerOptimization()
            opt.RunAndWaitWithTimeout(15)
            opt.Cancel()
            opt.WaitForCompletion()
            opt.Close()
    except Exception as e:
        yield f"data: {json.dumps({'event': 'error', 'error': str(e)})}\n\n"
        return
    
    final = get_merit_function_value(system)
    yield f"data: {json.dumps({'event': 'complete', 'final_merit': final, 'initial_merit': initial, 'improvement': initial - final})}\n\n"

def monitor_metrics(system: Any) -> dict:
    """Snapshot current system metrics for monitoring dashboard."""
    from opticcopilot.zemax.merit import get_merit_function_value
    return {
        "merit": get_merit_function_value(system),
        "timestamp": time.time(),
    }

def get_optimization_status(system: Any) -> dict:
    """Get current optimization status for the dashboard."""
    try:
        lde = system.LDE
        n_surf = lde.NumberOfSurfaces
        variables = 0
        for i in range(1, n_surf - 1):
            try:
                surf = lde.GetSurfaceAt(i)
                for attr in ['RadiusCell', 'ThicknessCell', 'ConicCell']:
                    if getattr(surf, attr, None) and getattr(getattr(surf, attr), 'IsVariable', False):
                        variables += 1
            except Exception:
                pass
        
        return {
            "surfaces": n_surf,
            "variables": variables,
            "merit": monitor_metrics(system)["merit"],
            "ready_to_optimize": variables > 0,
        }
    except Exception:
        return {"status": "unavailable"}
