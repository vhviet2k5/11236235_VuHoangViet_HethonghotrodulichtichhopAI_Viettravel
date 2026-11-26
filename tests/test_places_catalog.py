"""Offline catalog search: diacritics, aliases, filters and ranking.

Runs against a hand-written fixture dataset rather than the generated one, so
these assertions do not shift when the crawler is re-run.
"""

import json

import pytest

from viettravel.places import catalog

PROVINCES = [
    {
        "id": "quang-ninh",
        "name": "Quảng Ninh",
        "name_en": "Quang Ninh",
        "region": "north",
        "aliases": ["Halong", "Hạ Long", "Bãi Cháy"],
        "lat": 20.95,
        "lon": 107.07,
        "place_count": 2,
    },
    {
        "id": "lam-dong",
        "name": "Lâm Đồng",
        "name_en": "Lam Dong",
        "region": "central",
        "aliases": ["Đà Lạt", "Da Lat", "Bình Thuận", "Mũi Né"],
        "lat": 11.94,
        "lon": 108.45,
        "place_count": 2,
    },
]

PLACES = [
    # (id, name, province, lat, lon, kind, popularity)
    ("osm:node:1", "Vịnh Hạ Long", "quang-ninh", 20.91, 107.18, "attraction", 90),
    ("osm:node:2", "Chùa Ba Vàng", "quang-ninh", 21.05, 106.79, "religious", 40),
    ("osm:node:3", "Hồ Xuân Hương", "lam-dong", 11.94, 108.44, "nature", 70),
    ("osm:node:4", "Thác Datanla", "lam-dong", 11.90, 108.44, "waterfall", 55),
    # "cat ba" is a substring of "cat bay"; these two exist to pin the
    # word-boundary behaviour of the ranker.
    ("osm:node:5", "Ga Cát Bà", "quang-ninh", 20.72, 107.05, "attraction", 30),
    ("osm:node:6", "Đồi cát bay Mũi Né", "lam-dong", 10.93, 108.28, "nature", 85),
]


@pytest.fixture(autouse=True)
def fixture_catalog(tmp_path, monkeypatch):
    """Point the catalog at a throwaway dataset for the whole module."""
    root = tmp_path / "places"
    (root / "provinces").mkdir(parents=True)

    compact = [
        {"id": pid, "n": name, "na": catalog.normalize_text(name), "p": prov,
         "lat": lat, "lon": lon, "k": kind, "s": pop}
        for pid, name, prov, lat, lon, kind, pop in PLACES
    ]
    (root / "places.min.json").write_text(json.dumps(compact), encoding="utf-8")
    (root / "index.json").write_text(
        json.dumps({"version": "test", "provinces": PROVINCES,
                    "counts": {"places": len(PLACES)}}),
        encoding="utf-8",
    )
    for province in PROVINCES:
        full = [
            {"id": pid, "name": name, "province_id": prov, "lat": lat, "lon": lon,
             "kind": kind, "popularity": pop, "description": "", "categories": []}
            for pid, name, prov, lat, lon, kind, pop in PLACES
            if prov == province["id"]
        ]
        (root / "provinces" / f"{province['id']}.json").write_text(
            json.dumps(full), encoding="utf-8"
        )

    monkeypatch.setenv("VIETTRAVEL_PLACES_DIR", str(root))
    catalog.reset_cache()
    yield
    catalog.reset_cache()


def names(results):
    return [r["name"] for r in results]


# ------------------------------------------------------------------ provinces


def test_list_provinces_and_region_filter():
    assert len(catalog.list_provinces()) == 2
    assert names(catalog.list_provinces("north")) == ["Quảng Ninh"]
    assert catalog.list_provinces("south") == []


def test_find_province_by_canonical_name():
    assert catalog.find_province("Quảng Ninh")["id"] == "quang-ninh"
    assert catalog.find_province("Quang Ninh")["id"] == "quang-ninh"


