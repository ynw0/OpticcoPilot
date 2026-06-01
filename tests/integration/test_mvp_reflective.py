"""Reflective MVP acceptance tests with real ZOS-API."""

from __future__ import annotations

from pathlib import Path

import pytest

from opticcopilot.agents.chief_designer import ChiefDesigner

pytestmark = [pytest.mark.integration, pytest.mark.windows_only]


CASSEGRAIN_CASE = Path("data/lens_cases/zebase_N003/system.zmx")


def test_cassegrain_reflective_closed_loop_uses_real_obscured_starting_point(
    monkeypatch,
    tmp_path,
) -> None:
    """Reflective designs may run only when enabled and must reject bad phases."""
    assert CASSEGRAIN_CASE.exists()
    monkeypatch.delenv("OPTICCOPILOT_CAPABILITY_REFLECTIVE", raising=False)

    message = (
        "Design a 1000mm F/10 Cassegrain reflective telescope, "
        "field points 0 0.868 1.24 deg, "
        "wavelengths 0.486um 0.587um 0.656um, "
        f'starting_point_path="{CASSEGRAIN_CASE.resolve()}", '
        'confirmed_glass_policy="starting_point_prescription", '
        'confirmed_optimization_strategy="sequential"'
    )
    designer = ChiefDesigner(
        memory_path=str(tmp_path / "history.db"),
        max_iterations=1,
        interaction_mode="auto",
    )

    result = designer.design(message, interaction_mode="auto")

    assert result.clarification_required is False
    assert result.design["lens_form"] == "cassegrain"
    assert Path(result.design["starting_point_path"]).exists()
    assert Path(result.design["zmx_path"]).exists()
    assert Path(result.design["report_path"]).exists()

    metrics = result.performance_metrics
    assert metrics.get("acceptance", {}).get("passed") is True
    assert metrics.get("efl") == pytest.approx(1000.0, rel=0.002)
    assert metrics.get("f_number") == pytest.approx(10.0, rel=0.002)
    assert metrics.get("average_rms_spot") is not None
    assert metrics.get("worst_field_rms_spot") is not None
    assert metrics.get("average_mtf") is not None
    assert metrics.get("worst_field_mtf") is not None

    variable_entries = [
        item
        for item in result.loop_summary.get("history", [])
        if item.get("action") == "configure_protected_variables"
    ]
    assert variable_entries
    variable_surfaces = {
        item["surface"] for item in variable_entries[-1].get("variables", [])
    }
    assert 2 not in variable_surfaces

    iteration_entries = [
        item
        for item in result.loop_summary.get("history", [])
        if item.get("comparison") and item.get("optimization")
    ]
    assert iteration_entries
    attempted_phases = []
    accepted_phases = []
    for entry in iteration_entries:
        for phase in ("global", "hammer", "local"):
            phase_data = entry.get("optimization", {}).get(phase)
            if not phase_data:
                continue
            attempted_phases.append(phase)
            before_merit = phase_data.get("before_merit")
            after_merit = phase_data.get("after_merit")
            assert before_merit is not None, f"{phase} phase must report before merit"
            assert after_merit is not None, f"{phase} phase must report after merit"
            comparison = phase_data.get("analysis_comparison")
            assert comparison, f"{phase} phase must compare real MTF/Spot metrics"
            if phase_data.get("accepted"):
                accepted_phases.append(phase)
                assert phase_data.get("focus_after_optimization", {}).get("applied") is True
                assert comparison.get("improved") is True
                assert after_merit < before_merit
                assert phase_data.get("accepted_count") == 1
                assert phase_data.get("rejected_count") == 0
            else:
                assert phase_data.get("accepted_count") == 0
                assert phase_data.get("rejected_count") == 1
    assert {"global", "hammer", "local"}.issubset(set(attempted_phases))
    assert accepted_phases, "at least one real optimization phase must be accepted"
