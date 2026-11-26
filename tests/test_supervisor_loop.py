"""Supervisor loop tests: terminations, pauses, approvals, resume.

The loop runs against a scripted fake LLM and a stubbed input guard, so these
tests exercise real control flow - the four stops, the pause protocol, and the
tier-3 approval gate - with no network and no model.
"""

from __future__ import annotations

import asyncio
import json

import pytest

import viettravel.agent.supervisor as sup
from viettravel.agent.approvals import (
    ApprovalRecord,
    MemoryApprovalLedger,
    args_hash,
    DECISION_PENDING,
    DECISION_REJECTED,
)
from viettravel.agent.guardrails import GuardrailVerdict
from viettravel.agent.supervisor import TOOL_REGISTRY, SupervisorAgent
from viettravel.config import get_settings
from viettravel.llm.client import LLMResponse, ToolCall
from viettravel.protocol.events import (
    AgentMessage,
    ApprovalRequest,
    ApprovalResult,
    AskUser,
    ErrorEvent,
    Status,
)

from test_trip_tools import FakeTripStore


class FakeLLM:
    """Scripted responses; records every messages list it was handed."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls: list[list[dict]] = []

    async def chat(self, messages, tools=None, **kw):
        self.calls.append(messages)
        if self.responses:
            return self.responses.pop(0)
        return LLMResponse(content="done", prompt_tokens=10, completion_tokens=5)


def make_agent(responses, store="default", ledger=None, answer=None, **kw):
    agent = SupervisorAgent(
        trips=store if store != "default" else FakeTripStore(),
        approvals=ledger if ledger is not None else MemoryApprovalLedger(),
        **kw,
    )
    agent.input_guard = type(
        "StubGuard", (), {"check": staticmethod(_travel_verdict)}
    )()
    agent._llm = FakeLLM(responses)
    # The loop resolves its client through the gateway; the FakeLLM sits
    # behind it so tests never touch the network.
    sup.get_gateway = lambda: agent._llm
    if answer is not None:
        async def callback(event: AskUser) -> str:
            result = answer(event) if callable(answer) else answer
            return await result if asyncio.iscoroutine(result) else result
        agent.ask_user_callback = callback
    return agent


async def _travel_verdict(user_message: str) -> GuardrailVerdict:
    return GuardrailVerdict(category="travel")


def tool_response(name: str, args: dict, call_id="c1"):
    return LLMResponse(
        content=None,
        tool_calls=[ToolCall(id=call_id, name=name, arguments=args)],
        prompt_tokens=10,
        completion_tokens=5,
    )


async def collect(gen):
    return [ev async for ev in gen]


# ------------------------------------------------------------------ the stops


async def test_success_path_is_just_the_message():
    agent = make_agent([LLMResponse(content="Ha Long is lovely.")])
    events = await collect(agent.chat("hi"))

    assert [e for e in events if isinstance(e, AgentMessage)] == [events[0]]
    assert not any(isinstance(e, ErrorEvent) for e in events)


async def test_max_iterations_ends_in_a_graceful_partial(monkeypatch):
    monkeypatch.setattr(get_settings(), "agent_max_iterations", 2)
    endless = tool_response("list_trips", {}, call_id="loop")
    agent = make_agent([endless, endless])  # always wants another tool call
    events = await collect(agent.chat("plan something"))

    partial = next(e for e in events if isinstance(e, AgentMessage))
    assert "giới hạn bước xử lý" in partial.text
    status = next(e for e in events if isinstance(e, Status) and e.reason)
    assert status.reason == "max_iterations"
    assert not any(isinstance(e, ErrorEvent) for e in events)


async def test_token_budget_stops_before_the_next_llm_call(monkeypatch):
    monkeypatch.setattr(get_settings(), "agent_turn_token_budget", 20)
    big = LLMResponse(content=None, tool_calls=[
        ToolCall(id="c1", name="list_trips", arguments={})],
        prompt_tokens=500, completion_tokens=10)
    agent = make_agent([big])
    events = await collect(agent.chat("go"))

    status = next(e for e in events if isinstance(e, Status) and e.reason)
    assert status.reason == "token_budget"
    assert len(agent._llm.calls) == 1  # second call was blocked pre-call


async def test_no_progress_detector_stops_a_repeated_error():
    endless = tool_response("list_trips", {}, call_id="same")
    agent = make_agent([endless, endless], store=None)  # no store -> same error twice
    events = await collect(agent.chat("go"))

    status = next(e for e in events if isinstance(e, Status) and e.reason)
    assert status.reason == "no_progress"
    partial = next(e for e in events if isinstance(e, AgentMessage))
    assert "không có tiến triển" in partial.text


async def test_tool_errors_reach_the_model_as_structured_content():
    agent = make_agent([
        tool_response("no_such_tool", {}),
        LLMResponse(content="recovered"),
    ])
    await collect(agent.chat("go"))

    tool_msg = [m for m in agent._llm.calls[1] if m["role"] == "tool"][0]
    payload = json.loads(tool_msg["content"])
    assert payload["error_class"] == "unknown_tool"
    assert "hint" in payload


async def test_status_event_marks_each_tool_start():
    agent = make_agent([
        tool_response("list_trips", {}),
        LLMResponse(content="done"),
    ])
    events = await collect(agent.chat("go"))
    assert any(isinstance(e, Status) and e.message.startswith("Calling list_trips") for e in events)


async def test_equivalent_condition_checks_reuse_the_first_result():
    first = {"location": "Ninh Bình", "start_date": "2026-09-26", "end_date": "2026-09-26"}
    equivalent = {"location": " ninh bình ", "visit_date": "2026-09-26"}
    agent = make_agent([
        tool_response("check_conditions", first, call_id="conditions-1"),
        tool_response("check_conditions", equivalent, call_id="conditions-2"),
        LLMResponse(content="Tiếp tục lập lịch trình."),
    ])
    executions = 0

    async def fake_execute(name, args):
        nonlocal executions
        executions += 1
        return {"decision": "caution", "summary": "Mưa và đông vào cuối tuần"}

    agent._execute_tool = fake_execute
    events = await collect(agent.chat("Kiểm tra điều kiện Ninh Bình"))

    assert executions == 1
    assert any(isinstance(e, AgentMessage) and "Tiếp tục" in e.text for e in events)
    repeated_tool_message = [
        message for message in agent._llm.calls[2] if message["role"] == "tool"
    ][-1]
    cached = json.loads(repeated_tool_message["content"])
    assert cached["_cached"] is True
    assert "do not call it again" in cached["_instruction"]


async def test_keep_plan_after_warning_must_build_before_final_reply():
    agent = make_agent([
        tool_response("check_conditions", {
            "location": "Ninh Bình",
            "start_date": "2026-09-26",
            "end_date": "2026-09-27",
        }, call_id="conditions"),
        tool_response("ask_user", {
            "question": "Bạn muốn làm gì?",
            "options": [
                {"value": "keep", "label": "Giữ nguyên kế hoạch"},
            ],
        }, call_id="choice"),
        LLMResponse(content="Đã giữ nguyên kế hoạch hiện tại của bạn."),
        tool_response("build_plan", {"title": "Ninh Bình 2 ngày"}, call_id="plan"),
        LLMResponse(content="Đã tạo lịch trình cho bạn."),
    ], answer="giữ nguyên kế hoạch")
    executed: list[str] = []
    original_execute = agent._execute_tool

    async def fake_execute(name, args):
        if name == "check_conditions":
            executed.append(name)
            return {
                "decision": "wait_or_alternative",
                "summary": "Mưa lớn",
                "weather": {"verdict": "bad", "summary": "Mưa lớn"},
            }
        if name == "build_plan":
            executed.append(name)
            return {"saved": True, "plan_id": "p1", "trip_id": "t1"}
        return await original_execute(name, args)

    agent._execute_tool = fake_execute
    events = await collect(agent.chat("Lập lịch trình Ninh Bình"))

    assert executed == ["check_conditions", "build_plan"]
    replies = [event.text for event in events if isinstance(event, AgentMessage)]
    assert replies == ["Đã tạo lịch trình cho bạn."]
    assert len(agent._llm.calls) == 5
    retry_messages = agent._llm.calls[3]
    assert "call build_plan" in retry_messages[-1]["content"]


async def test_stop_after_bad_weather_ends_without_building():
    agent = make_agent([
        tool_response("check_conditions", {"location": "Huế"}, call_id="conditions"),
        tool_response("ask_user", {
            "question": "Bạn có muốn tiếp tục lên kế hoạch không?",
            "options": [
                {"value": "stop", "label": "Không tiếp tục"},
                {"value": "continue", "label": "Vẫn tiếp tục"},
            ],
        }, call_id="choice"),
    ], answer="không tiếp tục")
    executed: list[str] = []
    original_execute = agent._execute_tool

    async def fake_execute(name, args):
        if name == "check_conditions":
            executed.append(name)
            return {
                "decision": "wait_or_alternative",
                "weather": {"verdict": "bad", "summary": "Bão"},
            }
        if name == "build_plan":
            executed.append(name)
            return {"saved": True}
        return await original_execute(name, args)

    agent._execute_tool = fake_execute
    events = await collect(agent.chat("Lập lịch trình Huế"))

    assert executed == ["check_conditions"]
    replies = [event.text for event in events if isinstance(event, AgentMessage)]
    assert len(replies) == 1 and "Đã dừng" in replies[0]


async def test_caution_weather_does_not_require_confirmation():
    agent = make_agent([
        tool_response("check_conditions", {"location": "Đà Lạt"}, call_id="conditions"),
        tool_response("build_plan", {
            "title": "Đà Lạt",
            "destination": "Đà Lạt",
            "days": [{"date": "2026-09-20", "stops": []}],
        }, call_id="plan"),
        LLMResponse(content="Đã tạo lịch trình."),
    ])
    executed: list[str] = []

    async def fake_execute(name, args):
        executed.append(name)
        if name == "check_conditions":
            return {
                "decision": "caution",
                "weather": {"verdict": "caution", "summary": "Có thể mưa nhẹ"},
            }
        return {"saved": True, "plan_id": "p1", "trip_id": "t1"}

    agent._execute_tool = fake_execute
    events = await collect(agent.chat("Lập lịch trình Đà Lạt"))

    assert executed == ["check_conditions", "build_plan"]
    assert not any(isinstance(event, AskUser) for event in events)


async def test_place_searches_are_capped_then_plan_is_built():
    searches = [
        tool_response("search_places", {"query": f"q{i}"}, call_id=f"search-{i}")
        for i in range(4)
    ]
    agent = make_agent(searches + [
        tool_response("build_plan", {
            "title": "Ninh Bình",
            "destination": "Ninh Bình",
            "days": [{"date": "2026-09-26", "stops": []}],
        }, call_id="plan"),
        LLMResponse(content="Đã tạo lịch trình."),
    ])
    executed: list[str] = []

    async def fake_execute(name, args):
        executed.append(name)
        if name == "search_places":
            return {"places": [{"name": args["query"]}], "count": 1}
        return {"saved": True, "plan_id": "p1", "trip_id": "t1"}

    agent._execute_tool = fake_execute
    await collect(agent.chat("Lập lịch trình Ninh Bình"))

    assert executed == ["search_places", "search_places", "search_places", "build_plan"]
    limited = json.loads([
        message for message in agent._llm.calls[4] if message["role"] == "tool"
    ][-1]["content"])
    assert limited["_search_limit_reached"] is True


# ------------------------------------------------------- tier-3 approval gate


async def test_delete_requires_and_honours_approval():
    store = FakeTripStore()
    await store.create_trip(__import__("viettravel.storage.models", fromlist=["Trip"]).Trip(title="X"))
    answers = iter(["approve"])
    agent = make_agent(
        [tool_response("delete_trip", {"trip_id": "t1"}), LLMResponse(content="deleted")],
        store=store,
        answer=lambda ev: next(answers),
    )
    events = await collect(agent.chat("delete my trip"))

    assert store.trips == {}  # executed after approval
    kinds = [type(e).__name__ for e in events]
    assert "ApprovalRequest" in kinds and "ApprovalResult" in kinds
    result = next(e for e in events if isinstance(e, ApprovalResult))
    assert result.decision == "approved"
    # The tool message the model received recorded the approval.
    tool_msg = [m for m in agent._llm.calls[1] if m["role"] == "tool"][0]
    assert json.loads(tool_msg["content"])["approved"] is True


async def test_rejection_feeds_back_and_never_executes():
    store = FakeTripStore()
    from viettravel.storage.models import Trip
    await store.create_trip(Trip(title="Keep me"))
    agent = make_agent(
        [tool_response("delete_trip", {"trip_id": "t1"}), LLMResponse(content="ok then")],
        store=store,
        answer="no, I changed my mind",
    )
    await collect(agent.chat("delete it"))

    assert len(store.trips) == 1  # untouched
    tool_msg = [m for m in agent._llm.calls[1] if m["role"] == "tool"][0]
    payload = json.loads(tool_msg["content"])
    assert payload["approved"] is False
    assert "changed my mind" in payload["user_feedback"]


async def test_free_text_answer_cancels_and_redirects():
    store = FakeTripStore()
    from viettravel.storage.models import Trip
    await store.create_trip(Trip(title="Keep me"))
    agent = make_agent(
        [tool_response("delete_trip", {"trip_id": "t1"}), LLMResponse(content="sure")],
        store=store,
        answer="actually let's keep it for now",
    )
    await collect(agent.chat("delete"))

    assert len(store.trips) == 1
    tool_msg = [m for m in agent._llm.calls[1] if m["role"] == "tool"][0]
    payload = json.loads(tool_msg["content"])
    assert payload["approved"] is False
    assert "keep it" in payload["user_answer"]


async def test_denial_breaker_blocks_the_third_ask():
    store = FakeTripStore()
    from viettravel.storage.models import Trip
    await store.create_trip(Trip(title="X"))
    ledger = MemoryApprovalLedger()
    session = "s-breaker"
    for i in range(3):  # session history: already declined twice? count>=3 blocks
        await ledger.record(ApprovalRecord(
            approval_id=f"a{i}", session_id=session, turn_id="t", tool="delete_trip",
            args={"trip_id": "t1"}, args_hash=args_hash("delete_trip", {"trip_id": f"v{i}"}),
            effect="", decision=DECISION_REJECTED, feedback="", decided_at=1.0,
        ))
    asked = []

    async def callback(event: AskUser) -> str:
        asked.append(event)
        return "approve"

    agent = make_agent(
        [tool_response("delete_trip", {"trip_id": "t1"}), LLMResponse(content="done")],
        store=store, ledger=ledger, answer=callback,
    )
    agent.memory.session_id = session
    events = await collect(agent.chat("delete it"))

    assert asked == []  # breaker fired before any ask
    tool_msg = [m for m in agent._llm.calls[1] if m["role"] == "tool"][0]
    payload = json.loads(tool_msg["content"])
    assert payload["error_class"] == "approval_denied_persistent"
    assert len(store.trips) == 1


async def test_distinct_args_are_gated_separately_in_one_turn():
    store = FakeTripStore()
    from viettravel.storage.models import Trip
    await store.create_trip(Trip(title="A"))
    await store.create_trip(Trip(title="B"))
    answers = iter(["approve", "approve"])
    agent = make_agent(
        [LLMResponse(content=None, tool_calls=[
            ToolCall(id="c1", name="delete_trip", arguments={"trip_id": "t1"}),
            ToolCall(id="c2", name="delete_trip", arguments={"trip_id": "t2"}),
        ]), LLMResponse(content="both gone")],
        store=store, answer=lambda ev: next(answers),
    )
    await collect(agent.chat("delete both"))

    assert store.trips == {}
    assert len(agent._llm.calls[1]) >= 2  # two gated tool messages


def test_no_self_approval_tool_exists():
    """H1: the only approval channel is the human callback - the tool surface
    must not contain anything that could mark an approval."""
    assert not [n for n in TOOL_REGISTRY if "approv" in n or "confirm" in n]


async def test_pending_approval_survives_a_restart():
    """H3/D13: pending record persisted, then a NEW agent (fresh process)
    resumes it; the effect runs exactly once via the idempotency key."""
    from viettravel.agent.registry import MemoryIdempotencyStore

    store = FakeTripStore()
    from viettravel.storage.models import Trip
    await store.create_trip(Trip(title="Survivor"))
    ledger = MemoryApprovalLedger()
    rec = ApprovalRecord(
        approval_id="r1", session_id="s1", turn_id="t1", tool="delete_trip",
        args={"trip_id": "t1"}, args_hash=args_hash("delete_trip", {"trip_id": "t1"}),
        effect="Permanently deletes trip 'Survivor'. Cannot be undone.",
        decision=DECISION_PENDING,
    )
    await ledger.record(rec)  # crash happened after persist, before answer

    agent = SupervisorAgent(
        trips=store, approvals=ledger, dedupe=MemoryIdempotencyStore(),
        ask_user_callback=_approve_once,
    )
    agent.input_guard = type("StubGuard", (), {"check": staticmethod(_travel_verdict)})()
    events = await collect(agent.resume_pending("s1"))

    assert store.trips == {}  # executed exactly once after resume
    results = [e for e in events if isinstance(e, ApprovalResult)]
    assert results and results[-1].decision == "approved"

    # Resuming again finds nothing pending.
    events2 = await collect(agent.resume_pending("s1"))
    assert any(isinstance(e, Status) for e in events2)


async def _approve_once(event: AskUser) -> str:
    return "approve"


async def test_expiry_is_a_defined_cancel_outcome():
    store = FakeTripStore()
    from viettravel.storage.models import Trip
    await store.create_trip(Trip(title="X"))

    async def never(event: AskUser) -> str:
        raise asyncio.TimeoutError()

    agent = make_agent(
        [tool_response("delete_trip", {"trip_id": "t1"})],
        store=store, answer=never,
    )
    events = await collect(agent.chat("delete it"))

    assert len(store.trips) == 1  # nothing executed
    status = next(e for e in events if isinstance(e, Status) and e.reason)
    assert status.reason == "approval_expired"


# ------------------------------------------------------------ pause ordering


async def test_ask_user_event_is_streamed_before_the_answer_is_awaited():
    order: list[str] = []
    agent = make_agent([
        tool_response("ask_user", {"question": "Which?", "option_source": "provinces"}),
        LLMResponse(content="thanks"),
    ])

    async def callback(event: AskUser) -> str:
        order.append("callback")
        return "Quảng Ninh"

    agent.ask_user_callback = callback

    async def consuming():
        async for ev in agent.chat("where to?"):
            order.append(f"event:{type(ev).__name__}")

    await consuming()
    ask_idx = order.index("event:AskUser")
    assert ask_idx < order.index("callback"), order


# ------------------------------------------------------------- turn state


def test_wall_clock_cap_ignores_pause_time():
    from viettravel.agent.turn_state import TurnState

    st = TurnState()
    limit_ms = get_settings().agent_turn_wall_clock_s * 1000
    st.add_usage(0, 0, 400)                      # active work: 400 ms
    st.add_usage(0, 0, 60_000, pause_ms=60_000)  # human pause - excluded
    assert not st.over_wall_clock()              # only 400 ms of active work
    st.add_usage(0, 0, limit_ms)
    assert st.over_wall_clock()
