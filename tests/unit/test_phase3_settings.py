"""Tests for Phase 3 settings."""

from __future__ import annotations

from opticcopilot.config import get_settings


def test_agent_settings_defaults() -> None:
    s = get_settings()
    assert s.agents.planner_strategy == "sequential"
    assert s.agents.max_retries == 3
    assert s.agents.timeout_seconds == 60


def test_mcp_settings_defaults() -> None:
    s = get_settings()
    assert s.mcp.transport == "stdio"
    assert s.mcp.name == "opticcopilot"


def test_web_settings_defaults() -> None:
    s = get_settings()
    assert s.web.host == "127.0.0.1"
    assert s.web.port == 8000
