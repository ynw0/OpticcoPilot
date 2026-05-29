"""Tests for web init."""

from __future__ import annotations

from opticcopilot import web


def test_web_version() -> None:
    assert web.__version__ == "0.3.0"
