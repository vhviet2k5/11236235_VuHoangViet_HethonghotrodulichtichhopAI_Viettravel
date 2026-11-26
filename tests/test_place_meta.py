"""Admin place metadata: the SQLite store, admin gating, public read paths.

Uses a hand-written fixture dataset and a throwaway database, like the other
test modules, so nothing here depends on the generated dataset or on state
left in the developer's data/ directory.
"""

import json

import pytest
from fastapi.testclient import TestClient

from viettravel.auth import service
from viettravel.places import catalog, meta_store
from viettravel.storage import sqlite_repo

PROVINCES = [
    {"id": "quang-ninh", "name": "Quảng Ninh", "name_en": "Quang Ninh",
     "region": "north", "aliases": [], "lat": 20.95, "lon": 107.07, "place_count": 2},
    {"id": "lam-dong", "name": "Lâm Đồng", "name_en": "Lam Dong",
     "region": "central", "aliases": [], "lat": 11.94, "lon": 108.0, "place_count": 1},
]

PLACES = [
    # (id, name, province, lat, lon, kind, popularity, dataset image)
    ("osm:node:1", "Vịnh Hạ Long", "quang-ninh", 20.91, 107.07, "attraction", 80, ""),
    ("osm:node:2", "Ga Cát Bà", "quang-ninh", 20.86, 107.0, "transport", 20, ""),
    ("osm:node:3", "Đồi cát bay Mũi Né", "lam-dong", 10.93, 108.28, "nature", 85,
     "https://cdn.example/muine.jpg"),
]


@pytest.fixture()
def env(tmp_path, monkeypatch):
    """Throwaway catalog dataset + empty database for the whole test."""
    root = tmp_path / "places"
    (root / "provinces").mkdir(parents=True)
    compact = [
        {"id": pid, "n": name, "na": catalog.normalize_text(name), "p": prov,
         "lat": lat, "lon": lon, "k": kind, "s": pop}
        for pid, name, prov, lat, lon, kind, pop, _img in PLACES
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
             "kind": kind, "popularity": pop, "description": "", "image": img,
             "website": "", "categories": []}
            for pid, name, prov, lat, lon, kind, pop, img in PLACES
            if prov == province["id"]
        ]
        (root / "provinces" / f"{province['id']}.json").write_text(
            json.dumps(full), encoding="utf-8"
        )
    monkeypatch.setenv("VIETTRAVEL_PLACES_DIR", str(root))
    monkeypatch.setattr(sqlite_repo.get_settings(), "database_path", str(tmp_path / "meta.db"))
    sqlite_repo._initialized = False
    catalog.reset_cache()
    yield
    catalog.reset_cache()


def _client() -> TestClient:
    from server.main import create_app

    return TestClient(create_app())


def _auth_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _admin_and_user(env) -> tuple[str, str]:
    """An operator grants the admin role after account registration."""
    _, admin_token = service.register("admin@test.local", "secret7")
    service.set_admin("admin@test.local", True)
    _, user_token = service.register("user@test.local", "secret7")
    return admin_token, user_token


# ------------------------------------------------------------------ meta store


def test_upsert_and_get_roundtrip(env):
    meta = meta_store.upsert_meta(
        "osm:node:1",
        description="Vịnh nổi tiếng thế giới.",
        tags=["Biển", "Thiên nhiên"],
        images=["https://example.com/halong.jpg"],
    )
    assert meta["tags"] == ["Biển", "Thiên nhiên"]

    stored = meta_store.get_meta(["osm:node:1", "osm:node:2"])
    assert stored["osm:node:1"]["description"].startswith("Vịnh")
    assert stored["osm:node:1"]["images"] == ["https://example.com/halong.jpg"]
    assert "osm:node:2" not in stored  # no row -> absent, client uses defaults


def test_all_empty_fields_delete_the_row(env):
    meta_store.upsert_meta("osm:node:1", description="x", tags=["t"])
    meta_store.upsert_meta("osm:node:1")
    assert meta_store.get_meta(["osm:node:1"]) == {}
    assert meta_store.tag_counts() == []


def test_tag_counts_and_ids_with_tag(env):
    meta_store.upsert_meta("osm:node:1", tags=["Biển"])
    meta_store.upsert_meta("osm:node:3", tags=["biển", "Thiên nhiên"])

    counts = {row["tag"]: row["count"] for row in meta_store.tag_counts()}
    assert counts == {"Biển": 2, "Thiên nhiên": 1}
    # Case-insensitive lookup, newest-touched first.
    assert set(meta_store.place_ids_with_tag("BIỂN")) == {"osm:node:1", "osm:node:3"}


