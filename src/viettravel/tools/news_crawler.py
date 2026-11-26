"""News/event crawler via RSS feeds of major Vietnamese outlets (free).

Sources: VnExpress, Tuoi Tre. Sync (feedparser); call from async code via
asyncio.to_thread.
"""

from __future__ import annotations

import re
from typing import Any

import feedparser

FEEDS: list[dict[str, str]] = [
    {"name": "VnExpress Du lich", "url": "https://vnexpress.net/rss/du-lich.rss"},
    {"name": "VnExpress Tin tuc", "url": "https://vnexpress.net/rss/tin-moi-nhat.rss"},
    {"name": "Tuoi Tre Du lich", "url": "https://tuoitre.vn/rss/du-lich.rss"},
]

_TAG_RE = re.compile(r"<[^>]+>")
_ALIASES: dict[str, list[str]] = {
    "ha long": ["ha long", "halong", "quang ninh"],
    "da nang": ["da nang", "danang"],
    "nha trang": ["nha trang", "khanh hoa"],
    "phu quoc": ["phu quoc", "phuquoc", "kien giang"],
    "da lat": ["da lat", "dalat", "lam dong"],
    "sa pa": ["sa pa", "sapa", "lao cai"],
    "hoi an": ["hoi an", "hoian", "quang nam"],
    "hue": ["hue", "thua thien"],
    "ha noi": ["ha noi", "hanoi"],
    "ho chi minh": ["ho chi minh", "hcm", "saigon", "sai gon"],
    "cat ba": ["cat ba"],
    "vung tau": ["vung tau", "ba ria"],
    "mui ne": ["mui ne", "binh thuan"],
    "con dao": ["con dao"],
}


def _strip_html(text: str) -> str:
    return _TAG_RE.sub("", text or "").strip()


def fetch_all_feeds(max_per_feed: int = 30) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for feed in FEEDS:
        try:
            parsed = feedparser.parse(feed["url"])
        except Exception:
            continue
        for entry in parsed.entries[:max_per_feed]:
            summary_raw = getattr(entry, "summary", "") or ""
            items.append({
                "source": feed["name"],
                "title": _strip_html(getattr(entry, "title", "")),
                "summary": _strip_html(summary_raw)[:300],
                "link": getattr(entry, "link", ""),
                "published": getattr(entry, "published", ""),
                "tags": [t.get("term", "") for t in getattr(entry, "tags", [])],
            })
    return items


def _location_keys(location: str) -> list[str]:
    keys = [location.lower().strip()]
    for canonical, aliases in _ALIASES.items():
        if canonical in keys[0] or any(a in keys[0] for a in aliases):
            keys.extend(aliases)
            keys.append(canonical)
    return list(set(keys))


def digest_for_location(location: str, max_items: int = 8) -> dict[str, Any]:
    """Return recent news items relevant to a location (title/summary match)."""
    all_items = fetch_all_feeds()
    keys = _location_keys(location)
    matched = [
        it for it in all_items
        if any(k in it["title"].lower() or k in it["summary"].lower() for k in keys)
    ]
    return {"location": location, "items": matched[:max_items]}


if __name__ == "__main__":
    import json

    print(json.dumps(digest_for_location("Ha Long"), ensure_ascii=False, indent=2)[:2000])
