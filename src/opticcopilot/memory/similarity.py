"""Similarity Search for the Optical Memory System.

Finds designs in memory that are similar to given requirements,
enabling design reuse and case-based reasoning.
"""

from __future__ import annotations

from typing import Any

from opticcopilot.memory.design_record import DesignRecord
from opticcopilot.memory.history_db import DesignHistoryDB


def _similarity_score(requirements: dict[str, Any], record: DesignRecord) -> float:
    """Compute similarity between target requirements and a stored design.

    Uses weighted normalized Euclidean distance. Higher = more similar.
    """
    rec_reqs = record.requirements
    weights = {"efl": 0.25, "f_number": 0.20, "fov": 0.25, "sensor_size": 0.15, "cra_max": 0.15}

    total_weight = 0.0
    score_sum = 0.0

    for key, weight in weights.items():
        if key in requirements and key in rec_reqs:
            try:
                v1 = float(requirements[key])
                v2 = float(rec_reqs[key])
            except (TypeError, ValueError):
                continue
            if v1 == 0 and v2 == 0:
                score_sum += weight
                total_weight += weight
            elif max(abs(v1), abs(v2)) > 0:
                diff = abs(v1 - v2) / max(abs(v1), abs(v2))
                score_sum += weight * max(0.0, 1.0 - diff)
                total_weight += weight

    if total_weight == 0:
        return 0.0
    return score_sum / total_weight


def find_similar(
    db: DesignHistoryDB,
    requirements: dict[str, Any],
    top_k: int = 5,
    min_score: float = 0.3,
) -> list[tuple[DesignRecord, float]]:
    """Find designs similar to the given requirements.

    Args:
        db: DesignHistoryDB instance to search.
        requirements: Target requirements dict with keys like efl, f_number, fov.
        top_k: Maximum number of results to return.
        min_score: Minimum similarity score threshold (0.0 to 1.0).

    Returns:
        List of (DesignRecord, score) tuples sorted by score descending.
    """
    candidates = db.list_all(limit=200)
    scored: list[tuple[DesignRecord, float]] = []

    for record in candidates:
        score = _similarity_score(requirements, record)
        if score >= min_score:
            scored.append((record, score))

    scored.sort(key=lambda x: x[1], reverse=True)
    return scored[:top_k]


def find_similar_by_type(
    db: DesignHistoryDB,
    requirements: dict[str, Any],
    lens_type: str,
    top_k: int = 3,
) -> list[tuple[DesignRecord, float]]:
    """Find similar designs of a specific lens type/status."""
    all_results = find_similar(db, requirements, top_k=top_k * 3)
    filtered = [
        (r, s)
        for r, s in all_results
        if r.status == lens_type
        or (r.lens_structure and r.lens_structure.get("form") == lens_type)
    ]
    return filtered[:top_k]
