"""Capability guardrails for unimplemented optical design modes."""

from __future__ import annotations

from opticcopilot.agents import chief_designer
from opticcopilot.agents.chief_designer import ChiefDesigner
from opticcopilot.core.requirements import DesignRequirements


def test_zoom_design_halts_when_zoom_capability_is_disabled(monkeypatch, tmp_path) -> None:
    monkeypatch.delenv("OPTICCOPILOT_CAPABILITY_ZOOM", raising=False)
    monkeypatch.setattr(
        chief_designer,
        "parse_requirements_ai_first",
        lambda _: DesignRequirements(
            efl=24.0,
            f_number=2.8,
            lens_type="zoom",
            requested_capabilities=["zoom"],
            capability_subtype="zoom",
        ),
    )

    result = ChiefDesigner(memory_path=str(tmp_path / "history.db")).design(
        "Design a 24-70mm F/2.8 zoom lens"
    )

    assert result.success is False
    assert result.clarification_required is True
    assert result.loop_summary["state"] == "unsupported_capability"
    assert result.loop_summary["capability"] == "zoom"
    assert "Zoom lens design is not enabled yet" in result.clarification_question
    assert result.design.get("zmx_path") is None


def test_reflective_design_halts_when_reflective_capability_is_disabled(
    monkeypatch,
    tmp_path,
) -> None:
    monkeypatch.setenv("OPTICCOPILOT_CAPABILITY_REFLECTIVE", "false")
    monkeypatch.setattr(
        chief_designer,
        "parse_requirements_ai_first",
        lambda _: DesignRequirements(
            efl=1000.0,
            f_number=10.0,
            lens_type="cassegrain",
            requested_capabilities=["reflective"],
            capability_subtype="cassegrain",
        ),
    )

    result = ChiefDesigner(memory_path=str(tmp_path / "history.db")).design(
        "Design a 1000mm F/10 Cassegrain reflective telescope"
    )

    assert result.success is False
    assert result.clarification_required is True
    assert result.loop_summary["state"] == "unsupported_capability"
    assert result.loop_summary["capability"] == "reflective"
    assert "Reflective/catadioptric design is not enabled yet" in result.clarification_question
    assert result.design.get("zmx_path") is None


def test_reflective_design_is_enabled_by_default_after_real_validation(
    monkeypatch,
    tmp_path,
) -> None:
    monkeypatch.delenv("OPTICCOPILOT_CAPABILITY_REFLECTIVE", raising=False)
    monkeypatch.setattr(
        chief_designer,
        "parse_requirements_ai_first",
        lambda _: DesignRequirements(
            efl=1000.0,
            f_number=10.0,
            lens_type="cassegrain",
            requested_capabilities=["reflective"],
            capability_subtype="cassegrain",
        ),
    )

    result = ChiefDesigner(memory_path=str(tmp_path / "history.db")).design(
        "Design a 1000mm F/10 Cassegrain reflective telescope"
    )

    assert result.loop_summary["state"] != "unsupported_capability"
    assert result.loop_summary.get("capability") is None
    assert result.design.get("zmx_path") is None


def test_verified_refractive_request_is_not_blocked_by_capability_guard(
    monkeypatch,
    tmp_path,
) -> None:
    monkeypatch.setattr(
        chief_designer,
        "parse_requirements_ai_first",
        lambda _: DesignRequirements(efl=50.0, f_number=4.0, lens_type="triplet"),
    )

    result = ChiefDesigner(memory_path=str(tmp_path / "history.db")).design(
        "Design a 50mm F/4 triplet"
    )

    assert result.loop_summary["state"] == "needs_clarification"
    assert result.loop_summary.get("capability") is None
    assert result.design.get("zmx_path") is None


def test_capability_switch_allows_future_zoom_workflow_to_continue_to_validation(
    monkeypatch,
    tmp_path,
) -> None:
    monkeypatch.setenv("OPTICCOPILOT_CAPABILITY_ZOOM", "true")
    monkeypatch.setattr(
        chief_designer,
        "parse_requirements_ai_first",
        lambda _: DesignRequirements(
            efl=24.0,
            f_number=2.8,
            lens_type="zoom",
            requested_capabilities=["zoom"],
            capability_subtype="zoom",
        ),
    )

    result = ChiefDesigner(memory_path=str(tmp_path / "history.db")).design(
        "Design a 24-70mm F/2.8 zoom lens"
    )

    assert result.loop_summary["state"] == "needs_clarification"
    assert result.loop_summary.get("capability") is None
    assert result.design.get("zmx_path") is None