def test_find_province_by_alias_survives_the_2025_merger():
    # Bình Thuận was absorbed into Lâm Đồng; the old name must still resolve.
    assert catalog.find_province("Binh Thuan")["id"] == "lam-dong"
    assert catalog.find_province("Halong")["id"] == "quang-ninh"
    assert catalog.find_province("mui ne")["id"] == "lam-dong"


def test_find_province_unknown_is_none():
    assert catalog.find_province("Tokyo") is None
    assert catalog.find_province("") is None


# --------------------------------------------------------------------- search


def test_search_is_diacritic_insensitive():
    assert names(catalog.search_places("vinh ha long")) == ["Vịnh Hạ Long"]
    assert names(catalog.search_places("thac datanla")) == ["Thác Datanla"]


def test_search_exact_name_outranks_popularity():
    # Chùa Ba Vàng is far less popular but is the only name match.
    assert names(catalog.search_places("chua ba vang")) == ["Chùa Ba Vàng"]


def test_province_query_returns_that_areas_top_places_by_popularity():
    assert names(catalog.search_places("Da Lat")) == [
        "Đồi cát bay Mũi Né",  # 85
        "Hồ Xuân Hương",  # 70
        "Thác Datanla",  # 55
    ]


def test_name_match_ranks_above_province_filler():
    # "Hạ Long" is both a Quảng Ninh alias and part of a place name; the
    # place must come first, with the rest of the province behind it.
    result = names(catalog.search_places("ha long"))
    assert result[0] == "Vịnh Hạ Long"
    assert "Chùa Ba Vàng" in result


def test_province_filter_restricts_results():
    assert names(catalog.search_places("", province="Lam Dong")) == [
        "Đồi cát bay Mũi Né",
        "Hồ Xuân Hương",
        "Thác Datanla",
    ]


def test_unknown_province_filter_returns_nothing():
    assert catalog.search_places("ha long", province="Tokyo") == []


def test_kind_filter():
    assert names(catalog.search_places("", province="lam-dong", kind="waterfall")) == [
        "Thác Datanla"
    ]


def test_whole_word_match_outranks_a_mid_word_substring():
    """"cat ba" must find Cát Bà, not the more popular "Đồi cát bay Mũi Né"."""
    result = names(catalog.search_places("cat ba"))
    assert result[0] == "Ga Cát Bà"
    # Still reachable, just ranked below the genuine match.
    assert "Đồi cát bay Mũi Né" in result


def test_partial_word_typing_still_matches():
    """Incremental search must survive the word-boundary rule."""
    assert "Vịnh Hạ Long" in names(catalog.search_places("ha lon"))
    assert "Thác Datanla" in names(catalog.search_places("datan"))


def test_limit_is_respected():
    assert len(catalog.search_places("", province="Lam Dong", limit=1)) == 1


def test_results_carry_coordinates_and_province_name():
    hit = catalog.search_places("vinh ha long")[0]
    assert (hit["lat"], hit["lon"]) == (20.91, 107.18)
    assert hit["province"] == "Quảng Ninh"
    assert hit["id"] == "osm:node:1"


# ---------------------------------------------------------------- whole-file


def test_province_places_loads_full_records():
    full = catalog.province_places("lam-dong")
    assert {p["name"] for p in full} == {
        "Hồ Xuân Hương",
        "Thác Datanla",
        "Đồi cát bay Mũi Né",
    }


def test_get_place_by_id():
    assert catalog.get_place("osm:node:3")["name"] == "Hồ Xuân Hương"
    assert catalog.get_place("osm:node:999") is None


def test_all_places_covers_the_index():
    assert len(catalog.all_places()) == len(PLACES)


def test_missing_dataset_raises_a_directed_error(tmp_path, monkeypatch):
    monkeypatch.setenv("VIETTRAVEL_PLACES_DIR", str(tmp_path / "nope"))
    catalog.reset_cache()
    assert catalog.catalog_available() is False
    with pytest.raises(catalog.CatalogUnavailable, match="build_places_dataset"):
        catalog.load_manifest()
