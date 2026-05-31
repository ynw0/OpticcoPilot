"""Knowledge search source-filter tests."""

from __future__ import annotations

from opticcopilot.tools.knowledge import _source_is_usable


def test_tmp_source_is_not_usable() -> None:
    assert _source_is_usable("/tmp/tmpp_msmqy9.md") is False


def test_missing_absolute_source_is_not_usable() -> None:
    assert _source_is_usable(r"C:\definitely_missing\opticcopilot_source.md") is False


def test_existing_absolute_source_is_usable() -> None:
    assert _source_is_usable(r"C:\OpticCopilot\data\samples\optical_basics.md") is True


def test_url_source_is_usable() -> None:
    assert _source_is_usable("https://example.com/optics") is True

