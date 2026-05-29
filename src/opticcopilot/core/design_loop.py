"""Design Loop Controller — manages the iterative design-refine-analyze cycle.

Each iteration flows through a fixed state machine:
    PLANNING → BUILDING → OPTIMIZING → ANALYZING → REFINING → (next iteration | terminal)

The loop exits early when all specified performance targets are met, or fails
when the maximum number of iterations is exhausted without meeting targets.
"""

from __future__ import annotations

from enum import Enum
from typing import Any

import structlog

logger = structlog.get_logger(__name__)


class LoopState(Enum):
    """States of the design-loop state machine.

    Terminal states: COMPLETE, FAILED.
    """

    PLANNING = "planning"
    BUILDING = "building"
    OPTIMIZING = "optimizing"
    ANALYZING = "analyzing"
    REFINING = "refining"
    COMPLETE = "complete"
    FAILED = "failed"

    def is_terminal(self) -> bool:
        """Return True if this state is terminal (no further transitions)."""
        return self in (LoopState.COMPLETE, LoopState.FAILED)


class DesignLoop:
    """Controls the iterative optical design-refine-analyze cycle.

    The loop progresses through states in a fixed order. After each full
    cycle (PLANNING through REFINING) the iteration counter is incremented.
    When the configured performance targets are met the loop transitions
    to COMPLETE; when max_iterations is exceeded without meeting targets
    it transitions to FAILED.

    Args:
        max_iterations: Maximum number of full design cycles (default: 5).
        targets: Dict of performance targets keyed by metric name.
            Supported keys:
                - ``mtf_target``: minimum MTF value (0.0–1.0).
                - ``distortion_limit``: maximum distortion percentage.
                - ``cra_max``: maximum chief-ray angle in degrees.

    Example:
        >>> loop = DesignLoop(max_iterations=3, targets={"mtf_target": 0.5})
        >>> loop.start()
        >>> while not loop.state.is_terminal():
        ...     loop.next_state()
        ...     # … perform work for current state …
        ...     metrics = mtf_result  # from real Zemax analysis
        ...     if loop.state == LoopState.ANALYZING:
        ...         loop.check_targets(metrics)
        ...     loop.record_iteration(metrics)
    """

    def __init__(
        self,
        max_iterations: int = 5,
        targets: dict[str, float] | None = None,
    ) -> None:
        if max_iterations < 1:
            raise ValueError("max_iterations must be >= 1")

        self.max_iterations = max_iterations
        self.targets = targets or {}
        self.state: LoopState = LoopState.PLANNING
        self.iteration: int = 0
        self.history: list[dict[str, Any]] = []

        logger.debug(
            "design_loop_initialised",
            max_iterations=max_iterations,
            targets=self.targets,
        )

    def start(self) -> None:
        """Reset the loop to its initial state.

        Clears iteration counter and history. Sets state to PLANNING.
        """
        self.state = LoopState.PLANNING
        self.iteration = 0
        self.history.clear()
        logger.info("design_loop_started", max_iterations=self.max_iterations)

    def next_state(self) -> None:
        """Advance the state machine by one step.

        Linear transitions for non-refining states. When REFINING completes:
        increments the iteration counter. If another cycle is allowed the
        state wraps back to PLANNING; otherwise it transitions to FAILED.

        Terminal states (COMPLETE, FAILED) are no-ops.
        """
        if self.state.is_terminal():
            return

        transitions: dict[LoopState, LoopState] = {
            LoopState.PLANNING: LoopState.BUILDING,
            LoopState.BUILDING: LoopState.OPTIMIZING,
            LoopState.OPTIMIZING: LoopState.ANALYZING,
            LoopState.ANALYZING: LoopState.REFINING,
        }

        if self.state == LoopState.REFINING:
            self.iteration += 1
            if self.iteration >= self.max_iterations:
                self.state = LoopState.FAILED
                logger.warning(
                    "design_loop_failed",
                    iteration=self.iteration,
                    reason="max_iterations_exceeded",
                )
            else:
                self.state = LoopState.PLANNING
                logger.info(
                    "design_loop_new_cycle",
                    iteration=self.iteration,
                    remaining=self.max_iterations - self.iteration,
                )
        else:
            self.state = transitions[self.state]
            logger.debug("design_loop_state_change", new_state=self.state.value)

    def check_targets(self, metrics: dict[str, float]) -> bool:
        """Compare current metrics against configured targets.

        Each target key present in ``self.targets`` is evaluated against
        the corresponding value in *metrics*.  MTF is checked as a
        *lower-is-worse* metric (value must be **≥** target); distortion
        and CRA are *upper-is-worse* (value must be **≤** target).

        When **all** configured targets are met the loop transitions to
        COMPLETE and the method returns ``True``.

        Args:
            metrics: Current performance values keyed by metric name.
                Expected keys: ``"mtf"``, ``"distortion"``, ``"cra"``.

        Returns:
            ``True`` if all configured targets are met, ``False`` otherwise.
        """
        if self.state.is_terminal():
            return self.state == LoopState.COMPLETE

        if not self.targets:
            return False

        all_met = True

        if "mtf_target" in self.targets:
            mtf = metrics.get("mtf")
            if mtf is not None and mtf < self.targets["mtf_target"]:
                all_met = False

        if "distortion_limit" in self.targets:
            dist = metrics.get("distortion")
            if dist is not None and dist > self.targets["distortion_limit"]:
                all_met = False

        if "cra_max" in self.targets:
            cra = metrics.get("cra")
            if cra is not None and cra > self.targets["cra_max"]:
                all_met = False

        if all_met:
            self.state = LoopState.COMPLETE
            logger.info(
                "design_loop_complete",
                iteration=self.iteration,
                reason="targets_met",
                metrics=metrics,
            )

        return all_met

    def record_iteration(self, data: dict[str, Any]) -> None:
        """Append a snapshot of the current iteration to the history log.

        Args:
            data: Arbitrary key-value data describing this iteration
                (e.g., metrics, analysis results, state summaries).
        """
        entry = {
            "iteration": self.iteration,
            "state": self.state.value,
            **data,
        }
        self.history.append(entry)
        logger.debug("design_loop_recorded", **entry)

    def is_complete(self) -> bool:
        """Return True if the loop has reached the COMPLETE state."""
        return self.state == LoopState.COMPLETE

    def is_failed(self) -> bool:
        """Return True if the loop has reached the FAILED state."""
        return self.state == LoopState.FAILED

    def is_terminal(self) -> bool:
        """Return True if the loop is in a terminal state (COMPLETE or FAILED)."""
        return self.state.is_terminal()

    def summary(self) -> dict[str, Any]:
        """Return a summary dict with current loop status.

        Returns:
            Dict with keys ``state``, ``iteration``, ``max_iterations``,
            ``targets``, ``history_length``, and ``terminal``.
        """
        return {
            "state": self.state.value,
            "iteration": self.iteration,
            "max_iterations": self.max_iterations,
            "targets": self.targets,
            "history_length": len(self.history),
            "terminal": self.state.is_terminal(),
        }
