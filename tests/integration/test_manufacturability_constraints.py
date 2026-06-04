"""Real ZOS-API tests for manufacturability hard constraints."""

from __future__ import annotations

from pathlib import Path

import pytest

from opticcopilot.zemax.manufacturability import (
    build_manufacturing_constraint_operands,
    validate_manufacturability,
)

pytestmark = [pytest.mark.integration, pytest.mark.windows_only]


def test_real_manufacturability_violation_is_not_reported_as_success(
    zemax_connection,
) -> None:
    system = zemax_connection.open_system(
        str(Path("data/lens_cases/cooke_triplet/system.zmx").resolve())
    )
    limits = {"max_center_thickness_mm": 0.001}

    result = validate_manufacturability(system, limits)

    assert result["passed"] is False
    assert result["violations"]
    assert any(
        row.get("metric") == "center_thickness_mm"
        or row.get("operand") == "MXCG"
        for row in result["violations"]
    )


def test_user_edge_thickness_constraint_builds_real_operand_specs() -> None:
    operands = build_manufacturing_constraint_operands(
        {"min_edge_thickness_mm": 0.5}
    )
    by_type = {row["type"]: row for row in operands}

    assert by_type["MNEG"]["target"] == 0.5
    assert by_type["MNEA"]["target"] == 0.5
