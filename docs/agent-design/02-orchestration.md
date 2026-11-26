# 02 — Orchestration

> Inputs: tool inventory + tiers (01), budget caps (00-shape D3), shape `agent`.
> Tripwires: `cost_ceiling` → derived, not none (60 k tok / ~$ derived / 120 s) · `side_effects` ✔ · `irreversible` ✔ (drives D12 pause design)

## D1 — State schema

One typed object, declared once (`agent/turn_state.py`), replacing the local-variable soup of
`chat()` (supervisor.py:557-600):

```python
@dataclass
class TurnState:
    session_id: str; user_id: str; turn_id: str          # identity
    subgoals: list[str]                                   # D4 plan discipline (prompt-driven)
    steps: list[StepRecord]                               # append-only: name, args, key,
                                                          #   outcome_class, summary, ms, tokens
    budget: BudgetUsed                                    # prompt_tok, completion_tok, usd_est, wall_ms
    pending_approval: PendingApproval | None              # T3 pause payload (D12)
    termination_reason: TerminationReason                 # data, not a log line (D6/O7)
```

No free-form dict accumulates keys anywhere in the loop.

## D2 — Merge rules

Sequential loop, one writer per field per step → no concurrent-write merges. The only fan-out
is *inside* `check_conditions` (weather ∥ news, `asyncio.gather`): its workers write disjoint
fields of the tool's own result and merge explicitly before returning. `steps` is append-only
by a single writer (the loop).

## D3 — Graph shape

```txt
[user msg] → input_guard ──refusal──→ emit refusal → persist → END
                 │ travel
                 ▼
            ┌────────────── loop (≤ AGENT_MAX_ITERATIONS) ◄──────────────┐
            │  llm_call ──no tool calls──→ output_sanitize → persist ──→ END (success)
            │     │ tool calls (n ≤ 4/turn)                                 │
            │     ▼                                                        │
            │  registry dispatch (validate → tier check → execute)          │
            │     ├─ T3 & unapproved ──→ PAUSE (persist approval request)   │
            │     ├─ ask_user ────────→ PAUSE (persist question) ───────────┘ on answer
            │     └─ else ──→ execute → emit events → checkpoint (D4) ──────┘
            └── any stop fires → emit partial + termination_reason → persist → END
```

Every node above maps to one registry/loop function; the drawing is the dispatch table (O9).

## D4 — Persistence (custom-stack property: *state is serialisable and written durably after each step; a resume must identify the last completed step*)

Today the transcript persists only after the final answer (supervisor.py:1022-1028); a crash
mid-turn loses everything. Design: after **every** step (llm_call and each tool dispatch) append
the `StepRecord` + new messages to the chat session row (SQLite, WAL already on,
sqlite_repo.py:114-116). Checkpoint write is small (≤ a few KB) and counted (O12 note).

## D5 — Resume semantics

Resume continues from the last completed step; `turn_id` + `tool_call_id` make every write key
(`hash(session_id, turn_id, tool_call_id)`, 01-D10) so replaying an interrupted step is
single-effect. LLM steps are read-only → free to re-run. Verified by the kill-mid-run test (O3).

## D6 — Termination: all four stops, each test-exercised (O1 — today **zero** tests touch `chat()`)

| Stop | Enforcement |
|---|---|
| Success | no tool calls → sanitize → persist (exists, supervisor.py:578-583) |
| Max iterations | `AGENT_MAX_ITERATIONS` config, default 15 (was module constant :55) |
| Budget cap | D8 — checked **before** each llm_call and tool dispatch; breach → graceful partial |
| No-progress | D9 — new |

## D7 — Max iterations = 15 (config)

Shape-D2 override recorded with reason: travel turns legitimately chain ≥7 independent subgoals
(rule 3 mandates weather+news before any plan; a 5-stop trip needs ~3 place lookups + route +
plan). Raised by task structure, not by "it needed more"; the no-progress detector is what makes
15 cheap to allow.

## D8 — Budget caps (O2 — enforced in code)

From 00-shape D3: **60 000 prompt-tokens cumulative/turn** (post-call actual from
`usage.prompt_tokens` — the accumulator exists and is discarded today, llm/client.py:60-62 —
plus a pre-call estimate to stop before the call when already near cap); **120 s wall clock
excluding pause-node waits**; **USD derived** from per-model rates (06). Breach → emit partial
`agent_message` + `status{termination_reason}` — never a bare `error` frame.

