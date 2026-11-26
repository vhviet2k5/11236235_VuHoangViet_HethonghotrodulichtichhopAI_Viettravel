# VietTravel

AI agent for **Vietnam travel planning & route optimization** - usable from a
mobile-first web app or the CLI.

Two ways to plan: **chat with the agent**, or **draw the trip yourself** on an
interactive map backed by an offline catalog of Vietnamese places.

Tell it where you want to go (e.g. "Ha Long"), and the agent will:

- Look up check-in spots in the offline places catalog (instant), falling back
  to live OpenStreetMap when the catalog has nothing
- Check the weather forecast (Open-Meteo) and give a good/caution/bad verdict
- Crawl Vietnamese news (VnExpress, Tuoi Tre RSS) and estimate crowding/congestion
  (holidays, weekends, peak season, news signals)
- Advise whether to go or propose better dates / alternative locations
- Build a day-by-day plan and optimize visiting routes (OSRM)
- Ask clarifying questions when your request is ambiguous

## Architecture

```txt
Web app (Vite + React + Tailwind)     CLI REPL (Rich UI)
        |                                     |
        +----------- JSON event protocol -----+   <- one contract, two frontends
                        |
                 FastAPI server (server/)      <- auth check + SSE bridge (web only)
                        |
                 Agent module (pure orchestration)  <- no terminal, no auth dependencies
                  ├── Supervisor loop (function calling, budget caps,
                  │   graceful partials, per-turn checkpoints)
                  ├── Guardrails (input blocklist + classifier, untrusted-content
                  │   scanning, output redaction, negative surface)
                  ├── Approval gate (delete_trip / delete_cost / update_route_plan
                  │   require a recorded user approval; survives restarts)
                  ├── Sub-agents: Weather Checker, News/Event Crawler
                  │   (deterministic pipelines, not LLM loops)
                  ├── Places catalog (offline JSON, generated from OSM)
                  ├── LLM gateway (per-role models, timeouts, retries with
                  │   jitter, circuit breakers, daily cost caps)
                  └── Tools (registry with risk tiers + idempotency keys):
                      conditions verdict (weather+crowd), good-weather-window
                      finder, place search (catalog -> live OSM fallback),
                      places-along-route, route preview, granular map-plan
                      edits (add/remove/reorder stops), day plans, trip &
                      expense management, spending summary
                        |
                 Supabase-style storage  <- SQLite (user-scoped rows):
                        auth, trips/plans/route_plans/chat_sessions,
                        tool idempotency, approval audit log
```

Every agent turn is a stream of typed JSON events (`agent_message`, `weather_card`,
`traffic_alert`, `plan_card`, `route_card`, `map_card`, `ask_user`, `suggestion`,
`refusal`).
The CLI renders them with Rich; the web app streams them over SSE and renders
React cards. `--json` mode prints the same events to stdout.

### Offline trips

Open the app once while online and visit **Chuyến đi của tôi**. The app saves
the 20 most recent trip details and route plans on this device; opening a
specific trip online also refreshes its local copy. After that, the trip's
text itinerary and cost notes can be viewed without a connection, including
after reopening the installed app. New cost notes entered offline appear with
**Chờ đồng bộ** and are sent when the API is reachable again. A stable expense
request ID prevents a replay from creating two charges.

The app shell uses a service worker in production (HTTPS or localhost is
required). Personal snapshots and queued writes are separated by account.
The OpenStreetMap background tiles are **not** downloaded for offline use;
the itinerary remains readable as text while offline. Do not clear browser/app
storage before pending cost notes have synchronized.

**No login is required for the terminal.** Sessions are anonymous and saved locally.
The web app uses Supabase email/password auth; all rows are RLS-isolated per user.

## Getting Started

