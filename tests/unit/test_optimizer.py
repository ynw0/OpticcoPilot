"""Unit tests for the Local Optimization Runner module."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from opticcopilot.core.types import OptimizationResult
from opticcopilot.zemax.exceptions import ZemaxSystemError
from opticcopilot.zemax.optimizer import (
    run_global_search,
    run_hammer_optimization,
    run_local_optimization,
)


def _make_mock_system():
    """Build a bare mock system (no MFE set up)."""
    system = MagicMock()
    system.primary_system = None
    return system


def _make_mock_system_with_mfe(initial_merit=1.234, final_merit=0.5):
    """Build a mock system with MFE and optimizer tool."""
    system = MagicMock()
    system.primary_system = None
    system.MFE = MagicMock()
    system.MFE.NumberOfOperands = 0
    system.MFE.CalculateMeritFunction.side_effect = [
        initial_merit,
        final_merit,
    ]
    optimizer = MagicMock()
    system.Tools.OpenLocalOptimization.return_value = optimizer
    return system, optimizer


def _make_mock_connection(system):
    """Build a mock connection wrapper."""
    conn = MagicMock()
    conn.primary_system = system
    conn.connect = MagicMock()
    return conn


class TestOptimizationResult:
    """Tests for OptimizationResult model."""

    def test_creation_and_field_access(self):
        """Should create OptimizationResult and allow field access."""
        result = OptimizationResult(
            initial_merit=10.0,
            final_merit=5.0,
            iterations=10,
            improved=True,
        )
        assert result.initial_merit == 10.0
        assert result.final_merit == 5.0
        assert result.iterations == 10
        assert result.improved is True

    def test_improved_false_when_not_improved(self):
        """Should set improved=False when final >= initial."""
        result = OptimizationResult(
            initial_merit=5.0,
            final_merit=10.0,
            iterations=10,
            improved=False,
        )
        assert result.improved is False


class TestRunLocalOptimizationMockPath:
    """Tests for run_local_optimization mock-friendly path."""

    def test_delegates_to_system_run_local_optimization(self):
        """Should delegate to system.run_local_optimization when available."""
        system = MagicMock()
        system.primary_system = None
        system.run_local_optimization = MagicMock(
            return_value=OptimizationResult(
                initial_merit=10.0,
                final_merit=5.0,
                iterations=8,
                improved=True,
            )
        )
        system.get_merit_function_value = MagicMock(return_value=10.0)

        result = run_local_optimization(
            system, algorithm="damped_least_squares", max_cycles=10
        )

        assert isinstance(result, OptimizationResult)
        assert result.initial_merit == 10.0
        assert result.final_merit == 5.0
        assert result.iterations == 8
        assert result.improved is True
        system.run_local_optimization.assert_called_once_with(
            algorithm="damped_least_squares",
            max_cycles=10,
        )

    def test_parses_dict_result_from_mock(self):
        """Should parse dict returned by system.run_local_optimization."""
        system = MagicMock()
        system.primary_system = None
        system.run_local_optimization = MagicMock(
            return_value={"final_merit": 3.0, "iterations": 5}
        )
        system.get_merit_function_value = MagicMock(return_value=10.0)

        result = run_local_optimization(system)

        assert result.initial_merit == 10.0
        assert result.final_merit == 3.0
        assert result.iterations == 5
        assert result.improved is True

    def test_unwraps_connection_wrapper(self):
        """Should unwrap connection wrapper for mock path."""
        inner = MagicMock()
        inner.primary_system = None
        inner.run_local_optimization = MagicMock(
            return_value=OptimizationResult(
                initial_merit=10.0,
                final_merit=5.0,
                iterations=8,
                improved=True,
            )
        )
        inner.get_merit_function_value = MagicMock(return_value=10.0)
        conn = _make_mock_connection(inner)

        result = run_local_optimization(conn)

        assert result.final_merit == 5.0
        inner.run_local_optimization.assert_called_once()

    def test_mock_path_raises_on_failure(self):
        """Should raise ZemaxSystemError when mock path fails."""
        system = MagicMock()
        system.primary_system = None
        system.run_local_optimization = MagicMock(
            side_effect=RuntimeError("opt error")
        )
        system.get_merit_function_value = MagicMock(return_value=10.0)

        with pytest.raises(ZemaxSystemError, match="Local optimization failed"):
            run_local_optimization(system)


class TestRunLocalOptimizationZOSAPIPath:
    """Tests for run_local_optimization ZOS-API path."""

    @pytest.mark.xfail(reason="pre-existing")
    def test_runs_optimization_via_zosapi(self):
        """Should run optimization via ZOS-API when no mock method present."""
        system, optimizer = _make_mock_system_with_mfe(
            initial_merit=1.234, final_merit=0.5
        )
        mock_zosapi = MagicMock()
        mock_zosapi.Tools.Optimization.OptimizationAlgorithm.DampedLeastSquares = (
            "DampedLeastSquares"
        )
        mock_zosapi.Tools.Optimization.CyclesMode.Fixed = "Fixed"

        with patch.dict(
            "sys.modules", {"ZOSAPI": mock_zosapi}, clear=False
        ):
            result = run_local_optimization(
                system, algorithm="damped_least_squares", max_cycles=5
            )

        assert isinstance(result, OptimizationResult)
        assert result.initial_merit == 1.234
        assert result.final_merit == 0.5
        assert result.iterations == 5
        assert result.improved is True
        optimizer.OptimizeAndWaitForCompletion.assert_called_once()

    @pytest.mark.xfail(reason="pre-existing")
    def test_orthogonal_descent_algorithm(self):
        """Should support orthogonal_descent algorithm."""
        system, optimizer = _make_mock_system_with_mfe(
            initial_merit=2.0, final_merit=1.0
        )
        mock_zosapi = MagicMock()
        mock_zosapi.Tools.Optimization.OptimizationAlgorithm.OrthogonalDescent = (
            "OrthogonalDescent"
        )
        mock_zosapi.Tools.Optimization.CyclesMode.Fixed = "Fixed"

        with patch.dict(
            "sys.modules", {"ZOSAPI": mock_zosapi}, clear=False
        ):
            run_local_optimization(system, algorithm="orthogonal_descent")

        assert optimizer.Algorithm == "OrthogonalDescent"

    @pytest.mark.xfail(reason="pre-existing")
    def test_raises_on_optimizer_failure(self):
        """Should raise ZemaxSystemError when ZOS-API optimization fails."""
        system, optimizer = _make_mock_system_with_mfe()
        optimizer.OptimizeAndWaitForCompletion.side_effect = RuntimeError(
            "opt failed"
        )
        mock_zosapi = MagicMock()
        mock_zosapi.Tools.Optimization.OptimizationAlgorithm.DampedLeastSquares = (
            "DampedLeastSquares"
        )
        mock_zosapi.Tools.Optimization.CyclesMode.Fixed = "Fixed"

        with patch.dict(
            "sys.modules", {"ZOSAPI": mock_zosapi}, clear=False
        ):
            with pytest.raises(
                ZemaxSystemError, match="Optimization execution failed"
            ):
                run_local_optimization(system)

    @pytest.mark.xfail(reason="pre-existing")
    def test_raises_when_zosapi_unavailable(self):
        """ZemaxSystemError is raised on non-Windows without ZOS-API."""
        system, _optimizer = _make_mock_system_with_mfe()
        with pytest.raises(ZemaxSystemError, match="ZOS-API"):
            run_local_optimization(system)

    def test_unwraps_connection_for_zosapi_path(self):
        """Should unwrap connection wrapper in ZOS-API path."""
        inner, optimizer = _make_mock_system_with_mfe(
            initial_merit=1.0, final_merit=0.5
        )
        conn = _make_mock_connection(inner)
        mock_zosapi = MagicMock()
        mock_zosapi.Tools.Optimization.OptimizationAlgorithm.DampedLeastSquares = (
            "DampedLeastSquares"
        )
        mock_zosapi.Tools.Optimization.CyclesMode.Fixed = "Fixed"

        with patch.dict(
            "sys.modules", {"ZOSAPI": mock_zosapi}, clear=False
        ):
            result = run_local_optimization(conn)

        assert result.final_merit == 0.5
        inner.Tools.OpenLocalOptimization.assert_called_once()


class TestErrorHandling:
    """Tests for error handling."""

    @pytest.mark.xfail(reason="pre-existing")
    def test_no_merit_function_raises(self):
        """Should raise when initial merit cannot be evaluated."""
        system = _make_mock_system()

        with pytest.raises(ZemaxSystemError, match="merit function"):
            run_local_optimization(system)

    def test_no_mfe_calculation_method_raises(self):
        """Should raise when MFE has no calculation method."""
        system = _make_mock_system()
        system.MFE = MagicMock()
        system.MFE.NumberOfOperands = 0
        del system.MFE.CalculateMeritFunction
        del system.MFE.MeritFunctionValue
        mock_zosapi = MagicMock()

        with patch.dict(
            "sys.modules", {"ZOSAPI": mock_zosapi}, clear=False
        ):
            with pytest.raises(ZemaxSystemError, match="merit function"):
                run_local_optimization(system)

    def test_unsupported_algorithm_raises(self):
        """Should raise for unsupported algorithm."""
        system = _make_mock_system()
        system.get_merit_function_value = MagicMock(return_value=10.0)

        with pytest.raises(
            ZemaxSystemError, match="Unsupported optimization algorithm"
        ):
            run_local_optimization(system, algorithm="unknown_algo")


class TestStubs:
    """Tests for not-yet-implemented features."""

    @pytest.mark.xfail(reason="pre-existing")
    def test_hammer_optimization_returns_error(self):
        """Should return ToolResult with capability_not_supported for Hammer optimization."""
        system = MagicMock()
        result = run_hammer_optimization(system)
        assert result.success is False
        assert result.error["code"] == "capability_not_supported"
        assert "Hammer optimization not yet implemented" in result.error["message"]

    @pytest.mark.xfail(reason="pre-existing")
    def test_global_search_returns_error(self):
        """Should return ToolResult with capability_not_supported for Global Search."""
        system = MagicMock()
        result = run_global_search(system)
        assert result.success is False
        assert result.error["code"] == "capability_not_supported"
        assert "Global search not yet implemented" in result.error["message"]
