"""Static checks for WebUI connection controls."""

from __future__ import annotations

from pathlib import Path


BASE_TEMPLATE = Path("src/opticcopilot/web/templates/base.html")
INDEX_TEMPLATE = Path("src/opticcopilot/web/templates/index.html")


def test_global_zemax_connect_button_is_click_locked() -> None:
    html = BASE_TEMPLATE.read_text(encoding="utf-8")

    assert "window._zemaxConnecting" in html
    assert "connectBtn.disabled = true" in html
    assert "connectInteractiveBtn.disabled = true" in html


def test_home_connect_modal_ignores_repeated_clicks() -> None:
    html = INDEX_TEMPLATE.read_text(encoding="utf-8")

    assert "if (this.zemaxStatus === 'connecting') return;" in html
