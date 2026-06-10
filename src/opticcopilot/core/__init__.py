"""Core domain types and protocols."""

from opticcopilot.core.logging_config import (
    bind_contextvars,
    clear_contextvars,
    setup_logging,
)

__all__ = [
    "setup_logging",
    "bind_contextvars",
    "clear_contextvars",
]
