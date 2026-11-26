/** Chat + trips/plans/expenses API. Chat streams SSE events; the rest is REST.
 * Mutations fall back to an offline outbox when the network is down. */

import { clearToken, getToken } from "./auth";
import { API_URL } from "./config";
import type {
  AdminPlaceRow,
  ChatEvent,
  ChatSessionMeta,
  ChatTranscriptMessage,
  ExpenseRow,
  Place,
  PlaceMeta,
  PlacesManifest,
  PlanRow,
  RoutePlan,
  TripDetail,
  TripInvite,
  TripPoll,
  TripRow,
} from "./types";
import {
  cacheDetail,
  cacheRoutePlan,
  cachedRoutePlan,
  cacheTrips,
  enqueueOffline,
  flushOutbox,
  loadOutbox,
  patchCachedTrip,
  removeOffline,
} from "./offline";

export { API_URL };

/** Fired when any authenticated call gets a 401 so the shell can send the
 *  user to /login (with a return path) instead of failing silently. */
const UNAUTHORIZED_EVENT = "vt:unauthorized";

export function onUnauthorized(handler: () => void): () => void {
  window.addEventListener(UNAUTHORIZED_EVENT, handler);
  return () => window.removeEventListener(UNAUTHORIZED_EVENT, handler);
}

/** Error carrying the HTTP status (0 = network failure) and a message
 *  meant for the user, preferring the server's `detail`. */
