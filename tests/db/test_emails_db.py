"""Emailet: kutia dalëse, gjuha, dërgimi, riprovimi, mbrojtja nga dërgimi i dyfishtë."""

import asyncio
import re
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from rental.core.email import Email, MemorySender
from rental.modules.bookings.emails import LEASE, RETRY_DELAYS, EmailRenderer, send_due_emails
from rental.modules.bookings.jobs import expire_pending_bookings
from tests.db.conftest import book, future, make_car, make_category, ok

pytestmark = pytest.mark.db


async def _send(
    app: FastAPI, sender: MemorySender | None = None, now: datetime | None = None
) -> int:
    renderer = EmailRenderer(app.state.templates, app.state.settings)
    return await send_due_emails(
        app.state.sessionmaker,
        sender or app.state.email_sender,
        renderer,
        now=now or datetime.now(UTC),
    )


async def _statuses(engine: AsyncEngine) -> list[tuple[str, str, str]]:
    async with engine.connect() as conn:
        rows = await conn.execute(
            text("SELECT kind, recipient, status FROM outbound_emails ORDER BY id")
        )
    return [tuple(r) for r in rows]  # type: ignore[misc]


async def _car(api: AsyncClient) -> int:
    return await make_car(api, await make_category(api), "AA123BB", brand="Toyota", model="Yaris")


async def test_new_booking_emails_customer_and_staff(
    api: AsyncClient, app: FastAPI, engine: AsyncEngine
) -> None:
    booking = ok(await book(api, await _car(api), future(0), 3), 201)
    assert await _statuses(engine) == [
        ("booking_received", "arta@example.com", "pending"),
        ("staff_new_booking", "stafi@kompania.al", "pending"),
    ]
    assert await _send(app) == 2
    customer, staff = app.state.email_sender.sent
    ref = booking["reference"]

    assert customer.to == "arta@example.com"
    assert customer.subject.startswith(f"Rezervimi {ref} u regjistrua")
    assert ref in customer.html and "Toyota Yaris" in customer.html
    assert ref in customer.text and "<" not in customer.text  # versioni tekst pa HTML
    assert "Gjithsej" in customer.text and "120.00 EUR" in customer.text

    assert staff.to == "stafi@kompania.al" and staff.subject.startswith(f"Rezervim i ri {ref}")
    assert f"/admin/rezervimet/{booking['id']}" in staff.html
    assert [s for _, _, s in await _statuses(engine)] == ["sent", "sent"]
    assert await _send(app) == 0  # s'dërgohen dy herë


async def test_customer_email_follows_booking_language(api: AsyncClient, app: FastAPI) -> None:
    car_id = await _car(api)
    start = future(0)
    from zoneinfo import ZoneInfo

    def local(d: datetime) -> str:
        return d.astimezone(ZoneInfo("Europe/Tirane")).strftime("%Y-%m-%dT%H:%M")

    form = {
        "nga": local(start),
        "deri": local(start + timedelta(days=2)),
        "full_name": "John Smith",
        "email": "john@example.com",
        "phone": "+447700900123",
        "birth_date": "1990-01-01",
        "license_number": "UK1",
        "license_issued_on": "2010-01-01",
        "website": "",
    }
    response = await api.post(f"/en/rezervo/{car_id}", data=form, headers={"HX-Request": "true"})
    assert response.status_code == 200
    await _send(app)
    customer = next(e for e in app.state.email_sender.sent if e.to == "john@example.com")
    assert re.match(r"Booking [0-9A-F]{8} received", customer.subject)
    assert "Thank you, John Smith!" in customer.html and 'lang="en"' in customer.html
    assert "Total" in customer.text


async def test_confirm_and_cancel_email_the_customer(api: AsyncClient, app: FastAPI) -> None:
    car_id = await _car(api)
    first = ok(await book(api, car_id, future(0), 2), 201)
    second = ok(await book(api, car_id, future(10), 2), 201)
    ok(await api.post(f"/api/v1/bookings/{first['id']}/confirm"))
    ok(await api.post(f"/api/v1/bookings/{second['id']}/cancel", json={"reason": "Klienti anuloi"}))
    await _send(app)
    subjects = [e.subject for e in app.state.email_sender.sent if e.to == "arta@example.com"]
    assert any(s.startswith(f"Rezervimi {first['reference']} u konfirmua") for s in subjects)
    assert any(s.startswith(f"Rezervimi {second['reference']} u anulua") for s in subjects)
    cancelled = next(e for e in app.state.email_sender.sent if "u anulua" in e.subject)
    assert "Klienti anuloi" not in cancelled.html  # arsyeja e brendshme s'i tregohet klientit


async def test_expired_bookings_email_the_customer(
    api: AsyncClient, app: FastAPI, engine: AsyncEngine
) -> None:
    booking = ok(await book(api, await _car(api), future(0), 2), 201)
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE bookings SET created_at = now() - interval '2 days' WHERE id = :id"),
            {"id": booking["id"]},
        )
    await expire_pending_bookings(app.state.sessionmaker, timedelta(hours=24))
    assert ("booking_cancelled", "arta@example.com", "pending") in await _statuses(engine)


