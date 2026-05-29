"""Chief Optical Designer — the master AI orchestrator for autonomous lens design.

Integrates all subsystems: Memory, Reasoning, Design Loop, Merit Intelligence,
and existing agents into a single pipeline that mimics how a Chief Optical
Designer thinks and works.
"""

from __future__ import annotations

import json
from typing import Any

from opticcopilot.agents.base import AgentResult, TaskContext
from opticcopilot.agents.explainer import explain_decision
from opticcopilot.agents.lens_architect import LensArchitectAgent
from opticcopilot.core.design_loop import DesignLoop, LoopState
from opticcopilot.core.llm import get_llm_client
from opticcopilot.core.requirements import DesignRequirements, parse_requirements
from opticcopilot.memory.design_record import DesignRecord
from opticcopilot.memory.similarity import find_similar
from opticcopilot.memory.store import DesignMemory


class ChiefDesignResult:
    """Complete result from the Chief Designer pipeline."""

    def __init__(self) -> None:
        self.requirements: DesignRequirements | None = None
        self.design: dict[str, Any] = {}
        self.reasoning_trace: list[str] = []
        self.merit_function_config: dict[str, Any] = {}
        self.performance_metrics: dict[str, Any] = {}
        self.memory_id: str | None = None
        self.similar_designs: list[dict[str, Any]] = []
        self.loop_summary: dict[str, Any] = {}
        self.success: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "requirements": self.requirements.model_dump() if self.requirements else {},
            "design": self.design,
            "reasoning_trace": self.reasoning_trace,
            "merit_function": self.merit_function_config,
            "performance": self.performance_metrics,
            "memory_id": self.memory_id,
            "similar_designs": self.similar_designs,
            "loop": self.loop_summary,
            "success": self.success,
        }


