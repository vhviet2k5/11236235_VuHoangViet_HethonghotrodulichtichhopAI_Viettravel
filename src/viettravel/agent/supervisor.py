"""Supervisor agent: function-calling loop orchestrating tools + sub-agents.

Emits typed protocol events (async generator) which the CLI renders and the
future web app can consume directly.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
import unicodedata
import uuid
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextvars import ContextVar
from datetime import date, timedelta
from typing import Any, Protocol

logger = logging.getLogger(__name__)

_DEGRADED_MESSAGE = (
    "I can't reach the planning model right now - the Map planner still works, "
    "and your trips and plans are safe. Please try again in a little while."
)

# A question card is a phone screen, not a dropdown: more than 3 tappable
# answers and the user scrolls instead of deciding. Anything beyond the cap is
# dropped (free text always stays available for the long tail).
MAX_ASK_OPTIONS = 3
MAX_PLACE_SEARCHES_PER_TURN = 3

from viettravel.agent.approvals import (
    ApprovalLedger,
    ApprovalRecord,
    MemoryApprovalLedger,
    args_hash as approval_args_hash,
    describe_effect,
    parse_approval_answer,
    DECISION_APPROVED,
    DECISION_CANCELLED,
    DECISION_EXPIRED,
    DECISION_PENDING,
    DECISION_REJECTED,
)
from viettravel.agent.guardrails import (
    InputGuard,
    OutputGuard,
    sanitize_event,
    scan_news_items,
)
from viettravel.agent.context import compact_messages
from viettravel.agent.memory import ConversationMemory
from viettravel.agent.registry import (
    CONTROL,
    T1_READ,
    T2_WRITE,
    T3_APPROVAL,
    IdempotencyStore,
    MemoryIdempotencyStore,
    ToolError,
    ToolSpec,
    cap_tool_result,
    execute_tool,
    tool_error_payload,
)
from viettravel.agent.turn_state import StepRecord, TerminationReason, TurnState
from viettravel.agent.subagents.news_agent import run_news_agent
from viettravel.agent.subagents.weather_agent import run_weather_agent
from viettravel.config import get_settings
from viettravel.i18n.translate import t
from viettravel.llm.client import get_llm
from viettravel.llm.gateway import BudgetExceeded, CircuitOpen, get_gateway
from viettravel.places import catalog, meta_store
from viettravel.places.geo import places_within_corridor
from viettravel.planner.verdict import combine_verdict
from viettravel.protocol.events import (
    AgentMessage,
    ApprovalRequest,
    ApprovalResult,
    AskUser,
    AskUserOption,
    ErrorEvent,
    MapCard,
    PlaceRef,
    PlanCard,
    PlanDay,
    PlanStop,
    Refusal,
    RouteCard,
    RouteLeg,
    RouteStop,
    Status,
    Suggestion,
    TrafficAlert,
    WeatherCard,
)
from viettravel.session.manager import SessionManager
from viettravel.storage.models import (
    Expense,
    RoutePlan,
    RouteStopRef,
    SavedPlan,
    Trip,
    TripUpdate,
)
from viettravel.tools.geocode import resolve_vietnam_location
from viettravel.tools.poi_search import search_pois
from viettravel.tools.route_planner import route_with_geometry
from viettravel.tools.weather import get_forecast
from viettravel.agent.prompts import PROMPT_VERSION, load_prompt


class TripStore(Protocol):
    """Async trip/expense persistence used by management tools."""

    async def create_trip(self, trip: Trip) -> Trip: ...

    async def get_trip(self, trip_id: str) -> Trip | None: ...

    async def list_trips(self) -> list[Trip]: ...

    async def update_trip(self, trip_id: str, patch: TripUpdate) -> Trip | None: ...

    async def delete_trip(self, trip_id: str) -> bool: ...

    async def add_expense(self, expense: Expense) -> Expense: ...

    async def list_expenses(self, trip_id: str) -> list[Expense]: ...

    async def delete_expense(self, expense_id: str) -> bool: ...

    async def get_route_plan(self, trip_id: str) -> RoutePlan | None: ...

    async def upsert_route_plan(self, plan: RoutePlan) -> RoutePlan: ...


class SupervisorAgent:
    """Pure agent orchestration. Knows nothing about terminals or auth:
    it only talks to a SessionManager (optional) for saving plans/sessions."""

    def __init__(
        self,
        memory: ConversationMemory | None = None,
        sessions: SessionManager | None = None,
        ask_user_callback: Callable[[AskUser], Awaitable[str]] | None = None,
        trips: TripStore | None = None,
        active_trip_id: str | None = None,
        dedupe: IdempotencyStore | None = None,
        approvals: ApprovalLedger | None = None,
        user_id: str = "",
    ) -> None:
        self.memory = memory or ConversationMemory()
        self.sessions = sessions
        self.ask_user_callback = ask_user_callback
        self.trips = trips
        self.active_trip_id = active_trip_id
        self.user_id = user_id
        # Write tools dedupe on idempotency_key; in-memory by default (CLI),
        # SQLite-backed on the web server.
        self.dedupe: IdempotencyStore = dedupe or MemoryIdempotencyStore()
        # Tier-3 approvals; in-memory by default (CLI), SQLite-backed on web.
        self.approvals: ApprovalLedger = approvals or MemoryApprovalLedger()
        self.input_guard = InputGuard()
        self.output_guard = OutputGuard()

    # ------------------------------------------------------------------ chat

    _HUMAN_REASONS = {
        TerminationReason.MAX_ITERATIONS: "đã đạt giới hạn bước xử lý",
        TerminationReason.TOKEN_BUDGET: "đã hết ngân sách token của lượt này",
        TerminationReason.WALL_CLOCK: "thời gian xử lý vượt giới hạn",
        TerminationReason.USD_BUDGET: "đã đạt giới hạn chi phí của lượt này",
        TerminationReason.NO_PROGRESS: "một thao tác bị lặp lại mà không có tiến triển",
        TerminationReason.APPROVAL_EXPIRED: "không nhận được xác nhận kịp thời",
    }

    @staticmethod
    def _read_cache_key(name: str, args: dict[str, Any]) -> tuple[str, str]:
        """Stable per-turn identity for a read-only tool invocation.

        Empty optional fields do not make a fresh lookup. Conditions also
        normalize the single-date spelling used by some models so an
        equivalent weather/crowd check cannot be repeated under a new key.
        """
        normalized = {k: v for k, v in args.items() if v not in (None, "", [], {})}
        if name == "check_conditions":
            start = normalized.get("start_date") or normalized.get("visit_date") or ""
            end = normalized.get("end_date") or start
            normalized = {
                "location": str(normalized.get("location", "")).strip().casefold(),
                "start_date": start,
                "end_date": end,
            }
        canonical = json.dumps(normalized, sort_keys=True, ensure_ascii=False, default=str)
        return name, canonical

    @staticmethod
    def _normalized_text(value: str) -> str:
        normalized = "".join(
            ch for ch in unicodedata.normalize("NFD", value.casefold())
            if unicodedata.category(ch) != "Mn"
        )
        return " ".join(normalized.split())

    @classmethod
    def _keeps_warned_plan(cls, answer: str) -> bool:
        """Recognise a user's choice to continue despite a weather warning."""
        normalized = cls._normalized_text(answer)
        return any(phrase in normalized for phrase in (
            "giu nguyen", "giu ngay", "tiep tuc", "van di", "chap nhan",
            "khong muon doi", "khong doi",
            "keep current", "keep the plan", "continue", "go anyway",
        ))

    @classmethod
    def _declines_warned_plan(cls, answer: str) -> bool:
        """Recognise an explicit choice to stop rather than plan in bad weather."""
        normalized = cls._normalized_text(answer)
        return any(phrase in normalized for phrase in (
            "khong tiep tuc", "dung lai", "ket thuc", "huy ke hoach",
            "khong len ke hoach", "stop", "cancel", "do not continue",
        ))

    @classmethod
    def _is_plan_request(cls, user_input: str) -> bool:
        normalized = cls._normalized_text(user_input)
        return any(phrase in normalized for phrase in (
            "lap lich trinh", "tao lich trinh", "len ke hoach",
            "lap ke hoach", "plan my trip", "create itinerary",
        ))

    async def chat(self, user_input: str) -> AsyncGenerator[Any, None]:
        verdict = await self.input_guard.check(user_input)
        if verdict.category == "harmful":
            yield Refusal(reason="harmful", message=t("guardrail.harmful"))
            return
        if verdict.category == "off_topic":
            yield Refusal(reason="off_topic", message=t("guardrail.off_topic"))
            return

        self.memory.add("user", user_input)

        state = TurnState(
            session_id=self.memory.session_id, turn_id=uuid.uuid4().hex[:8],
            user_id=self.user_id,
        )
        llm = get_gateway()
        # Cache-stable prefix (07-P4): the system prompt is byte-stable; the
        # per-turn values live in a <context> block after the prefix.
        system = load_prompt("supervisor")
        history = [m for m in self.memory.messages if m["role"] != "system"]
        context_block = (
            "<context>\n"
            f"today: {date.today().isoformat()}\n"
            f"prompt_version: {PROMPT_VERSION}\n"
            + (f"active_trip_id: {self.active_trip_id}\n" if self.active_trip_id else "")
            + "</context>\n\n"
        )
        messages: list[dict[str, Any]] = [{"role": "system", "content": system}] + history
        if messages and messages[-1]["role"] == "user":
            messages[-1] = dict(messages[-1],
                                content=context_block + str(messages[-1]["content"]))
        # Successful read-only lookups are immutable within one turn. Reusing
        # them prevents a model from spending the whole wall-clock budget on
        # the same weather, place, route, or database query.
        read_cache: dict[tuple[str, str], str] = {}
        # A conditions warning is advisory. Once the user explicitly accepts
        # it, the turn must continue through build_plan instead of ending with
        # a generic acknowledgement (a common function-calling model failure).
        plan_requested = self._is_plan_request(user_input)
        plan_continuation_required = plan_requested
        plan_built = False
        bad_weather_seen = False
        weather_confirmation_resolved = False
        conditions_content: str | None = None
        place_searches = 0

        try:
            for _ in range(get_settings().agent_max_iterations):
                stop = state.any_budget_breached()
                if stop is not None:
                    async for ev in self._end_early(state, stop):
                        yield ev
                    return

                t0 = time.monotonic()
                resp = await llm.chat(
                    compact_messages(messages),  # 03-D6: within-turn budget
                    tools=TOOL_SCHEMAS, role="supervisor", user_id=self.user_id,
                )
                state.add_usage(
                    resp.prompt_tokens, resp.completion_tokens,
                    int((time.monotonic() - t0) * 1000),
                )
                state.record_step(StepRecord(tool="<llm>", outcome_class="ok"))

                if not resp.has_tool_calls:
                    text = self.output_guard.sanitize(resp.content or "")
                    if bad_weather_seen and not weather_confirmation_resolved:
                        messages.append({"role": "assistant", "content": text})
                        messages.append({
                            "role": "system",
                            "content": (
                                "The verified near-term forecast is bad. Do not finish and do "
                                "not build the plan yet. Call ask_user exactly once with two "
                                "choices: stop planning, or continue despite the bad weather."
                            ),
                        })
                        continue
                    if plan_continuation_required and not plan_built:
                        messages.append({"role": "assistant", "content": text})
                        messages.append({
                            "role": "system",
                            "content": (
                                "The user requested an itinerary, so a prose acknowledgement "
                                "or ordinary text question is not completion. Reuse all known "
                                "trip details. If an essential detail is genuinely missing, "
                                "call ask_user; otherwise use the available place results and "
                                "call build_plan before giving a final response."
                            ),
                        })
                        continue
                    self.memory.add("assistant", text)
                    yield AgentMessage(text=text)
                    self._persist_memory()
                    return

                messages.append(self._assistant_tool_call_message(resp))
                stop_after_tools: TerminationReason | None = None

                for tc in resp.tool_calls:
                    stop = state.any_budget_breached()
                    if stop is not None:
                        stop_after_tools = stop
                        break

                    spec = TOOL_REGISTRY.get(tc.name)
                    if spec is None:
                        err = ToolError(
                            "unknown_tool", f"unknown tool: {tc.name}",
                            hint="Pick one of the registered tools from the function list.",
                        )
                        messages.append(self._tool_message(
                            tc.id, json.dumps(tool_error_payload(err), ensure_ascii=False)))
                        continue

                    yield Status(message=f"Calling {spec.name}…")

                    content: str | None = None
                    end_reason: TerminationReason | None = None
                    pause: dict[str, Any] | None = None
                    cache_key: tuple[str, str] | None = None
                    cache_hit = False

                    # One conditions lookup is enough for one itinerary turn,
                    # even when a model rewrites the same dates or location.
                    if tc.name == "check_conditions" and conditions_content is not None:
                        content = conditions_content
                        cache_hit = True

                    # Three catalog queries cover the destination plus the
                    # user's main interests. More calls tend to loop and burn
                    # the turn token budget without improving the itinerary.
                    if tc.name == "search_places" and place_searches >= MAX_PLACE_SEARCHES_PER_TURN:
                        content = json.dumps({
                            "places": [],
                            "count": 0,
                            "_search_limit_reached": True,
                            "_instruction": (
                                "Enough place searches have completed. Reuse earlier results "
                                "and call build_plan now; do not search again."
                            ),
                        }, ensure_ascii=False)
                        cache_hit = True

                    if (
                        tc.name == "build_plan"
                        and bad_weather_seen
                        and not weather_confirmation_resolved
                    ):
                        content = json.dumps({
                            "error_class": "weather_confirmation_required",
                            "message": "Bad near-term weather requires the user's choice first.",
                            "hint": "Call ask_user once: stop, or continue despite bad weather.",
                            "retryable": True,
                        }, ensure_ascii=False)

                    if spec.tier == T1_READ:
                        cache_key = self._read_cache_key(tc.name, tc.arguments)
                        cached = read_cache.get(cache_key)
                        if cached is not None:
                            cache_hit = True
                            try:
                                cached_payload = json.loads(cached)
                                if isinstance(cached_payload, dict):
                                    cached_payload = {
                                        **cached_payload,
                                        "_cached": True,
                                        "_instruction": (
                                            "This lookup already succeeded in this turn. "
                                            "Reuse it and continue to the next subgoal; do not call it again."
                                        ),
                                    }
                                    content = json.dumps(cached_payload, ensure_ascii=False)
                                else:
                                    content = cached
                            except (TypeError, json.JSONDecodeError):
                                content = cached

                    if spec.tier == T3_APPROVAL:
                        kind, payload = await self._approval_gate(state, spec, tc.arguments)
                        if kind == "content":
                            content = json.dumps(payload, ensure_ascii=False)
                        elif kind == "pause":
                            pause = payload
                        # kind == "execute": a prior approval covers this call

                    if content is None and pause is None:
                        t_tool = time.monotonic()
                        try:
                            if tc.name == "search_places":
                                place_searches += 1
                            result = await self._execute_tool(tc.name, tc.arguments)
                            if isinstance(result, dict) and "_pause" in result:
                                pause = result.pop("_pause")
                            else:
                                content = cap_tool_result(result)
                        except Exception as exc:  # noqa: BLE001
                            content = json.dumps(tool_error_payload(exc), ensure_ascii=False)
                        state.add_usage(0, 0, int((time.monotonic() - t_tool) * 1000))

                    if pause is not None:
                        # Flush queued events (cards, approval request, question)
                        # so the client sees them BEFORE we wait for the answer.
                        for ev in drain_events():
                            yield sanitize_event(ev)
                        t_pause = time.monotonic()
                        answer, timed_out = await self._await_user(pause)
                        state.add_usage(0, 0, 0, pause_ms=int((time.monotonic() - t_pause) * 1000))
                        if pause.get("kind") == "approval":
                            content_dict, end_reason = await self._resolve_approval(
                                state, spec, tc.arguments, pause, answer, timed_out)
                            content = json.dumps(content_dict, ensure_ascii=False)
                        else:
                            content = json.dumps({"user_answer": answer or ""}, ensure_ascii=False)
                            if bad_weather_seen:
                                if self._declines_warned_plan(answer or ""):
                                    text = (
                                        "Đã dừng lập lịch trình theo lựa chọn của bạn. "
                                        "Khi muốn chọn ngày hoặc điểm đến khác, bạn cứ nhắn mình nhé."
                                    )
                                    self.memory.add("assistant", text)
                                    yield AgentMessage(text=text)
                                    self._persist_memory()
                                    return
                                if self._keeps_warned_plan(answer or ""):
                                    weather_confirmation_resolved = True
                                    plan_continuation_required = True

                    for ev in drain_events():
                        yield sanitize_event(ev)

                    outcome = "ok"
                    summary = ""
                    try:
                        parsed = json.loads(content or "{}")
                        if isinstance(parsed, dict):
                            outcome = parsed.get("error_class", "ok")
                            summary = parsed.get("summary") or parsed.get("decision") or ""
                            if (
                                tc.name == "check_conditions"
                                and outcome == "ok"
                                and isinstance(parsed.get("weather"), dict)
                                and parsed["weather"].get("verdict") == "bad"
                            ):
                                bad_weather_seen = True
                            if tc.name == "check_conditions" and outcome == "ok":
                                conditions_content = content or "{}"
                    except Exception:  # noqa: BLE001
                        pass
                    if cache_key is not None and not cache_hit and outcome == "ok":
                        read_cache[cache_key] = content or "{}"
                    if tc.name == "build_plan" and outcome == "ok":
                        plan_built = True
                    no_progress = state.record_step(StepRecord(
                        tool=tc.name, args=tc.arguments, outcome_class=outcome, summary=summary,
                    ))
                    if no_progress is not None:
                        end_reason = no_progress

                    messages.append(self._tool_message(tc.id, content or "{}"))

                    if end_reason is not None:
                        stop_after_tools = end_reason
                        break

                if stop_after_tools is not None:
                    async for ev in self._end_early(state, stop_after_tools):
                        yield ev
                    return

            # Iteration budget exhausted: graceful partial, never a bare error.
            async for ev in self._end_early(state, TerminationReason.MAX_ITERATIONS):
                yield ev
        except (BudgetExceeded, CircuitOpen) as exc:
            # Degraded, user-readable terminal state - never a bare error
            # frame, never exception text (08-D11/D12).
            state.termination_reason = TerminationReason.AGENT_ERROR
            self.memory.add("assistant", _DEGRADED_MESSAGE)
            yield Status(message="Planning model unavailable", reason="degraded")
            yield AgentMessage(text=_DEGRADED_MESSAGE)
            self._persist_memory()
        except Exception:  # noqa: BLE001
            logger.exception("agent turn failed")
            state.termination_reason = TerminationReason.AGENT_ERROR
            # Never leak exception text to the client (08-D11).
            yield ErrorEvent(
                code="agent_error",
                message="Something went wrong while handling that request. Please try again.",
            )

    @staticmethod
    def _tool_message(call_id: str, content: str) -> dict[str, Any]:
        return {"role": "tool", "tool_call_id": call_id, "content": content}

    async def _end_early(self, state: TurnState, reason: TerminationReason) -> AsyncGenerator[Any, None]:
        """Graceful partial (02-D11): name the failure, report what succeeded."""
        state.termination_reason = reason
        findings = [
            s.summary for s in state.steps
            if s.tool != "<llm>" and s.outcome_class == "ok" and s.summary
        ]
        text = f"Tôi phải dừng sớm: {self._HUMAN_REASONS.get(reason, 'lượt xử lý đã kết thúc sớm')}."
        if findings:
            text += " Kết quả đã tìm được: " + "; ".join(findings[-3:]) + "."
        self.memory.add("assistant", text)
        yield AgentMessage(text=text)
        yield Status(message="Turn ended early", reason=reason.value)
        self._persist_memory()

    # ------------------------------------------------------------- approvals

    async def _approval_gate(
        self, state: TurnState, spec: ToolSpec, args: dict[str, Any]
    ) -> tuple[str, Any]:
        """Returns ("execute", None) when a prior approval covers the call,
        ("content", payload) when the gate blocks it, or ("pause", info) when
        the user must decide."""
        h = approval_args_hash(spec.name, args)
        prior = await self.approvals.find_decision(state.session_id, state.turn_id, spec.name, h)
        if prior is not None and prior.decision == DECISION_APPROVED:
            return "execute", None

        denials = await self.approvals.count_denials(state.session_id, spec.name)
        if denials >= 3:
            return "content", tool_error_payload(ToolError(
                "approval_denied_persistent",
                "the user has declined this action multiple times this session",
                hint="Do not ask again; propose an alternative instead.",
                retryable=False,
            ))

        approval_id = uuid.uuid4().hex[:8]
        effect = await describe_effect(spec.name, args, self.trips)
        rec = ApprovalRecord(
            approval_id=approval_id, session_id=state.session_id, turn_id=state.turn_id,
            tool=spec.name, args=args, args_hash=h, effect=effect, decision=DECISION_PENDING,
        )
        # Persisted BEFORE waiting - a restart resumes from the ledger (D13).
        await self.approvals.record(rec)
        emit(ApprovalRequest(
            approval_id=approval_id, tool=spec.name, args=args, effect=effect, reversible=False,
        ))
        ask_event = AskUser(
            question_id=approval_id,
            question=f"Approve {spec.name}? {effect}",
            options=[
                AskUserOption(value="approve", label="Approve"),
                AskUserOption(value="reject", label="Reject"),
            ],
            free_text_allowed=True,
        )
        emit(ask_event)
        return "pause", {"kind": "approval", "approval_id": approval_id,
                         "ask_event": ask_event, "rec": rec}

    async def _await_user(self, pause: dict[str, Any]) -> tuple[str | None, bool]:
        if self.ask_user_callback is None:
            return "", False
        try:
            return await self.ask_user_callback(pause["ask_event"]), False
        except asyncio.TimeoutError:
            return None, True

    async def _resolve_approval(
        self,
        state: TurnState,
        spec: ToolSpec,
        args: dict[str, Any],
        pause: dict[str, Any],
        answer: str | None,
        timed_out: bool,
    ) -> tuple[dict[str, Any], TerminationReason | None]:
        rec: ApprovalRecord = pause["rec"]
        now = time.time()

        if timed_out:
            rec.decision = DECISION_EXPIRED
            rec.decided_at = now
            await self.approvals.record(rec)
            emit(ApprovalResult(approval_id=rec.approval_id, tool=spec.name,
                                decision="expired"))
            return ({"error": "you didn't confirm in time - nothing was executed",
                     "error_class": "approval_expired", "retryable": True},
                    TerminationReason.APPROVAL_EXPIRED)

        decision, feedback = parse_approval_answer(answer or "")
        rec.decision = decision
        rec.feedback = feedback
        rec.decided_at = now
        await self.approvals.record(rec)

        if decision == DECISION_APPROVED:
            # Idempotency key = the approval id: a replay (crash between
            # approval and effect) cannot execute twice (S4).
            result = await self._execute_tool(
                spec.name, {**args, "idempotency_key": f"approval:{rec.approval_id}"}
            )
            emit(ApprovalResult(approval_id=rec.approval_id, tool=spec.name, decision="approved"))
            return {"approved": True, "result": result}, None

        if decision == DECISION_REJECTED:
            emit(ApprovalResult(approval_id=rec.approval_id, tool=spec.name,
                                decision="rejected", feedback=feedback[:200]))
            return ({"approved": False, "user_feedback": feedback,
                     "note": "the user declined - do not retry the same action; "
                             "respond to their feedback"}, None)

        emit(ApprovalResult(approval_id=rec.approval_id, tool=spec.name,
                            decision="cancelled"))
        return ({"approved": False, "user_answer": feedback,
                 "note": "the user did not approve and said this instead - "
                         "respond to them directly"}, None)

    async def resume_pending(self, session_id: str) -> AsyncGenerator[Any, None]:
        """Resume a paused approval after a restart (H3): re-ask via the
        callback, execute once on approve (idempotent replay), or record the
        decision. The LLM loop does not need to survive - the suspended call
        does."""
        rec = await self.approvals.pending_for_session(session_id)
        if rec is None:
            yield Status(message="Nothing is awaiting approval.")
            return
        spec = TOOL_REGISTRY.get(rec.tool)
        if spec is None:  # tool vanished between versions: cancel safely
            rec.decision = DECISION_CANCELLED
            rec.feedback = "tool no longer exists"
            rec.decided_at = time.time()
            await self.approvals.record(rec)
            return

        yield ApprovalRequest(
            approval_id=rec.approval_id, tool=rec.tool, args=rec.args,
            effect=rec.effect or "Resume a pending action.", reversible=False,
        )
        ask_event = AskUser(
            question_id=rec.approval_id,
            question=f"Resume: approve {rec.tool}? {rec.effect}",
            options=[
                AskUserOption(value="approve", label="Approve"),
                AskUserOption(value="reject", label="Reject"),
            ],
            free_text_allowed=True,
        )
        yield ask_event
        if self.ask_user_callback is None:
            return
        try:
            answer = await self.ask_user_callback(ask_event)
        except asyncio.TimeoutError:
            answer = None
        content, _ = await self._resolve_approval(
            TurnState(session_id=session_id, turn_id=rec.turn_id),
            spec, rec.args,
            {"kind": "approval", "rec": rec}, answer, timed_out=answer is None,
        )
        for ev in drain_events():
            yield sanitize_event(ev)
        if content.get("approved"):
            result = content.get("result", {})
            yield AgentMessage(text=f"Done after your approval: {rec.tool}. {json.dumps(result, ensure_ascii=False)[:300]}")
        else:
            yield AgentMessage(text=f"Not executed: {rec.tool}.")

    @staticmethod
    def _assistant_tool_call_message(resp: Any) -> dict[str, Any]:
        return {
            "role": "assistant",
            "content": resp.content or "",
            "tool_calls": [
                {
                    "id": tc.id,
                    "type": "function",
                    "function": {"name": tc.name, "arguments": json.dumps(tc.arguments, ensure_ascii=False)},
                }
                for tc in resp.tool_calls
            ],
        }

    # ----------------------------------------------------------------- tools
    # Presentation events emitted inside handlers go through the module-level
    # queue; chat() drains it after each tool call and yields them in order.

    async def _execute_tool(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        spec = TOOL_REGISTRY.get(name)
        if spec is None:
            raise ToolError(
                "unknown_tool",
                f"unknown tool: {name}",
                hint="Pick one of the registered tools from the function list.",
                retryable=False,
            )
        return await execute_tool(spec, self, args)

    def _require_trips(self) -> TripStore:
        if self.trips is None:
            raise RuntimeError("Trip management unavailable (no trip store configured)")
        return self.trips

    # ---------------------------------------------------------- offline places

    @staticmethod
    def _province_options(region: str | None, limit: int | None = None) -> list[dict[str, str]]:
        """Province list as ask_user options (absorbs the old list_provinces).

        Sorted by how much there is to see (place count), so a capped list
        leads with the richest destinations rather than alphabetical filler.
        """
        provinces = catalog.list_provinces(region)
        provinces = sorted(provinces, key=lambda p: -int(p.get("place_count", 0)))
        if limit is not None:
            provinces = provinces[:limit]
        options = []
        for p in provinces:
            count = p.get("place_count", 0)
            label = f"{p['name']} ({count} place{'s' if count != 1 else ''})" if count else p["name"]
            options.append({"value": p["name"], "label": label})
        return options

    @staticmethod
    def _apply_image_policy(places: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """The admin toggle "only use destinations that have an image".

        Applied to catalog results only - the live-OSM fallback has no image
        data and ids, so filtering it would empty it every time.
        """
        if not meta_store.require_images_enabled():
            return places
        imaged = meta_store.ids_with_images()
        return [p for p in places if p.get("id") in imaged]

    async def _tool_search_places(self, args: dict[str, Any]) -> dict[str, Any]:
        places = self._apply_image_policy(
            catalog.search_places(
                args.get("query", ""),
                province=args.get("province"),
                kind=args.get("kind"),
                limit=int(args.get("limit", 8)),
            )
        )
        source = "catalog"
        note = ""
        if not places and args.get("allow_live_fallback", True):
            # Absorbed find_checkin_spots: the live-OSM fallback is behavior,
            # not a prompt instruction (01-tools D1).
            try:
                geo = await resolve_vietnam_location(args.get("query", "") or args.get("province", ""))
                places = await search_pois(geo["lat"], geo["lon"], limit=int(args.get("limit", 8)))
                source = "osm_live"
                for p in places:
                    p.setdefault("id", "")
                    p.setdefault("province", "")
            except Exception as exc:  # noqa: BLE001 - fallback is best-effort
                note = f"no catalog matches; live OpenStreetMap fallback unavailable ({type(exc).__name__})"
        if places:
            emit(MapCard(
                title=args.get("query", "") or args.get("province", ""),
                places=[_place_ref(p) for p in places],
            ))
        result: dict[str, Any] = {"places": places, "count": len(places), "source": source}
        if note:
            result["note"] = note
        return result

    async def _tool_places_along_route(self, args: dict[str, Any]) -> dict[str, Any]:
        origin = await self._resolve_point(args["origin"])
        destination = await self._resolve_point(args["destination"])
        route = await route_with_geometry([origin, destination], optimize=False)

        corridor_km = float(args.get("corridor_km", 15))
        polyline = [(lat, lon) for lat, lon in route["geometry"]]
        nearby = self._apply_image_policy(
            places_within_corridor(
                polyline, catalog.all_places(), corridor_km=corridor_km,
                limit=int(args.get("limit", 15)),
            )
        )
        # Along a road, "in the order you meet them" beats "nearest to the road".
        nearby.sort(key=lambda p: p["route_progress"])

        emit(MapCard(
            title=f"{origin['name']} -> {destination['name']}",
            places=[_place_ref(p) for p in nearby],
            origin=_place_ref(origin),
            destination=_place_ref(destination),
            route_geometry=route["geometry"],
            geometry_source=route["geometry_source"],
            corridor_km=corridor_km,
            total_distance_km=route["total_distance_km"],
            total_duration_min=route["total_duration_min"],
        ))
        return {
            "origin": origin["name"],
            "destination": destination["name"],
            "total_distance_km": route["total_distance_km"],
            "total_duration_min": route["total_duration_min"],
            "corridor_km": corridor_km,
            "places": [
                {k: p[k] for k in ("name", "lat", "lon", "kind", "province",
                                   "distance_from_route_km")}
                for p in nearby
            ],
        }

    async def _resolve_point(self, name: str) -> dict[str, Any]:
        """Name -> {name, lat, lon}, catalog first then live geocoding."""
        hits = catalog.search_places(name, limit=1)
        if hits:
            return {"name": hits[0]["name"], "lat": hits[0]["lat"], "lon": hits[0]["lon"]}
        province = catalog.find_province(name)
        if province and province.get("lat") is not None:
            return {"name": province["name"], "lat": province["lat"], "lon": province["lon"]}
        geo = await resolve_vietnam_location(name)
        return {"name": name, "lat": geo["lat"], "lon": geo["lon"]}

    # ------------------------------------------------------------ route plans

    def _resolve_trip_id(self, args: dict[str, Any]) -> str:
        trip_id = args.get("trip_id") or self.active_trip_id
        if not trip_id:
            raise ValueError("No trip selected. Ask the user which trip, or create one first.")
        return trip_id

    async def _tool_get_route_plan(self, args: dict[str, Any]) -> dict[str, Any]:
        store = self._require_trips()
        plan = await store.get_route_plan(self._resolve_trip_id(args))
        if plan is None:
            return {"exists": False, "note": "The user has not drawn a map plan for this trip yet."}

        if plan.stops or plan.origin:
            emit(_route_plan_map_card(plan))
        return {
            "exists": True,
            "origin": plan.origin.model_dump() if plan.origin else None,
            "destination": plan.destination.model_dump() if plan.destination else None,
            "stops": [s.model_dump() for s in plan.stops],
            "total_distance_km": plan.total_distance_km,
            "total_duration_min": plan.total_duration_min,
            "corridor_km": plan.corridor_km,
        }

    async def _persist_plan(
        self,
        store: TripStore,
        trip_id: str,
        existing: RoutePlan | None,
        origin: RouteStopRef | None,
        destination: RouteStopRef | None,
        stops: list[RouteStopRef],
    ) -> dict[str, Any]:
        """Shared plan-save path for the full-replace and granular edit tools:
        re-drives the route so distance, duration and the drawn line stay
        consistent with the stops just set, then upserts and emits the card."""
        for i, s in enumerate(stops):
            s.order = i
        waypoints = [s.model_dump() for s in ([origin] if origin else []) + stops
                     + ([destination] if destination else [])]
        route = await route_with_geometry(waypoints, optimize=False) if len(waypoints) >= 2 else None

        plan = RoutePlan(
            id=existing.id if existing else "",
            trip_id=trip_id,
            name=existing.name if existing else "",
            origin=origin,
            destination=destination,
            stops=stops,
            geometry=route["geometry"] if route else [],
            geometry_source=route["geometry_source"] if route else "osrm",
            corridor_km=existing.corridor_km if existing else 15.0,
            total_distance_km=route["total_distance_km"] if route else None,
            total_duration_min=route["total_duration_min"] if route else None,
            optimize_order=existing.optimize_order if existing else False,
        )
        saved = await store.upsert_route_plan(plan)
        emit(_route_plan_map_card(saved))
        return {
            "saved": True,
            "stop_count": len(saved.stops),
            "total_distance_km": saved.total_distance_km,
            "total_duration_min": saved.total_duration_min,
        }

    async def _tool_update_route_plan(self, args: dict[str, Any]) -> dict[str, Any]:
        store = self._require_trips()
        trip_id = self._resolve_trip_id(args)
        existing = await store.get_route_plan(trip_id)

        stops = [
            RouteStopRef(
                id=s.get("id", ""),
                name=s["name"],
                lat=float(s["lat"]),
                lon=float(s["lon"]),
                order=i,
            )
            for i, s in enumerate(args.get("stops", []))
        ]
        origin = _stop_ref(args.get("origin")) or (existing.origin if existing else None)
        destination = _stop_ref(args.get("destination")) or (existing.destination if existing else None)
        return await self._persist_plan(store, trip_id, existing, origin, destination, stops)

    @staticmethod
    def _same_stop(a: RouteStopRef, name: str, lat: float, lon: float) -> bool:
        return a.name == name and abs(a.lat - lat) < 1e-6 and abs(a.lon - lon) < 1e-6

    async def _tool_add_plan_stop(self, args: dict[str, Any]) -> dict[str, Any]:
        """Granular edit: append or insert ONE stop (no full-list echo)."""
        store = self._require_trips()
        trip_id = self._resolve_trip_id(args)
        existing = await store.get_route_plan(trip_id)
        stops = [s.model_copy() for s in (existing.stops if existing else [])]

        raw = args["stop"]
        stop = RouteStopRef(
            id=raw.get("id", ""),
            name=raw["name"],
            lat=float(raw["lat"]),
            lon=float(raw["lon"]),
        )
        if any(self._same_stop(s, stop.name, stop.lat, stop.lon) for s in stops):
            return {"added": False, "already_present": True, "stop_count": len(stops)}
        position = args.get("position")
        if position is None or position >= len(stops):
            stops.append(stop)
        else:
            stops.insert(max(int(position), 0), stop)

        result = await self._persist_plan(
            store, trip_id, existing, existing.origin if existing else None,
            existing.destination if existing else None, stops,
        )
        return {"added": True, **result}

    async def _tool_remove_plan_stop(self, args: dict[str, Any]) -> dict[str, Any]:
        """Granular edit: remove one stop by name or index; missing = no-op."""
        store = self._require_trips()
        trip_id = self._resolve_trip_id(args)
        existing = await store.get_route_plan(trip_id)
        if existing is None or not existing.stops:
            return {"removed": False, "note": "the user has no map plan stops for this trip yet",
                    "stop_count": 0}
        stops = [s.model_copy() for s in existing.stops]

        if "index" in args:
            idx = int(args["index"])
            if not 0 <= idx < len(stops):
                raise ToolError("not_found", f"no stop at index {idx} (plan has {len(stops)} stops)",
                                hint="Call get_route_plan to see the current stops.")
            removed = stops.pop(idx)
        else:
            name = args.get("name", "")
            matches = [i for i, s in enumerate(stops) if s.name == name]
            if not matches:
                raise ToolError("not_found", f"no stop named '{name}' in the plan",
                                hint="Call get_route_plan to see the current stops, or match the name exactly.")
            removed = stops.pop(matches[0])

        result = await self._persist_plan(
            store, trip_id, existing, existing.origin, existing.destination, stops,
        )
        return {"removed": True, "removed_stop": removed.name, **result}

    async def _tool_reorder_plan_stops(self, args: dict[str, Any]) -> dict[str, Any]:
        """Granular edit: change visit ORDER only - membership cannot change,
        so a reorder can never silently drop a stop."""
        store = self._require_trips()
        trip_id = self._resolve_trip_id(args)
        existing = await store.get_route_plan(trip_id)
        if existing is None or not existing.stops:
            return {"reordered": False, "note": "the user has no map plan stops for this trip yet",
                    "stop_count": 0}

        by_name = {s.name: s for s in existing.stops}
        ordered_names = list(args.get("ordered_names", []))
        if sorted(ordered_names) != sorted(by_name):
            missing = set(by_name) - set(ordered_names)
            unknown = set(ordered_names) - set(by_name)
            raise ToolError(
                "validation",
                "ordered_names must be exactly the existing stop names, reordered",
                hint=f"missing: {sorted(missing)}; unknown: {sorted(unknown)}",
            )
        stops = [by_name[n].model_copy() for n in ordered_names]
        result = await self._persist_plan(
            store, trip_id, existing, existing.origin, existing.destination, stops,
        )
        return {"reordered": True, "order": ordered_names, **result}

    async def _tool_create_trip(self, args: dict[str, Any]) -> dict[str, Any]:
        store = self._require_trips()
        if self.active_trip_id:
            trip = await store.update_trip(
                self.active_trip_id,
                TripUpdate(**{k: v for k, v in args.items() if k in TripUpdate.model_fields}),
            )
            if trip is None:
                raise ToolError("not_found", "The trip for this chat no longer exists")
            return {"trip_id": trip.id, "title": trip.title, "created": False}
        if hasattr(store, "get_or_create_chat_trip"):
            trip = await store.get_or_create_chat_trip(
                self.memory.session_id, args["title"], args.get("destination")
            )
            trip = await store.update_trip(
                trip.id,
                TripUpdate(**{k: v for k, v in args.items() if k in TripUpdate.model_fields}),
            )
            self.active_trip_id = trip.id
        else:
            trip = await store.create_trip(
                Trip(
                    title=args["title"],
                    destination=args.get("destination"),
                    start_date=args.get("start_date"),
                    end_date=args.get("end_date"),
                    budget=args.get("budget"),
                    notes=args.get("notes"),
                    followed=bool(args.get("followed", False)),
                )
            )
            self.active_trip_id = trip.id
        return {"trip_id": trip.id, "title": trip.title, "created": True}

    async def _tool_list_trips(self, args: dict[str, Any] | None = None) -> dict[str, Any]:
        store = self._require_trips()
        trips = await store.list_trips()
        return {
            "trips": [
                {
                    "trip_id": t.id,
                    "title": t.title,
                    "destination": t.destination,
                    "status": t.status,
                    "followed": t.followed,
                    "start_date": t.start_date,
                    "end_date": t.end_date,
                }
                for t in trips
            ]
        }

    @staticmethod
    def _expense_totals(expenses: list[Expense]) -> tuple[dict[str, float], float]:
        """Shared per-location + grand aggregation (was duplicated in two tools)."""
        by_loc: dict[str, float] = {}
        for e in expenses:
            key = e.location or "unassigned"
            by_loc[key] = round(by_loc.get(key, 0.0) + e.amount, 2)
        return by_loc, round(sum(e.amount for e in expenses), 2)

    async def _tool_get_trip_detail(self, args: dict[str, Any]) -> dict[str, Any]:
        store = self._require_trips()
        trip = await store.get_trip(args["trip_id"])
        self._require_trip_found(trip, args["trip_id"])
        expenses = await store.list_expenses(trip.id)
        by_loc, total = self._expense_totals(expenses)
        return {
            "trip": trip.model_dump(),
            "expenses": [e.model_dump() for e in expenses],
            "totals_by_location": by_loc,
            "total_spent": total,
        }

    @staticmethod
    def _require_trip_found(trip: Any, trip_id: str) -> None:
        """Ownership validator (01-tools D6): on a user-scoped store, a trip
        belonging to someone else looks exactly like a missing one."""
        if trip is None:
            raise ToolError("not_found", f"trip not found: {trip_id}",
                            hint="Call list_trips to see the user's trips, or create_trip first.")

    async def _tool_update_trip(self, args: dict[str, Any]) -> dict[str, Any]:
        store = self._require_trips()
        trip = await store.get_trip(args["trip_id"])
        self._require_trip_found(trip, args["trip_id"])
        patch = TripUpdate(**{k: v for k, v in args.items() if k != "trip_id"})
        updated = await store.update_trip(args["trip_id"], patch)
        if updated is None:
            return {"updated": False, "note": "nothing to update"}
        return {"updated": True, "trip": updated.model_dump()}

    async def _tool_delete_trip(self, args: dict[str, Any]) -> dict[str, Any]:
        store = self._require_trips()
        trip = await store.get_trip(args["trip_id"])
        self._require_trip_found(trip, args["trip_id"])
        deleted = await store.delete_trip(args["trip_id"])
        return {"deleted": deleted}

    async def _tool_follow_trip(self, args: dict[str, Any]) -> dict[str, Any]:
        store = self._require_trips()
        trip = await store.get_trip(args["trip_id"])
        self._require_trip_found(trip, args["trip_id"])
        followed = bool(args["followed"]) if "followed" in args else not trip.followed
        status = args.get("status")
        patch = TripUpdate(followed=followed, **({"status": status} if status else {}))
        updated = await store.update_trip(trip.id, patch)
        return {"trip_id": trip.id, "followed": followed, "status": updated.status if updated else trip.status}

    async def _tool_add_cost_note(self, args: dict[str, Any]) -> dict[str, Any]:
        store = self._require_trips()
        trip = await store.get_trip(args["trip_id"])
        self._require_trip_found(trip, args["trip_id"])
        amount = float(args["amount"])
        if amount <= 0 or amount > 1e12:
            raise ToolError("validation", f"amount must be a positive VND number, got {args['amount']}",
                            hint="Ask the user how much they spent, in thousand/million VND if needed.")
        expense = await store.add_expense(
            Expense(
                trip_id=args["trip_id"],
                amount=amount,
                location=args.get("location", ""),
                description=args.get("description", ""),
                category=args.get("category", "other"),
                spent_at=args.get("spent_at") or date.today().isoformat(),
            )
        )
        return {"expense_id": expense.id, "saved": True}

    async def _tool_get_spending_summary(self, args: dict[str, Any]) -> dict[str, Any]:
        """Absorbed list_costs: totals for one trip, or across all trips."""
        store = self._require_trips()
        trip_id = args.get("trip_id")
        if trip_id:
            expenses = await store.list_expenses(trip_id)
            by_loc, total = self._expense_totals(expenses)
            return {
                "trip_id": trip_id,
                "expenses": [e.model_dump() for e in expenses],
                "totals_by_location": by_loc,
                "total_spent": total,
            }
        trips = await store.list_trips()
        expenses = [e for t in trips for e in await store.list_expenses(t.id)]
        by_loc, total = self._expense_totals(expenses)
        return {
            "scope": "all_trips",
            "trip_count": len(trips),
            "totals_by_location": by_loc,
            "total_spent": total,
        }

    async def _tool_delete_cost(self, args: dict[str, Any]) -> dict[str, Any]:
        store = self._require_trips()
        return {"deleted": await store.delete_expense(args["expense_id"])}

    # ----------------------------------------------------- conditions (weather+crowd)

    _HORIZON_DAYS = 16  # Open-Meteo forecast horizon

    @classmethod
    def _dates_within_forecast_horizon(cls, args: dict[str, Any]) -> bool:
        """True only when the complete requested trip fits a reliable forecast."""
        raw_start = args.get("start_date") or args.get("visit_date")
        raw_end = args.get("end_date") or raw_start
        if not raw_start:
            return True
        try:
            start = date.fromisoformat(str(raw_start))
            end = date.fromisoformat(str(raw_end))
        except ValueError:
            return False
        today = date.today()
        return today <= start <= end <= today + timedelta(days=cls._HORIZON_DAYS)

    @staticmethod
    def _horizon_note(args: dict[str, Any]) -> str:
        """date_horizon validator (01-tools D6): label beyond-horizon requests."""
        raw = args.get("start_date")
        if not raw:
            return ""
        try:
            start = date.fromisoformat(raw)
        except ValueError:
            return ""
        if start > date.today() + timedelta(days=SupervisorAgent._HORIZON_DAYS):
            return (f"requested dates are beyond the {SupervisorAgent._HORIZON_DAYS}-day "
                    "forecast horizon; showing the nearest available days instead")
        return ""

    async def _weather_core(self, args: dict[str, Any]) -> dict[str, Any]:
        start = date.fromisoformat(args["start_date"]) if args.get("start_date") else None
        end = date.fromisoformat(args["end_date"]) if args.get("end_date") else None
        return await run_weather_agent(args["location"], start, end)

    def _emit_weather_card(self, result: dict[str, Any]) -> None:
        emit(WeatherCard(
            location=result["display_name"][:40],
            date_range=f"{result['days'][0]['date']}..{result['days'][-1]['date']}" if result["days"] else "",
            days=result["days"],
            verdict=result["verdict"],
            summary=result["summary"],
        ))

    async def _news_core(self, args: dict[str, Any]) -> dict[str, Any]:
        visit_date = date.fromisoformat(args["visit_date"]) if args.get("visit_date") else None
        result = await run_news_agent(args["location"], visit_date)
        # Layer 2 (04-D3): RSS text is untrusted - scan it and mark it as data
        # before it can enter the prompt.
        result["news_items"] = scan_news_items(result.get("news_items", []))
        result["news_untrusted"] = True
        return result

    def _emit_traffic_alert(self, result: dict[str, Any]) -> None:
        reason_text = "; ".join(result["reasons"]) or "no unusual signals"
        emit(TrafficAlert(level=result["level"], reason=reason_text, source="news+heuristics"))

    async def _tool_check_weather(self, args: dict[str, Any]) -> dict[str, Any]:
        result = await self._weather_core(args)
        self._emit_weather_card(result)
        out = {"verdict": result["verdict"], "summary": result["summary"], "days": result["days"]}
        note = self._horizon_note(args)
        if note:
            out["note"] = note
        return out

    async def _tool_research_news(self, args: dict[str, Any]) -> dict[str, Any]:
        result = await self._news_core(args)
        self._emit_traffic_alert(result)
        titles = [i.get("title") or "" for i in result["news_items"]]
        out = {"level": result["level"], "reasons": result["reasons"], "related_news_titles": titles[:5]}
        if result.get("news_degraded"):
            out["note"] = "news feeds were slow - crowd estimate is based on calendar heuristics only"
        return out

    async def _tool_check_conditions(self, args: dict[str, Any]) -> dict[str, Any]:
        """Weather + crowd in one verified verdict (wires up combine_verdict).

        The two lookups are independent, so they run concurrently (fan-out
        bound = 2, 02-D16).
        """
        if not self._dates_within_forecast_horizon(args):
            return {
                "location": args["location"],
                "decision": "forecast_unavailable",
                "forecast_checked": False,
                "should_confirm": False,
                "weather": {
                    "verdict": "unavailable",
                    "summary": "Trip dates are outside the reliable 16-day forecast horizon.",
                },
                "note": (
                    "Outside the reliable forecast horizon: skip weather warnings and "
                    "continue building the itinerary. "
                    "Weather can be checked again when the trip is within 16 days."
                ),
            }
        visit_date = args.get("visit_date") or args.get("start_date")
        weather_args = {"location": args["location"],
                        "start_date": args.get("start_date"), "end_date": args.get("end_date")}
        news_args = {"location": args["location"], "visit_date": visit_date}
        weather, news = await asyncio.gather(
            self._weather_core(weather_args), self._news_core(news_args)
        )
        self._emit_weather_card(weather)
        self._emit_traffic_alert(news)
        combined = combine_verdict(weather, news)
        titles = [i.get("title") or "" for i in news["news_items"]]
        out = {
            "location": args["location"],
            "decision": combined["decision"],
            "penalty": combined["penalty"],
            "reasons": combined["reasons"],
            "weather": {"verdict": weather["verdict"], "summary": weather["summary"]},
            "crowd": {"level": news["level"], "reasons": news["reasons"]},
            "related_news_titles": titles[:5],
        }
        note = self._horizon_note(args)
        if note:
            out["note"] = note
        return out

    async def _tool_find_good_weather_window(self, args: dict[str, Any]) -> dict[str, Any]:
        """Scan the forecast horizon for the best travel window (backs
        "propose better dates" with data instead of model invention)."""
        point = await self._resolve_point(args["location"])
        days = min(max(int(args.get("days", 7)), 1), 14)
        start = date.fromisoformat(args["start_date"]) if args.get("start_date") else date.today()
        forecast = await get_forecast(point["lat"], point["lon"], start, start + timedelta(days=days - 1))
        scored = [self._score_day(d) for d in forecast["days"]]
        if not scored:
            return {"location": point["name"], "windows": [], "note": "no forecast data available"}

        window_len = min(days, len(scored))
        windows = []
        for i in range(len(scored) - window_len + 1):
            chunk = scored[i:i + window_len]
            windows.append({
                "start_date": chunk[0]["date"],
                "end_date": chunk[-1]["date"],
                "score": sum(c["score"] for c in chunk),
                "verdict": self._window_verdict(chunk),
            })
        windows.sort(key=lambda w: w["score"])
        out = {
            "location": point["name"],
            "days_requested": window_len,
            "best_window": windows[0],
            "alternatives": windows[1:4],
            "days": scored,
        }
        note = self._horizon_note(args)
        if note:
            out["note"] = note
        return out

    @staticmethod
    def _score_day(day: dict[str, Any]) -> dict[str, Any]:
        """0 = good, 1 = wet, 2 = heavy rain; +1 for extreme heat."""
        score = 0
        if day["rain_chance"] >= 60 or day["weather_code"] in (65, 82, 95, 96, 99):
            score = 2
        elif day["rain_chance"] >= 40:
            score = 1
        if day["temp_max"] > 35:
            score += 1
        return {"date": day["date"], "score": score,
                "rain_chance": day["rain_chance"], "conditions": day["conditions"]}

    @staticmethod
    def _window_verdict(chunk: list[dict[str, Any]]) -> str:
        avg = sum(c["score"] for c in chunk) / len(chunk)
        if avg >= 1.5:
            return "bad"
        if avg >= 0.5:
            return "caution"
        return "good"

    async def _tool_preview_route_order(self, args: dict[str, Any]) -> dict[str, Any]:
        stops_in = [{"name": s["name"], "lat": float(s["lat"]), "lon": float(s["lon"])} for s in args["stops"]]
        route = await route_with_geometry(stops_in, optimize=True)
        emit(RouteCard(
            stops=[RouteStop(**s) for s in route["stops"]],
            legs=[RouteLeg(**leg) for leg in route["legs"]],
            total_distance_km=route["total_distance_km"],
            total_duration_min=route["total_duration_min"],
            order_optimized=route["order_optimized"],
            geometry=route["geometry"],
            geometry_source=route["geometry_source"],
        ), args)
        # The polyline can run to thousands of points; the model only needs the
        # ordering and the numbers, and the card already carries the geometry.
        return {k: v for k, v in route.items() if k != "geometry"}

    async def _tool_build_plan(self, args: dict[str, Any]) -> dict[str, Any]:
        days = [
            PlanDay(
                date=d["date"],
                title=d.get("title", ""),
                notes=d.get("notes", ""),
                stops=[
                    PlanStop(
                        name=s["name"],
                        description=s.get("description", ""),
                        suggested_duration_hours=s.get("suggested_duration_hours", 1.5),
                        order=s.get("order", i + 1),
                        # Carried through so the itinerary can be drawn on a map;
                        # falls back to the catalog when the model omits them.
                        **_stop_coords(s),
                    )
                    for i, s in enumerate(d.get("stops", []))
                ],
            )
            for d in args.get("days", [])
        ]
        plan_card = PlanCard(title=args["title"], destination=args["destination"],
                             days=days, tips=args.get("tips", []))

        # Every plan belongs to a trip: when the chat has no trip context,
        # create one from the plan instead of saving an orphan itinerary.
        trip_id = self.active_trip_id
        if trip_id is None and self.trips is not None:
            try:
                if hasattr(self.trips, "get_or_create_chat_trip"):
                    trip = await self.trips.get_or_create_chat_trip(
                        self.memory.session_id, plan_card.title, plan_card.destination
                    )
                else:
                    trip = await self.trips.create_trip(
                        Trip(title=plan_card.title, destination=plan_card.destination, status="planning")
                    )
                trip_id = trip.id
                self.active_trip_id = trip_id
            except Exception:
                trip_id = None  # trip store unavailable: save the plan trip-less
        if trip_id is not None:
            plan_card.trip_id = trip_id

        plan_id = ""
        if self.sessions is not None:
            try:
                saved = self.sessions.save_plan(
                    SavedPlan(payload=json.loads(plan_card.model_dump_json()), trip_id=trip_id)
                )
                plan_id = saved.id
                plan_card.plan_id = plan_id
            except Exception:
                pass  # persistence unavailable: plan still shown
        emit(plan_card, args)
        return {"saved": bool(plan_id), "plan_id": plan_id, "trip_id": plan_card.trip_id}

    async def _tool_ask_user(self, args: dict[str, Any]) -> dict[str, Any]:
        options = [{"value": o["value"], "label": o["label"]} for o in args.get("options", [])]
        options = options[:MAX_ASK_OPTIONS]
        source = args.get("option_source")
        if source == "provinces":
            # Absorbed list_provinces: options are built server-side, so the
            # model no longer needs a lookup round-trip before asking (01-D1).
            # Only tops the list up to the cap - never a wall of provinces.
            if len(options) < MAX_ASK_OPTIONS:
                seen = {o["value"] for o in options}
                for o in self._province_options(
                    args.get("option_region"), MAX_ASK_OPTIONS - len(options)
                ):
                    if o["value"] not in seen:
                        options.append(o)
        elif source == "trips":
            trips = (await self._tool_list_trips())["trips"]
            seen = {o["value"] for o in options}
            for tr in trips:
                if len(options) >= MAX_ASK_OPTIONS:
                    break
                if tr["trip_id"] not in seen:
                    options.append({"value": tr["trip_id"], "label": tr["title"]})
        event = AskUser(
            question_id=str(uuid.uuid4())[:8],
            question=args["question"],
            options=[AskUserOption(**o) for o in options],
            free_text_allowed=bool(args.get("free_text_allowed", True)),
        )
        if self.ask_user_callback is None:
            return {"user_answer": "", "note": "non-interactive mode", "options_shown": options}
        # Pause protocol (02-D12): emit the question and hand a pause marker
        # back; chat() flushes queued events to the transport BEFORE awaiting
        # the answer, so the client can actually see what it must answer.
        emit(event)
        return {"_pause": {"kind": "ask_user", "ask_event": event}}

    # --------------------------------------------------------------- persist

    async def _tool_suggest(self, args: dict[str, Any]) -> dict[str, Any]:
        emit(Suggestion(kind=args.get("kind", "general"), text=args["text"],
                        alternatives=args.get("alternatives", [])))
        return {"shown": True}

    def _persist_memory(self) -> None:
        if self.sessions is None:
            return
        try:
            self.sessions.save_chat_session(self.memory.to_chat_session(user_id=""))
        except Exception:
            pass


# ------------------------------------------------------------------------- specs
# One ToolSpec per tool: schema, risk tier (00-shape D7), handler, and a
# timeout set from that tool's own latency (01-tools D11). The registry is the
# single source of truth; TOOL_SCHEMAS is derived for the LLM call.

_TOOL_TIMEOUT_FAST = 10.0    # local computation only
_TOOL_TIMEOUT_STORE = 20.0   # SQLite round-trips
_TOOL_TIMEOUT_LLM_SUB = 40.0 # sub-agent pipelines (geocode + one HTTP call)
_TOOL_TIMEOUT_NET = 60.0     # multi-call pipelines incl. live fallbacks

TOOL_SPECS: list[ToolSpec] = [
    ToolSpec(
        name="check_weather",
        tier=T1_READ,
        description="Weather Checker sub-agent: forecast for a Vietnam location and a good/caution/bad verdict.",
        parameters={
            "type": "object",
            "properties": {
                "location": {"type": "string", "description": "Place name, e.g. 'Ha Long'"},
                "start_date": {"type": "string", "description": "YYYY-MM-DD, optional"},
                "end_date": {"type": "string", "description": "YYYY-MM-DD, optional"},
            },
            "required": ["location"],
        },
        handler=SupervisorAgent._tool_check_weather,
        timeout_s=_TOOL_TIMEOUT_LLM_SUB,
    ),
    ToolSpec(
        name="research_news_events",
        tier=T1_READ,
        description="News/Event Crawler sub-agent: recent news about a location plus crowd/congestion level estimate.",
        parameters={
            "type": "object",
            "properties": {
                "location": {"type": "string"},
                "visit_date": {"type": "string", "description": "YYYY-MM-DD, optional"},
            },
            "required": ["location"],
        },
        handler=SupervisorAgent._tool_research_news,
        timeout_s=30.0,
    ),
    ToolSpec(
        name="check_conditions",
        tier=T1_READ,
        description=(
            "One combined go/caution/wait verdict for a location and date range: weather "
            "forecast plus crowd/news signals, cross-checked. Call this at most once and only "
            "when the complete trip is within 16 days from today. For later trips, skip weather "
            "and build the itinerary directly. Use this instead of calling check_weather and "
            "research_news_events separately when advising whether to go."
        ),
        parameters={
            "type": "object",
            "properties": {
                "location": {"type": "string", "description": "Place name, e.g. 'Ha Long'"},
                "start_date": {"type": "string", "description": "YYYY-MM-DD, optional"},
                "end_date": {"type": "string", "description": "YYYY-MM-DD, optional"},
                "visit_date": {"type": "string", "description": "YYYY-MM-DD, single-day visits"},
            },
            "required": ["location"],
        },
        handler=SupervisorAgent._tool_check_conditions,
        timeout_s=_TOOL_TIMEOUT_LLM_SUB,
    ),
    ToolSpec(
        name="find_good_weather_window",
        tier=T1_READ,
        description=(
            "Scan the 16-day forecast horizon and rank windows of consecutive days by weather "
            "score. Use it to propose better dates when conditions look bad."
        ),
        parameters={
            "type": "object",
            "properties": {
                "location": {"type": "string"},
                "start_date": {"type": "string", "description": "YYYY-MM-DD, defaults to today"},
                "days": {"type": "integer", "description": "window length in days (default 7, max 14)"},
            },
            "required": ["location"],
        },
        handler=SupervisorAgent._tool_find_good_weather_window,
        timeout_s=_TOOL_TIMEOUT_LLM_SUB,
    ),
    ToolSpec(
        name="search_places",
        tier=T1_READ,
        description=(
            "Search Vietnamese travel places: instant offline catalog first, automatic "
            "live-OpenStreetMap fallback when the catalog has nothing (slower). "
            "Do NOT use it for route ordering or corridor lookups. Returns places with coordinates."
        ),
        parameters={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "place or area name; diacritics optional"},
                "province": {"type": "string", "description": "restrict to one province, optional"},
                "kind": {
                    "type": "string",
                    "enum": ["attraction", "viewpoint", "beach", "museum", "historic",
                             "nature", "waterfall", "mountain", "cave", "hot_spring",
                             "park", "religious", "theme_park", "artwork"],
                    "description": "optional category filter (catalog only)",
                },
                "limit": {"type": "integer", "description": "max results (default 8)"},
                "allow_live_fallback": {
                    "type": "boolean",
                    "description": "query live OpenStreetMap when the catalog is empty (default true)",
                },
            },
            "required": ["query"],
        },
        handler=SupervisorAgent._tool_search_places,
        timeout_s=_TOOL_TIMEOUT_NET,
    ),
    ToolSpec(
        name="places_along_route",
        tier=T1_READ,
        description=(
            "Places worth stopping at along the road between two points. "
            "Use when the user asks what they will pass on the way somewhere."
        ),
        parameters={
            "type": "object",
            "properties": {
                "origin": {"type": "string", "description": "start place name"},
                "destination": {"type": "string", "description": "end place name"},
                "corridor_km": {"type": "number", "description": "how far off the road to look (default 15)"},
                "limit": {"type": "integer", "description": "max places (default 15)"},
            },
            "required": ["origin", "destination"],
        },
        handler=SupervisorAgent._tool_places_along_route,
        timeout_s=_TOOL_TIMEOUT_NET,
    ),
    ToolSpec(
        name="preview_route_order",
        tier=T1_READ,
        description=(
            "Preview the optimized driving order of stops on a route card. Persists nothing. "
            "Stops need name+lat+lon from search_places. To change the user's saved map plan, "
            "use update_route_plan instead."
        ),
        parameters={
            "type": "object",
            "properties": {
                "stops": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "name": {"type": "string"},
                            "lat": {"type": "number"},
                            "lon": {"type": "number"},
                        },
                        "required": ["name", "lat", "lon"],
                    },
                }
            },
            "required": ["stops"],
        },
        handler=SupervisorAgent._tool_preview_route_order,
        timeout_s=_TOOL_TIMEOUT_LLM_SUB,
    ),
    ToolSpec(
        name="build_plan",
        tier=T2_WRITE,
        description="Present and save a structured day-by-day travel plan as a plan card. Use after user approval.",
        parameters={
            "type": "object",
            "properties": {
                "title": {"type": "string"},
                "destination": {"type": "string"},
                "days": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "date": {"type": "string"},
                            "title": {"type": "string"},
                            "notes": {"type": "string"},
                            "stops": {
                                "type": "array",
                                "items": {
                                    "type": "object",
                                    "properties": {
                                        "name": {"type": "string"},
                                        "order": {"type": "integer"},
                                        "suggested_duration_hours": {"type": "number"},
                                        "description": {"type": "string"},
                                        "lat": {
                                            "type": "number",
                                            "description": "latitude from search_places - always include it so the stop can be mapped",
                                        },
                                        "lon": {"type": "number", "description": "longitude, as above"},
                                    },
                                    "required": ["name"],
                                },
                            },
                        },
                        "required": ["date"],
                    },
                },
                "tips": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["title", "destination", "days"],
        },
        handler=SupervisorAgent._tool_build_plan,
        timeout_s=_TOOL_TIMEOUT_FAST,
    ),
    ToolSpec(
        name="ask_user",
        tier=CONTROL,
        description=(
            "Ask the user a clarifying question. The loop pauses until they answer. Give AT MOST "
            "3 short options - the user can always type their own answer instead, so never repeat "
            "the options inside the question text. Pass option_source=\"provinces\" to get "
            "destination options built for you."
        ),
        parameters={
            "type": "object",
            "properties": {
                "question": {"type": "string"},
                "options": {
                    "type": "array",
                    "maxItems": MAX_ASK_OPTIONS,
                    "items": {
                        "type": "object",
                        "properties": {
                            "value": {"type": "string"},
                            "label": {"type": "string"},
                        },
                        "required": ["value", "label"],
                    },
                    "description": "up to 3 quick-answer buttons; free text is always available",
                },
                "option_source": {
                    "type": "string",
                    "enum": ["provinces", "trips"],
                    "description": "append ready-made options: Vietnam provinces, or the user's trips",
                },
                "option_region": {
                    "type": "string",
                    "enum": ["north", "central", "south"],
                    "description": "filter provinces by region (with option_source=provinces)",
                },
                "free_text_allowed": {"type": "boolean", "default": True},
            },
            "required": ["question"],
        },
        handler=SupervisorAgent._tool_ask_user,
        timeout_s=None,  # waits for a human
    ),
    ToolSpec(
        name="suggest",
        tier=CONTROL,
        description="Show a suggestion card, e.g. better dates or alternative locations when conditions are bad.",
        parameters={
            "type": "object",
            "properties": {
                "kind": {
                    "type": "string",
                    "enum": ["alternative_location", "better_dates", "go_ahead", "general"],
                },
                "text": {"type": "string"},
                "alternatives": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["kind", "text"],
        },
        handler=SupervisorAgent._tool_suggest,
        timeout_s=_TOOL_TIMEOUT_FAST,
    ),
    ToolSpec(
        name="get_route_plan",
        tier=T1_READ,
        description=(
            "Read the route the user built by hand on the map planner: origin, destination "
            "and the stops they picked. Call this before commenting on or changing their plan."
        ),
        parameters={
            "type": "object",
            "properties": {"trip_id": {"type": "string", "description": "defaults to the active trip"}},
        },
        handler=SupervisorAgent._tool_get_route_plan,
        timeout_s=_TOOL_TIMEOUT_STORE,
    ),
    ToolSpec(
        name="update_route_plan",
        tier=T3_APPROVAL,
        description=(
            "Change the stops on the user's map plan. Include EVERY stop you want kept - "
            "the list replaces what is stored. Stops need name+lat+lon."
        ),
        parameters={
            "type": "object",
            "properties": {
                "trip_id": {"type": "string", "description": "defaults to the active trip"},
                "idempotency_key": {
                    "type": "string",
                    "description": "unique key for this action; a repeated call with the same key does nothing new",
                },
                "stops": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "id": {"type": "string"},
                            "name": {"type": "string"},
                            "lat": {"type": "number"},
                            "lon": {"type": "number"},
                        },
                        "required": ["name", "lat", "lon"],
                    },
                },
                "origin": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string"},
                        "lat": {"type": "number"},
                        "lon": {"type": "number"},
                    },
                    "required": ["name", "lat", "lon"],
                },
                "destination": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string"},
                        "lat": {"type": "number"},
                        "lon": {"type": "number"},
                    },
                    "required": ["name", "lat", "lon"],
                },
            },
            "required": ["stops"],
        },
        handler=SupervisorAgent._tool_update_route_plan,
        timeout_s=_TOOL_TIMEOUT_NET,
    ),
    ToolSpec(
        name="add_plan_stop",
        tier=T2_WRITE,
        description=(
            "Add ONE stop to the user's saved map plan, appending at the end or at `position`. "
            "Prefer this over update_route_plan for small changes - no need to repeat the other stops."
        ),
        parameters={
            "type": "object",
            "properties": {
                "trip_id": {"type": "string", "description": "defaults to the active trip"},
                "stop": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string"},
                        "lat": {"type": "number"},
                        "lon": {"type": "number"},
                    },
                    "required": ["name", "lat", "lon"],
                },
                "position": {"type": "integer", "description": "0-based insertion index; omit to append"},
            },
            "required": ["stop"],
        },
        handler=SupervisorAgent._tool_add_plan_stop,
        timeout_s=_TOOL_TIMEOUT_NET,
    ),
    ToolSpec(
        name="remove_plan_stop",
        tier=T2_WRITE,
        description=(
            "Remove ONE stop from the user's saved map plan by `name` or `index`. "
            "Prefer this over update_route_plan for small changes."
        ),
        parameters={
            "type": "object",
            "properties": {
                "trip_id": {"type": "string", "description": "defaults to the active trip"},
                "name": {"type": "string", "description": "exact stop name"},
                "index": {"type": "integer", "description": "0-based position (alternative to name)"},
            },
        },
        handler=SupervisorAgent._tool_remove_plan_stop,
        timeout_s=_TOOL_TIMEOUT_NET,
    ),
    ToolSpec(
        name="reorder_plan_stops",
        tier=T2_WRITE,
        description=(
            "Change the VISIT ORDER of the user's saved map plan. `ordered_names` must be "
            "exactly the existing stop names in the new order - stops cannot be added or "
            "removed here. Prefer update_route_plan for membership changes."
        ),
        parameters={
            "type": "object",
            "properties": {
                "trip_id": {"type": "string", "description": "defaults to the active trip"},
                "ordered_names": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "all existing stop names, in the new visit order",
                },
            },
            "required": ["ordered_names"],
        },
        handler=SupervisorAgent._tool_reorder_plan_stops,
        timeout_s=_TOOL_TIMEOUT_NET,
    ),
    ToolSpec(
        name="create_trip",
        tier=T2_WRITE,
        description="Create a new trip for the user and return its id.",
        parameters={
            "type": "object",
            "properties": {
                "title": {"type": "string"},
                "destination": {"type": "string"},
                "start_date": {"type": "string", "description": "YYYY-MM-DD, optional"},
                "end_date": {"type": "string", "description": "YYYY-MM-DD, optional"},
                "budget": {"type": "number", "description": "total budget in VND, optional"},
                "notes": {"type": "string"},
                "followed": {"type": "boolean", "default": False},
                "idempotency_key": {
                    "type": "string",
                    "description": "unique key for this action; a repeated call with the same key does nothing new",
                },
            },
            "required": ["title"],
        },
        handler=SupervisorAgent._tool_create_trip,
        timeout_s=_TOOL_TIMEOUT_STORE,
    ),
    ToolSpec(
        name="list_trips",
        tier=T1_READ,
        description="List all of the user's trips (id, title, destination, dates, status, followed).",
        parameters={"type": "object", "properties": {}},
        handler=SupervisorAgent._tool_list_trips,
        timeout_s=_TOOL_TIMEOUT_STORE,
    ),
    ToolSpec(
        name="get_trip_detail",
        tier=T1_READ,
        description="Full detail of one trip: fields, latest plan summary, expenses and totals by location.",
        parameters={
            "type": "object",
            "properties": {"trip_id": {"type": "string"}},
            "required": ["trip_id"],
        },
        handler=SupervisorAgent._tool_get_trip_detail,
        timeout_s=_TOOL_TIMEOUT_STORE,
    ),
    ToolSpec(
        name="update_trip",
        tier=T2_WRITE,
        description="Update one or more fields of an existing trip. Only include the fields to change.",
        parameters={
            "type": "object",
            "properties": {
                "trip_id": {"type": "string"},
                "title": {"type": "string"},
                "destination": {"type": "string"},
                "status": {
                    "type": "string",
                    "enum": ["draft", "planning", "ongoing", "completed", "cancelled"],
                },
                "start_date": {"type": "string"},
                "end_date": {"type": "string"},
                "budget": {"type": "number"},
                "notes": {"type": "string"},
            },
            "required": ["trip_id"],
        },
        handler=SupervisorAgent._tool_update_trip,
        timeout_s=_TOOL_TIMEOUT_STORE,
    ),
    ToolSpec(
        name="delete_trip",
        tier=T3_APPROVAL,
        description="Permanently delete a trip (and its plans/expenses). Confirm with ask_user first unless explicit.",
        parameters={
            "type": "object",
            "properties": {
                "trip_id": {"type": "string"},
                "idempotency_key": {
                    "type": "string",
                    "description": "unique key for this action; a repeated call with the same key does nothing new",
                },
            },
            "required": ["trip_id"],
        },
        handler=SupervisorAgent._tool_delete_trip,
        timeout_s=_TOOL_TIMEOUT_STORE,
    ),
    ToolSpec(
        name="follow_trip",
        tier=T2_WRITE,
        description="Follow/unfollow a trip. Following means the user is tracking it; typically also set status='ongoing'.",
        parameters={
            "type": "object",
            "properties": {
                "trip_id": {"type": "string"},
                "followed": {"type": "boolean", "description": "omit to toggle"},
                "status": {"type": "string", "enum": ["planning", "ongoing", "completed", "cancelled"]},
            },
            "required": ["trip_id"],
        },
        handler=SupervisorAgent._tool_follow_trip,
        timeout_s=_TOOL_TIMEOUT_STORE,
    ),
    ToolSpec(
        name="add_cost_note",
        tier=T2_WRITE,
        description="Record a cost/expense for a trip at a location. Amount in VND.",
        parameters={
            "type": "object",
            "properties": {
                "trip_id": {"type": "string"},
                "amount": {"type": "number", "description": "VND, positive number"},
                "location": {"type": "string", "description": "place where money was spent"},
                "description": {"type": "string"},
                "category": {
                    "type": "string",
                    "enum": ["food", "transport", "ticket", "hotel", "shopping", "other"],
                },
                "spent_at": {"type": "string", "description": "YYYY-MM-DD, defaults to today"},
                "idempotency_key": {
                    "type": "string",
                    "description": "unique key for this action; a repeated call with the same key does nothing new",
                },
            },
            "required": ["trip_id", "amount"],
        },
        handler=SupervisorAgent._tool_add_cost_note,
        timeout_s=_TOOL_TIMEOUT_STORE,
    ),
    ToolSpec(
        name="get_spending_summary",
        tier=T1_READ,
        description=(
            "Spending totals: per-location totals and grand total. Pass trip_id for one trip; "
            "omit it for a summary across all of the user's trips."
        ),
        parameters={
            "type": "object",
            "properties": {"trip_id": {"type": "string", "description": "omit for all trips"}},
        },
        handler=SupervisorAgent._tool_get_spending_summary,
        timeout_s=_TOOL_TIMEOUT_STORE,
    ),
    ToolSpec(
        name="delete_cost",
        tier=T3_APPROVAL,
        description="Delete a single cost note by id. Confirm with ask_user first unless explicit.",
        parameters={
            "type": "object",
            "properties": {"expense_id": {"type": "string"},
                "idempotency_key": {
                    "type": "string",
                    "description": "unique key for this action; a repeated call with the same key does nothing new",
                },
            },
            "required": ["expense_id"],
        },
        handler=SupervisorAgent._tool_delete_cost,
        timeout_s=_TOOL_TIMEOUT_STORE,
    ),
]

