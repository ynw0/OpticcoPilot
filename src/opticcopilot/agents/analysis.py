"""AnalysisAgent for OpticCopilot.

Interprets optical analysis results with LLM-powered optical interpretation.
Deterministic checks may be returned as an explicit degraded draft, but they
must not be presented as completed AI analysis.
"""

from __future__ import annotations

import json
from typing import Any

from opticcopilot.agents.base import AgentResult, LLMExecutionResult, TaskContext
from opticcopilot.core.logging_config import get_logger

logger = get_logger(__name__)

_OPTICAL_ANALYSIS_SYSTEM_PROMPT = (
    "You are an expert optical engineer analyzing lens design results. "
    "Interpret the provided optical analysis data and produce a clear, "
    "human-readable explanation with identified issues and specific recommendations.\n\n"
    "Domain knowledge:\n"
    "- MTF (Modulation Transfer Function): A value below 0.30 is generally considered "
    "unacceptable for imaging systems; below 0.15 is critical and indicates "
    "severe aberrations. Low MTF is often caused by spherical aberration, "
    "defocus, coma, or astigmatism. Recommendations: check surface powers, "
    "add aspheric terms, optimize defocus, or balance aberrations.\n"
    "- Spot Size (RMS radius): An RMS spot radius larger than 2.0 μm suggests the spot is "
    "significantly larger than the Airy disk, indicating blur. Causes include field curvature, "
    "chromatic aberration, or misalignment. Recommendations: optimize field curvature, "
    "add correction elements, or adjust element spacing.\n"
    "- Distortion: Distortion exceeding 5% is high and can cause visible "
    "image deformation. Causes include asymmetric stop position or lack of "
    "symmetry in the optical layout. Recommendations: use symmetric stop "
    "placement, add doublet/symmetric groups, or apply aspheric surfaces.\n"
    "- CRA (Chief Ray Angle): A CRA above 30° can cause shading, color separation, or "
    "reduced sensor response at the image edges. Causes include short back focal length or "
    "wide field angles. Recommendations: move the stop toward the object, add a field lens, "
    "or increase back focal length.\n\n"
    "Rules:\n"
    "1. Only comment on metrics that are present in the analysis results. Do not fabricate data.\n"
    "2. For each metric, state whether it is within specification, marginal, or out of spec.\n"
    "3. Provide root-cause hypotheses based on the metric values.\n"
    "4. Give specific, contextual recommendations that an optical engineer can act on.\n"
    "5. If no issues are found, state that clearly.\n"
    "6. Keep the explanation concise but technically accurate."
)


