# VietTravel UX Audit — 2026-09-13

Audit method: full code read of `web/src` + `server/`, and a black-box walkthrough of the running
app at `http://localhost:5173` (register → login → create-plan → chat → planner → trips → costs),
with screenshots at each step. Findings marked ✅ were fixed in this same change set; the rest are
recorded as follow-up candidates.

## P0 — blocking (all reproduced in the browser, all fixed)

| # | Finding | Root cause | Fix |
|---|---------|-----------|-----|
| 1 | After login **or** registration the app silently bounced back to an empty login page; the app only worked after a manual F5 | `AuthProvider` fetched the user once on mount; `LoginPage`/`RegisterPage` stored the token and navigated, but never updated the auth context, so `AuthGuard` still saw `user = null` | Auth context now exposes `signIn(user)`; both pages call it and honor `location.state.from` so deep links survive ✅ |
| 2 | `/trips/:badId` spun on "Loading trip..." forever (no error, no exit) — also hit for deleted trips | 404 kept `detail === null` and the render guard only knew "loading" | Explicit `loading / ready / missing / error` states; 404 → "Không tìm thấy chuyến đi" screen; stale-response cancellation ✅ |
| 3 | An interrupted chat turn left the window **empty** — the user's request and the agent's answer vanished from the UI (answer existed server-side, reachable only via history) | Transcript restore is text-only, no local persistence of rendered events | Rendered conversation (cards, pending question) now persists to `localStorage` per session and is restored on mount; server text transcript remains the fallback ✅ |

## P1 — core experience

**Session & errors**
- ✅ No global 401 handling: expired sessions produced empty pages or raw `Error("API 500")` strings. `rest()` now throws `ApiError` with the server `detail` (Vietnamese defaults), clears the dead token, and the app routes to `/login` with a return path.
- ✅ `fetchMe()` treated any network error as logout. Now retries 3× and only a 401 clears the token.
- ✅ Silent `.catch(() => null)` on Home/Trips/TripDetail — kept for cache-fallback, but failures now surface through the states above.

**Chat**
- ✅ No stop button and no stall watchdog: a stalled stream locked the composer forever. Added a Stop button (`AbortController`) and a 45 s idle watchdog in `streamChat`.
- ✅ Auto-scroll fought the user: unconditional `scrollIntoView` on every event yanked readers back down. Now sticks only while the user is already near the bottom, with a "Về cuối" pill otherwise.
- ✅ Fake typewriter re-revealed complete answers at a crawl (observed ~10 chars/s on a long itinerary with the composer locked). Removed; SSE text renders as it arrives, with a dependency-free markdown renderer (headings, bullets, numbered lists, bold) — agent itineraries previously showed raw `###`/`**`.
- ✅ Stream errors orphaned the user's message with no recourse. The failed turn now rolls back and offers a "Gửi lại" retry.
- ✅ Answering an `ask_user` ignored the `sendAnswer()` result: a failed POST looked successful and the question was lost. Now: buttons/input disable while submitting, failure keeps the question open with an inline error.
- ✅ The chosen option was echoed into the transcript as the raw token (`draft_without_checks`). Now echoes the human label.
- ✅ `free_text_allowed` was ignored; the free-text field hides when the backend forbids it.
- ✅ History dropdown: added `aria-expanded`, Escape and click-outside to close.
- ✅ Empty-state suggestions are tappable now.
- Known gap (open): refresh during a *pending* question restores the question from the local log, but if the backend's 300 s window expired the answer will fail with a visible retryable error.

**Plans & planner**
- ✅ Saved route plans were invisible from the trip page: Itinerary read only the chat-generated `latest_plan`, so "Lưu vào chuyến đi" from the Map planner appeared to do nothing (verified via API: route plan existed, UI said "No saved plan"). Itinerary now shows the route plan (origin → destination, stops, mini-map, "Mở trong trình lập kế hoạch") plus the chat plan.
- ✅ A late GPS fix silently overwrote a search-picked origin. GPS now applies only when the user requested it.
- ✅ OSRM optimizer matched stops by name — duplicate names mis-ranked. Now matches by nearest coordinates.
- ✅ "Đặt lại" wiped the whole draft instantly with no undo; now confirms first.
- ✅ Route errors and success shared one neutral gray strip that never cleared. Errors are red and persistent, success green and auto-dismissed (3.5 s).
- ✅ Suggestions list silently truncated at 40; now a "Hiển thị thêm" button reveals the rest.
- ✅ Dead `GripVertical` icon while "Tối ưu thứ tự" is on now has a title explaining why reordering is locked.

**Language & data leaks**
- ✅ The UI was an EN/VI patchwork (auth + trips + nav in English, chat + planner in Vietnamese) and `index.html` declared `lang="en"` for a Vietnamese-first product. Everything is Vietnamese now, `lang="vi"` set; status/category/tool/reason labels centralized in `web/src/lib/labels.ts`.
- ✅ Raw developer data reached users: "… Calling check_conditions…", `Action: {JSON.stringify(args)}` on approval cards, raw `decision` tokens. All humanized.
- ✅ 404s silently redirected home; added a real "Không tìm thấy trang" page.

**Safety rails**
- ✅ Expense delete was instant with no confirmation (verified); now a confirm dialog (danger button). Trip delete upgraded from native `window.confirm` to the same styled dialog.
- ✅ Expenses could not be edited (dead `expense` prop). Added `PATCH /api/expenses/{id}` (server) + `apiUpdateExpense` + edit wiring through `ExpenseModal`; also participates in the offline outbox.
- ✅ Offline outbox dropped entries on any `<500` response — a 401/422 permanently deleted queued writes. `flushOutbox` now keeps entries on 4xx (only 2xx discards) — see `offline.ts`.
- ✅ Sign-out was a one-tap unlabeled icon; now confirms and shows loading.

## Polish
- ✅ Bottom-nav FAB no longer obscures the last list row (bottom padding on Home/Trips).
- ✅ BottomNav labels Vietnamese + stronger active state; GPS button disabled with an explanation after denial/unavailability; `aria-invalid`/`role="alert"` on form errors; register validation errors render under their field.

## Follow-up candidates (not in this change set)
- Real responsive desktop layout (currently a centered phone column by design decision).
- Chat history dropdown: rename/delete sessions, pagination.
- Pins dropped on the map get generic names ("Vị trí đã chọn") with no rename UI; those names flow into saved plans and agent seeds.
- Suggestion list contains OSM noise ("Dolphinarium (closed?)", "Chỗ làm việc", duplicates) — needs dataset filtering/curating.
- Contrast: several `text-gray-400` labels sit below WCAG AA; small font sizes (`text-[9px]`-`[11px]`) remain in a few cards.
- Session titles are raw prompt text; generate a short title server-side.
- No `aria-live` focus trap in `Modal` (Escape + backdrop exist); no skip-to-content.
- `crypto.randomUUID` requires a secure context — offline outbox breaks on plain-HTTP LAN access.
