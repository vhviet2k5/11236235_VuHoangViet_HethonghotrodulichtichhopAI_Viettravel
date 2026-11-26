from viettravel.protocol.events import (
    AgentMessage,
    AskUser,
    MapCard,
    PlaceRef,
    PlanCard,
    PlanDay,
    PlanStop,
    Refusal,
    RouteCard,
    TrafficAlert,
    WeatherCard,
    parse_event,
    serialize_event,
)


def test_event_roundtrip_all_types():
    events = [
        AgentMessage(text="hello", lang="vi"),
        WeatherCard(location="Ha Long", date_range="2026-08-22..2026-08-24",
                    days=[{"date": "2026-08-22", "temp_min": 26, "temp_max": 33,
                           "rain_chance": 10, "conditions": "Clear sky"}],
                    verdict="good", summary="nice"),
        TrafficAlert(level="medium", reason="weekend"),
        PlanCard(title="Trip", destination="Ha Long",
                 days=[PlanDay(date="2026-08-22", stops=[PlanStop(name="Ti Top")])]),
        RouteCard(total_distance_km=19.7),
        MapCard(title="Along the way",
                places=[PlaceRef(id="osm:node:1", name="Ti Top", lat=20.8, lon=107.1)],
                route_geometry=[[21.0, 105.8], [20.9, 107.2]]),
        AskUser(question_id="q1", question="Which region?",
                options=[{"value": "north", "label": "North"}]),
        Refusal(reason="off_topic", message="no"),
    ]
    for ev in events:
        data = serialize_event(ev)
        assert data["type"] == type(ev).model_fields["type"].default
        parsed = parse_event(data)
        assert type(parsed) is type(ev)


def test_route_card_geometry_defaults_keep_old_payloads_valid():
    """Pre-geometry route_card JSON must still parse."""
    legacy = {"type": "route_card", "stops": [], "legs": [],
              "total_distance_km": 12.0, "total_duration_min": 30.0,
              "order_optimized": True}
    parsed = parse_event(legacy)
    assert parsed.geometry == []
    assert parsed.geometry_source == "osrm"


def test_map_card_survives_a_roundtrip_with_its_geometry():
    card = MapCard(
        title="Hà Nội -> Hạ Long",
        places=[PlaceRef(name="Tràng An", lat=20.6, lon=106.5, distance_from_route_km=2.4)],
        origin=PlaceRef(name="Hà Nội", lat=21.0285, lon=105.8542),
        destination=PlaceRef(name="Vịnh Hạ Long", lat=20.9101, lon=107.1839),
        route_geometry=[[21.0285, 105.8542], [20.9101, 107.1839]],
        geometry_source="straight_line",
        corridor_km=15,
        total_distance_km=170.8,
    )
    parsed = parse_event(serialize_event(card))
    assert parsed.origin.name == "Hà Nội"
    assert parsed.places[0].distance_from_route_km == 2.4
    assert parsed.route_geometry == [[21.0285, 105.8542], [20.9101, 107.1839]]
    assert parsed.geometry_source == "straight_line"


def test_parse_unknown_type_raises():
    import pytest

    with pytest.raises(ValueError):
        parse_event({"type": "nope"})