class AnalysisAgent:
    """Agent that interprets optical analysis results."""

    def __init__(self, tool_registry: Any = None) -> None:
        self.tool_registry = tool_registry

    def execute(self, task: TaskContext) -> AgentResult:
        """Analyze results and generate recommendations.

        Routes to LLM-powered interpretation when ``use_llm=True``. When LLM
        execution is disabled, return an explicit degraded result instead of
        silently substituting rule-based optical analysis.

        Args:
            task: TaskContext with analysis_results and optional specs.

        Returns:
            AgentResult with issues and recommendations.
        """
        if task.use_llm:
            from opticcopilot.core.llm import get_llm_client
            llm_result = self.execute_with_llm(task, get_llm_client())
            return self._llm_result_to_agent_result(llm_result)

        analysis_results = task.context.get("analysis_results", {})
        specs = task.context.get("specs", {})

        issues: list[dict] = []
        recommendations: list[str] = []

        self._check_mtf_fallback(analysis_results, specs, issues, recommendations)
        self._check_spot_fallback(analysis_results, specs, issues, recommendations)
        self._check_distortion_fallback(analysis_results, specs, issues, recommendations)
        self._check_cra_fallback(analysis_results, specs, issues, recommendations)

        summary = self._generate_summary(issues, recommendations)

        return AgentResult(
            success=False,
            data={
                "issues": issues,
                "recommendations": recommendations,
                "summary": summary,
                "execution_mode": "degraded_rule_based_requires_confirmation",
                "warnings": [
                    "LLM analysis was not executed. Deterministic checks are a draft "
                    "from provided real analysis data and require user/AI confirmation."
                ],
            },
            errors=[
                "LLM analysis is required for completed AI optical interpretation; "
                "rule-based fallback cannot be treated as success."
            ],
            messages=[f"Analysis halted for confirmation: {len(issues)} draft issues found"],
        )

    def execute_with_llm(
        self, task: TaskContext, llm_client: Any
    ) -> LLMExecutionResult:
        """Execute analysis with LLM interpretation.

        Returns an explicit degraded result when task.use_llm is False.

        Args:
            task: TaskContext with analysis_results in context.
            llm_client: Client for LLM calls.

        Returns:
            LLMExecutionResult with optical interpretation.
        """
        if not task.use_llm:
            agent_result = self.execute(task)
            llm_result = self._agent_result_to_llm_result(agent_result)
            if self.tool_registry and agent_result.data:
                try:
                    explanation_result = self.tool_registry.call(
                        "explain_decision",
                        decision_type="analysis",
                        context={"analysis_results": agent_result.data},
                        result=agent_result.data,
                    )
                    if explanation_result.success:
                        explanation = explanation_result.data.get("explanation", "")
                        if explanation:
                            llm_result.final_response = (
                                f"{llm_result.final_response}\n\n[Explanation]\n{explanation}"
                            )
                except Exception as exc:
                    logger.debug(
                        "analysis_explanation_tool_failed",
                        error=str(exc),
                    )
            return llm_result

        analysis_results = task.context.get("analysis_results", {})
        specs = task.context.get("specs", {})

        messages = self._build_llm_messages(analysis_results, specs, task.llm_context)
        response = llm_client.complete(messages=messages)

        llm_result = self._parse_llm_response(response)

        if self.tool_registry and analysis_results:
            try:
                explanation_result = self.tool_registry.call(
                    "explain_decision",
                    decision_type="analysis",
                    context={"analysis_results": analysis_results, "specs": specs},
                    result=analysis_results,
                )
                if explanation_result.success:
                    explanation = explanation_result.data.get("explanation", "")
                    if explanation:
                        llm_result.final_response = (
                            f"{llm_result.final_response}\n\n[Explanation]\n{explanation}"
                        )
            except Exception as exc:
                logger.debug(
                    "analysis_explanation_tool_failed",
                    error=str(exc),
                )

        return llm_result

    def _build_llm_messages(
        self,
        analysis_results: dict,
        specs: dict,
        llm_context: dict,
    ) -> list[dict]:
        """Construct messages for the LLM."""
        system_prompt = llm_context.get("system_prompt", _OPTICAL_ANALYSIS_SYSTEM_PROMPT)

        user_content = (
            "Analyze the following optical design results and provide an explanation, "
            "identified issues, and recommendations.\n\n"
            f"Analysis Results:\n{json.dumps(analysis_results, indent=2)}\n\n"
            f"Specifications:\n{json.dumps(specs, indent=2)}"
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
        error = response.get("error", "")

        thought_process = ""
        final_response = content

        if error and not final_response:
            final_response = f"LLM call failed: {error}"

        try:
            parsed = self._extract_json(content)
            if isinstance(parsed, dict):
                thought_process = parsed.get("thought_process", "")
                if thought_process:
                    thought_process = thought_process[:500]
        except (json.JSONDecodeError, ValueError) as exc:
            logger.debug(
                "analysis_llm_reasoning_json_parse_failed",
                error=str(exc),
            )

        if not thought_process:
            thought_process = "No LLM reasoning trace was returned."

        return LLMExecutionResult(
            thought_process=thought_process,
            tool_calls=[],
            final_response=final_response,
            tokens_used=tokens or 0,
            cost=cost or 0.0,
        )

    def _extract_json(self, content: str) -> dict:
        """Extract JSON object from LLM response content.

        Strips markdown code fences if present, then parses as JSON.
        """
        content = content.strip()
        if content.startswith("```"):
            lines = content.splitlines()
            if lines[0].startswith("```"):
                lines = lines[1:]
            if lines and lines[-1].startswith("```"):
                lines = lines[:-1]
            content = "\n".join(lines).strip()
        return json.loads(content)

    def _agent_result_to_llm_result(
        self, agent_result: AgentResult
    ) -> LLMExecutionResult:
        """Convert rule-based AgentResult to LLMExecutionResult for fallback."""
        summary = agent_result.data.get("summary", "")
        issues = agent_result.data.get("issues", [])
        recommendations = agent_result.data.get("recommendations", [])

        parts = [summary]
        if issues:
            parts.append("\n\nIssues identified:")
            for issue in issues:
                sev = issue.get("severity", "warning").upper()
                parts.append(f"- [{sev}] {issue.get('detail', '')}")
        if recommendations:
            parts.append("\n\nRecommendations:")
            for rec in recommendations:
                parts.append(f"- {rec}")

        final_response = "\n".join(parts)

        return LLMExecutionResult(
            thought_process="Degraded draft only: LLM analysis disabled.",
            tool_calls=[],
            final_response=final_response,
            tokens_used=0,
            cost=0.0,
        )

    def _llm_result_to_agent_result(
        self, llm_result: LLMExecutionResult
    ) -> AgentResult:
        """Convert LLMExecutionResult to AgentResult for unified return."""
        issues: list[dict] = []
        recommendations: list[str] = []
        summary = ""

        # Try to extract structured data from final_response JSON
        try:
            parsed = self._extract_json(llm_result.final_response)
            if isinstance(parsed, dict):
                issues = parsed.get("issues", [])
                recommendations = parsed.get("recommendations", [])
                summary = parsed.get("summary", "")
        except (json.JSONDecodeError, ValueError) as exc:
            logger.debug(
                "analysis_llm_summary_json_parse_failed",
                error=str(exc),
            )

        if not summary:
            summary = llm_result.final_response or "LLM analysis completed."

        success = not (
            llm_result.final_response.startswith("LLM call failed:")
            or "degraded_rule_based_requires_confirmation" in llm_result.final_response
        )

        data = {
            "issues": issues,
            "recommendations": recommendations,
            "summary": summary,
            "thought_process": llm_result.thought_process,
            "tokens_used": llm_result.tokens_used,
            "cost": llm_result.cost,
        }

        return AgentResult(
            success=success,
            data=data,
            errors=[] if success else [summary],
            messages=[
                (
                    f"LLM analysis complete. Tokens: {llm_result.tokens_used}"
                    if success
                    else "LLM analysis did not complete; confirmation required."
                )
            ],
        )

    def _check_mtf_fallback(
        self,
        results: dict,
        specs: dict,
        issues: list[dict],
        recommendations: list[str],
    ) -> None:
        """Check MTF against threshold."""
        mtf = results.get("mtf", {})
        if not mtf:
            return

        target_mtf = specs.get("target_mtf") or specs.get("mtf_target") or 0.3
        mtf_values = mtf.get("mtf_values", {})

        for field, values in mtf_values.items():
            if values and min(values) < target_mtf:
                issues.append({
                    "type": "low_mtf",
                    "severity": "critical" if min(values) < 0.15 else "warning",
                    "detail": f"MTF at {field} is {min(values):.3f} (target: {target_mtf})",
                })
                recommendations.append(
                    f"Improve MTF at {field}: check spherical aberration, "
                    f"defocus, or add aspheric surfaces"
                )

    def _check_spot_fallback(
        self,
        results: dict,
        specs: dict,
        issues: list[dict],
        recommendations: list[str],
    ) -> None:
        """Check spot size against threshold."""
        spot = results.get("spot", {})
        if not spot:
            return

        rms_radius = spot.get("rms_radius", {})
        for field, value in rms_radius.items():
            if value > 2.0:
                issues.append({
                    "type": "large_spot",
                    "severity": "warning",
                    "detail": f"RMS spot at {field} is {value:.3f} μm (> 2× Airy disk)",
                })
                recommendations.append(
                    f"Reduce spot size at {field}: optimize field curvature "
                    f"or add correction elements"
                )

    def _check_distortion_fallback(
        self,
        results: dict,
        specs: dict,
        issues: list[dict],
        recommendations: list[str],
    ) -> None:
        """Check distortion against threshold."""
        distortion = _max_numeric(results.get("distortion", 0))
        if distortion > 5.0:
            issues.append({
                "type": "high_distortion",
                "severity": "warning",
                "detail": f"Distortion is {distortion:.1f}% (> 5%)",
            })
            recommendations.append(
                "Reduce distortion: add symmetric stop position or use aspheric surfaces"
            )

    def _check_cra_fallback(
        self,
        results: dict,
        specs: dict,
        issues: list[dict],
        recommendations: list[str],
    ) -> None:
        """Check CRA against threshold."""
        cra = _max_numeric(results.get("cra", 0))
        target_cra = specs.get("target_cra") or specs.get("cra_max") or 30
        if cra > target_cra:
            issues.append({
                "type": "high_cra",
                "severity": "warning",
                "detail": f"CRA is {cra:.1f}° (target: < {target_cra}°)",
            })
            recommendations.append(
                "Reduce CRA: move stop toward object or add field lens"
            )

    def _generate_summary(self, issues: list[dict], recommendations: list[str]) -> str:
        """Generate a text summary of findings."""
        if not issues:
            return "All metrics within specification. No issues detected."

        critical = sum(1 for i in issues if i["severity"] == "critical")
        warnings = sum(1 for i in issues if i["severity"] == "warning")

        parts = [f"Found {len(issues)} issues"]
        if critical:
            parts.append(f"({critical} critical)")
        if warnings:
            parts.append(f"({warnings} warnings)")
        parts.append(f"and {len(recommendations)} recommendations.")

        return " ".join(parts)


def _max_numeric(value: Any) -> float:
    """Extract a representative maximum numeric value from scalars/lists/dicts."""
    if isinstance(value, dict):
        candidates = [
            _max_numeric(item)
            for item in value.values()
            if item not in (None, "", [])
        ]
        return max(candidates, default=0.0)
    if isinstance(value, (list, tuple)):
        candidates = [_max_numeric(item) for item in value if item not in (None, "", [])]
        return max(candidates, default=0.0)
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0
