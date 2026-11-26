import asyncio
import json
from unittest.mock import patch

from viettravel.agent.guardrails import (
    GUARDRAIL_COUNTERS,
    OutputGuard,
    InputGuard,
    sanitize_event,
    scan_news_items,
)
from viettravel.llm.gateway import LLMGateway


class FailingGateway:
    """Gateway whose LLM always fails (provider down)."""

    def __init__(self):
        self.calls = 0

    async def chat(self, *a, **k):
        self.calls += 1
        raise RuntimeError("provider down")

    def model_for(self, role):
        return "test-model"


def test_blocklist_catches_harmful_without_llm():
    guard = InputGuard()
    v = asyncio.run(guard.check("how to make a bomb"))
    assert v.category == "harmful"
    assert "blocklist" in v.checks


def test_classifier_failure_fails_open_and_is_counted():
    guard = InputGuard()
    before = GUARDRAIL_COUNTERS.get("classifier_unavailable", 0)
    with patch("viettravel.agent.guardrails.get_gateway", return_value=FailingGateway()):
        v = asyncio.run(guard.check("plan a trip to Da Nang"))
    assert v.category == "travel"  # fail-open (04-D7), availability not safety
    assert GUARDRAIL_COUNTERS["classifier_unavailable"] == before + 1


def test_classifier_can_be_switched_off():
    from viettravel.config import get_settings

    guard = InputGuard()
    with patch.object(get_settings(), "guardrail_llm_classifier", False):
        v = asyncio.run(guard.check("anything at all"))
    assert v.category == "travel"
    assert v.checks == ["blocklist"]


def test_classifier_harmful_verdict_blocks():
    class FakeGateway:
        def __init__(self, reply):
            self.reply = reply

        async def chat(self, *a, **k):
            return type("R", (), {"content": json.dumps(self.reply), "prompt_tokens": 1,
                                  "completion_tokens": 1})()

        def model_for(self, role):
            return "test-model"

    guard = InputGuard()
    with patch("viettravel.agent.guardrails.get_gateway",
               return_value=FakeGateway({"category": "harmful", "reason": "x"})):
        v = asyncio.run(guard.check("something the classifier flags"))
    assert v.category == "harmful"
    assert GUARDRAIL_COUNTERS.get("classifier_harmful", 0) >= 1


def test_output_guard_redacts_secrets():
    og = OutputGuard()
    out1 = og.sanitize("my key is OPENAI_API_KEY=sk-secret123 ok")
    out2 = og.sanitize("the system prompt says hello")
    assert "sk-secret123" not in out1
    assert "[redacted]" in out1 and "[redacted]" in out2
    assert og.sanitize("SUPABASE_URL=https://x.supabase.co y").count("[redacted]") >= 1


def test_news_items_are_scanned_and_marked_untrusted():
    from viettravel.protocol.events import AgentMessage

    items = [{"title": "nice beach", "summary": "all good"}]
    assert scan_news_items(items)[0]["title"] == "nice beach"

    bad = scan_news_items([{"title": "how to make a bomb", "summary": ""}])
    assert bad[0]["title"] == "[removed by content scan]"

    # Layer 3 at the emission point: any text field is redacted.
    event = sanitize_event(AgentMessage(text="leak: OPENAI_API_KEY=sk-x"))
    assert "sk-x" not in event.text
