# scripts/

## build_places_dataset.py

Generates the offline catalog of Vietnamese places from OpenStreetMap. The
output is what powers `search_places` in the agent, the `/api/places/*`
endpoints, and the map planner's offline search.

```bash
# 1. Once, or whenever data/seed/provinces.json gains an entry:
#    geocode each province centre and bounding box via Nominatim.
.venv\Scripts\python scripts/build_places_dataset.py --bootstrap-seed

# 2. Crawl. Budget 1-2 hours for all 34 provinces (~2-4 min each).
.venv\Scripts\python scripts/build_places_dataset.py

# Useful variations
--provinces quang-ninh,da-nang   # a subset (good for a smoke test)
--resume                         # skip provinces that already have a checkpoint
--max-per-province 250           # default 150
--sleep 6                        # seconds between Overpass calls (default 4)
--write-only                     # rebuild output from checkpoints, no network
--no-web-out                     # skip the web/public mirror
```

### What it writes

| Path | Purpose |
|---|---|
| `src/viettravel/data/places/index.json` | manifest: version, counts, province list |
| `src/viettravel/data/places/places.min.json` | compact nationwide search index |
| `src/viettravel/data/places/provinces/<id>.json` | full records per province |
| `web/public/data/places/**` | byte-identical mirror, served statically by Vite |
| `.cache/places_crawl/<id>.json` | per-province checkpoint, for `--resume` |

None of it is committed (see `.gitignore`); `data/seed/provinces.json` is the
only hand-maintained input and it *is* committed.

### Why boundaries, not bounding boxes

Each province is queried with Overpass `area(...)`, scoped to its real
`admin_level=4` relation (resolved during `--bootstrap-seed` and stored as
`osm_relation_id` in the seed).

This is not a detail. An earlier version queried by bounding box, and
Vietnamese province bboxes overlap heavily: 1,334 places were crawled by two to
four provinces each, 39% of the index was duplicate rows, and every place was
attributed to whichever province happened to come last in seed order. Hạ Long
Bay ended up in Hưng Yên and Chợ Bến Thành in Đồng Tháp, while the per-province
counts all looked perfectly healthy.

`write_dataset` also drops any place already claimed by an earlier province and
prints how many it dropped, as a backstop.

### Notes on the crawl

The public Overpass instances are shared, rate-limited services. The script
sends one request at a time, waits `--sleep` between them, backs off
exponentially (capped at 60s) on 429/502/504, and rotates endpoints per retry.
A province that exhausts its retries is reported at the end and skipped, so one
bad query never loses a whole run.

**Adding an endpoint:** it must hold global data *and* support `area()`
queries. Verify with a real Vietnam area query and check the element **count**.
Do not check that the response parses or that it contains the string
`elements` - `overpass.osm.ch` answers `200 {"elements": []}` for anything
outside Switzerland, which is indistinguishable from success by those tests and
silently burns a retry on every single request.

An empty result is never accepted as truth: `expect_elements=True` retries it,
because no Vietnamese province genuinely has zero tourist POIs or zero towns.
Overpass also signals server-side timeouts with HTTP 200 plus a `remark`, which
is checked separately.

`popularity` is derived from how much editorial effort other OSM mappers put
into a feature (Wikidata id, Wikipedia article, website, image, English name,
heritage tags). It is a proxy for "worth showing a traveller", not a measured
visitor count, and it is what `--max-per-province` truncates on.

### When the administrative divisions change again

Edit `data/seed/provinces.json`: add or merge entries, move every retired name
into the surviving unit's `aliases` so existing searches keep resolving, then
re-run `--bootstrap-seed` followed by a full crawl.
