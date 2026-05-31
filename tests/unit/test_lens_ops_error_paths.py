"""Error-path tests for lens operation tools.

These tests do not fabricate optical analysis data; they only verify that
unsupported or malformed paths fail instead of returning empty success.
"""

from __future__ import annotations

from opticcopilot.cli import _average_last_mtf_values
from opticcopilot.agents.analysis import AnalysisAgent
from opticcopilot.agents.base import TaskContext
from opticcopilot.agents.optimization import OptimizationAgent
from opticcopilot.tools import error_handler
from opticcopilot.tools.lens_ops import (
    _generic_result_has_data,
    _spot_result_has_data,
    analyze_lens,
)


def test_analyze_lens_rejects_unknown_type(monkeypatch) -> None:
    """Unknown analysis types must fail validation before any Zemax work."""
    monkeypatch.setattr(error_handler, "_zemax_available", lambda: True)

    result = analyze_lens(system_id="current", analysis_types=["not_real_analysis"])

    assert result.success is False
    assert result.error is not None
    assert "Unknown analysis types" in result.error["message"]


def test_spot_result_has_data_ignores_non_numeric_radii() -> None:
    """Malformed radius values fail closed instead of raising or succeeding."""
    assert _spot_result_has_data({"rms_radius": {"field_1": "not-a-number"}}) is False


def test_cli_average_last_mtf_values_requires_real_series() -> None:
    """CLI derives a display metric only from concrete numeric MTF series."""
    assert _average_last_mtf_values({"mtf_values": {}}) is None
    assert _average_last_mtf_values({"mtf_values": {"field": [1.0, 0.5]}}) == 0.5


def test_generic_analysis_has_data_requires_real_payload() -> None:
    """Generic analysis wrappers fail closed on empty ZOS-API result payloads."""
    assert _generic_result_has_data({"data": {}}) is False
    assert _generic_result_has_data({"data": {"series": []}}) is False
    assert _generic_result_has_data({"data": {"grids": [{"rows": 1}]}}) is True
    assert _generic_result_has_data({"data": {"properties": {"NumberOfDataSeries": 0}}}) is True


def test_analysis_agent_rule_path_is_explicit_degraded_result() -> None:
    """Rule-based analysis must not be reported as completed AI analysis."""
    result = AnalysisAgent().execute(
        TaskContext(
            goal="explain optical performance",
            context={"analysis_results": {}, "specs": {}},
            use_llm=False,
        )
    )

    assert result.success is False
    assert result.errors
    assert result.data["execution_mode"] == "degraded_rule_based_requires_confirmation"


def test_optimization_agent_does_not_run_rule_based_fallback() -> None:
    """Optimization without LLM guidance must halt before calling Zemax tools."""
    result = OptimizationAgent().execute(
        TaskContext(
            goal="optimize",
            context={"system_id": "current"},
            use_llm=False,
        )
    )

    assert result.success is False
    assert result.errors
    assert result.data["execution_mode"] == "degraded_llm_required"
