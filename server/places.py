"""Places catalog + routing endpoints.

The web app reads the generated dataset straight from `web/public/data/places`,
so these endpoints exist for the parts the browser cannot do itself: routing
through OSRM, and serving the catalog to non-browser clients.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field

from viettravel.places import catalog
from viettravel.places.geo import normalize_text, places_within_corridor
from viettravel.places import meta_store
from viettravel.tools.route_planner import route_with_geometry

from .deps import RequestUser, get_request_user

router = APIRouter(prefix="/api")

# Wide enough to be useful on a long drive, tight enough that the response
# stays small and the client can render every pin.
MAX_CORRIDOR_KM = 100.0


class Waypoint(BaseModel):
    name: str = ""
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)


class RouteRequest(BaseModel):
    stops: list[Waypoint]
    optimize: bool = False


class AlongRouteRequest(BaseModel):
    origin: Waypoint
    destination: Waypoint
    waypoints: list[Waypoint] = Field(default_factory=list)
    corridor_km: float = Field(default=15.0, gt=0, le=MAX_CORRIDOR_KM)
    limit: int = Field(default=40, gt=0, le=200)
    optimize: bool = False


def _require_catalog() -> None:
    if not catalog.catalog_available():
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Places dataset not generated. Run scripts/build_places_dataset.py.",
        )


@router.get("/places/manifest")
async def places_manifest(_: RequestUser = Depends(get_request_user)) -> dict[str, Any]:
    """Dataset version, counts and the province list."""
    _require_catalog()
    return catalog.load_manifest()


@router.get("/places/search")
async def places_search(
    q: str = Query(default="", max_length=120),
    province: str | None = Query(default=None, max_length=80),
    kind: str | None = Query(default=None, max_length=40),
    limit: int = Query(default=10, gt=0, le=100),
    _: RequestUser = Depends(get_request_user),
) -> dict[str, Any]:
    _require_catalog()
    generated = catalog.search_places(q, province=province, kind=kind, limit=limit)
    needle = normalize_text(q)
    province_id = None
    if province:
        resolved = catalog.find_province(province)
        province_id = resolved["id"] if resolved else province
    custom = [
        p for p in meta_store.list_custom_places()
        if (not province_id or p["province_id"] == province_id)
        and (not kind or p["kind"] == kind)
        and (
            not needle
            or needle in normalize_text(f'{p["name"]} {p.get("address", "")}')
        )
    ]
    custom_ids = {p["id"] for p in custom}
    return {"places": [*custom, *(p for p in generated if p["id"] not in custom_ids)][:limit]}


@router.get("/places/custom")
async def custom_places(_: RequestUser = Depends(get_request_user)) -> dict[str, Any]:
    """Admin-added local places merged into the browser's generated catalog."""
    return {"places": meta_store.list_custom_places()}


@router.get("/places/meta")
async def places_meta(
    ids: str = Query(max_length=8000),
    _: RequestUser = Depends(get_request_user),
) -> dict[str, Any]:
    """Admin-curated metadata (images, tags, description) for the given ids.

    Only places that actually have metadata come back; the client treats a
    missing id as the empty default.
    """
    id_list = [part for part in (s.strip() for s in ids.split(",")) if part][:300]
    return {"meta": meta_store.get_meta(id_list)}


@router.get("/places/tags")
async def places_tags(_: RequestUser = Depends(get_request_user)) -> dict[str, Any]:
    """Distinct admin tags with counts - the destination picker's chip row."""
    return {"tags": meta_store.tag_counts()}


@router.get("/places/settings")
async def places_settings(_: RequestUser = Depends(get_request_user)) -> dict[str, Any]:
    """Admin-controlled place policy the clients need before rendering."""
    return {"require_images": meta_store.require_images_enabled()}


@router.get("/places/with-images")
async def places_with_images(_: RequestUser = Depends(get_request_user)) -> dict[str, Any]:
    """Ids of places that can show at least one photo (dataset or admin-curated).

    The compact catalog the browser keeps in memory has no image field, so the
    client needs this list to apply the admin's image-only filter without a
    metadata lookup per place.
    """
    _require_catalog()
    return {"ids": sorted(meta_store.ids_with_images())}


@router.get("/places/by-tag")
async def places_by_tag(
    tag: str = Query(max_length=40),
    q: str = Query(default="", max_length=120),
    limit: int = Query(default=30, gt=0, le=100),
    _: RequestUser = Depends(get_request_user),
) -> dict[str, Any]:
    """Catalog places carrying an admin tag, optionally name-filtered."""
    _require_catalog()
    by_id = {
        p["id"]: p for p in [*catalog.all_places(), *meta_store.list_custom_places()]
    }
    needle = normalize_text(q)
    # The admin's image-only filter also decides what a tag chip offers.
    imaged = (
        meta_store.ids_with_images()
        if meta_store.require_images_enabled()
        else None
    )
    out: list[dict[str, Any]] = []
    for place_id in meta_store.place_ids_with_tag(tag, limit=500):
        if imaged is not None and place_id not in imaged:
            continue
        place = by_id.get(place_id)
        if place is None:
            continue
        if needle and needle not in normalize_text(place["name"]):
            continue
        out.append(place)
        if len(out) >= limit:
            break
    out.sort(key=lambda p: -p["popularity"])
    return {"places": out[:limit]}


@router.post("/route")
async def build_route(
    body: RouteRequest, _: RequestUser = Depends(get_request_user)
) -> dict[str, Any]:
    """Road geometry and leg distances through the given stops."""
    if len(body.stops) < 2:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Need at least two stops")
    if len(body.stops) > 25:
        # OSRM's public /trip service refuses long tours outright.
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "At most 25 stops per route")
    stops = [s.model_dump() for s in body.stops]
    return await route_with_geometry(stops, optimize=body.optimize)


@router.post("/places/along-route")
async def places_along_route(
    body: AlongRouteRequest, _: RequestUser = Depends(get_request_user)
) -> dict[str, Any]:
    """Route from origin to destination plus catalog places near the road."""
    _require_catalog()
    stops = [body.origin.model_dump(), *(w.model_dump() for w in body.waypoints),
             body.destination.model_dump()]
    route = await route_with_geometry(stops, optimize=body.optimize)

    polyline = [(lat, lon) for lat, lon in route["geometry"]]
    nearby = places_within_corridor(
        polyline,
        [*catalog.all_places(), *meta_store.list_custom_places()],
        corridor_km=body.corridor_km,
        limit=body.limit,
    )
    if meta_store.require_images_enabled():
        imaged = meta_store.ids_with_images()
        nearby = [p for p in nearby if p["id"] in imaged]
    return {"route": route, "places": nearby, "corridor_km": body.corridor_km}
