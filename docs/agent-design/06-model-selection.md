# 06 — Model Selection

> Inputs: step list (02). Tripwires: `cost_ceiling` derived (+ **new** daily cap, veto-flagged) · `traffic` beta · `self_hosted_required` ✖ · `regulated` ✖
>
> **Stack property (custom):** the model identifier must be configuration resolved per step,
> never a constant at the call site. Today one model is read once at client init
> (llm/client.py:39) and used for everything.

## D1 — Tier per step (every step in the graph)

| Step (02 graph) | Tier | Config key | Params |
|---|---|---|---|
| `input_guard.classify` | **small** | `GUARDRAIL_MODEL` (fallback: `OPENAI_MODEL`) | temp 0, max_tokens 100 (both exist, guardrails.py:51-52) |
| `supervisor` loop (prose + tool args) | **mid** (tool-use capable; must handle 24 schemas + Vietnamese) | `OPENAI_MODEL` (exists) | temp 0.4, max_tokens 2000 (exist) |
| `history.summarize` (03-D5, async) | **small** | `SUMMARY_MODEL` (fallback: `GUARDRAIL_MODEL`) | temp 0, max_tokens 300 |

No frontier step is required by any observed task; no cascade is built — see D2/D3.

Implementation: `LLMClient.chat(role=...)` resolves `{model, temperature, max_tokens}` from a
role table in config — model id never appears at a call site (M3).

## D2/D3/D4/D5 — Cascade: **not adopted** (recorded deviation)

Cheap-first routing is the default because a loop calls the expensive tier many times — but a
routing signal that cannot be measured against downstream task success (D3's own requirement)
must not be deployed. At beta scale there is no eval set to validate a signal, so building a
cascade now would be exactly the "confidently wrong cheap model never escalates" failure. The
tier *table* delivers the cost win that matters (classifier + summarizer off the main model —
the classifier runs on **every message**); dynamic routing waits for evals (INDEX). Routing
accuracy metric M4: N/A until a router exists.

## D6 — Generation parameters (M6)

Set deliberately on every call path: classifier 0/100, supervisor 0.4/2000, summarizer 0/300 —
no unset `max_tokens` anywhere (grep: the only two call sites today already set both — keep the
invariant with a client-side default that *asserts* rather than assumes).

## D7 — Structured output

Classifier currently prompts for JSON (the 8–15 % failure band). Switch to the provider's
constrained path (`response_format={"type":"json_object"}`, feature-detected — endpoints vary)
with graceful fallback to today's prompt+parse. Constrained decoding fixes *shape*; semantic
validation stays in 01-D6.

## D8 — Prompt caching (M7)

Automatic prefix caching on OpenAI-compatible providers: the design requirement lands in 07 —
**byte-stable system prefix** (rules, negative surface, tool contracts) with everything
per-turn (today's date, session context, history) *after* it. Today `{today}` is interpolated
into the system string (supervisor.py:569, 74), destabilising the prefix every day and every
turn-assembly. Cache-read/write token counts recorded separately when the provider returns them
(08); hit-rate checked after enablement, not assumed.

## D9 — Batching: N/A (recorded)

No latency-tolerant LLM workload exists — the only offline pipeline (places dataset) doesn't
use the LLM.

## D10 — Output discipline

Prompt rule: detailed info goes into cards, messages stay warm and short (rule 8 exists,
supervisor.py:73) — this is a cost control as much as style. max_tokens 2000 caps the tail;
output tokens cost 5–6× input, so the summarizer/classifier caps above matter.

## D11 — Fallback chain (named per step; product decision recorded `inferred`, veto-flagged)

| Step | Chain |
|---|---|
| supervisor | primary (`OPENAI_MODEL`) → optional alternate (`OPENAI_MODEL_FALLBACK`, **unset by default**) → **degraded static event**: "planning assistant is temporarily unavailable — the Map planner still works; your trips are safe." Never a stack trace (the current `agent_error` path) |
| classifier | primary small → **blocklist-only mode** (04-D5 kill switch is the fallback) |
| summarizer | primary small → **skip summarization** (history falls back to token-based verbatim trim, 03-D5) |

Single-provider caveat recorded: a same-provider fallback does not survive a provider outage —
that is why the terminal state is the degraded message, not the alternate model.

## D12/D15 — Eval parity + migration protocol (M5 ◐, M9 ◐ — deferred enforcement documented)

Core scope defers the eval suite (INDEX). Until then: **`OPENAI_MODEL_FALLBACK` stays unset** —
a fallback that has never been evaluated is an untested incident path. Migration protocol
(written now, enforced when evals land): model swap = regression run, not a config edit —
static red-team set (04-D15) + loop tests (02) + cache-prefix check + prompt diff review;
canary via env toggle on one instance first.

## D13 — Self-hosting: N/A. D14 — Pinning (M1)

`OPENAI_MODEL` is explicit per-deployment config; `.env.example` gains the rule in a comment:
*pin exact model ids, never `:latest`/floating aliases* (OpenRouter-style aliases rot silently).
Served model recorded per step in `StepRecord.model` (02-D1) — the M2 field, queryable.

## D16 — Fine-tuning: **No.**

No measured gap that prompting/retrieval/tools failed to close; no labelled corpus; no volume.
Revisit criteria written (all four must hold).

## Readiness summary

M1 ✔ config+comment · M2 ✔ StepRecord.model · M3 ✔ role table · M4 N/A (no router) ·
M5 ◐ chain default-unset until evals (documented blocker-tradeoff) · M6 ✔ · M7 ◐ metric in 08
· M8 N/A · M9 ◐ protocol written · M10 ◐ StepRecord tokens × price table (08) · M11 N/A.

## Build handoff

| Must exist in code | Proven by |
|---|---|
| Role→{model, temp, max_tokens} config table; `chat(role=…)` resolution | M3, D1 |
| `GUARDRAIL_MODEL` / `SUMMARY_MODEL` / `OPENAI_MODEL_FALLBACK` / `AGENT_DAILY_USD_CAP` settings | D1, D11 |
| `response_format` feature-detected on classifier path | D7 |
| Cache-stable system prefix (with 07); cached-token counts recorded when present | D8, M7 |
| Degraded static event path (no stack traces to users) | D11 |
| `.env.example` pinning comment | M1 |
