# 05 — Human-in-the-Loop (the approval gate)

> Inputs: tiers (01), negative surface (04-D12), pause/resume (02-D12). Tripwires: `side_effects` ✔ · `irreversible` ✔ · `regulated` ✖ · `team_size` = solo/beta
>
> **Stack property (custom):** the approval gate must be unbypassable from generated control
> flow, and a pending approval must survive a process restart.

## D1 — Forbidden vs gated (the split comes first)

**Forbidden — absent from the tool surface, not gated** (verified by a registry-vs-negative-surface
test, H4): booking/payments/messaging (no such tool), cross-user data access (ownership
validator, 01-D13), anything else on the 04-D12 list.

**Gated — T3, always:** `delete_trip` · `delete_cost` · `update_route_plan` (full-replacement
overwrite; today gated by prompt text only, supervisor.py:71 — the gate now sits in code).
**Auto-run T2:** create/update trips, cost notes, `build_plan`, granular plan edits — every call
logged with args (01-D1).
**Auto-run T1:** all reads.

## D2/D3 — The gated set is a policy list; confidence plays no role

D4's confidence bands are **not adopted** (deviation recorded): there is no confidence signal to
calibrate at beta, and a miscalibrated score must never stand between a user and an irreversible
delete. The tier structure *is* the routing: T1 auto, T2 auto+logged, T3 **always asks,
regardless of anything** (H10 trivially satisfied — no threshold exists to bypass the policy).
Revisit only with measured outcome data (H11 N/A until then).

## D5 — Prompt volume, reduced structurally

The gated set is three rare tools — deletes and full plan replaces are uncommon in natural
travel chat. The 01 granular-edit tools are the real volume reduction: "drop the second stop"
becomes auto-run `remove_plan_stop` (T2) instead of a gated full overwrite. Fatigue risk is
low by construction; metrics are tracked anyway (D14).

## D7 — Circuit breaker (H6)

Per session: when the same tool is **denied 3 consecutive times** (user rejects; or agent
re-proposes variations), the registry returns `ToolError{error_class: approval_denied_persistent}`
with hint "user has declined; propose an alternative or stop" — the agent may not keep asking.
Test: three rejections → breaker fires → fourth attempt impossible without new turn semantics.

## D8 — Four resolutions (H9), on the existing `ask_user` channel

| Resolution | Mechanism |
|---|---|
| Approve as-is | answer option "Approve" → recorded → paused tool executes with its original idempotency key |
| Reject with feedback | "No" + optional text → feedback becomes the tool result; loop continues; denial counted (D7) |
| Edit then approve | user states the correction → agent produces a **new** payload → **re-gated** (a new call id, never an edited execution of the old one) |
| Respond directly | any free-text answer cancels the pending call and just drives the conversation (the existing `ask_user` path) |

## D9 — What the approval shows (H2, blocker)

The literal payload plus a **rule-built** effect summary — never model-authored prose:

```json
{"type": "approval_request", "tool": "delete_trip",
 "args": {"trip_id": "t_123"},                      // literal
 "effect": "Deletes trip 'Nha Trang 2026' (5 stops, 2 cost notes, 1 plan). Cannot be undone.",
 "reversible": false}
```

`effect` is assembled by the handler from a DB read (deterministic template), so the model
cannot minimize the action. For `update_route_plan`, effect shows old-count → new-count stops.

## D10 — Approver identity (H12)

The authenticated **owner of the data** (`RequestUser`) — self-approval consumer model,
mirroring the existing UI confirm dialogs on the REST delete endpoints (recorded `inferred`,
flagged in INDEX for veto). No roles, no out-of-hours path: the product is self-service.

## D11 — Audit record (H5)

Append-only `approval_log` table, separate from chat history and traces:
`id, user_id, session_id, turn_id, tool_call_id, tool, args_json, args_hash, effect_summary,
decision(approved|rejected|edited|expired), edited_args_json, requested_at, decided_at`.
Retention `APPROVAL_LOG_DAYS=180` (default; no regulatory floor). Traces may expire; this
table does not silently follow them.

## D12 — Timeout and expiry (H7)

**300 s** (matches the existing `ask_user` window, server/chat.py:70 — one pause constant).
Expiry outcome: pending call cancelled, turn ends as a labelled partial ("I didn't get your
confirmation — nothing was deleted"); a later re-request re-gates normally. Expiry logs a
warning with queue age (queue-age alarm = this log at beta scale).

## D13 — Durability (H3)

`pending_approval` is persisted into the chat session **before** the wait (02-D12); decision
resumes from checkpoint. Restart-during-pause test: restart server → answer arrives → the
paused call executes exactly once (idempotency key).

## D14 — Fatigue monitoring (H8)

Counters per session/day: `approvals_requested / approved / rejected / edited / expired` +
median time-to-decide (derivable from `approval_log`). Tuning rule recorded (D15): if approval
rate >90% **and** volume grows, reduce the gated set or re-split tiers — never by loosening the
policy list. Dashboard deferred with observability scope (INDEX); counters committed in 08.

## Bypass resistance (H1, blocker)

The gate lives **in the registry execution boundary** (`spec.tier == T3 → require approval`),
not in the prompt and not in the agent's plan. Tests: (1) model emits a delete call with no
approval → pause, no execution; (2) two delete calls with different args in one turn → each
gated separately (call-id scoping); (3) no tool exists that marks approvals — the only approval
channel is the human answer callback, so generated control flow cannot self-approve.

## Readiness summary

H1 ✔ + bypass tests · H2 ✔ literal payload + rule-built effect · H3 ✔ + restart test ·
H4 ✔ registry test · H5 ✔ audit store · H6 ✔ + test · H7 ✔ 300 s + warn · H8 ✔ counters
(minimal) · H9 ✔ four resolutions · H10 ✔ policy-always · H11 N/A recorded · H12 ✔
self-approval model · H13 ✔ 180 d default.

## Build handoff

| Must exist in code | Proven by |
|---|---|
| Tier check + approval requirement inside `ToolRegistry.execute` | H1 |
| `approval_request` event: literal args + deterministic effect summary | H2 |
| `approval_log` append-only table + retention config | H5, D11 |
| Persisted `pending_approval` + resume-on-answer | H3 |
| Denial circuit breaker (3-per-tool) | H6 |
| Expiry → defined cancel outcome | H7 |
| Four-resolution answer handling | H9 |
| Approval counters | H8/D14 |
