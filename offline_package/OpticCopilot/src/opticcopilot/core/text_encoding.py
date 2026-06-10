"""Text encoding repair helpers for retrieved real-source content."""

from __future__ import annotations

from typing import Any


_MOJIBAKE_MARKERS = ("Ã", "Â", "â", "ä", "å", "è", "ç", "ï", "¼", "½", "¾")


def repair_mojibake_text(text: str) -> str:
    """Repair common UTF-8-as-Latin-1 mojibake without inventing content."""
    if not isinstance(text, str) or not text:
        return text
    if not any(marker in text for marker in _MOJIBAKE_MARKERS):
        return text
    try:
        repaired = text.encode("latin1").decode("utf-8")
    except UnicodeError:
        return text
    return repaired if _repair_score(repaired) > _repair_score(text) else text


def repair_text_tree(value: Any) -> Any:
    """Apply mojibake repair recursively to strings in JSON-like data."""
    if isinstance(value, str):
        return repair_mojibake_text(value)
    if isinstance(value, list):
        return [repair_text_tree(item) for item in value]
    if isinstance(value, tuple):
        return tuple(repair_text_tree(item) for item in value)
    if isinstance(value, dict):
        return {
            repair_mojibake_text(key) if isinstance(key, str) else key: repair_text_tree(item)
            for key, item in value.items()
        }
    return value


def _repair_score(text: str) -> int:
    cjk = sum(1 for char in text if "\u4e00" <= char <= "\u9fff")
    markers = sum(text.count(marker) for marker in _MOJIBAKE_MARKERS)
    replacements = text.count("\ufffd")
    return cjk * 3 - markers * 2 - replacements * 4
