"""Geodesic helpers behind corridor selection."""

from viettravel.places.geo import (
    bbox_contains,
    bbox_of,
    haversine_km,
    normalize_text,
    places_within_corridor,
    point_to_polyline_km,
    point_to_segment_km,
)

# Roughly the Hanoi -> Ha Long road, sampled every few tens of km.
HANOI = (21.0285, 105.8542)
HA_LONG = (20.9101, 107.1839)
ROUTE = [HANOI, (21.0, 106.2), (20.95, 106.6), (20.93, 106.9), HA_LONG]


def test_point_on_the_line_is_zero_away():
    assert point_to_polyline_km((21.0, 106.2), ROUTE) < 0.01


def test_point_to_segment_matches_haversine_at_the_ends():
    a, b = (21.0, 105.0), (21.0, 106.0)
    # A point beyond the end of the segment clamps to that endpoint.
    far = (21.0, 107.0)
    assert abs(point_to_segment_km(far, a, b) - haversine_km(*far, *b)) < 0.5


def test_perpendicular_offset_is_about_right():
    # One degree of latitude is ~111 km, so a point 0.1 deg north of a
    # west-east segment sits ~11 km off it.
    a, b = (21.0, 105.0), (21.0, 106.0)
    assert 10.5 < point_to_segment_km((21.1, 105.5), a, b) < 11.5


def test_corridor_includes_near_and_excludes_far():
    places = [
        {"id": "near", "name": "Near", "lat": 20.99, "lon": 106.2, "popularity": 50},
        {"id": "far", "name": "Far", "lat": 22.5, "lon": 106.2, "popularity": 90},
    ]
    hits = places_within_corridor(ROUTE, places, corridor_km=15)
    assert [h["id"] for h in hits] == ["near"]
    assert hits[0]["distance_from_route_km"] < 15


def test_corridor_reports_progress_along_the_route():
    start = {"id": "s", "name": "S", "lat": HANOI[0], "lon": HANOI[1]}
    end = {"id": "e", "name": "E", "lat": HA_LONG[0], "lon": HA_LONG[1]}
    hits = {h["id"]: h for h in places_within_corridor(ROUTE, [start, end], corridor_km=5)}
    assert hits["s"]["route_progress"] < 0.1
    assert hits["e"]["route_progress"] > 0.9


def test_corridor_widening_admits_more_places():
    places = [{"id": "mid", "name": "Mid", "lat": 21.2, "lon": 106.2, "popularity": 10}]
    assert places_within_corridor(ROUTE, places, corridor_km=10) == []
    assert len(places_within_corridor(ROUTE, places, corridor_km=40)) == 1


def test_empty_polyline_yields_nothing():
    assert places_within_corridor([], [{"id": "a", "name": "A", "lat": 21.0, "lon": 106.0}]) == []
    assert point_to_polyline_km(HANOI, []) == float("inf")


def test_bbox_of_pads_outwards():
    tight = bbox_of(ROUTE)
    padded = bbox_of(ROUTE, pad_km=50)
    assert padded[0] < tight[0] and padded[2] > tight[2]
    assert bbox_contains(padded, *HANOI)
    assert not bbox_contains(tight, 25.0, 106.0)


def test_normalize_text_folds_vietnamese():
    assert normalize_text("Đà Lạt") == "da lat"
    assert normalize_text("Vịnh Hạ Long") == "vinh ha long"
    assert normalize_text("  Thừa   Thiên  Huế ") == "thua thien hue"
    assert normalize_text("Đồng Văn") == "dong van"
