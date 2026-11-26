"""Registry mechanics: spec completeness, error contract, output capping."""

from __future__ import annotations

import asyncio
import json
from contextlib import closing

import httpx
import pytest
import respx

from viettravel.agent.registry import (
    T1_READ,
    T2_WRITE,
    T3_APPROVAL,
    CONTROL,
    ToolError,
    cap_tool_result,
    tool_error_payload,
)
from viettravel.agent.supervisor import TOOL_SPECS, TOOL_REGISTRY, SupervisorAgent


# ------------------------------------------------------------- completeness


def test_every_spec_is_well_formed():
    assert len(TOOL_REGISTRY) == len(TOOL_SPECS), "duplicate tool names"
    for spec in TOOL_SPECS:
        assert spec.tier in {T1_READ, T2_WRITE, T3_APPROVAL, CONTROL}, spec.name
        assert spec.name == spec.schema["function"]["name"], spec.name
        assert spec.description.strip(), spec.name
        assert spec.parameters.get("type") == "object", spec.name
        if spec.tier == CONTROL:
            continue  # ask_user may wait on a human indefinitely
        assert spec.timeout_s is not None, f"{spec.name} needs a timeout"


def test_destructive_tools_carry_the_approval_tier():
    assert TOOL_REGISTRY["delete_trip"].tier == T3_APPROVAL
    assert TOOL_REGISTRY["delete_cost"].tier == T3_APPROVAL
    assert TOOL_REGISTRY["update_route_plan"].tier == T3_APPROVAL
    assert TOOL_REGISTRY["search_places"].tier == T1_READ
    assert TOOL_REGISTRY["create_trip"].tier == T2_WRITE


async def test_unknown_tool_raises_a_typed_error():
    agent = SupervisorAgent()
    with pytest.raises(ToolError) as excinfo:
        await agent._execute_tool("no_such_tool", {})
    assert excinfo.value.error_class == "unknown_tool"


async def test_timeout_produces_a_structured_error_not_a_hang():
    agent = SupervisorAgent()

    async def never() -> dict:
        await asyncio.sleep(30)
        return {}

    spec = TOOL_REGISTRY["list_trips"]
    stored_timeout = spec.timeout_s
    stored_handler = spec.handler
    spec.timeout_s = 0.05
    spec.handler = lambda agent, args: never()  # type: ignore[method-assign]
    try:
        with pytest.raises(asyncio.TimeoutError):
            await agent._execute_tool("list_trips", {})
        payload = tool_error_payload(asyncio.TimeoutError())
        assert payload["error_class"] == "upstream_timeout"
        assert payload["retryable"] is True
    finally:
        spec.timeout_s = stored_timeout
        spec.handler = stored_handler


# ------------------------------------------------------------ error contract


def test_error_contract_is_never_a_bare_status_or_trace():
    payloads = [
        tool_error_payload(ToolError("not_found", "trip not found")),
        tool_error_payload(ValueError("No trip selected. Ask the user which trip.")),
        tool_error_payload(KeyError("trip_id")),
        tool_error_payload(httpx.ConnectError("offline")),
        tool_error_payload(RuntimeError("Trip management unavailable (no trip store configured)")),
        tool_error_payload(Exception("custom('weird')")),
    ]
    for payload in payloads:
        assert {"error", "error_class", "hint", "retryable"} <= set(payload), payload
        assert "Traceback" not in payload["error"], payload


def test_validation_and_unavailable_classes_are_mapped():
    assert tool_error_payload(KeyError("trip_id"))["error_class"] == "validation"
    assert tool_error_payload(httpx.ConnectError("x"))["error_class"] == "upstream_unavailable"
    unavailable = tool_error_payload(RuntimeError("Trip management unavailable (no trip store configured)"))
    assert unavailable["error_class"] == "unavailable"
    assert unavailable["retryable"] is True


# --------------------------------------------------------------- output capping


def test_capper_truncates_long_lists_with_a_visible_marker():
    result = {"places": [{"name": f"p{i}"} for i in range(50)], "count": 50}
    text = cap_tool_result(result)
    data = json.loads(text)  # must still be valid JSON
    assert len(data["places"]) == 21  # 20 items + 1 marker
    assert data["places"][-1] == "...showing 20 of 50"


def test_capper_truncates_long_strings_inside_results():
    result = {"summary": "x" * 10_000}
    data = json.loads(cap_tool_result(result))
    assert len(data["summary"]) < 10_100
    assert data["summary"].endswith("…[truncated]")


def test_capper_never_cuts_mid_json_on_a_huge_result():
    blob = {"big": "y" * 100_000}
    text = cap_tool_result(blob, max_chars=1000)
    data = json.loads(text)
    assert data["_truncated"] is True
    assert "preview" in data


