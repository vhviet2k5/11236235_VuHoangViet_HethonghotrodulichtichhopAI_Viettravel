/** Offline support: localStorage cache + write outbox.
 *
 * Reads: cache-then-revalidate (instant hydrate, fresh fetch after).
 * Writes: if online -> straight through; if offline -> queued as replayable
 * request descriptors and flushed automatically on reconnect.
 */

import type { ExpenseRow, RoutePlan, TripDetail, TripRow } from "./types";
import { cachedUser, getToken, offlineUserId } from "./auth";
import { API_URL } from "./config";

const KEY_TRIPS = "vt_trips";
const KEY_DETAIL = (id: string) => `vt_detail_${id}`;
const KEY_OUTBOX = "vt_outbox";
const KEY_ROUTE = (id: string) => `vt_route_${id}`;
export const OUTBOX_CHANGED = "vt:outbox-changed";

function scopedKey(key: string): string | null {
  const userId = offlineUserId();
  return userId ? `${key}:${userId}` : null;
}

export interface OutboxEntry {
  key: string;
  label: string;
  method: "POST" | "PUT" | "PATCH" | "DELETE";
  path: string;
  body?: unknown;
  /** Times the server rejected this write (4xx). The entry is only given up
   *  on after several failures — never dropped on the first bad response. */
  attempts?: number;
}

function read<T>(key: string): T | null {
  try {
    const scoped = scopedKey(key);
    const raw = scoped ? localStorage.getItem(scoped) : null;
    return raw ? (JSON.parse(raw) as T) : null;
  } catch {
    return null;
  }
}

function write(key: string, value: unknown): boolean {
  try {
    const scoped = scopedKey(key);
    if (!scoped) return false;
    localStorage.setItem(scoped, JSON.stringify(value));
    return true;
  } catch {
    return false;
  }
}

// ------------------------------------------------------------------- reads

export function cachedTrips(): TripRow[] {
  return read<TripRow[]>(KEY_TRIPS) ?? [];
}

export function cacheTrips(trips: TripRow[]): void {
  write(KEY_TRIPS, trips);
}

export function cachedDetail(tripId: string): TripDetail | null {
  const detail = read<TripDetail>(KEY_DETAIL(tripId));
  if (!detail) return null;
  // Cache schema migration: group fields were added after detail caching was
  // already in production. Supplying defaults keeps old entries renderable
  // until the background request replaces them with fresh server data.
  return {
    ...detail,
    role: detail.role ?? detail.trip.role ?? "owner",
    members: detail.members ?? [],
    plan_suggestions: detail.plan_suggestions ?? [],
  };
}

export function cacheDetail(detail: TripDetail): void {
  write(KEY_DETAIL(detail.trip.id), detail);
}

export function cachedRoutePlan(tripId: string): RoutePlan | null {
  return read<RoutePlan>(KEY_ROUTE(tripId));
}

export function cacheRoutePlan(tripId: string, plan: RoutePlan | null): void {
  write(KEY_ROUTE(tripId), plan);
}

/** Apply an optimistic local change to the cached trip list. */
export function patchCachedTrip(tripId: string, patch: Partial<TripRow>): void {
  const trips = cachedTrips().map((t) => (t.id === tripId ? { ...t, ...patch } : t));
  cacheTrips(trips);
}

export function dropDetail(tripId: string): void {
  try {
    const key = scopedKey(KEY_DETAIL(tripId));
    if (key) localStorage.removeItem(key);
  } catch {
    /* ignore */
  }
}

// ------------------------------------------------------------------ outbox

let flushing = false;
let initialized = false;

export function loadOutbox(): OutboxEntry[] {
  return read<OutboxEntry[]>(KEY_OUTBOX) ?? [];
}

export function saveOutbox(entries: OutboxEntry[]): void {
  if (!write(KEY_OUTBOX, entries)) throw new Error("Không thể lưu ghi chú trên thiết bị. Hãy kiểm tra dung lượng bộ nhớ.");
  window.dispatchEvent(new Event(OUTBOX_CHANGED));
}