This walks through running the full app (API server + web frontend) from a
fresh clone. You'll need Python 3.11+, Node.js 18+, and a free
[Supabase](https://supabase.com) project - plus Docker if you use Option A
below.

### 1. Backend environment

```bash
python -m venv .venv
.venv\Scripts\pip install -e .        # Windows; use .venv/bin/pip on Linux
copy .env.example .env                # then fill in values
```

`.env` keys:

| Key | Purpose |
|---|---|
| `OPENAI_API_KEY` | API key for any OpenAI-compatible provider |
| `OPENAI_BASE_URL` | e.g. an OpenRouter/Gemini/local endpoint |
| `OPENAI_MODEL` | model name |
| `DATABASE_PATH` | SQLite database file (default `data/viettravel.db`, created automatically) |

### 2. Places dataset (required for the map planner)

The offline catalog is generated from OpenStreetMap, not committed pre-built.
Run it once:

```bash
.venv\Scripts\python scripts/build_places_dataset.py --bootstrap-seed  # province centres + bboxes
.venv\Scripts\python scripts/build_places_dataset.py                   # ~1-2 h, resumable
```

It is deliberately slow: Overpass is a shared free service, so requests are
sequential and spaced out. Leave it running, or crawl a few provinces at a time.

Need the app running right now? A provinces-only catalog takes seconds and no
network (province search and routing work; place results grow as provinces are
crawled):

```bash
.venv\Scripts\python scripts/build_places_dataset.py --write-only   # instant, rebuilds from checkpoints
```

Until a dataset exists, the map planner shows a missing-dataset message with a
retry button; chat, trips and auth work regardless. Already built the dataset
on another machine? Copying both `src/viettravel/data/places/` and
`web/public/data/places/` over works too - the compose bind mounts pick it up
without a rebuild.

It writes `src/viettravel/data/places/` (read by the agent and the API) and
mirrors it to `web/public/data/places/` (downloaded once by the browser into
IndexedDB, then usable offline). Interrupted runs resume with `--resume`; a
single province re-runs with `--provinces <id>`. Expect roughly 3,500 places
and a ~525 KB search index.

Each province is queried inside its real OSM administrative boundary rather
than a bounding box - Vietnamese province bboxes overlap enough that a box
crawl misattributes places wholesale. See `scripts/README.md`.

The province seed lives at `data/seed/provinces.json` and covers Vietnam's 34
provincial-level units as of the 2025 reorganisation. Every pre-merger province
name is kept in `aliases`, so searching "Bình Thuận" or "Sa Pa" still resolves,
and results are attributed to the surviving unit (Phú Quốc appears under An
Giang, Quy Nhơn under Gia Lai).

### 3. Database setup

Nothing to do - the app uses a local SQLite file (`data/viettravel.db` by
default, set `DATABASE_PATH` to change it). The schema (users, auth tokens,
trips, plans, chat_sessions, expenses, route_plans) is created automatically
on first start. Every query is scoped to the logged-in user's id, so users
only ever see their own data.

### 4. Run it

Two ways to run the API server + web frontend together. Both need steps 1-3
done first (`.env` filled in).

#### Option A: Docker Compose

```bash
docker compose up --build
```

This builds and runs both containers:

- `api` - the FastAPI server on `http://localhost:8000`, reading `OPENAI_*`
  from the root `.env` (via `env_file`), with the SQLite database persisted
  to `./data` on the host.
- `web` - the frontend built with Vite and served by nginx on
  `http://localhost:5173`.

Both containers bind-mount the places dataset (`src/viettravel/data/places`
and `web/public/data/places`) from the host read-only, so if you've already
generated it (step 2) it's picked up automatically; otherwise the app runs
fine without it, just without the offline catalog.

Rebuild after dependency or `.env` changes with `docker compose up --build`
again; `docker compose down` stops both containers.

#### Option B: Run manually

```bash
# API server
.venv\Scripts\uvicorn server.main:app --port 8000

# Frontend (separate terminal)
cd web
copy .env.example .env        # set VITE_API_URL if the API is not on :8000
npm install
npm run dev                   # http://localhost:5173
```

With either option running, open `http://localhost:5173`, register an
account, create a trip plan from the wizard, and chat with the agent - it
renders weather cards with go/no-go verdicts, crowd alerts,
clarifying-question chips, optimized route cards and day-by-day plan cards.

### Admin and regular accounts

Public registration creates a regular account. An operator with access to the
server console can grant admin rights to an already registered account:

```bash
docker compose exec api viettravel-admin grant admin@example.com
```

For a manual installation, run
`.venv\Scripts\python -m viettravel.auth.admin_cli grant admin@example.com`
from the project root. Revoke a role with
`viettravel-admin revoke admin@example.com`; the final admin cannot be revoked.
Existing admin accounts keep their role. The old `ADMIN_EMAILS` environment
variable no longer grants access because registration does not verify email
ownership. After promotion, refresh the app or sign in again. Admins open the
separate `/admin` area to manage places, images and global place settings;
regular accounts receive HTTP 403 on every `/api/admin` endpoint.

### Map planner

The **Map** tab (`/planner`, or `/planner/:tripId` for a saved trip) is the
manual counterpart to chat:

1. Pick a starting point: GPS, catalog search, or a pin on the map.
2. Pick a destination - search covers provinces, cities and places, and is
   diacritic-blind ("da lat" finds Đà Lạt).
3. The road between them is drawn via OSRM, and catalog places within the
   corridor light up along it. The corridor width is adjustable (5-50 km).
4. Tap places to add or drop them; the route redraws through your selection,
   inserted in the order you actually meet them. "Tối ưu thứ tự" hands ordering
   to OSRM's TSP solver instead.

Save it to a trip, or hand it to the agent for a day-by-day plan. The agent can
read and edit it too (`get_route_plan` / `update_route_plan`), so "drop the
second stop and add somewhere for lunch" works in chat.

Once the catalog is in IndexedDB, search and place selection keep working with
no network; routing falls back to dashed straight-line estimates that are
labelled as such. Map *tiles* still need a connection (there is no service
worker).

The browser never sees the LLM API key: it authenticates to FastAPI with its
Supabase JWT; the server verifies the token and persists everything under the
user's identity so RLS enforces isolation.

## Development

```bash
.venv\Scripts\pip install -e ".[dev]"
.venv\Scripts\pytest -q
cd web && npm run build   # typecheck + build frontend
```

Free data sources used: Open-Meteo, Nominatim, OSRM, Overpass API, OpenStreetMap
tiles, VnExpress/Tuoi Tre RSS. Place data is OpenStreetMap, licensed ODbL - the
attribution on the map is required, do not remove it.
