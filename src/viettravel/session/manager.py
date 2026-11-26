"""Session handling for VietTravel.

This module owns *where conversation state and plans live*. It is fully
decoupled from the agent (which only receives a SessionManager) and from the
CLI (which just constructs one).

Two implementations:
- LocalSessionManager  : anonymous, file-backed (~/.viettravel/). CLI default.
- SQLiteRepository     : multi-user, scoped per user_id (storage/sqlite_repo.py),
                         used by the Web app backend.

Both satisfy the same SessionManager protocol, so swapping is one line.
"""

from __future__ import annotations

import json
import time
import uuid
from dataclasses import asdict
from pathlib import Path
from typing import Any, Protocol

from viettravel.storage.models import ChatMessage, ChatSession, SavedPlan


class SessionManager(Protocol):
    def save_chat_session(self, session: ChatSession) -> None: ...
    def load_chat_session(self, session_id: str) -> ChatSession | None: ...
    def list_chat_sessions(self) -> list[dict[str, Any]]: ...
    def save_plan(self, plan: SavedPlan) -> SavedPlan: ...
    def get_plan(self, plan_id: str) -> SavedPlan | None: ...
    def list_plans(self) -> list[SavedPlan]: ...


def new_session_id() -> str:
    return uuid.uuid4().hex[:12]


class LocalSessionManager:
    """Anonymous file-backed sessions. No login required."""

    def __init__(self, path: Path | None = None) -> None:
        self._path = path or (Path.home() / ".viettravel" / "local_store.json")
        self._data: dict[str, Any] | None = None

    # ---------------------------------------------------------------- io

    def _load(self) -> dict[str, Any]:
        if self._data is None:
            try:
                self._data = json.loads(self._path.read_text("utf-8"))
            except Exception:
                self._data = {"chat_sessions": [], "plans": []}
        return self._data

    def _flush(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._path.write_text(json.dumps(self._data or {}, ensure_ascii=False), "utf-8")

    # --------------------------------------------------------- chat sessions

    def save_chat_session(self, session: ChatSession) -> None:
        data = self._load()
        row = {
            "id": session.id,
            "user_id": session.user_id,
            "trip_id": session.trip_id,
            "messages": [m.model_dump() for m in session.messages],
            "updated_at": time.time(),
        }
        data["chat_sessions"] = [r for r in data.get("chat_sessions", []) if r["id"] != session.id]
        data["chat_sessions"].append(row)
        self._flush()

    def load_chat_session(self, session_id: str) -> ChatSession | None:
        for r in self._load().get("chat_sessions", []):
            if r["id"] == session_id:
                return ChatSession(
                    id=r["id"],
                    user_id=r.get("user_id", ""),
                    trip_id=r.get("trip_id"),
                    messages=[ChatMessage(**m) for m in r.get("messages", [])],
                )
        return None

    def list_chat_sessions(self) -> list[dict[str, Any]]:
        rows = sorted(
            self._load().get("chat_sessions", []),
            key=lambda r: r.get("updated_at", 0),
            reverse=True,
        )
        return [
            {"id": r["id"], "messages": len(r.get("messages", [])), "updated_at": r.get("updated_at", 0)}
            for r in rows
        ]

    # ----------------------------------------------------------------- plans

    def save_plan(self, plan: SavedPlan) -> SavedPlan:
        data = self._load()
        if not plan.id:
            plan = plan.model_copy(update={"id": uuid.uuid4().hex})
        row = plan.model_dump(mode="json")
        row["created_at"] = time.time()
        data.setdefault("plans", []).append(row)
        self._flush()
        return SavedPlan(**row)

    def get_plan(self, plan_id: str) -> SavedPlan | None:
        for p in self.list_plans():
            if p.id == plan_id:
                return p
        return None

    def list_plans(self) -> list[SavedPlan]:
        return [
            SavedPlan(
                id=p["id"],
                trip_id=p.get("trip_id"),
                user_id=p.get("user_id", ""),
                version=p.get("version", 1),
                payload=p.get("payload", {}),
                created_at=p.get("created_at", 0.0),
            )
            for p in reversed(self._load().get("plans", []))
        ]
