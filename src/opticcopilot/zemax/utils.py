"""Shared Zemax ZOS-API utility helpers."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

if TYPE_CHECKING:
    from opticcopilot.core.protocols import ZemaxSystemProtocol


def _unwrap_system(system: ZemaxSystemProtocol) -> Any:
    """Return the raw optical system interface, unwrapping connection wrappers."""
    system_any = cast(Any, system)
    # Only unwrap if the object looks like a connection wrapper
    if hasattr(system_any, "primary_system") and hasattr(system_any, "connect"):
        primary = system_any.primary_system
        if primary is not None:
            return primary
    return system_any
