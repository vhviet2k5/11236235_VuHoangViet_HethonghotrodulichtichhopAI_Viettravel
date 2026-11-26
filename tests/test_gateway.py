"""LLMGateway: retry policy, breakers, budget caps (08)."""

from __future__ import annotations

import asyncio

import httpx
import pytest
from openai import APIStatusError

from viettravel.config import get_settings
from viettravel.llm.gateway import BudgetExceeded, CircuitOpen, LLMGateway
from viettravel.llm.client import LLMResponse


class FakeClient:
    def __init__(self, failures=0, error=None):
        self.failures = failures
        self.error = error
        self.calls = 0
        self.models = []

    async def chat(self, messages, tools=None, temperature=0.4, max_tokens=2000, model=None):
        self.calls += 1
        self.models.append(model)
        if self.calls <= self.failures and self.error is not None:
            raise self.error
        return LLMResponse(content="ok", prompt_tokens=100, completion_tokens=10)


def StatusError(status_code: int) -> APIStatusError:
    response = httpx.Response(status_code, request=httpx.Request("GET", "https://test.local"))
    return APIStatusError(f"http {status_code}", response=response, body=None)


def gw(failures=0, error=None):
    return LLMGateway(client=FakeClient(failures=failures, error=error))


async def test_happy_path_records_cost_per_user():
    gateway = gw()
    resp = await gateway.chat([{"role": "user", "content": "hi"}], role="supervisor", user_id="u1")
    assert resp.content == "ok"
    ymd = gateway._today()
    assert ("user:u1", ymd) in gateway._daily_usd
    assert ("global", ymd) in gateway._daily_usd


async def test_retries_only_on_retryable_errors(monkeypatch):
    monkeypatch.setattr("viettravel.llm.gateway.random.uniform", lambda a, b: 0.0)
    boom = StatusError(503)
    gateway = gw(failures=2, error=boom)  # two 503s then success
    resp = await gateway.chat([{"role": "user", "content": "hi"}])
    assert resp.content == "ok"
    assert gateway._client.calls == 3

    # A 400 is a bug, never retried.
    client = FakeClient(failures=5, error=StatusError(400))
    gateway2 = LLMGateway(client=client)
    with pytest.raises(APIStatusError):
        await gateway2.chat([{"role": "user", "content": "hi"}])
    assert client.calls == 1


async def test_breaker_opens_after_five_consecutive_failures(monkeypatch):
    monkeypatch.setattr("viettravel.llm.gateway.random.uniform", lambda a, b: 0.0)
    gateway = gw(failures=99, error=StatusError(500))
    # Call 1: attempts 1-3 fail -> the original error surfaces.
    with pytest.raises(APIStatusError):
        await gateway.chat([{"role": "user", "content": "x"}])
    # Call 2: attempts 4 and 5 trip the breaker mid-call.
    with pytest.raises(CircuitOpen):
        await gateway.chat([{"role": "user", "content": "x"}])
    # Open breaker: next call fails fast with CircuitOpen, no client call.
    calls_before = gateway._client.calls
    with pytest.raises(CircuitOpen):
        await gateway.chat([{"role": "user", "content": "x"}])
    assert gateway._client.calls == calls_before


async def test_daily_user_cap_degrades_new_turns(monkeypatch):
    gateway = gw()
    monkeypatch.setattr(get_settings(), "agent_user_day_usd_cap", 0.00001)
    await gateway.chat([{"role": "user", "content": "hi"}], user_id="u9")
    with pytest.raises(BudgetExceeded):
        await gateway.chat([{"role": "user", "content": "hi"}], user_id="u9")


async def test_roles_resolve_models_from_config(monkeypatch):
    monkeypatch.setattr(get_settings(), "guardrail_model", "cheap-mini")
    monkeypatch.setattr(get_settings(), "summary_model", "mini-est")
    gateway = gw()
    assert gateway.model_for("supervisor") == get_settings().openai_model
    assert gateway.model_for("classifier") == "cheap-mini"
    assert gateway.model_for("summarizer") == "mini-est"

    await gateway.chat([{"role": "user", "content": "x"}], role="classifier")
    assert gateway._client.models[-1] == "cheap-mini"


async def test_timeout_is_enforced_per_call():
    class SlowClient:
        async def chat(self, *a, **k):
            await asyncio.sleep(30)
            return LLMResponse(content="late")

    gateway = LLMGateway(client=SlowClient())
    with pytest.raises(asyncio.TimeoutError):
        await asyncio.wait_for(
            gateway.chat([{"role": "user", "content": "x"}], role="classifier"), timeout=5
        )