# ------------------------------------------------------------------ idempotency


async def test_same_key_twice_produces_one_effect():
    """T1: callable twice with the same key -> one create."""
    from viettravel.agent.registry import MemoryIdempotencyStore
    from test_trip_tools import FakeTripStore

    store = FakeTripStore()
    agent = SupervisorAgent(trips=store, dedupe=MemoryIdempotencyStore())

    first = await agent._execute_tool(
        "create_trip", {"title": "Hue", "idempotency_key": "abc"}
    )
    again = await agent._execute_tool(
        "create_trip", {"title": "Hue", "idempotency_key": "abc"}
    )
    assert first["created"] is True
    assert again["deduplicated"] is True
    assert again["trip_id"] == first["trip_id"]
    assert len(store.trips) == 1  # one effect

    other = await agent._execute_tool(
        "create_trip", {"title": "Hue", "idempotency_key": "def"}
    )
    assert "deduplicated" not in other
    assert len(store.trips) == 2


async def test_reads_are_never_deduplicated():
    from viettravel.agent.registry import MemoryIdempotencyStore
    from test_trip_tools import FakeTripStore

    store = FakeTripStore()
    agent = SupervisorAgent(trips=store, dedupe=MemoryIdempotencyStore())
    await agent._execute_tool("create_trip", {"title": "X"})
    a = await agent._execute_tool("list_trips", {"idempotency_key": "abc"})
    b = await agent._execute_tool("list_trips", {"idempotency_key": "abc"})
    assert "deduplicated" not in a and "deduplicated" not in b


async def test_delete_tools_are_deduplicated_under_retry():
    from viettravel.agent.registry import MemoryIdempotencyStore
    from test_trip_tools import FakeTripStore

    store = FakeTripStore()
    agent = SupervisorAgent(trips=store, dedupe=MemoryIdempotencyStore())
    trip = await agent._execute_tool("create_trip", {"title": "X"})

    first = await agent._execute_tool(
        "delete_trip", {"trip_id": trip["trip_id"], "idempotency_key": "k1"}
    )
    assert first["deleted"] is True
    # A crash-replay of the same delete must not resurrect anything or error.
    replay = await agent._execute_tool(
        "delete_trip", {"trip_id": trip["trip_id"], "idempotency_key": "k1"}
    )
    assert replay["deduplicated"] is True
    assert replay["deleted"] is True


async def test_sqlite_repo_scopes_trips_and_idempotency_per_user(tmp_path, monkeypatch):
    """T5: on a per-user repo, another user's trip looks missing, and the
    dedupe store never leaks results across accounts."""
    import viettravel.storage.sqlite_repo as sqlite_repo
    from viettravel.storage.models import Trip

    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "t5.db"))
    monkeypatch.setattr(sqlite_repo.get_settings(), "database_path", str(tmp_path / "t5.db"))
    sqlite_repo._initialized = False
    try:
        alice = sqlite_repo.SQLiteRepository("user-a")
        bob = sqlite_repo.SQLiteRepository("user-b")

        trip = await alice.create_trip(Trip(title="Alice's trip"))
        assert await bob.get_trip(trip.id) is None  # cross-user -> not found

        await alice.save_idempotent_result("create_trip", "k", {"trip_id": trip.id})
        assert await alice.get_idempotent_result("create_trip", "k") == {"trip_id": trip.id}
        assert await bob.get_idempotent_result("create_trip", "k") is None

        # Session isolation + physical delete (03-C2/D14).
        from viettravel.storage.models import ChatMessage, ChatSession

        session = ChatSession(id="sess-1", user_id="user-a",
                              messages=[ChatMessage(role="user", content="hello")])
        alice.save_chat_session_sync(session)
        assert alice.load_chat_session_sync("sess-1") is not None
        assert bob.load_chat_session_sync("sess-1") is None  # cross-user: nothing
        assert await alice.delete_chat_session("sess-1") is True
        assert alice.load_chat_session_sync("sess-1") is None
        assert await bob.delete_chat_session("sess-1") is False

        # Retention sweep removes expired sessions (C6).
        import time as _time
        old = ChatSession(id="sess-2", user_id="user-a",
                          messages=[ChatMessage(role="user", content="old")])
        alice.save_chat_session_sync(old)
        with closing(sqlite_repo.connect()) as conn, conn:
            conn.execute("update chat_sessions set updated_at = 0 where id = 'sess-2'")
        removed = await alice.cleanup_expired(session_ttl_days=90, approval_ttl_days=180)
        assert removed >= 1
        assert alice.load_chat_session_sync("sess-2") is None
    finally:
        sqlite_repo._initialized = False
