"""Build the offline Vietnam places dataset from OpenStreetMap.

Reads the curated province seed (`data/seed/provinces.json`), sweeps Overpass
once per province, then writes the generated catalog to
`src/viettravel/data/places/` and mirrors it into `web/public/data/places/`
so Vite can serve it statically.

    python scripts/build_places_dataset.py --bootstrap-seed      # fill province lat/lon/bbox
    python scripts/build_places_dataset.py                       # full crawl
    python scripts/build_places_dataset.py --provinces quang-ninh,da-nang
    python scripts/build_places_dataset.py --resume              # skip finished provinces

The public Overpass instance is a shared, rate-limited resource: requests are
sequential, spaced by --sleep, retried with backoff, and every province is
checkpointed so an interrupted run can pick up where it stopped.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

import httpx

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))

# Vietnamese place names are unprintable on a cp1252 Windows console otherwise.
# line_buffering matters as much: this run takes the better part of an hour, and
# block-buffered stdout would show nothing until it finished.
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)

from viettravel.places.geo import haversine_km, normalize_text  # noqa: E402

SEED_PATH = REPO_ROOT / "data" / "seed" / "provinces.json"
OUT_DIR = REPO_ROOT / "src" / "viettravel" / "data" / "places"
WEB_OUT_DIR = REPO_ROOT / "web" / "public" / "data" / "places"
CHECKPOINT_DIR = REPO_ROOT / ".cache" / "places_crawl"

# Retries rotate through these. An endpoint qualifies only if it (a) holds
# global data and (b) supports `area(...)` queries.
#
# Verify a candidate by running an actual Vietnam area query and checking the
# element COUNT - not that the response parses, and not that it contains the
# string "elements". overpass.osm.ch answers 200 with an empty element list for
# anything outside Switzerland, which looks identical to success and silently
# wastes a retry on every request.
#
# Checked 2026-08-27: kumi.systems 500s, private.coffee 502s, osm.jp does not
# resolve, osm.ch is Switzerland-only.
OVERPASS_ENDPOINTS = [
    "https://overpass-api.de/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
]
NOMINATIM = "https://nominatim.openstreetmap.org/search"
USER_AGENT = "VietTravelCLI/0.1 (offline places dataset build)"

# OSM tag -> our own coarse `kind` vocabulary. The frontend colours markers and
# the agent filters searches by these, so keep the list short and stable.
TOURISM_KINDS = {
    "attraction": "attraction",
    "viewpoint": "viewpoint",
    "museum": "museum",
    "gallery": "museum",
    "theme_park": "theme_park",
    "zoo": "theme_park",
    "aquarium": "theme_park",
    "artwork": "artwork",
    "beach_resort": "beach",
}
NATURAL_KINDS = {
    "beach": "beach",
    "waterfall": "waterfall",
    "peak": "mountain",
    "cave_entrance": "cave",
    "hot_spring": "hot_spring",
}

TOURISM_RE = "|".join(TOURISM_KINDS)
HISTORIC_RE = "monument|memorial|castle|ruins|archaeological_site|temple|city_gate|fort|citadel"
NATURAL_RE = "|".join(NATURAL_KINDS)


# --------------------------------------------------------------- HTTP helpers


def _overpass(
    query: str, sleep: float, retries: int = 5, expect_elements: bool = False
) -> dict[str, Any]:
    """POST an Overpass QL query, rotating endpoints and backing off on failure.

    `expect_elements` treats an empty result as a failure worth retrying. The
    public instances sometimes shed load by answering 200 with no elements and
    no `remark`, which would otherwise be recorded as "this province has no
    tourist attractions".
    """
    last_error: Exception | None = None
    for attempt in range(retries):
        endpoint = OVERPASS_ENDPOINTS[attempt % len(OVERPASS_ENDPOINTS)]
        try:
            with httpx.Client(timeout=240, headers={"User-Agent": USER_AGENT}) as client:
                resp = client.post(endpoint, data={"data": query})
            if resp.status_code in (429, 502, 503, 504):
                raise httpx.HTTPStatusError(
                    f"{resp.status_code} from {endpoint}", request=resp.request, response=resp
                )
            resp.raise_for_status()
            data = resp.json()

            # Overpass signals a server-side timeout or memory exhaustion with
            # HTTP 200 plus a `remark`, and an empty element list. Without this
            # check a province is silently recorded as "crawled, 0 places".
            remark = data.get("remark", "")
            if remark and any(w in remark.lower() for w in ("error", "timed out", "exceeded")):
                raise RuntimeError(f"Overpass remark from {endpoint}: {remark.strip()[:160]}")
            if expect_elements and not data.get("elements"):
                raise RuntimeError(f"Overpass returned no elements from {endpoint}")
            return data
        except Exception as exc:  # noqa: BLE001 - any failure is worth retrying
            last_error = exc
            # Cap the backoff: area queries over big provinces 504 often, and
            # retries usually do succeed, so waiting minutes helps nobody.
            backoff = min(sleep * (2 ** attempt), 60.0)
            print(f"    retry {attempt + 1}/{retries} after {backoff:.0f}s ({exc})")
            time.sleep(backoff)
    raise RuntimeError(f"Overpass failed after {retries} attempts: {last_error}")


# A provincial unit is never smaller than this, so anything tighter means
# Nominatim matched a hotel or a street rather than the boundary.
MIN_BBOX_SPAN_DEG = 0.15
# Khánh Hòa's official boundary reaches the Spratlys, ~6 degrees east of the
# mainland. Querying that box would ask Overpass for most of the South China
# Sea for no POIs, so oversized boxes are clamped around the centroid.
MAX_BBOX_SPAN_DEG = 5.0


def _nominatim_lookup(query: str) -> dict[str, Any] | None:
    """Geocode a province and return its centre plus administrative bounding box.

    Asks for several candidates and keeps the largest administrative boundary:
    a bare province name often also matches a company or a hotel of the same
    name, and those come back with a metre-wide bbox.
    """
    params = {
        "q": query,
        "format": "json",
        "limit": 10,
        "accept-language": "vi",
        "countrycodes": "vn",
    }
    with httpx.Client(timeout=30, headers={"User-Agent": USER_AGENT}) as client:
        resp = client.get(NOMINATIM, params=params)
        resp.raise_for_status()
        results = resp.json()

    best: tuple[float, dict[str, Any]] | None = None
    for r in results:
        # Nominatim boundingbox is [south, north, west, east]; we store
        # [min_lon, min_lat, max_lon, max_lat] to match GeoJSON conventions.
        south, north, west, east = (float(v) for v in r["boundingbox"])
        span = min(north - south, east - west)
        if span < MIN_BBOX_SPAN_DEG:
            continue
        if r.get("class") != "boundary" or r.get("type") != "administrative":
            continue
        area = (north - south) * (east - west)
        if best is None or area > best[0]:
            lat, lon = float(r["lat"]), float(r["lon"])
            best = (area, {
                "lat": lat,
                "lon": lon,
                "bbox": _clamp_bbox([west, south, east, north], lat, lon),
            })
    return best[1] if best else None


def _clamp_bbox(bbox: list[float], lat: float, lon: float) -> list[float]:
    """Shrink an implausibly wide bbox towards the administrative centre.

    Anchoring on the centre point rather than the bbox midpoint matters: Khánh
    Hòa's boundary reaches the Spratlys, so its bbox midpoint sits offshore and
    a naive clamp would cut the mainland (and Nha Trang) out of the box.
    """
    west, south, east, north = bbox
    half = MAX_BBOX_SPAN_DEG / 2
    if east - west > MAX_BBOX_SPAN_DEG:
        west, east = max(west, lon - half), min(east, lon + half)
    if north - south > MAX_BBOX_SPAN_DEG:
        south, north = max(south, lat - half), min(north, lat + half)
    return [round(west, 6), round(south, 6), round(east, 6), round(north, 6)]


# ------------------------------------------------------------------ crawling


def _scope(province: dict[str, Any]) -> tuple[str, str]:
    """`(preamble, filter)` restricting a query to one province.

    Prefers the province's real administrative boundary. Vietnamese province
    bounding boxes overlap heavily - a bbox crawl assigned Hạ Long Bay to four
    different provinces - so a box is only a fallback for a province whose OSM
    relation we could not resolve.
    """
    relation_id = province.get("osm_relation_id")
    if relation_id:
        # Overpass area ids are the relation id offset by 3600000000.
        return f"area({3600000000 + int(relation_id)})->.prov;", "(area.prov)"
    west, south, east, north = province["bbox"]
    return "", f"({south},{west},{north},{east})"


def _places_query(province: dict[str, Any]) -> str:
    pre, f = _scope(province)
    return f"""
    [out:json][timeout:240];
    {pre}
    (
      node["tourism"~"^({TOURISM_RE})$"]{f};
      way["tourism"~"^({TOURISM_RE})$"]{f};
      node["historic"~"^({HISTORIC_RE})$"]{f};
      way["historic"~"^({HISTORIC_RE})$"]{f};
      node["natural"~"^({NATURAL_RE})$"]{f};
      way["natural"~"^(beach|waterfall|peak|hot_spring)$"]{f};
      way["leisure"="park"]["name"]{f};
      node["amenity"="place_of_worship"]["wikidata"]{f};
      way["amenity"="place_of_worship"]["wikidata"]{f};
    );
    out center;
    """


def _cities_query(province: dict[str, Any]) -> str:
    pre, f = _scope(province)
    return f"""
    [out:json][timeout:120];
    {pre}
    (
      node["place"~"^(city|town)$"]["name"]{f};
    );
    out center;
    """


def _element_coords(el: dict[str, Any]) -> tuple[float, float] | None:
    lat = el.get("lat") or (el.get("center") or {}).get("lat")
    lon = el.get("lon") or (el.get("center") or {}).get("lon")
    if lat is None or lon is None:
        return None
    return float(lat), float(lon)


def _classify(tags: dict[str, str]) -> str:
    if tags.get("tourism") in TOURISM_KINDS:
        return TOURISM_KINDS[tags["tourism"]]
    if tags.get("natural") in NATURAL_KINDS:
        return NATURAL_KINDS[tags["natural"]]
    if tags.get("historic"):
        return "historic"
    if tags.get("leisure") == "park":
        return "park"
    if tags.get("amenity") == "place_of_worship":
        return "religious"
    return "attraction"


def _popularity(tags: dict[str, str]) -> int:
    """0-100 confidence that a place is actually worth showing a traveller.

    OSM has no popularity field, so this leans on the editorial effort other
    mappers already spent: a place with a Wikidata id and a Wikipedia article
    is one somebody cared about.
    """
    score = 0
    if tags.get("wikidata"):
        score += 40
    if any(k.startswith("wikipedia") for k in tags):
        score += 15
    if tags.get("website") or tags.get("contact:website"):
        score += 10
    if tags.get("image") or tags.get("wikimedia_commons"):
        score += 10
    if tags.get("name:en"):
        score += 10
    if tags.get("tourism") == "attraction":
        score += 15
    if tags.get("heritage") or tags.get("heritage:operator") or tags.get("whc:criteria"):
        score += 10
    if tags.get("description") or tags.get("opening_hours"):
        score += 5
    return min(score, 100)


def _categories(tags: dict[str, str]) -> list[str]:
    out: list[str] = []
    if tags.get("heritage:operator", "").lower() == "whc" or tags.get("whc:criteria"):
        out.append("unesco")
    elif tags.get("heritage"):
        out.append("heritage")
    if tags.get("tourism"):
        out.append(tags["tourism"])
    if tags.get("natural"):
        out.append(tags["natural"])
    if tags.get("historic"):
        out.append(tags["historic"])
    return sorted(set(out))


KEPT_TAGS = (
    "tourism", "historic", "natural", "leisure", "amenity", "heritage",
    "wikidata", "opening_hours", "ele",
)


def _to_place(el: dict[str, Any], province_id: str) -> dict[str, Any] | None:
    tags = el.get("tags", {})
    name = tags.get("name") or tags.get("name:vi")
    coords = _element_coords(el)
    if not name or not coords:
        return None
    lat, lon = coords
    return {
        "id": f"osm:{el['type']}:{el['id']}",
        "name": name,
        "name_en": tags.get("name:en", ""),
        "province_id": province_id,
        "city": "",
        "lat": round(lat, 6),
        "lon": round(lon, 6),
        "kind": _classify(tags),
        "categories": _categories(tags),
        "description": tags.get("description", "")[:300],
        "wikidata": tags.get("wikidata", ""),
        "website": tags.get("website") or tags.get("contact:website", ""),
        "image": tags.get("image", ""),
        "popularity": _popularity(tags),
        "tags": {k: tags[k] for k in KEPT_TAGS if k in tags},
        "source": "osm",
    }


def _dedupe(places: list[dict[str, Any]], radius_m: float = 200.0) -> list[dict[str, Any]]:
    """Drop same-named entries within `radius_m`, keeping the better-scored one.

    OSM routinely holds a node and a way for the same landmark (the temple
    building and its grounds), which would otherwise show as two pins.
    """
    kept: list[dict[str, Any]] = []
    by_name: dict[str, list[dict[str, Any]]] = {}
    for place in sorted(places, key=lambda p: -p["popularity"]):
        key = normalize_text(place["name"])
        duplicate = False
        for other in by_name.get(key, []):
            if haversine_km(place["lat"], place["lon"], other["lat"], other["lon"]) * 1000 <= radius_m:
                duplicate = True
                break
        if duplicate:
            continue
        by_name.setdefault(key, []).append(place)
        kept.append(place)
    return kept


def _assign_cities(places: list[dict[str, Any]], cities: list[dict[str, Any]]) -> None:
    """Label each place with its nearest city/town, in place."""
    if not cities:
        return
    for place in places:
        nearest = min(
            cities,
            key=lambda c: haversine_km(place["lat"], place["lon"], c["lat"], c["lon"]),
        )
        distance = haversine_km(place["lat"], place["lon"], nearest["lat"], nearest["lon"])
        # Beyond ~40 km the "nearest town" label stops being informative.
        place["city"] = nearest["name"] if distance <= 40 else ""


def crawl_province(
    province: dict[str, Any], max_places: int, sleep: float
) -> dict[str, Any]:
    """Fetch, clean and rank one province's places. Returns a checkpoint dict."""
    if not province.get("osm_relation_id") and not province.get("bbox"):
        raise RuntimeError(
            f"{province['id']} has neither an OSM relation nor a bbox. "
            "Run --bootstrap-seed first."
        )

    print("  querying towns...")
    # Same load-shedding guard as the places query: every Vietnamese province
    # has towns, so an empty answer is the server giving up, not the truth.
    city_data = _overpass(_cities_query(province), sleep, expect_elements=True)
    cities: list[dict[str, Any]] = []
    for el in city_data.get("elements", []):
        coords = _element_coords(el)
        name = el.get("tags", {}).get("name")
        if coords and name:
            cities.append({"name": name, "lat": coords[0], "lon": coords[1],
                           "kind": el["tags"].get("place", "town")})
    time.sleep(sleep)

    print("  querying places...")
    place_data = _overpass(_places_query(province), sleep, expect_elements=True)
    raw = [_to_place(el, province["id"]) for el in place_data.get("elements", [])]
    places = [p for p in raw if p is not None]

    places = _dedupe(places)
    _assign_cities(places, cities)
    places.sort(key=lambda p: (-p["popularity"], normalize_text(p["name"])))
    places = places[:max_places]

    print(f"  -> {len(places)} places, {len(cities)} towns")
    return {"province_id": province["id"], "places": places, "cities": cities}