TOOL_REGISTRY: dict[str, ToolSpec] = {s.name: s for s in TOOL_SPECS}
TOOL_SCHEMAS: list[dict[str, Any]] = [s.schema for s in TOOL_SPECS]


def _place_ref(place: dict[str, Any]) -> PlaceRef:
    """Catalog place (or a bare {name, lat, lon}) -> protocol PlaceRef."""
    return PlaceRef(
        id=place.get("id", ""),
        name=place["name"],
        lat=place["lat"],
        lon=place["lon"],
        kind=place.get("kind", "attraction"),
        province=place.get("province", ""),
        popularity=int(place.get("popularity") or 0),
        distance_from_route_km=place.get("distance_from_route_km"),
    )


def _stop_ref(raw: dict[str, Any] | None) -> RouteStopRef | None:
    if not raw:
        return None
    return RouteStopRef(
        id=raw.get("id", ""),
        name=raw["name"],
        lat=float(raw["lat"]),
        lon=float(raw["lon"]),
    )


def _stop_coords(stop: dict[str, Any]) -> dict[str, float]:
    """Coordinates for a plan stop, from the model or looked up by name.

    Models routinely drop lat/lon even when told not to, and a stop without
    coordinates cannot be mapped - so fall back to the offline catalog.
    """
    lat, lon = stop.get("lat"), stop.get("lon")
    if lat is not None and lon is not None:
        return {"lat": float(lat), "lon": float(lon)}
    try:
        hits = catalog.search_places(stop.get("name", ""), limit=1)
    except Exception:  # noqa: BLE001 - dataset may not be generated yet
        return {}
    return {"lat": hits[0]["lat"], "lon": hits[0]["lon"]} if hits else {}


