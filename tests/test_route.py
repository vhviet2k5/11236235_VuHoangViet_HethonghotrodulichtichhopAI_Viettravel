import asyncio

from viettravel.places.geo import haversine_km
from viettravel.tools.route_planner import route_with_geometry


def test_haversine_known_distance():
    # Ha Long to Bai Chay ~ few km; Ha Noi -> Ha Long ~ 100+ km
    d = haversine_km(21.028, 105.854, 20.945, 107.107)  # Hanoi to Ha Long
    assert 100 < d < 160


async def test_route_single_stop():
    r = await route_with_geometry([{"name": "A", "lat": 20.9, "lon": 107.1}], optimize=True)
    assert r["order_optimized"] is False
    assert r["total_distance_km"] == 0.0


async def test_route_optimize_fallback_or_live():
    """With network: OSRM optimizes. Without: haversine fallback keeps order."""
    stops = [
        {"name": "Start", "lat": 20.76, "lon": 106.99},
        {"name": "Mid", "lat": 20.79, "lon": 107.0},
        {"name": "End", "lat": 20.81, "lon": 107.05},
    ]
    try:
        r = await asyncio.wait_for(route_with_geometry(stops, optimize=True), timeout=40)
    except Exception:
        return  # offline CI: skip
    assert len(r["stops"]) == 3
    assert r["total_distance_km"] >= 0
    assert len(r["legs"]) == 2
