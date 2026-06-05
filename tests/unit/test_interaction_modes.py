"""Interaction-mode control-flow tests for ChiefDesigner decisions."""

from __future__ import annotations

import json

from opticcopilot.agents import chief_designer
from opticcopilot.agents.chief_designer import ChiefDesigner
from opticcopilot.agents.base import LLMExecutionResult
from opticcopilot.agents.lens_architect import LensArchitectAgent
from opticcopilot.core.requirements import DesignRequirements


def _requirements() -> DesignRequirements:
    return DesignRequirements(
        efl=50.0,
        f_number=4.0,
        fov=40.0,
        field_points=[0.0, 10.0, 20.0],
        wavelengths=[0.486, 0.588, 0.656],
        raw_text="Design a 50mm F4 lens",
    )


def _fallback_requirements() -> DesignRequirements:
    req = _requirements()
    req.fallback_warnings = ["ERROR: AI requirement extraction failed"]
    return req


def _architect_result(self, task, llm_client):  # noqa: ANN001
    return LLMExecutionResult(
        final_response=json.dumps(
            {
                "recommended_form": "Cooke Triplet",
                "element_count": 3,
                "starting_prescription": "Three element Cooke triplet",
                "reasoning": "General 50mm F4 design.",
                "knowledge_references": [],
            }
        ),
        tokens_used=10,
    )


def _patch_non_zemax_dependencies(monkeypatch) -> None:
    monkeypatch.setattr(chief_designer, "parse_requirements_ai_first", lambda _: _requirements())
    monkeypatch.setattr(chief_designer, "get_llm_client", lambda: object())
    monkeypatch.setattr(LensArchitectAgent, "execute_with_llm", _architect_result)


def test_full_mode_pauses_for_lens_form_decision(monkeypatch, tmp_path) -> None:
    _patch_non_zemax_dependencies(monkeypatch)

    result = ChiefDesigner(
        memory_path=str(tmp_path / "history.db"),
        interaction_mode="full",
    ).design("Design a 50mm F4 lens")

    assert result.clarification_required is True
    assert result.loop_summary["state"] == "needs_lens_form_confirmation"
    assert result.decision_points[0]["stage"] == "lens_form"
    assert result.clarification_options[0]["recommended"] is True


def test_full_mode_pauses_for_unconfirmed_requirement_fallback(monkeypatch, tmp_path) -> None:
    _patch_non_zemax_dependencies(monkeypatch)
    monkeypatch.setattr(
        chief_designer,
        "parse_requirements_ai_first",
        lambda _: _fallback_requirements(),
    )

    result = ChiefDesigner(
        memory_path=str(tmp_path / "history.db"),
        interaction_mode="full",
    ).design("Design a 50mm F4 lens")

    assert result.clarification_required is True
    assert result.loop_summary["state"] == "needs_clarification"
    assert "requirement extraction fell back" in result.clarification_question


def test_confirmed_requirement_fallback_continues_to_next_decision(monkeypatch, tmp_path) -> None:
    _patch_non_zemax_dependencies(monkeypatch)
    monkeypatch.setattr(
        chief_designer,
        "parse_requirements_ai_first",
        lambda _: _fallback_requirements(),
    )

    result = ChiefDesigner(
        memory_path=str(tmp_path / "history.db"),
        interaction_mode="full",
    ).design('Design a 50mm F4 lens confirmed_requirements="true"')

    assert result.clarification_required is True
    assert result.loop_summary["state"] == "needs_lens_form_confirmation"
    assert result.decision_history[0]["stage"] == "requirements"
    assert result.decision_history[0]["source"] == "user"


def test_full_mode_after_lens_form_confirmation_pauses_for_glass(monkeypatch, tmp_path) -> None:
    _patch_non_zemax_dependencies(monkeypatch)

    result = ChiefDesigner(
        memory_path=str(tmp_path / "history.db"),
        interaction_mode="full",
    ).design('Design a 50mm F4 lens confirmed_lens_form="cooke_triplet"')

    assert result.clarification_required is True
    assert result.loop_summary["state"] == "needs_glass_confirmation"
    assert result.decision_points[0]["stage"] == "glass"
    assert result.decision_history[0]["stage"] == "lens_form"
    assert result.decision_history[0]["source"] == "user"


def test_timeout_confirmed_decision_is_not_recorded_as_user(monkeypatch, tmp_path) -> None:
    _patch_non_zemax_dependencies(monkeypatch)

    result = ChiefDesigner(
        memory_path=str(tmp_path / "history.db"),
        interaction_mode="full",
    ).design(
        'Design a 50mm F4 lens confirmed_lens_form="cooke_triplet", '
        'confirmed_decision_source="recommended_timeout"'
    )

    assert result.clarification_required is True
    assert result.loop_summary["state"] == "needs_glass_confirmation"
    assert result.decision_history[0]["stage"] == "lens_form"
    assert result.decision_history[0]["source"] == "recommended_timeout"
    assert "timed out" in result.decision_history[0]["rationale"]


def test_key_mode_pauses_for_lens_form(monkeypatch, tmp_path) -> None:
    _patch_non_zemax_dependencies(monkeypatch)

    result = ChiefDesigner(
        memory_path=str(tmp_path / "history.db"),
        interaction_mode="key",
    ).design("Design a 50mm F4 lens")

    assert result.clarification_required is True
    assert result.loop_summary["state"] == "needs_lens_form_confirmation"


def test_key_mode_after_lens_form_confirmation_pauses_for_glass(monkeypatch, tmp_path) -> None:
    _patch_non_zemax_dependencies(monkeypatch)

    result = ChiefDesigner(
        memory_path=str(tmp_path / "history.db"),
        interaction_mode="key",
    ).design('Design a 50mm F4 lens confirmed_lens_form="cooke_triplet"')

    assert result.clarification_required is True
    assert result.loop_summary["state"] == "needs_glass_confirmation"
    assert result.decision_points[0]["stage"] == "glass"


def test_auto_mode_records_lens_form_and_glass_without_pausing(monkeypatch, tmp_path) -> None:
    _patch_non_zemax_dependencies(monkeypatch)
    monkeypatch.setattr(
        ChiefDesigner,
        "_zemax_design_loop",
        lambda self, req, result, loop, targets: None,
    )

    result = ChiefDesigner(
        memory_path=str(tmp_path / "history.db"),
        interaction_mode="auto",
    ).design("Design a 50mm F4 lens")

    stages = [entry["stage"] for entry in result.decision_history]
    assert "lens_form" in stages
    assert "glass" in stages
    assert "starting_point" in stages
    assert "optimization_strategy" in stages
    assert result.clarification_required is False
