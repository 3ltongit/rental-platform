import pytest
from httpx import AsyncClient

from rental.core.config import Settings
from rental.core.exceptions import DomainError
from rental.main import create_app

CAR = {
    "plate": "AA123BB",
    "brand": "Toyota",
    "model": "Yaris",
    "year": 2023,
    "transmission": "automatic",
    "fuel": "hybrid",
    "daily_price": "35.00",
}


async def test_create_car_requires_api_key(client: AsyncClient) -> None:
    assert (await client.post("/api/v1/cars", json=CAR)).status_code == 401
    wrong = await client.post("/api/v1/cars", json=CAR, headers={"X-API-Key": "gabim"})
    assert wrong.status_code == 401


async def test_html_error_messages_are_escaped(settings: Settings) -> None:
    from httpx import ASGITransport

    app = create_app(settings)

    @app.get("/boom")
    async def boom() -> None:
        raise DomainError("<script>alert(1)</script>")

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        response = await c.get("/boom")
    assert "<script>" not in response.text
    assert "&lt;script&gt;" in response.text


async def test_htmx_is_served_locally(client: AsyncClient) -> None:
    response = await client.get("/static/js/htmx.min.js")
    assert response.status_code == 200
    assert "htmx" in response.text


ADMIN_WRITES = [
    ("POST", "/api/v1/categories"),
    ("PATCH", "/api/v1/categories/1"),
    ("POST", "/api/v1/locations"),
    ("PATCH", "/api/v1/locations/1"),
    ("POST", "/api/v1/extras"),
    ("PATCH", "/api/v1/extras/1"),
]


@pytest.mark.parametrize(("method", "path"), ADMIN_WRITES)
async def test_admin_writes_require_api_key(client: AsyncClient, method: str, path: str) -> None:
    response = await client.request(method, path, json={})
    assert response.status_code == 401


async def test_invalid_admin_input_is_rejected_before_database(client: AsyncClient) -> None:
    response = await client.post(
        "/api/v1/categories",
        json={"name": {}, "slug": "Me Hapesire"},
        headers={"X-API-Key": "test-admin-key"},
    )
    assert response.status_code == 422
    fields = {e["loc"][-1] for e in response.json()["detail"]}
    assert {"name", "slug"} <= fields


async def test_car_patch_requires_api_key(client: AsyncClient) -> None:
    response = await client.patch("/api/v1/cars/1", json={"daily_price": "40"})
    assert response.status_code == 401


BOOKING_ADMIN = [
    ("GET", "/api/v1/bookings"),
    ("GET", "/api/v1/bookings/1"),
    ("POST", "/api/v1/bookings/1/confirm"),
    ("POST", "/api/v1/bookings/1/cancel"),
    ("POST", "/api/v1/bookings/1/pickup"),
    ("POST", "/api/v1/bookings/1/return"),
    ("PATCH", "/api/v1/bookings/1"),
]


@pytest.mark.parametrize(("method", "path"), BOOKING_ADMIN)
async def test_booking_admin_requires_api_key(client: AsyncClient, method: str, path: str) -> None:
    response = await client.request(method, path, json={})
    assert response.status_code == 401


async def test_booking_list_rejects_invalid_filters(client: AsyncClient) -> None:
    response = await client.get(
        "/api/v1/bookings",
        params={"status": "lost", "limit": 1000, "from": "2027-06-01T10:00:00"},
        headers={"X-API-Key": "test-admin-key"},
    )
    assert response.status_code == 422
    assert {e["loc"][1] for e in response.json()["detail"]} == {"status", "limit", "from"}


async def test_reschedule_requires_api_key(client: AsyncClient) -> None:
    response = await client.post("/api/v1/bookings/1/reschedule", json={})
    assert response.status_code == 401


async def test_change_car_requires_api_key(client: AsyncClient) -> None:
    response = await client.post("/api/v1/bookings/1/change-car", json={"car_id": 2})
    assert response.status_code == 401


async def test_swap_car_requires_api_key(client: AsyncClient) -> None:
    response = await client.post("/api/v1/bookings/1/swap-car", json={})
    assert response.status_code == 401


JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 100
ADMIN = {"X-API-Key": "test-admin-key"}


async def test_image_upload_requires_api_key(client: AsyncClient) -> None:
    files = {"file": ("foto.jpg", JPEG, "image/jpeg")}
    assert (await client.post("/api/v1/cars/1/images", files=files)).status_code == 401
    assert (await client.delete("/api/v1/cars/1/images/1")).status_code == 401
    assert (await client.patch("/api/v1/cars/1/images/1", json={})).status_code == 401


async def test_non_image_upload_is_rejected_before_database(client: AsyncClient) -> None:
    files = {"file": ("foto.jpg", b"<svg onload=alert(1)>", "image/jpeg")}
    response = await client.post("/api/v1/cars/1/images", files=files, headers=ADMIN)
    assert response.status_code == 400
    assert "JPEG, PNG ose WebP" in response.json()["detail"]


async def test_invalid_alt_json_is_rejected(client: AsyncClient) -> None:
    files = {"file": ("foto.jpg", JPEG, "image/jpeg")}
    response = await client.post(
        "/api/v1/cars/1/images", files=files, data={"alt": '{"sq": ""}'}, headers=ADMIN
    )
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"][:2] == ["body", "alt"]


async def test_media_files_are_served(client: AsyncClient, settings: Settings) -> None:
    (settings.media_dir / "cars").mkdir(parents=True)
    (settings.media_dir / "cars" / "x.jpg").write_bytes(JPEG)
    response = await client.get("/media/cars/x.jpg")
    assert (response.status_code, response.content) == (200, JPEG)


async def test_corrupted_image_upload_is_rejected(client: AsyncClient) -> None:
    # Fillon si JPEG (kalon kontrollin e shpejtë), por Pillow s'mund ta lexojë.
    files = {"file": ("foto.jpg", JPEG, "image/jpeg")}
    response = await client.post("/api/v1/cars/1/images", files=files, headers=ADMIN)
    assert response.status_code == 400
    assert "dëmtuar" in response.json()["detail"]


async def test_api_docs_are_hidden_in_production(settings: Settings) -> None:
    from httpx import ASGITransport

    prod = settings.model_copy(
        update={
            "environment": "prod",
            "email_backend": "smtp",
            "smtp_host": "smtp.example.com",
            "email_from": "Rent <r@example.com>",
        }
    )
    app = create_app(prod)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        assert (await c.get("/api/docs")).status_code == 404
        assert (await c.get("/api/openapi.json")).status_code == 404


async def test_api_docs_are_served_in_development(client: AsyncClient) -> None:
    assert (await client.get("/api/docs")).status_code == 200
