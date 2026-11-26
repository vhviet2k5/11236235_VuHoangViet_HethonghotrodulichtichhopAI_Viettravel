from pathlib import Path

from viettravel.session.manager import LocalSessionManager, new_session_id
from viettravel.storage.models import ChatMessage, ChatSession, SavedPlan


def _manager(tmp_path: Path) -> LocalSessionManager:
    return LocalSessionManager(path=tmp_path / "store.json")


def test_new_session_ids_unique():
    assert new_session_id() != new_session_id()


def test_chat_session_roundtrip(tmp_path):
    m = _manager(tmp_path)
    s = ChatSession(id="abc123", messages=[ChatMessage(role="user", content="hi")])
    m.save_chat_session(s)
    loaded = m.load_chat_session("abc123")
    assert loaded is not None
    assert loaded.messages[0].content == "hi"
    assert m.load_chat_session("nope") is None


def test_chat_session_upsert(tmp_path):
    m = _manager(tmp_path)
    m.save_chat_session(ChatSession(id="s1", messages=[ChatMessage(role="user", content="a")]))
    m.save_chat_session(ChatSession(id="s1", messages=[
        ChatMessage(role="user", content="a"),
        ChatMessage(role="assistant", content="b"),
    ]))
    rows = m.list_chat_sessions()
    assert len(rows) == 1
    assert m.load_chat_session("s1").messages[-1].content == "b"


def test_plan_roundtrip_and_list(tmp_path):
    m = _manager(tmp_path)
    saved = m.save_plan(SavedPlan(payload={"title": "Ha Long 2 days", "destination": "Ha Long"}))
    assert saved.id
    got = m.get_plan(saved.id)
    assert got is not None
    assert got.payload["title"] == "Ha Long 2 days"
    assert len(m.list_plans()) == 1
    # prefix lookup like the CLI uses
    assert any(p.id.startswith(saved.id[:8]) for p in m.list_plans())


def test_anonymous_user_id_allowed(tmp_path):
    """Local sessions carry empty user_id - no auth needed."""
    m = _manager(tmp_path)
    m.save_chat_session(ChatSession(id="anon"))
    assert m.load_chat_session("anon").user_id == ""
