"""Merit function template loader."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

_DATA_DIR = Path(__file__).parents[3] / "data" / "merit_templates"


def load_merit_template(name: str) -> dict[str, Any]:
    """Load a merit function template from JSON.

    Args:
        name: Template name (without ``.json`` extension).

    Returns:
        Parsed template dictionary.

    Raises:
        FileNotFoundError: If the template file does not exist.
    """
    template_name = "high_mtf" if name == "default" else name
    path = _DATA_DIR / f"{template_name}.json"
    if not path.exists():
        raise FileNotFoundError(f"Merit template not found: {path}")
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data


def list_merit_templates() -> list[str]:
    """List available merit function template names.

    Returns:
        Sorted list of template names (without extension).
    """
    if not _DATA_DIR.exists():
        return []
    return sorted(p.stem for p in _DATA_DIR.glob("*.json"))
