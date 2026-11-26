"""Offline catalog of Vietnamese provinces and travel places."""

from viettravel.places.catalog import (
    CatalogUnavailable,
    all_places,
    catalog_available,
    find_province,
    get_place,
    get_province,
    list_provinces,
    load_manifest,
    province_places,
    reset_cache,
    search_places,
)
from viettravel.places.geo import (
    bbox_contains,
    bbox_of,
    haversine_km,
    normalize_text,
    places_within_corridor,
    point_to_polyline_km,
    point_to_segment_km,
    project_on_segment,
)

__all__ = [
    "CatalogUnavailable",
    "all_places",
    "bbox_contains",
    "bbox_of",
    "catalog_available",
    "find_province",
    "get_place",
    "get_province",
    "haversine_km",
    "list_provinces",
    "load_manifest",
    "normalize_text",
    "places_within_corridor",
    "point_to_polyline_km",
    "point_to_segment_km",
    "project_on_segment",
    "province_places",
    "reset_cache",
    "search_places",
]