export class ApiError extends Error {
  readonly status: number;
  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

const STATUS_MESSAGES: Record<number, string> = {
  0: "Không thể kết nối tới máy chủ. Kiểm tra mạng rồi thử lại.",
  400: "Yêu cầu không hợp lệ.",
  401: "Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.",
  403: "Bạn không có quyền thực hiện thao tác này.",
  404: "Không tìm thấy dữ liệu.",
  409: "Dữ liệu bị trùng lặp.",
  422: "Dữ liệu chưa hợp lệ.",
  500: "Lỗi máy chủ. Vui lòng thử lại sau.",
  503: "Dịch vụ đang tạm gián đoạn. Vui lòng thử lại sau.",
};

async function errorMessageFor(resp: Response): Promise<string> {
  try {
    const data = (await resp.json()) as { detail?: unknown };
    if (typeof data.detail === "string" && data.detail.trim()) return data.detail;
  } catch {
    /* no body */
  }
  return STATUS_MESSAGES[resp.status] ?? `Lỗi máy chủ (${resp.status}).`;
}

function noteUnauthorized(): void {
  clearToken();
  window.dispatchEvent(new Event(UNAUTHORIZED_EVENT));
}

export interface ChatStreamHandlers {
  onSessionId: (id: string) => void;
  onEvent: (event: ChatEvent) => void;
  onDone: () => void;
  onError: (message: string) => void;
}

export async function authHeader(): Promise<string> {
  return `Bearer ${getToken()}`;
}

/** Abort only after a prolonged silence. The API sends heartbeat comments
 *  while the model is thinking, but this larger window also tolerates brief
 *  proxy/network stalls without discarding an otherwise healthy turn. */
const STREAM_IDLE_TIMEOUT_MS = 180_000;

/** POST /api/chat and consume the SSE stream until [DONE]. */
export async function streamChat(
  message: string,
  sessionId: string | null,
  tripId: string | null,
  handlers: ChatStreamHandlers,
  signal?: AbortSignal
): Promise<void> {
  let response: Response;
  try {
    response = await fetch(`${API_URL}/api/chat`, {
      method: "POST",
      headers: { "Content-Type": "application/json", Authorization: await authHeader() },
      body: JSON.stringify({ message, session_id: sessionId || null, trip_id: tripId || null }),
      signal,
    });
  } catch {
    handlers.onError("Không thể kết nối tới máy chủ VietTravel.");
    return;
  }

  if (!response.ok || !response.body) {
    if (response.status === 401) noteUnauthorized();
    handlers.onError(
      response.status === 401
        ? "Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại."
        : `Lỗi máy chủ (${response.status}).`
    );
    return;
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  const readChunk = () => {
    let idleTimer: ReturnType<typeof setTimeout> | undefined;
    return Promise.race([
      reader.read(),
      new Promise<never>((_, reject) => {
        idleTimer = setTimeout(() => reject(new Error("stream idle timeout")), STREAM_IDLE_TIMEOUT_MS);
      }),
    ]).finally(() => clearTimeout(idleTimer));
  };

  try {
    for (;;) {
      const { done, value } = await readChunk();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const frames = buffer.split("\n\n");
      buffer = frames.pop() ?? "";
      for (const frame of frames) {
        for (const line of frame.split("\n")) {
          if (!line.startsWith("data: ")) continue;
          const payload = line.slice(6);
          if (payload === "[DONE]") {
            handlers.onDone();
            return;
          }
          try {
            const parsed = JSON.parse(payload);
            if (parsed.type === "session") handlers.onSessionId(parsed.session_id);
            else handlers.onEvent(parsed as ChatEvent);
          } catch {
            /* ignore malformed frame */
          }
        }
      }
    }
  } catch {
    // Aborting from the Stop button ends the turn normally, not as an error.
    if (signal?.aborted) {
      handlers.onDone();
      return;
    }
    handlers.onError("Kết nối tới trợ lý bị gián đoạn. Vui lòng thử lại.");
    return;
  }
  handlers.onDone();
}

/** POST /api/chat/answer - reply to a pending ask_user question. */
export async function sendAnswer(sessionId: string, questionId: string, answer: string): Promise<boolean> {
  try {
    const resp = await fetch(`${API_URL}/api/chat/answer`, {
      method: "POST",
      headers: { "Content-Type": "application/json", Authorization: await authHeader() },
      body: JSON.stringify({ session_id: sessionId, question_id: questionId, answer }),
    });
    return resp.ok;
  } catch {
    return false;
  }
}

/** Conversations for one trip context, newest first. */
export function listChatSessions(tripId: string | null = null): Promise<ChatSessionMeta[]> {
  const query = tripId ? `?trip_id=${encodeURIComponent(tripId)}` : "";
  return rest<ChatSessionMeta[]>("GET", `/api/chat/sessions${query}`);
}

export function renameChatSession(sessionId: string, title: string): Promise<{ session_id: string; title: string }> {
  return rest("PATCH", `/api/chat/sessions/${encodeURIComponent(sessionId)}`, { title });
}

export interface ChatTranscript {
  session_id: string;
  trip_id: string | null;
  messages: ChatTranscriptMessage[];
}

/** Stored text transcript of one past conversation. */
export function fetchChatTranscript(sessionId: string): Promise<ChatTranscript> {
  return rest<ChatTranscript>("GET", `/api/chat/sessions/${sessionId}`);
}

// ------------------------------------------------------- REST (via FastAPI)

async function rest<T>(method: string, path: string, body?: unknown): Promise<T> {
  let resp: Response;
  try {
    resp = await fetch(`${API_URL}${path}`, {
      method,
      headers: { "Content-Type": "application/json", Authorization: await authHeader() },
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw new ApiError(0, STATUS_MESSAGES[0]);
  }
  if (!resp.ok) {
    // An expired/invalid session is handled globally: drop the dead token and
    // let the shell route to /login instead of leaving empty pages behind.
    if (resp.status === 401) noteUnauthorized();
    throw new ApiError(resp.status, await errorMessageFor(resp));
  }
  return (await resp.json()) as T;
}

/** Saved agent itineraries, newest first. */
export function listPlans(): Promise<PlanRow[]> {
  return rest<PlanRow[]>("GET", "/api/plans");
}

let prefetchingTrips = false;

async function prepareTripsOffline(trips: TripRow[]): Promise<void> {
  if (prefetchingTrips) return;
  prefetchingTrips = true;
  try {
    // Bound work on large accounts, and avoid a burst of 40 API calls.
    for (const trip of trips.slice(0, 20)) {
      try {
        await Promise.all([fetchTripDetail(trip.id), fetchRoutePlan(trip.id)]);
      } catch {
        // A single unavailable trip must not block the rest of the snapshot.
      }
    }
  } finally {
    prefetchingTrips = false;
  }
}

export async function fetchTrips(): Promise<TripRow[]> {
  const trips = await rest<TripRow[]>("GET", "/api/trips");
  cacheTrips(trips);
  void prepareTripsOffline(trips);
  return trips;
}

export async function fetchTripDetail(tripId: string): Promise<TripDetail> {
  const detail = await rest<TripDetail>("GET", `/api/trips/${tripId}`);
  cacheDetail(detail);
  return detail;
}

export async function apiAddTripMember(tripId: string, email: string): Promise<void> {
  await rest("POST", `/api/trips/${tripId}/members`, { email });
}

export async function apiRemoveTripMember(tripId: string, memberUserId: string): Promise<void> {
  await rest("DELETE", `/api/trips/${tripId}/members/${memberUserId}`);
}

export async function apiCreateTripInvite(tripId: string): Promise<TripInvite> {
  return rest<TripInvite>("POST", `/api/trips/${tripId}/invite`);
}

export interface TripInvitePreview {
  invite_id: string;
  trip_id: string;
  code: string;
  title: string;
  destination: string | null;
  owner_email: string;
  response_status: "accepted" | "declined" | null;
}

export async function apiPreviewTripInvite(code: string): Promise<TripInvitePreview> {
  return rest<TripInvitePreview>("GET", `/api/trip-invites/${encodeURIComponent(code)}`);
}

export async function apiRespondTripInvite(
  code: string,
  accept: boolean
): Promise<{ trip_id: string; status: "accepted" | "declined" }> {
  return rest("POST", `/api/trip-invites/${encodeURIComponent(code)}/respond`, { accept });
}

export async function apiCreatePoll(
  tripId: string,
  input: {
    title: string;
    kind: "destination" | "itinerary";
    options: { label: string; plan_id?: string | null }[];
  }
): Promise<TripPoll> {
  return rest<TripPoll>("POST", `/api/trips/${tripId}/polls`, input);
}

export async function apiVotePoll(pollId: string, optionId: string): Promise<TripPoll> {
  return rest<TripPoll>("POST", `/api/polls/${pollId}/vote`, { option_id: optionId });
}

export async function apiClosePoll(pollId: string, optionId: string): Promise<TripPoll> {
  return rest<TripPoll>("POST", `/api/polls/${pollId}/close`, { option_id: optionId });
}

export async function apiFinalizeTripPlan(tripId: string, planId: string): Promise<PlanRow> {
  return rest<PlanRow>("POST", `/api/trips/${tripId}/plans/${planId}/finalize`);
}

export async function apiCreateTrip(input: {
  title: string;
  destination?: string | null;
  status?: string;
  start_date?: string | null;
  end_date?: string | null;
  budget?: number | null;
  notes?: string | null;
}): Promise<TripRow> {
  try {
    return await rest<TripRow>("POST", "/api/trips", input);
  } catch (err) {
    if (!navigator.onLine) {
      enqueueOffline({ label: `Tạo chuyến đi "${input.title}"`, method: "POST", path: "/trips", body: input });
      throw new OfflineQueuedError();
    }
    throw err;
  }
}

export async function apiUpdateTrip(tripId: string, patch: Partial<TripRow>): Promise<TripRow> {
  try {
    const trip = await rest<TripRow>("PATCH", `/api/trips/${tripId}`, patch);
    patchCachedTrip(tripId, trip);
    return trip;
  } catch (err) {
    if (!navigator.onLine) {
      enqueueOffline({
        label: "Cập nhật chuyến đi",
        method: "PATCH",
        path: `/trips/${tripId}`,
        body: patch,
      });
      patchCachedTrip(tripId, patch);
      throw new OfflineQueuedError();
    }
    throw err;
  }
}

export async function apiDeleteTrip(tripId: string): Promise<void> {
  try {
    await rest<unknown>("DELETE", `/api/trips/${tripId}`);
  } catch (err) {
    if (!navigator.onLine) {
      enqueueOffline({ label: "Xóa chuyến đi", method: "DELETE", path: `/trips/${tripId}` });
      throw new OfflineQueuedError();
    }
    throw err;
  }
}

export async function apiToggleFollow(trip: TripRow): Promise<TripRow> {
  return apiUpdateTrip(trip.id, { followed: !trip.followed });
}

export async function apiAddExpense(
  tripId: string,
  input: {
    location: string;
    description: string;
    amount: number;
    category: string;
    spent_at?: string | null;
    payer_user_id: string;
    participant_user_ids: string[];
  }
): Promise<ExpenseRow> {
  const request = { ...input, id: crypto.randomUUID() };
  try {
    return await rest<ExpenseRow>("POST", `/api/trips/${tripId}/expenses`, request);
  } catch (err) {
    if (err instanceof ApiError && err.status === 0) {
      enqueueOffline({
        label: `Thêm chi phí ${input.amount} ₫`,
        method: "POST",
        path: `/trips/${tripId}/expenses`,
        body: request,
      });
      throw new OfflineQueuedError();
    }
    throw err;
  }
}

export async function apiUpdateExpense(
  expenseId: string,
  patch: Partial<Pick<ExpenseRow, "location" | "description" | "amount" | "category" | "spent_at" | "payer_user_id" | "participant_user_ids">>
): Promise<ExpenseRow> {
  try {
    return await rest<ExpenseRow>("PATCH", `/api/expenses/${expenseId}`, patch);
  } catch (err) {
    if (err instanceof ApiError && err.status === 0) {
      enqueueOffline({
        label: "Cập nhật ghi chú chi phí",
        method: "PATCH",
        path: `/expenses/${expenseId}`,
        body: patch,
      });
      throw new OfflineQueuedError();
    }
    throw err;
  }
}

export async function apiDeleteExpense(expenseId: string): Promise<void> {
  try {
    await rest<unknown>("DELETE", `/api/expenses/${expenseId}`);
  } catch (err) {
    if (err instanceof ApiError && err.status === 0) {
      enqueueOffline({ label: "Xóa ghi chú chi phí", method: "DELETE", path: `/expenses/${expenseId}` });
      throw new OfflineQueuedError();
    }
    throw err;
  }
}

// -------------------------------------------------------- manual route plans

/** Body of PUT /api/trips/{id}/route-plan: the server owns id/user_id/trip_id. */
export type RoutePlanInput = Omit<RoutePlan, "id" | "user_id" | "trip_id">;

/** The route the user drew on /planner, or null if they have not yet. */
export async function fetchRoutePlan(tripId: string): Promise<RoutePlan | null> {
  try {
    const plan = await rest<RoutePlan | null>("GET", `/api/trips/${tripId}/route-plan`);
    cacheRoutePlan(tripId, plan);
    return plan;
  } catch (err) {
    if (err instanceof ApiError && err.status === 0) return cachedRoutePlan(tripId);
    throw err;
  }
}

export async function saveRoutePlan(
  tripId: string,
  plan: RoutePlanInput
): Promise<RoutePlan> {
  try {
    const saved = await rest<RoutePlan>("PUT", `/api/trips/${tripId}/route-plan`, plan);
    cacheRoutePlan(tripId, saved);
    return saved;
  } catch (err) {
    if (!navigator.onLine) {
      enqueueOffline({
        label: `Lưu lộ trình (${plan.stops.length} điểm)`,
        method: "PUT",
        path: `/trips/${tripId}/route-plan`,
        body: plan,
      });
      throw new OfflineQueuedError();
    }
    throw err;
  }
}

export async function deleteRoutePlan(tripId: string): Promise<void> {
  await rest<unknown>("DELETE", `/api/trips/${tripId}/route-plan`);
}

export class OfflineQueuedError extends Error {
  constructor() {
    super("Đã lưu ngoại tuyến - sẽ đồng bộ khi có mạng trở lại.");
    this.name = "OfflineQueuedError";
  }
}

export { flushOutbox, loadOutbox, removeOffline };

// ------------------------------------------------------- place metadata (admin)

/** Admin-curated images/tags/description for catalog places, keyed by place
 *  id. Only ids that actually have metadata come back. */
export async function fetchPlacesMeta(
  ids: string[]
): Promise<Record<string, PlaceMeta>> {
  if (ids.length === 0) return {};
  const data = await rest<{ meta: Record<string, PlaceMeta> }>(
    "GET",
    `/api/places/meta?ids=${encodeURIComponent(ids.slice(0, 300).join(","))}`
  );
  return data.meta;
}

export interface TagCount {
  tag: string;
  count: number;
}

/** Distinct admin tags - the destination picker's extra filter chips. */
export function fetchPlaceTags(): Promise<TagCount[]> {
  return rest<{ tags: TagCount[] }>("GET", "/api/places/tags").then((d) => d.tags);
}

/** Catalog places carrying an admin tag, optionally name-filtered. */
export function fetchPlacesByTag(
  tag: string,
  q = "",
  limit = 30
): Promise<Place[]> {
  const params = new URLSearchParams({ tag, q, limit: String(limit) });
  return rest<{ places: Place[] }>("GET", `/api/places/by-tag?${params}`).then(
    (d) => d.places
  );
}

export function fetchPlacesManifest(): Promise<PlacesManifest> {
  return rest<PlacesManifest>("GET", "/api/places/manifest");
}

// ------------------------------------------------------------ image policy

export interface PlaceSettings {
  require_images: boolean;
}

/** Admin-controlled place policy (see the /admin toggle). */
export function fetchPlaceSettings(): Promise<PlaceSettings> {
  return rest<PlaceSettings>("GET", "/api/places/settings");
}

/** Ids of places that can show at least one photo (dataset or curated). */
export async function fetchPlacesWithImages(): Promise<Set<string>> {
  const data = await rest<{ ids: string[] }>("GET", "/api/places/with-images");
  return new Set(data.ids);
}

/** Local businesses/attractions added by an admin after the static crawl. */
export async function fetchCustomPlaces(): Promise<Place[]> {
  const data = await rest<{ places: Place[] }>("GET", "/api/places/custom");
  return data.places;
}

// ------------------------------------------------------------- admin only

export interface AdminPlaceListParams {
  q?: string;
  province?: string;
  kind?: string;
  tag?: string;
  limit?: number;
}

export async function adminListPlaces(
  params: AdminPlaceListParams
): Promise<AdminPlaceRow[]> {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value) search.set(key, String(value));
  }
  const data = await rest<{ places: AdminPlaceRow[] }>(
    "GET",
    `/api/admin/places?${search}`
  );
  return data.places;
}

export function adminSavePlaceMeta(
  placeId: string,
  meta: PlaceMeta
): Promise<PlaceMeta> {
  return rest<{ meta: PlaceMeta }>(
    "PUT",
    `/api/admin/places/${encodeURIComponent(placeId)}/meta`,
    meta
  ).then((d) => d.meta);
}

export function adminCreatePlace(input: {
  name: string;
  address: string;
  province_id: string;
  kind: string;
  lat: number;
  lon: number;
  description?: string;
}): Promise<AdminPlaceRow> {
  return rest<AdminPlaceRow>("POST", "/api/admin/places", input);
}

export function adminGeocodePlace(input: {
  address: string;
  province_id: string;
  area?: string;
  ward?: string;
}): Promise<{ lat: number; lon: number; display_name: string; precision: "exact" | "street" | "ward" | "area" }> {
  return rest<{ lat: number; lon: number; display_name: string; precision: "exact" | "street" | "ward" | "area" }>(
    "POST",
    "/api/admin/place-geocode",
    input
  );
}

export interface AdministrativeOption {
  code: number;
  name: string;
}

export function adminListAreas(provinceId: string): Promise<AdministrativeOption[]> {
  return rest<{ areas: AdministrativeOption[] }>(
    "GET",
    `/api/admin/administrative-areas?province_id=${encodeURIComponent(provinceId)}`
  ).then((data) => data.areas);
}

export function adminListWards(
  areaCode: number,
  provinceId: string
): Promise<AdministrativeOption[]> {
  return rest<{ wards: AdministrativeOption[] }>(
    "GET",
    `/api/admin/administrative-wards?area_code=${areaCode}&province_id=${encodeURIComponent(provinceId)}`
  ).then((data) => data.wards);
}

export async function adminUploadPlaceImage(file: File): Promise<string> {
  const form = new FormData();
  form.append("image", file);
  let response: Response;
  try {
    response = await fetch(`${API_URL}/api/admin/place-images`, {
      method: "POST",
      headers: { Authorization: await authHeader() },
      body: form,
    });
  } catch {
    throw new ApiError(0, STATUS_MESSAGES[0]);
  }
  if (response.status === 401) noteUnauthorized();
  if (!response.ok) throw new ApiError(response.status, await errorMessageFor(response));
  return ((await response.json()) as { url: string }).url;
}

/** Flip an app-wide place policy setting (admin only). */
export function adminSavePlaceSettings(
  settings: PlaceSettings
): Promise<PlaceSettings> {
  return rest<PlaceSettings>("PUT", "/api/admin/settings", settings);
}
