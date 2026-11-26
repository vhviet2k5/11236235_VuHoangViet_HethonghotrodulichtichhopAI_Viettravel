"""The offline-catalog and map-plan tools exposed to the agent."""

from __future__ import annotations

import json

import httpx
import pytest
import respx

from viettravel.agent.supervisor import TOOL_SPECS, SupervisorAgent, drain_events
from viettravel.places import catalog
from viettravel.protocol.events import AskUser, MapCard, PlanCard
from viettravel.storage.models import RoutePlan, Trip
from viettravel.tools.geocode import _cache as geocode_cache

from test_trip_tools import FakeTripStore

PROVINCES = [
    {"id": "quang-ninh", "name": "Quảng Ninh", "name_en": "Quang Ninh", "region": "north",
     "aliases": ["Halong", "Hạ Long"], "lat": 20.95, "lon": 107.07, "place_count": 2},
    {"id": "ninh-binh", "name": "Ninh Bình", "name_en": "Ninh Binh", "region": "north",
     "aliases": ["Tràng An", "Nam Định"], "lat": 20.25, "lon": 105.97, "place_count": 1},
    {"id": "lam-dong", "name": "Lâm Đồng", "name_en": "Lam Dong", "region": "central",
     "aliases": ["Đà Lạt", "Da Lat"], "lat": 11.94, "lon": 108.45, "place_count": 1},
]

# Ninh Bình sits between Hà Nội and Hạ Long only loosely, but Tràng An is
# placed here right beside the mocked route so the corridor test is stable.
PLACES = [
    ("osm:node:1", "Vịnh Hạ Long", "quang-ninh", 20.9101, 107.1839, "attraction", 90),
    ("osm:node:2", "Chùa Ba Vàng", "quang-ninh", 21.05, 106.79, "religious", 40),
    ("osm:node:3", "Tràng An", "ninh-binh", 20.60, 106.50, "nature", 80),
    ("osm:node:4", "Hồ Xuân Hương", "lam-dong", 11.94, 108.44, "nature", 70),
]


@pytest.fixture(autouse=True)
def fixture_catalog(tmp_path, monkeypatch):
    root = tmp_path / "places"
    (root / "provinces").mkdir(parents=True)
    (root / "places.min.json").write_text(
        json.dumps([
            {"id": pid, "n": name, "na": catalog.normalize_text(name), "p": prov,
             "lat": lat, "lon": lon, "k": kind, "s": pop}
            for pid, name, prov, lat, lon, kind, pop in PLACES
        ]),
        encoding="utf-8",
    )
    (root / "index.json").write_text(
        json.dumps({"version": "test", "provinces": PROVINCES,
                    "counts": {"places": len(PLACES)}}),
        encoding="utf-8",
    )
    monkeypatch.setenv("VIETTRAVEL_PLACES_DIR", str(root))
    catalog.reset_cache()
    yield
    catalog.reset_cache()


class FakeRoutePlanStore(FakeTripStore):
    """FakeTripStore plus the route-plan half of the TripStore protocol."""

    def __init__(self) -> None:
        super().__init__()
        self.route_plans: dict[str, RoutePlan] = {}

    async def get_route_plan(self, trip_id: str) -> RoutePlan | None:
        return self.route_plans.get(trip_id)

    async def upsert_route_plan(self, plan: RoutePlan) -> RoutePlan:
        existing = self.route_plans.get(plan.trip_id or "")
        plan.id = existing.id if existing else f"rp{len(self.route_plans) + 1}"
        self.route_plans[plan.trip_id or ""] = plan
        return plan


def mock_osrm() -> None:
    """A Hà Nội -> Hạ Long line that passes close to the fixture's Tràng An."""
    respx.get(url__startswith="https://router.project-osrm.org").mock(
        return_value=httpx.Response(200, json={
            "code": "Ok",
            "routes": [{
                "distance": 170_000,
                "duration": 7_620,
                "geometry": {"coordinates": [
                    [105.8542, 21.0285], [106.50, 20.60], [107.1839, 20.9101],
                ]},
                "legs": [{"distance": 170_000, "duration": 7_620}],
            }],
            "waypoints": [{"waypoint_index": 0}, {"waypoint_index": 1}],
        })
    )


def cards(kind: type) -> list:
    return [e for e in drain_events() if isinstance(e, kind)]


# ------------------------------------------------------------------- schemas


def test_new_tool_schemas_are_registered():
    names = {s.name for s in TOOL_SPECS}
    assert {
        "search_places",
        "places_along_route",
        "get_route_plan",
        "update_route_plan",
        "preview_route_order",
        "get_spending_summary",
    } <= names
    # The consolidated tools are gone from the surface.
    assert not names & {"find_checkin_spots", "list_provinces", "list_costs", "optimize_route"}