def test_validation_rejects_bad_input(env):
    with pytest.raises(meta_store.MetaValidationError):
        meta_store.upsert_meta("osm:node:1", images=["ftp://nope.jpg"])
    with pytest.raises(meta_store.MetaValidationError):
        meta_store.upsert_meta("osm:node:1", tags=[f"tag{i}" for i in range(9)])
    with pytest.raises(meta_store.MetaValidationError):
        meta_store.upsert_meta("osm:node:1", description="x" * 2001)
    # Duplicates (case-insensitive) collapse instead of raising.
    meta = meta_store.upsert_meta("osm:node:1", tags=["Biển", "biển"])
    assert meta["tags"] == ["Biển"]


# ------------------------------------------------------------------ admin role


def test_public_registration_never_grants_admin(env):
    first, _ = service.register("a@test.local", "secret7")
    second, _ = service.register("b@test.local", "secret7")
    assert first.is_admin is False
    assert second.is_admin is False


def test_role_is_granted_from_server_and_last_admin_cannot_be_removed(env):
    regular, token = service.register("admin0@test.local", "secret7")
    assert regular.is_admin is False
    assert service.set_admin("ADMIN0@test.local", True).is_admin is True
    assert service.user_for_token(token).is_admin is True
    with pytest.raises(service.AuthError, match="last administrator"):
        service.set_admin("admin0@test.local", False)
    service.register("second@test.local", "secret7")
    service.set_admin("second@test.local", True)
    assert service.set_admin("admin0@test.local", False).is_admin is False
    assert service.user_for_token(token).is_admin is False
    with pytest.raises(service.AuthError, match="Account not found"):
        service.set_admin("missing@test.local", True)


# ----------------------------------------------------------------- endpoints


def test_admin_endpoints_reject_non_admins(env):
    admin_token, user_token = _admin_and_user(env)
    client = _client()

    assert client.get("/api/admin/places", headers=_auth_headers(user_token)).status_code == 403
    assert client.put(
        "/api/admin/places/osm:node:1/meta",
        headers=_auth_headers(user_token), json={"description": "hack"},
    ).status_code == 403
    assert client.post(
        "/api/admin/places",
        headers=_auth_headers(user_token),
        json={"name": "Quán mới", "address": "Hạ Long", "province_id": "quang-ninh", "lat": 20.9, "lon": 107.1},
    ).status_code == 403
    # Anonymous requests fail as unauthenticated, not forbidden.
    assert client.get("/api/admin/places").status_code == 401
    assert _auth_headers(admin_token) is not None


def test_admin_can_save_and_everyone_can_read(env):
    admin_token, user_token = _admin_and_user(env)
    client = _client()

    resp = client.put(
        "/api/admin/places/osm:node:1/meta",
        headers=_auth_headers(admin_token),
        json={"description": "Di sản thế giới.",
              "tags": ["Biển"], "images": ["https://img.example/halong.jpg"]},
    )
    assert resp.status_code == 200
    assert resp.json()["meta"]["tags"] == ["Biển"]

    # Public read paths work for any signed-in account.
    meta = client.get(
        "/api/places/meta", headers=_auth_headers(user_token), params={"ids": "osm:node:1"}
    ).json()["meta"]
    assert meta["osm:node:1"]["description"] == "Di sản thế giới."
    tags = client.get("/api/places/tags", headers=_auth_headers(user_token)).json()["tags"]
    assert tags == [{"tag": "Biển", "count": 1}]
    by_tag = client.get(
        "/api/places/by-tag", headers=_auth_headers(user_token), params={"tag": "biển"}
    ).json()["places"]
    assert [p["id"] for p in by_tag] == ["osm:node:1"]


def test_admin_write_validates_place_and_payload(env):
    admin_token, _ = _admin_and_user(env)
    client = _client()

    assert client.put(
        "/api/admin/places/osm:none/meta",
        headers=_auth_headers(admin_token), json={"description": "x"},
    ).status_code == 404
    assert client.put(
        "/api/admin/places/osm:node:1/meta",
        headers=_auth_headers(admin_token), json={"images": ["notaurl"]},
    ).status_code == 422


