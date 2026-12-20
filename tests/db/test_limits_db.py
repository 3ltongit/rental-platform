"""Kufijtë e hyrjes publike: ID të pavlefshme, burimi, kufizimi i kërkesave, qeraja e vonuar."""

from collections.abc import AsyncIterator

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from rental.core.ratelimit import RateLimiter
from tests.db.conftest import book, future, make_car, make_category, ok

pytestmark = pytest.mark.db

TOO_BIG = 99_999_999_999  # jashtë int32


@pytest.fixture
async def public(app: FastAPI) -> AsyncIterator[AsyncClient]:
    """Klient pa çelës API (si aplikacioni ose një bot)."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


async def _car(api: AsyncClient) -> int:
    return await make_car(api, await make_category(api), "AA123BB")


# ---------------------------------------------------------------- Vlera që databaza s'i mban


async def test_huge_ids_are_not_found_instead_of_500(api: AsyncClient) -> None:
    for path in (f"/api/v1/cars/{TOO_BIG}", f"/api/v1/bookings/{TOO_BIG}"):
        response = await api.get(path)
        assert response.status_code == 404, (path, response.text)
    page = await api.get(f"/rezervo/{TOO_BIG}")
    assert page.status_code == 404 and "<html" in page.text


async def test_huge_ids_in_requests_are_rejected_instead_of_500(api: AsyncClient) -> None:
    car_id = await _car(api)
    response = await book(api, TOO_BIG, future(0), 1)
    assert response.status_code == 422, response.text
    response = await book(api, car_id, future(0), 1, pickup_location_id=TOO_BIG)
    assert response.status_code == 422, response.text
    assert (await api.post(f"/api/v1/bookings/{TOO_BIG}/confirm")).status_code == 422


# ---------------------------------------------------------------- Burimi i rezervimit


async def test_public_api_cannot_claim_office_source(api: AsyncClient, public: AsyncClient) -> None:
    car_id = await _car(api)
    spoofed = await book(public, car_id, future(0), 1, source="office")
    assert spoofed.status_code == 401, spoofed.text
    created = ok(await book(public, car_id, future(0), 1), 201)
    assert ok(await api.get(f"/api/v1/bookings/{created['id']}"))["source"] == "app"


async def test_staff_with_api_key_can_record_phone_booking(api: AsyncClient) -> None:
    car_id = await _car(api)
    created = ok(await book(api, car_id, future(0), 1, source="phone"), 201)
    detail = ok(await api.get(f"/api/v1/bookings/{created['id']}"))
    assert detail["source"] == "phone"


# ---------------------------------------------------------------- Kufizimi i kërkesave


async def test_too_many_bookings_from_one_address(
    app: FastAPI, api: AsyncClient, public: AsyncClient
) -> None:
    app.state.booking_limiter = RateLimiter(2, window=3600)
    car_id = await _car(api)
    ok(await book(public, car_id, future(0), 1, email="a@example.com"), 201)
    # Gabimet (makina e zënë) s'numërohen: vetëm rezervimet e krijuara.
    assert (await book(public, car_id, future(0), 1, email="b@example.com")).status_code == 409
    ok(await book(public, car_id, future(5), 1, email="c@example.com"), 201)
    blocked = await book(public, car_id, future(10), 1, email="d@example.com")
    assert blocked.status_code == 429, blocked.text

    form = {
        "nga": future(20).strftime("%Y-%m-%dT10:00"),
        "deri": future(22).strftime("%Y-%m-%dT10:00"),
        "email": "web@example.com",
        "full_name": "Web Klient",
        "phone": "+355692222222",
        "birth_date": "1985-05-05",
        "license_number": "XY998877",
        "license_issued_on": "2010-01-01",
    }
    page = await public.post(f"/rezervo/{car_id}", data=form)
    assert page.status_code == 429 and "Shumë rezervime" in page.text

    # Stafi me çelës API s'kufizohet.
    ok(await book(api, car_id, future(30), 1, email="e@example.com"), 201)


# ---------------------------------------------------------------- Qeraja e vonuar


async def test_overdue_rental_keeps_the_car_until_returned(
    api: AsyncClient, engine: AsyncEngine
) -> None:
    car_id = await _car(api)
    rental = ok(await book(api, car_id, future(0), 2), 201)
    base = f"/api/v1/bookings/{rental['id']}"
    ok(await api.post(f"{base}/pickup", json={"odometer_km": 1, "fuel_level": 100}))
    # Kthimi i planifikuar ishte dje dhe klienti s'e ka kthyer makinën.
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE bookings SET "
                "period = tstzrange(now() - interval '3 days', now() - interval '1 day', '[)'), "
                "car_period = tstzrange(now() - interval '3 days', now() - interval '1 day', '[)')"
            )
        )
    nga, deri = future(5), future(7)
    assert (await book(api, car_id, nga, 2, email="tjeter@example.com")).status_code == 409
    listing = await api.get(
        "/makinat",
        params={"nga": nga.strftime("%Y-%m-%dT%H:%M"), "deri": deri.strftime("%Y-%m-%dT%H:%M")},
    )
    assert "AA123BB" not in listing.text and f"/rezervo/{car_id}" not in listing.text

    ok(await api.post(f"{base}/return", json={"odometer_km": 500, "fuel_level": 100}))
    ok(await book(api, car_id, nga, 2, email="tjeter@example.com"), 201)


async def test_rental_ending_in_future_does_not_block_later_dates(api: AsyncClient) -> None:
    """Qeraja aktive që s'ka kaluar orën e kthimit zë vetëm periudhën e saj."""
    car_id = await _car(api)
    rental = ok(await book(api, car_id, future(0), 2), 201)
    ok(
        await api.post(
            f"/api/v1/bookings/{rental['id']}/pickup", json={"odometer_km": 1, "fuel_level": 100}
        )
    )
    ok(await book(api, car_id, future(3), 1, email="tjeter@example.com"), 201)


