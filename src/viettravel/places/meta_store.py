"""Admin-curated metadata for catalog places: images, tags, description.

Stored in the same SQLite file as everything else (table ``place_meta``) but
unlike the user-scoped repositories the rows are global content - one shared
copy shown on the map and in the destination picker, writable only by
admins through the API.

Images are URLs rather than uploads on purpose: the deployment mounts the
places dataset and the database read-only-ish volumes already, and URL-based
galleries keep the API stateless (any image host or CDN works).
"""

from __future__ import annotations

import json
import sqlite3
import time
import uuid
from contextlib import closing
from typing import Any

from viettravel.storage.sqlite_repo import connect, get_setting, set_setting
from viettravel.places.geo import normalize_text

MAX_DESCRIPTION_LEN = 2000
MAX_TAGS = 8
MAX_TAG_LEN = 30
MAX_IMAGES = 8
MAX_IMAGE_URL_LEN = 500

# app_settings key for the admin toggle "only use destinations that have an image".
REQUIRE_IMAGES_KEY = "places.require_images"

_CHUNK = 90  # stay far below SQLite's parameter limit


class MetaValidationError(ValueError):
    """Raised when admin input fails validation; maps to HTTP 422."""


def _normalize_tags(tags: list[str]) -> list[str]:
    cleaned: list[str] = []
    seen: set[str] = set()
    for tag in tags:
        if not isinstance(tag, str):
            raise MetaValidationError("Tags must be strings.")
        value = tag.strip()
        if not value:
            continue
        if len(value) > MAX_TAG_LEN:
            raise MetaValidationError(f"Tag '{value}' is longer than {MAX_TAG_LEN} characters.")
        key = value.casefold()
        if key in seen:
            continue
        seen.add(key)
        cleaned.append(value)
    if len(cleaned) > MAX_TAGS:
        raise MetaValidationError(f"At most {MAX_TAGS} tags per place.")
    return cleaned


def _normalize_images(images: list[str]) -> list[str]:
    cleaned: list[str] = []
    for url in images:
        if not isinstance(url, str):
            raise MetaValidationError("Image entries must be URL strings.")
        value = url.strip()
        if not value:
            continue
        if not value.lower().startswith(("http://", "https://")):
            raise MetaValidationError("Image must be an http(s) URL.")
        if len(value) > MAX_IMAGE_URL_LEN:
            raise MetaValidationError("Image URL is too long.")
        cleaned.append(value)
    if len(cleaned) > MAX_IMAGES:
        raise MetaValidationError(f"At most {MAX_IMAGES} images per place.")
    return cleaned


def get_meta(place_ids: list[str]) -> dict[str, dict[str, Any]]:
    """Metadata for the given place ids; ids without a row are absent."""
    unique = list(dict.fromkeys(pid for pid in place_ids if pid))
    out: dict[str, dict[str, Any]] = {}
    if not unique:
        return out
    with closing(connect()) as conn:
        for start in range(0, len(unique), _CHUNK):
            chunk = unique[start : start + _CHUNK]
            marks = ",".join("?" * len(chunk))
            rows = conn.execute(
                f"select place_id, description, tags, images from place_meta "
                f"where place_id in ({marks})",
                chunk,
            ).fetchall()
            for row in rows:
                try:
                    tags = json.loads(row["tags"])
                    images = json.loads(row["images"])
                except (TypeError, ValueError):
                    tags, images = [], []
                out[row["place_id"]] = {
                    "description": row["description"] or "",
                    "tags": tags if isinstance(tags, list) else [],
                    "images": images if isinstance(images, list) else [],
                }
    return out


def upsert_meta(
    place_id: str,
    *,
    description: str = "",
    tags: list[str] | None = None,
    images: list[str] | None = None,
    updated_by: str = "",
) -> dict[str, Any]:
    """Validate and store one place's metadata; returns what was stored.

    A row reduced to all-empty fields is deleted outright so the tag list
    and per-place lookups only ever reflect places that actually have data.
    """
    if not isinstance(description, str):
        raise MetaValidationError("Description must be a string.")
    description = description.strip()
    if len(description) > MAX_DESCRIPTION_LEN:
        raise MetaValidationError(
            f"Description is longer than {MAX_DESCRIPTION_LEN} characters."
        )
    clean_tags = _normalize_tags(list(tags or []))
    clean_images = _normalize_images(list(images or []))

    with closing(connect()) as conn, conn:
        if not description and not clean_tags and not clean_images:
            conn.execute("delete from place_meta where place_id = ?", (place_id,))
        else:
            conn.execute(
                "insert into place_meta "
                "(place_id, description, tags, images, updated_at, updated_by) "
                "values (?, ?, ?, ?, ?, ?) "
                "on conflict(place_id) do update set description = excluded.description, "
                "tags = excluded.tags, images = excluded.images, "
                "updated_at = excluded.updated_at, updated_by = excluded.updated_by",
                (
                    place_id,
                    description,
                    json.dumps(clean_tags, ensure_ascii=False),
                    json.dumps(clean_images, ensure_ascii=False),
                    time.time(),
                    updated_by,
                ),
            )
    return {"description": description, "tags": clean_tags, "images": clean_images}


