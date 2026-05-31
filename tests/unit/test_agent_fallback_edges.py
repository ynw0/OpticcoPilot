"""Fallback edge tests that do not fabricate optical analysis data."""

from __future__ import annotations

from opticcopilot.agents.base import TaskContext
from opticcopilot.agents.report import ReportAgent
from opticcopilot.agents.review import ReviewAgent


class FailingLLM:
    def complete(self, **kwargs):
        raise RuntimeError("llm unavailable")


def test_report_agent_llm_disabled_halts_without_rule_report() -> None:
    result = ReportAgent().execute(
        TaskContext(
            goal="write report",
            use_llm=False,
            context={"analysis_results": {"mtf": {"mtf_values": {"field": [0.1]}}}},
        )
    )

    assert result.success is False
    assert result.data["execution_mode"] == "degraded_llm_required"
    assert "report" not in result.data


def test_report_agent_llm_failure_halts_without_rule_report() -> None:
    result = ReportAgent().execute_with_llm(
        TaskContext(
            goal="write report",
            use_llm=True,
            context={"analysis_results": {"spot": {"rms_radius": {"field": 3.0}}}},
        ),
        FailingLLM(),
    )

    assert result.execution_mode == "llm_error_halted"
    assert result.warnings
    assert "fallback" in result.final_response.lower()


def test_review_agent_llm_disabled_halts_without_rule_review() -> None:
    result = ReviewAgent().execute(
        TaskContext(
            goal="review",
            use_llm=False,
            context={
                "analysis_results": {"mtf": {"mtf_values": {"field": [0.1]}}},
                "specs": {"target_mtf": 0.3},
            },
        )
    )

    assert result.success is False
    assert result.data["execution_mode"] == "degraded_llm_required"
    assert "reviews" not in result.data


def test_review_agent_llm_disabled_llm_entry_halts_without_rule_review() -> None:
    result = ReviewAgent().execute_with_llm(
        TaskContext(
            goal="review",
            use_llm=False,
            context={
                "analysis_results": {"spot": {"rms_radius": {"field": 3.0}}},
                "specs": {"target_spot": 2.0},
            },
        ),
        FailingLLM(),
    )

    assert result.execution_mode == "degraded_llm_required"
    assert result.warnings
    assert "fallback" in result.final_response.lower()