# ---------------------------------------------------------------- Readiness


async def test_ready_checks_the_database(public: AsyncClient) -> None:
    response = await public.get("/health/ready")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


async def test_queries_have_a_statement_timeout(app: FastAPI) -> None:
    async with app.state.sessionmaker() as session:
        value = (await session.execute(text("SHOW statement_timeout"))).scalar_one()
    assert value == "30s"


# ---------------------------------------------------------------- Proof-of-work dhe kontakti


@pytest.fixture
def with_pow(app: FastAPI) -> None:
    app.state.settings = app.state.settings.model_copy(update={"booking_pow_max_number": 300})


def _web_form(email: str, start_days: int) -> dict[str, str]:
    return {
        "nga": future(start_days).strftime("%Y-%m-%dT10:00"),
        "deri": future(start_days + 2).strftime("%Y-%m-%dT10:00"),
        "email": email,
        "full_name": "Web Klient",
        "phone": f"+3556922{start_days:05d}",
        "birth_date": "1985-05-05",
        "license_number": "XY998877",
        "license_issued_on": "2010-01-01",
    }


def _challenge_from(page: str) -> dict[str, object]:
    import html
    import json
    import re

    match = re.search(r'data-pow="([^"]+)"', page)
    assert match, "formulari s'ka sfidë"
    return json.loads(html.unescape(match.group(1)))  # type: ignore[no-any-return]


async def test_web_booking_requires_a_solved_challenge(
    with_pow: None, api: AsyncClient, public: AsyncClient
) -> None:
    from rental.core import pow as proof_of_work

    car_id = await _car(api)
    page = (await public.get(f"/rezervo/{car_id}")).text
    proof = proof_of_work.solve(_challenge_from(page))

    missing = await public.post(f"/rezervo/{car_id}", data=_web_form("a@example.com", 0))
    assert missing.status_code == 400 and "Verifikimi kundër botëve" in missing.text
    assert "data-pow=" in missing.text  # formulari i rishfaqur ka sfidë të re

    form = _web_form("a@example.com", 0) | {"pow": proof}
    created = await public.post(f"/rezervo/{car_id}", data=form)
    assert created.status_code == 200 and "Verifikimi" not in created.text, created.text
    # E njëjta zgjidhje s'vlen për një rezervim të dytë.
    again = await public.post(
        f"/rezervo/{car_id}", data=_web_form("b@example.com", 10) | {"pow": proof}
    )
    assert again.status_code == 400


async def test_api_booking_requires_a_solved_challenge(
    with_pow: None, api: AsyncClient, public: AsyncClient
) -> None:
    from rental.core import pow as proof_of_work

    car_id = await _car(api)
    assert (await book(public, car_id, future(0), 1)).status_code == 400
    challenge = ok(await public.get("/api/v1/bookings/challenge"))
    proof = proof_of_work.solve(challenge)
    response = await public.post(
        "/api/v1/bookings",
        json={
            "car_id": car_id,
            "pickup_at": future(0).isoformat(),
            "return_at": future(1).isoformat(),
            "customer": {"email": "a@example.com", "full_name": "Arta", "phone": "+355691234567"},
            "driver": {
                "full_name": "Arta Hoxha",
                "birth_date": "1990-03-10",
                "license_number": "AL123456",
                "license_issued_on": "2010-05-01",
            },
        },
        headers={"X-Booking-Proof": proof},
    )
    assert response.status_code == 201, response.text
    # Stafi me çelës API s'ka nevojë për sfidë.
    ok(await book(api, car_id, future(10), 1), 201)


async def test_one_contact_cannot_hold_many_pending_bookings(
    api: AsyncClient, public: AsyncClient
) -> None:
    car_id = await _car(api)
    ok(await book(public, car_id, future(0), 1, email="bot@example.com"), 201)
    ok(await book(public, car_id, future(5), 1, email="bot@example.com"), 201)
    third = await book(public, car_id, future(10), 1, email="BOT@example.com")
    assert third.status_code == 429 and "presin konfirmim" in third.text
    # I njëjti telefon me një email tjetër: po ai klient.
    first = ok(await api.get("/api/v1/bookings/1"))
    phone = first["contact_phone"]
    other = await book(public, car_id, future(15), 1, email="tjeter@example.com", phone=phone)
    assert other.status_code == 429
    # Pasi stafi konfirmon një, klienti mund të rezervojë sërish.
    ok(await api.post("/api/v1/bookings/1/confirm"))
    ok(await book(public, car_id, future(20), 1, email="bot@example.com"), 201)
