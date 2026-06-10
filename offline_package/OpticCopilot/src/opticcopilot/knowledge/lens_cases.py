"""Lens case library for optical design reference."""

from __future__ import annotations

import json
from pathlib import Path

from opticcopilot.core.logging_config import get_logger

logger = get_logger(__name__)

_CASES_DIR = Path(__file__).parents[3] / "data" / "lens_cases"


def list_lens_cases() -> list[str]:
    """List all available lens cases.

    Returns:
        Sorted list of lens case directory names.
    """
    if not _CASES_DIR.exists():
        logger.warning("Lens cases directory not found", path=str(_CASES_DIR))
        return []
    cases = sorted(
        d.name for d in _CASES_DIR.iterdir()
        if d.is_dir() and (d / "case.json").exists()
    )
    logger.debug("Listed lens cases", count=len(cases))
    return cases


def load_lens_case(name: str) -> dict[str, object]:
    """Load a lens case by name.

    Args:
        name: Lens case directory name (e.g., 'cooke_triplet').

    Returns:
        Dict with 'case', 'merit', and 'report' keys.

    Raises:
        FileNotFoundError: If the lens case directory does not exist.
    """
    case_dir = _CASES_DIR / name
    if not case_dir.exists():
        raise FileNotFoundError(f"Lens case not found: {name}")

    case_path = case_dir / "case.json"
    merit_path = case_dir / "merit.json"
    report_path = case_dir / "report.md"

    with open(case_path) as f:
        case_data = json.load(f)
    with open(merit_path) as f:
        merit_data = json.load(f)

    report_text = ""
    if report_path.exists():
        report_text = report_path.read_text(encoding="utf-8")

    logger.info("Loaded lens case", name=name)
    return {
        "name": name,
        "case": case_data,
        "merit": merit_data,
        "report": report_text,
    }
