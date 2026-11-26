"""Trip-scoped chat history and user-owned conversation titles."""

import importlib
import json

import pytest
from fastapi.testclient import TestClient

from viettravel.auth import service
from viettravel.storage import sqlite_repo
from viettravel.storage.models import ChatMessage, ChatSession


@pytest.fixture()
def chat_env(tmp_path, monkeypatch):
    monkeypatch.setattr(sqlite_repo.get_settings(), "database_path", str(tmp_path / "chat.db"))
    sqlite_repo._initialized = False
    alice, alice_token = service.register("alice-chat@test.local", "secret7")
    bob, bob_token = service.register("bob-chat@test.local", "secret7")
    yield alice, alice_token, bob, bob_token
    sqlite_repo._initialized = False


def test_chat_history_is_scoped_to_trip_and_user(chat_env):
    alice, alice_token, _, bob_token = chat_env
    repo = sqlite_repo.SQLiteRepository(alice.id)
    for session_id, trip_id in (("main", None), ("trip-a", "a"), ("trip-b", "b")):
        repo.save_chat_session_sync(ChatSession(
            id=session_id, trip_id=trip_id,
            messages=[ChatMessage(role="user", content=f"Question {session_id}")],
        ))

    from server.main import create_app
    client = TestClient(create_app())
    alice_headers = {"Authorization": f"Bearer {alice_token}"}
    bob_headers = {"Authorization": f"Bearer {bob_token}"}
    assert [row["id"] for row in client.get("/api/chat/sessions", headers=alice_headers).json()] == ["main"]
    assert [row["id"] for row in client.get("/api/chat/sessions?trip_id=a", headers=alice_headers).json()] == ["trip-a"]
    assert client.get("/api/chat/sessions?trip_id=a", headers=bob_headers).json() == []

    renamed = client.patch("/api/chat/sessions/trip-a", headers=alice_headers, json={"title": "  Ninh Bình tháng 11  "})
    assert renamed.status_code == 200
    assert renamed.json()["title"] == "Ninh Bình tháng 11"
    assert client.patch("/api/chat/sessions/trip-a", headers=bob_headers, json={"title": "Khác"}).status_code == 404
    assert client.patch("/api/chat/sessions/trip-a", headers=alice_headers, json={"title": "   "}).status_code == 422
    assert client.get("/api/chat/sessions?trip_id=a", headers=alice_headers).json()[0]["title"] == "Ninh Bình tháng 11"

    # The agent saves the transcript again after every turn; the custom title survives.
    repo.save_chat_session_sync(ChatSession(
        id="trip-a", trip_id="a",
        messages=[ChatMessage(role="user", content="Question trip-a"), ChatMessage(role="assistant", content="Answer")],
    ))
    assert repo.list_chat_sessions_sync(trip_id="a")[0]["title"] == "Ninh Bình tháng 11"


def test_stream_returns_the_persisted_trip_session_id(chat_env, monkeypatch):
    alice, token, _, _ = chat_env
    chat_module = importlib.import_module("server.chat")

    class FakeAgent:
        def __init__(self, memory, sessions, **_kwargs):
            self.memory = memory
            self.sessions = sessions

        async def chat(self, message):
            self.memory.add("user", message)
            self.sessions.save_chat_session(self.memory.to_chat_session(user_id=""))
            if False:
                yield None

    monkeypatch.setattr(chat_module, "SupervisorAgent", FakeAgent)
    from server.main import create_app
    client = TestClient(create_app())
    headers = {"Authorization": f"Bearer {token}"}
    response = client.post("/api/chat", headers=headers, json={"message": "Đi Ninh Bình", "trip_id": "trip-a"})
    assert response.status_code == 200
    first_frame = json.loads(response.text.split("\n\n")[0].removeprefix("data: "))
    session_id = first_frame["session_id"]
    assert session_id
    assert [row["id"] for row in client.get("/api/chat/sessions?trip_id=trip-a", headers=headers).json()] == [session_id]
    assert sqlite_repo.SQLiteRepository(alice.id).load_chat_session_sync(session_id).trip_id == "trip-a"
