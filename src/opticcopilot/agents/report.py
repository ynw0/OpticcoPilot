"""ReportAgent for OpticCopilot.

Composes engineering reports from optical analysis results using LLM.
Generates structured Markdown reports with executive summary, performance,
issues, and recommendations sections. Calls the generate_report tool via
ToolRegistry.
"""

from __future__ import annotations

import json
from typing import Any

from opticcopilot.agents.base import AgentResult, LLMExecutionResult, TaskContext

_REPORT_SYSTEM_PROMPT = (
    "You are an expert optical engineer writing a formal engineering report. "
    "Compose a clear, structured Markdown report from the provided optical analysis results. "
    "Follow optical engineering reporting conventions.\n\n"
    "Report structure (use these exact section headings):\n"
    "## Executive Summary\n"
    "Brief overview of the optical system, design intent, and high-level findings. "
    "State whether the design meets requirements.\n\n"
    "## Performance\n"
    "Detailed presentation of all metrics present in the analysis results. "
    "Include tables where appropriate. Only report data that is explicitly provided. "
    "Do not fabricate or infer measurements not present in the results.\n\n"
    "## Issues\n"
    "List any problems, deviations from specification, or anomalies found in the data. "
    "If no issues are present, state 'No issues identified.'\n\n"
    "## Recommendations\n"
    "Specific, actionable engineering recommendations based on the analysis. "
    "Each recommendation should be concrete and address a specific finding.\n\n"
    "Rules:\n"
    "1. Only include data that is present in the analysis results. Do not fabricate measurements.\n"
    "2. Use proper Markdown formatting: headings, bullet points, and tables.\n"
    "3. Be concise but technically accurate.\n"
    "4. If a section has no content, explicitly state that rather than omitting the section."
)