# ------------------------------------------------------ admin local places


def create_custom_place(
    *,
    name: str,
    address: str,
    province_id: str,
    lat: float,
    lon: float,
    kind: str = "attraction",
    created_by: str = "",
) -> dict[str, Any]:
    """Create an admin-curated place that is absent from the OSM dataset."""
    name = name.strip()
    address = address.strip()
    province_id = province_id.strip()
    kind = kind.strip() or "attraction"
    if not name or len(name) > 160:
        raise MetaValidationError("Place name must be between 1 and 160 characters.")
    if not province_id:
        raise MetaValidationError("Province is required.")
    if not address or len(address) > 500:
        raise MetaValidationError("Address must be between 1 and 500 characters.")
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise MetaValidationError("Coordinates are outside the valid range.")
    place = {
        "id": f"local:{uuid.uuid4().hex}",
        "name": name,
        "name_norm": normalize_text(name),
        "address": address,
        "province_id": province_id,
        "lat": float(lat),
        "lon": float(lon),
        "kind": kind,
        "popularity": 50,
    }
    with closing(connect()) as conn, conn:
        conn.execute(
            "insert into custom_places "
            "(id, name, address, province_id, lat, lon, kind, popularity, created_at, created_by) "
            "values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                place["id"], place["name"], address, province_id,
                place["lat"], place["lon"],
                kind, place["popularity"], time.time(), created_by,
            ),
        )
    return place


def list_custom_places() -> list[dict[str, Any]]:
    with closing(connect()) as conn:
        rows = conn.execute(
            "select id, name, address, province_id, lat, lon, kind, popularity "
            "from custom_places order by created_at desc"
        ).fetchall()
    return [{**dict(row), "name_norm": normalize_text(row["name"])} for row in rows]


def get_custom_place(place_id: str) -> dict[str, Any] | None:
    with closing(connect()) as conn:
        row = conn.execute(
            "select id, name, address, province_id, lat, lon, kind, popularity "
            "from custom_places where id = ?", (place_id,)
        ).fetchone()
    return ({**dict(row), "name_norm": normalize_text(row["name"])}) if row else None


def tag_counts() -> list[dict[str, Any]]:
    """Distinct tags with how many places carry each, most common first.

    Grouping is case-insensitive (matching `place_ids_with_tag`); the
    first-seen spelling is kept for display.
    """
    grouped: dict[str, dict[str, Any]] = {}
    with closing(connect()) as conn:
        for row in conn.execute("select tags from place_meta"):
            try:
                tags = json.loads(row["tags"])
            except (TypeError, ValueError):
                continue
            for tag in tags if isinstance(tags, list) else []:
                if isinstance(tag, str) and tag.strip():
                    value = tag.strip()
                    entry = grouped.setdefault(
                        value.casefold(), {"tag": value, "count": 0}
                    )
                    entry["count"] += 1
    ranked = sorted(
        grouped.values(), key=lambda e: (-e["count"], e["tag"].casefold())
    )
    return [{"tag": e["tag"], "count": e["count"]} for e in ranked]


def place_ids_with_tag(tag: str, limit: int = 200) -> list[str]:
    """Place ids carrying exactly this tag (case-insensitive)."""
    needle = tag.strip().casefold()
    if not needle:
        return []
    ids: list[str] = []
    with closing(connect()) as conn:
        rows = conn.execute(
            "select place_id, tags from place_meta order by updated_at desc"
        ).fetchall()
    for row in rows:
        try:
            tags = json.loads(row["tags"])
        except (TypeError, ValueError):
            continue
        if any(isinstance(t, str) and t.strip().casefold() == needle for t in tags):
            ids.append(row["place_id"])
            if len(ids) >= limit:
                break
    return ids


# ------------------------------------------------------- image-only policy


def require_images_enabled() -> bool:
    """The admin toggle "only use destinations that have an image".

    Defaults to off when the setting cannot be read (e.g. the database is
    momentarily locked): hiding every destination over a transient read error
    would be worse than showing a few imageless ones.
    """
    try:
        return get_setting(REQUIRE_IMAGES_KEY) == "1"
    except sqlite3.Error:
        return False


def set_require_images(enabled: bool) -> None:
    set_setting(REQUIRE_IMAGES_KEY, "1" if enabled else "0")


def ids_with_images() -> set[str]:
    """Ids that can show at least one photo: the dataset's own image field or
    an admin-curated gallery.

    The image field only exists on the full per-province records - the compact
    search index that `catalog.all_places()` serves carries none.
    """
    from viettravel.places import catalog

    ids: set[str] = set()
    for province in catalog.load_manifest()["provinces"]:
        for place in catalog.province_places(province["id"]):
            if place.get("image"):
                ids.add(place["id"])
    with closing(connect()) as conn:
        rows = conn.execute("select place_id, images from place_meta").fetchall()
    for row in rows:
        try:
            images = json.loads(row["images"])
        except (TypeError, ValueError):
            continue
        if isinstance(images, list) and images:
            ids.add(row["place_id"])
    return ids
