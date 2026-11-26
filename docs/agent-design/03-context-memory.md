# 03 — Context & Memory

> Inputs: shape `agent`, budget caps (00-D3). Tripwires: `multi_turn` ✔ · `cross_session_memory` — **partially, via saved sessions** (inferred: everything durable is either the verbatim session transcript or app data reached through tools) · `pii`/`regulated` ✖ · `multi_tenant` ✖

**Headline decision: no LLM-managed memory store.** Continuity comes from (a) verbatim session
transcripts and (b) the app's own data (trips, plans, expenses) queried through tools. An
extraction-based memory layer would add a store to secure, migrate, TTL-manage and delete from
— for facts the tool layer already answers authoritatively ("how much have I spent?" must come
from `get_spending_summary`, not from a memory row).

## D1 — Context layers and order (fixed, one assembly function)

```txt
1. system instructions        (07: structured, cache-stable blocks)
2. tool definitions           (01: 24 schemas, ≤2 500 tok)
3. conversation history       (D5: running summary + verbatim recent turns)
4. current input              (user message + re-injected pending context, e.g. paused approval)
```

No retrieved-documents layer exists — catalog/OSM lookups are tools, not injection. Assembly is
**one function** (`build_messages(state) -> (messages, manifest)`), never scattered
concatenation; it enforces D2 and returns a manifest of what went in and what was dropped (C1,
D17).

## D2/D3 — Budget, in code (C1, C11)

Config: `AGENT_MODEL_CONTEXT_WINDOW` (default 128 000 — providers vary) and percentages
(defaults, all config):

| Layer | Budget | ≈ tokens @128k |
|---|---|---|
| system + tools (fixed) | reserved first | ~3 500 |
| history (summary + recent turns) | ≤ 12 % | ~15 400 |
| within-turn tool traffic | ≤ 10 % | ~12 800 |
| current input | ≤ 4 % | ~5 100 |

Combined "memory" is only the history layer — far under the 20 % degradation ceiling. Over
budget → the assembly function drops from the *oldest* summary segment first and **logs the
manifest of what it dropped**; never silently truncates the last layer.

## D4 — Position

Current input and the system blocks sit at the ends; the running summary sits at the head of
history; nothing load-bearing is buried mid-transcript. Within-turn: the *latest* tool result
stays verbatim; older ones skeletonize (D6) — recency-first, matching how the model uses the
loop.

## D5 — History strategy (replaces the count-based trim)

Today: 60-message sliding window, count-based (memory.py:12-28) — one turn with three 6 kB tool
results can outweigh twenty short turns. Design: **system + running summary + last K verbatim
turns (K from token budget, not a count)**. The summary is a compact digest of everything older:
destinations chosen, trip/plan ids in play, constraints ("budget 5M VND", "no early starts"),
open threads (pending approval). Summary generation uses the cheap classifier-tier model (06),
**asynchronously after the turn completes** (D10) — never in the user's latency path.

## D6 — Compaction trigger: token threshold

Within a turn, when transcript tokens exceed **12 000** (tight tool-loop band, 5 k–20 k):
older tool results skeletonize to their `summary` field (01-D7) — `data` payloads drop,
`"showing N of M"` markers preserved. This formalizes today's *implicit* behavior (tool traffic
is already dropped between turns, supervisor.py:566/580) and fixes the *unbounded within-turn
growth* the 60-message cap never touched.

## D7 — Preserve-list (C5 — test required)

Compaction and summarization must preserve: **decisions** (trip created/renamed/deleted + ids;
plan approved/rejected), **constraints** (budget, dates, party size, accessibility, language
choice per rule 7), **identifiers in play** (trip_id, plan stop names + coords), **open
threads** (unanswered ask_user, pending T3 approval). Test: state a constraint → force
compaction → assert it survives in the summary.

## D8/D9/D11 — Memory types: none beyond working + verbatim sessions

Explicitly recorded: no episodic/semantic/procedural store. The de-facto write allow-list is
"the session transcript, verbatim" — which is also D11's safer default (verbatim excerpts
outperform extracted artifacts; an extraction error is unrecoverable). Revisit only if a real
product need appears (e.g. cross-trip preference learning) — via an INDEX revision, not ad hoc.

## D12 — Retention (C6)

`CHAT_SESSION_TTL_DAYS` default **90**; cleanup sweep at server start + CLI startup (expired
sessions deleted physically). Trip/expense/plan data is user-owned app data — **no TTL**.
(Assumption recorded in INDEX for veto: users expect ~3 months of chat history, not forever,
not 7 days.)

## D13 — Conflict resolution

N/A — no extracted-fact store. Authoritative values always come from tools, so "stale memory
presented as current" cannot occur by construction.

## D14 — Deletion

Session delete = physical row delete (store + its only derived copy *is* the row — no separate
summaries/cache today; if the D5 summary becomes a persisted column, it deletes with the row).
CLI `/sessions` gains a delete; server gains `DELETE /api/chat/sessions/{id}`. Erasure-test
pattern from C3 applied anyway (cheap insurance): synthetic string → delete → absent everywhere.

## D15 — Isolation (C2)

Sessions are user-keyed in SQLite today (user-scoped repo); add the missing negative test:
user B reading user A's session id → empty, not someone else's history. Cache key rule
(geocode cache, geocode.py:12) is content-keyed, not user-keyed — safe by inspection, noted.

## D16 — Session boundary

Explicit boundary only (UI "new chat" / CLI `--new`): a new session starts with empty working
context; durable memory = prior sessions (listable/resumable) + app data. No idle-timeout
auto-boundary at beta scale.

## D17 — Memory in the trace (C8)

The assembly manifest (D1) logs per LLM call: layer token counts, history message id-range,
summary id/version, what was dropped. Content itself is not logged (08 redaction rules apply).

## Failure modes covered

| Failure | Answer |
|---|---|
| Silent truncation in long chats | C1: budget + drop-log in assembly |
| Compaction drops a constraint | D7 preserve-list + test |
| Stale personal facts | impossible by construction (D13) |
| Session poisoning | C7: blocked input never enters history (guard runs pre-add today, supervisor.py:558-564 — **ordering test to add**); output guard sanitizes before `memory.add` (supervisor.py:579-580) |
| Unbounded store growth | D12 TTL sweep + per-user session count metric (08) |
| Cross-user leak | D15 negative test |

## Readiness summary

C1 ✅ · C2 ✅ + test · C3 ✅ (lightweight variant, not regulated) · C4 ✅ · C5 ✅ + test ·
C6 ✅ + sweep · C7 ✅ + ordering test · C8 ✅ via manifest · C9 ✅ (minimal counter, 08) ·
C10 N/A recorded · C11 ✅ config.

## Build handoff

| Must exist in code | Proven by |
|---|---|
| `build_messages()` assembly fn with budget + manifest | C1, D1, D17 |
| Token-based history strategy + async running summary (cheap model) | D5, D10 |
| Within-turn compaction at 12 k with preserve-list + test | D6, D7, C5 |
| `CHAT_SESSION_TTL_DAYS` sweep at startup | C6 |
| Session delete endpoint + isolation test | D14, C2 |
