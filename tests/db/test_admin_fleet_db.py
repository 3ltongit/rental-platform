"""Flota në panelin e adminit, mbi Postgres."""

import io
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from httpx import AsyncClient
from PIL import Image

from tests.db.conftest import _csrf, make_car, make_category, ok

pytestmark = pytest.mark.db


async def _post(panel: AsyncClient, url: str, data: dict[str, str]) -> object:
    return await panel.post(url, data={"csrf_token": await _csrf(panel)} | data)


CATEGORY_FORM = {
    "name__sq": "Ekonomike",
    "name__en": "Economy",
    "slug": "ekonomike",
    "deposit": "200",
    "min_driver_age": "21",
    "min_license_years": "1",
    "sort_order": "0",
}


async def test_category_create_and_validation(panel: AsyncClient, api: AsyncClient) -> None:
    created = await _post(panel, "/admin/flota/kategorite/e-re", CATEGORY_FORM)
    assert created.status_code == 303  # type: ignore[attr-defined]
    [category] = ok(await api.get("/api/v1/categories"))
    assert category["name"] == {"sq": "Ekonomike", "en": "Economy"}

    invalid = await _post(
        panel, "/admin/flota/kategorite/e-re", CATEGORY_FORM | {"slug": "Me Hapesire"}
    )
    assert invalid.status_code == 422  # type: ignore[attr-defined]
    assert "Formati nuk është i saktë" in invalid.text  # type: ignore[attr-defined]
    assert 'value="Me Hapesire"' in invalid.text  # type: ignore[attr-defined]

    duplicate = await _post(panel, "/admin/flota/kategorite/e-re", CATEGORY_FORM)
    assert duplicate.status_code == 409  # type: ignore[attr-defined]
    assert "ekziston tashmë" in duplicate.text  # type: ignore[attr-defined]


async def test_location_deactivation_hides_it_publicly(
    panel: AsyncClient, api: AsyncClient
) -> None:
    form = {
        "name__sq": "Aeroporti",
        "kind": "airport",
        "city": "Tiranë",
        "fee": "20",
        "sort_order": "0",
    }
    assert (await _post(panel, "/admin/flota/pikat/e-re", form)).status_code == 303  # type: ignore[attr-defined]
    [location] = ok(await api.get("/api/v1/locations"))
    edited = await _post(panel, f"/admin/flota/pikat/{location['id']}", form | {"fee": "25"})
    assert edited.status_code == 303  # type: ignore[attr-defined]  # pa "is_active" -> çaktivizohet
    assert ok(await api.get("/api/v1/locations")) == []
    page = await panel.get("/admin/flota/pikat")
    assert "Joaktive" in page.text and "25.00" in page.text


CAR_FORM = {
    "brand": "Toyota",
    "model": "Yaris",
    "year": "2023",
    "transmission": "automatic",
    "fuel": "hybrid",
    "seats": "5",
    "doors": "5",
    "features": "ac, bluetooth",
    "description__sq": "Ideale për qytet",
    "daily_price": "35",
    "plate": "aa 123 bb",
}


async def test_car_create_edit_and_validation(panel: AsyncClient, api: AsyncClient) -> None:
    category = await make_category(api)
    created = await _post(
        panel, "/admin/flota/makina/e-re", CAR_FORM | {"category_id": str(category)}
    )
    assert created.status_code == 303, created.text  # type: ignore[attr-defined]
    [car] = ok(await api.get("/api/v1/cars"))
    assert (car["features"], car["description"], car["daily_price"]) == (
        ["ac", "bluetooth"],
        {"sq": "Ideale për qytet"},
        "35.00",
    )

    # Paneli llogarit sipas datës në Tiranë (jo UTC): pas mesnate ato ndryshojnë.
    today = datetime.now(ZoneInfo("Europe/Tirane")).date()
    soon = (today + timedelta(days=10)).isoformat()
    edit_form = CAR_FORM | {
        "category_id": str(category),
        "is_active": "on",
        "insurance_expires_on": soon,
        "daily_price": "40",
    }
    edited = await _post(panel, f"/admin/flota/makina/{car['id']}", edit_form)
    assert edited.status_code == 303  # type: ignore[attr-defined]
    page = await panel.get(f"/admin/flota/makina/{car['id']}")
    assert "Siguracioni: skadon për 10 ditë" in page.text
    assert "Skadenca të flotës" in (await panel.get("/admin")).text

    bad = await _post(
        panel, f"/admin/flota/makina/{car['id']}", edit_form | {"daily_km_limit": "200"}
    )
    assert bad.status_code == 400  # type: ignore[attr-defined]
    assert "çmimi për km shtesë" in bad.text  # type: ignore[attr-defined]
    assert ok(await api.get(f"/api/v1/cars/{car['id']}"))["daily_km_limit"] is None

    deactivated = await _post(
        panel,
        f"/admin/flota/makina/{car['id']}",
        {k: v for k, v in edit_form.items() if k != "is_active"},
    )
    assert deactivated.status_code == 303  # type: ignore[attr-defined]
    assert ok(await api.get("/api/v1/cars")) == []
    assert "Joaktive" in (await panel.get("/admin/flota")).text