async def test_failed_sends_are_retried_then_given_up(
    api: AsyncClient, app: FastAPI, engine: AsyncEngine
) -> None:
    app.state.settings = app.state.settings.model_copy(update={"staff_notify_emails": []})
    ok(await book(api, await _car(api), future(0), 2), 201)
    broken = MemorySender(fail=True)
    now = datetime.now(UTC)

    assert await _send(app, broken, now) == 0
    async with engine.connect() as conn:
        attempts, status, error, next_at = (
            await conn.execute(
                text(
                    "SELECT attempts, status, last_error, next_attempt_at FROM outbound_emails "
                    "WHERE kind = 'booking_received'"
                )
            )
        ).one()
    assert (attempts, status) == (1, "pending")
    assert "ConnectionError" in error and next_at >= now + RETRY_DELAYS[0] - timedelta(seconds=1)
    assert await _send(app, broken, now) == 0  # s'provohet para kohës
    assert (await _statuses(engine))[0][2] == "pending"

    for delay in RETRY_DELAYS:  # çdo provë pasi kalon vonesa
        now += delay + timedelta(seconds=1)
        await _send(app, broken, now)
    assert (await _statuses(engine))[0][2] == "failed"


async def test_parallel_senders_never_send_twice(api: AsyncClient, app: FastAPI) -> None:
    car_id = await _car(api)
    for i in range(6):
        ok(await book(api, car_id, future(i * 3), 2, email=f"k{i}@example.com"), 201)
    a, b = MemorySender(), MemorySender()
    await asyncio.gather(_send(app, a), _send(app, b))
    sent = [e.to for e in a.sent + b.sent]
    assert len(sent) == len(set((e.to, e.subject) for e in a.sent + b.sent)) == 12


class LockProbeSender(MemorySender):
    """Gjatë dërgimit provon t'i bllokojë emailet nga një lidhje tjetër, pa pritur."""

    def __init__(self, engine: AsyncEngine) -> None:
        super().__init__()
        self.engine = engine

    async def send(self, email: Email) -> None:
        async with self.engine.begin() as conn:
            await conn.execute(text("SELECT id FROM outbound_emails FOR UPDATE NOWAIT"))
        await super().send(email)


async def test_no_rows_are_locked_while_smtp_is_sending(
    api: AsyncClient, app: FastAPI, engine: AsyncEngine
) -> None:
    """Më parë SMTP-ja (deri 20 s x 20 emaile) ndodhte brenda transaksionit me FOR UPDATE."""
    ok(await book(api, await _car(api), future(0), 2), 201)
    probe = LockProbeSender(engine)
    assert await _send(app, probe) == 2  # NOWAIT do të dështonte po të ishin të bllokuar
    assert [status for *_, status in await _statuses(engine)] == ["sent", "sent"]


class Crash(BaseException):
    """Procesi ndalet (p.sh. kontejneri rinis) në mes të dërgimit."""


class CrashingSender(MemorySender):
    async def send(self, email: Email) -> None:
        raise Crash


async def test_email_interrupted_mid_send_is_retried_after_lease(
    api: AsyncClient, app: FastAPI, engine: AsyncEngine
) -> None:
    app.state.settings = app.state.settings.model_copy(update={"staff_notify_emails": []})
    ok(await book(api, await _car(api), future(0), 2), 201)
    now = datetime.now(UTC)
    with pytest.raises(Crash):
        await _send(app, CrashingSender(), now)
    sender = MemorySender()
    assert await _send(app, sender, now + timedelta(minutes=1)) == 0  # ende i rezervuar
    assert await _send(app, sender, now + LEASE + timedelta(seconds=1)) == 1
    assert (await _statuses(engine))[0][2] == "sent"


async def test_customer_input_is_escaped_in_emails(api: AsyncClient, app: FastAPI) -> None:
    car_id = await _car(api)
    body = {
        "car_id": car_id,
        "pickup_at": future(0).isoformat(),
        "return_at": (future(0) + timedelta(days=1)).isoformat(),
        "customer": {
            "email": "x@example.com",
            "full_name": "<script>alert(1)</script>",
            "phone": "+355690000000",
        },
        "driver": {
            "full_name": "Xh Doe",
            "birth_date": "1990-01-01",
            "license_number": "AL1",
            "license_issued_on": "2010-01-01",
        },
        "notes": "<img src=x onerror=alert(1)>",
    }
    ok(await api.post("/api/v1/bookings", json=body), 201)
    await _send(app)
    for email in app.state.email_sender.sent:
        assert "<script>" not in email.html and "<img src=x" not in email.html


async def test_panel_shows_email_status(api: AsyncClient, app: FastAPI, panel: AsyncClient) -> None:
    booking = ok(await book(api, await _car(api), future(0), 2), 201)
    await _send(app)
    page = (await panel.get(f"/admin/rezervimet/{booking['id']}")).text
    assert "Emailet" in page and "U dërgua" in page and "Njoftim për stafin" in page
