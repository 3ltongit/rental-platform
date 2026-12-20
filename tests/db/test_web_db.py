"""Faqet publike të rezervimit (HTML + HTMX) mbi Postgres."""

import re
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from tests.db.conftest import book, future, make_car, make_category, make_location, ok

pytestmark = pytest.mark.db

HTMX = {"HX-Request": "true"}


def _local(value: object) -> str:
    """Formati i <input type=datetime-local> (ora e Tiranës)."""
    from zoneinfo import ZoneInfo

    return value.astimezone(ZoneInfo("Europe/Tirane")).strftime("%Y-%m-%dT%H:%M")  # type: ignore[attr-defined]


def _form(car_id: int, **overrides: str) -> dict[str, str]:
    start = future(0)
    return {
        "nga": _local(start),
        "deri": _local(start + timedelta(days=3)),
        "full_name": "Arta Hoxha",
        "email": "arta@example.com",
        "phone": "+355691234567",
        "birth_date": "1990-03-10",
        "license_number": "AL123456",
        "license_issued_on": "2010-05-01",
        "website": "",
    } | overrides


async def test_search_shows_only_free_cars_with_total(api: AsyncClient) -> None:
    category = await make_category(api)
    yaris = await make_car(api, category, "AA123BB", brand="Toyota", model="Yaris")
    await make_car(api, category, "BB456CC", brand="VW", model="Golf")
    start = future(0)
    ok(await book(api, yaris, start, 2), 201)

    params = {"nga": _local(start), "deri": _local(start + timedelta(days=7))}
    page = await api.get("/makinat", params=params, headers=HTMX)
    assert page.status_code == 200
    assert "Golf" in page.text and "Yaris" not in page.text
    assert "252.00 EUR" in page.text  # 7 x 40 - 10%
    assert "<html" not in page.text  # HTMX -> vetëm lista

    full = await api.get("/makinat")
    assert "Golf" in full.text and "Yaris" in full.text and "<html" in full.text


async def test_search_with_invalid_dates_shows_message(api: AsyncClient) -> None:
    start = future(0)
    params = {"nga": _local(start), "deri": _local(start - timedelta(days=1))}
    page = await api.get("/makinat", params=params, headers=HTMX)
    assert "pas kohës së marrjes" in page.text


async def test_booking_page_and_live_quote(api: AsyncClient) -> None:
    car_id = await make_car(api, await make_category(api), "AA123BB")
    airport = await make_location(api, fee="20")
    seat = ok(
        await api.post(
            "/api/v1/extras",
            json={
                "code": "child_seat",
                "name": {"sq": "Karrige fëmije"},
                "pricing": "per_day",
                "price": "5",
                "max_quantity": 2,
            },
        ),
        201,
    )

    page = await api.get(f"/rezervo/{car_id}")
    assert page.status_code == 200
    assert "Karrige fëmije" in page.text and "Aeroporti" in page.text

    form = _form(car_id, pickup_location_id=str(airport), **{f"extra_{seat['id']}": "2"})
    quote = await api.post(f"/rezervo/{car_id}/cmimi", data=form, headers=HTMX)
    # 3 x 40 + 20 + 2 x 5 x 3
    assert "170.00 EUR" in quote.text
    assert "200.00 EUR" in quote.text  # depozita


async def test_quote_reports_taken_car(api: AsyncClient) -> None:
    car_id = await make_car(api, await make_category(api), "AA123BB")
    ok(await book(api, car_id, future(1), 1), 201)
    quote = await api.post(f"/rezervo/{car_id}/cmimi", data=_form(car_id), headers=HTMX)
    assert "nuk është e lirë" in quote.text


async def test_submit_creates_booking_and_shows_reference(api: AsyncClient) -> None:
    car_id = await make_car(api, await make_category(api), "AA123BB")
    response = await api.post(f"/rezervo/{car_id}", data=_form(car_id), headers=HTMX)
    assert response.status_code == 200, response.text
    reference = re.search(r'class="reference">([0-9A-F]{8})<', response.text)
    assert reference is not None
    assert "120.00 EUR" in response.text

    [booking] = ok(await api.get("/api/v1/bookings"))["items"]
    assert (booking["reference"], booking["status"], booking["source"]) == (
        reference.group(1),
        "pending",
        "web",
    )
    # Formulari dërgon orën lokale (Tiranë); ruhet si e njëjta çast në UTC.
    assert datetime.fromisoformat(booking["pickup_at"]) == future(0)


