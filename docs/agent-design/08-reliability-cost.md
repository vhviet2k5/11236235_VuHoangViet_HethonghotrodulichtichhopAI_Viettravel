# 08 — Reliability & Cost (runs last; carries Core-scope minimal observability)

> Inputs: model ladder (06), step list (02), tiers (01). Tripwires: `latency_budget` (guardrail ≤800 ms p95, 04-D5) · `cost_ceiling` derived + **daily caps (defaults, veto-flagged)** · `traffic` beta · `team_size` solo
>
> **Stack properties (custom):** every outbound call passes through one wrapper owning timeout,
> retry policy, breaker, and budget check. The provider-outage fact: incidents are normal
> operation; and SDK defaults are hostile — `AsyncOpenAI`'s implicit default is ~600 s with
> automatic retries, and **today no call sets a timeout at all** (llm/client.py:59).

## D1 — Explicit timeouts on every call (L1 — blocker; today: zero explicit)

| Call | Timeout | Basis |
|---|---|---|
| supervisor LLM (non-streaming) | 60 s | max_tokens 2000 turns complete ≪; blocks 600 s SDK default |
| classifier LLM | 10 s | small model, 100 tokens out; also the 800 ms-budget check logs against this |
| summarizer LLM (background) | 20 s | async; latency not user-facing |
| tool HTTP calls | already explicit (01-D11 table) | kept; timeout → `ToolError`, never raise |

## D2 — First-token timeout: N/A (recorded)

No streaming LLM calls today (SSE streams *events*, not tokens). When token streaming lands:
separate first-token timeout (~10 s) before the total timeout applies.

## D3/D6 — Retryable allowlist + Retry-After (L2 — blocker)

Retry **only** 429/500/502/503/504/529. 400/401/403/404/422 are bugs — fail fast into the
`ToolError`/degraded path (retrying them hides the bug and burns quota). `Retry-After` header
honoured exactly when present, priority: header → reset window → backoff. SDK auto-retries
disabled (`max_retries=0`) — the wrapper owns the whole policy.

## D4/D5 — Backoff and counts (L3 — blocker)

Exponential with **full jitter**, base 500 ms, cap 60 s. Counts by context:

| Path | Attempts | Total budget |
|---|---|---|
| user-facing sync (supervisor, classifier) | 3 | ≤30 s |
| background (summarizer) | 5 | ≤60 s backoff ceiling |

Per-tool HTTP retries (01-D8: 2 attempts) ride the same helper. Retried writes carry the
01-D10 idempotency key — a retried create is one create.

## D7/D8 — Retry budget; hedges off (L8)

Retry volume capped by a token bucket at ~10 % of calls per rolling minute (mechanism
committed; the fraction is retuned with real traffic). **Hedged requests: off** — no streaming
hedger, non-LLM calls have fallbacks instead.

## D9/D10 — Circuit breaker per (provider, model) (L5)

Two breakers (supervisor tier, small tier — the provider is `base_url` host + model id, so a
fallback model gets its own). Trip: 5 consecutive failures **or** ≥50 % error rate in a 10 s
window → open 30 s → half-open with **one probe**; ramp deviation recorded for beta: single
instance, so the 10 %→25 % ramp is approximated by probe-then-close with a warn log — revisit
with >1 instance. The breaker wraps the provider client, so every call path inherits it.

## D11/D12 — Fallback ladder + degraded mode (L6)

Per step, configuration-ordered (06-D11), every ladder ends in something a user can read:

| Step | Ladder |
|---|---|
| supervisor | primary → `OPENAI_MODEL_FALLBACK` (unset by default, 06-D12) → **degraded**: typed `agent_message` + `status{degraded:true}`: "I can't reach the planning model right now — the Map planner still works; your trips and plans are safe." Never a stack trace (today's `agent_error` frame leaks exception text) |
| classifier | primary → blocklist-only mode (04-D5) |
| summarizer | primary → skip (03-D5 token trim remains) |

Degraded mode says *what is degraded* — never a bare silent partial. Eval parity for ladder
members: deferred with evals; the fallback stays unset until then (06-D12).

## D14 — Load-shed order (decided before the incident, L12)

1. Summarizer (background, shed freely — token-trim fallback exists)
2. Classifier LLM → blocklist-only
3. Supervisor: **never shed** at beta (it is the product; shedding = the degraded message)

## D15/D16/D17 — Cost caps, progressive, alarmed (L4 blocker, L11, L13)

Enforcement in the client wrapper **before** the provider call (pre-call estimate from
chars÷4 + last-turn actuals; post-call reconciliation):

| Cap | Default | Breach behaviour |
|---|---|---|
| per-turn tokens | 60 000 (02-D8) | abort turn → labelled partial |
| per-turn USD | derived from token cap × price table | same |
| per-user-day USD | **2.00** | 80 %: warn log + status hint; 100 %: new turns get the degraded message (in-flight turn finishes) — progressive, not a cliff |
| global-day USD | **5.00** | same, operator log alarm; beta-sized defaults, veto-flagged in INDEX |

Alarms (log-level at beta — no alerting infra): daily at 50/80/100 % of both daily caps +
**per-turn outlier** (>5× rolling median turn cost → warn; this is what catches the loop bug
whose CPU graph stays flat).

## D18 — Telemetry degrades, never fails the request (L9)

Every counter/log/manifest write is wrapped: failure → drop the observation, serve the request.
Kill-test each (counter raise, log raise → turn completes).

## Minimal observability committed here (Core scope; the cut `pad-observability` chapter's must-haves)

One structured JSON log line per turn + in-process per-day counters:

- **turn line**: ts, session_id, turn_id, model served, prompt/completion/cached tokens, usd_est,
  wall_ms, termination_reason, guardrail firings (reason codes), tool calls (name/count),
  prompt_version, prefix_hash, dropped-manifest counts (03-D17, 07-P7)
- **counters**: guardrail firings by reason (04-D14, zero-fire warning), terminations by reason
  (02-O7), approvals by decision (05-H8), refusals (04-G11), session sizes per user (03-C9),
  turn cost distribution (median for the outlier alarm)

This satisfies M2/M7(if exposed)/M10, O7, G7, G11, H8, S6(min), S9(min). OTel spans, sampling,
dashboards: deferred (INDEX).

## Readiness summary

L1 ✔ · L2 ✔ · L3 ✔ · L4 ✔ pre-call middleware + force-over-cap test · L5 ✔ config ·
L6 ✔ ladder config ends readable · L7 ◐ deferred (fallback unset) · L8 ◐ mechanism + simple
bucket · L9 ✔ kill tests · L10 N/A recorded · L11 ✔ log alarms · L12 ✔ order written ·
L13 ✔ progressive · L14 ✔ breaker trip test.

## Build handoff

| Must exist in code | Proven by |
|---|---|
| `LLMGateway` wrapper: timeout, retry allowlist + jitter, Retry-After, breakers, budget check — wraps `LLMClient` | L1–L5, L8 |
| Degraded static event path (typed, labelled, no stack traces) | D11/D12 |
| Cost-cap middleware pre-call + reconciliation + daily counters | L4, L11, L13 |
| Token-bucket retry budget | L8 |
| Structured turn log + counters module (telemetry kill-safe) | D18, minimal observability |
| Shed-order doc in config comments | L12 |
