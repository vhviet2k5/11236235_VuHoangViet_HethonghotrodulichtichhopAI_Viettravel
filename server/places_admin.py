"""Admin endpoints for destination images and metadata.

Every route here requires an admin bearer token (see `get_admin_user`);
regular accounts read the same data through the public endpoints in
`server/places.py` but can never write it.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any
import uuid

import httpx
from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile, status
from pydantic import BaseModel, Field

from viettravel.config import get_settings
from viettravel.places import catalog
from viettravel.places.geo import normalize_text
from viettravel.places import meta_store
from viettravel.places.meta_store import (
    MetaValidationError,
    get_meta,
    place_ids_with_tag,
    upsert_meta,
)
from viettravel.tools.geocode import geocode

from .deps import RequestUser, get_admin_user

router = APIRouter(prefix="/api/admin", dependencies=[Depends(get_admin_user)])

MAX_LIST = 100
MAX_UPLOAD_BYTES = 8 * 1024 * 1024
LOCAL_PLACE_KINDS = {
    "attraction", "viewpoint", "beach", "museum", "historic", "nature",
    "waterfall", "mountain", "cave", "hot_spring", "park", "religious",
    "theme_park", "artwork", "restaurant", "cafe", "hotel", "homestay",
}
ADMIN_AREAS_API = "https://provinces.open-api.vn/api/v1"
CURRENT_ADMIN_AREAS_API = "https://provinces.open-api.vn/api/v2"
_admin_area_cache: dict[str, Any] = {}


class PlaceMetaUpdate(BaseModel):
    description: str = ""
    tags: list[str] = Field(default_factory=list, max_length=16)
    images: list[str] = Field(default_factory=list, max_length=16)


class PlaceSettingsUpdate(BaseModel):
    require_images: bool


class LocalPlaceCreate(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    address: str = Field(min_length=1, max_length=500)
    province_id: str = Field(min_length=1, max_length=80)
    kind: str = Field(default="attraction", max_length=40)
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    description: str = Field(default="", max_length=2000)


class AddressLookup(BaseModel):
    address: str = Field(min_length=3, max_length=500)
    province_id: str = Field(min_length=1, max_length=80)
    area: str = Field(default="", max_length=160)
    ward: str = Field(default="", max_length=160)


def _division_name(value: str) -> str:
    """Comparable province name without its administrative prefix."""
    normalized = normalize_text(value)
    for prefix in ("thanh pho ", "tinh "):
        if normalized.startswith(prefix):
            return normalized[len(prefix):]
    return normalized


async def _fetch_admin_json(path: str) -> Any:
    cached = _admin_area_cache.get(path)
    if cached is not None:
        return cached
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            response = await client.get(f"{ADMIN_AREAS_API}{path}")
            response.raise_for_status()
            data = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            "Không tải được danh sách đơn vị hành chính. Vui lòng thử lại.",
        ) from exc
    _admin_area_cache[path] = data
    return data


async def _fetch_current_admin_json(path: str) -> Any:
    cache_key = f"v2:{path}"
    cached = _admin_area_cache.get(cache_key)
    if cached is not None:
        return cached
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            response = await client.get(f"{CURRENT_ADMIN_AREAS_API}{path}")
            response.raise_for_status()
            data = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            "Không tải được danh sách phường/xã hiện hành. Vui lòng thử lại.",
        ) from exc
    _admin_area_cache[cache_key] = data
    return data


@router.get("/administrative-areas")
async def admin_districts(
    province_id: str = Query(min_length=1, max_length=80),
    _: RequestUser = Depends(get_admin_user),
) -> dict[str, Any]:
    """Legacy cities/districts mapped into the app's current 34 provinces."""
    province = catalog.get_province(province_id)
    if province is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown province")
    names = {
        _division_name(value)
        for value in [province["name"], *province.get("aliases", [])]
        if value
    }
    legacy_provinces = await _fetch_admin_json("/p/")
    matches = [
        item for item in legacy_provinces
        if _division_name(str(item.get("name", ""))) in names
    ]
    areas: list[dict[str, Any]] = []
    seen: set[int] = set()
    for legacy in matches:
        detail = await _fetch_admin_json(f'/p/{legacy["code"]}?depth=2')
        for item in detail.get("districts") or []:
            code = int(item["code"])
            if code in seen:
                continue
            seen.add(code)
            areas.append({"code": code, "name": item["name"]})
    areas.sort(key=lambda item: normalize_text(item["name"]))
    return {"areas": areas}