async def test_new_car_needs_a_category_first(panel: AsyncClient) -> None:
    page = await panel.get("/admin/flota/makina/e-re")
    assert "Krijoni fillimisht një kategori" in page.text


def _jpeg() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (800, 500), "green").save(out, format="JPEG")
    return out.getvalue()


async def test_photos_upload_main_and_delete(panel: AsyncClient, api: AsyncClient) -> None:
    car_id = await make_car(api, await make_category(api), "AA123BB")
    token = await _csrf(panel)
    for _ in range(2):
        response = await panel.post(
            f"/admin/flota/makina/{car_id}/fotot",
            data={"csrf_token": token},
            files={"file": ("f.jpg", _jpeg(), "image/jpeg")},
        )
        assert response.status_code == 303
    first, second = ok(await api.get(f"/api/v1/cars/{car_id}"))["images"]

    await panel.post(
        f"/admin/flota/makina/{car_id}/fotot/{second['id']}/kryesore", data={"csrf_token": token}
    )
    assert [i["id"] for i in ok(await api.get(f"/api/v1/cars/{car_id}"))["images"]] == [
        second["id"],
        first["id"],
    ]
    await panel.post(
        f"/admin/flota/makina/{car_id}/fotot/{first['id']}/fshi", data={"csrf_token": token}
    )
    assert [i["id"] for i in ok(await api.get(f"/api/v1/cars/{car_id}"))["images"]] == [
        second["id"]
    ]

    bad = await panel.post(
        f"/admin/flota/makina/{car_id}/fotot",
        data={"csrf_token": token},
        files={"file": ("f.jpg", b"<svg/>", "image/jpeg")},
    )
    # Gabimi shfaqet në faqe, jo në URL (një lidhje s'mund të injektojë tekst në panel).
    assert bad.status_code == 400 and "Lejohen vetëm foto JPEG, PNG ose WebP" in bad.text
    forged = await panel.get(f"/admin/flota/makina/{car_id}?foto_gabim=Thirr+numrin+X")
    assert "Thirr numrin X" not in forged.text


async def test_extras_create_and_edit(panel: AsyncClient, api: AsyncClient) -> None:
    form = {
        "code": "gps",
        "name__sq": "GPS",
        "pricing": "per_day",
        "price": "4",
        "max_quantity": "1",
        "sort_order": "0",
    }
    assert (await _post(panel, "/admin/shtesat/e-re", form)).status_code == 303  # type: ignore[attr-defined]
    [extra] = ok(await api.get("/api/v1/extras"))
    edited = await _post(
        panel,
        f"/admin/shtesat/{extra['id']}",
        form | {"price": "5", "max_total": "50", "is_active": "on"},
    )
    assert edited.status_code == 303  # type: ignore[attr-defined]
    [extra] = ok(await api.get("/api/v1/extras"))
    assert (extra["price"], extra["max_total"]) == ("5.00", "50.00")


async def test_fleet_forms_require_csrf(panel: AsyncClient) -> None:
    response = await panel.post("/admin/flota/kategorite/e-re", data=CATEGORY_FORM)
    assert response.status_code == 403
