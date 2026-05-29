"""Integration tests for optimization operations against real ZOS-API."""

from __future__ import annotations

import pytest

from opticcopilot.core.types import LensSurface, OptimizationResult
from opticcopilot.zemax.enums import ApertureType
from opticcopilot.zemax.exceptions import ZemaxSystemError
from opticcopilot.zemax.fields import set_fields
from opticcopilot.zemax.merit import add_operand, build_merit_function, clear_merit_function
from opticcopilot.zemax.optimizer import run_local_optimization
from opticcopilot.zemax.surfaces import add_surface, set_variable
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

    def test_run_local_optimization_returns_result(self, optical_system):
        """Should run local optimization and return an OptimizationResult."""
        _build_optimizable_system(optical_system)
        build_merit_function(optical_system, "default")
        result = run_local_optimization(optical_system, max_cycles=2)
        assert isinstance(result, OptimizationResult)

    def test_optimization_result_has_expected_fields(self, optical_system):
        """OptimizationResult should contain all expected fields."""
        _build_optimizable_system(optical_system)
        build_merit_function(optical_system, "default")
        result = run_local_optimization(optical_system, max_cycles=2)
        assert hasattr(result, "initial_merit")
        assert hasattr(result, "final_merit")
        assert hasattr(result, "iterations")
        assert hasattr(result, "improved")
        assert isinstance(result.initial_merit, float)
        assert isinstance(result.final_merit, float)
        assert isinstance(result.iterations, int)
        assert isinstance(result.improved, bool)

    def test_optimization_with_damped_least_squares(self, optical_system):
        """Should support Damped Least Squares algorithm."""
        _build_optimizable_system(optical_system)
        build_merit_function(optical_system, "default")
        result = run_local_optimization(
            optical_system,
            algorithm="damped_least_squares",
            max_cycles=2,
        )
        assert isinstance(result, OptimizationResult)

    def test_optimization_with_orthogonal_descent(self, optical_system):
        """Should support Orthogonal Descent algorithm."""
        _build_optimizable_system(optical_system)
        build_merit_function(optical_system, "default")
        result = run_local_optimization(
            optical_system,
            algorithm="orthogonal_descent",
            max_cycles=2,
        )
        assert isinstance(result, OptimizationResult)

    def test_optimization_invalid_algorithm_raises(self, optical_system):
        """Invalid algorithm name should raise ZemaxSystemError."""
        _build_optimizable_system(optical_system)
        with pytest.raises(ZemaxSystemError, match="Unsupported optimization algorithm"):
            run_local_optimization(optical_system, algorithm="invalid_algo")
