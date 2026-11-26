"""Trip + expense REST endpoints (token-authed, user-scoped)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from viettravel.storage.models import Expense, Trip, TripUpdate
from viettravel.storage.sqlite_repo import SQLiteRepository

from .deps import RequestUser, get_request_user

router = APIRouter(prefix="/api")


def _repo(user: RequestUser) -> SQLiteRepository:
    return SQLiteRepository(user.user_id)


async def _trip_or_404(repo: SQLiteRepository, trip_id: str) -> Trip:
    trip = await repo.get_trip(trip_id)
    if trip is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Trip not found")
    return trip


class TripCreate(BaseModel):
    title: str
    destination: str | None = None
    status: str = "draft"
    start_date: str | None = None
    end_date: str | None = None
    budget: float | None = None
    notes: str | None = None


class TripPatch(BaseModel):
    title: str | None = None
    destination: str | None = None
    status: str | None = None
    start_date: str | None = None
    end_date: str | None = None
    followed: bool | None = None
    budget: float | None = None
    notes: str | None = None


class ExpenseCreate(BaseModel):
    # Stable client-generated id makes replay after a dropped response safe.
    id: str = Field(default="", max_length=64)
    location: str = ""
    description: str = ""
    amount: float = Field(gt=0)
    category: str = "other"
    spent_at: str | None = None
    payer_user_id: str = ""
    participant_user_ids: list[str] = Field(default_factory=list, max_length=100)


class ExpensePatch(BaseModel):
    location: str | None = None
    description: str | None = None
    amount: float | None = Field(default=None, gt=0)
    category: str | None = None
    spent_at: str | None = None
    payer_user_id: str | None = None
    participant_user_ids: list[str] | None = Field(default=None, max_length=100)


class MemberAdd(BaseModel):
    email: str


class InviteResponse(BaseModel):
    accept: bool


class PollOptionCreate(BaseModel):
    label: str = Field(min_length=1, max_length=200)
    plan_id: str | None = None


class PollCreate(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    kind: str = "destination"
    options: list[PollOptionCreate] = Field(min_length=2, max_length=12)


class PollChoice(BaseModel):
    option_id: str


def _expense_summary(expenses, members: list[dict]) -> tuple[list[dict], list[dict], list[dict]]:
    email_by_user = {member["user_id"]: member["email"] for member in members}
    balances = {member["user_id"]: 0.0 for member in members}
    enriched: list[dict] = []
    for expense in expenses:
        participant_ids = [uid for uid in expense.participant_user_ids if uid in balances]
        if not participant_ids:
            participant_ids = [expense.user_id]
        payer_id = expense.payer_user_id or expense.user_id
        per_person = expense.amount / len(participant_ids)
        shares = []
        allocated = 0.0
        for index, user_id in enumerate(participant_ids):
            share = (
                round(expense.amount - allocated, 2)
                if index == len(participant_ids) - 1
                else round(per_person, 2)
            )
            allocated += share
            balances[user_id] = round(balances.get(user_id, 0.0) - share, 2)
            shares.append({
                "user_id": user_id,
                "email": email_by_user.get(user_id, ""),
                "amount": share,
            })
        balances[payer_id] = round(balances.get(payer_id, 0.0) + expense.amount, 2)
        enriched.append({
            **expense.model_dump(),
            "payer_email": email_by_user.get(payer_id, ""),
            "participants": shares,
        })
    balance_rows = [
        {"user_id": uid, "email": email_by_user.get(uid, ""), "balance": round(value, 2)}
        for uid, value in balances.items()
    ]
    debtors = [[uid, -value] for uid, value in balances.items() if value < -0.01]
    creditors = [[uid, value] for uid, value in balances.items() if value > 0.01]
    settlements: list[dict] = []
    debtor_index = creditor_index = 0
    while debtor_index < len(debtors) and creditor_index < len(creditors):
        debtor_id, debt = debtors[debtor_index]
        creditor_id, credit = creditors[creditor_index]
        amount = round(min(debt, credit), 2)
        settlements.append({
            "from_user_id": debtor_id,
            "from_email": email_by_user.get(debtor_id, ""),
            "to_user_id": creditor_id,
            "to_email": email_by_user.get(creditor_id, ""),
            "amount": amount,
        })
        debtors[debtor_index][1] = round(debt - amount, 2)
        creditors[creditor_index][1] = round(credit - amount, 2)
        if debtors[debtor_index][1] <= 0.01:
            debtor_index += 1
        if creditors[creditor_index][1] <= 0.01:
            creditor_index += 1
    return enriched, balance_rows, settlements


@router.get("/trips")
async def list_trips(user: RequestUser = Depends(get_request_user)) -> list[dict[str, Any]]:
    repo = _repo(user)
    # Legacy orphan plans get a trip so My Trips is the single source of truth.
    await repo.backfill_plan_trips()
    trips = await repo.list_trips()
    return [{**t.model_dump(), "role": repo.trip_role(t.id) or "member"} for t in trips]


@router.post("/trips", status_code=201)
async def create_trip(body: TripCreate, user: RequestUser = Depends(get_request_user)) -> dict[str, Any]:
    trip = await _repo(user).create_trip(
        Trip(
            title=body.title,
            destination=body.destination,
            status=body.status,
            start_date=body.start_date,
            end_date=body.end_date,
            budget=body.budget,
            notes=body.notes,
        )
    )
    return trip.model_dump()


@router.get("/trips/{trip_id}")
async def get_trip(trip_id: str, user: RequestUser = Depends(get_request_user)) -> dict[str, Any]:
    repo = _repo(user)
    trip = await _trip_or_404(repo, trip_id)
    expenses = await repo.list_expenses(trip_id)
    plans = repo.list_trip_plans(trip_id)
    finalized = repo.get_finalized_plan(trip_id)
    members = repo.list_trip_members(trip_id)
    expense_rows, balances, settlements = _expense_summary(expenses, members)
    totals = SQLiteRepository._totals(expenses)  # noqa: SLF001
    return {
        "trip": trip.model_dump(),
        "current_user_id": user.user_id,
        "role": repo.trip_role(trip_id),
        "members": members,
        "latest_plan": finalized.payload if finalized else None,
        "plan_suggestions": [p.model_dump(mode="json") for p in plans],
        "expenses": [
            {**row, "author_email": next((m["email"] for m in members if m["user_id"] == row["user_id"]), ""),
             "can_edit": row["user_id"] == user.user_id}
            for row in expense_rows
        ],
        "expense_balances": balances,
        "settlements": settlements,
        "polls": repo.list_trip_polls(trip_id),
        "invite": repo.get_active_trip_invite(trip_id) if repo.trip_role(trip_id) == "owner" else None,
        "invite_responses": repo.list_invite_responses(trip_id) if repo.trip_role(trip_id) == "owner" else [],
        "totals_by_location": totals,
        "total_spent": round(sum(e.amount for e in expenses), 2),
    }


@router.post("/trips/{trip_id}/invite", status_code=201)
async def create_trip_invite(
    trip_id: str, user: RequestUser = Depends(get_request_user)
) -> dict[str, Any]:
    repo = _repo(user)
    await _trip_or_404(repo, trip_id)
    try:
        return repo.create_trip_invite(trip_id)
    except PermissionError as exc:
        raise HTTPException(status.HTTP_403_FORBIDDEN, str(exc)) from exc


@router.get("/trip-invites/{code}")
async def preview_trip_invite(
    code: str, user: RequestUser = Depends(get_request_user)
) -> dict[str, Any]:
    preview = _repo(user).get_invite_preview(code)
    if preview is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Invitation not found or expired")
    return preview


@router.post("/trip-invites/{code}/respond")
async def respond_trip_invite(
    code: str, body: InviteResponse, user: RequestUser = Depends(get_request_user)
) -> dict[str, Any]:
    try:
        return _repo(user).respond_to_trip_invite(code, body.accept)
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc


@router.post("/trips/{trip_id}/polls", status_code=201)
async def create_trip_poll(
    trip_id: str, body: PollCreate, user: RequestUser = Depends(get_request_user)
) -> dict[str, Any]:
    repo = _repo(user)
    await _trip_or_404(repo, trip_id)
    try:
        return repo.create_poll(
            trip_id, body.title, body.kind,
            [option.model_dump() for option in body.options],
        )
    except PermissionError as exc:
        raise HTTPException(status.HTTP_403_FORBIDDEN, str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc


@router.post("/polls/{poll_id}/vote")
async def vote_trip_poll(
    poll_id: str, body: PollChoice, user: RequestUser = Depends(get_request_user)
) -> dict[str, Any]:
    try:
        return _repo(user).vote_poll(poll_id, body.option_id)
    except PermissionError as exc:
        raise HTTPException(status.HTTP_403_FORBIDDEN, str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc


@router.post("/polls/{poll_id}/close")
async def close_trip_poll(
    poll_id: str, body: PollChoice, user: RequestUser = Depends(get_request_user)
) -> dict[str, Any]:
    try:
        return _repo(user).close_poll(poll_id, body.option_id)
    except PermissionError as exc:
        raise HTTPException(status.HTTP_403_FORBIDDEN, str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc


@router.post("/trips/{trip_id}/members", status_code=201)
async def add_trip_member(
    trip_id: str, body: MemberAdd, user: RequestUser = Depends(get_request_user)
) -> dict[str, Any]:
    repo = _repo(user)
    await _trip_or_404(repo, trip_id)
    try:
        return repo.add_trip_member(trip_id, body.email)
    except PermissionError as exc:
        raise HTTPException(status.HTTP_403_FORBIDDEN, str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc


@router.delete("/trips/{trip_id}/members/{member_user_id}")
async def remove_trip_member(
    trip_id: str, member_user_id: str, user: RequestUser = Depends(get_request_user)
) -> dict[str, bool]:
    repo = _repo(user)
    await _trip_or_404(repo, trip_id)
    try:
        removed = repo.remove_trip_member(trip_id, member_user_id)
    except PermissionError as exc:
        raise HTTPException(status.HTTP_403_FORBIDDEN, str(exc)) from exc
    if not removed:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Member not found")
    return {"removed": True}


@router.post("/trips/{trip_id}/plans/{plan_id}/finalize")
async def finalize_trip_plan(
    trip_id: str, plan_id: str, user: RequestUser = Depends(get_request_user)
) -> dict[str, Any]:
    repo = _repo(user)
    await _trip_or_404(repo, trip_id)
    try:
        plan = repo.finalize_trip_plan(trip_id, plan_id)
    except PermissionError as exc:
        raise HTTPException(status.HTTP_403_FORBIDDEN, str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    return plan.model_dump(mode="json")


@router.patch("/trips/{trip_id}")
async def update_trip(
    trip_id: str, body: TripPatch, user: RequestUser = Depends(get_request_user)
) -> dict[str, Any]:
    repo = _repo(user)
    await _trip_or_404(repo, trip_id)
    patch = TripUpdate(**body.model_dump(exclude_unset=True))
    trip = await repo.update_trip(trip_id, patch)
    if trip is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Trip not found")
    return trip.model_dump()


@router.delete("/trips/{trip_id}")
async def delete_trip(trip_id: str, user: RequestUser = Depends(get_request_user)) -> dict[str, bool]:
    repo = _repo(user)
    await _trip_or_404(repo, trip_id)
    return {"deleted": await repo.delete_trip(trip_id)}


@router.post("/trips/{trip_id}/follow")
async def toggle_follow(trip_id: str, user: RequestUser = Depends(get_request_user)) -> dict[str, Any]:
    repo = _repo(user)
    trip = await _trip_or_404(repo, trip_id)
    updated = await repo.update_trip(trip_id, TripUpdate(followed=not trip.followed))
    return {"followed": bool(updated and updated.followed)}


@router.post("/trips/{trip_id}/expenses", status_code=201)
async def add_expense(
    trip_id: str, body: ExpenseCreate, user: RequestUser = Depends(get_request_user)
) -> dict[str, Any]:
    repo = _repo(user)
    await _trip_or_404(repo, trip_id)
    try:
        expense = await repo.add_expense(Expense(trip_id=trip_id, **body.model_dump()))
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    return expense.model_dump()


@router.get("/trips/{trip_id}/expenses")
async def list_expenses(trip_id: str, user: RequestUser = Depends(get_request_user)) -> list[dict[str, Any]]:
    repo = _repo(user)
    await _trip_or_404(repo, trip_id)
    expenses = await repo.list_expenses(trip_id)
    return [e.model_dump() for e in expenses]


@router.patch("/expenses/{expense_id}")
async def update_expense(
    expense_id: str, body: ExpensePatch, user: RequestUser = Depends(get_request_user)
) -> dict[str, Any]:
    patch = body.model_dump(exclude_unset=True)
    try:
        expense = await _repo(user).update_expense(expense_id, patch)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    if expense is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Expense not found")
    return expense.model_dump()


@router.delete("/expenses/{expense_id}")
async def delete_expense(expense_id: str, user: RequestUser = Depends(get_request_user)) -> dict[str, bool]:
    return {"deleted": await _repo(user).delete_expense(expense_id)}


@router.get("/plans")
async def list_plans(user: RequestUser = Depends(get_request_user)) -> list[dict[str, Any]]:
    """Saved agent itineraries, newest first."""
    plans = _repo(user).list_plans()
    out = []
    for p in plans:
        row = p.model_dump(mode="json")
        row["created_at"] = (
            datetime.fromtimestamp(p.created_at, tz=timezone.utc).isoformat()
            if p.created_at
            else None
        )
        out.append(row)
    return out