## D9 — No-progress detector

Signature `(tool_name, canonical_args_hash, outcome_class)` recorded per `StepRecord`. Stop when:
same signature with an error-class outcome recurs **2×**, or any identical signature recurs
**3×**. Ends with a partial answer naming the failed subgoal — replaces the only current
protection, burning all 15 iterations (supervisor.py:598).

## D10 — Retry placement: per step

Tool steps: ≤3 attempts, exponential backoff **with jitter** (0.5 s base), only for
`retryable=true` classes (`upstream_timeout`, `upstream_unavailable`) and only when the call is
idempotent or carries a key (01-D10). The **LLM call itself gains its first timeout + 2 retries**
(transient 429/5xx/network; today: no timeout, no retry, llm/client.py:59) — provider failures
currently surface as a raw `agent_error` frame.

## D11 — Partial failure → partial result is publishable

Streaming already delivers cards incrementally, so a partial turn is inherently useful:
complete what succeeded, and the final message must (a) name failed subgoals, (b) carry the
termination reason. Tool-truth rule: a missing upstream result is reported as missing, never
silent-filled (kills the "confident partial" failure mode; the OSRM straight-line case stays
**labeled**, route_planner.py:120-143).

## D12 — Pause and resume (O8)

`ask_user` (web) is an in-memory future today — a restart orphans it and the 300 s timeout
kills the turn (server/chat.py:63-72). Design: both pause nodes (`ask_user`, T3 approval)
**persist the suspended `TurnState` first**, then wait. Web: `POST /api/chat/answer` resolves
against the persisted state; expiry 300 s → turn ends as partial, and a later answer starts a
resume-turn that replays the persisted suspended call (idempotency key makes replay safe). CLI:
synchronous terminal input — no persistence needed; asymmetry documented, not hidden.

## D13/D14 — Reflection: off

Per shape D5 (cost multiplier unjustified at beta scale; revisit trigger recorded there).

## D15 — Event volume

Bounded by construction: ≤15 iterations × (1 LLM event + ≤4 tool events) ≈ **≤75 events/turn**,
far under any engine limit; geometry-heavy `map_card` payloads go to the client but never back
into the LLM transcript (already true, supervisor.py:966-968 — keep).

## D16 — Concurrency bound

The only fan-out is `check_conditions` (weather ∥ news): **bound = 2**, each task under its own
D11 timeout (01). RSS reads stay sequential per feed (Overpass courtesy rule preserved). No
unbounded gather anywhere.

## Readiness summary

| ID | Status |
|---|---|
| O1 four stops + tests | ✅ design; **4 tests to add** (success/max-iter/budget/no-progress) |
| O2 budget aborts in code | ✅ D8 |
| O3 durable per-step checkpoint + kill/resume test | ✅ design (D4/D5); test to add |
| O4 idempotent writes under retry | ✅ via 01-D10 keys |
| O5 merge rules declared | ✅ D2 (single-writer) |
| O6 bounded jittered per-step retry | ✅ D10 |
| O7 termination reason recorded/counted | ✅ `termination_reason` field + per-reason counter (08 wires the counter) |
| O8 pause survives restart | ✅ D12; restart-during-pause test to add |
| O9 graph matches code | ✅ D3 = registry + loop nodes |
| O10 caps/iterations are config | ✅ `AGENT_MAX_ITERATIONS`, budget settings |
| O11 fan-out bound | ✅ 2 |
| O12 checkpoint size | measured cheaply in 08 (low) |

## Build handoff

| Must exist in code | Proven by |
|---|---|
| `TurnState` + `StepRecord` + `TerminationReason` enum | O5, O7 |
| Per-step checkpoint append to `chat_sessions` | O3 |
| Four stop checks in the loop + reason in the partial message | O1 |
| `BudgetUsed` accumulator + pre/post-call cap checks | O2 |
| Retry helper (jittered, class-gated) around tool dispatch and `LLMClient.chat` | O6 |
| Persisted pause nodes (`pending_approval`, `ask_user`) with resume path | O8 |
| Loop tests: four terminations, kill-mid-run resume, restart-during-pause | O1, O3, O8 |
