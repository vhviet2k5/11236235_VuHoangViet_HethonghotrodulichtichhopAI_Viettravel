/** User-scoped, durable trip snapshot. Road geometry is stored in IndexedDB
 * because a full route can exceed the browser's localStorage quota. */
import { offlineUserId } from "./auth";
import { fetchRoutePlan, fetchTripDetail } from "./api";
import { cachedTrips, cacheTrips } from "./offline";
import { fetchRoute } from "./routing";
import type { RoutePlan, RouteResult, TripDetail } from "./types";

export interface OfflineTrip {
  detail: TripDetail;
  routePlan: RoutePlan | null;
  dayRoutes: Record<string, RouteResult>;
  savedAt: number;
  finalizedPlanId: string | null;
}

const DB_NAME = "viettravel-offline-trips";
const STORE = "trips";
const pending = new Map<string, Promise<OfflineTrip>>();

function keyFor(tripId: string): string {
  const userId = offlineUserId();
  if (!userId) throw new Error("Hãy đăng nhập khi có mạng trước khi lưu chuyến đi offline.");
  return `${userId}:${tripId}`;
}

function openDb(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open(DB_NAME, 1);
    request.onupgradeneeded = () => request.result.createObjectStore(STORE);
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
}

export async function readOfflineTrip(tripId: string): Promise<OfflineTrip | null> {
  const key = keyFor(tripId);
  const db = await openDb();
  try {
    return await new Promise((resolve, reject) => {
      const request = db.transaction(STORE, "readonly").objectStore(STORE).get(key);
      request.onsuccess = () => resolve((request.result as OfflineTrip | undefined) ?? null);
      request.onerror = () => reject(request.error);
    });
  } finally {
    db.close();
  }
}

async function writeOfflineTrip(tripId: string, snapshot: OfflineTrip): Promise<void> {
  const key = keyFor(tripId);
  const db = await openDb();
  try {
    await new Promise<void>((resolve, reject) => {
      const transaction = db.transaction(STORE, "readwrite");
      transaction.objectStore(STORE).put(snapshot, key);
      transaction.oncomplete = () => resolve();
      transaction.onerror = () => reject(transaction.error);
      transaction.onabort = () => reject(transaction.error);
    });
  } finally {
    db.close();
  }
}

/** Download the finalized itinerary and road geometry before connectivity is lost. */
export function saveTripOffline(tripId: string): Promise<OfflineTrip> {
  const key = keyFor(tripId);
  const running = pending.get(key);
  if (running) return running;
  const work = (async () => {
    const [detail, routePlan] = await Promise.all([fetchTripDetail(tripId), fetchRoutePlan(tripId)]);
    if (!detail.latest_plan && !routePlan) {
      throw new Error("Chuyến đi chưa có lịch trình đã chốt hoặc lộ trình trên bản đồ.");
    }
    const dayRoutes: Record<string, RouteResult> = {};
    for (const [index, day] of (detail.latest_plan?.days ?? []).entries()) {
      const points = day.stops
        .filter((stop) => stop.lat != null && stop.lon != null)
        .map((stop) => ({ name: stop.name, lat: stop.lat as number, lon: stop.lon as number }));
      if (points.length >= 2) dayRoutes[String(index)] = await fetchRoute(points);
    }
    const snapshot: OfflineTrip = {
      detail, routePlan, dayRoutes, savedAt: Date.now(),
      finalizedPlanId: detail.trip.final_plan_id,
    };
    await writeOfflineTrip(tripId, snapshot);
    const trips = cachedTrips();
    cacheTrips(trips.some((trip) => trip.id === tripId)
      ? trips.map((trip) => trip.id === tripId ? detail.trip : trip)
      : [detail.trip, ...trips]);
    return snapshot;
  })();
  pending.set(key, work);
  void work.finally(() => pending.delete(key)).catch(() => {});
  return work;
}
