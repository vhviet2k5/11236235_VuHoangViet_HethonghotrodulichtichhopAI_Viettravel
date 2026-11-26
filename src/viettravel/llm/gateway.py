"""LLM gateway: timeouts, retry policy, circuit breakers, budget caps.

Every LLM call passes through here (08: "every outbound call passes through
one wrapper owning timeout, retry, breaker, and budget check"). The raw
`LLMClient` stays transport-only.

Policies (chapters 06/08):
- role -> {model, timeout, attempts}: supervisor 60 s / 3, classifier 10 s / 3,
  summarizer 20 s / 5 (background).
- retry ONLY 429/500/502/503/504/529 and connection errors; `Retry-After` is
  honoured exactly when present; backoff is exponential with full jitter.
- one circuit breaker per (provider host, model): 5 consecutive failures ->
  open 30 s -> one half-open probe.
- daily cost caps per user and global, enforced BEFORE the call: warn at 80%,
  degrade at 100% (progressive, not a cliff: an in-flight turn finishes).
"""

from __future__ import annotations

import asyncio
import logging
import random
import time
from collections import deque
from datetime import date
from urllib.parse import urlsplit

from openai import APIConnectionError, APIStatusError, RateLimitError

from viettravel.config import get_settings
from viettravel.llm.client import LLMClient, LLMResponse, get_llm

logger = logging.getLogger(__name__)

_RETRYABLE_STATUS = {429, 500, 502, 503, 504, 529}
_BASE_BACKOFF_S = 0.5
_BACKOFF_CAP_S = 60.0

_ROLES: dict[str, dict] = {
    "supervisor": {"timeout_s": 60.0, "attempts": 3},
    "classifier": {"timeout_s": 10.0, "attempts": 3},
    "summarizer": {"timeout_s": 20.0, "attempts": 5},
}


class BudgetExceeded(RuntimeError):
    """Daily cost cap reached - the caller should degrade, not retry."""

    def __init__(self, scope: str) -> None:
        super().__init__(f"daily cost cap reached ({scope})")
        self.scope = scope


class CircuitOpen(RuntimeError):
    """The breaker for this (provider, model) is open - fail fast."""

    def __init__(self, key: tuple) -> None:
        super().__init__(f"circuit open for {key}")
        self.key = key


def _host(base_url: str) -> str:
    try:
        return urlsplit(base_url).netloc or base_url
    except ValueError:
        return base_url


def _is_retryable(exc: BaseException) -> bool:
    if isinstance(exc, asyncio.TimeoutError) or isinstance(exc, APIConnectionError):
        return True
    if isinstance(exc, RateLimitError):
        return True
    if isinstance(exc, APIStatusError):
        return getattr(exc, "status_code", None) in _RETRYABLE_STATUS
    return False


def _retry_after_s(exc: BaseException) -> float | None:
    resp = getattr(exc, "response", None)
    headers = getattr(resp, "headers", None)
    raw = headers.get("retry-after") if headers else None
    if raw is None:
        return None
    try:
        return max(float(raw), 0.0)
    except (TypeError, ValueError):
        return None