@router.get("/administrative-wards")
async def admin_wards(
    area_code: int = Query(gt=0),
    province_id: str = Query(min_length=1, max_length=80),
    _: RequestUser = Depends(get_admin_user),
) -> dict[str, Any]:
    """Legacy area wards plus current wards of its merged 34-province unit."""
    province = catalog.get_province(province_id)
    if province is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown province")
    detail = await _fetch_admin_json(f"/d/{area_code}?depth=2")
    # Current Vietnam uses province -> ward directly. We keep the familiar
    # district selector for address entry, then merge current wards so new
    # names such as "Phường Nam Hoa Lư" remain selectable.
    current_provinces = await _fetch_current_admin_json("/p/")
    current = next(
        (
            item for item in current_provinces
            if _division_name(str(item.get("name", "")))
            == _division_name(province["name"])
        ),
        None,
    )
    current_wards = (
        await _fetch_current_admin_json(f'/w/?province={current["code"]}')
        if current else []
    )
    by_code = {
        int(item["code"]): {"code": int(item["code"]), "name": item["name"]}
        for item in (detail.get("wards") or [])
    }
    for item in current_wards or []:
        by_code[int(item["code"])] = {
            "code": int(item["code"]), "name": item["name"]
        }
    wards = list(by_code.values())
    wards.sort(key=lambda item: normalize_text(item["name"]))
    return {"wards": wards}


def _require_catalog() -> None:
    if not catalog.catalog_available():
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Places dataset not generated. Run scripts/build_places_dataset.py.",
        )


EMPTY_META = {"description": "", "tags": [], "images": []}


def _place_row(place: dict[str, Any], metas: dict[str, dict[str, Any]]) -> dict[str, Any]:
    province = catalog.get_province(place["province_id"])
    return {
        "id": place["id"],
        "name": place["name"],
        "name_en": place.get("name_en", ""),
        "address": place.get("address", ""),
        "lat": place["lat"],
        "lon": place["lon"],
        "kind": place["kind"],
        "popularity": place["popularity"],
        "province": province["name"] if province else place.get("province", place["province_id"]),
        "meta": metas.get(place["id"], dict(EMPTY_META)),
        # What the dataset already knows (OSM/wikidata): shown in the admin
        # editor as context and usable to prefill images and description.
        "catalog_description": place.get("description", ""),
        "catalog_image": place.get("image", ""),
        "website": place.get("website", ""),
    }


def _get_any_place(place_id: str) -> dict[str, Any] | None:
    return catalog.get_place(place_id) or meta_store.get_custom_place(place_id)


def _custom_matches(
    q: str, province: str | None, kind: str | None
) -> list[dict[str, Any]]:
    needle = normalize_text(q)
    province_id: str | None = None
    if province:
        resolved = catalog.find_province(province)
        province_id = resolved["id"] if resolved else province
    rows: list[dict[str, Any]] = []
    for place in meta_store.list_custom_places():
        if province_id and place["province_id"] != province_id:
            continue
        if kind and place["kind"] != kind:
            continue
        if needle and needle not in normalize_text(
            f'{place["name"]} {place.get("address", "")}'
        ):
            continue
        rows.append(place)
    return rows


def _tag_filtered_places(
    tag: str,
    q: str,
    province: str | None,
    kind: str | None,
    limit: int,
) -> list[dict[str, Any]]:
    """Places carrying `tag`, ranked by popularity.

    Starts from the tagged ids rather than post-filtering a ranked search -
    a tagged place buried at popularity rank 400 must still be findable.
    """
    province_id: str | None = None
    if province:
        resolved = catalog.find_province(province)
        province_id = resolved["id"] if resolved else "no-such-province"
    needle = normalize_text(q)

    by_id = {
        p["id"]: p for p in [*catalog.all_places(), *meta_store.list_custom_places()]
    }
    matches: list[dict[str, Any]] = []
    for place_id in place_ids_with_tag(tag, limit=500):
        place = by_id.get(place_id)
        if place is None:
            continue
        if kind and place["kind"] != kind:
            continue
        if province_id and place["province_id"] != province_id:
            continue
        if needle and needle not in normalize_text(place["name"]):
            continue
        matches.append(place)
    matches.sort(key=lambda p: -p["popularity"])
    return matches[:limit]


@router.get("/places")
def admin_list_places(
    q: str = Query(default="", max_length=120),
    province: str | None = Query(default=None, max_length=80),
    kind: str | None = Query(default=None, max_length=40),
    tag: str | None = Query(default=None, max_length=40),
    limit: int = Query(default=50, gt=0, le=MAX_LIST),
    _: RequestUser = Depends(get_admin_user),
) -> dict[str, Any]:
    """Catalog places matching the filters, each merged with its metadata."""
    _require_catalog()
    if tag:
        places = _tag_filtered_places(tag, q, province, kind, limit)
    else:
        custom = _custom_matches(q, province, kind)
        custom_ids = {p["id"] for p in custom}
        generated = catalog.search_places(q, province=province, kind=kind, limit=limit)
        places = [*custom, *(p for p in generated if p["id"] not in custom_ids)][:limit]
    metas = get_meta([p["id"] for p in places])
    return {"places": [_place_row(p, metas) for p in places], "count": len(places)}


@router.get("/places/{place_id}/meta")
def admin_get_place_meta(
    place_id: str,
    _: RequestUser = Depends(get_admin_user),
) -> dict[str, Any]:
    """One place with its metadata - the editor's initial state."""
    _require_catalog()
    place = _get_any_place(place_id)
    if place is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown place id")
    metas = get_meta([place_id])
    return _place_row(place, metas)