def test_admin_can_create_local_place_and_upload_image(env):
    admin_token, user_token = _admin_and_user(env)
    client = _client()

    created = client.post(
        "/api/admin/places",
        headers=_auth_headers(admin_token),
        json={
            "name": "Quán dê địa phương",
            "address": "12 Trần Hưng Đạo, Hạ Long",
            "province_id": "quang-ninh",
            "kind": "restaurant",
            "lat": 20.9,
            "lon": 107.1,
            "description": "Địa điểm do admin bổ sung.",
        },
    )
    assert created.status_code == 201
    row = created.json()
    assert row["id"].startswith("local:")
    assert row["address"] == "12 Trần Hưng Đạo, Hạ Long"
    assert row["meta"]["description"].startswith("Địa điểm")

    visible = client.get(
        "/api/places/custom", headers=_auth_headers(user_token)
    ).json()["places"]
    assert visible[0]["name"] == "Quán dê địa phương"
    assert visible[0]["address"] == "12 Trần Hưng Đạo, Hạ Long"
    assert visible[0]["name_norm"] == "quan de dia phuong"

    # The endpoint validates bytes, not a spoofable filename/content type.
    png = b"\x89PNG\r\n\x1a\n" + b"test-image"
    uploaded = client.post(
        "/api/admin/place-images",
        headers=_auth_headers(admin_token),
        files={"image": ("place.png", png, "image/png")},
    )
    assert uploaded.status_code == 201
    image_url = uploaded.json()["url"]
    assert image_url.endswith(".png")
    assert client.get(image_url).content == png

    assert client.post(
        "/api/admin/place-images",
        headers=_auth_headers(user_token),
        files={"image": ("place.png", png, "image/png")},
    ).status_code == 403


def test_admin_can_geocode_an_address(env, monkeypatch):
    admin_token, user_token = _admin_and_user(env)
    client = _client()

    async def fake_geocode(query):
        assert "Quảng Ninh" in query
        return {
            "lat": 20.9501,
            "lon": 107.0802,
            "display_name": "Bãi Cháy, Hạ Long, Quảng Ninh, Việt Nam",
        }

    monkeypatch.setattr("server.places_admin.geocode", fake_geocode)
    response = client.post(
        "/api/admin/place-geocode",
        headers=_auth_headers(admin_token),
        json={"address": "Bãi Cháy, Hạ Long", "province_id": "quang-ninh"},
    )
    assert response.status_code == 200
    assert response.json()["lat"] == 20.9501
    assert response.json()["precision"] == "exact"
    assert "Việt Nam" in response.json()["display_name"]
    assert client.post(
        "/api/admin/place-geocode",
        headers=_auth_headers(user_token),
        json={"address": "Bãi Cháy", "province_id": "quang-ninh"},
    ).status_code == 403


def test_geocode_falls_back_to_ward_when_house_number_is_unknown(env, monkeypatch):
    admin_token, _ = _admin_and_user(env)
    client = _client()
    queries = []

    async def fake_geocode(query):
        queries.append(query)
        if query.startswith("40 ngõ 47"):
            return None
        if query.startswith("Phường Bãi Cháy"):
            return {
                "lat": 20.247,
                "lon": 105.974,
                "display_name": "Phường Bãi Cháy, Hạ Long, Quảng Ninh, Việt Nam",
            }
        return None

    monkeypatch.setattr("server.places_admin.geocode", fake_geocode)
    response = client.post(
        "/api/admin/place-geocode",
        headers=_auth_headers(admin_token),
        json={
            "address": "40 ngõ 47 phố Phong Đào",
            "ward": "Phường Bãi Cháy",
            "area": "Thành phố Hạ Long",
            "province_id": "quang-ninh",
        },
    )
    assert response.status_code == 200
    assert response.json()["precision"] == "ward"
    assert len(queries) >= 3


def test_admin_address_selectors_are_cascading(env, monkeypatch):
    admin_token, user_token = _admin_and_user(env)
    client = _client()

    async def fake_fetch(path):
        if path == "/p/":
            return [{"name": "Tỉnh Quảng Ninh", "code": 22}]
        if path == "/p/22?depth=2":
            return {
                "districts": [
                    {"name": "Thành phố Hạ Long", "code": 193},
                    {"name": "Huyện Vân Đồn", "code": 200},
                ]
            }
        if path == "/d/193?depth=2":
            return {
                "wards": [
                    {"name": "Phường Bãi Cháy", "code": 6613},
                    {"name": "Phường Hồng Gai", "code": 6637},
                ]
            }
        raise AssertionError(path)

    async def fake_current_fetch(path):
        if path == "/p/":
            return [{"name": "Tỉnh Quảng Ninh", "code": 22}]
        if path == "/w/?province=22":
            return [
                {"name": "Phường Bãi Cháy mới", "code": 6613},
                {"name": "Phường Hà Tu", "code": 6655},
            ]
        raise AssertionError(path)

    monkeypatch.setattr("server.places_admin._fetch_admin_json", fake_fetch)
    monkeypatch.setattr("server.places_admin._fetch_current_admin_json", fake_current_fetch)
    areas = client.get(
        "/api/admin/administrative-areas",
        headers=_auth_headers(admin_token),
        params={"province_id": "quang-ninh"},
    )
    assert areas.status_code == 200
    assert {item["name"] for item in areas.json()["areas"]} == {
        "Thành phố Hạ Long", "Huyện Vân Đồn"
    }

    wards = client.get(
        "/api/admin/administrative-wards",
        headers=_auth_headers(admin_token),
        params={"area_code": 193, "province_id": "quang-ninh"},
    )
    assert wards.status_code == 200
    assert [item["name"] for item in wards.json()["wards"]] == [
        "Phường Bãi Cháy mới", "Phường Hà Tu", "Phường Hồng Gai"
    ]
    assert client.get(
        "/api/admin/administrative-areas",
        headers=_auth_headers(user_token),
        params={"province_id": "quang-ninh"},
    ).status_code == 403


