"""Flota mbi Postgres: katalogu, makinat, fotot."""

from pathlib import Path

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from PIL import Image
from sqlalchemy.ext.asyncio import AsyncSession

from tests.db.conftest import jpeg_with_gps, make_car, make_category, make_location, ok

pytestmark = pytest.mark.db


async def test_catalog_crud_and_public_lists(api: AsyncClient) -> None:
    category_id = await make_category(api, "ekonomike")
    hidden_id = await make_category(api, "luksoze")
    location_id = await make_location(api, fee="20")
    extra = ok(
        await api.post(
            "/api/v1/extras",
            json={"code": "gps", "name": {"sq": "GPS"}, "pricing": "per_day", "price": "5"},
        ),
        201,
    )

    ok(await api.patch(f"/api/v1/categories/{hidden_id}", json={"is_active": False}))
    ok(await api.patch(f"/api/v1/locations/{location_id}", json={"fee": "25"}))

    categories = ok(await api.get("/api/v1/categories"))
    assert [c["id"] for c in categories] == [category_id]
    [location] = ok(await api.get("/api/v1/locations"))
    assert location["fee"] == "25.00"
    assert [e["code"] for e in ok(await api.get("/api/v1/extras"))] == [extra["code"]]

    duplicate = await api.post(
        "/api/v1/categories", json={"name": {"sq": "X"}, "slug": "ekonomike"}
    )
    assert duplicate.status_code == 409


async def test_car_create_patch_and_public_view(api: AsyncClient) -> None:
    category_id = await make_category(api, deposit="300")
    car_id = await make_car(api, category_id, "aa 123 bb", vin="wvwzzz1jzxw000001")

    admin = ok(
        await api.patch(f"/api/v1/cars/{car_id}", json={"daily_price": "45", "odometer_km": 1000})
    )
    assert (admin["plate"], admin["vin"], admin["daily_price"]) == (
        "AA123BB",
        "WVWZZZ1JZXW000001",
        "45.00",
    )
    public = ok(await api.get(f"/api/v1/cars/{car_id}"))
    assert "plate" not in public and "vin" not in public
    assert public["deposit"] == "300.00"  # nga kategoria


async def test_unique_and_reference_checks(api: AsyncClient) -> None:
    category_id = await make_category(api)
    await make_car(api, category_id, "AA123BB", vin="WVWZZZ1JZXW000001")
    same_plate = await api.post(
        "/api/v1/cars",
        json={
            "category_id": category_id,
            "plate": "aa123bb",
            "brand": "X",
            "model": "Y",
            "year": 2020,
            "transmission": "manual",
            "fuel": "diesel",
            "daily_price": "30",
        },
    )
    assert same_plate.status_code == 409
    with pytest.raises(AssertionError, match="409"):
        await make_car(api, category_id, "BB456CC", vin="WVWZZZ1JZXW000001")
    with pytest.raises(AssertionError, match="404"):
        await make_car(api, 999, "CC789DD")


async def test_image_upload_is_processed_served_and_deleted(api: AsyncClient, app: FastAPI) -> None:
    car_id = await make_car(api, await make_category(api), "AA123BB")
    image = ok(
        await api.post(
            f"/api/v1/cars/{car_id}/images",
            files={"file": ("foto.jpg", jpeg_with_gps(), "image/jpeg")},
            data={"alt": '{"sq": "Pamje para"}'},
        ),
        201,
    )
    assert (image["width"], image["height"]) == (1920, 1280)

    served = await api.get(image["url"])
    assert served.status_code == 200
    media_dir: Path = app.state.settings.media_dir
    with Image.open(media_dir / image["path"]) as stored:
        assert stored.format == "WEBP"
        assert len(stored.getexif()) == 0  # GPS u hoq

    [listed] = ok(await api.get(f"/api/v1/cars/{car_id}"))["images"]
    assert listed["thumb_url"] == image["thumb_url"]

    response = await api.delete(f"/api/v1/cars/{car_id}/images/{image['id']}")
    assert response.status_code == 204
    assert not (media_dir / image["path"]).exists()
    assert ok(await api.get(f"/api/v1/cars/{car_id}"))["images"] == []


async def test_failed_commit_keeps_the_photo_files(
    api: AsyncClient, app: FastAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Skedarët fshihen pas commit-it: kur ai dështon, foto mbetet e plotë në galeri."""
    car_id = await make_car(api, await make_category(api), "AA123BB")
    image = ok(
        await api.post(
            f"/api/v1/cars/{car_id}/images",
            files={"file": ("foto.jpg", jpeg_with_gps(), "image/jpeg")},
        ),
        201,
    )

    async def broken_commit(self: AsyncSession) -> None:
        raise RuntimeError("databaza ra")

    with monkeypatch.context() as patch:
        patch.setattr(AsyncSession, "commit", broken_commit)
        with pytest.raises(RuntimeError, match="databaza ra"):
            await api.delete(f"/api/v1/cars/{car_id}/images/{image['id']}")

    media_dir: Path = app.state.settings.media_dir
    assert (media_dir / image["path"]).exists()
    assert (media_dir / image["thumb_path"]).exists()
    assert [i["id"] for i in ok(await api.get(f"/api/v1/cars/{car_id}"))["images"]] == [image["id"]]