export function enqueueOffline(entry: Omit<OutboxEntry, "key">): OutboxEntry[] {
  if (!offlineUserId()) throw new Error("Cần đăng nhập trực tuyến trước khi lưu ngoại tuyến.");
  const full: OutboxEntry = { ...entry, key: crypto.randomUUID() };
  const next = [...loadOutbox(), full];
  saveOutbox(next);
  return next;
}

export function removeOffline(key: string): OutboxEntry[] {
  const next = loadOutbox().filter((e) => e.key !== key);
  saveOutbox(next);
  return next;
}

function bearer(): string {
  return `Bearer ${getToken()}`;
}

/** Replay all queued mutations; returns remaining count. */
export async function flushOutbox(): Promise<number> {
  const queue = loadOutbox();
  if (flushing || !queue.length || !navigator.onLine) return queue.length;
  flushing = true;
  for (const entry of queue) {
    try {
      const resp = await fetch(`${API_URL}/api${entry.path}`, {
        method: entry.method,
        headers: { "Content-Type": "application/json", Authorization: bearer() },
        body: entry.body !== undefined ? JSON.stringify(entry.body) : undefined,
      });
      if (resp.status === 401) break; // session expired: keep every entry
      if (resp.status < 300) {
        removeOffline(entry.key);
        continue;
      }
      if (resp.status < 500) {
        // Keep rejected notes for review: never silently discard travel costs.
        const attempts = (entry.attempts ?? 0) + 1;
        saveOutbox(loadOutbox().map((e) => e.key === entry.key ? { ...e, attempts } : e));
        break;
      }
      break; // 5xx: server trouble; retry on the next flush
    } catch {
      break; // still offline; retry on next online event
    }
  }
  flushing = false;
  return loadOutbox().length;
}

/** Project queued cost notes on top of the last server snapshot. */
export function projectedExpenses(tripId: string, serverRows: ExpenseRow[]): { rows: ExpenseRow[]; pending: number } {
  let rows = [...serverRows];
  let pending = 0;
  for (const entry of loadOutbox()) {
    if (entry.method === "POST" && entry.path === `/trips/${tripId}/expenses`) {
      const body = entry.body as Partial<ExpenseRow> | undefined;
      if (!body || typeof body.amount !== "number") continue;
      if (body.id && rows.some((row) => row.id === body.id)) continue;
      pending++;
      rows = [{
        id: body.id || `offline:${entry.key}`,
        trip_id: tripId,
        user_id: offlineUserId() ?? "",
        author_email: cachedUser()?.email,
        location: body.location ?? "",
        description: body.description ?? "",
        amount: body.amount,
        category: body.category ?? "other",
        spent_at: body.spent_at ?? null,
        payer_user_id: body.payer_user_id ?? "",
        participant_user_ids: body.participant_user_ids ?? [],
        participants: (body.participant_user_ids ?? []).map((user_id) => ({
          user_id, email: "", amount: body.amount! / (body.participant_user_ids?.length || 1),
        })),
        pending_offline: true,
      }, ...rows];
    } else if (entry.method === "PATCH" && entry.path.startsWith("/expenses/")) {
      const id = entry.path.slice("/expenses/".length);
      if (rows.some((row) => row.id === id && row.trip_id === tripId)) {
        pending++;
        rows = rows.map((row) => row.id === id ? { ...row, ...(entry.body as Partial<ExpenseRow>), pending_offline: true } : row);
      }
    } else if (entry.method === "DELETE" && entry.path.startsWith("/expenses/")) {
      const id = entry.path.slice("/expenses/".length);
      if (rows.some((row) => row.id === id && row.trip_id === tripId)) {
        pending++;
        rows = rows.filter((row) => row.id !== id);
      }
    }
  }
  return { rows, pending };
}

/** Call once at app start: wire auto-flush on reconnect. */
export function initOutbox(onChange?: () => void): void {
  if (initialized) return;
  initialized = true;
  window.addEventListener("online", () => {
    void flushOutbox().then(() => onChange?.());
  });
  if (navigator.onLine) void flushOutbox().then(() => onChange?.());
}
