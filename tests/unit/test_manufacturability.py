"""Manufacturability hard-constraint behavior."""

from __future__ import annotations

from opticcopilot.zemax import manufacturability


def test_min_edge_thickness_alias_expands_to_air_and_glass_limits() -> None:
    limits = manufacturability.normalize_manufacturing_limits(
        {"min_edge_thickness_mm": 0.5}
    )
    explicit = manufacturability.explicit_manufacturing_limit_keys(
        {"min_edge_thickness_mm": 0.5}
    )

    assert limits["min_edge_glass_mm"] == 0.5
    assert limits["min_edge_air_mm"] == 0.5
    assert explicit == {"min_edge_glass_mm", "min_edge_air_mm"}


def test_explicit_unavailable_operand_is_hard_violation(monkeypatch) -> None:
    class Surface:
        Radius = 50.0
        Thickness = 5.0
        SemiDiameter = 10.0
        Material = "N-BK7"

    class LDE:
        NumberOfSurfaces = 3

        def GetSurfaceAt(self, index):  # noqa: ANN001
            return Surface()

    class System:
        def __init__(self) -> None:
            self.LDE = LDE()

    def fake_evaluate(_sys, operand_type, _target):  # noqa: ANN001
        if operand_type == "MNEG":
            raise RuntimeError("operand unavailable")
        return 10.0

    monkeypatch.setattr(
        manufacturability,
        "_evaluate_boundary_operand",
        fake_evaluate,
    )

    result = manufacturability.validate_manufacturability(
        System(),
        {"min_edge_glass_mm": 0.5},
    )

    assert result["passed"] is False
    assert any(
        row.get("operand") == "MNEG"
        and row.get("status") == "unavailable"
        and row.get("explicit") is True
        for row in result["violations"]
    )


def test_default_unavailable_operand_is_evidence_not_hard_violation(monkeypatch) -> None:
    class Surface:
        Radius = 50.0
        Thickness = 5.0
        SemiDiameter = 10.0
        Material = "N-BK7"

    class LDE:
        NumberOfSurfaces = 3

        def GetSurfaceAt(self, index):  # noqa: ANN001
            return Surface()

    class System:
        def __init__(self) -> None:
            self.LDE = LDE()

    def fake_evaluate(_sys, operand_type, _target):  # noqa: ANN001
        if operand_type == "MNEG":
            raise RuntimeError("operand unavailable")
        return 10.0

    monkeypatch.setattr(
        manufacturability,
        "_evaluate_boundary_operand",
        fake_evaluate,
    )

    result = manufacturability.validate_manufacturability(System(), {})

    assert result["passed"] is True
    assert any(
        row.get("operand") == "MNEG"
        and row.get("status") == "unavailable"
        and row.get("explicit") is False
        for row in result["operand_evidence"]
    )
