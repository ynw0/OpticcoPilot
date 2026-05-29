"""Pattern Extraction Engine for the Optical Memory System.

Analyses design history to extract reusable design rules, merit function
patterns, and glass combination preferences.
"""

from __future__ import annotations

from collections import Counter
from typing import Any

from opticcopilot.memory.design_record import DesignRecord


def extract_design_rules(records: list[DesignRecord]) -> list[dict[str, str]]:
    """Extract actionable design rules from historical records.

    Analyses successful designs to identify patterns like:
    - "Wide-angle designs benefit from aspheric surfaces"
    - "Fast lenses (F/# < 2.0) often use double-gauss forms"

    Args:
        records: List of DesignRecord instances to analyze.

    Returns:
        List of rules, each with 'category', 'condition', and 'action' keys.
    """
    if not records:
        return []

    rules: list[dict[str, str]] = []

    # Count lens form usage by requirement category
    form_counts: dict[str, Counter[str]] = {}
    for rec in records:
        if rec.status != "complete":
            continue
        efl = rec.requirements.get("efl", 0)
        fov = rec.requirements.get("fov", 0)
        f_number = rec.requirements.get("f_number", 5.0)

        # Categorize requirements
        if fov and fov > 50:
            category = "wide_angle"
        elif efl and efl > 80:
            category = "telephoto"
        elif f_number and f_number < 2.0:
            category = "fast"
        else:
            category = "standard"

        if category not in form_counts:
            form_counts[category] = Counter()

        form = rec.lens_structure.get("form", "unknown") if rec.lens_structure else "unknown"
        form_counts[category][form] += 1

    # Generate rules from form patterns
    for category, counter in form_counts.items():
        if counter:
            most_common = counter.most_common(1)[0]
            if most_common[1] >= 2:
                rules.append({
                    "category": category,
                    "condition": f"Requirements match {category} pattern",
                    "action": f"Preferred lens form: {most_common[0]} (used in {most_common[1]} designs)",
                })

    # Extract asphere usage patterns
    asphere_count = 0
    total_complete = 0
    for rec in records:
        if rec.status != "complete":
            continue
        total_complete += 1
        if rec.lens_structure and rec.lens_structure.get("has_asphere"):
            asphere_count += 1

    if total_complete > 0 and asphere_count / total_complete > 0.3:
        rules.append({
            "category": "general",
            "condition": "Performance optimization needed",
            "action": "Consider adding aspheric surfaces (used in {:.0%} of successful designs)".format(
                asphere_count / total_complete
            ),
        })

    return rules


def extract_merit_patterns(records: list[DesignRecord]) -> dict[str, Any]:
    """Extract common merit function configurations from successful designs.

    Returns aggregated merit config patterns keyed by requirement category.
    """
    patterns: dict[str, list[dict]] = {}

    for rec in records:
        if rec.status != "complete" or not rec.merit_config:
            continue
        efl = rec.requirements.get("efl", 0)
        fov = rec.requirements.get("fov", 0)
        category = "wide_angle" if (fov and fov > 50) else "telephoto" if (efl and efl > 80) else "standard"
        if category not in patterns:
            patterns[category] = []
        patterns[category].append(rec.merit_config)

    return patterns


def extract_glass_patterns(records: list[DesignRecord]) -> list[dict[str, Any]]:
    """Extract frequently-used glass combinations from design history.

    Returns list of {glass_pair, count, category} dicts.
    """
    glass_pairs: list[tuple[str, str]] = []
    for rec in records:
        if rec.status != "complete" or not rec.lens_structure:
            continue
        glasses = rec.lens_structure.get("glasses", [])
        if isinstance(glasses, list) and len(glasses) >= 2:
            for i in range(len(glasses) - 1):
                glass_pairs.append((glasses[i], glasses[i + 1]))

    counter = Counter(glass_pairs)
    return [
        {"glass_pair": list(pair), "count": count}
        for pair, count in counter.most_common(20)
    ]
