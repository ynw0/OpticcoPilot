"""ReviewAgent for OpticCopilot.

LLM reviews lens design against requirements. Checks key optical metrics
(MTF, spot, distortion, CRA) against specifications and produces a
structured pass/fail assessment.

Does NOT re-run analyses or modify the design.
"""

from __future__ import annotations

import json
from typing import Any

from opticcopilot.agents.base import AgentResult, LLMExecutionResult, TaskContext

_REVIEW_SYSTEM_PROMPT = (
    "You are an expert optical design reviewer. Your task is to review a lens "
    "design against its requirements by comparing analysis results to target "
    "specifications.\n\n"
    "Review the following four key optical metrics:\n"
    "1. MTF (Modulation Transfer Function): Pass if values meet or exceed the target.\n"
    "2. Spot Size (RMS radius): Pass if RMS spot radius is within the target limit.\n"
    "3. Distortion: Pass if distortion percentage is within the target limit.\n"
    "4. CRA (Chief Ray Angle): Pass if CRA is within the target limit.\n\n"
    "Rules:\n"
    "1. Only review metrics that are present in the analysis results. Do not fabricate data.\n"
    "2. For each requirement, return PASS or FAIL with the actual metric value.\n"
    "3. For FAILED requirements, include the specific metric value and the target threshold.\n"
    "4. Provide an overall assessment: PASS only if ALL reviewed requirements pass.\n"
    "5. Do not suggest design changes or re-run analyses.\n"
    "6. Respond with a JSON object containing:\n"
    '   - "reviews": list of dicts with "metric", "status" ("PASS"|"FAIL"), "value", "target"\n'
    '   - "overall": "PASS" or "FAIL"\n'
    '   - "summary": brief human-readable summary\n'
    '   - "thought_process": your reasoning'
)


