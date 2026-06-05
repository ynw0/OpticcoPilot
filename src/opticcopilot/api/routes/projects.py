"""Filesystem-based project management routes.

Scans configured directories for .zmx files and stores project metadata
as JSON entries alongside them. No database dependency.
"""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


DEFAULT_OUTPUTS_DIR = Path("data/outputs")
PROJECTS_META_DIR = Path("data/projects")


def _get_scan_dirs() -> list[Path]:
    """Return directories to scan for .zmx files.

    Always includes ``data/outputs``. Additional directories may be
    configured via the ``OPTICCOPILOT_PROJECT_DIRS`` environment
    variable as a comma-separated list.
    """
    dirs: list[Path] = [DEFAULT_OUTPUTS_DIR]
    extra = os.environ.get("OPTICCOPILOT_PROJECT_DIRS", "")
    for p in extra.split(","):
        p = p.strip()
        if p:
            dirs.append(Path(p))
    return dirs


def _ensure_meta_dir() -> None:
    PROJECTS_META_DIR.mkdir(parents=True, exist_ok=True)


def _meta_path(project_id: str) -> Path:
    _ensure_meta_dir()
    return PROJECTS_META_DIR / f"{project_id}.json"


def _load_meta(project_id: str) -> dict[str, Any] | None:
    path = _meta_path(project_id)
    if path.exists():
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except (json.JSONDecodeError, OSError) as exc:
            logger.warning("Failed to load project metadata for %s: %s", project_id, exc)
    return None


def _save_meta(project_id: str, meta: dict[str, Any]) -> None:
    path = _meta_path(project_id)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=2)


def _is_hidden(meta: dict[str, Any] | None) -> bool:
    return bool(meta and meta.get("hidden"))


def _iso_mtime(path: Path) -> str:
    """Return ISO 8601 formatted modification time for a path."""
    mtime = path.stat().st_mtime
    return datetime.fromtimestamp(mtime, tz=timezone.utc).isoformat()


def _iso_ctime(path: Path) -> str:
    ctime = path.stat().st_ctime
    return datetime.fromtimestamp(ctime, tz=timezone.utc).isoformat()


def _count_lens_surfaces(path: Path) -> int | None:
    """Count real sequential surfaces from a Zemax text prescription."""
    if path.suffix.lower() != ".zmx":
        return None
    try:
        count = 0
        raw = path.read_bytes()
        if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
            text = raw.decode("utf-16", errors="ignore")
        else:
            text = raw.decode("utf-8", errors="ignore")
        for line in text.splitlines():
            if line.lstrip().startswith("SURF "):
                count += 1
        return count or None
    except OSError as exc:
        logger.warning("Failed to count surfaces for %s: %s", path, exc)
        return None


def _scan_lens_files() -> dict[str, Path]:
    """Scan configured directories for real Zemax lens files.

    Returns a mapping of project_id -> file path. If multiple directories
    contain the same filename, the first directory wins.
    """
    found: dict[str, Path] = {}
    for directory in _get_scan_dirs():
        if not directory.exists():
            continue
        for pattern in ("*.zmx", "*.zos"):
            for lens_file in directory.glob(pattern):
                project_id = lens_file.stem
                if project_id not in found:
                    found[project_id] = lens_file
    return found


def list_projects() -> list[dict[str, Any]]:
    """List all projects discovered from .zmx files and metadata entries.

    Returns a list of project summary dicts with id, type, modified
    timestamp, and size in bytes. Projects with only metadata (no .zmx
    file yet) are included with size 0 and metadata updated time.
    """
    projects: list[dict[str, Any]] = []
    seen: set[str] = set()

    for project_id, path in _scan_lens_files().items():
        stat = path.stat()
        modified = datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat()
        meta = _load_meta(project_id)
        if _is_hidden(meta):
            seen.add(project_id)
            continue
        projects.append(
            {
                "id": project_id,
                "name": meta.get("name", project_id) if meta else project_id,
                "type": meta.get("type", "zemax") if meta else "zemax",
                "created": meta.get("created", _iso_ctime(path)) if meta else _iso_ctime(path),
                "modified": modified,
                "size": stat.st_size,
                "file_path": str(path.resolve()),
                "system_id": str(path.resolve()),
                "extension": path.suffix.lower(),
                "has_file": True,
                "can_delete": True,
                "lens_count": _count_lens_surfaces(path),
            }
        )
        seen.add(project_id)

    if PROJECTS_META_DIR.exists():
        for meta_file in PROJECTS_META_DIR.glob("*.json"):
            project_id = meta_file.stem
            if project_id in seen:
                continue
            meta = _load_meta(project_id)
            if meta and not _is_hidden(meta):
                projects.append(
                    {
                        "id": project_id,
                        "name": meta.get("name", project_id),
                        "type": meta.get("type", "zemax"),
                        "created": meta.get("created", ""),
                        "modified": meta.get("updated", meta.get("created", "")),
                        "size": 0,
                        "file_path": None,
                        "system_id": None,
                        "extension": None,
                        "has_file": False,
                        "can_delete": True,
                        "lens_count": None,
                    }
                )

    projects.sort(key=lambda p: p["modified"], reverse=True)
    return projects


