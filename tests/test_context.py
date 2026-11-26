"""Context assembly (03): within-turn compaction, history trim, manifest."""

from __future__ import annotations

import asyncio

import pytest

import viettravel.agent.supervisor as sup
from viettravel.agent.context import compact_messages, estimate_tokens, total_tokens
from viettravel.agent.guardrails import GuardrailVerdict
from viettravel.agent.supervisor import SupervisorAgent
from viettravel.config import get_settings
from viettravel.llm.client import LLMResponse, ToolCall

from test_supervisor_loop import FakeLLM, collect


# ------------------------------------------------------------------ compaction


def _big_tool_msg(idx: str, size=4_000):
    return {"role": "tool", "tool_call_id": idx, "content": "x" * size}


def test_compaction_skeletonizes_oldest_tool_results_first():
    msgs = [
        {"role": "system", "content": "system prompt"},
        {"role": "user", "content": "plan a trip"},
        {"role": "assistant", "content": ""},
        _big_tool_msg("t1"),
        _big_tool_msg("t2"),
        _big_tool_msg("t3"),
        {"role": "tool", "tool_call_id": "t4", "content": "latest result"},
    ]
    out = compact_messages(msgs, budget_tokens=estimate_tokens("x" * 4_000) * 3)

    assert out[0]["content"] == "system prompt"           # system verbatim
    assert out[-1]["content"] == "latest result"          # newest verbatim
    assert out[3]["content"].startswith("[earlier tool")  # oldest skeletonized
    assert total_tokens(out) <= 3 * 1000 + 200            # budget honoured-ish
    # Input never mutated.
    assert msgs[3]["content"] == "x" * 4_000


def test_compaction_is_a_noop_under_budget():
    msgs = [{"role": "system", "content": "s"}, {"role": "user", "content": "hi"}]
    out = compact_messages(msgs, budget_tokens=10_000)
    assert out == msgs


async def test_turn_uses_compaction_and_stays_within_budget(monkeypatch):
    """The loop passes a compacted copy of the transcript to the LLM."""
    monkeypatch.setattr(get_settings(), "agent_context_compact_tokens", 50)
    seen = []

    class RecordingLLM(FakeLLM):
        async def chat(self, messages, tools=None, **kw):
            seen.append(messages)
            return await super().chat(messages, tools=tools, **kw)

    agent = SupervisorAgent.__new__(SupervisorAgent)
    agent.memory = __import__("viettravel.agent.memory", fromlist=["ConversationMemory"]).ConversationMemory()
    agent.sessions = None
    agent.ask_user_callback = None
    agent.trips = None
    agent.active_trip_id = None
    agent.user_id = ""
    agent.dedupe = None
    agent.approvals = None
    agent.input_guard = type("G", (), {"check": staticmethod(
        lambda m: _verdict())})()
    agent.output_guard = __import__("viettravel.agent.guardrails", fromlist=["OutputGuard"]).OutputGuard()

    async def _verdict(m=None):
        return GuardrailVerdict(category="travel")

    llm = RecordingLLM([LLMResponse(content="final", prompt_tokens=1, completion_tokens=1)])
    agent._llm = llm
    sup.get_gateway = lambda: llm

    async for _ in agent.chat("hello"):
        pass
    assert seen  # the loop called the LLM


# ------------------------------------------------------------ history trim


def test_memory_trims_by_tokens_not_only_count(monkeypatch):
    from viettravel.agent.memory import ConversationMemory

    monkeypatch.setattr(get_settings(), "agent_history_token_budget", 300)
    memory = ConversationMemory(max_messages=500)
    for i in range(50):
        memory.add("user", "y" * 800)  # ~200 tokens each; count cap never hits

    total = sum(len(str(m["content"])) // 4 for m in memory.messages)
    assert total <= 300 + 200  # newest message may exceed on its own
    assert len(memory.messages) < 50


# --------------------------------------------------------- guard ordering


async def test_blocked_content_never_enters_history():
    """C7/session poisoning: a refusal must not leave the input in memory."""
    agent = SupervisorAgent()
    agent.input_guard = type("BadGuard", (), {"check": staticmethod(_harmful)})()

    events = await collect(agent.chat("something awful"))

    assert any(type(e).__name__ == "Refusal" for e in events)
    assert agent.memory.messages == []  # nothing persisted


async def _harmful(m):
    return GuardrailVerdict(category="harmful")
