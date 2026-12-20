"""Faqja publike në anglisht (/en/...) mbi Postgres."""

import re
from datetime import timedelta
from zoneinfo import ZoneInfo

import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from tests.db.conftest import future, make_car, make_category, ok

pytestmark = pytest.mark.db

HTMX = {"HX-Request": "true"}


def _local(value: object) -> str:
    return value.astimezone(ZoneInfo("Europe/Tirane")).strftime("%Y-%m-%dT%H:%M")  # type: ignore[attr-defined]


def _form(**overrides: str) -> dict[str, str]:
    start = future(0)
    return {
        "nga": _local(start),
        "deri": _local(start + timedelta(days=3)),
        "full_name": "John Smith",
        "email": "john@example.com",
        "phone": "+447700900123",
        "birth_date": "1990-03-10",
        "license_number": "UK123456",
        "license_issued_on": "2010-05-01",
        "website": "",
    } | overrides


async def _car(api: AsyncClient, **extra: object) -> int:
    category = await make_category(api, name={"sq": "Ekonomike", "en": "Economy"})
    return await make_car(
        api, category, "AA123BB", brand="Toyota", model="Yaris", fuel="diesel", **extra
    )


async def test_home_in_english_with_language_switch_and_hreflang(api: AsyncClient) -> None:
    await _car(api)
    html = (await api.get("/en")).text
    assert '<html lang="en">' in html
    assert "Find your car" in html and "Gjeni autoveturën tuaj" not in html
    assert 'action="/en/makinat"' in html
    assert "Economy" in html and "Ekonomike" not in html  # emri i kategorisë nga databaza
    assert '<a href="/" hreflang="sq"' in html and 'href="/en" hreflang="en"' in html
    assert 'rel="alternate" hreflang="sq" href="http://test/"' in html
    albanian = (await api.get("/")).text
    assert '<html lang="sq">' in albanian and "Gjeni autoveturën tuaj" in albanian


async def test_list_in_english_keeps_filters_in_links(api: AsyncClient) -> None:
    car_id = await _car(api)
    page = await api.get("/en/makinat", params={"kategoria": "ekonomike"})
    html = page.text
    assert "Our cars" in html and "Diesel" in html and "5 seats" in html
    assert f'href="/en/makinat/{car_id}-toyota-yaris"' in html
    assert 'href="/makinat?kategoria=ekonomike" hreflang="sq"' in html  # ndërruesi ruan filtrin


async def test_car_page_in_english_and_localized_redirect(api: AsyncClient) -> None:
    car_id = await _car(api, description={"sq": "Ideale për qytet", "en": "Great for the city"})
    redirect = await api.get(f"/en/makinat/{car_id}")
    assert (redirect.status_code, redirect.headers["location"]) == (
        301,
        f"/en/makinat/{car_id}-toyota-yaris",
    )
    html = (await api.get(f"/en/makinat/{car_id}-toyota-yaris")).text
    assert "Great for the city" in html and "Rental terms" in html and "Book this car" in html
    assert f'<link rel="canonical" href="http://test/en/makinat/{car_id}-toyota-yaris">' in html
    assert (await api.get("/en/makinat/999")).text.count("Page not found") == 1


async def test_booking_in_english_translates_errors_and_saves_language(
    api: AsyncClient, app: FastAPI
) -> None:
    category = await make_category(api, min_driver_age=25)
    car_id = await make_car(api, category, "AA123BB")

    young = await api.post(
        f"/en/rezervo/{car_id}", data=_form(birth_date="2005-01-01"), headers=HTMX
    )
    assert "The driver must be at least 25 years old for this car." in young.text

    invalid = await api.post(f"/en/rezervo/{car_id}", data=_form(email="nope"), headers=HTMX)
    assert invalid.status_code == 422 and "The email address is not valid." in invalid.text

    quote = await api.post(f"/en/rezervo/{car_id}/cmimi", data=_form(), headers=HTMX)
    assert "Price for 3 days" in quote.text and "Total" in quote.text

    booked = await api.post(f"/en/rezervo/{car_id}", data=_form(), headers=HTMX)
    assert booked.status_code == 200 and "Thank you! Your booking has been received." in booked.text
    reference = re.search(r'class="reference">([0-9A-F]{8})<', booked.text)
    assert reference is not None
    async with app.state.sessionmaker() as session:
        from sqlalchemy import text

        language = await session.scalar(
            text(
                "SELECT c.language FROM customers c JOIN bookings b ON b.customer_id = c.id "
                "WHERE b.reference = :ref"
            ),
            {"ref": reference.group(1)},
        )
    assert language == "en"  # për emailet më vonë


async def test_admin_and_api_are_not_prefixed(api: AsyncClient) -> None:
    assert (await api.get("/en/admin")).status_code == 404
    assert (await api.get("/en/api/v1/cars")).status_code == 404
    ok(await api.get("/api/v1/cars"))
