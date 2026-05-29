"""Unit tests for Zemax protocol interfaces."""

from __future__ import annotations

from typing import Any

import pytest

from opticcopilot.core.protocols import (
    ZemaxAnalysisProtocol,
    ZemaxConnectionProtocol,
    ZemaxOptimizationProtocol,
    ZemaxSystemProtocol,
)


class MockConnection:
    """Mock implementing ZemaxConnectionProtocol."""

    def __init__(self) -> None:
        self._connected = False

    def connect(self, mode: str) -> None:
        self._connected = True

    def disconnect(self) -> None:
        self._connected = False

    @property
    def is_connected(self) -> bool:
        return self._connected

    @property
    def primary_system(self) -> Any:
        return "mock_system"


class MockSystem:
    """Mock implementing ZemaxSystemProtocol."""

    def new_system(self) -> Any:
        return "new_system"

    def open_system(self, path: str) -> Any:
        return f"opened_{path}"

    def save_system(self, path: str) -> None:
        pass

    def close_system(self) -> None:
        pass


class MockAnalysis:
    """Mock implementing ZemaxAnalysisProtocol."""

    def run_mtf(
        self,
        system: Any,
        field: int | None = None,
        wavelength: int | None = None,
        sampling: str = "medium",
    ) -> Any:
        return "mtf_result"

    def run_spot_diagram(
        self,
        system: Any,
        field: int | None = None,
        wavelength: int | None = None,
        reference: str = "centroid",
    ) -> Any:
        return "spot_result"

    def run_ray_fan(
        self,
        system: Any,
        field: int | None = None,
        wavelength: int | None = None,
        fans: str = "both",
    ) -> Any:
        return "ray_fan_result"


class MockOptimization:
    """Mock implementing ZemaxOptimizationProtocol."""

    def run_local_optimization(
        self,
        system: Any,
        merit_function: Any = None,
        cycles: str = "5",
        auto_update: bool = True,
    ) -> Any:
        return "local_opt_result"

    def run_hammer_optimization(
        self,
        system: Any,
        merit_function: Any = None,
        max_time: int = 300,
        target_merit: float | None = None,
    ) -> Any:
        return "hammer_opt_result"


class TestZemaxConnectionProtocol:
    """Tests for ZemaxConnectionProtocol."""

    def test_runtime_checkable(self) -> None:
        """Verify protocol is runtime checkable."""
        assert isinstance(MockConnection(), ZemaxConnectionProtocol)

    def test_connection_flow(self) -> None:
        """Test connect/disconnect cycle."""
        conn = MockConnection()
        assert conn.is_connected is False

        conn.connect("standalone")
        assert conn.is_connected is True

        conn.disconnect()
        assert conn.is_connected is False

    def test_primary_system_property(self) -> None:
        """Test primary_system returns system object."""
        conn = MockConnection()
        conn.connect("standalone")
        assert conn.primary_system == "mock_system"


class TestZemaxSystemProtocol:
    """Tests for ZemaxSystemProtocol."""

    def test_runtime_checkable(self) -> None:
        """Verify protocol is runtime checkable."""
        assert isinstance(MockSystem(), ZemaxSystemProtocol)

    def test_new_system(self) -> None:
        """Test new_system returns system."""
        sys = MockSystem()
        result = sys.new_system()
        assert result == "new_system"

    def test_open_system(self) -> None:
        """Test open_system loads file."""
        sys = MockSystem()
        result = sys.open_system("/path/to/lens.zmx")
        assert result == "opened_/path/to/lens.zmx"

    def test_save_and_close(self) -> None:
        """Test save and close don't raise."""
        sys = MockSystem()
        sys.save_system("/path/to/save.zmx")  # Should not raise
        sys.close_system()  # Should not raise


class TestZemaxAnalysisProtocol:
    """Tests for ZemaxAnalysisProtocol."""

    def test_runtime_checkable(self) -> None:
        """Verify protocol is runtime checkable."""
        assert isinstance(MockAnalysis(), ZemaxAnalysisProtocol)

    def test_run_mtf(self) -> None:
        """Test MTF analysis call."""
        analysis = MockAnalysis()
        result = analysis.run_mtf("system")
        assert result == "mtf_result"

    def test_run_mtf_with_params(self) -> None:
        """Test MTF with custom parameters."""
        analysis = MockAnalysis()
        result = analysis.run_mtf("system", field=1, sampling="high")
        assert result == "mtf_result"

    def test_run_spot_diagram(self) -> None:
        """Test spot diagram call."""
        analysis = MockAnalysis()
        result = analysis.run_spot_diagram("system")
        assert result == "spot_result"

    def test_run_spot_diagram_with_params(self) -> None:
        """Test spot diagram with custom parameters."""
        analysis = MockAnalysis()
        result = analysis.run_spot_diagram("system", field=2, reference="chief_ray")
        assert result == "spot_result"

    def test_run_ray_fan(self) -> None:
        """Test ray fan call."""
        analysis = MockAnalysis()
        result = analysis.run_ray_fan("system")
        assert result == "ray_fan_result"


class TestZemaxOptimizationProtocol:
    """Tests for ZemaxOptimizationProtocol."""

    def test_runtime_checkable(self) -> None:
        """Verify protocol is runtime checkable."""
        assert isinstance(MockOptimization(), ZemaxOptimizationProtocol)

    def test_local_optimization(self) -> None:
        """Test local optimization call."""
        opt = MockOptimization()
        result = opt.run_local_optimization("system")
        assert result == "local_opt_result"

    def test_local_optimization_with_merit(self) -> None:
        """Test local optimization with custom merit function."""
        opt = MockOptimization()
        merit = {"operands": [], "targets": {}, "weights": {}}
        result = opt.run_local_optimization("system", merit_function=merit, cycles="10")
        assert result == "local_opt_result"

    def test_hammer_optimization(self) -> None:
        """Test hammer optimization call."""
        opt = MockOptimization()
        result = opt.run_hammer_optimization("system")
        assert result == "hammer_opt_result"

    def test_hammer_optimization_with_params(self) -> None:
        """Test hammer with custom parameters."""
        opt = MockOptimization()
        result = opt.run_hammer_optimization("system", max_time=600, target_merit=1.0)
        assert result == "hammer_opt_result"


class TestNonImplementingClass:
    """Verify classes that don't implement protocol fail check."""

    def test_non_implementing_class(self) -> None:
        """A class missing required methods should not satisfy protocol."""

        class IncompleteConnection:
            def connect(self, mode: str) -> None:
                pass

            @property
            def is_connected(self) -> bool:
                return True

            # Missing: disconnect, primary_system

        obj = IncompleteConnection()
        assert not isinstance(obj, ZemaxConnectionProtocol)
        # Note: Due to structural subtyping, this might still pass if the
        # protocol uses only a subset. The key test is that classes missing
        # required properties definitely fail.