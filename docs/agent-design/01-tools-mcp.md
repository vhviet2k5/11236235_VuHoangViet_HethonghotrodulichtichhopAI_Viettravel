# 01 — Tools & MCP

> Inputs: shape `agent` + D7 tiering (00-shape.md). Stack `custom`.
> Tripwires: `side_effects` ✔ · `irreversible` ✔ (delete/overwrite) · `untrusted_content` ✔ (tool descriptions are trusted — all in-repo) · `multi_tenant` ✖ · `pii` ✖

## D1 — Tool inventory

**Current 21 tools** (`TOOL_SCHEMAS` supervisor.py:102-532, handlers :621-931). Redesigned
surface below — **24 tools, ~24 % fewer conceptual overlaps, all ≤30 so all load (D12)**.

| Tool (new surface) | Tier | What it does / changed | Idempotent | Owner-service |
|---|---|---|---|---|
| `check_conditions` | T1 | **NEW.** geocode → weather + news/crowd → `combine_verdict()` (exists, never called — `planner/verdict.py`) → one go/caution/wait verdict; emits `weather_card` + `traffic_alert`. Replaces the mandated 2-call dance of prompt rule 3 (supervisor.py:66) | yes (read) | Open-Meteo, RSS |
| `check_weather` | T1 | unchanged | yes | Open-Meteo |
| `research_news_events` | T1 | unchanged | yes | VnExpress/Tuoi Tre RSS |
| `find_good_weather_window` | T1 | **NEW.** Scan Open-Meteo 16-day horizon, rank days by verdict score, return best window(s). Backs "propose better dates" (rule 3) with data instead of model invention | yes | Open-Meteo |
| `search_places` | T1 | **MERGED** with `find_checkin_spots`: offline catalog first, **auto-fallback to live OSM** when catalog is empty (`allow_live_fallback`, default true). Deletes the "PREFER THIS over…" schema editorial (supervisor.py:291) and one tool | yes | catalog / Overpass+Nominatim |
| `places_along_route` | T1 | unchanged | yes | OSRM + catalog |
| `get_route_plan` | T1 | unchanged | yes | SQLite |
| `add_plan_stop` | T2 | **NEW.** Append/insert one stop into saved plan. Granular — "add somewhere for lunch" no longer echoes the whole stop list | dedupe by place id | SQLite |
| `remove_plan_stop` | T2 | **NEW.** Remove one stop; missing → no-op success | yes | SQLite |
| `reorder_plan_stops` | T2 | **NEW.** Order-only change; membership untouched (safety property of granular split vs full replace) | yes | SQLite |
| `update_route_plan` | **T3** | **Now approval-gated.** Full-replacement overwrite kept only for explicit "replace my plan" requests; no history today → irreversible (D9/HITL) | key required | SQLite |
| `preview_route_order` | T1 | renamed from `optimize_route` (name collided semantically with persisted-plan edits); emits `route_card`, persists nothing | yes | OSRM |
| `build_plan` | T2 | persists day plan (upsert per trip → idempotent); semantic lat/lon backfill formalized (see D6) | upsert per trip | SQLite |
| `create_trip` | T2 | + `idempotency_key` (D10) | key required | SQLite |
| `update_trip` | T2 | patch semantics → naturally idempotent | yes | SQLite |
| `follow_trip` | T2 | unchanged (set-membership → idempotent) | yes | SQLite |
| `add_cost_note` | T2 | + `idempotency_key` (D10) — web retries must not double-charge a expense note | key required | SQLite |
| `delete_trip` | **T3** | approval-gated (prompt-please only today, supervisor.py:71) | key required | SQLite |
| `delete_cost` | **T3** | approval-gated | key required | SQLite |
| `get_trip_detail` | T1 | keeps trip fields + stops; **drops duplicated expense aggregation** (identical logic at supervisor.py:867-870) | yes | SQLite |
| `get_spending_summary` | T1 | **MERGED** from `list_costs`: per-location + grand totals, optional `trip_id` (omit = all trips). One tool for "how much have I spent?" (rule 5) | yes | SQLite |
| `list_trips` | T1 | unchanged | yes | SQLite |
| `ask_user` | control | **absorbs `list_provinces`**: optional `option_source: enum("provinces","trips")` — handler expands options server-side. Deletes the two-step dance of rule 2 (supervisor.py:65) | n/a | — |
| `suggest` | control | unchanged (alt location / better dates / go ahead) | n/a | — |