# -------------------------------------------------------------------- output


def _compact(place: dict[str, Any]) -> dict[str, Any]:
    """Row shape for places.min.json - short keys because this file ships to the browser."""
    return {
        "id": place["id"],
        "n": place["name"],
        "na": normalize_text(place["name"]),
        "p": place["province_id"],
        "lat": place["lat"],
        "lon": place["lon"],
        "k": place["kind"],
        "s": place["popularity"],
    }


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, separators=(",", ":"))


def write_dataset(
    seed: dict[str, Any],
    checkpoints: dict[str, dict[str, Any]],
    out_dir: Path,
    web_out_dir: Path | None,
) -> dict[str, Any]:
    """Emit index.json, places.min.json and one file per province."""
    if out_dir.exists():
        shutil.rmtree(out_dir)

    search_rows: list[dict[str, Any]] = []
    province_entries: list[dict[str, Any]] = []
    # Safety net: with area-scoped queries a place belongs to exactly one
    # province, but a stale bbox-era checkpoint (or an OSM boundary overlap)
    # would otherwise put the same place in the index several times, and the
    # last copy would silently win every lookup.
    seen_ids: set[str] = set()
    cross_province_dupes = 0

    for province in seed["provinces"]:
        checkpoint = checkpoints.get(province["id"])
        places = checkpoint["places"] if checkpoint else []
        cities = checkpoint["cities"] if checkpoint else []

        unique = []
        for place in places:
            if place["id"] in seen_ids:
                cross_province_dupes += 1
                continue
            seen_ids.add(place["id"])
            unique.append(place)
        places = unique

        if places:
            _write_json(out_dir / "provinces" / f"{province['id']}.json", places)
        search_rows.extend(_compact(p) for p in places)

        province_entries.append({
            "id": province["id"],
            "name": province["name"],
            "name_en": province.get("name_en", ""),
            "type": province.get("type", "province"),
            "region": province.get("region", ""),
            "subregion": province.get("subregion", ""),
            "aliases": province.get("aliases", []),
            "lat": province.get("lat"),
            "lon": province.get("lon"),
            "bbox": province.get("bbox"),
            "place_count": len(places),
            "cities": [c["name"] for c in cities[:40]],
        })

    if cross_province_dupes:
        print(f"  dropped {cross_province_dupes} place(s) claimed by more than one province")

    _write_json(out_dir / "places.min.json", search_rows)

    # Content hash over the search index: the browser compares this against the
    # version stored in IndexedDB to decide whether to re-download.
    digest = hashlib.sha256(
        json.dumps(search_rows, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()[:16]

    manifest = {
        "version": digest,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": "OpenStreetMap via Overpass API (ODbL)",
        "provinces": province_entries,
        "counts": {
            "provinces": len(province_entries),
            "places": len(search_rows),
            "crawled": len(checkpoints),
        },
    }
    _write_json(out_dir / "index.json", manifest)

    if web_out_dir is not None:
        if web_out_dir.exists():
            shutil.rmtree(web_out_dir)
        shutil.copytree(out_dir, web_out_dir)

    return manifest


# ----------------------------------------------------------------- bootstrap


def _seed_queries(province: dict[str, Any]) -> list[str]:
    """Nominatim queries to try for a province, most specific first.

    The administrative prefix disambiguates a province from the city of the
    same name, but must not be doubled up on names that already carry it
    ("Thành phố Hồ Chí Minh").
    """
    name = province["name"]
    prefix = "Thành phố" if province.get("type") == "municipality" else "Tỉnh"
    queries = []
    if not name.lower().startswith(prefix.lower()):
        queries.append(f"{prefix} {name}, Việt Nam")
    queries.append(f"{name}, Việt Nam")
    if province.get("name_en"):
        queries.append(f"{province['name_en']}, Vietnam")
    return queries


# Vietnam's provincial units are admin_level=4. The box covers the mainland
# plus the offshore island districts.
_VN_ADMIN_QUERY = """
[out:json][timeout:180];
relation["boundary"="administrative"]["admin_level"="4"](8.0,102.0,24.0,110.0);
out ids tags;
"""

# OSM prefixes provincial names with their status; the seed stores bare names.
_ADMIN_PREFIXES = ("tinh ", "thanh pho ")


def _strip_admin_prefix(name: str) -> str:
    normalized = normalize_text(name)
    for prefix in _ADMIN_PREFIXES:
        if normalized.startswith(prefix):
            return normalized[len(prefix):]
    return normalized


def fetch_province_relations(sleep: float) -> dict[str, int]:
    """Normalised province name -> OSM relation id, for area-scoped queries."""
    data = _overpass(_VN_ADMIN_QUERY, sleep, expect_elements=True)
    out: dict[str, int] = {}
    for element in data["elements"]:
        name = element.get("tags", {}).get("name", "")
        if name:
            out[_strip_admin_prefix(name)] = element["id"]
    return out


def bootstrap_seed(seed_path: Path, sleep: float) -> None:
    """Fill every province's OSM relation, centre and bbox, and rewrite the seed."""
    seed = json.loads(seed_path.read_text(encoding="utf-8"))

    print("Resolving province boundaries...")
    try:
        relations = fetch_province_relations(sleep)
    except Exception as exc:  # noqa: BLE001 - bbox fallback still works
        print(f"  boundary lookup failed ({exc}); provinces will fall back to bboxes")
        relations = {}

    unmatched = []
    for province in seed["provinces"]:
        relation_id = relations.get(_strip_admin_prefix(province["name"]))
        if relation_id is None:
            relation_id = relations.get(_strip_admin_prefix(province.get("name_en", "")))
        if relation_id is None:
            unmatched.append(province["name"])
        province["osm_relation_id"] = relation_id
    print(f"  matched {len(seed['provinces']) - len(unmatched)}/{len(seed['provinces'])}")
    if unmatched:
        print(f"  no boundary for: {', '.join(unmatched)} (bbox fallback)")

    for province in seed["provinces"]:
        for query in _seed_queries(province):
            try:
                found = _nominatim_lookup(query)
            except Exception as exc:  # noqa: BLE001
                print(f"  {province['id']}: lookup failed ({exc})")
                found = None
            if found:
                province.update(found)
                province["geo_source"] = "nominatim"
                print(f"  {province['id']}: {found['lat']:.4f},{found['lon']:.4f} bbox={found['bbox']}")
                break
            time.sleep(sleep)
        else:
            print(f"  {province['id']}: NOT FOUND, keeping seed values")
        time.sleep(sleep)

    seed_path.write_text(
        json.dumps(seed, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"Seed updated: {seed_path}")


# ---------------------------------------------------------------------- main


def _load_checkpoints(province_ids: Iterable[str]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for pid in province_ids:
        path = CHECKPOINT_DIR / f"{pid}.json"
        if path.is_file():
            out[pid] = json.loads(path.read_text(encoding="utf-8"))
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--bootstrap-seed", action="store_true",
                        help="geocode province centres/bboxes via Nominatim, then exit")
    parser.add_argument("--provinces", default="",
                        help="comma-separated province ids to crawl (default: all)")
    parser.add_argument("--resume", action="store_true",
                        help="skip provinces that already have a checkpoint")
    parser.add_argument("--max-per-province", type=int, default=150)
    parser.add_argument("--sleep", type=float, default=4.0,
                        help="seconds between Overpass requests")
    parser.add_argument("--no-web-out", action="store_true",
                        help="do not mirror the dataset into web/public")
    parser.add_argument("--write-only", action="store_true",
                        help="rebuild the dataset from existing checkpoints without crawling")
    args = parser.parse_args()

    if args.bootstrap_seed:
        bootstrap_seed(SEED_PATH, max(args.sleep, 1.0))
        return 0

    seed = json.loads(SEED_PATH.read_text(encoding="utf-8"))
    all_ids = [p["id"] for p in seed["provinces"]]
    wanted = [p.strip() for p in args.provinces.split(",") if p.strip()] or all_ids

    unknown = [p for p in wanted if p not in all_ids]
    if unknown:
        print(f"Unknown province ids: {', '.join(unknown)}", file=sys.stderr)
        return 2

    CHECKPOINT_DIR.mkdir(parents=True, exist_ok=True)
    checkpoints = _load_checkpoints(all_ids)
    failed: list[str] = []

    if not args.write_only:
        by_id = {p["id"]: p for p in seed["provinces"]}
        todo = [pid for pid in wanted if not (args.resume and pid in checkpoints)]
        print(f"Crawling {len(todo)} province(s), ~{args.sleep}s between requests\n")

        for i, pid in enumerate(todo, start=1):
            print(f"[{i}/{len(todo)}] {by_id[pid]['name']} ({pid})")
            try:
                result = crawl_province(by_id[pid], args.max_per_province, args.sleep)
            except Exception as exc:  # noqa: BLE001 - one bad province must not stop the run
                print(f"  FAILED: {exc}")
                failed.append(pid)
                continue
            _write_json(CHECKPOINT_DIR / f"{pid}.json", result)
            checkpoints[pid] = result
            time.sleep(args.sleep)

    manifest = write_dataset(
        seed, checkpoints, OUT_DIR, None if args.no_web_out else WEB_OUT_DIR
    )

    print(f"\nDataset v{manifest['version']}")
    print(f"  {manifest['counts']['places']} places across "
          f"{manifest['counts']['crawled']}/{manifest['counts']['provinces']} provinces")
    print(f"  -> {OUT_DIR}")
    if not args.no_web_out:
        print(f"  -> {WEB_OUT_DIR}")
    # An empty result is almost always a swallowed failure, not a province with
    # nothing in it. Surface it as loudly as an outright error.
    no_places = sorted(pid for pid, cp in checkpoints.items() if not cp["places"])
    no_towns = sorted(
        pid for pid, cp in checkpoints.items() if cp["places"] and not cp["cities"]
    )
    problems = sorted(set(failed) | set(no_places) | set(no_towns))
    if problems:
        print(f"\nIncomplete provinces (re-run with --provinces {','.join(problems)}):")
        for pid in failed:
            print(f"  - {pid}: request failed")
        for pid in no_places:
            print(f"  - {pid}: 0 places returned")
        for pid in no_towns:
            print(f"  - {pid}: 0 towns returned (places have no city label)")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
