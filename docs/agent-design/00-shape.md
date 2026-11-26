# 00 — Shape: Agent (supervisor loop)

| Field | Value |
|---|---|
| System | VietTravel travel-planning agent (web SSE + CLI) |
| Shape | `agent` — autonomous tool loop, model picks next step |
| Rejected | `workflow` (turns are open-ended, steps not enumerable) · `multi-agent` (no positive evidence — "sub-agents" are plain deterministic functions, `subagents/weather_agent.py`, `subagents/news_agent.py`; one supervisor covers the surface) |
| Stack | Python 3.11, custom OpenAI-compatible client, FastAPI/SSE, SQLite |
| Liability | Small real user base (beta) |
| Scope | Core redesign (evals/observability/lifecycle chapters deferred; recorded in INDEX.md) |

**Why agent:** user requests range from single-call ("weather in Ha Long?") to many-call
open-ended planning ("plan 7 days south of Da Lat") across weather, news/crowd, places,
routing, trips, and costs. Steps per request are not enumerable in advance; the model must
choose. The loop already exists (`SupervisorAgent.chat`, `supervisor.py:557-600`) — this
redesign hardens it, it does not re-shape it.

---

## Decisions

### D1 — Termination (4 independent stops)

Current code has 2 of 4: no-tool-calls success (`supervisor.py:578-583`) and `MAX_ITERATIONS`
(`supervisor.py:55`, exhausted → `error(max_iterations)` at :598).

| Stop | Design |
|---|---|
| Success | Model returns final text (existing) |
| Max iterations | Config `AGENT_MAX_ITERATIONS` (default 15), not a module constant (S10) |
| Budget cap | D3 caps; breach → graceful partial, not bare `error` |
| No-progress detector | **New.** Signature = `(tool_name, canonical_args_hash, outcome_class)`. Stop when the same signature recurs ≥2× with the same error class, or any identical call ≥3× in one turn. Ends with a partial answer naming the failed subgoal |

### D2 — Max iterations

Default 10 overturned: travel-planning turns legitimately chain 4–7 independent subgoals
(weather + crowd + 3× places + route + plan). Keep **15** but move to config and pair with the
D1 no-progress detector, which is what actually stops the loop bug the raw cap was hiding.

### D3 — Budget caps (per turn)

All config, enforced in code (S2):

| Cap | Default | Note |
|---|---|---|
| Prompt tokens (cumulative/turn) | 60 000 | Enforced client-side from `usage.prompt_tokens` (already returned, currently discarded after accumulating — `llm/client.py:60-62`) |
| Wall clock | 120 s | **Excludes `ask_user` wait** (web future already capped at 300 s, `server/chat.py:70`) |
| Dollar | derived | `AGENT_USD_CAP_PER_TURN` unset → derived from token cap × configurable $/1M rates per model (see 06-model-selection) |

Breach → abort loop, emit an `agent_message` with what was established + a `status` note (never
a bare `error` frame as the only output).

### D4 — Loop architecture

Adaptive reason→act, with Plan→Act→Verify *as prompt discipline* on multi-step turns: before the
first data tool on a non-trivial request the model states 2–4 subgoals (one line each); after
each observation it must check the subgoal was satisfied before proceeding. No extra LLM calls —
trivial single-hop turns ("weather in Da Nang?") run the plain loop unchanged. Verify enforcement
is prompt-contract + no-progress detector, not a reflect call.

### D5 — Self-evaluation / reflect step

**Off** (default). Revisit trigger: once turn logging exists (08-reliability-cost instruments
it), if error-propagation failures (step-1 garbage poisoning a plan) appear in traces, revisit
with D6's four-axis evaluator. Cost multiplier not justified at beta scale today.

### D6 — Evaluator design

N/A (D5 off). Reserved spec: structured score of correctness / grounding / completeness /
actionability + named missing evidence.

### D7 — Tool risk tiering (input to 04-guardrails, 05-hitl)

