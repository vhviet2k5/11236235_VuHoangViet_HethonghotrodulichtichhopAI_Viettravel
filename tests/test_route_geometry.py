"""Route geometry: OSRM parsing, stop ordering, and the offline fallback."""

import httpx
import respx

from viettravel.agent.supervisor import SupervisorAgent, drain_events
from viettravel.tools.route_planner import route_with_geometry

STOPS = [
    {"name": "Hà Nội", "lat": 21.0285, "lon": 105.8542},
    {"name": "Ninh Bình", "lat": 20.2506, "lon": 105.9745},
    {"name": "Hạ Long", "lat": 20.9101, "lon": 107.1839},
]


def osrm_body(key: str, waypoint_indices: list[int]) -> dict:
    """Minimal OSRM response with GeoJSON [lon, lat] geometry."""
    return {
        "code": "Ok",
        key: [{
            "distance": 250_000,
            "duration": 12_600,
            "geometry": {"coordinates": [[105.8542, 21.0285],
                                         [106.5, 20.6],
                                         [107.1839, 20.9101]]},
            "legs": [
                {"distance": 100_000, "duration": 5_400},
                {"distance": 150_000, "duration": 7_200},
            ],
        }],
        "waypoints": [{"waypoint_index": i} for i in waypoint_indices],
    }


@respx.mock
async def test_geometry_is_flipped_to_lat_lon_for_leaflet():
    respx.get(url__startswith="https://router.project-osrm.org/route").mock(
        return_value=httpx.Response(200, json=osrm_body("routes", [0, 1, 2]))
    )
    result = await route_with_geometry(STOPS, optimize=False)

    assert result["geometry_source"] == "osrm"
    # GeoJSON gives [lon, lat]; Leaflet needs [lat, lon].
    assert result["geometry"][0] == [21.0285, 105.8542]
    assert result["geometry"][-1] == [20.9101, 107.1839]
    assert result["total_distance_km"] == 250.0
    assert result["total_duration_min"] == 210


@respx.mock
async def test_unoptimized_route_keeps_the_given_order():
    respx.get(url__startswith="https://router.project-osrm.org/route").mock(
        return_value=httpx.Response(200, json=osrm_body("routes", [0, 1, 2]))
    )
    result = await route_with_geometry(STOPS, optimize=False)

    assert [s["name"] for s in result["stops"]] == ["Hà Nội", "Ninh Bình", "Hạ Long"]
    assert [s["arrival_order"] for s in result["stops"]] == [0, 1, 2]
    assert result["order_optimized"] is False


@respx.mock
async def test_optimized_route_inverts_the_waypoint_mapping():
    """OSRM /trip reports, per input stop, where it landed in the tour.

    Here input stop 1 (Ninh Bình) is visited last and input stop 2 (Hạ Long)
    second, so the visiting order must be Hà Nội -> Hạ Long -> Ninh Bình.
    """
    respx.get(url__startswith="https://router.project-osrm.org/trip").mock(
        return_value=httpx.Response(200, json=osrm_body("trips", [0, 2, 1]))
    )
    result = await route_with_geometry(STOPS, optimize=True)

    assert [s["name"] for s in result["stops"]] == ["Hà Nội", "Hạ Long", "Ninh Bình"]
    assert result["order_optimized"] is True
    assert [(leg["from_stop"], leg["to_stop"]) for leg in result["legs"]] == [
        ("Hà Nội", "Hạ Long"),
        ("Hạ Long", "Ninh Bình"),
    ]


@respx.mock
async def test_falls_back_to_straight_lines_when_osrm_is_unreachable():
    respx.get(url__startswith="https://router.project-osrm.org").mock(
        side_effect=httpx.ConnectError("offline")
    )
    result = await route_with_geometry(STOPS, optimize=False)

    assert result["geometry_source"] == "straight_line"
    # One vertex per stop, in the given order, so the map can still draw a line.
    assert result["geometry"] == [[s["lat"], s["lon"]] for s in STOPS]
    assert len(result["legs"]) == 2
    assert result["total_distance_km"] > 0
    assert result["order_optimized"] is False


@respx.mock
async def test_osrm_error_code_also_falls_back():
    respx.get(url__startswith="https://router.project-osrm.org").mock(
        return_value=httpx.Response(200, json={"code": "NoRoute"})
    )
    result = await route_with_geometry(STOPS)
    assert result["geometry_source"] == "straight_line"


async def test_single_stop_needs_no_routing():
    result = await route_with_geometry(STOPS[:1])
    assert result["legs"] == []
    assert result["total_distance_km"] == 0.0
    assert result["geometry"] == [[21.0285, 105.8542]]


@respx.mock
async def test_preview_route_order_strips_geometry_from_the_model_result():
    """The route tool feeds RouteCard the polyline; the model-facing result
    carries only ordering and numbers (the card already has the geometry)."""
    respx.get(url__startswith="https://router.project-osrm.org/trip").mock(
        return_value=httpx.Response(200, json=osrm_body("trips", [0, 1, 2]))
    )
    agent = SupervisorAgent()
    result = await agent._execute_tool("preview_route_order", {"stops": STOPS})

    assert "geometry" not in result
    assert set(result) == {
        "stops", "legs", "total_distance_km", "total_duration_min",
        "order_optimized", "geometry_source",
    }
    [card] = [e for e in drain_events() if hasattr(e, "geometry")]
    assert card.geometry_source == "osrm"
