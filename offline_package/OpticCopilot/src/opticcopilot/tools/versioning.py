"""Versioning tools for OpticCopilot.

Tools for snapshot management: saving, listing, restoring, and comparing
system versions.
"""

from __future__ import annotations

from typing import Any

import logging

from opticcopilot.tools.schemas import (
    CompareVersionsInput,
    CompareVersionsOutput,
    ListSnapshotsInput,
    ListSnapshotsOutput,
    RestoreSnapshotInput,
    RestoreSnapshotOutput,
    SaveSnapshotInput,
    SaveSnapshotOutput,
    StructuredError,
    ToolError,
    ToolResult,
)
from opticcopilot.tools.error_handler import handle_tool_errors

logger = logging.getLogger(__name__)


def _zemax_available() -> bool:
    """Check the real shared Zemax connection state."""
    try:
        from opticcopilot.zemax.helpers import get_zemax_connection

        conn = get_zemax_connection()
        return bool(conn.check_alive(clear_stale=True))
    except (ImportError, RuntimeError, OSError):
        return False


def compare_versions(**kwargs: Any) -> ToolResult:
    """Compare two system versions (snapshots) by loading them and comparing metrics."""
    try:
        inp = CompareVersionsInput(**kwargs)
    except (TypeError, ValueError) as e:
        logger.warning("compare_versions input validation failed: %s (type=%s)", str(e), type(e).__name__)
        return ToolResult.fail(
            StructuredError(
                code="validation_error",
                message=str(e),
            )
        )

    try:
        from opticcopilot.core.versioning import list_snapshots

        def _get_snapshot_info(system_id: str):
            result = list_snapshots(system_id)
            if not result.success or not result.data:
                return None
            snapshots = result.data
            if not snapshots:
                return None
            return {
                "snapshots": snapshots,
                "count": len(snapshots),
                "first": snapshots[0] if snapshots else None,
                "last": snapshots[-1] if snapshots else None,
            }

        info_a = _get_snapshot_info(inp.version_a)
        info_b = _get_snapshot_info(inp.version_b)

        if info_a is None and info_b is None:
            return ToolResult.fail(
                ToolError(tool_name="compare_versions", message=f"No snapshots found for {inp.version_a} or {inp.version_b}")
            )

        differences = {}

        if info_a and info_b:
            differences["snapshot_count"] = {
                "version_a": info_a["count"],
                "version_b": info_b["count"],
                "delta": info_b["count"] - info_a["count"],
            }

            from pathlib import Path

            if info_a["last"] and info_b["last"]:
                path_a = Path(info_a["last"][1])
                path_b = Path(info_b["last"][1])
                if path_a.exists() and path_b.exists():
                    size_a = path_a.stat().st_size
                    size_b = path_b.stat().st_size
                    differences["file_size"] = {
                        "version_a_bytes": size_a,
                        "version_b_bytes": size_b,
                        "delta_bytes": size_b - size_a,
                        "delta_percent": round((size_b - size_a) / size_a * 100, 2) if size_a > 0 else 0,
                    }

                    from datetime import datetime

                    mtime_a = path_a.stat().st_mtime
                    mtime_b = path_b.stat().st_mtime
                    differences["modification_time"] = {
                        "version_a": datetime.fromtimestamp(mtime_a).isoformat(),
                        "version_b": datetime.fromtimestamp(mtime_b).isoformat(),
                    }

        if inp.version_a == inp.version_b and info_a:
            differences["comparison_type"] = "oldest_vs_newest"
            differences["oldest_snapshot"] = info_a["first"][0] if info_a["first"] else None
            differences["newest_snapshot"] = info_a["last"][0] if info_a["last"] else None
        else:
            differences["comparison_type"] = "cross_system"

        if _zemax_available() and info_a and info_b and info_a["last"] and info_b["last"]:
            try:
                from opticcopilot.zemax.connection import ZemaxConnection
                from opticcopilot.zemax.merit import get_merit_function_value

                conn = ZemaxConnection()
                metrics_a: dict[str, Any] = {}
                metrics_b: dict[str, Any] = {}

                # The connection holds one primary system, so load and measure
                # each snapshot sequentially with real ZOS-API readback.
                try:
                    sys_a = conn.open_system(str(info_a["last"][1]))
                    metrics_a["merit"] = get_merit_function_value(sys_a)
                except Exception as exc:
                    logger.warning("merit readback failed for version_a: %s", exc)
                try:
                    sys_b = conn.open_system(str(info_b["last"][1]))
                    metrics_b["merit"] = get_merit_function_value(sys_b)
                except Exception as exc:
                    logger.warning("merit readback failed for version_b: %s", exc)

                differences["zemax_metrics"] = {
                    "version_a": metrics_a,
                    "version_b": metrics_b,
                }
            except Exception as e:
                logger.warning("Zemax metric comparison failed: %s", e)

        return ToolResult.ok(
            CompareVersionsOutput(
                differences=differences,
                success=True,
            ).model_dump()
        )
    except Exception as e:
        logger.error("compare_versions failed: %s (type=%s)", str(e), type(e).__name__)
        return ToolResult.fail(ToolError(tool_name="compare_versions", message=str(e)))


@handle_tool_errors("save_snapshot")
def save_snapshot(**kwargs: Any) -> ToolResult:
    """Save a snapshot of a ZEMX file."""
    inp = SaveSnapshotInput(**kwargs)
    from opticcopilot.core.versioning import save_snapshot as _save_snapshot

    result = _save_snapshot(inp.system_id, inp.source_path, inp.metadata)
    if result.success and result.data:
        return ToolResult.ok(
            SaveSnapshotOutput(path=result.data, success=True).model_dump()
        )
    return result


@handle_tool_errors("list_snapshots")
def list_snapshots(**kwargs: Any) -> ToolResult:
    """List all snapshots for a system."""
    inp = ListSnapshotsInput(**kwargs)
    from opticcopilot.core.versioning import list_snapshots as _list_snapshots

    result = _list_snapshots(inp.system_id)
    if result.success and result.data is not None:
        return ToolResult.ok(
            ListSnapshotsOutput(snapshots=result.data, success=True).model_dump()
        )
    return result


@handle_tool_errors("restore_snapshot")
def restore_snapshot(**kwargs: Any) -> ToolResult:
    """Restore a snapshot to its original location or specified destination."""
    inp = RestoreSnapshotInput(**kwargs)
    from opticcopilot.core.versioning import restore_snapshot as _restore_snapshot

    result = _restore_snapshot(inp.system_id, inp.timestamp, inp.destination_path)
    if result.success and result.data:
        return ToolResult.ok(
            RestoreSnapshotOutput(path=result.data, success=True).model_dump()
        )
    return result