@router.put("/places/{place_id}/meta")
def admin_put_place_meta(
    place_id: str,
    body: PlaceMetaUpdate,
    user: RequestUser = Depends(get_admin_user),
) -> dict[str, Any]:
    """Create or replace the metadata (images, tags, description) of a place."""
    _require_catalog()
    place = _get_any_place(place_id)
    if place is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown place id")
    try:
        meta = upsert_meta(
            place_id,
            description=body.description,
            tags=body.tags,
            images=body.images,
            updated_by=user.user_id,
        )
    except MetaValidationError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    return {"place_id": place_id, "name": place["name"], "meta": meta}


@router.post("/places", status_code=201)
def admin_create_place(
    body: LocalPlaceCreate,
    user: RequestUser = Depends(get_admin_user),
) -> dict[str, Any]:
    """Add a local attraction/business that is absent from the OSM catalog."""
    _require_catalog()
    if catalog.get_province(body.province_id) is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Unknown province")
    if body.kind not in LOCAL_PLACE_KINDS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Unsupported place type")
    try:
        place = meta_store.create_custom_place(
            name=body.name,
            address=body.address,
            province_id=body.province_id,
            lat=body.lat,
            lon=body.lon,
            kind=body.kind,
            created_by=user.user_id,
        )
        meta_store.upsert_meta(
            place["id"], description=body.description, updated_by=user.user_id
        )
    except MetaValidationError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    return _place_row(place, get_meta([place["id"]]))


@router.post("/place-geocode")
async def admin_geocode_place(
    body: AddressLookup,
    _: RequestUser = Depends(get_admin_user),
) -> dict[str, Any]:
    """Convert a human address into a map pin using OpenStreetMap Nominatim."""
    province = catalog.get_province(body.province_id)
    if province is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Unknown province")
    street = body.address.strip()
    ward = body.ward.strip()
    area = body.area.strip()
    province_name = province["name"]

    def query_of(*parts: str) -> str:
        unique: list[str] = []
        seen: set[str] = set()
        for part in parts:
            value = part.strip()
            key = normalize_text(value)
            if value and key not in seen:
                seen.add(key)
                unique.append(value)
        return ", ".join(unique)

    # Nominatim often has a ward or street but not every Vietnamese house
    # number/alley. Search from most to least precise instead of rejecting an
    # otherwise complete form when the first exact query has no result.
    candidates = [
        ("exact", query_of(street, ward, area, province_name, "Việt Nam")),
        ("street", query_of(street, ward, province_name, "Việt Nam")),
        ("ward", query_of(ward, area, province_name, "Việt Nam")),
        ("ward", query_of(ward, province_name, "Việt Nam")),
        ("area", query_of(area, province_name, "Việt Nam")),
    ]
    # Older clients sent an already-composed address. Keep that path working
    # without appending the province a second time.
    if not ward and not area:
        suffix = "" if normalize_text(province_name) in normalize_text(street) else province_name
        candidates = [("exact", query_of(street, suffix, "Việt Nam"))]

    tried: set[str] = set()
    for precision, query in candidates:
        if not query or query in tried:
            continue
        tried.add(query)
        try:
            result = await geocode(query)
        except httpx.HTTPError as exc:
            raise HTTPException(
                status.HTTP_502_BAD_GATEWAY,
                "Dịch vụ tìm địa chỉ đang tạm thời không phản hồi. Vui lòng thử lại.",
            ) from exc
        if result is None:
            continue
        display_name = result.get("display_name", "")
        normalized = normalize_text(display_name)
        if "viet nam" not in normalized and "vietnam" not in normalized:
            continue
        return {
            "lat": result["lat"],
            "lon": result["lon"],
            "display_name": display_name,
            "precision": precision,
        }
    raise HTTPException(
        status.HTTP_404_NOT_FOUND,
        "Không định vị được khu vực đã chọn. Bạn vẫn có thể bấm trực tiếp lên bản đồ để đặt ghim.",
    )


def _image_extension(data: bytes) -> str | None:
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return ".gif"
    if len(data) >= 12 and data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return ".webp"
    return None


@router.post("/place-images", status_code=201)
async def admin_upload_place_image(
    request: Request,
    image: UploadFile = File(...),
    _: RequestUser = Depends(get_admin_user),
) -> dict[str, str]:
    """Store one validated image in the persistent data volume."""
    data = await image.read(MAX_UPLOAD_BYTES + 1)
    await image.close()
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "Image must be 8 MB or smaller")
    extension = _image_extension(data)
    if extension is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Only JPEG, PNG, GIF and WebP images are supported",
        )
    relative = Path("places") / f"{uuid.uuid4().hex}{extension}"
    upload_root = Path(get_settings().database_path).resolve().parent / "uploads"
    target = upload_root / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    url = f"{str(request.base_url).rstrip('/')}/uploads/{relative.as_posix()}"
    return {"url": url}


@router.put("/settings")
def admin_put_place_settings(
    body: PlaceSettingsUpdate,
    _: RequestUser = Depends(get_admin_user),
) -> dict[str, Any]:
    """Toggle app-wide place policy, e.g. "only use destinations with images"."""
    meta_store.set_require_images(body.require_images)
    return {"require_images": body.require_images}