class ReviewAgent:
    """Agent that reviews lens design against requirements."""

    def execute(self, task: TaskContext) -> AgentResult:
        """Review design against specs.

        Routes to ``execute_with_llm()`` when ``task.use_llm`` is True.
        When LLM execution is disabled, review halts instead of producing a
        rule-based substitute.

        Args:
            task: TaskContext with analysis_results and specs in context.

        Returns:
            AgentResult with pass/fail per requirement and overall assessment.
        """
        if not task.use_llm:
            return AgentResult(
                success=False,
                data={
                    "execution_mode": "degraded_llm_required",
                    "warnings": [
                        "AI design review requires LLM execution. "
                        "No rule-based review fallback was produced."
                    ],
                },
                errors=["ReviewAgent requires LLM execution for AI design review."],
                messages=["Design review halted: LLM is required."],
            )

        if task.use_llm:
            from opticcopilot.core.llm import get_llm_client
            llm_result = self.execute_with_llm(task, get_llm_client())
            if llm_result.warnings or llm_result.execution_mode != "llm":
                return AgentResult(
                    success=False,
                    data={
                        "execution_mode": llm_result.execution_mode,
                        "warnings": llm_result.warnings,
                    },
                    errors=llm_result.warnings or [llm_result.final_response],
                    messages=["Design review halted: degraded AI execution."],
                )
            return self._llm_result_to_agent_result(llm_result)

        analysis_results = task.context.get("analysis_results", {})
        specs = task.context.get("specs", {})

        reviews: list[dict] = []

        self._review_mtf_fallback(analysis_results, specs, reviews)
        self._review_spot_fallback(analysis_results, specs, reviews)
        self._review_distortion_fallback(analysis_results, specs, reviews)
        self._review_cra_fallback(analysis_results, specs, reviews)

        overall = "PASS" if all(r["status"] == "PASS" for r in reviews) else "FAIL"
        summary = self._generate_summary(reviews, overall)

        return AgentResult(
            success=True,
            data={
                "reviews": reviews,
                "overall": overall,
                "summary": summary,
            },
            errors=[],
            messages=[f"Design review: {overall} — {summary}"],
        )

    def execute_with_llm(
        self, task: TaskContext, llm_client: Any
    ) -> LLMExecutionResult:
        """Execute review with LLM interpretation.

        Halts with an explicit degraded result when task.use_llm is False.

        Args:
            task: TaskContext with analysis_results and specs in context.
            llm_client: Client for LLM calls.

        Returns:
            LLMExecutionResult with structured review.
        """
        if not task.use_llm:
            return LLMExecutionResult(
                thought_process="LLM disabled; no AI review produced.",
                tool_calls=[],
                final_response=(
                    "Design review halted: LLM execution is required. "
                    "No rule-based review fallback was produced."
                ),
                tokens_used=0,
                cost=0.0,
                execution_mode="degraded_llm_required",
                warnings=[
                    "ERROR: ReviewAgent use_llm=False; rule-based review fallback is disabled."
                ],
            )

        if not task.use_llm:
            agent_result = self.execute(task)
            return self._agent_result_to_llm_result(agent_result)

        analysis_results = task.context.get("analysis_results", {})
        specs = task.context.get("specs", {})

        messages = self._build_llm_messages(analysis_results, specs, task.llm_context)
        response = llm_client.complete(messages=messages)

        return self._parse_llm_response(response)

    def _build_llm_messages(
        self,
        analysis_results: dict,
        specs: dict,
        llm_context: dict,
    ) -> list[dict]:
        """Construct messages for the LLM."""
        system_prompt = llm_context.get("system_prompt", _REVIEW_SYSTEM_PROMPT)

        user_content = (
            "Review the following lens design against its specifications.\n\n"
            f"Analysis Results:\n{json.dumps(analysis_results, indent=2)}\n\n"
            f"Specifications:\n{json.dumps(specs, indent=2)}\n\n"
            "Return a JSON object with 'reviews', 'overall', 'summary', and 'thought_process'."
        )

        return [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_content},
        ]

    def _parse_llm_response(self, response: dict) -> LLMExecutionResult:
        """Parse LLM client response into LLMExecutionResult."""
        content = response.get("content", "")
        tokens = response.get("tokens", 0)
        cost = response.get("cost", 0.0)

        thought_process = ""
        final_response = content

        try:
            parsed = self._extract_json(content)
            if isinstance(parsed, dict):
                thought_process = parsed.get("thought_process", "")
                reviews = parsed.get("reviews", [])
                overall = parsed.get("overall", "")
                summary = parsed.get("summary", "")
                if reviews or overall:
                    final_response = json.dumps(
                        {
                            "reviews": reviews,
                            "overall": overall,
                            "summary": summary,
                        },
                        indent=2,
                    )
        except (json.JSONDecodeError, ValueError):
            pass

        return LLMExecutionResult(
            thought_process=thought_process,
            tool_calls=[],
            final_response=final_response,
            tokens_used=tokens or 0,
            cost=cost or 0.0,
        )

    def _agent_result_to_llm_result(
        self, agent_result: AgentResult
    ) -> LLMExecutionResult:
        """Convert rule-based AgentResult to LLMExecutionResult for fallback."""
        reviews = agent_result.data.get("reviews", [])
        overall = agent_result.data.get("overall", "")
        summary = agent_result.data.get("summary", "")

        final_response = json.dumps(
            {
                "reviews": reviews,
                "overall": overall,
                "summary": summary,
            },
            indent=2,
        )

        return LLMExecutionResult(
            thought_process="Rule-based fallback: LLM disabled.",
            tool_calls=[],
            final_response=final_response,
            tokens_used=0,
            cost=0.0,
        )

    def _llm_result_to_agent_result(
        self, llm_result: LLMExecutionResult
    ) -> AgentResult:
        """Convert LLMExecutionResult to AgentResult."""
        try:
            data = json.loads(llm_result.final_response)
        except (json.JSONDecodeError, TypeError):
            data = {"raw_response": llm_result.final_response}

        reviews = data.get("reviews", [])
        overall = data.get("overall", "UNKNOWN")
        summary = data.get("summary", "LLM review completed.")

        return AgentResult(
            success=True,
            data={
                "reviews": reviews,
                "overall": overall,
                "summary": summary,
                "thought_process": llm_result.thought_process,
                "tokens_used": llm_result.tokens_used,
                "cost": llm_result.cost,
            },
            errors=[],
            messages=[f"Design review (LLM): {overall} — {summary}"],
        )

    @staticmethod
    def _extract_json(content: str) -> dict:
        """Extract JSON object from LLM response content."""
        content = content.strip()
        if content.startswith("```"):
            lines = content.splitlines()
            if lines[0].startswith("```"):
                lines = lines[1:]
            if lines and lines[-1].startswith("```"):
                lines = lines[:-1]
            content = "\n".join(lines).strip()
        return json.loads(content)

    def _review_mtf_fallback(
        self,
        results: dict,
        specs: dict,
        reviews: list[dict],
    ) -> None:
        """Review MTF against target threshold (fallback)."""
        mtf = results.get("mtf", {})
        if not mtf:
            return

        target_mtf = specs.get("target_mtf", 0.3)
        mtf_values = mtf.get("mtf_values", {})

        if not mtf_values:
            return

        min_mtf = min(min(v) if isinstance(v, list) else v for v in mtf_values.values())
        status = "PASS" if min_mtf >= target_mtf else "FAIL"

        reviews.append({
            "metric": "MTF",
            "status": status,
            "value": round(min_mtf, 4),
            "target": target_mtf,
        })

    def _review_spot_fallback(
        self,
        results: dict,
        specs: dict,
        reviews: list[dict],
    ) -> None:
        """Review spot size against target threshold (fallback)."""
        spot = results.get("spot", {})
        if not spot:
            return

        target_spot = specs.get("target_spot", 2.0)
        rms_radius = spot.get("rms_radius", {})

        if not rms_radius:
            return

        max_spot = max(v for v in rms_radius.values() if isinstance(v, (int, float)))
        status = "PASS" if max_spot <= target_spot else "FAIL"

        reviews.append({
            "metric": "Spot",
            "status": status,
            "value": round(max_spot, 4),
            "target": target_spot,
        })

    def _review_distortion_fallback(
        self,
        results: dict,
        specs: dict,
        reviews: list[dict],
    ) -> None:
        """Review distortion against target threshold (fallback)."""
        distortion = results.get("distortion")
        if distortion is None:
            return

        target_distortion = specs.get("target_distortion", 5.0)
        status = "PASS" if distortion <= target_distortion else "FAIL"

        reviews.append({
            "metric": "Distortion",
            "status": status,
            "value": round(distortion, 4) if isinstance(distortion, (int, float)) else distortion,
            "target": target_distortion,
        })

    def _review_cra_fallback(
        self,
        results: dict,
        specs: dict,
        reviews: list[dict],
    ) -> None:
        """Review CRA against target threshold (fallback)."""
        cra = results.get("cra")
        if cra is None:
            return

        target_cra = specs.get("target_cra", 30)
        status = "PASS" if cra <= target_cra else "FAIL"

        reviews.append({
            "metric": "CRA",
            "status": status,
            "value": round(cra, 4) if isinstance(cra, (int, float)) else cra,
            "target": target_cra,
        })

    def _generate_summary(self, reviews: list[dict], overall: str) -> str:
        """Generate a text summary of the review."""
        if not reviews:
            return "No metrics available for review."

        passed = sum(1 for r in reviews if r["status"] == "PASS")
        failed = sum(1 for r in reviews if r["status"] == "FAIL")

        parts = [f"{passed}/{len(reviews)} requirements met"]
        if failed:
            parts.append(f"({failed} failed)")

        failed_metrics = [
            f"{r['metric']}: {r['value']} (target: {r['target']})"
            for r in reviews
            if r["status"] == "FAIL"
        ]
        if failed_metrics:
            parts.append("Unmet: " + "; ".join(failed_metrics))

        return ". ".join(parts)
