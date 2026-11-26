"""Typed per-turn state: steps, budget, termination reason (02-D1).

One declared object instead of the loop's former local-variable soup. Every
field has exactly one writer (the loop), so there are no merge rules to
declare (02-D2).
"""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from viettravel.config import get_settings


class TerminationReason(str, Enum):
    """Why a turn ended - data, not a log line (02-O7)."""

    COMPLETED = "completed"
    MAX_ITERATIONS = "max_iterations"
    TOKEN_BUDGET = "token_budget"
    WALL_CLOCK = "wall_clock"
    USD_BUDGET = "usd_budget"
    NO_PROGRESS = "no_progress"
    APPROVAL_EXPIRED = "approval_expired"
    AGENT_ERROR = "agent_error"


@dataclass
class StepRecord:
    """One completed step (LLM call or tool dispatch), checkpointed per step."""

    tool: str = ""  # "<llm>" for model calls
    args: dict[str, Any] = field(default_factory=dict)
    outcome_class: str = "ok"  # "ok" or the tool error_class
    summary: str = ""
    ms: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0

    @property
    def signature(self) -> tuple[str, str, str]:
        """(tool, canonical_args, outcome) - the no-progress detector's key."""
        try:
            canonical = json.dumps(self.args, sort_keys=True, ensure_ascii=False, default=str)
        except TypeError:
            canonical = repr(self.args)
        digest = hashlib.sha256(canonical.encode()).hexdigest()[:16]
        return (self.tool, digest, self.outcome_class)


@dataclass
class BudgetUsed:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    usd_est: float = 0.0
    wall_ms: int = 0
    pause_ms: int = 0  # ask_user / approval waits - excluded from wall-clock cap

    @property
    def active_ms(self) -> int:
        return self.wall_ms - self.pause_ms


@dataclass
class TurnState:
    session_id: str = ""
    user_id: str = ""
    turn_id: str = ""
    subgoals: list[str] = field(default_factory=list)
    steps: list[StepRecord] = field(default_factory=list)
    budget: BudgetUsed = field(default_factory=BudgetUsed)
    pending_approval: dict[str, Any] | None = None
    termination_reason: TerminationReason = TerminationReason.COMPLETED
    started_at: float = field(default_factory=time.monotonic)

    # ------------------------------------------------------------ budget
    def derived_usd_cap(self) -> float:
        s = get_settings()
        if s.agent_turn_usd_cap > 0:
            return s.agent_turn_usd_cap
        return (
            s.agent_turn_token_budget / 1_000_000 * s.usd_per_1m_input_tokens
            + s.agent_max_iterations * 2000 / 1_000_000 * s.usd_per_1m_output_tokens
        )

    def over_token_budget(self) -> bool:
        return self.budget.prompt_tokens >= get_settings().agent_turn_token_budget

    def over_wall_clock(self) -> bool:
        return self.budget.active_ms >= get_settings().agent_turn_wall_clock_s * 1000

    def over_usd_budget(self) -> bool:
        return self.budget.usd_est >= self.derived_usd_cap()

    def any_budget_breached(self) -> TerminationReason | None:
        if self.over_token_budget():
            return TerminationReason.TOKEN_BUDGET
        if self.over_wall_clock():
            return TerminationReason.WALL_CLOCK
        if self.over_usd_budget():
            return TerminationReason.USD_BUDGET
        return None

    def add_usage(self, prompt_tokens: int, completion_tokens: int, ms: int, pause_ms: int = 0) -> None:
        s = get_settings()
        self.budget.prompt_tokens += prompt_tokens
        self.budget.completion_tokens += completion_tokens
        self.budget.usd_est += (
            prompt_tokens / 1_000_000 * s.usd_per_1m_input_tokens
            + completion_tokens / 1_000_000 * s.usd_per_1m_output_tokens
        )
        self.budget.wall_ms += ms
        self.budget.pause_ms += pause_ms

    # --------------------------------------------------- no-progress (02-D9)
    def record_step(self, record: StepRecord) -> str | None:
        """Append a step; return a TerminationReason value if the loop is
        going nowhere: the same signature with an error outcome twice, or any
        identical signature three times."""
        self.steps.append(record)
        matches_error = matches_any = 0
        sig = record.signature
        for step in self.steps:
            if step.signature == sig:
                matches_any += 1
            if step.tool == sig[0] and step.signature[1] == sig[1] and step.outcome_class == sig[2] and sig[2] != "ok":
                matches_error += 1
        if sig[2] != "ok" and matches_error >= 2:
            return TerminationReason.NO_PROGRESS
        if matches_any >= 3:
            return TerminationReason.NO_PROGRESS
        return None
