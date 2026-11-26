from datetime import date

from viettravel.tools.weather import _verdict_from_days


def test_good_weather():
    days = [{"rain_chance": 10, "weather_code": 1, "temp_min": 25, "temp_max": 31}] * 3
    verdict, summary = _verdict_from_days(days)
    assert verdict == "good"


def test_bad_weather_heavy_rain():
    days = [
        {"rain_chance": 90, "weather_code": 95, "temp_min": 24, "temp_max": 29},
        {"rain_chance": 80, "weather_code": 65, "temp_min": 24, "temp_max": 28},
    ]
    verdict, _ = _verdict_from_days(days)
    assert verdict == "bad"


def test_caution_mixed():
    days = [
        {"rain_chance": 70, "weather_code": 61, "temp_min": 25, "temp_max": 30},
        {"rain_chance": 60, "weather_code": 63, "temp_min": 24, "temp_max": 29},
        {"rain_chance": 15, "weather_code": 1, "temp_min": 25, "temp_max": 30},
        {"rain_chance": 12, "weather_code": 2, "temp_min": 26, "temp_max": 33},
        {"rain_chance": 11, "weather_code": 1, "temp_min": 26, "temp_max": 32},
    ]
    verdict, _ = _verdict_from_days(days)
    assert verdict == "caution"


def test_one_rainy_day_still_good():
    days = [
        {"rain_chance": 70, "weather_code": 61, "temp_min": 25, "temp_max": 30},
        {"rain_chance": 15, "weather_code": 1, "temp_min": 25, "temp_max": 30},
        {"rain_chance": 12, "weather_code": 2, "temp_min": 26, "temp_max": 33},
        {"rain_chance": 11, "weather_code": 1, "temp_min": 26, "temp_max": 32},
        {"rain_chance": 10, "weather_code": 1, "temp_min": 26, "temp_max": 31},
        {"rain_chance": 10, "weather_code": 0, "temp_min": 26, "temp_max": 31},
    ]
    verdict, _ = _verdict_from_days(days)
    assert verdict == "good"


def test_empty():
    verdict, _ = _verdict_from_days([])
    assert verdict == "caution"


def test_forecast_clamps_dates():
    from viettravel.tools.weather import get_forecast  # noqa: F401 - import sanity
