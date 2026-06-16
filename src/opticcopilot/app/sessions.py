"""会话持久化：每个会话一个 JSON 文件，支持历史列表、切换与事件回放。

对话上下文由 LangGraph checkpointer 按 thread_id（即 sdk_session_id）持久化，
resume 时复用同一 thread_id 恢复；这里只保存事件流（供 WebUI 回放）和元数据。
"""

from __future__ import annotations

import json
import time
import uuid
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]
SESSIONS_DIR = REPO_ROOT / "data" / "sessions"

# 这些事件是界面瞬态信息，不写入会话历史
TRANSIENT_EVENTS = {
    "status", "session_start", "sessions_list", "session_switched",
    "zemax_status", "active_file", "provider_status",
}


class SessionStore:
    def __init__(self) -> None:
        SESSIONS_DIR.mkdir(parents=True, exist_ok=True)
        self.current_id: str | None = None

    # ---- 文件操作 ----

    def _path(self, session_id: str) -> Path:
        return SESSIONS_DIR / f"{session_id}.json"

    def _load(self, session_id: str) -> dict[str, Any] | None:
        path = self._path(session_id)
        if not path.exists():
            return None
        return json.loads(path.read_text(encoding="utf-8"))

    def _save(self, record: dict[str, Any]) -> None:
        record["updated_at"] = time.time()
        self._path(record["id"]).write_text(
            json.dumps(record, ensure_ascii=False, default=str), encoding="utf-8"
        )

    # ---- 会话生命周期 ----

    def create(self) -> str:
        # 清理遗留的空会话（无事件且无 SDK 会话），避免历史列表堆积
        for path in SESSIONS_DIR.glob("*.json"):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if not data.get("events") and not data.get("sdk_session_id"):
                    path.unlink()
            except (json.JSONDecodeError, OSError):
                continue
        session_id = uuid.uuid4().hex[:12]
        self._save({
            "id": session_id,
            "title": "",
            "created_at": time.time(),
            "updated_at": time.time(),
            "sdk_session_id": None,
            "active_file": None,
            "events": [],
        })
        self.current_id = session_id
        return session_id

    def list(self) -> list[dict[str, Any]]:
        records = []
        for path in SESSIONS_DIR.glob("*.json"):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                continue
            records.append({
                "id": data["id"],
                "title": data.get("title") or "（空会话）",
                "updated_at": data.get("updated_at", 0),
                "active_file": data.get("active_file"),
                "is_current": data["id"] == self.current_id,
            })
        return sorted(records, key=lambda r: r["updated_at"], reverse=True)

    def get_events(self, session_id: str) -> list[dict[str, Any]]:
        record = self._load(session_id)
        return record.get("events", []) if record else []

    def get_sdk_session_id(self, session_id: str) -> str | None:
        record = self._load(session_id)
        return record.get("sdk_session_id") if record else None

    def switch_to(self, session_id: str) -> bool:
        if self._load(session_id) is None:
            return False
        self.current_id = session_id
        return True

    def delete(self, session_id: str) -> bool:
        """删除历史会话（事件记录连同元数据）；当前会话不允许删。"""
        if session_id == self.current_id:
            return False
        path = self._path(session_id)
        if not path.exists():
            return False
        path.unlink()
        return True

    # ---- 记录更新 ----

    def append_event(self, event: dict[str, Any]) -> None:
        if self.current_id is None or event.get("type") in TRANSIENT_EVENTS:
            return
        record = self._load(self.current_id)
        if record is None:
            return
        record["events"].append(event)
        if not record["title"] and event.get("type") == "user_text":
            record["title"] = str(event.get("text", ""))[:40]
        if event.get("type") == "tool_use":
            lens = _sniff_lens_file(event.get("input") or {})
            if lens:
                record["active_file"] = lens
        self._save(record)

    def set_sdk_session_id(self, session_id: str, sdk_session_id: str) -> None:
        record = self._load(session_id)
        if record and record.get("sdk_session_id") != sdk_session_id:
            record["sdk_session_id"] = sdk_session_id
            self._save(record)

    def active_file(self, session_id: str) -> str | None:
        record = self._load(session_id)
        return record.get("active_file") if record else None


def _sniff_lens_file(tool_input: dict[str, Any]) -> str | None:
    for value in tool_input.values():
        if isinstance(value, str) and value.lower().endswith((".zmx", ".zos")):
            return value
    return None
