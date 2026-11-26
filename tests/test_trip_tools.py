"""Tests for the agent's trip/expense management tools (fake TripStore)."""

from __future__ import annotations

import asyncio

from viettravel.agent.supervisor import TOOL_SPECS, SupervisorAgent
from viettravel.storage.models import Expense, Trip, TripUpdate


class FakeTripStore:
    def __init__(self) -> None:
        self.trips: dict[str, Trip] = {}
        self.expenses: dict[str, list[Expense]] = {}

    async def create_trip(self, trip: Trip) -> Trip:
        trip.id = f"t{len(self.trips) + 1}"
        self.trips[trip.id] = trip
        return trip

    async def get_trip(self, trip_id: str) -> Trip | None:
        return self.trips.get(trip_id)

    async def list_trips(self) -> list[Trip]:
        return list(self.trips.values())

    async def update_trip(self, trip_id: str, patch: TripUpdate) -> Trip | None:
        trip = self.trips.get(trip_id)
        if trip is None:
            return None
        data = {k: v for k, v in patch.model_dump().items() if v is not None}
        updated = trip.model_copy(update=data)
        self.trips[trip_id] = updated
        return updated

    async def delete_trip(self, trip_id: str) -> bool:
        return self.trips.pop(trip_id, None) is not None

    async def add_expense(self, expense: Expense) -> Expense:
        expense.id = f"e{len(self.expenses) + 1}"
        self.expenses.setdefault(expense.trip_id, []).append(expense)
        return expense

    async def list_expenses(self, trip_id: str) -> list[Expense]:
        return list(self.expenses.get(trip_id, []))

    async def delete_expense(self, expense_id: str) -> bool:
        for items in self.expenses.values():
            for i, e in enumerate(items):
                if e.id == expense_id:
                    items.pop(i)
                    return True
        return False


def _agent(store: FakeTripStore) -> SupervisorAgent:
    return SupervisorAgent(trips=store)


def test_create_list_update_delete_trip():
    store = FakeTripStore()
    agent = _agent(store)
    run = asyncio.run

    created = run(agent._execute_tool(
        "create_trip", {"title": "Da Lat", "destination": "Da Lat", "budget": 5000000}
    ))
    assert created["created"] is True
    assert created["trip_id"] == "t1"

    listed = run(agent._execute_tool("list_trips", {}))
    assert listed["trips"][0]["title"] == "Da Lat"

    updated = run(agent._execute_tool("update_trip", {"trip_id": "t1", "status": "ongoing"}))
    assert updated["updated"] is True
    assert updated["trip"]["status"] == "ongoing"

    followed = run(agent._execute_tool("follow_trip", {"trip_id": "t1"}))
    assert followed["followed"] is True
    assert followed["status"] == "ongoing"

    deleted = run(agent._execute_tool("delete_trip", {"trip_id": "t1"}))
    assert deleted["deleted"] is True
    assert run(agent._tool_list_trips())["trips"] == []


def test_cost_notes_and_totals():
    store = FakeTripStore()
    agent = _agent(store)
    run = asyncio.run
    trip = run(agent._execute_tool("create_trip", {"title": "Saigon"}))

    run(agent._execute_tool(
        "add_cost_note",
        {"trip_id": trip["trip_id"], "amount": 150000, "location": "Ben Thanh", "category": "food"},
    ))
    run(agent._execute_tool(
        "add_cost_note",
        {"trip_id": trip["trip_id"], "amount": 60000, "location": "Ben Thanh"},
    ))

    costs = run(agent._execute_tool("get_spending_summary", {"trip_id": trip["trip_id"]}))
    assert costs["total_spent"] == 210000
    assert costs["totals_by_location"] == {"Ben Thanh": 210000.0}

    expense_id = costs["expenses"][0]["id"]
    removed = run(agent._execute_tool("delete_cost", {"expense_id": expense_id}))
    assert removed["deleted"] is True
    costs2 = run(agent._execute_tool("get_spending_summary", {"trip_id": trip["trip_id"]}))
    assert costs2["total_spent"] == 60000


async def test_spending_summary_across_all_trips():
    store = FakeTripStore()
    agent = SupervisorAgent(trips=store)
    t1 = await agent._execute_tool("create_trip", {"title": "Hue"})
    t2 = await agent._execute_tool("create_trip", {"title": "Hoi An"})
    await agent._execute_tool("add_cost_note", {"trip_id": t1["trip_id"], "amount": 100000, "location": "Hue"})
    await agent._execute_tool("add_cost_note", {"trip_id": t2["trip_id"], "amount": 50000, "location": "Hoi An"})

    summary = await agent._execute_tool("get_spending_summary", {})
    assert summary["scope"] == "all_trips"
    assert summary["trip_count"] == 2
    assert summary["total_spent"] == 150000
    assert summary["totals_by_location"] == {"Hue": 100000.0, "Hoi An": 50000.0}


def test_tools_require_store():
    agent = SupervisorAgent()
    try:
        asyncio.run(agent._execute_tool("create_trip", {"title": "X"}))
    except RuntimeError:
        pass
    else:
        raise AssertionError("expected RuntimeError without a trip store")


def test_management_tool_schemas_registered():
    names = {s.name for s in TOOL_SPECS}
    expected = {
        "create_trip",
        "list_trips",
        "get_trip_detail",
        "update_trip",
        "delete_trip",
        "follow_trip",
        "add_cost_note",
        "get_spending_summary",
        "delete_cost",
    }
    assert expected <= names
