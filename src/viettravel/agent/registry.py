"""Tool registry machinery: one spec per tool, structured errors, output caps.

The specs themselves (schemas, tiers, handlers) are declared in
`agent/supervisor.py` where the handler methods live; this module owns the
mechanics they plug into:

- `ToolError` / `tool_error_payload` — the error contract every failure is
  serialized into (no bare status codes or stack traces reach the model).
- `execute_tool` — dispatch with a per-tool timeout (from the spec's own
  latency, 01-D11), for both sync and async handlers.
- `cap_tool_result` — structure-aware output capping with visible truncation
  markers; never cuts mid-JSON.
- Tier enforcement (approval gates) lands in Phase 3; validators in Phase 2.
"""

from __future__ import annotations

import asyncio
import inspect
import json
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Protocol

import httpx

# Risk tiers (00-shape D7). Recorded on every spec; enforcement (approval
# gates) arrives with the Phase 3 loop work.
T1_READ = "t1_readonly"
T2_WRITE = "t2_write"
T3_APPROVAL = "t3_approval"
CONTROL = "control"

Handler = Callable[..., "dict[str, Any] | Awaitable[dict[str, Any]]"]


class ToolError(Exception):
    """A tool failure with a cause a person (and the model) can act on."""

    def __init__(
        self,
        error_class: str,
        message: str,
        hint: str = "",
        retryable: bool = False,
    ) -> None:
        super().__init__(message)
        self.error_class = error_class
        self.message = message
        self.hint = hint
        self.retryable = retryable

    def to_payload(self) -> dict[str, Any]:
        return {
            "error": self.message,
            "error_class": self.error_class,
            "hint": self.hint,
            "retryable": self.retryable,
        }


@dataclass
class ToolSpec:
    """One tool: schema + risk tier + handler + its own timeout."""

    name: str
    tier: str
    description: str
    parameters: dict[str, Any]
    handler: Handler
    timeout_s: float | None = None  # None = may wait on a human (ask_user)
    validators: list[str] = field(default_factory=list)  # Phase 2

    @property
    def schema(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


class IdempotencyStore(Protocol):
    """Remembers completed (tool, key) pairs so a retried write is one effect."""

    async def get(self, tool: str, key: str) -> dict[str, Any] | None: ...

    async def put(self, tool: str, key: str, result: dict[str, Any]) -> None: ...


class MemoryIdempotencyStore:
    """In-process dedupe, used by the CLI and tests (web uses the SQLite repo)."""

    def __init__(self) -> None:
        self._seen: dict[tuple[str, str], dict[str, Any]] = {}

    async def get(self, tool: str, key: str) -> dict[str, Any] | None:
        return self._seen.get((tool, key))

    async def put(self, tool: str, key: str, result: dict[str, Any]) -> None:
        self._seen.setdefault((tool, key), result)


async def execute_tool(spec: ToolSpec, agent: Any, args: dict[str, Any]) -> dict[str, Any]:
    """Run a spec's handler, enforcing its timeout. Raises on failure.

    Write/approval tools honour `idempotency_key` when the agent carries a
    dedupe store: a repeated call with the same key returns the recorded
    result instead of re-executing (T1: callable twice, one effect).
    """
    key: str | None = None
    if spec.tier in (T2_WRITE, T3_APPROVAL):
        key = args.pop("idempotency_key", None)
        dedupe: IdempotencyStore | None = getattr(agent, "dedupe", None)
        if key and dedupe is not None:
            cached = await dedupe.get(spec.name, str(key))
            if cached is not None:
                return {**cached, "deduplicated": True}

    result = spec.handler(agent, args)
    if inspect.isawaitable(result):
        if spec.timeout_s is not None:
            result = await asyncio.wait_for(result, timeout=spec.timeout_s)
        else:
            result = await result

    if key:
        dedupe = getattr(agent, "dedupe", None)
        if dedupe is not None:
            await dedupe.put(spec.name, str(key), result)
    return result


def tool_error_payload(exc: BaseException) -> dict[str, Any]:
    """Map any handler failure onto the shared error contract."""
    if isinstance(exc, ToolError):
        return exc.to_payload()
    if isinstance(exc, asyncio.TimeoutError):
        return ToolError(
            "upstream_timeout",
            "the data source did not respond in time",
            hint="Retry once; if it fails again, tell the user which lookup failed and offer an alternative.",
            retryable=True,
        ).to_payload()
    if isinstance(exc, httpx.HTTPError):
        return ToolError(
            "upstream_unavailable",
            f"external service unreachable: {type(exc).__name__}",
            hint="Fall back to another source (offline catalog, straight-line estimate) or tell the user.",
            retryable=True,
        ).to_payload()
    if isinstance(exc, KeyError):
        return ToolError(
            "validation",
            f"missing required argument: {exc.args[0] if exc.args else exc}",
            hint="Re-read the tool schema and include the required fields.",
            retryable=False,
        ).to_payload()
    if isinstance(exc, ValueError):
        return ToolError(
            "validation",
            str(exc),
            hint="Fix the arguments, look the value up first, or ask the user.",
            retryable=False,
        ).to_payload()
    if isinstance(exc, RuntimeError) and "no trip store" in str(exc).lower():
        return ToolError(
            "unavailable",
            str(exc),
            hint="Trip tools need an authenticated trip store; explain that trip management is unavailable.",
            retryable=True,
        ).to_payload()
    return ToolError("tool_error", f"{type(exc).__name__}: {exc}").to_payload()


# ------------------------------------------------------------------ output cap

_LIST_CAP = 20
_STR_CAP = 4000
_TRUNCATED = "…[truncated]"


def _cap(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _cap(v) for k, v in value.items()}
    if isinstance(value, list):
        items = [_cap(v) for v in value[:_LIST_CAP]]
        if len(value) > _LIST_CAP:
            items.append(f"...showing {_LIST_CAP} of {len(value)}")
        return items
    if isinstance(value, str) and len(value) > _STR_CAP:
        return value[:_STR_CAP] + _TRUNCATED
    return value


def cap_tool_result(result: Any, max_chars: int = 6000) -> str:
    """Serialize a tool result for the model, capping size without cutting
    mid-JSON: lists and long strings shrink first with visible markers, and a
    final size check degrades to a labelled preview rather than a raw slice."""
    text = json.dumps(_cap(result), ensure_ascii=False, default=str)
    if len(text) <= max_chars:
        return text
    preview = json.dumps(
        {"_truncated": True, "note": "result too large; ask a narrower query",
         "preview": text[:_STR_CAP] + _TRUNCATED},
        ensure_ascii=False,
    )
    return preview
