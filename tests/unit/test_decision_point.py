"""DecisionPoint protocol tests."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from opticcopilot.core.decisions import DecisionOption, DecisionPoint, DecisionResponse


def test_decision_point_serializes_with_one_recommended_option() -> None:
    decision = DecisionPoint(
        id="starting-point-1",
        stage="starting_point",
        question="Choose a starting point",
        options=[
            DecisionOption(
                label="Cooke",
                value={"starting_point_path": "data/lens_cases/cooke_triplet/system.zmx"},
                rationale="Best form and numeric match",
                recommended=True,
            ),
            DecisionOption(
                label="Double Gauss",
                value={"starting_point_path": "data/lens_cases/double_gauss/system.zmx"},
                rationale="Alternative nearby case",
            ),
        ],
        allow_custom=True,
        custom_hint="Paste a .zmx path",
        timeout_seconds=600,
    )

    payload = decision.to_clarification_payload()

    assert decision.recommended_option.label == "Cooke"
    assert payload["clarification_question"] == "Choose a starting point"
    assert payload["clarification_options"][0]["recommended"] is True
    assert payload["decision_point"]["stage"] == "starting_point"


def test_decision_point_requires_exactly_one_recommended_option() -> None:
    with pytest.raises(ValidationError):
        DecisionPoint(
            id="bad",
            stage="starting_point",
            question="Choose",
            options=[
                DecisionOption(label="A", value="a", rationale="A"),
                DecisionOption(label="B", value="b", rationale="B"),
            ],
        )


def test_decision_response_supports_user_and_custom_values() -> None:
    selected = DecisionResponse(
        decision_id="starting-point-1",
        source="user",
        chosen_value={"starting_point_path": "chosen.zmx"},
    )
    custom = DecisionResponse(
        decision_id="starting-point-1",
        source="user",
        custom_value="C:/custom/system.zmx",
    )

    assert selected.chosen_value["starting_point_path"] == "chosen.zmx"
    assert custom.custom_value.endswith("system.zmx")


def test_decision_response_requires_a_value() -> None:
    with pytest.raises(ValidationError):
        DecisionResponse(decision_id="x", source="auto")