class LLMGateway:
    def __init__(self, client: LLMClient | None = None) -> None:
        self._client = client or get_llm()
        self._breakers: dict[tuple, dict] = {}
        self._retry_times: deque[float] = deque()
        self._daily_usd: dict[tuple, float] = {}  # ("user:<id>"|"global", ymd) -> usd
        self._warned: set[tuple] = set()

    # ------------------------------------------------------------- roles
    def model_for(self, role: str) -> str:
        s = get_settings()
        if role == "classifier":
            return s.guardrail_model or s.openai_model
        if role == "summarizer":
            return s.summary_model or s.guardrail_model or s.openai_model
        return s.openai_model

    def _breaker_key(self, role: str) -> tuple:
        return (_host(get_settings().openai_base_url), self.model_for(role))

    # ------------------------------------------------------------ budget
    def _today(self) -> str:
        return date.today().isoformat()

    def _check_daily(self, user_id: str) -> None:
        s = get_settings()
        ymd = self._today()
        checks = []
        if user_id and s.agent_user_day_usd_cap > 0:
            checks.append((f"user:{user_id}", s.agent_user_day_usd_cap, "user_daily"))
        if s.agent_daily_usd_cap > 0:
            checks.append(("global", s.agent_daily_usd_cap, "global_daily"))
        for scope, cap, name in checks:
            spent = self._daily_usd.get((scope, ymd), 0.0)
            if spent >= cap:
                raise BudgetExceeded(name)
            if spent >= 0.8 * cap and (scope, ymd) not in self._warned:
                self._warned.add((scope, ymd))
                logger.warning("daily LLM cost at %.0f%% of cap (%s): $%.2f / $%.2f",
                               100 * spent / cap, scope, spent, cap)

    def _record_cost(self, user_id: str, resp: LLMResponse) -> None:
        s = get_settings()
        usd = (
            resp.prompt_tokens / 1_000_000 * s.usd_per_1m_input_tokens
            + resp.completion_tokens / 1_000_000 * s.usd_per_1m_output_tokens
        )
        ymd = self._today()
        scopes = ["global"] + ([f"user:{user_id}"] if user_id else [])
        for scope in scopes:
            self._daily_usd[(scope, ymd)] = self._daily_usd.get((scope, ymd), 0.0) + usd

    # ----------------------------------------------------------- breaker
    def _breaker(self, key: tuple) -> dict:
        return self._breakers.setdefault(key, {"fails": 0, "opened_at": 0.0})

    def _breaker_allow(self, state: dict) -> bool:
        if state["fails"] < 5:
            return True
        if time.monotonic() - state["opened_at"] >= 30.0:
            state["fails"] = 4  # half-open: a single probe decides
            return True
        return False

    # ------------------------------------------------------------- retry
    def _retry_budget_allow(self) -> bool:
        """Token bucket: retries capped at ~10 per rolling minute."""
        now = time.monotonic()
        while self._retry_times and now - self._retry_times[0] > 60:
            self._retry_times.popleft()
        if len(self._retry_times) >= 10:
            return False
        self._retry_times.append(now)
        return True

    def _sleep_for(self, exc: BaseException, attempt: int) -> float:
        after = _retry_after_s(exc)
        if after is not None:
            return after  # honour the header exactly (08-D6)
        return random.uniform(0.0, min(_BACKOFF_CAP_S, _BASE_BACKOFF_S * 2 ** attempt))

    # ------------------------------------------------------------ main
    async def chat(
        self,
        messages: list[dict],
        *,
        role: str = "supervisor",
        tools: list | None = None,
        temperature: float = 0.4,
        max_tokens: int = 2000,
        user_id: str = "",
    ) -> LLMResponse:
        spec = _ROLES.get(role, _ROLES["supervisor"])
        self._check_daily(user_id)

        key = self._breaker_key(role)
        state = self._breaker(key)
        if not self._breaker_allow(state):
            raise CircuitOpen(key)

        model = self.model_for(role)
        last_exc: BaseException | None = None
        for attempt in range(spec["attempts"]):
            try:
                resp = await asyncio.wait_for(
                    self._client.chat(
                        messages, tools=tools, temperature=temperature,
                        max_tokens=max_tokens, model=model,
                    ),
                    timeout=spec["timeout_s"],
                )
                state["fails"] = 0
                self._record_cost(user_id, resp)
                return resp
            except CircuitOpen:
                raise
            except Exception as exc:  # noqa: BLE001
                state["fails"] += 1
                if state["fails"] >= 5:
                    state["opened_at"] = time.monotonic()
                    logger.warning("circuit open for %s after %d consecutive failures",
                                   key, state["fails"])
                    raise CircuitOpen(key) from exc
                last_exc = exc
                if not _is_retryable(exc) or attempt == spec["attempts"] - 1:
                    break
                if not self._retry_budget_allow():
                    break
                delay = self._sleep_for(exc, attempt)
                logger.warning("LLM %s call failed (%s), retry %d in %.1fs",
                               role, type(exc).__name__, attempt + 1, delay)
                await asyncio.sleep(delay)

        raise last_exc if last_exc is not None else CircuitOpen(key)


_gateway: LLMGateway | None = None


def get_gateway() -> LLMGateway:
    global _gateway
    if _gateway is None:
        _gateway = LLMGateway()
    return _gateway
