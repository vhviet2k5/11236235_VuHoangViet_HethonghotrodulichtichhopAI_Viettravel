# Implementation Plan — VietTravel Agent Redesign

> Source: `INDEX.md` + chapters `00`–`08`. Each phase ends green: `pytest -q` passes, and
> `cd web && npm run build` for phases touching the web contract.
> Ordering rule: behavior-neutral refactors first, new capability second, enforcement third —
> every phase ships a working agent.

## Phase 1 — Tool registry & consolidation (behavior-neutral refactor) ✅

**Chapters:** 01 (mechanics), 02-D1 (StepRecord types).
**Code:** `src/viettravel/agent/registry.py` (new), `supervisor.py` (shrinks hard).

- [x] `ToolSpec` + `ToolRegistry` replacing `TOOL_SCHEMAS` + the `_execute_tool` if-chain (tiers recorded; validators land in Phase 2, gates in Phase 3)
- [x] `ToolError{error_class, message, hint, retryable}`; every error branch returns it (T2)
- [x] Merge `find_checkin_spots` into `search_places` (auto OSM fallback, `allow_live_fallback`)
- [x] Merge `list_costs` → `get_spending_summary(trip_id?)` (shared `_expense_totals` helper)
- [x] Absorb `list_provinces` into `ask_user(option_source=...)`
- [x] Rename `optimize_route` → `preview_route_order` (keep `route_card` event type)
- [x] Structure-aware output capper (`"showing N of M"`) replacing the raw `[:6000]` slice
- [x] Per-tool timeout table wired (01-D11); RSS digest gains its 20 s `wait_for`
- [x] Delete test-only `plan_route` + its tests
- [x] `MAX_ITERATIONS` → `AGENT_MAX_ITERATIONS` config
**Verify:** registry completeness, capper marker, error-contract tests. **Result: 94 passed.**

## Phase 2 — New tools + idempotent writes ✅

**Chapters:** 01 (D1 new tools, D6 validators, D10 idempotency).

- [x] `check_conditions` — weather ∥ news (`gather`, bound 2) → `combine_verdict()` → both cards + one verdict
- [x] `find_good_weather_window(location, start_date, days≤14)` — forecast-horizon scan, window ranking
- [x] `add_plan_stop` / `remove_plan_stop` / `reorder_plan_stops` — granular T2 edits via shared `_persist_plan` (membership vs order separation)
- [x] Validators: `_horizon_note` (date_horizon), `positive_vnd`, trip-existence → `not_found` (ownership is structural: per-user stores)
- [x] Idempotency: `idempotency_key` param + `IdempotencyStore` protocol (`MemoryIdempotencyStore` for CLI, `tool_idempotency` table for web) on `create_trip`, `add_cost_note`, `delete_trip`, `delete_cost`, `update_route_plan`
- [x] Cross-tenant negative tests: user B's trip_id → not found; dedupe store per-user (T5)
**Verify:** call-twice-same-key, validator, plan-edit, window-ranking tests. **Result: 109 passed.**

## Phase 3 — Loop hardening: termination, checkpoints, HITL gate ✅

**Chapters:** 02, 05, 00-D7 tiering.

- [x] `TurnState`/`StepRecord`/`TerminationReason` (02-D1); loop rewritten around it
- [x] Four stops: budget accumulator + pre-call checks (60k tok, 120 s excl. pauses, USD derived); no-progress signature detector (2×error / 3×identical)
- [x] Graceful partial on every stop: `agent_message` naming the stop + findings, then `status{reason}` — never a bare `error` frame (the `agent_error` path no longer leaks exception text either)
- [x] Per-step `StepRecord`s with usage; **pause protocol**: queued events flush to the transport *before* awaiting any user answer (fixes a latent web bug where `ask_user` events never reached the browser)
- [x] T3 approval gate in the loop's dispatch path: unapproved call → persist to `approval_log` → `approval_request{tool, args(literal), effect(rule-built), reversible:false}` → pause
- [x] Approval resolutions: approve / reject+feedback / free-text-redirect / expiry-cancel; denial breaker (3/tool/session); bilingual answer parsing
- [x] `approval_log` table + `MemoryApprovalLedger` (CLI) / `SQLiteRepository` (web) + `approval_log_days=180`
- [x] Web answers flow through the existing `/api/chat/answer` (question_id = approval_id); CLI prompts on the terminal
- [x] `approval_request`/`approval_result` events + `Status.reason`; web `types.ts` mirror + renderer; CLI Rich panels
- [x] `resume_pending(session_id)`: restart-survivable approvals via idempotent replay (`idempotency_key = approval:<id>`)
- [x] Auto `Status` on each tool start
**Tests:** `test_supervisor_loop.py` — 16 tests: success, max-iterations, token-budget, no-progress, tool-error contract, tool-start status, approval/reject/redirect/breaker/distinct-args/no-self-approval-tool, restart-resume, expiry outcome, pause-before-await ordering, wall-clock pause exclusion. **Result: 125 passed; web build green.**