def test_build_plan_schema_accepts_coordinates():
    spec = next(s for s in TOOL_SPECS if s.name == "build_plan")
    stop_props = (
        spec.parameters["properties"]["days"]["items"]
        ["properties"]["stops"]["items"]["properties"]
    )
    assert "lat" in stop_props and "lon" in stop_props


# --------------------------------------------------------------------- tools


async def test_ask_user_builds_province_options_itself():
    agent = SupervisorAgent()

    async def answer(event: AskUser) -> str:
        return event.options[0].value

    agent.ask_user_callback = answer
    result = await agent._execute_tool(
        "ask_user",
        {"question": "Which province?", "option_source": "provinces", "option_region": "north"},
    )

    # Pause protocol: the tool hands back the question; chat() shows it to
    # the user before waiting for the answer.
    event = result["_pause"]["ask_event"]
    assert [o.label for o in event.options] == ["Quảng Ninh (2 places)", "Ninh Bình (1 place)"]


async def test_ask_user_expands_trip_options_from_the_store():
    store = FakeTripStore()
    trip = await store.create_trip(Trip(title="Hạ Long 2026"))
    agent = SupervisorAgent(trips=store)

    async def answer(event: AskUser) -> str:
        return event.options[0].value

    agent.ask_user_callback = answer
    result = await agent._execute_tool(
        "ask_user", {"question": "Which trip?", "option_source": "trips"}
    )
    event = result["_pause"]["ask_event"]
    assert [o.value for o in event.options] == [trip.id]


async def test_ask_user_never_shows_more_than_three_options():
    agent = SupervisorAgent()

    async def answer(event: AskUser) -> str:
        return event.options[0].value

    agent.ask_user_callback = answer

    # The model lists five options: only the first three survive, and no
    # province options are appended on top of a full list.
    result = await agent._execute_tool(
        "ask_user",
        {
            "question": "Where to?",
            "option_source": "provinces",
            "options": [{"value": f"opt{i}", "label": f"Lựa chọn {i}"} for i in range(5)],
        },
    )
    event = result["_pause"]["ask_event"]
    assert [o.value for o in event.options] == ["opt0", "opt1", "opt2"]

    # Two model options leave one slot: the richest province fills it.
    result = await agent._execute_tool(
        "ask_user",
        {
            "question": "Where to?",
            "option_source": "provinces",
            "options": [
                {"value": "miền Bắc", "label": "Miền Bắc"},
                {"value": "chưa quyết định", "label": "Chưa quyết định"},
            ],
        },
    )
    event = result["_pause"]["ask_event"]
    assert [o.value for o in event.options] == ["miền Bắc", "chưa quyết định", "Quảng Ninh"]


async def test_search_places_returns_coordinates_and_emits_a_map_card():
    agent = SupervisorAgent()
    result = await agent._execute_tool("search_places", {"query": "vinh ha long"})

    assert result["count"] == 1
    assert result["places"][0]["lat"] == 20.9101
    assert result["places"][0]["province"] == "Quảng Ninh"

    [card] = cards(MapCard)
    assert [p.name for p in card.places] == ["Vịnh Hạ Long"]


async def test_search_places_honours_province_and_kind():
    agent = SupervisorAgent()
    result = await agent._execute_tool(
        "search_places", {"query": "", "province": "Halong", "kind": "religious"}
    )
    assert [p["name"] for p in result["places"]] == ["Chùa Ba Vàng"]


async def test_search_places_with_no_hits_emits_nothing():
    agent = SupervisorAgent()
    result = await agent._execute_tool(
        "search_places", {"query": "Kyoto", "allow_live_fallback": False}
    )
    assert result["places"] == []
    assert result["source"] == "catalog"
    assert cards(MapCard) == []


@respx.mock
async def test_search_places_falls_back_to_live_osm_when_catalog_is_empty():
    """Absorbed find_checkin_spots: empty catalog -> live Nominatim + Overpass."""
    geocode_cache.clear()
    respx.get(url__startswith="https://nominatim.openstreetmap.org/search").mock(
        return_value=httpx.Response(200, json=[{
            "lat": "16.0544", "lon": "108.2022",
            "display_name": "Đà Nẵng, Vietnam",
        }])
    )
    respx.post(url__startswith="https://overpass-api.de/api/interpreter").mock(
        return_value=httpx.Response(200, json={"elements": [{
            "type": "node", "lat": 16.0544, "lon": 108.2022,
            "tags": {"name": "Cầu Rồng", "tourism": "attraction"},
        }]})
    )
    agent = SupervisorAgent()
    result = await agent._execute_tool("search_places", {"query": "Da Nang"})

    assert result["source"] == "osm_live"
    assert result["count"] == 1
    assert result["places"][0]["name"] == "Cầu Rồng"
    [card] = cards(MapCard)
    assert card.places[0].name == "Cầu Rồng"


