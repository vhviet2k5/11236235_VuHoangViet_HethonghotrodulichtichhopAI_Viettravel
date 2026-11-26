"""The conditions tools: check_conditions (weather+crowd combined) and
find_good_weather_window (forecast-horizon scan)."""

from __future__ import annotations

import datetime

import pytest
import respx

import viettravel.agent.supervisor as sup
from viettravel.agent.registry import ToolError
from viettravel.protocol.events import TrafficAlert, WeatherCard

# cards() helper plus the places-catalog fixture (imported fixtures apply here).
from test_place_tools import cards, fixture_catalog  # noqa: F401


def mock_weather(monkeypatch, verdict="good", days=3):
    async def fake_run(location, start=None, end=None):
        return {
            "location": location,
            "display_name": f"{location}, Vietnam",
            "days": [
                {"date": f"2026-09-{10 + i}", "temp_min": 24, "temp_max": 31,
                 "rain_chance": 20, "conditions": "Clear sky", "weather_code": 1}
                for i in range(days)
            ],
            "verdict": verdict,
            "summary": f"mock {verdict}",
        }

    monkeypatch.setattr(sup, "run_weather_agent", fake_run)


def mock_news(monkeypatch, level="low"):
    async def fake_run(location, visit_date=None):
        return {
            "location": location,
            "level": level,
            "reasons": ["mock reason"] if level != "low" else [],
            "related_news_titles": [],
            "news_items": [{"title": "Mock headline", "source": "mock"}],
        }

    monkeypatch.setattr(sup, "run_news_agent", fake_run)


async def test_check_conditions_combines_verdicts_and_emits_both_cards(monkeypatch):
    mock_weather(monkeypatch, verdict="bad")
    mock_news(monkeypatch, level="high")
    agent = sup.SupervisorAgent()

    result = await agent._execute_tool("check_conditions", {"location": "Ha Long"})

    # bad weather (3) + high crowd (2) >= 4 -> wait_or_alternative
    assert result["decision"] == "wait_or_alternative"
    assert result["weather"]["verdict"] == "bad"
    assert result["crowd"]["level"] == "high"
    emitted = cards(object)  # single drain: cards() empties the queue
    assert any(isinstance(e, WeatherCard) for e in emitted)
    assert any(isinstance(e, TrafficAlert) for e in emitted)


async def test_check_conditions_good_conditions_mean_go(monkeypatch):
    mock_weather(monkeypatch, verdict="good")
    mock_news(monkeypatch, level="low")
    agent = sup.SupervisorAgent()

    result = await agent._execute_tool("check_conditions", {"location": "Da Lat"})
    assert result["decision"] == "go"
    assert result["penalty"] == 0


async def test_check_conditions_flags_beyond_horizon_dates(monkeypatch):
    mock_weather(monkeypatch)
    mock_news(monkeypatch)
    agent = sup.SupervisorAgent()

    result = await agent._execute_tool(
        "check_conditions", {"location": "Hue", "start_date": "2027-05-01"}
    )
    assert "horizon" in result["note"]
    assert result["forecast_checked"] is False
    assert result["should_confirm"] is False
    assert not any(isinstance(e, (WeatherCard, TrafficAlert)) for e in cards(object))


async def test_find_good_weather_window_prefers_dry_days(monkeypatch):
    agent = sup.SupervisorAgent()

    async def fake_forecast(lat, lon, start=None, end=None):
        def day(offset, rain):
            d = start + datetime.timedelta(days=offset)
            return {
                "date": d.isoformat(), "temp_min": 24, "temp_max": 30,
                "rain_chance": rain, "conditions": "Clear" if rain < 40 else "Rain",
                "weather_code": 61 if rain >= 40 else 1,
            }

        # First week soaked, second week dry: the dry window must win.
        return {"days": [day(i, 80 if i < 7 else 10) for i in range(14)],
                "verdict": "caution", "summary": "mock"}

    monkeypatch.setattr(sup, "get_forecast", fake_forecast)
    result = await agent._execute_tool(
        "find_good_weather_window", {"location": "Da Lat", "start_date": "2026-09-10", "days": 7}
    )

    assert result["best_window"]["start_date"] == "2026-09-17"
    assert result["best_window"]["verdict"] == "good"
    assert result["best_window"]["score"] == 0
    assert all(w["score"] > 0 for w in result["alternatives"])


@respx.mock
async def test_find_good_weather_window_resolves_catalog_names_without_geocoding(monkeypatch):
    """'vinh ha long' resolves from the fixture catalog - no HTTP at all."""
    agent = sup.SupervisorAgent()

    async def fake_forecast(lat, lon, start=None, end=None):
        assert (lat, lon) == (20.9101, 107.1839)
        return {"days": [{"date": start.isoformat(), "temp_min": 24, "temp_max": 30,
                          "rain_chance": 10, "conditions": "Clear sky", "weather_code": 1}],
                "verdict": "good", "summary": "mock"}

    monkeypatch.setattr(sup, "get_forecast", fake_forecast)
    result = await agent._execute_tool("find_good_weather_window", {"location": "vinh ha long"})
    assert result["location"] == "Vịnh Hạ Long"
    assert result["best_window"]["score"] == 0


async def test_add_cost_note_rejects_non_positive_amounts():
    from test_trip_tools import FakeTripStore
    store = FakeTripStore()
    agent = sup.SupervisorAgent(trips=store)
    trip = await agent._execute_tool("create_trip", {"title": "X"})

    for bad in (0, -50_000):
        with pytest.raises(ToolError) as excinfo:
            await agent._execute_tool("add_cost_note", {"trip_id": trip["trip_id"], "amount": bad})
        assert excinfo.value.error_class == "validation"


async def test_unknown_trip_is_not_found_not_an_error_dict():
    from test_trip_tools import FakeTripStore
    agent = sup.SupervisorAgent(trips=FakeTripStore())

    with pytest.raises(ToolError) as excinfo:
        await agent._execute_tool("get_trip_detail", {"trip_id": "missing"})
    assert excinfo.value.error_class == "not_found"
