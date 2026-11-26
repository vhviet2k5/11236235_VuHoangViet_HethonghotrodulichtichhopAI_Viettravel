/** Offline places catalog backed by IndexedDB.
 *
 * The dataset is a few megabytes, well past what localStorage (used by
 * offline.ts for trips) can hold, and it must survive a reload so the planner
 * works with no network. Written against the raw IndexedDB API rather than a
 * wrapper to keep the dependency list as short as the rest of this app's.
 *
 * The files come from scripts/build_places_dataset.py, served statically out
 * of web/public/data/places.
 */

import { normalizeText } from "./geo";
import type { CompactPlace, Place, PlacesManifest, Province } from "./types";

const DB_NAME = "viettravel_places";
const DB_VERSION = 1;
const STORE_META = "meta";
const STORE_PLACES = "places";
const STORE_PROVINCES = "provinces";

const DATA_BASE = `${import.meta.env.BASE_URL ?? "/"}data/places`.replace(/\/{2,}/g, "/");

/** Rows per write transaction. Large enough to be fast, small enough that the
 *  progress bar moves and the main thread is not blocked for seconds. */
const CHUNK = 500;

export interface CatalogProgress {
  phase: "idle" | "checking" | "downloading" | "storing" | "ready" | "error";
  loaded: number;
  total: number;
  message?: string;
}

export class CatalogError extends Error {}

let dbPromise: Promise<IDBDatabase> | null = null;

function openDb(): Promise<IDBDatabase> {
  if (dbPromise) return dbPromise;
  dbPromise = new Promise((resolve, reject) => {
    const request = indexedDB.open(DB_NAME, DB_VERSION);
    request.onupgradeneeded = () => {
      const db = request.result;
      if (!db.objectStoreNames.contains(STORE_META)) db.createObjectStore(STORE_META);
      // No secondary indexes: the whole catalog is read into memory once
      // (see useOfflinePlaces) and searched there, so indexes would only cost
      // write time.
      if (!db.objectStoreNames.contains(STORE_PLACES)) {
        db.createObjectStore(STORE_PLACES, { keyPath: "id" });
      }
      if (!db.objectStoreNames.contains(STORE_PROVINCES)) {
        db.createObjectStore(STORE_PROVINCES, { keyPath: "id" });
      }
    };
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error ?? new CatalogError("Cannot open IndexedDB"));
  });
  return dbPromise;
}