@respx.mock
async def test_search_places_live_fallback_failure_stays_quiet():
    """A dead fallback is a note, not an error - the catalog result stands."""
    geocode_cache.clear()
    respx.get(url__startswith="https://nominatim.openstreetmap.org/search").mock(
        side_effect=httpx.ConnectError("offline")
    )
    agent = SupervisorAgent()
    result = await agent._execute_tool("search_places", {"query": "Kyoto"})

    assert result["places"] == []
    assert "note" in result
    assert cards(MapCard) == []


@respx.mock
async def test_places_along_route_orders_by_progress_and_draws_the_road():
    mock_osrm()
    agent = SupervisorAgent()
    result = await agent._execute_tool(
        "places_along_route",
        {"origin": "Chùa Ba Vàng", "destination": "Vịnh Hạ Long", "corridor_km": 30},
    )

    assert result["total_distance_km"] == 170.0
    # Tràng An sits on the mocked line, Hồ Xuân Hương is 900 km away.
    found = [p["name"] for p in result["places"]]
    assert "Tràng An" in found
    assert "Hồ Xuân Hương" not in found

    [card] = cards(MapCard)
    assert card.route_geometry[0] == [21.0285, 105.8542]
    assert card.geometry_source == "osrm"
    assert card.corridor_km == 30


@respx.mock
async def test_widening_the_corridor_admits_places_further_off_the_road():
    """Chùa Ba Vàng sits ~32 km off the mocked line: out at 30 km, in at 45."""
    mock_osrm()
    agent = SupervisorAgent()

    async def names_at(corridor_km: float) -> list[str]:
        result = await agent._execute_tool(
            "places_along_route",
            {"origin": "Tràng An", "destination": "Vịnh Hạ Long", "corridor_km": corridor_km},
        )
        drain_events()
        return [p["name"] for p in result["places"]]

    assert "Chùa Ba Vàng" not in await names_at(30)
    assert "Chùa Ba Vàng" in await names_at(45)


# ---------------------------------------------------------------- route plans


async def test_get_route_plan_when_none_drawn_yet():
    store = FakeRoutePlanStore()
    trip = await store.create_trip(Trip(title="Hạ Long"))
    agent = SupervisorAgent(trips=store, active_trip_id=trip.id)

    result = await agent._execute_tool("get_route_plan", {})
    assert result["exists"] is False
    assert cards(MapCard) == []


@respx.mock
async def test_update_then_read_back_the_map_plan():
    mock_osrm()
    store = FakeRoutePlanStore()
    trip = await store.create_trip(Trip(title="Hạ Long"))
    agent = SupervisorAgent(trips=store, active_trip_id=trip.id)

    saved = await agent._execute_tool("update_route_plan", {
        "origin": {"name": "Hà Nội", "lat": 21.0285, "lon": 105.8542},
        "destination": {"name": "Vịnh Hạ Long", "lat": 20.9101, "lon": 107.1839},
        "stops": [{"name": "Tràng An", "lat": 20.60, "lon": 106.50}],
    })
    assert saved["saved"] is True
    assert saved["stop_count"] == 1
    assert saved["total_distance_km"] == 170.0
    drain_events()

    read = await agent._execute_tool("get_route_plan", {})
    assert read["exists"] is True
    assert read["origin"]["name"] == "Hà Nội"
    assert [s["name"] for s in read["stops"]] == ["Tràng An"]

    [card] = cards(MapCard)
    assert card.origin.name == "Hà Nội"
    assert card.destination.name == "Vịnh Hạ Long"


@respx.mock
async def test_update_route_plan_replaces_the_stop_list():
    mock_osrm()
    store = FakeRoutePlanStore()
    trip = await store.create_trip(Trip(title="Hạ Long"))
    agent = SupervisorAgent(trips=store, active_trip_id=trip.id)

    await agent._execute_tool("update_route_plan", {
        "stops": [
            {"name": "A", "lat": 21.0, "lon": 106.0},
            {"name": "B", "lat": 20.8, "lon": 106.4},
        ],
    })
    await agent._execute_tool("update_route_plan", {"stops": [{"name": "B", "lat": 20.8, "lon": 106.4}]})
    drain_events()

    plan = store.route_plans[trip.id]
    assert [s.name for s in plan.stops] == ["B"]
    assert [s.order for s in plan.stops] == [0]


# ------------------------------------------------------------- granular edits