async def test_invalid_submit_keeps_values_and_shows_field_errors(api: AsyncClient) -> None:
    car_id = await make_car(api, await make_category(api), "AA123BB")
    form = _form(car_id, email="jo-email", license_number="")
    response = await api.post(f"/rezervo/{car_id}", data=form, headers=HTMX)
    assert response.status_code == 422
    assert 'id="err-email"' in response.text
    assert 'id="err-license_number"' in response.text
    assert 'value="Arta Hoxha"' in response.text  # të dhënat e plotësuara mbeten
    assert ok(await api.get("/api/v1/bookings"))["total"] == 0


async def test_too_young_driver_gets_message_in_form(api: AsyncClient) -> None:
    category = await make_category(api, min_driver_age=25)
    car_id = await make_car(api, category, "AA123BB")
    response = await api.post(
        f"/rezervo/{car_id}", data=_form(car_id, birth_date="2005-01-01"), headers=HTMX
    )
    assert response.status_code == 400
    assert "25 vjeç" in response.text


async def test_honeypot_blocks_bots(api: AsyncClient) -> None:
    car_id = await make_car(api, await make_category(api), "AA123BB")
    response = await api.post(
        f"/rezervo/{car_id}", data=_form(car_id, website="http://spam"), headers=HTMX
    )
    assert response.status_code == 400
    assert ok(await api.get("/api/v1/bookings"))["total"] == 0


async def test_user_input_is_escaped(api: AsyncClient) -> None:
    car_id = await make_car(api, await make_category(api), "AA123BB")
    form = _form(car_id, full_name="<script>alert(1)</script>", email="x")
    response = await api.post(f"/rezervo/{car_id}", data=form, headers=HTMX)
    assert "<script>alert(1)</script>" not in response.text
    assert "&lt;script&gt;" in response.text


# ---------------------------------------------------------------- Faqja e makinës


async def test_car_page_shows_details_gallery_and_similar(api: AsyncClient) -> None:
    category = await make_category(api, deposit="300")
    yaris = await make_car(
        api,
        category,
        "AA123BB",
        brand="Toyota",
        model="Yaris",
        features=["ac", "laser"],
        description={"sq": "Ideale për qytet"},
        daily_km_limit=200,
        extra_km_price="0.20",
    )
    await make_car(api, category, "BB456CC", brand="VW", model="Golf")
    other_category = await make_category(api, slug="suv")
    await make_car(api, other_category, "CC789DD", brand="Hyundai", model="Tucson")

    page = await api.get(f"/makinat/{yaris}-toyota-yaris")
    assert page.status_code == 200
    html = page.text
    assert "Ideale për qytet" in html
    assert "Kondicioner" in html and "laser" in html  # etiketë shqip; kodi i panjohur si është
    assert "300.00 EUR" in html  # depozita nga kategoria
    assert "200 km/ditë" in html
    assert f'action="/rezervo/{yaris}"' in html
    assert '<link rel="canonical" href="http://test/makinat/' in html
    assert "Golf" in html and "Tucson" not in html  # vetëm e njëjta kategori


async def test_car_page_redirects_to_canonical_url_keeping_dates(api: AsyncClient) -> None:
    car_id = await make_car(api, await make_category(api), "AA123BB", brand="Škoda", model="Fabia")
    response = await api.get(f"/makinat/{car_id}", params={"nga": "2027-06-01T10:00"})
    assert response.status_code == 301
    assert response.headers["location"] == (f"/makinat/{car_id}-skoda-fabia?nga=2027-06-01T10%3A00")


async def test_missing_or_inactive_car_page_is_a_full_404(api: AsyncClient) -> None:
    car_id = await make_car(api, await make_category(api), "AA123BB")
    ok(await api.patch(f"/api/v1/cars/{car_id}", json={"is_active": False}))
    for path in (f"/makinat/{car_id}-toyota-yaris", "/makinat/999", "/makinat/abc"):
        response = await api.get(path)
        assert response.status_code == 404
        assert "<html" in response.text and "Faqja nuk u gjet" in response.text


