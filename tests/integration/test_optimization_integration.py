"""Integration tests for optimization operations against real ZOS-API."""

from __future__ import annotations

from pathlib import Path

import pytest

from opticcopilot.core.types import LensSurface, OptimizationResult
from opticcopilot.zemax.enums import ApertureType
from opticcopilot.zemax.exceptions import ZemaxSystemError
from opticcopilot.zemax.fields import set_fields
from opticcopilot.zemax.merit import add_operand, build_merit_function, clear_merit_function
from opticcopilot.zemax.optimizer import run_local_optimization
from opticcopilot.zemax.surfaces import add_surface, configure_optimization_variables, set_variable
from opticcopilot.zemax.system import set_aperture
from opticcopilot.zemax.wavelengths import set_wavelengths

pytestmark = [pytest.mark.integration, pytest.mark.windows_only]


def _build_optimizable_system(system):
    """Build a simple system with variables for optimization testing."""
    set_aperture(system, ApertureType.EntrancePupilDiameter, 20.0)
    set_wavelengths(system, [0.587])
    set_fields(system, "Angle", [(0.0, 0.0, 1.0)])

    surface = LensSurface(
        curvature_radius=50.0,
        thickness=5.0,
        material="N-BK7",
        semi_diameter=10.0,
    )
    add_surface(system, surface, position=1)
    set_variable(system, position=1, param="radius")
    set_variable(system, position=1, param="thickness")


def _load_real_optimizable_case(zemax_connection):
    """Load a real, image-forming lens case for optimization tests."""
    lens_path = Path("data/lens_cases/cooke_triplet/system.zmx").resolve()
    system = zemax_connection.open_system(str(lens_path))
    configure_optimization_variables(system, "cooke_triplet")
    build_merit_function(system, "default", constraints={"efl": 50.0})
    return system


class TestMeritFunctionBuilding:
    """Tests for merit function construction on real Zemax."""

    def test_build_merit_function_default(self, optical_system):
        """Should build a default merit function and apply it."""
        _build_optimizable_system(optical_system)
        config = build_merit_function(optical_system, "default")
        assert config is not None
        assert isinstance(config.operands, list)

    def test_build_merit_function_with_constraints(self, optical_system):
        """Should apply constraints when building merit function."""
        _build_optimizable_system(optical_system)
        config = build_merit_function(
            optical_system,
            "default",
            constraints={"efl": 50.0},
        )
        assert config is not None

    def test_add_operand(self, optical_system):
        """Should add a single operand to the merit function."""
        _build_optimizable_system(optical_system)
        clear_merit_function(optical_system)
        add_operand(optical_system, "EFFL", target=50.0, weight=1.0)

    def test_clear_merit_function(self, optical_system):
        """Should clear all operands from the merit function."""
        _build_optimizable_system(optical_system)
        build_merit_function(optical_system, "default")
        clear_merit_function(optical_system)

    def test_build_merit_function_unknown_template_raises(self, optical_system):
        """Unknown template name should raise ZemaxSystemError."""
        with pytest.raises(ZemaxSystemError, match="Merit template not found"):
            build_merit_function(optical_system, "nonexistent_template")


class TestLocalOptimization:
    """Tests for local optimization on real Zemax."""

    def test_run_local_optimization_returns_result(self, zemax_connection):
        """Should run local optimization and return an OptimizationResult."""
        system = _load_real_optimizable_case(zemax_connection)
        result = run_local_optimization(system, max_cycles=2)
        assert result.success
        assert isinstance(result.data, OptimizationResult)

    def test_optimization_result_has_expected_fields(self, zemax_connection):
        """OptimizationResult should contain all expected fields."""
        system = _load_real_optimizable_case(zemax_connection)
        result = run_local_optimization(system, max_cycles=2)
        assert result.success
        data = result.data
        assert isinstance(data, OptimizationResult)
        assert hasattr(data, "initial_merit")
        assert hasattr(data, "final_merit")
        assert hasattr(data, "iterations")
        assert hasattr(data, "improved")
        assert isinstance(data.initial_merit, float)
        assert isinstance(data.final_merit, float)
        assert isinstance(data.iterations, int)
        assert isinstance(data.improved, bool)

    def test_optimization_with_damped_least_squares(self, zemax_connection):
        """Should support Damped Least Squares algorithm."""
        system = _load_real_optimizable_case(zemax_connection)
        result = run_local_optimization(
            system,
            algorithm="damped_least_squares",
            max_cycles=2,
        )
        assert result.success
        assert isinstance(result.data, OptimizationResult)

    def test_optimization_with_orthogonal_descent(self, zemax_connection):
        """Should support Orthogonal Descent algorithm."""
        system = _load_real_optimizable_case(zemax_connection)
        result = run_local_optimization(
            system,
            algorithm="orthogonal_descent",
            max_cycles=2,
        )
        assert result.success
        assert isinstance(result.data, OptimizationResult)

    def test_invalid_initial_merit_fails_with_operand_evidence(self, optical_system):
        """A saturated real merit is invalid feedback, not a bad optimization result."""
        _build_optimizable_system(optical_system)
        build_merit_function(optical_system, "default")

        result = run_local_optimization(optical_system, max_cycles=2)

        assert not result.success
        assert "Initial merit function is invalid" in result.error["message"]
        assert result.error["details"]["merit_value"] >= 9.0e8
        assert result.error["details"]["operand_count"] > 0

    def test_optimization_invalid_algorithm_raises(self, optical_system):
        """Invalid algorithm name should raise ZemaxSystemError."""
        _build_optimizable_system(optical_system)
        result = run_local_optimization(optical_system, algorithm="invalid_algo")
        assert not result.success
        assert "Unsupported optimization algorithm" in result.error["message"]