async def _plan_with_stores(mocked=False):
    """A plan with two stops (A, B) plus its store and agent."""
    if mocked:
        mock_osrm()
    store = FakeRoutePlanStore()
    trip = await store.create_trip(Trip(title="Hạ Long"))
    agent = SupervisorAgent(trips=store, active_trip_id=trip.id)
    await agent._execute_tool("update_route_plan", {
        "stops": [
            {"name": "A", "lat": 21.0, "lon": 106.0},
            {"name": "B", "lat": 20.8, "lon": 106.4},
        ],
    })
    drain_events()
    return store, trip, agent


@respx.mock
async def test_add_plan_stop_appends_without_touching_the_others():
    store, trip, agent = await _plan_with_stores(mocked=True)

    result = await agent._execute_tool("add_plan_stop", {
        "stop": {"name": "C", "lat": 20.6, "lon": 106.5},
    })
    assert result["added"] is True
    plan = store.route_plans[trip.id]
    assert [s.name for s in plan.stops] == ["A", "B", "C"]
    assert [s.order for s in plan.stops] == [0, 1, 2]


@respx.mock
async def test_add_plan_stop_dedupes_and_can_insert_at_a_position():
    store, trip, agent = await _plan_with_stores(mocked=True)

    dup = await agent._execute_tool("add_plan_stop", {
        "stop": {"name": "A", "lat": 21.0, "lon": 106.0},
    })
    assert dup["added"] is False and dup["already_present"] is True

    await agent._execute_tool("add_plan_stop", {
        "stop": {"name": "Mid", "lat": 20.9, "lon": 106.2}, "position": 1,
    })
    plan = store.route_plans[trip.id]
    assert [s.name for s in plan.stops] == ["A", "Mid", "B"]


@respx.mock
async def test_remove_plan_stop_by_name_and_reports_missing():
    store, trip, agent = await _plan_with_stores(mocked=True)

    result = await agent._execute_tool("remove_plan_stop", {"name": "A"})
    assert result["removed"] is True and result["removed_stop"] == "A"
    assert [s.name for s in store.route_plans[trip.id].stops] == ["B"]

    from viettravel.agent.registry import ToolError
    with pytest.raises(ToolError) as excinfo:
        await agent._execute_tool("remove_plan_stop", {"name": "Nope"})
    assert excinfo.value.error_class == "not_found"
    # The failed removal must not have touched the plan.
    assert [s.name for s in store.route_plans[trip.id].stops] == ["B"]


@respx.mock
async def test_reorder_keeps_membership_fixed():
    store, trip, agent = await _plan_with_stores(mocked=True)

    result = await agent._execute_tool(
        "reorder_plan_stops", {"ordered_names": ["B", "A"]}
    )
    assert result["reordered"] is True
    plan = store.route_plans[trip.id]
    assert [s.name for s in plan.stops] == ["B", "A"]
    assert sorted(s.name for s in plan.stops) == ["A", "B"]  # membership intact

    from viettravel.agent.registry import ToolError
    with pytest.raises(ToolError) as excinfo:
        await agent._execute_tool("reorder_plan_stops", {"ordered_names": ["B"]})
    assert excinfo.value.error_class == "validation"


async def test_route_plan_tools_need_a_trip():
    store = FakeRoutePlanStore()
    agent = SupervisorAgent(trips=store)  # no active trip
    with pytest.raises(ValueError, match="No trip selected"):
        await agent._execute_tool("get_route_plan", {})


# --------------------------------------------------------- build_plan regression


async def test_build_plan_propagates_coordinates_into_plan_stops():
    agent = SupervisorAgent()
    await agent._execute_tool("build_plan", {
        "title": "2 ngày Hạ Long",
        "destination": "Hạ Long",
        "days": [{
            "date": "2026-09-01",
            "stops": [{"name": "Vịnh Hạ Long", "lat": 20.9101, "lon": 107.1839}],
        }],
    })

    [card] = cards(PlanCard)
    stop = card.days[0].stops[0]
    assert (stop.lat, stop.lon) == (20.9101, 107.1839)


async def test_build_plan_backfills_coordinates_from_the_catalog():
    """Models drop lat/lon constantly; an unmappable stop is the bug we fixed."""
    agent = SupervisorAgent()
    await agent._execute_tool("build_plan", {
        "title": "Hạ Long",
        "destination": "Hạ Long",
        "days": [{"date": "2026-09-01", "stops": [{"name": "Vịnh Hạ Long"}]}],
    })

    [card] = cards(PlanCard)
    stop = card.days[0].stops[0]
    assert (stop.lat, stop.lon) == (20.9101, 107.1839)


async def test_build_plan_leaves_unknown_stops_without_coordinates():
    agent = SupervisorAgent()
    await agent._execute_tool("build_plan", {
        "title": "X",
        "destination": "X",
        "days": [{"date": "2026-09-01", "stops": [{"name": "Somewhere Unmapped"}]}],
    })

    [card] = cards(PlanCard)
    assert card.days[0].stops[0].lat is None