**Removed:** `find_checkin_spots` (merged), `list_provinces` (absorbed), `optimize_route`
(renamed), `list_costs` (merged). 21 → 24 with 4 new capabilities and zero overlap.
`plan_route` in `tools/route_planner.py:27` is test-only legacy → delete.

**Status events are NOT a tool.** Progress reporting is loop instrumentation (02) — a model
called `notify_progress` would burn turns on presentation.

## D2 — Granularity

One tool per user-meaningful action — the granular plan-edit split (`add/remove/reorder`) and
the `get_spending_summary` merge both follow "err coarse at the *user-action* level, fine at the
mutation level". No tool exposes a raw API endpoint.

## D3 — Naming

Deviation recorded: `namespace_verb_object` default relaxed to consistent `verb_object` — the
surface has a single owner, one product namespace, no verb reused across semantics
(`preview_route_order` rename exists precisely to stop `optimize_route` colliding with the
persisted-plan verbs). Traces stay readable.

## D4 — Descriptions

Every description follows: *what it does → when to use → when NOT to use → what it returns*.
The "when not" line is mandatory: e.g. `search_places`: *"…Do NOT call live fallback
awareness yourself — the tool falls back automatically; do not use for route ordering
(use preview_route_order)."* Behavioral rules currently living inside schemas
("Include EVERY stop you want kept", supervisor.py:349-353) move to the prompt (07) — schemas
stay declarative. Budget: ≤2 sentences per description line; total definitions ≤2 500 tokens.

## D5 — Input schemas

Strict typed JSON Schema, enums where bounded (`option_source`, `sort_order`, `unit="VND"`).
`location` stays a free string — inherently geocoded, so D6 owns it. Dates: `YYYY-MM-DD`
pattern-validated at the schema edge, horizon-checked semantically (D6).

## D6 — Semantic argument validation (S8, T8)

Registry-level validators run before any handler — schema validation alone is insufficient:

| Validator | Applies to |
|---|---|
| `resolve_location` — name → coords via catalog → Nominatim; fail → error contract with hint | weather/news/conditions/places/route tools |
| `vietnam_bbox` + province-consistency — coords inside Vietnam and within the stated province's bbox | anything carrying lat/lon (`build_plan` — the recurring dropped/wrong-coords regression, tests/test_place_tools.py:287-298) |
| `plan_membership` — stop refs in `remove/reorder` must exist in the stored plan | plan-edit T2 tools |
| `ownership` — `trip_id`/`plan_id` must resolve to the **caller's** row, else `not_found` (not 403 — don't leak existence) | all trip/plan/cost tools (T5) |
| `date_horizon` — forecast dates ≤16 days out; beyond → `climate_only` flag in result | forecast tools |
| `positive_vnd` — integer > 0, ≤ 10¹² | `add_cost_note` |

## D7 — Output shape

Every tool returns `{"summary": str, "data": {...}}` — the summary is model-facing prose
("Đà Lạt next weekend: caution — afternoon rain, moderate crowds"), `data` is the structured
payload cards consume. No raw API blobs to the model.

## D8 — Output caps, visible truncation

Replace the silent `json.dumps(...)[:6000]` slice (supervisor.py:590) — it cuts mid-JSON — with
structure-aware capping in the registry: lists capped with `"showing 20 of 143"` markers, totals
always kept, geometry already excluded from tool results (supervisor.py:966-968 — keep). Hard
per-tool result cap ~6 k tokens, enforced on the structured payload, never mid-string.

## D9 — Error contract