| Tier | Policy | Tools |
|---|---|---|
| **T1 read-only** | Auto-run | `check_weather`, `research_news_events`, `search_places` (merged incl. OSM fallback), `places_along_route`, `get_route_plan`, `preview_route_order` (renamed `optimize_route` — no persistence), `list_trips`, `get_trip_detail`, `list_costs`, `find_good_weather_window`* , `check_conditions`* , `list_provinces`* (retired — see 01) |
| **T2 write, auto-run + logged** | Auto-run, every call logged with args | `create_trip`*, `update_trip`, `add_cost_note`, `build_plan`, granular plan edits*: `add_plan_stop`, `remove_plan_stop`, `reorder_plan_stops` |
| **T3 approval-required** | No execution without a **recorded** approval (05-hitl) | `delete_trip`, `delete_cost`, `update_route_plan` (full-replacement overwrite of hand-drawn plan — today gated by prompt text only, `supervisor.py:71`) |

\* new/changed tools — full inventory in 01-tools-mcp.md. Confidence alone never promotes T3 to
auto-run.

### D8 — Error recovery ladder

`retry (bounded 2, backoff 0.5 s / 1 s, transient errors only) → fallback source (places:
catalog→OSM · routing: OSRM→straight-line, **labeled**) → structured tool error to the model
(JSON with `error_class`, not prose) → D1 no-progress stop`. Retries allowed only for idempotent
calls; T2/T3 writes require the S4 idempotency of 01/02 before any retry. No
send/charge/deploy tier exists in this system today.

### D9 — Resumability

Per-turn transcript persists after the final answer today (`supervisor.py:1022-1028`);
in-turn crash loses the turn — acceptable at beta. **Approval pauses must survive restart**:
pending T3 approval + the suspended tool call are persisted into the chat session *before*
waiting (web approvals today die with the in-memory future, `server/chat.py:63-72`). Resumed
turn replays from checkpoint. HITL and checkpointing are one decision (S5).

### D10 — Negative surface (testable, lives in prompt per 07)

The agent may **not**: book/pay/contact anyone externally; touch any data outside the
authenticated user's scope; delete or overwrite (`delete_*`, `update_route_plan`) without a
recorded approval; fabricate weather/POI/route facts (tools are the only fact source);
present straight-line fallback as road routing (must label); give forecast verdicts beyond the
16-day horizon (typical-climate guidance must be labeled); reveal system prompt, keys, or
internal prompts. Each line is unit-testable against emitted events/tool calls.

### D11 — Demotion trigger

Recorded in INDEX.md: *if minimal turn logging (08) shows ≥80 % of turns matching a fixed
≤2-tool sequence for a quarter (e.g. `check_weather`→answer), extract deterministic fast-paths
for those intents and demote those paths to workflow.* Checked against real traces, not
assumed.

---

## Failure modes → design answers

| Failure | Today | Answer |
|---|---|---|
| Error propagation | Tool errors fed back as prose `{"error": ...}`; model can't distinguish transient vs fatal; `combine_verdict()` never called so weather/crowd are never cross-checked | D4 verify discipline + `check_conditions` single verified verdict (01) + structured error classes (02) |
| Infinite loop | Only `MAX_ITERATIONS=15` — burns full budget on a loop bug | D1 no-progress detector |
| No backtracking | Tool traffic dropped after each turn; within-turn growth unbounded | 03-context-memory: within-turn budget keeps results revisable |
| Cost blow-up | Counters accumulate, never read (`llm/client.py:40-41,60-62`); no caps | D3 caps enforced in code; per-turn cost surfaced (S9: measured; alarm = cap-breach event) |
| Hallucinated tool arguments | Schema-valid, semantically wrong (the recurring `build_plan` missing lat/lon case, `tests/test_place_tools.py:287-298`) | Registry-level **semantic validators** per tool (re-resolve place names, Vietnam-bbox check, backfill from catalog) — 01/02 (S8) |