class ReportAgent:
    """Agent that composes engineering reports from optical analysis results."""

    def execute(self, task: TaskContext) -> AgentResult:
        """Generate a report from analysis results.

        Routes to LLM-driven narrative generation when ``use_llm=True``.
        LLM-disabled paths are explicit degraded failures; they do not
        synthesize a rule-based report and call it a successful AI report.

        Args:
            task: TaskContext with analysis_results in context.

        Returns:
            AgentResult with the generated report in data["report"].
        """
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
                    messages=["Report generation halted: degraded AI execution."],
                )
            return AgentResult(
                success=True,
                data={
                    "report": llm_result.final_response,
                    "tool_calls": llm_result.tool_calls,
                },
                errors=[],
                messages=["Report generated successfully via LLM."],
            )

        return AgentResult(
            success=False,
            data={
                "execution_mode": "degraded_llm_required",
                "warnings": [
                    "AI report generation requires LLM execution. "
                    "No rule-based report fallback was produced."
                ],
            },
            errors=["ReportAgent requires LLM execution for AI report generation."],
            messages=["Report generation halted: LLM is required."],
        )

    def execute_with_llm(
        self, task: TaskContext, llm_client: Any
    ) -> LLMExecutionResult:
        """Execute report generation with LLM.

        Args:
            task: TaskContext with analysis_results in context.
            llm_client: Client for LLM calls.

        Returns:
            LLMExecutionResult with the composed Markdown report.
        """
        analysis_results = task.context.get("analysis_results", {})
        system_id = task.context.get("system_id", "unknown")

        if not task.use_llm:
            return LLMExecutionResult(
                thought_process="LLM disabled; no AI report produced.",
                tool_calls=[],
                final_response=(
                    "Report generation halted: LLM execution is required. "
                    "No rule-based report fallback was produced."
                ),
                tokens_used=0,
                cost=0.0,
                execution_mode="degraded_llm_required",
                warnings=[
                    "ERROR: ReportAgent use_llm=False; rule-based report fallback is disabled."
                ],
            )

        try:
            messages = self._build_llm_messages(analysis_results, task.llm_context)
            response = llm_client.complete(messages=messages)
            llm_result = self._parse_llm_response(response)
        except Exception as exc:
            return LLMExecutionResult(
                thought_process=f"LLM failed ({exc}); report generation halted.",
                tool_calls=[],
                final_response=(
                    "Report generation halted: LLM report synthesis failed. "
                    "No rule-based report fallback was produced."
                ),
                tokens_used=0,
                cost=0.0,
                execution_mode="llm_error_halted",
                warnings=[
                    f"ERROR: ReportAgent LLM synthesis failed; no fallback report was used. Detail: {exc}"
                ],
            )

        if task.tool_registry is not None:
            try:
                tool_result = task.tool_registry.call(
                    "generate_report", system_id=system_id
                )
                llm_result.tool_calls.append({
                    "name": "generate_report",
                    "arguments": {"system_id": system_id},
                    "result": (
                        tool_result.model_dump()
                        if hasattr(tool_result, "model_dump")
                        else dict(tool_result)
                    ),
                })
            except Exception:
                pass

        return llm_result

    def _build_llm_messages(
        self,
        analysis_results: dict,
        llm_context: dict,
    ) -> list[dict]:
        """Construct messages for the LLM."""
        system_prompt = llm_context.get("system_prompt", _REPORT_SYSTEM_PROMPT)

        issues = self._extract_issues(analysis_results)
        recommendations = self._extract_recommendations(analysis_results)

        user_content_parts = [
            "Compose a formal optical engineering report from the following "
            "analysis results. Structure the report with these sections: "
            "Executive Summary, Performance, Issues, and Recommendations.\n\n"
            f"Analysis Results:\n{json.dumps(analysis_results, indent=2)}",
        ]

        if issues:
            user_content_parts.append(
                "\nIdentified Issues:\n"
                + "\n".join(f"- {issue}" for issue in issues)
            )
        if recommendations:
            user_content_parts.append(
                "\nRecommendations:\n"
                + "\n".join(f"- {rec}" for rec in recommendations)
            )

        return [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": "\n".join(user_content_parts)},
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
                if thought_process:
                    thought_process = thought_process[:500]
        except (json.JSONDecodeError, ValueError):
            pass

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
        """Convert AgentResult to LLMExecutionResult."""
        report = agent_result.data.get("report", "")
        tool_calls = agent_result.data.get("tool_calls", [])

        return LLMExecutionResult(
            thought_process="Rule-based fallback: LLM disabled.",
            tool_calls=tool_calls,
            final_response=report,
            tokens_used=0,
            cost=0.0,
        )

    def _build_rule_based_fallback(
        self, analysis_results: dict, system_id: str
    ) -> str:
        """Build a rule-based Markdown report from analysis results (fallback)."""
        lines: list[str] = []

        lines.append(f"# Optical Engineering Report: {system_id}")
        lines.append("")

        lines.append("## Executive Summary")
        lines.append("")
        if analysis_results:
            lines.append(
                f"Report generated for system '{system_id}' with "
                f"{len(analysis_results)} analysis type(s)."
            )
        else:
            lines.append("No analysis results were provided for this report.")
        lines.append("")

        lines.append("## Performance")
        lines.append("")
        if analysis_results:
            for key, value in analysis_results.items():
                lines.append(f"### {key.replace('_', ' ').title()}")
                lines.append("")
                if isinstance(value, dict):
                    for sub_key, sub_value in value.items():
                        lines.append(f"- **{sub_key}:** {sub_value}")
                else:
                    lines.append(f"- **Value:** {value}")
                lines.append("")
        else:
            lines.append("No performance data available.")
            lines.append("")

        lines.append("## Issues")
        lines.append("")
        issues = self._extract_issues(analysis_results)
        if issues:
            for issue in issues:
                lines.append(f"- {issue}")
        else:
            lines.append("No issues identified.")
        lines.append("")

        lines.append("## Recommendations")
        lines.append("")
        recommendations = self._extract_recommendations(analysis_results)
        if recommendations:
            for rec in recommendations:
                lines.append(f"- {rec}")
        else:
            lines.append("No recommendations at this time.")
        lines.append("")

        return "\n".join(lines)

    def _extract_issues(self, analysis_results: dict) -> list[str]:
        """Extract issues from analysis results using rule-based thresholds."""
        issues: list[str] = []

        mtf = analysis_results.get("mtf", {})
        if mtf:
            mtf_values = mtf.get("mtf_values", {}) if isinstance(mtf, dict) else {}
            if mtf_values:
                for field, values in mtf_values.items():
                    if values and min(values) < 0.3:
                        issues.append(
                            f"Low MTF detected at {field} (min: {min(values):.3f})."
                        )

        spot = analysis_results.get("spot", {})
        if spot:
            rms_radius = spot.get("rms_radius", {}) if isinstance(spot, dict) else {}
            if rms_radius:
                for field, value in rms_radius.items():
                    if value > 2.0:
                        issues.append(
                            f"Large spot size at {field} (RMS: {value:.3f} μm)."
                        )

        distortion = analysis_results.get("distortion", 0)
        if isinstance(distortion, (int, float)) and distortion > 5.0:
            issues.append(f"High distortion detected ({distortion:.1f}%).")

        cra = analysis_results.get("cra", 0)
        if isinstance(cra, (int, float)) and cra > 30.0:
            issues.append(f"High CRA detected ({cra:.1f}°).")

        return issues

    def _extract_recommendations(self, analysis_results: dict) -> list[str]:
        """Extract recommendations based on identified issues."""
        recommendations: list[str] = []

        mtf = analysis_results.get("mtf", {})
        if mtf:
            mtf_values = mtf.get("mtf_values", {}) if isinstance(mtf, dict) else {}
            if mtf_values:
                for field, values in mtf_values.items():
                    if values and min(values) < 0.3:
                        recommendations.append(
                            f"Improve MTF at {field}: check spherical aberration, "
                            "defocus, or add aspheric surfaces."
                        )

        spot = analysis_results.get("spot", {})
        if spot:
            rms_radius = spot.get("rms_radius", {}) if isinstance(spot, dict) else {}
            if rms_radius:
                for field, value in rms_radius.items():
                    if value > 2.0:
                        recommendations.append(
                            f"Reduce spot size at {field}: optimize field curvature "
                            "or add correction elements."
                        )

        distortion = analysis_results.get("distortion", 0)
        if isinstance(distortion, (int, float)) and distortion > 5.0:
            recommendations.append(
                "Reduce distortion: add symmetric stop position or use aspheric surfaces."
            )

        cra = analysis_results.get("cra", 0)
        if isinstance(cra, (int, float)) and cra > 30.0:
            recommendations.append(
                "Reduce CRA: move stop toward object or add field lens."
            )

        return recommendations