`ToolError{error_class, message, hint, retryable}` on **every** failure path — today unknown
tools raise `ValueError` and raw exception text rides into `error` events (supervisor.py:591-592,
599-600). Classes: `upstream_timeout` / `upstream_unavailable` / `not_found` / `validation`
/ `approval_required` / `budget_exceeded`. Hints are recovery instructions ("No catalog match —
retrying with live OSM" is returned as part of the success path instead). No status codes, no
stack traces reach the model or the client (T2).

## D10 — Idempotency (T1, blocker)

Property (custom stack): **every side-effecting tool must be callable twice with the same key
and produce one effect.** `idempotency_key = hash(session_id, turn_id, tool_call_id)` supplied
by the loop (02), honored server-side via a dedupe table `(user_id, tool, key) → prior result`.
Required on: `create_trip`, `add_cost_note`, `delete_trip`, `delete_cost`,
`update_route_plan`. Naturally idempotent (no key needed): `update_trip` (patch),
`add/remove_plan_stop`, `reorder_plan_stops`, `build_plan` (upsert), `follow_trip`.

## D11 — Per-tool timeouts (T7)

Set from each tool's own latency, return D9's contract — never raise through the loop:

| Tool/service | Timeout | Fallback |
|---|---|---|
| catalog search | in-memory, n/a | — |
| Nominatim | 15 s (exists, geocode.py:22-24) | error contract |
| Open-Meteo | 15 s (exists) | error contract |
| OSRM | 30 s (exists) | straight-line, **labeled** (exists, route_planner.py:120-143) |
| Overpass | 35 s (exists) | error contract |
| RSS digest | **none today → 20 s** (`asyncio.wait_for` around the `to_thread` digest) | per-feed skip (exists) |

## D12 — Tool count mitigation

24 definitions ≈ well under the ~30 threshold → **load all, no deferred loading**. Track
definition token count as a metric (08); revisit deferred loading only past ~30.

## D13 — Permission scoping (T5, T12)

No god-token exists; every tool already operates under the request-scoped `RequestUser.user_id`
(`server/deps.py`) passed into the agent — the model never supplies identity. Formalize +
test: cross-user `trip_id` → `not_found` (add the missing test; today only user-scoped queries
exist, no negative test). **This test is the multi-tenant analogue and it is a blocker exit.**

## D14–D17 — MCP: N/A (recorded)

No external MCP consumption (every tool is in-repo → definitions are trusted, git-versioned);
no MCP exposure (no second team's agent calls this service). T3, T4, T13: not applicable.
If MCP is ever added, D14–D17 apply in full and this chapter must be re-opened.

## Readiness summary

| ID | Status |
|---|---|
| T1 idempotency | ✅ design — dedupe table + key convention; verify: call-twice tests |
| T2 error contract | ✅ design — `ToolError` everywhere; verify: read every error branch |
| T3/T4/T13 MCP | N/A recorded |
| T5 cross-tenant | ✅ design — ownership validator; **negative tests to add** |
| T6 tool count | ✅ 24 < 30, all loaded |
| T7 per-tool timeouts | ✅ table above; one forced-timeout test |
| T8 semantic validation | ✅ D6 validators; verify: side-effecting tool validation shown |
| T9 output caps | ✅ structure-aware, visible truncation |
| T10 spans | deferred → 08 (minimal structured logging, Core scope) |
| T11 per-tool selection accuracy | deferred → eval work is out of Core scope (recorded in INDEX) |
| T12 credential scoping | ✅ request-scoped identity; no shared secrets in tools |

## Build handoff

| Must exist in code | Proven by |
|---|---|
| `ToolRegistry`: name → spec `{schema, handler, tier, validators, timeout, fallback}` replacing schemas + if-chain | D1, D6, D11 |
| `ToolError` dataclass; every error branch returns it | T2 |
| Dedupe table `(user_id, tool, key)` + key param on 5 write tools | T1 |
| Validator middleware (D6) incl. ownership → `not_found` | T8, T5 |
| Structure-aware output capper with "showing N of M" | T9 |
| New tools: `check_conditions`, `find_good_weather_window`, `add_plan_stop`, `remove_plan_stop`, `reorder_plan_stops`, `get_spending_summary` | D1 |
| Renames/removals: `preview_route_order`, absorb `list_provinces`, merge `find_checkin_spots`, delete `list_costs` | D1 |