def create_project(request: dict[str, Any] | None = None) -> dict[str, Any]:
    """Create a new project metadata entry.

    Accepts a request dict with ``name``, ``type``, and optional ``specs``.
    If a .zmx file with the same name already exists, the metadata is
    updated rather than overwritten.

    Args:
        request: Project creation payload.

    Returns:
        Dict with the created project id and metadata.
    """
    request = request or {}
    name = request.get("name", "")
    if not name:
        return {
            "ok": False,
            "error": {"code": "invalid_request", "message": "Project 'name' is required."},
        }

    project_id = name.strip().replace(" ", "_")
    project_type = request.get("type", "zemax")
    specs = request.get("specs", {})

    meta = {
        "id": project_id,
        "name": name,
        "type": project_type,
        "specs": specs,
        "created": datetime.now(timezone.utc).isoformat(),
    }

    existing = _load_meta(project_id)
    if existing:
        meta["created"] = existing.get("created", meta["created"])
        meta["updated"] = datetime.now(timezone.utc).isoformat()
    else:
        meta["updated"] = meta["created"]
    meta["hidden"] = False

    _save_meta(project_id, meta)

    lens_files = _scan_lens_files()
    if project_id in lens_files:
        path = lens_files[project_id]
        stat = path.stat()
        meta["file_path"] = str(path.resolve())
        meta["system_id"] = str(path.resolve())
        meta["created"] = meta.get("created", _iso_ctime(path))
        meta["modified"] = datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat()
        meta["size"] = stat.st_size
        meta["lens_count"] = _count_lens_surfaces(path)

    return {"ok": True, "project": meta}


def get_project(project_id: str) -> dict[str, Any]:
    """Get detailed information for a single project.

    Args:
        project_id: The project identifier (filename stem of the .zmx file).

    Returns:
        Project detail dict or an error response if not found.
    """
    lens_files = _scan_lens_files()
    meta = _load_meta(project_id)

    if _is_hidden(meta) or (project_id not in lens_files and meta is None):
        return {
            "ok": False,
            "error": {"code": "not_found", "message": f"Project '{project_id}' not found."},
        }

    result: dict[str, Any] = {
        "id": project_id,
        "type": meta.get("type", "zemax") if meta else "zemax",
        "name": meta.get("name", project_id) if meta else project_id,
        "specs": meta.get("specs", {}) if meta else {},
        "created": meta.get("created") if meta else None,
        "updated": meta.get("updated") if meta else None,
    }

    if project_id in lens_files:
        path = lens_files[project_id]
        stat = path.stat()
        result["modified"] = datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat()
        result["size"] = stat.st_size
        result["file_path"] = str(path.resolve())
        result["system_id"] = str(path.resolve())
        result["extension"] = path.suffix.lower()
        result["has_file"] = True
        result["can_delete"] = True
        result["created"] = result.get("created") or _iso_ctime(path)
        result["lens_count"] = _count_lens_surfaces(path)
    elif meta:
        result["modified"] = meta.get("updated", meta.get("created", ""))
        result["size"] = 0
        result["file_path"] = None
        result["system_id"] = None
        result["extension"] = None
        result["has_file"] = False
        result["can_delete"] = True
        result["lens_count"] = None

    return {"ok": True, "project": result}


def delete_project(project_id: str) -> dict[str, Any]:
    """Delete a project's metadata and associated managed Zemax file.

    Files are only deleted when they are discovered from configured project
    scan directories. This avoids deleting arbitrary paths supplied by a
    request while still making Project Management remove the real .zmx file
    it lists.

    Args:
        project_id: The project identifier to delete.

    Returns:
        Dict with ``ok`` status and optional error details.
    """
    lens_files = _scan_lens_files()
    meta = _load_meta(project_id) or {}
    if not meta and project_id not in lens_files:
        return {
            "ok": False,
            "error": {"code": "not_found", "message": f"Project '{project_id}' not found."},
        }

    deleted_file: str | None = None
    try:
        if project_id in lens_files:
            path = lens_files[project_id].resolve()
            if not _is_managed_lens_path(path):
                return {
                    "ok": False,
                    "error": {
                        "code": "delete_forbidden",
                        "message": "Project file is outside managed project directories.",
                    },
                }
            path.unlink()
            deleted_file = str(path)

        meta_path = _meta_path(project_id)
        if meta_path.exists():
            meta_path.unlink()
    except OSError as exc:
        logger.warning("Failed to delete project %s: %s", project_id, exc)
        return {
            "ok": False,
            "error": {"code": "delete_failed", "message": f"Could not delete project '{project_id}' and its file."},
        }

    return {
        "ok": True,
        "deleted": project_id,
        "removed_from_list": True,
        "file_deleted": deleted_file is not None,
        "deleted_file": deleted_file,
        "message": "Project and associated real Zemax file were deleted." if deleted_file else "Project metadata was deleted.",
    }


def _is_managed_lens_path(path: Path) -> bool:
    resolved = path.resolve()
    for directory in _get_scan_dirs():
        root = directory.resolve()
        try:
            resolved.relative_to(root)
        except ValueError:
            continue
        return resolved.suffix.lower() in {".zmx", ".zos"}
    return False
