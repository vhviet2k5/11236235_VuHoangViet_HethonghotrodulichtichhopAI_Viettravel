"""Chat API: streams VietTravel agent events to the web app via SSE.

Flow:
- POST /api/chat {message, session_id?, trip_id?} -> SSE stream of protocol
  events (one `data: <json>` per event), terminated by `data: [DONE]`.
- If the agent asks a clarifying question (ask_user), the stream stays open
  while the frontend collects the answer and POSTs it to /api/chat/answer.
- All persistence runs through the user-scoped SQLite repository.
"""

from __future__ import annotations

import asyncio
import json
from contextlib import suppress
from typing import Any, AsyncGenerator

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from viettravel.agent.memory import ConversationMemory
from viettravel.agent.supervisor import SupervisorAgent
from viettravel.config import get_settings
from viettravel.protocol.events import AskUser, serialize_event
from viettravel.storage.models import ChatSession, SavedPlan
from viettravel.storage.sqlite_repo import SQLiteRepository

from .deps import RequestUser, get_request_user

router = APIRouter()

# Retention sweep runs at most once per process per day (03-D12/C6).
_last_sweep: str = ""


async def _sweep_once(repo: SQLiteRepository) -> None:
    global _last_sweep
    import time as _time

    today = _time.strftime("%Y-%m-%d")
    if _last_sweep == today:
        return
    _last_sweep = today
    s = get_settings()
    try:
        removed = await repo.cleanup_expired(s.chat_session_ttl_days, s.approval_log_days)
        if removed:
            import logging

            logging.getLogger(__name__).info("retention sweep removed %d rows", removed)
    except Exception:  # noqa: BLE001 - telemetry never fails the request (08-D18)
        pass


class UserSessionStore:
    """Sync SessionManager backed by the SQLite repository.
    Satisfies SupervisorAgent's sync save_plan/save_chat_session contract."""

    def __init__(self, repo: SQLiteRepository, trip_id: str | None = None) -> None:
        self._repo = repo
        self._trip_id = trip_id

    def save_chat_session(self, session: ChatSession) -> None:
        self._repo.save_chat_session_sync(session.model_copy(update={"trip_id": self._trip_id}))

    def load_session(self, session_id: str) -> ChatSession | None:
        return self._repo.load_chat_session_sync(session_id)

    def save_plan(self, plan: SavedPlan) -> SavedPlan:
        return self._repo.save_plan_sync(plan)


class ChatRequest(BaseModel):
    message: str
    session_id: str | None = None
    trip_id: str | None = None


class AnswerRequest(BaseModel):
    session_id: str
    question_id: str
    answer: str


class RenameSessionRequest(BaseModel):
    title: str = Field(min_length=1, max_length=80)


# Pending ask_user answers per active chat turn.
_pending_answers: dict[str, dict[str, asyncio.Future[str]]] = {}
_SSE_HEARTBEAT_S = 15.0


async def _events_with_heartbeats(
    events: AsyncGenerator[Any, None],
    heartbeat_s: float = _SSE_HEARTBEAT_S,
) -> AsyncGenerator[Any | None, None]:
    """Yield ``None`` while an agent event is pending so SSE stays alive.

    A model call or an ask_user pause can legitimately be silent for minutes.
    Keeping the same ``__anext__`` task alive is important: repeatedly applying
    ``wait_for`` would cancel the agent turn on every heartbeat timeout.
    """
    iterator = events.__aiter__()
    pending: asyncio.Task[Any] | None = None
    try:
        while True:
            if pending is None:
                pending = asyncio.create_task(iterator.__anext__())
            done, _ = await asyncio.wait({pending}, timeout=heartbeat_s)
            if not done:
                yield None
                continue
            try:
                event = pending.result()
            except StopAsyncIteration:
                return
            pending = None
            yield event
    finally:
        if pending is not None and not pending.done():
            pending.cancel()
            with suppress(asyncio.CancelledError):
                await pending


async def _web_ask_user(session_key: str, event: AskUser) -> str:
    fut: asyncio.Future[str] = asyncio.get_running_loop().create_future()
    _pending_answers.setdefault(session_key, {})[event.question_id] = fut
    try:
        return await asyncio.wait_for(fut, timeout=300)
    finally:
        _pending_answers.get(session_key, {}).pop(event.question_id, None)


