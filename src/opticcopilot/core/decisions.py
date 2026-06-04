"""Interactive decision-point models for user-confirmed optical design choices."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator


DecisionSource = Literal["user", "recommended_timeout", "auto"]
InteractionMode = Literal["full", "key", "auto"]

KEY_DECISION_STAGES = {
    "aberration_optimization",
    "asphere",
    "glass",
    "lens_form",
    "manufacturability",
    "optimization_next_step",
    "optimization_strategy",
    "starting_point",
}


class DecisionOption(BaseModel):
    """One selectable option for an interactive design decision."""

    label: str = Field(description="Short user-facing option label")
    value: Any = Field(description="Machine-readable value to apply if selected")
    rationale: str = Field(description="Real reason this option is offered")
    recommended: bool = Field(default=False, description="Whether this is the recommended option")


class DecisionPoint(BaseModel):
    """A pause point where OpticCopilot proposes options and waits for approval."""

    id: str = Field(description="Stable decision identifier")
    stage: str = Field(description="Pipeline stage, e.g. starting_point or optimization")
    question: str = Field(description="Question shown to the user")
    options: list[DecisionOption] = Field(description="Available choices")
    allow_custom: bool = Field(default=False, description="Whether a custom answer is accepted")
    custom_hint: str | None = Field(default=None, description="Hint for custom input")
    timeout_seconds: int | None = Field(default=None, ge=1, description="Optional timeout")

    @model_validator(mode="after")
    def _exactly_one_recommended(self) -> "DecisionPoint":
        recommended_count = sum(1 for option in self.options if option.recommended)
        if recommended_count != 1:
            raise ValueError("DecisionPoint requires exactly one recommended option")
        return self

    @property
    def recommended_option(self) -> DecisionOption:
        for option in self.options:
            if option.recommended:
                return option
        raise RuntimeError("DecisionPoint has no recommended option")

    def to_clarification_payload(self) -> dict[str, Any]:
        """Return the legacy clarification shape used by current API/UI."""
        return {
            "decision_point": self.model_dump(),
            "clarification_question": self.question,
            "clarification_options": [option.model_dump() for option in self.options],
        }


class DecisionResponse(BaseModel):
    """User, auto, or timeout response to a DecisionPoint."""

    decision_id: str = Field(description="DecisionPoint id being answered")
    source: DecisionSource = Field(description="Who/what made the final choice")
    chosen_value: Any | None = Field(default=None, description="Selected option value")
    custom_value: str | None = Field(default=None, description="Custom text supplied by the user")

    @model_validator(mode="after")
    def _has_choice_or_custom(self) -> "DecisionResponse":
        if self.chosen_value is None and not self.custom_value:
            raise ValueError("DecisionResponse requires chosen_value or custom_value")
        return self


def normalize_interaction_mode(value: str | None) -> InteractionMode:
    normalized = str(value or "key").strip().lower()
    if normalized in {"full", "key", "auto"}:
        return normalized  # type: ignore[return-value]
    return "key"


def should_pause_decision(stage: str, mode: InteractionMode) -> bool:
    if mode == "auto":
        return False
    if mode == "full":
        return True
    return stage in KEY_DECISION_STAGES
