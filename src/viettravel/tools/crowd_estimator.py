"""Crowd/congestion estimator.

Combines news signals with time-based heuristics (Vietnamese public holidays,
weekends, peak season) into a low/medium/high crowding level.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from viettravel.tools.news_crawler import digest_for_location

# Vietnamese public holidays (fixed-date ones; Lunar New Year approximated by
# common Gregorian window since exact conversion needs lunar calendar).
_HOLIDAY_WINDOWS: list[tuple[int, int, int, int, str]] = [
    # (month, day, span_days_before, span_days_after, name)
    (1, 1, 1, 2, "New Year"),
    (4, 30, 1, 2, "Reunification Day"),
    (5, 1, 0, 2, "Labour Day"),
    (9, 2, 0, 2, "National Day"),
]

_TET_HINT_MONTHS = {(1,), (2,)}  # Tet falls Jan/Feb; checked via keyword below

PEAK_SEASONS = {
    "default": [(6, 8)],          # summer holidays
}


def _holiday_proximity(d: date) -> str | None:
    for month, day, before, after, name in _HOLIDAY_WINDOWS:
        hol = date(d.year, month, day)
        if hol - timedelta(days=before) <= d <= hol + timedelta(days=after):
            return name
    return None


async def estimate_crowd(
    location: str,
    visit_date: date | None = None,
    news_digest: dict[str, Any] | None = None,
) -> dict[str, Any]:
    visit_date = visit_date or date.today()
    reasons: list[str] = []
    score = 0

    weekday = visit_date.weekday()  # Sat=5 Sun=6
    if weekday >= 5:
        score += 2
        reasons.append("weekend")

    holiday = _holiday_proximity(visit_date)
    if holiday:
        score += 3
        reasons.append(f"{holiday} holiday period")

    if visit_date.month in (1, 2):
        # Tet window heuristic — news agent should confirm
        score += 2
        reasons.append("possible Tet holiday season")

    peak_months = PEAK_SEASONS["default"]
    if any(m <= visit_date.month <= M for m, M in peak_months):
        score += 1
        reasons.append("peak summer season")

    # News signals: crowding keywords in destination news
    if news_digest is None:
        try:
            news_digest = digest_for_location(location)
        except Exception:
            news_digest = {"items": []}

    crowd_keywords = ["qua tai", "overload", "crowded", "dong duc", "chet doc", "khan cap",
                      "jam", "tac duong", "overflow", "du khach", "tourists flock"]
    hits = 0
    matched_titles: list[str] = []
    for item in news_digest.get("items", []):
        text = (item.get("title", "") + " " + item.get("summary", "")).lower()
        if any(k in text for k in crowd_keywords):
            hits += 1
            matched_titles.append(item.get("title", ""))

    if hits >= 3:
        score += 3
        reasons.append(f"{hits} news reports mention crowds/traffic")
    elif hits >= 1:
        score += 1
        reasons.append(f"{hits} news report(s) mention crowds/traffic")

    level = "low" if score <= 1 else ("medium" if score <= 3 else "high")
    return {
        "location": location,
        "date": visit_date.isoformat(),
        "level": level,
        "score": score,
        "reasons": reasons,
        "related_news_titles": matched_titles[:3],
    }
