"""OpticCopilot API module."""

from __future__ import annotations

from opticcopilot.api.server import create_app

app = create_app()

__all__ = ["create_app", "app"]