async def test_list_links_to_car_page(api: AsyncClient) -> None:
    car_id = await make_car(api, await make_category(api), "AA123BB", brand="Toyota", model="Yaris")
    page = await api.get("/makinat")
    assert f'href="/makinat/{car_id}-toyota-yaris"' in page.text


# ---------------------------------------------------------------- Faqja kryesore dhe filtrat


async def test_home_page_shows_categories_cars_and_locations(api: AsyncClient) -> None:
    economy = await make_category(api, slug="ekonomike")
    suv = await make_category(api, slug="suv")
    await make_car(api, economy, "AA123BB", brand="Toyota", model="Yaris", daily_price="30")
    await make_car(api, suv, "BB456CC", brand="Hyundai", model="Tucson", daily_price="65")
    await make_location(api, fee="20", name={"sq": "Aeroporti Rinas"})

    page = await api.get("/")
    assert page.status_code == 200
    html = page.text
    assert "Gjeni autoveturën tuaj" in html and 'action="/makinat"' in html
    assert "2 autovetura" in html and "30.00 EUR" in html  # numri dhe çmimi më i ulët
    assert 'href="/makinat?kategoria=suv"' in html
    assert "Marrje në aeroport" in html  # vetëm sepse ka pikë aeroporti
    assert "Aeroporti Rinas" in html


async def test_home_page_without_cars_still_works(api: AsyncClient) -> None:
    page = await api.get("/")
    assert page.status_code == 200 and "Marrje në aeroport" not in page.text


async def test_list_filters_and_sorting(api: AsyncClient) -> None:
    economy = await make_category(api, slug="ekonomike")
    suv = await make_category(api, slug="suv")
    await make_car(
        api,
        economy,
        "AA123BB",
        brand="Toyota",
        model="Yaris",
        daily_price="30",
        transmission="automatic",
        fuel="hybrid",
    )
    await make_car(
        api,
        economy,
        "BB456CC",
        brand="Fiat",
        model="Panda",
        daily_price="25",
        transmission="manual",
        fuel="petrol",
    )
    await make_car(
        api,
        suv,
        "CC789DD",
        brand="Kia",
        model="Sorento",
        daily_price="70",
        seats=7,
        transmission="automatic",
        fuel="diesel",
    )

    def names(html: str) -> list[str]:
        return re.findall(r'<h2[^>]*><a href="/makinat/\d+-[a-z0-9-]+">([^<]+)</a>', html)

    async def get(**params: str) -> list[str]:
        return names((await api.get("/makinat", params=params, headers=HTMX)).text)

    assert await get() == ["Fiat Panda", "Toyota Yaris", "Kia Sorento"]  # nga më e lira
    assert await get(rendit="cmimi_zbrites") == ["Kia Sorento", "Toyota Yaris", "Fiat Panda"]
    assert await get(kategoria="suv") == ["Kia Sorento"]
    assert await get(transmisioni="automatic", karburanti="hybrid") == ["Toyota Yaris"]
    assert await get(vende="7") == ["Kia Sorento"]
    empty = await api.get("/makinat", params={"kategoria": "suv", "vende": "9"}, headers=HTMX)
    assert "Asnjë autoveturë me këto filtra" in empty.text


async def test_contact_details_appear_when_configured(app: FastAPI) -> None:
    from httpx import ASGITransport

    from rental.core.templates import create_templates

    settings = app.state.settings.model_copy(
        update={
            "contact_phone": "+355 69 123 4567",
            "contact_whatsapp": "+355 69 123 4567",
            "contact_email": "info@shembull.al",
        }
    )
    app.state.templates = create_templates(settings)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        html = (await c.get("/")).text
    assert 'href="tel:+355691234567"' in html
    assert 'href="https://wa.me/355691234567"' in html
    assert "mailto:info@shembull.al" in html


async def test_sitemap_lists_every_public_page_in_every_language(api: AsyncClient) -> None:
    car_id = await make_car(api, await make_category(api), "AA123BB")
    response = await api.get("/sitemap.xml")
    assert response.headers["content-type"].startswith("application/xml")
    xml = response.text
    site = "http://localhost:8000"
    pages = ("", "/makinat", "/kontakt", "/pyetje-te-shpeshta", "/kushtet-e-qerase", "/privatesia")
    for path in (*pages, f"/makinat/{car_id}-toyota-yaris"):
        assert f"<loc>{site}{path or '/'}</loc>" in xml
        assert f"<loc>{site}/en{path}</loc>" in xml
    assert 'hreflang="en"' in xml