def test_admin_list_merges_meta_and_filters_by_tag(env):
    admin_token, _ = _admin_and_user(env)
    client = _client()
    client.put(
        "/api/admin/places/osm:node:3/meta",
        headers=_auth_headers(admin_token), json={"tags": ["Đồi cát"], "images": ["https://i.example/1.jpg"]},
    )

    listed = client.get(
        "/api/admin/places", headers=_auth_headers(admin_token), params={"tag": "đồi cát"}
    ).json()
    assert listed["count"] == 1
    row = listed["places"][0]
    assert row["id"] == "osm:node:3"
    assert row["province"] == "Lâm Đồng"
    assert row["meta"]["tags"] == ["Đồi cát"]

    unfiltered = client.get(
        "/api/admin/places", headers=_auth_headers(admin_token)
    ).json()["places"]
    rows = {p["id"]: p for p in unfiltered}
    assert set(rows) == {"osm:node:1", "osm:node:2", "osm:node:3"}
    assert rows["osm:node:1"]["meta"] == {"description": "", "tags": [], "images": []}
    assert rows["osm:node:3"]["meta"]["tags"] == ["Đồi cát"]


# ------------------------------------------------------- image-only policy


def test_image_policy_store_and_with_images(env):
    assert meta_store.require_images_enabled() is False
    meta_store.set_require_images(True)
    assert meta_store.require_images_enabled() is True
    meta_store.set_require_images(False)
    assert meta_store.require_images_enabled() is False

    # "Has an image" = the dataset's own image field or an admin-curated one.
    meta_store.upsert_meta("osm:node:1", images=["https://img.example/halong.jpg"])
    # A row with tags but no images must not count as imaged.
    meta_store.upsert_meta("osm:node:2", tags=["Ga"])
    imaged = meta_store.ids_with_images()
    assert imaged == {"osm:node:1", "osm:node:3"}


def test_image_only_setting_gates_public_paths(env):
    admin_token, user_token = _admin_and_user(env)
    client = _client()
    client.put(
        "/api/admin/places/osm:node:1/meta",
        headers=_auth_headers(admin_token),
        json={"tags": ["Biển"], "images": ["https://img.example/halong.jpg"]},
    )
    # Tagged but imageless: hidden once the policy is on.
    client.put(
        "/api/admin/places/osm:node:2/meta",
        headers=_auth_headers(admin_token),
        json={"tags": ["Biển"]},
    )

    # Only admins may flip the switch.
    assert client.put(
        "/api/admin/settings", headers=_auth_headers(user_token),
        json={"require_images": True},
    ).status_code == 403
    assert client.put("/api/admin/settings", json={"require_images": True}).status_code == 401

    resp = client.put(
        "/api/admin/settings", headers=_auth_headers(admin_token),
        json={"require_images": True},
    )
    assert resp.status_code == 200 and resp.json() == {"require_images": True}
    settings = client.get("/api/places/settings", headers=_auth_headers(user_token)).json()
    assert settings == {"require_images": True}

    # The id list covers both curated and dataset images...
    ids = set(client.get(
        "/api/places/with-images", headers=_auth_headers(user_token)
    ).json()["ids"])
    assert ids == {"osm:node:1", "osm:node:3"}

    # ...and the public tag listing hides tagged-but-imageless places.
    by_tag = client.get(
        "/api/places/by-tag", headers=_auth_headers(user_token), params={"tag": "biển"}
    ).json()["places"]
    assert [p["id"] for p in by_tag] == ["osm:node:1"]

    # Turning it off brings them back.
    client.put(
        "/api/admin/settings", headers=_auth_headers(admin_token),
        json={"require_images": False},
    )
    by_tag = client.get(
        "/api/places/by-tag", headers=_auth_headers(user_token), params={"tag": "biển"}
    ).json()["places"]
    assert {p["id"] for p in by_tag} == {"osm:node:1", "osm:node:2"}


def test_admin_list_ignores_image_policy(env):
    """The admin page must still list imageless places - that is where the
    images get added."""
    admin_token, _ = _admin_and_user(env)
    client = _client()
    client.put(
        "/api/admin/settings", headers=_auth_headers(admin_token),
        json={"require_images": True},
    )
    listed = client.get(
        "/api/admin/places", headers=_auth_headers(admin_token)
    ).json()["places"]
    assert {p["id"] for p in listed} == {"osm:node:1", "osm:node:2", "osm:node:3"}
