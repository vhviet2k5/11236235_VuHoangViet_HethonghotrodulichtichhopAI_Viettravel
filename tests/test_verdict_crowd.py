from datetime import date

from viettravel.planner.verdict import combine_verdict
from viettravel.tools.crowd_estimator import estimate_crowd, _holiday_proximity


def test_go_when_all_good():
    v = combine_verdict({"verdict": "good", "summary": ""}, {"level": "low", "reasons": []})
    assert v["decision"] == "go"


def test_wait_when_bad_weather_and_high_crowd():
    v = combine_verdict(
        {"verdict": "bad", "summary": "storm"},
        {"level": "high", "reasons": ["Reunification Day holiday period"]},
    )
    assert v["decision"] == "wait_or_alternative"


def test_caution_middle_ground():
    v = combine_verdict({"verdict": "caution", "summary": "rain"}, {"level": "medium", "reasons": ["weekend"]})
    assert v["decision"] in ("caution", "wait_or_alternative")


def test_holiday_detection():
    assert _holiday_proximity(date(2026, 4, 30)) == "Reunification Day"
    assert _holiday_proximity(date(2026, 3, 3)) is None


async def test_crowd_weekend_higher_than_weekday():
    weekday = await estimate_crowd("Da Lat", visit_date=date(2026, 9, 16), news_digest={"items": []})  # Wed
    weekend = await estimate_crowd("Da Lat", visit_date=date(2026, 9, 19), news_digest={"items": []})  # Sat
    assert weekend["score"] > weekday["score"]
    assert weekend["level"] in ("low", "medium")