function promisify<T>(request: IDBRequest<T>): Promise<T> {
  return new Promise((resolve, reject) => {
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
}

function txDone(tx: IDBTransaction): Promise<void> {
  return new Promise((resolve, reject) => {
    tx.oncomplete = () => resolve();
    tx.onerror = () => reject(tx.error);
    tx.onabort = () => reject(tx.error);
  });
}

async function getMeta<T>(key: string): Promise<T | undefined> {
  const db = await openDb();
  return promisify(db.transaction(STORE_META, "readonly").objectStore(STORE_META).get(key)) as
    Promise<T | undefined>;
}

async function setMeta(key: string, value: unknown): Promise<void> {
  const db = await openDb();
  const tx = db.transaction(STORE_META, "readwrite");
  tx.objectStore(STORE_META).put(value, key);
  await txDone(tx);
}

function expand(row: CompactPlace): Place {
  return {
    id: row.id,
    name: row.n,
    name_norm: row.na,
    province_id: row.p,
    lat: row.lat,
    lon: row.lon,
    kind: row.k,
    popularity: row.s,
  };
}

async function fetchJson<T>(path: string): Promise<T> {
  const resp = await fetch(`${DATA_BASE}/${path}`, { cache: "no-cache" });
  // nginx/Vite answer a missing dataset file with the SPA's index.html and
  // HTTP 200, so ok alone proves nothing - parsing that HTML surfaces as the
  // cryptic "Unexpected token '<'" instead of the actionable message below.
  const isJson = (resp.headers.get("content-type") ?? "").includes("json");
  if (!resp.ok || !isJson) {
    throw new CatalogError(
      resp.status === 404
        ? `Chưa có dữ liệu địa điểm (${path}). Chạy scripts/build_places_dataset.py.`
        : `Không tải được ${path} (HTTP ${resp.status}).`
    );
  }
  return (await resp.json()) as T;
}

/** Download the catalog if the stored version differs from the served one.
 *
 * Safe to call on every mount: when the version matches it does a single
 * conditional fetch of the small manifest and returns.
 */
export async function ensureCatalog(
  onProgress?: (p: CatalogProgress) => void
): Promise<PlacesManifest> {
  const report = (p: CatalogProgress) => onProgress?.(p);
  report({ phase: "checking", loaded: 0, total: 0 });

  const manifest = await fetchJson<PlacesManifest>("index.json");
  const storedVersion = await getMeta<string>("version");

  if (storedVersion === manifest.version && (await countPlaces()) > 0) {
    report({ phase: "ready", loaded: manifest.counts.places, total: manifest.counts.places });
    return manifest;
  }

  report({ phase: "downloading", loaded: 0, total: manifest.counts.places });
  const compact = await fetchJson<CompactPlace[]>("places.min.json");

  const db = await openDb();
  // A version change can drop or rename places, so replace rather than merge.
  const clearTx = db.transaction([STORE_PLACES, STORE_PROVINCES], "readwrite");
  clearTx.objectStore(STORE_PLACES).clear();
  clearTx.objectStore(STORE_PROVINCES).clear();
  await txDone(clearTx);

  for (let i = 0; i < compact.length; i += CHUNK) {
    const tx = db.transaction(STORE_PLACES, "readwrite");
    const store = tx.objectStore(STORE_PLACES);
    for (const row of compact.slice(i, i + CHUNK)) store.put(expand(row));
    await txDone(tx);
    report({
      phase: "storing",
      loaded: Math.min(i + CHUNK, compact.length),
      total: compact.length,
    });
  }

  const provTx = db.transaction(STORE_PROVINCES, "readwrite");
  const provStore = provTx.objectStore(STORE_PROVINCES);
  for (const province of manifest.provinces) provStore.put(province);
  await txDone(provTx);

  await setMeta("version", manifest.version);
  await setMeta("manifest", manifest);
  report({ phase: "ready", loaded: compact.length, total: compact.length });
  return manifest;
}

async function countPlaces(): Promise<number> {
  const db = await openDb();
  return promisify(db.transaction(STORE_PLACES, "readonly").objectStore(STORE_PLACES).count());
}

export async function allProvinces(): Promise<Province[]> {
  const db = await openDb();
  return promisify(
    db.transaction(STORE_PROVINCES, "readonly").objectStore(STORE_PROVINCES).getAll()
  ) as Promise<Province[]>;
}

export async function allPlaces(): Promise<Place[]> {
  const db = await openDb();
  return promisify(
    db.transaction(STORE_PLACES, "readonly").objectStore(STORE_PLACES).getAll()
  ) as Promise<Place[]>;
}

// --------------------------------------------------------------------- search

export interface SearchHit {
  kind: "place" | "province";
  id: string;
  name: string;
  subtitle: string;
  lat: number;
  lon: number;
  place?: Place;
  province?: Province;
  score: number;
}

/** Rank places and provinces against a diacritic-insensitive query.
 *
 * Provinces are matched through their aliases too, so pre-2025-merger names
 * ("Bình Thuận") and famous destinations ("Sapa") still resolve.
 */
export function rankSearch(
  query: string,
  places: Place[],
  provinces: Province[],
  limit = 20
): SearchHit[] {
  const needle = normalizeText(query);
  if (!needle) return [];

  const byId = new Map(provinces.map((p) => [p.id, p]));
  const hits: SearchHit[] = [];

  for (const province of provinces) {
    if (province.lat === null || province.lon === null) continue;
    const canonical = bestNameScore(needle, [province.name, province.name_en]);
    const alias = bestNameScore(needle, province.aliases);
    const score = Math.max(canonical ?? -1, alias ?? -1);
    if (score < 0) continue;
    hits.push({
      kind: "province",
      id: province.id,
      name: province.name,
      subtitle: `${province.place_count} địa điểm`,
      lat: province.lat,
      lon: province.lon,
      province,
      // A province named outright ("Đà Nẵng") should offer the whole area
      // before any single pin. A match through an alias gets no such boost, so
      // typing an exact place name ("Vịnh Hạ Long") still surfaces that place
      // first even though it is also an alias of Quảng Ninh.
      score: canonical !== null && canonical >= score ? score + 40 : score,
    });
  }

  for (const place of places) {
    const nameMatch = nameScore(needle, place.name_norm);
    const addressMatch = place.address
      ? nameScore(needle, normalizeText(place.address))
      : null;
    const score = nameMatch ?? (addressMatch === null ? null : addressMatch - 80);
    if (score === null) continue;
    hits.push({
      kind: "place",
      id: place.id,
      name: place.name,
      subtitle: place.address || byId.get(place.province_id)?.name || place.province_id,
      lat: place.lat,
      lon: place.lon,
      place,
      score: score + place.popularity / 10,
    });
  }

  hits.sort((a, b) => b.score - a.score);
  return hits.slice(0, limit);
}

function bestNameScore(needle: string, candidates: string[]): number | null {
  let best: number | null = null;
  for (const candidate of candidates) {
    const score = nameScore(needle, normalizeText(candidate));
    if (score !== null && (best === null || score > best)) best = score;
  }
  return best;
}

/** Mirrors `_name_score` in viettravel/places/catalog.py - keep in sync.
 *
 * Matching is word-aware: a raw substring test ranks "Đồi cát bay Mũi Né" as
 * highly for "cat ba" as "Ga Cát Bà", because "cat ba" sits inside "cat bay".
 * The lowest tier keeps plain substrings so a partial word still finds things.
 */
function nameScore(needle: string, nameNorm: string): number | null {
  if (!nameNorm) return null;
  if (nameNorm === needle) return 1000;

  const padded = ` ${nameNorm} `;
  if (nameNorm.startsWith(`${needle} `)) return 500;
  if (padded.includes(` ${needle} `)) return 250;
  const words = needle.split(" ");
  if (words.length > 1 && words.every((w) => padded.includes(` ${w} `))) return 120;
  if (nameNorm.includes(needle)) return 60;
  return null;
}
