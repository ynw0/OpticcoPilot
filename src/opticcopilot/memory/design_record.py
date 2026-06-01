"""Pydantic model for optical design history records."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel, Field


class DesignRecord(BaseModel):
    """Represents a single optical design attempt in the history database.

    Attributes:
        id: Auto-generated UUID for the record.
        requirements: Parsed design requirements as a dictionary.
        lens_structure: Surface data, glasses, and other structural info.
        performance_metrics: MTF, spot size, distortion, and other metrics.
        status: Current lifecycle status of the design.
        reasoning_trace: Chain-of-thought reasoning steps taken by the AI.
        decision_history: Interactive design decisions and their source.
        merit_config: Merit function configuration used for optimization.
        created_at: ISO 8601 timestamp of record creation.
        updated_at: ISO 8601 timestamp of last update.
    """

    id: str | None = None
    requirements: dict[str, Any] = Field(default_factory=dict)
    lens_structure: dict[str, Any] | None = None
    performance_metrics: dict[str, Any] | None = None
    status: str = "created"
    reasoning_trace: list[str] = Field(default_factory=list)
    decision_history: list[dict[str, Any]] = Field(default_factory=list)
    merit_config: dict[str, Any] | None = None
    created_at: str = Field(default="")
    updated_at: str = Field(default="")