@router.post("/api/chat")
async def chat(req: ChatRequest, user: RequestUser = Depends(get_request_user)) -> StreamingResponse:
    repo = SQLiteRepository(user.user_id)
    await _sweep_once(repo)
    store = UserSessionStore(repo, req.trip_id)
    memory = ConversationMemory(session_id=req.session_id or None)
    session_id = req.session_id or ""

    if session_id:
        existing = await asyncio.to_thread(store.load_session, session_id)
        if existing is None:
            raise HTTPException(status_code=404, detail="No such session")
        if existing.trip_id is not None and existing.trip_id != req.trip_id:
            raise HTTPException(status_code=400, detail="Conversation belongs to another trip")
        memory.load_from_session(existing)

    new_session_id = memory.session_id

    async def ask_callback(event: AskUser) -> str:
        # Key by the id the client was told about (first SSE frame), otherwise
        # answers for a brand-new session look up "" and 404.
        return await _web_ask_user(new_session_id, event)

    trip_repo = repo
    agent = SupervisorAgent(
        memory=memory,
        sessions=store,
        ask_user_callback=ask_callback,
        trips=trip_repo,
        active_trip_id=req.trip_id or repo.linked_chat_trip_sync(new_session_id),
        dedupe=repo,        # SQLiteRepository implements IdempotencyStore
        approvals=repo,     # ...and the ApprovalLedger protocol
        user_id=user.user_id,
    )

    async def stream() -> AsyncGenerator[str, None]:
        # First frame tells the client which session this conversation lives in.
        yield f"data: {json.dumps({'type': 'session', 'session_id': new_session_id}, ensure_ascii=False)}\n\n"
        try:
            async for event in _events_with_heartbeats(agent.chat(req.message)):
                if event is None:
                    # SSE comments are ignored by the parser but still count as
                    # bytes, resetting the browser's idle timer.
                    yield ": keep-alive\n\n"
                    continue
                payload = json.dumps(serialize_event(event), ensure_ascii=False)
                yield f"data: {payload}\n\n"
        except Exception as exc:  # noqa: BLE001
            yield f"data: {json.dumps({'type': 'error', 'code': 'server_error', 'message': str(exc)}, ensure_ascii=False)}\n\n"
        yield "data: [DONE]\n\n"

    headers = {
        "X-Session-Id": new_session_id,
        "Cache-Control": "no-cache",
        "X-Accel-Buffering": "no",
    }
    return StreamingResponse(stream(), media_type="text/event-stream", headers=headers)


@router.post("/api/chat/answer")
async def answer(req: AnswerRequest) -> dict[str, Any]:
    futures = _pending_answers.get(req.session_id, {})
    fut = futures.get(req.question_id)
    if fut is None or fut.done():
        raise HTTPException(status_code=404, detail="No pending question with that id")
    fut.set_result(req.answer)
    return {"ok": True}


@router.get("/api/chat/sessions")
async def list_sessions(
    trip_id: str | None = None, user: RequestUser = Depends(get_request_user)
) -> list[dict[str, Any]]:
    """Recent conversations for the sidebar, newest first."""
    repo = SQLiteRepository(user.user_id)
    return await repo.list_chat_sessions(trip_id=trip_id)


@router.patch("/api/chat/sessions/{session_id}")
async def rename_session(
    session_id: str, req: RenameSessionRequest, user: RequestUser = Depends(get_request_user)
) -> dict[str, str]:
    title = req.title.strip()
    if not title:
        raise HTTPException(status_code=422, detail="Title is required")
    if not SQLiteRepository(user.user_id).rename_chat_session_sync(session_id, title):
        raise HTTPException(status_code=404, detail="No such session")
    return {"session_id": session_id, "title": title}


def _text_of(content: Any) -> str:
    """ChatMessage content is a string or a list of LLM content parts."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(
            part.get("text", "") for part in content if isinstance(part, dict) and part.get("type") == "text"
        )
    return ""


@router.get("/api/chat/sessions/{session_id}")
async def get_session(
    session_id: str, user: RequestUser = Depends(get_request_user)
) -> dict[str, Any]:
    """Displayable transcript (user/assistant text) of one conversation."""
    repo = SQLiteRepository(user.user_id)
    session = await repo.get_chat_session(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="No such session")
    messages = [
        {"role": m.role, "text": text.strip()}
        for m in session.messages
        if m.role in ("user", "assistant") and (text := _text_of(m.content)).strip()
    ]
    return {"session_id": session.id, "trip_id": session.trip_id, "messages": messages}


@router.delete("/api/chat/sessions/{session_id}")
async def delete_session(session_id: str, user: RequestUser = Depends(get_request_user)) -> dict[str, Any]:
    """Physical delete of one chat session (03-D14)."""
    repo = SQLiteRepository(user.user_id)
    deleted = await repo.delete_chat_session(session_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="No such session")
    return {"deleted": True}
