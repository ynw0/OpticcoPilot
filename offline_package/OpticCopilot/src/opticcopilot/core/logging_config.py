"""Structured logging configuration using structlog."""

from __future__ import annotations

import logging
import sys
from typing import Any

import structlog

# Re-export for public API
from structlog.contextvars import bind_contextvars, clear_contextvars  # noqa: F401
from structlog.typing import EventDict, WrappedLogger


def setup_logging(environment: str, log_level: str | None = None) -> None:
    """Configure structlog for the given environment.

    Args:
        environment: One of "development", "production", or "test"
        log_level: Override log level (defaults based on environment)
    """
    _configure_stdlib_logging(environment, log_level)
    _configure_structlog(environment, log_level)


def _configure_stdlib_logging(environment: str, log_level: str | None) -> None:
    """Configure stdlib logging as the backend for structlog."""
    if log_level is None:
        log_level = _default_log_level(environment)

    _configure_stream_encoding(sys.stdout)

    logging.basicConfig(
        format="%(message)s",
        stream=sys.stdout,
        level=getattr(logging, log_level.upper()),
    )

    # Ensure third-party libraries don't spam logs
    for logger_name in ["urllib3", "requests", "charset_normalizer"]:
        logging.getLogger(logger_name).setLevel(logging.WARNING)


def _default_log_level(environment: str) -> str:
    """Return default log level for environment."""
    return {
        "development": "DEBUG",
        "production": "INFO",
        "test": "WARNING",
    }.get(environment, "INFO")


def _configure_stream_encoding(stream: Any) -> None:
    """Prefer UTF-8 logs on Windows consoles without failing on legacy code pages."""
    reconfigure = getattr(stream, "reconfigure", None)
    if callable(reconfigure):
        reconfigure(encoding="utf-8", errors="replace")


def _configure_structlog(environment: str, log_level: str | None) -> None:
    """Configure structlog processors and renderers."""
    processors: list[Any] = [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_log_level,
        structlog.stdlib.add_logger_name,
        structlog.stdlib.PositionalArgumentsFormatter(),
        _add_timestamp,
        structlog.processors.StackInfoRenderer(),
        structlog.processors.UnicodeDecoder(),
    ]

    if environment == "development":
        processors.append(structlog.dev.ConsoleRenderer(colors=True))
    elif environment == "production":
        processors.append(structlog.processors.JSONRenderer())
    else:  # test
        processors.append(structlog.dev.ConsoleRenderer(colors=False))

    structlog.configure(
        processors=processors,
        wrapper_class=structlog.stdlib.BoundLogger,
        context_class=dict,
        logger_factory=structlog.stdlib.LoggerFactory(),
        cache_logger_on_first_use=True,
    )


def _add_timestamp(logger: WrappedLogger, method_name: str, event_dict: EventDict) -> EventDict:
    """Add ISO timestamp to log entries."""
    import datetime
    event_dict["timestamp"] = datetime.datetime.utcnow().isoformat() + "Z"
    return event_dict


def get_logger(name: str | None = None) -> structlog.stdlib.BoundLogger:
    """Get a configured structlog logger.

    Args:
        name: Logger name (defaults to module name via stdlib integration)

    Returns:
        Configured BoundLogger instance
    """
    if name is None:
        return structlog.get_logger()
    return structlog.get_logger(name)
