"""File snapshot version control engine for ZEMX files."""

from __future__ import annotations

import json
import shutil
from datetime import datetime
from pathlib import Path

from opticcopilot.tools.schemas import ToolError, ToolResult


def save_snapshot(
    system_id: str,
    source_path: str | Path,
    metadata: dict | None = None,
) -> ToolResult[str]:
    """Save a snapshot of a ZEMX file.

    Copies the source file to `data/versions/{system_id}/{timestamp}.zmx` and
    saves metadata as `{timestamp}.json` alongside it.

    Args:
        system_id: Unique identifier for the optical system.
        source_path: Path to the source ZEMX file.
        metadata: Optional dictionary of additional metadata.

    Returns:
        ToolResult with the path to the saved snapshot on success.
    """
    source = Path(source_path)

    if not source.exists():
        return ToolResult.fail(
            ToolError(
                tool_name="save_snapshot",
                message=f"Source file not found: {source}",
            )
        )

    if not source.is_file():
        return ToolResult.fail(
            ToolError(
                tool_name="save_snapshot",
                message=f"Source is not a file: {source}",
            )
        )

    timestamp = datetime.now().strftime("%Y%m%dT%H%M%S%f")
    versions_dir = Path("data/versions") / system_id
    versions_dir.mkdir(parents=True, exist_ok=True)

    snapshot_path = versions_dir / f"{timestamp}.zmx"
    metadata_path = versions_dir / f"{timestamp}.json"

    try:
        shutil.copy2(source, snapshot_path)
    except Exception as e:
        return ToolResult.fail(
            ToolError(
                tool_name="save_snapshot",
                message=f"Failed to copy file: {e}",
            )
        )

    if metadata is not None:
        try:
            with open(metadata_path, "w", encoding="utf-8") as f:
                json.dump(metadata, f, indent=2)
        except Exception as e:
            return ToolResult.fail(
                ToolError(
                    tool_name="save_snapshot",
                    message=f"Failed to save metadata: {e}",
                )
            )

    return ToolResult.ok(str(snapshot_path))


def list_snapshots(system_id: str) -> ToolResult[list[tuple[str, str]]]:
    """List all snapshots for a given system, sorted by timestamp (oldest first).

    Args:
        system_id: Unique identifier for the optical system.

    Returns:
        ToolResult with a sorted list of (timestamp, path) tuples.
    """
    versions_dir = Path("data/versions") / system_id

    if not versions_dir.exists():
        return ToolResult.ok([])

    snapshots: list[tuple[str, Path]] = []
    for zmx_file in versions_dir.glob("*.zmx"):
        timestamp = zmx_file.stem
        snapshots.append((timestamp, zmx_file))

    snapshots.sort(key=lambda x: x[0])

    result: list[tuple[str, str]] = [(ts, str(p)) for ts, p in snapshots]
    return ToolResult.ok(result)


def restore_snapshot(
    system_id: str,
    timestamp: str,
    destination_path: str | Path | None = None,
) -> ToolResult[str]:
    """Restore a snapshot to its original location or a specified destination.

    Args:
        system_id: Unique identifier for the optical system.
        timestamp: Timestamp of the snapshot to restore (from list_snapshots).
        destination_path: Optional destination path. If not provided, restores
            to `data/versions/{system_id}/{timestamp}.zmx` directly.

    Returns:
        ToolResult with the path to the restored file on success.
    """
    versions_dir = Path("data/versions") / system_id
    snapshot_path = versions_dir / f"{timestamp}.zmx"

    if not snapshot_path.exists():
        return ToolResult.fail(
            ToolError(
                tool_name="restore_snapshot",
                message=f"Snapshot not found: {snapshot_path}",
            )
        )

    if destination_path is None:
        destination = Path(snapshot_path)
    else:
        destination = Path(destination_path)
        destination.parent.mkdir(parents=True, exist_ok=True)

    try:
        shutil.copy2(snapshot_path, destination)
    except Exception as e:
        return ToolResult.fail(
            ToolError(
                tool_name="restore_snapshot",
                message=f"Failed to restore snapshot: {e}",
            )
        )

    return ToolResult.ok(str(destination))