async def test_pages_use_versioned_assets_and_one_description(api: AsyncClient) -> None:
    car_id = await make_car(api, await make_category(api), "AA123BB")
    page = (await api.get(f"/makinat/{car_id}-toyota-yaris")).text
    assert re.search(r'href="/static/css/app\.css\?v=[0-9a-f]{10}"', page)
    assert page.count('name="description"') == 1  # më parë: dy (base + faqja e makinës)
    assert 'property="og:type" content="product"' in page
    home = (await api.get("/")).text
    assert 'property="og:type" content="website"' in home
    assert "&#x1F4CD;" not in page and "📍" not in page  # ikonat janë SVG, jo emoji


# ---------------------------------------------------------------- Rastet kufitare të faqeve


async def test_car_and_booking_pages_keep_the_chosen_dates(api: AsyncClient) -> None:
    car_id = await make_car(api, await make_category(api), "AA123BB")
    start = future(5)
    dates = {"nga": _local(start), "deri": _local(start + timedelta(days=2))}
    car_page = await api.get(f"/makinat/{car_id}-toyota-yaris", params=dates)
    booking_page = await api.get(f"/rezervo/{car_id}", params=dates)
    for page in (car_page, booking_page):
        assert page.status_code == 200
        assert f'value="{dates["nga"]}"' in page.text and f'value="{dates["deri"]}"' in page.text


async def test_quote_and_submit_report_invalid_dates(api: AsyncClient) -> None:
    car_id = await make_car(api, await make_category(api), "AA123BB")
    start = future(0)
    backwards = {"nga": _local(start), "deri": _local(start - timedelta(days=1))}
    quote = await api.post(f"/rezervo/{car_id}/cmimi", data=backwards, headers=HTMX)
    assert quote.status_code == 200 and "pas kohës së marrjes" in quote.text

    submit = await api.post(f"/rezervo/{car_id}", data=_form(car_id, **backwards), headers=HTMX)
    assert submit.status_code == 422 and "pas kohës së marrjes" in submit.text
    assert ok(await api.get("/api/v1/bookings"))["total"] == 0


async def test_search_rejects_unreadable_and_past_dates(api: AsyncClient) -> None:
    await make_car(api, await make_category(api), "AA123BB")
    unreadable = await api.get("/makinat", params={"nga": "dje", "deri": "nesër"}, headers=HTMX)
    assert "Datat nuk janë të vlefshme" in unreadable.text
    past = datetime.now(UTC) - timedelta(days=3)
    params = {"nga": _local(past), "deri": _local(past + timedelta(days=1))}
    page = await api.get("/makinat", params=params, headers=HTMX)
    assert "në të kaluarën" in page.text


async def test_home_hides_categories_whose_cars_are_all_inactive(api: AsyncClient) -> None:
    await make_car(api, await make_category(api, "ekonomike"), "AA123BB")
    await make_car(api, await make_category(api, "suv"), "BB456CC", brand="Hyundai")
    hidden = await make_car(api, await make_category(api, "luksoze"), "CC789DD", brand="BMW")
    ok(await api.patch(f"/api/v1/cars/{hidden}", json={"is_active": False}))
    page = (await api.get("/")).text
    assert "?kategoria=ekonomike" in page and "?kategoria=suv" in page
    assert "?kategoria=luksoze" not in page


async def test_contact_page_lists_locations(api: AsyncClient) -> None:
    await make_location(
        api, name={"sq": "Aeroporti Rinas"}, google_maps_url="https://maps.example/x"
    )
    html = (await api.get("/kontakt")).text
    assert "<h1>Na kontaktoni</h1>" in html
    assert "Aeroporti Rinas" in html and 'href="https://maps.example/x"' in html


async def test_home_page_has_business_structured_data(api: AsyncClient) -> None:
    import json

    html = (await api.get("/")).text
    raw = re.search(r'<script type="application/ld\+json">(.*?)</script>', html, re.S)
    assert raw is not None
    data = json.loads(raw.group(1))
    assert data["@type"] == "AutoRental" and data["url"] == "http://test/"
