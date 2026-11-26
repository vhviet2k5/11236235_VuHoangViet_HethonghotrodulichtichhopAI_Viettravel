"""Human-in-the-loop approvals for tier-3 tools (05-hitl).

The gate lives in the loop's tool-dispatch path, not in the prompt: a tool
whose spec says `t3_approval` cannot execute until the ledger holds an
`approved` decision for that exact call (tool + canonical args) within the
session. The only approval channel is the human answer callback - generated
control flow cannot self-approve (H1).

Approval UX rules implemented here:
- the request carries the literal args payload plus a rule-built effect
  summary assembled from store reads, never model-written prose (H2);
- a pending request is persisted before waiting, so a restart can resume it
  via idempotent replay (H3/D13);
- three consecutive denials of the same tool trip a session breaker (H6/D7);
- expiry is a defined outcome: the call is cancelled and labelled (H7/D12).
"""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass, field
from typing import Any, Protocol

DECISION_PENDING = "pending"
DECISION_APPROVED = "approved"
DECISION_REJECTED = "rejected"
DECISION_CANCELLED = "cancelled"  # user answered with something else entirely
DECISION_EXPIRED = "expired"

_APPROVE_WORDS = {"approve", "approved", "yes", "y", "ok", "confirm", "go", "đồng ý", "duyet"}
_REJECT_WORDS = {"reject", "rejected", "no", "n", "nope", "deny", "cancel", "stop", "hủy", "huỷ", "không"}
_REJECT_PHRASES = ("từ chối", "không đồng ý", "don't", "do not")


@dataclass
class ApprovalRecord:
    approval_id: str
    session_id: str
    turn_id: str
    tool: str
    args: dict[str, Any] = field(default_factory=dict)
    args_hash: str = ""
    effect: str = ""
    decision: str = DECISION_PENDING
    feedback: str = ""
    requested_at: float = field(default_factory=time.time)
    decided_at: float | None = None


def args_hash(tool: str, args: dict[str, Any]) -> str:
    canonical = json.dumps(args, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(f"{tool}:{canonical}".encode()).hexdigest()[:24]


def parse_approval_answer(answer: str) -> tuple[str, str]:
    """Human answer -> (decision, feedback). Anything that is not clearly an
    approve/reject is treated as the user talking directly (D8's fourth
    resolution): the pending call is cancelled and the text goes back to the
    model as the thing to respond to."""
    text = (answer or "").strip()
    low = text.lower()
    words = low.split()
    if not words:
        return DECISION_CANCELLED, text
    first = words[0].strip(",.:;!?")
    rest = text[len(words[0]):].lstrip(" :,-")
    if first in _APPROVE_WORDS:
        return DECISION_APPROVED, ""
    if first in _REJECT_WORDS or any(low.startswith(p) for p in _REJECT_PHRASES):
        return DECISION_REJECTED, rest
    return DECISION_CANCELLED, text


async def describe_effect(tool: str, args: dict[str, Any], store: Any) -> str:
    """Rule-built, store-read effect summary (H2: never model-written)."""
    if tool == "delete_trip" and store is not None:
        trip = await store.get_trip(args.get("trip_id", ""))
        if trip is None:
            return "Trip not found - nothing would be deleted."
        expenses = await store.list_expenses(trip.id)
        stops = 0
        getter = getattr(store, "get_route_plan", None)  # not every store has plans
        if getter is not None:
            plan = await getter(trip.id)
            stops = len(plan.stops) if plan else 0
        return (
            f"Permanently deletes trip '{trip.title}' "
            f"({stops} map-plan stops, {len(expenses)} cost notes). Cannot be undone."
        )
    if tool == "delete_cost":
        return f"Permanently deletes cost note {args.get('expense_id', '?')}. Cannot be undone."
    if tool == "update_route_plan" and store is not None:
        trip_id = args.get("trip_id") or ""
        getter = getattr(store, "get_route_plan", None)
        existing = await getter(trip_id) if getter is not None and trip_id else None
        old = len(existing.stops) if existing else 0
        new = len(args.get("stops", []))
        return f"Replaces the saved map plan's {old} stops with {new} stops (full overwrite)."
    return f"Executes {tool} - an action that cannot be undone."


class ApprovalLedger(Protocol):
    """Durable, append-only record of approvals (H5), separate from traces."""

    async def record(self, rec: ApprovalRecord) -> None:
        """Insert, or update an existing record by approval_id."""
        ...

    async def get(self, approval_id: str) -> ApprovalRecord | None: ...

    async def find_decision(
        self, session_id: str, turn_id: str, tool: str, hash_: str
    ) -> ApprovalRecord | None: ...

    async def count_denials(self, session_id: str, tool: str) -> int: ...

    async def pending_for_session(self, session_id: str) -> ApprovalRecord | None: ...


class MemoryApprovalLedger:
    """In-process ledger for the CLI and tests (web uses the SQLite repo)."""

    def __init__(self) -> None:
        self._records: dict[str, ApprovalRecord] = {}

    async def record(self, rec: ApprovalRecord) -> None:
        self._records[rec.approval_id] = rec

    async def get(self, approval_id: str) -> ApprovalRecord | None:
        return self._records.get(approval_id)

    async def find_decision(
        self, session_id: str, turn_id: str, tool: str, hash_: str
    ) -> ApprovalRecord | None:
        for rec in self._records.values():
            if (rec.session_id == session_id and rec.tool == tool
                    and rec.args_hash == hash_ and rec.decision != DECISION_PENDING):
                return rec
        return None

    async def count_denials(self, session_id: str, tool: str) -> int:
        return sum(
            1 for rec in self._records.values()
            if rec.session_id == session_id and rec.tool == tool
            and rec.decision in (DECISION_REJECTED, DECISION_CANCELLED)
        )

    async def pending_for_session(self, session_id: str) -> ApprovalRecord | None:
        for rec in self._records.values():
            if rec.session_id == session_id and rec.decision == DECISION_PENDING:
                return rec
        return None
