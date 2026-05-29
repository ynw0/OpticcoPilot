"""Tests for API init."""

from __future__ import annotations

from opticcopilot.api import create_app


def test_create_app() -> None:
    app = create_app()
    assert app.title == "OpticCopilot"
