"""Protocol interfaces for Zemax ZOS-API operations."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

if TYPE_CHECKING:

    from opticcopilot.core.types import (
        AnalysisResult,
        KnowledgeEntry,
        KnowledgeQueryResult,
        MeritFunctionConfig,
        MTFResult,
        OptimizationResult,
        SpotDiagramResult,
    )
    from opticcopilot.tools.schemas import ToolResult


@runtime_checkable
class ZemaxConnectionProtocol(Protocol):
    """Protocol for Zemax connection management.

    Implementors must provide:
        - connect(mode: str) -> None: Establish connection to Zemax
        - disconnect() -> None: Close connection gracefully
        - is_connected: bool: Current connection status
        - primary_system: Any: Access to primary optical system
    """

    def connect(self, mode: str) -> None:
        """Connect to Zemax OpticStudio.

        Args:
            mode: Connection mode ("standalone", "full", etc.).
        """
        ...

    def disconnect(self) -> None:
        """Disconnect from Zemax OpticStudio."""
        ...

    @property
    def is_connected(self) -> bool:
        """Return True if currently connected to Zemax."""
        ...

    @property
    def primary_system(self) -> Any:
        """Return the primary system interface."""
        ...


@runtime_checkable
class ZemaxSystemProtocol(Protocol):
    """Protocol for optical system file operations.

    Implementors must provide:
        - new_system() -> Any: Create new empty system
        - open_system(path: str) -> Any: Load system from file
        - save_system(path: str) -> None: Persist current system
        - close_system() -> None: Close current system without saving
    """

    def new_system(self) -> Any:
        """Create a new empty optical system.

        Returns:
            New system interface instance.
        """
        ...

    def open_system(self, path: str) -> Any:
        """Open an existing optical system file.

        Args:
            path: Path to .zmx file.

        Returns:
            Opened system interface instance.
        """
        ...

    def save_system(self, path: str) -> None:
        """Save current system to file.

        Args:
            path: Destination path for .zmx file.
        """
        ...

    def close_system(self) -> None:
        """Close current system without saving."""
        ...


@runtime_checkable
class ZemaxAnalysisProtocol(Protocol):
    """Protocol for Zemax analyses.

    Implementors must provide:
        - run_mtf(system: Any, ...) -> MTFResult
        - run_spot_diagram(system: Any, ...) -> SpotDiagramResult
        - run_ray_fan(system: Any, ...) -> AnalysisResult
    """

    def run_mtf(
        self,
        system: Any,
        field: int | None = None,
        wavelength: int | None = None,
        sampling: str = "medium",
    ) -> MTFResult:
        """Run MTF analysis.

        Args:
            system: Optical system interface.
            field: Field point index (None = all fields).
            wavelength: Wavelength index (None = all).
            sampling: Sampling quality ("fast", "medium", "high").

        Returns:
            MTFResult with modulation transfer data.
        """
        ...

    def run_spot_diagram(
        self,
        system: Any,
        field: int | None = None,
        wavelength: int | None = None,
        reference: str = "centroid",
    ) -> SpotDiagramResult:
        """Run spot diagram analysis.

        Args:
            system: Optical system interface.
            field: Field point index (None = all fields).
            wavelength: Wavelength index (None = all).
            reference: Reference point ("centroid" or "chief_ray").

        Returns:
            SpotDiagramResult with ray intersection data.
        """
        ...

    def run_ray_fan(
        self,
        system: Any,
        field: int | None = None,
        wavelength: int | None = None,
        fans: str = "both",
    ) -> AnalysisResult:
        """Run ray fan analysis.

        Args:
            system: Optical system interface.
            field: Field point index (None = all fields).
            wavelength: Wavelength index (None = all).
            fans: Which fans to compute ("tangential", "sagittal", "both").

        Returns:
            AnalysisResult with ray error data.
        """
        ...


@runtime_checkable
class ZemaxOptimizationProtocol(Protocol):
    """Protocol for Zemax optimization operations.

    Implementors must provide:
        - run_local_optimization(system: Any, ...) -> ToolResult[OptimizationResult]
        - run_hammer_optimization(system: Any, ...) -> ToolResult[OptimizationResult]
    """

    def run_local_optimization(
        self,
        system: Any,
        merit_function: MeritFunctionConfig | None = None,
        cycles: str = "5",
        auto_update: bool = True,
    ) -> ToolResult[OptimizationResult]:
        """Run local (Damped Least Squares) optimization.

        Args:
            system: Optical system interface.
            merit_function: Custom merit function config (None = use system default).
            cycles: Number of cycles ("1", "5", "10", etc.).
            auto_update: Whether to update system after each cycle.

        Returns:
            ToolResult containing OptimizationResult with merit function history.
        """
        ...

    def run_hammer_optimization(
        self,
        system: Any,
        merit_function: MeritFunctionConfig | None = None,
        max_time: int = 300,
        target_merit: float | None = None,
    ) -> ToolResult[OptimizationResult]:
        """Run Hammer (global) optimization.

        Args:
            system: Optical system interface.
            merit_function: Custom merit function config (None = use system default).
            max_time: Maximum runtime in seconds.
            target_merit: Stop early if merit falls below this value.

        Returns:
            ToolResult containing OptimizationResult with optimization results.
        """
        ...


@runtime_checkable
class KnowledgeStoreProtocol(Protocol):
    """Protocol for knowledge base storage and retrieval.

    Implementors must provide:
        - search(query: str, n_results: int) -> KnowledgeQueryResult
        - ingest(entries: list[KnowledgeEntry]) -> int
        - delete(entry_id: str) -> bool
        - count() -> int
    """

    def search(self, query: str, n_results: int = 5) -> KnowledgeQueryResult:
        """Search the knowledge base.

        Args:
            query: Search query string.
            n_results: Maximum number of results to return.

        Returns:
            KnowledgeQueryResult with matching entries.
        """
        ...

    def ingest(self, entries: list[KnowledgeEntry]) -> int:
        """Ingest knowledge entries into the store.

        Args:
            entries: List of KnowledgeEntry instances to store.

        Returns:
            Number of entries successfully ingested.
        """
        ...

    def delete(self, entry_id: str) -> bool:
        """Delete a knowledge entry by ID.

        Args:
            entry_id: Unique identifier of the entry to delete.

        Returns:
            True if deletion succeeded, False otherwise.
        """
        ...

    def count(self) -> int:
        """Return the total number of entries in the store.

        Returns:
            Total entry count.
        """
        ...