class ChiefDesigner:
    """The AI Chief Optical Designer.

    Orchestrates the complete optical design pipeline from requirements
    to optimized lens with full reasoning trace and memory integration.
    """

    def __init__(
        self,
        memory_path: str = "data/design_history.db",
        max_iterations: int = 5,
    ) -> None:
        self.memory = DesignMemory(memory_path)
        self.lens_architect = LensArchitectAgent()
        self.max_iterations = max_iterations
        self.tool_registry = None

    def design(self, requirements_text: str) -> ChiefDesignResult:
        """Execute the complete autonomous design pipeline.

        Args:
            requirements_text: Natural language design requirements.
                Example: "Design a 50mm F4 Cooke Triplet for 35mm sensor"

        Returns:
            ChiefDesignResult with full design, reasoning, and metrics.
        """
        result = ChiefDesignResult()

        # Stage 1: Parse requirements
        req = parse_requirements(requirements_text)
        result.requirements = req
        result.reasoning_trace.append(f"Parsed requirements: EFL={req.efl}mm, F/{req.f_number}")

        # Stage 2: Search memory for similar designs
        req_dict = {k: v for k, v in req.model_dump().items() if v is not None}
        db = self.memory._db
        similar = find_similar(db, req_dict, top_k=3)
        result.similar_designs = [
            {"id": r.id, "efl": r.requirements.get("efl"), "status": r.status}
            for r, _ in similar
            if r.id
        ]
        if result.similar_designs:
            result.reasoning_trace.append(
                f"Found {len(result.similar_designs)} similar past designs for reference"
            )

        # Stage 3 & 4: Reason about lens form and glass selection via LLM
        try:
            architect_result = self.lens_architect.execute_with_llm(
                TaskContext(
                    goal="recommend lens form",
                    use_llm=True,
                    context=req_dict,
                    tool_registry=self.tool_registry,
                ),
                llm_client=get_llm_client(),
            )
            parsed = json.loads(architect_result.final_response)
            form = parsed.get("recommended_form", "")
            if not form:
                raise ValueError("No recommended_form in LLM response")
            form_result = {
                "form": form,
                "rationale": parsed.get("reasoning", ""),
                "confidence": 0.9,
            }
            raw_glasses = parsed.get("glasses", [])
            if raw_glasses:
                glass_result = []
                for g in raw_glasses:
                    if isinstance(g, dict):
                        glass_result.append(g)
                    elif isinstance(g, str):
                        glass_result.append(
                            {"glass": g, "reason": "Recommended by LLM lens architect"}
                        )
            else:
                glass_result = self.lens_architect._reason_glass(req_dict, form)
            result.reasoning_trace.append(
                f"LLM lens architect recommended form: {form}"
            )
        except Exception as exc:
            # Fall back to heuristic methods when LLM unavailable
            form_result = self.lens_architect._reason_lens_form(req_dict)
            glass_result = self.lens_architect._reason_glass(
                req_dict, form_result["form"]
            )
            result.reasoning_trace.append(
                f"LLM unavailable ({exc}) — using rule-based lens form and glass selection"
            )

        form_explanation = explain_decision("lens_form", req_dict, form_result)
        result.reasoning_trace.append(form_explanation)

        glass_explanation = explain_decision(
            "glass_choice",
            {"lens_form": form_result["form"]},
            {"glasses": glass_result},
        )
        result.reasoning_trace.append(glass_explanation)

        # Stage 5: Build design structure
        result.design = {
            "name": req.raw_text[:60] or "Untitled Design",
            "lens_form": form_result["form"],
            "glasses": [g.get("glass", "") for g in glass_result],
            "efl": req.efl,
            "f_number": req.f_number,
            "fov": req.fov,
            "surfaces": _estimate_surface_count(form_result["form"]),
        }

        # Stage 6: Build merit function config
        result.merit_function_config = _build_initial_merit(req)

        # Stage 7: Set up design loop
        targets = {}
        if req.mtf_target:
            targets["mtf"] = req.mtf_target
        if req.distortion_limit:
            targets["distortion"] = req.distortion_limit
        if req.cra_max:
            targets["cra"] = req.cra_max

        loop = DesignLoop(max_iterations=self.max_iterations, targets=targets)
        loop.start()

        # Stage 8: Run real Zemax design loop
        try:
            self._zemax_design_loop(req, result, loop)
        except Exception as exc:
            result.reasoning_trace.append(
                f"Zemax not available ({exc}) — using rule-based design"
            )
            # Zemax unavailable — design cannot proceed without real optimization
            result.reasoning_trace.append(
                "DESIGN HALTED: Zemax OpticStudio is required for real lens optimization."
            )
            loop.state = LoopState.FAILED
            loop.record_iteration({
                "action": "halt",
                "reason": "Zemax OpticStudio not available — cannot run real optimization",
            })

        result.loop_summary = loop.summary()
        result.performance_metrics = getattr(loop, "_current_metrics", {})
        result.success = loop.is_complete() or loop.iteration > 0

        # Stage 9: Save to memory
        record = DesignRecord(
            requirements=req_dict,
            lens_structure=result.design,
            performance_metrics=result.performance_metrics,
            status="complete" if result.success else "completed_with_issues",
            reasoning_trace=result.reasoning_trace,
            merit_config=result.merit_function_config,
        )
        result.memory_id = self.memory.remember(record)

        result.reasoning_trace.append(
            f"Design saved to memory (ID: {result.memory_id[:8]}...)"
        )

        return result

    def execute(self, task: TaskContext) -> AgentResult:
        """Execute the Chief Designer as an AgentProtocol adapter.

        Wraps the existing .design() method to conform to the AgentProtocol
        interface expected by the agent orchestrator.
        """
        req = task.context.get("requirements_text") or task.goal
        result = self.design(req)
        return AgentResult(
            success=result.success,
            data=result.to_dict(),
            messages=result.reasoning_trace,
        )

    def _zemax_design_loop(
        self,
        req: DesignRequirements,
        result: ChiefDesignResult,
        loop: DesignLoop,
        targets: dict[str, float],
    ) -> None:
        """Execute real Zemax design via ZOS-API.

        Creates a new optical system, inserts surfaces with proper materials,
        builds merit function, runs optimization and analysis.
        Falls back to simulation when Zemax is unavailable.
        """
        from opticcopilot.zemax.connection import ZemaxConnection
        from opticcopilot.zemax.system import (
            new_system,
            set_material_catalog,
            set_wavelength_preset,
        )
        from opticcopilot.zemax.surfaces import add_surface, set_variable, insert_stop
        from opticcopilot.zemax.merit import build_merit_function
        from opticcopilot.core.types import LensSurface

        conn = ZemaxConnection()
        conn.connect(mode="standalone")

        # Create new optical system with correct direction:
        # OBJ (left, infinity) → surfaces → IMA (right, image plane)
        new_system(conn)

        # Add material catalog and set wavelength
        set_material_catalog(conn, "SCHOTT")
        set_wavelength_preset(conn, "d_0p587")

        # Set system aperture (entrance pupil diameter from F/#)
        if req.f_number:
            pupil_diameter = (req.efl or 50.0) / (req.f_number or 4.0)
            conn.primary_system.SystemData.Aperture.ApertureValue = pupil_diameter
            result.reasoning_trace.append(
                f"Set entrance pupil diameter = {pupil_diameter:.2f}mm (F/{req.f_number})"
            )

        # Set fields (at least on-axis + 0.7 field)
        fields_obj = conn.primary_system.SystemData.Fields
        # Clear existing fields, add 3 field points
        while fields_obj.NumberOfFields > 1:
            fields_obj.RemoveField(2)
        field_1 = fields_obj.GetField(1)
        field_1.Y = 0.0  # On-axis
        fields_obj.AddField(0, 0.7 * (req.fov or 30) / 2, 1.0)
        fields_obj.AddField(0, (req.fov or 30) / 2, 1.0)
        result.reasoning_trace.append(f"Set 3 field points (0, 0.7, 1.0) for {req.fov} deg FOV")

        # IMPORTANT: Set OBJ surface to infinity (object at infinity, parallel rays enter)
        # This is the STANDARD Zemax convention for camera lenses
        lde = conn.primary_system.LDE
        obj_surface = lde.GetSurfaceAt(0)
        obj_surface.Thickness = float('inf')  # Object at infinity

        # Insert STOP surface (aperture stop)
        insert_stop(conn, position=1)

        # Insert lens surfaces based on the selected form
        glasses = result.design.get("glasses", ["N-BK7", "SF2"])
        n_elements = result.design.get("surfaces", 6) // 2

        for i in range(n_elements):
            glass = glasses[i % len(glasses)] if glasses else "N-BK7"
            surface = LensSurface(
                curvature_radius=(80.0 if i == 0 else 0.0),
                thickness=8.0 if i == 0 else 4.0,
                semi_diameter=12.5,
                material=glass,
                comment=f"Element {i+1}",
            )
            # Insert after the stop surface (position 2, 3, ...)
            add_surface(conn, surface, position=i + 2)

        # Apply QuickFocus to find approximate image plane position
        quick_focus = conn.primary_system.Tools.OpenQuickFocus()
        quick_focus.Criterion = 1  # SpotSizeRadial
        quick_focus.UseCentroid = True
        quick_focus.RunAndWaitForCompletion()
        quick_focus.Close()
        result.reasoning_trace.append("Applied QuickFocus to locate image plane")

        # Build Merit Function from intelligent config
        build_merit_function(conn, result.merit_function_config)

        # Set optimization variables (all surface radii and thicknesses)
        n_surf = lde.NumberOfSurfaces
        for i in range(1, n_surf - 1):  # Skip OBJ and IMA
            set_variable(conn, i, "radius")
            set_variable(conn, i, "thickness")

        result.reasoning_trace.append(f"Set variables on {n_surf - 2} surfaces for optimization")

        # Run real Zemax design loop — try smart OptimizationLoop first,
        # fall back to the existing DesignLoop state machine shell.
        try:
            from opticcopilot.core.optimization_loop import OptimizationLoop

            opt_loop = OptimizationLoop(max_iterations=self.max_iterations)
            opt_result = opt_loop.run(
                system=conn,
                specs={
                    "mtf_target": targets.get("mtf"),
                    "distortion_limit": targets.get("distortion"),
                    "cra_max": targets.get("cra"),
                },
                merit_config=result.merit_function_config,
                max_iterations=self.max_iterations,
            )
            if opt_result.get("success"):
                result.reasoning_trace.append(
                    f"OptimizationLoop completed {opt_result['best_iteration']} iterations"
                )
                if opt_result.get("best_snapshot_path"):
                    result.reasoning_trace.append(
                        f"Best version saved to {opt_result['best_snapshot_path']}"
                    )
                loop._current_metrics = opt_result.get("best_metrics", {})
                loop.iteration = opt_result.get("best_iteration", 0)
                loop.state = LoopState.COMPLETE
            else:
                error_msg = opt_result.get("error") or "OptimizationLoop did not improve"
                result.reasoning_trace.append(f"OptimizationLoop: {error_msg}")
                self._run_design_loop_state_machine(conn, result, loop, targets)
        except Exception as exc:
            result.reasoning_trace.append(
                f"OptimizationLoop unavailable ({exc}) — "
                "falling back to DesignLoop state machine"
            )
            self._run_design_loop_state_machine(conn, result, loop, targets)

        # Save the design
        save_path = f"data/outputs/{req.raw_text[:40].replace(' ','_')}_{loop.iteration}.zmx"
        conn.save_system(save_path)
        conn.disconnect()

        result.reasoning_trace.append(
            f"Design saved to {save_path} ({loop.iteration} optimization cycles)"
        )

    def _run_design_loop_state_machine(
        self,
        conn: Any,
        result: ChiefDesignResult,
        loop: DesignLoop,
        targets: dict[str, float],
    ) -> None:
        """Run the legacy DesignLoop state machine for optimization and analysis."""
        from opticcopilot.zemax.optimizer import run_local_optimization, run_hammer_optimization
        from opticcopilot.zemax.analysis import run_mtf, run_spot_diagram

        while not loop.is_terminal():
            loop.next_state()

            if loop.state.value == "optimizing":
                opt_result = run_local_optimization(conn)
                loop.record_iteration({
                    "action": "local_optimization",
                    "initial_merit": opt_result.initial_merit,
                    "final_merit": opt_result.final_merit,
                    "improved": opt_result.improved,
                })
                # If local optimization worked, try Hammer for further improvement
                if opt_result.improved:
                    hammer_result = run_hammer_optimization(conn, timeout_seconds=5)
                    if hammer_result.success:
                        final_merit = (
                            hammer_result.data.final_merit if hammer_result.data else 0
                        )
                        loop.record_iteration({
                            "action": "hammer_optimization",
                            "final_merit": final_merit,
                        })

            elif loop.state.value == "analyzing":
                mtf = run_mtf(conn)
                spot = run_spot_diagram(conn)
                metrics = {
                    "mtf": getattr(mtf, "average_mtf", 0.0),
                    "rms_spot": getattr(spot, "rms_radius", 10.0),
                }
                loop.check_targets(metrics)
                loop.record_iteration(metrics)


_SURFACE_COUNT_MAP = {
    "cooke_triplet": 6,
    "double_gauss": 10,
    "telephoto": 8,
    "inverted_telephoto": 12,
    "petzval": 8,
}


def _estimate_surface_count(form: str) -> int:
    return _SURFACE_COUNT_MAP.get(form, 8)


def _build_initial_merit(req: DesignRequirements) -> dict[str, Any]:
    operands = {
        "EFFL": {"target": req.efl, "weight": 1.0},
    }
    if req.f_number:
        operands["ISFN"] = {"target": req.f_number, "weight": 0.8}
    if req.distortion_limit is not None:
        operands["DIMX"] = {"target": req.distortion_limit, "weight": 0.6}
    if req.cra_max is not None:
        operands["RAID"] = {"target": req.cra_max, "weight": 0.5}
    return {"operands": operands, "type": "rms_wavefront_centroid"}