## Phase 4 — Guardrails, context, reliability wrappers ✅

**Chapters:** 04, 03, 08, 06 (client side).

- [x] `LLMGateway` wrapping `LLMClient`: explicit per-role timeouts (60/10/20 s), retry allowlist (429/5xx/529 + connection errors) with full jitter + `Retry-After`, per-(provider,model) circuit breakers (5 consecutive failures → open 30 s → half-open probe), token-bucket retry budget (~10/min)
- [x] Role config: `GUARDRAIL_MODEL`, `SUMMARY_MODEL`, `OPENAI_MODEL_FALLBACK` (unset), `AGENT_USER_DAY_USD_CAP` (2), `AGENT_DAILY_USD_CAP` (5); role→{model,timeout,attempts} resolved per call
- [x] Cost enforcement **pre-call**: per-turn caps in `TurnState` + daily per-user/global caps in the gateway (warn at 80 %, `BudgetExceeded` at 100 % → degraded event, in-flight turn finishes)
- [x] Degraded static event path: `BudgetExceeded`/`CircuitOpen` → typed `agent_message` + `status{reason:"degraded"}`; generic `agent_error` no longer leaks exception text
- [x] Classifier: blocklist always-on (fail-closed) + LLM classifier fail-open with `classifier_unavailable` counter + `GUARDRAIL_LLM_CLASSIFIER` kill switch + parse-repair counter (constrained `response_format` deferred with provider feature-detection — recorded)
- [x] L2: `scan_news_items` blocklist scan + `news_untrusted` marking on news payloads; L3: `sanitize_event` at every emission point (all text-bearing events)
- [x] `negative_surface.py` (forbidden-tool patterns, destructive-tool tier assertions) + guardrail firing counters + `zero_firing_checks`
- [x] Static red-team suite (`test_red_team.py`): blocklist games, output-guard leak defence, delimiter-escape scan, JSON-flood capping, negative surface
- [x] Context: `compact_messages()` (within-turn 12k budget, oldest-tool-results-first skeletonize, manifest logged), token-based history trim in `ConversationMemory`, `CHAT_SESSION_TTL_DAYS=90` + `APPROVAL_LOG_DAYS` sweep at first request of the day, `DELETE /api/chat/sessions/{id}`, isolation tests
**Verify:** gateway tests (retry/allowlist/breaker/caps/roles/timeout), guardrail kill-switch + counter tests, compaction + trim + guard-ordering tests. **Result: 152 passed.**

## Phase 5 — Prompts, models polish, docs ✅

**Chapters:** 07, 06 remainder.

- [x] `agent/prompts/{supervisor,classifier,summarizer}.md` + `PROMPT_VERSION="2"`; loader with tier-1 budget warning (≤3.5k tok est); inline system-prompt strings removed (grep-guard test)
- [x] Supervisor prompt rewritten into 4 blocks (persona/directives/capabilities/output contract) in plain imperative style; behavior rules moved out of tool schemas (01-D4); `<context>` per-turn block carries `today`/`prompt_version`/`active_trip_id` — the system prefix is now byte-stable (P4/cache)
- [x] Summarizer prompt (preserve-list-driven) ready for the summarizer role; auto-summarization wiring deferred with evals (token trim already bounds history — recorded in INDEX)
- [x] `.env.example` documents all new config knobs; README architecture section updated (registry, gates, gateway, idempotency, approval log)
**Verify:** `pytest -q` full suite 156 passed; `cd web && npm run build` green; imports of server + CLI verified.

## Phase dependencies

```txt
P1 (registry) → P2 (tools) → P3 (loop+gate) → P4 (wrappers+context) → P5 (prompts)
                                   └──────── P4 gate/tool bits reusable ────┘
```

P1–P2 are safely mergeable independently; P3 is the behavioral inflection (gates visible to
users — ship behind `AGENT_APPROVALS=on` default-on for web, always-on CLI); P4–P5 are
independently revertible.
