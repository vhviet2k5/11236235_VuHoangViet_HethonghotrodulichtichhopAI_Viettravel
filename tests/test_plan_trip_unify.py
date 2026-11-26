"""Plans and trips are one concept: every saved plan is backed by a trip.

Covers the supervisor auto-linking a trip onto plan_card payloads and the
repository backfill/cascade that keep My Trips the single source of truth.
"""

from __future__ import annotations

import asyncio

import pytest

from viettravel.agent.supervisor import SupervisorAgent
from viettravel.storage import sqlite_repo
from viettravel.storage.models import SavedPlan, Trip
from viettravel.storage.models import ChatMessage, ChatSession
from server.chat import UserSessionStore

from test_trip_tools import FakeTripStore


# ------------------------------------------------------- supervisor auto-link


def _plan_args() -> dict:
    return {
        "title": "2 ngày Hạ Long",
        "destination": "Hạ Long",
        "days": [{"date": "2026-09-01", "stops": [{"name": "Vịnh Hạ Long", "lat": 20.9101, "lon": 107.1839}]}],
        "tips": ["Mang ô"],
    }


async def test_build_plan_without_a_trip_creates_and_links_one():
    store = FakeTripStore()
    agent = SupervisorAgent(trips=store)

    result = await agent._execute_tool("build_plan", _plan_args())

    assert result["trip_id"] == "t1"
    assert result["saved"] is False  # no session store in this test, trip still made
    [trip] = store.trips.values()
    assert trip.title == "2 ngày Hạ Long"
    assert trip.destination == "Hạ Long"
    assert trip.status == "planning"


async def test_build_plan_with_active_trip_reuses_it():
    store = FakeTripStore()
    agent = SupervisorAgent(trips=store, active_trip_id="t9")

    result = await agent._execute_tool("build_plan", _plan_args())

    assert result["trip_id"] == "t9"
    assert store.trips == {}  # nothing auto-created


async def test_build_plan_without_trip_store_stays_trip_less():
    agent = SupervisorAgent()  # CLI/tests: no trips repo, no sessions

    result = await agent._execute_tool("build_plan", _plan_args())

    assert result["trip_id"] is None


# ------------------------------------------------------- repository behaviour


@pytest.fixture()
def repo(tmp_path, monkeypatch):
    monkeypatch.setattr(sqlite_repo.get_settings(), "database_path", str(tmp_path / "unify.db"))
    sqlite_repo._initialized = False
    return sqlite_repo.SQLiteRepository("user-a")


async def test_backfill_gives_orphan_plans_trips_exactly_once(repo):
    repo.save_plan_sync(
        SavedPlan(payload={"title": "Huế 3 ngày", "destination": "Huế"}, trip_id=None)
    )
    repo.save_plan_sync(
        SavedPlan(payload={"title": "Đã có chuyến", "destination": "Đà Nẵng"}, trip_id="t-existing")
    )

    linked = await repo.backfill_plan_trips()
    assert linked == 1

    trips = await repo.list_trips()
    [trip] = trips
    assert trip.title == "Huế 3 ngày"
    assert trip.destination == "Huế"
    assert trip.status == "planning"
    [plan] = [p for p in repo.list_plans() if p.payload["title"] == "Huế 3 ngày"]
    assert plan.trip_id == trip.id

    # Second run is a no-op.
    assert await repo.backfill_plan_trips() == 0


async def test_backfill_tolerates_unreadable_payload(repo):
    repo.save_plan_sync(SavedPlan(payload={"destination": "Phú Quốc"}, trip_id=None))
    await repo.backfill_plan_trips()
    [trip] = await repo.list_trips()
    assert trip.title == "Chuyến đi Phú Quốc"


async def test_delete_trip_removes_its_plans(repo):
    trip = await repo.create_trip(Trip(title="Nha Trang"))
    repo.save_plan_sync(SavedPlan(payload={"title": "p"}, trip_id=trip.id))

    assert await repo.delete_trip(trip.id) is True
    assert await repo.list_trips() == []
    assert repo.list_plans() == []


async def test_same_chat_revisions_use_one_trip(repo):
    session_id = "ninh-binh-chat"
    sessions = UserSessionStore(repo)
    agent = SupervisorAgent(trips=repo, sessions=sessions)
    agent.memory.session_id = session_id

    first = await agent._execute_tool("build_plan", _plan_args())
    sessions.save_chat_session(ChatSession(
        id=session_id, messages=[ChatMessage(role="user", content="Lên lịch trình")]
    ))
    assert repo.linked_chat_trip_sync(session_id) == first["trip_id"]

    for title in ("Lịch trình lần hai", "Lịch trình lần ba"):
        revised = _plan_args() | {"title": title}
        next_agent = SupervisorAgent(trips=repo, sessions=sessions,
                                     active_trip_id=repo.linked_chat_trip_sync(session_id))
        next_agent.memory.session_id = session_id
        result = await next_agent._execute_tool("build_plan", revised)
        assert result["trip_id"] == first["trip_id"]

    assert len(await repo.list_trips()) == 1
    assert len(repo.list_trip_plans(first["trip_id"])) == 3


async def test_create_trip_tool_then_plan_reuses_chat_trip(repo):
    agent = SupervisorAgent(trips=repo, sessions=UserSessionStore(repo))
    agent.memory.session_id = "created-by-tool"
    created = await agent._execute_tool("create_trip", {"title": "Ninh Bình", "destination": "Ninh Bình"})
    planned = await agent._execute_tool("build_plan", _plan_args())
    assert planned["trip_id"] == created["trip_id"]
    assert len(await repo.list_trips()) == 1


def _run(coro):
    return asyncio.run(coro)


if __name__ == "__main__":
    pytest.main([__file__])