def _route_plan_map_card(plan: RoutePlan) -> MapCard:
    """Render a stored manual plan as a map card for the chat transcript."""
    return MapCard(
        title=plan.name or "Kế hoạch trên bản đồ",
        places=[_place_ref(s.model_dump()) for s in plan.stops],
        origin=_place_ref(plan.origin.model_dump()) if plan.origin else None,
        destination=_place_ref(plan.destination.model_dump()) if plan.destination else None,
        route_geometry=plan.geometry,
        geometry_source=plan.geometry_source,  # type: ignore[arg-type]
        corridor_km=plan.corridor_km,
        total_distance_km=plan.total_distance_km,
        total_duration_min=plan.total_duration_min,
    )


# Event queue bridges nested tool handlers to the chat() generator.
# Backed by a contextvar so concurrent requests (web server) each get
# their own isolated queue within their async task.
_queue_var: ContextVar[list[Any] | None] = ContextVar("viettravel_events", default=None)


def _queue() -> list[Any]:
    q = _queue_var.get()
    if q is None:
        q = []
        _queue_var.set(q)
    return q


def emit(event: Any, _args: dict | None = None) -> None:
    """Queue a presentation event emitted during tool execution."""
    _queue().append(event)


def drain_events() -> list[Any]:
    q = _queue()
    out = q[:]
    q.clear()
    return out


def get_model_name() -> str:
    return get_settings().openai_model
