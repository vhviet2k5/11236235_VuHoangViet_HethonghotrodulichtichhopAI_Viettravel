"""Group trip access, plan suggestions and shared expenses."""

from __future__ import annotations

import time
from contextlib import closing

import pytest

from viettravel.storage import sqlite_repo
from viettravel.storage.models import Expense, SavedPlan, Trip
from server.trips import _expense_summary


@pytest.fixture()
def group_repos(tmp_path, monkeypatch):
    monkeypatch.setattr(sqlite_repo.get_settings(), "database_path", str(tmp_path / "sharing.db"))
    sqlite_repo._initialized = False
    owner = sqlite_repo.SQLiteRepository("owner-id")
    with closing(sqlite_repo.connect()) as conn, conn:
        for user_id, email in (
            ("owner-id", "owner@example.com"),
            ("member-id", "member@example.com"),
            ("outsider-id", "outsider@example.com"),
        ):
            conn.execute(
                "insert into users (id, email, password_hash, created_at) values (?, ?, 'test', ?)",
                (user_id, email, time.time()),
            )
    yield owner, sqlite_repo.SQLiteRepository("member-id"), sqlite_repo.SQLiteRepository("outsider-id")
    sqlite_repo._initialized = False


async def test_group_member_can_view_suggest_and_record_cost_but_not_finalize(group_repos):
    owner, member, outsider = group_repos
    trip = await owner.create_trip(Trip(title="Ninh Bình cùng nhóm"))

    added = owner.add_trip_member(trip.id, "MEMBER@example.com")
    assert added["user_id"] == "member-id"
    assert owner.trip_role(trip.id) == "owner"
    assert member.trip_role(trip.id) == "member"
    assert await member.get_trip(trip.id) is not None
    assert await outsider.get_trip(trip.id) is None
    assert [item.id for item in await member.list_trips()] == [trip.id]

    cost = await member.add_expense(
        Expense(trip_id=trip.id, location="Tràng An", description="Vé thuyền", amount=250_000)
    )
    assert cost.user_id == "member-id"
    assert [item.id for item in await owner.list_expenses(trip.id)] == [cost.id]

    suggestion = member.save_plan_sync(
        SavedPlan(
            trip_id=trip.id,
            payload={"plan_id": "suggestion", "title": "Đi Tràng An", "days": [], "tips": []},
        )
    )
    assert suggestion.status == "suggested"
    assert owner.list_trip_plans(trip.id)[0].author_email == "member@example.com"
    with pytest.raises(PermissionError):
        member.finalize_trip_plan(trip.id, suggestion.id)

    final = owner.finalize_trip_plan(trip.id, suggestion.id)
    assert final.status == "finalized"
    assert member.get_finalized_plan(trip.id).id == suggestion.id


async def test_replayed_offline_expense_keeps_one_row(group_repos):
    owner, _, _ = group_repos
    trip = await owner.create_trip(Trip(title="Chi phí offline"))
    note = Expense(
        id="offline-request-123", trip_id=trip.id, description="Vé tham quan",
        amount=120_000, payer_user_id="owner-id", participant_user_ids=["owner-id"],
    )
    first = await owner.add_expense(note)
    replay = await owner.add_expense(note)
    assert first.id == replay.id == "offline-request-123"
    assert len(await owner.list_expenses(trip.id)) == 1


async def test_only_owner_manages_members_and_removal_revokes_access(group_repos):
    owner, member, _ = group_repos
    trip = await owner.create_trip(Trip(title="Huế"))

    with pytest.raises(LookupError):
        owner.add_trip_member(trip.id, "missing@example.com")
    owner.add_trip_member(trip.id, "member@example.com")
    with pytest.raises(PermissionError):
        member.add_trip_member(trip.id, "outsider@example.com")

    assert owner.remove_trip_member(trip.id, "member-id") is True
    assert await member.get_trip(trip.id) is None


async def test_share_code_supports_decline_and_accept(group_repos):
    owner, member, outsider = group_repos
    trip = await owner.create_trip(Trip(title="Đi Ninh Bình"))
    invite = owner.create_trip_invite(trip.id)

    preview = member.get_invite_preview(invite["code"].lower())
    assert preview is not None
    assert preview["title"] == "Đi Ninh Bình"
    assert preview["response_status"] is None

    declined = outsider.respond_to_trip_invite(invite["code"], False)
    assert declined == {"trip_id": trip.id, "status": "declined"}
    assert await outsider.get_trip(trip.id) is None

    accepted = member.respond_to_trip_invite(invite["code"], True)
    assert accepted == {"trip_id": trip.id, "status": "accepted"}
    assert member.trip_role(trip.id) == "member"
    assert await member.get_trip(trip.id) is not None
    responses = owner.list_invite_responses(trip.id)
    assert {row["status"] for row in responses} == {"accepted", "declined"}


async def test_group_votes_and_owner_closes_itinerary_poll(group_repos):
    owner, member, _ = group_repos
    trip = await owner.create_trip(Trip(title="Bình chọn lịch trình"))
    owner.add_trip_member(trip.id, "member@example.com")
    plan_a = owner.save_plan_sync(SavedPlan(
        trip_id=trip.id,
        payload={"plan_id": "a", "title": "Tràng An trước", "days": [], "tips": []},
    ))
    plan_b = member.save_plan_sync(SavedPlan(
        trip_id=trip.id,
        payload={"plan_id": "b", "title": "Tam Cốc trước", "days": [], "tips": []},
    ))

    poll = owner.create_poll(trip.id, "Chọn lịch trình", "itinerary", [
        {"label": "Phương án Tràng An", "plan_id": plan_a.id},
        {"label": "Phương án Tam Cốc", "plan_id": plan_b.id},
    ])
    option_b = poll["options"][1]
    voted = member.vote_poll(poll["id"], option_b["id"])
    assert voted["my_option_id"] == option_b["id"]
    assert voted["options"][1]["vote_count"] == 1
    with pytest.raises(PermissionError):
        member.close_poll(poll["id"], option_b["id"])

    closed = owner.close_poll(poll["id"], option_b["id"])
    assert closed["status"] == "closed"
    assert closed["selected_option_id"] == option_b["id"]
    assert owner.get_finalized_plan(trip.id).id == plan_b.id
    with pytest.raises(ValueError):
        owner.close_poll(poll["id"], poll["options"][0]["id"])


async def test_expense_payer_participants_and_automatic_settlement(group_repos):
    owner, member, outsider = group_repos
    trip = await owner.create_trip(Trip(title="Chia tiền nhóm"))
    owner.add_trip_member(trip.id, "member@example.com")
    owner.add_trip_member(trip.id, "outsider@example.com")
    expense = await member.add_expense(Expense(
        trip_id=trip.id,
        description="Bữa tối",
        amount=300_000,
        payer_user_id="owner-id",
        participant_user_ids=["owner-id", "member-id", "outsider-id"],
    ))
    assert expense.payer_user_id == "owner-id"
    assert expense.participant_user_ids == ["owner-id", "member-id", "outsider-id"]

    expenses = await owner.list_expenses(trip.id)
    rows, balances, settlements = _expense_summary(expenses, owner.list_trip_members(trip.id))
    assert [part["amount"] for part in rows[0]["participants"]] == [100_000, 100_000, 100_000]
    assert {row["user_id"]: row["balance"] for row in balances} == {
        "owner-id": 200_000,
        "member-id": -100_000,
        "outsider-id": -100_000,
    }
    assert sum(item["amount"] for item in settlements) == 200_000
