"""Unit tests for optical domain types."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

import pytest
from pydantic import ValidationError

from opticcopilot.core.types import (
    AnalysisResult,
    LensSurface,
    MeritFunctionConfig,
    MTFResult,
    OpticalSystem,
    OptimizationResult,
    SpotDiagramResult,
)


class TestLensSurface:
    """Tests for LensSurface model."""

    def test_minimal_surface(self) -> None:
        """Create surface with only required fields."""
        s = LensSurface(
            curvature_radius=Decimal("100.0"),
            thickness=Decimal("5.0"),
            material="N-BK7",
            semi_diameter=Decimal("12.5"),
        )
        assert s.curvature_radius == Decimal("100.0")
        assert s.thickness == Decimal("5.0")
        assert s.material == "N-BK7"
        assert s.semi_diameter == Decimal("12.5")
        assert s.conic == Decimal("0")
        assert s.asphere_terms == []
        assert s.comment == ""

    def test_full_surface(self) -> None:
        """Create surface with all optional fields."""
        s = LensSurface(
            curvature_radius=Decimal("50.0"),
            thickness=Decimal("3.0"),
            material="FusedSilica",
            semi_diameter=Decimal("10.0"),
            conic=Decimal("-1.0"),
            asphere_terms=[Decimal("0.001"), Decimal("-0.0001")],
            comment="Aspheric element",
        )
        assert s.conic == Decimal("-1.0")
        assert s.asphere_terms == [Decimal("0.001"), Decimal("-0.0001")]
        assert s.comment == "Aspheric element"

    def test_decimal_precision(self) -> None:
        """Verify Decimal is used (not float)."""
        s = LensSurface(
            curvature_radius=Decimal("100.123456789"),
            thickness=Decimal("5.987654321"),
            material="N-BK7",
            semi_diameter=Decimal("12.5"),
        )
        # Decimal preserves full precision
        assert s.curvature_radius == Decimal("100.123456789")
        assert s.thickness == Decimal("5.987654321")

    def test_validation_error_on_invalid(self) -> None:
        """Reject invalid data."""
        with pytest.raises(ValidationError):
            LensSurface(
                curvature_radius="not_a_number",  # type: ignore
                thickness=Decimal("5.0"),
                material="N-BK7",
                semi_diameter=Decimal("12.5"),
            )


class TestOpticalSystem:
    """Tests for OpticalSystem model."""

    def test_minimal_system(self) -> None:
        """Create system with required fields only."""
        sys = OpticalSystem(
            name="Test Lens",
            surfaces=[],
            wavelengths=[0.55],
            fields=[(0.0, 0.0, 1.0)],
            aperture={"type": "entrance_pupil", "value": 20.0},
        )
        assert sys.name == "Test Lens"
        assert sys.surfaces == []
        assert sys.wavelengths == [0.55]
        assert sys.fields == [(0.0, 0.0, 1.0)]
        assert sys.aperture["type"] == "entrance_pupil"

    def test_multi_element_system(self) -> None:
        """Create multi-element lens system."""
        surfaces = [
            LensSurface(
                curvature_radius=Decimal("50.0"),
                thickness=Decimal("5.0"),
                material="N-BK7",
                semi_diameter=Decimal("12.5"),
            ),
            LensSurface(
                curvature_radius=Decimal("-50.0"),
                thickness=Decimal("100.0"),
                material="AIR",
                semi_diameter=Decimal("12.5"),
            ),
            LensSurface(
                curvature_radius=Decimal("0"),  # Plano surface
                thickness=Decimal("0.0"),
                material="IMAGE",
                semi_diameter=Decimal("12.5"),
            ),
        ]
        sys = OpticalSystem(
            name="Doublet",
            surfaces=surfaces,
            wavelengths=[0.486, 0.587, 0.656],
            fields=[(0.0, 0.0, 1.0), (5.0, 0.0, 1.0)],
            aperture={"type": "entrance_pupil", "value": 20.0},
        )
        assert len(sys.surfaces) == 3
        assert sys.surfaces[0].material == "N-BK7"
        assert sys.surfaces[1].material == "AIR"


class TestAnalysisResult:
    """Tests for AnalysisResult and subclasses."""

    def test_mtf_result(self) -> None:
        """Create MTF result."""
        result = MTFResult(
            analysis_type="MTF",
            data={"raw": "data"},
            timestamp=datetime.now(),
            system_name="Test",
            frequencies=[10.0, 20.0, 30.0],
            mtf_values={"tangential": [0.8, 0.5, 0.2], "sagittal": [0.9, 0.6, 0.3]},
            field_data={"field_1": {"mtf_avg": 0.5}},
        )
        assert result.analysis_type == "MTF"
        assert result.frequencies == [10.0, 20.0, 30.0]
        assert result.mtf_values["tangential"] == [0.8, 0.5, 0.2]

    def test_spot_diagram_result(self) -> None:
        """Create spot diagram result."""
        result = SpotDiagramResult(
            analysis_type="SpotDiagram",
            data={"raw": "data"},
            timestamp=datetime.now(),
            system_name="Test",
            coordinates={"field_1": {"x": [0.1, 0.2], "y": [0.05, 0.15]}},
            rms_radius={"field_1": 0.15},
            geo_radius={"field_1": 0.25},
            field_positions=[(0, 0), (5, 0)],
        )
        assert result.analysis_type == "SpotDiagram"
        assert result.rms_radius["field_1"] == 0.15
        assert result.geo_radius["field_1"] == 0.25


class TestMeritFunctionConfig:
    """Tests for MeritFunctionConfig."""

    def test_minimal_config(self) -> None:
        """Create config with required fields."""
        config = MeritFunctionConfig(
            operands=[{"type": "EFFL", "target": 50.0, "weight": 1.0}],
            targets={},
            weights={},
        )
        assert len(config.operands) == 1
        assert config.operands[0]["type"] == "EFFL"

    def test_full_config(self) -> None:
        """Create config with all fields."""
        config = MeritFunctionConfig(
            operands=[
                {"type": "EFFL", "target": 50.0, "weight": 1.0},
                {"type": "CONF", "target": 0.0, "weight": 0.5},
            ],
            targets={"0": 50.0, "1": 0.0},
            weights={"0": 1.0, "1": 0.5},
        )
        assert config.targets["0"] == 50.0
        assert config.weights["1"] == 0.5


class TestOptimizationResult:
    """Tests for OptimizationResult."""

    def test_improved_optimization(self) -> None:
        """Create successful optimization result."""
        result = OptimizationResult(
            initial_merit=10.5,
            final_merit=3.2,
            iterations=25,
            improved=True,
        )
        assert result.initial_merit == 10.5
        assert result.final_merit == 3.2
        assert result.improved is True

    def test_failed_optimization(self) -> None:
        """Create optimization that didn't improve."""
        result = OptimizationResult(
            initial_merit=5.0,
            final_merit=5.1,  # Slightly worse
            iterations=10,
            improved=False,
        )
        assert result.improved is False


# Verification command test
def test_verification_command() -> None:
    """Run the exact verification from the task."""
    s = LensSurface(
        curvature_radius=Decimal("100.0"),
        thickness=Decimal("5.0"),
        material="N-BK7",
        semi_diameter=Decimal("12.5"),
    )
    # Should not raise, should print properly
    output = str(s)
    assert "curvature_radius=Decimal('100.0')" in output
    assert "N-BK7" in output