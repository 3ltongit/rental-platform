"""Rezervimet mbi Postgres: kufizimi kundër mbivendosjeve, savepoint-et, rrjedha e plotë."""

import asyncio
from collections.abc import Iterator
from datetime import datetime, timedelta

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from rental.modules.bookings import service as booking_service
from rental.modules.bookings.jobs import expire_pending_bookings
from tests.db.conftest import (
    FakeClock,
    book,
    future,
    iso,
    make_car,
    make_category,
    make_location,
    ok,
)

pytestmark = pytest.mark.db


async def _car(api: AsyncClient, plate: str = "AA123BB", **extra: object) -> int:
    return await make_car(api, await make_category(api, slug=plate.lower()), plate, **extra)


def _dt(value: str) -> datetime:
    return datetime.fromisoformat(value)


# ---------------------------------------------------------------- Rrjedha e plotë


async def test_full_booking_lifecycle_with_fees(api: AsyncClient, clock: FakeClock) -> None:
    category_id = await make_category(api)
    airport = await make_location(api, fee="20")
    seat = ok(
        await api.post(
            "/api/v1/extras",
            json={
                "code": "child_seat",
                "name": {"sq": "Karrige"},
                "pricing": "per_day",
                "price": "5",
                "max_quantity": 2,
            },
        ),
        201,
    )
    car_id = await make_car(
        api,
        category_id,
        "AA123BB",
        daily_km_limit=100,
        extra_km_price="0.20",
        full_tank_price="80",
    )
    start = future(0)

    created = ok(
        await book(
            api,
            car_id,
            start,
            3,
            pickup_location_id=airport,
            dropoff_location_id=airport,
            extras=[{"extra_id": seat["id"], "quantity": 2}],
        ),
        201,
    )
    # 3 x 40 + 20 (aeroporti, një herë) + 2 x 5 x 3
    assert (created["total_price"], created["deposit"]) == ("170.00", "200.00")
    assert _dt(created["pickup_at"]) == start

    booking_id = created["id"]
    base = f"/api/v1/bookings/{booking_id}"
    ok(await api.post(f"{base}/confirm"))
    clock.at(start)  # dorëzimi dhe kthimi s'regjistrohen dot në të ardhmen
    ok(
        await api.post(
            f"{base}/pickup", json={"odometer_km": 10_000, "fuel_level": 100, "at": iso(start)}
        )
    )
    clock.at(start + timedelta(days=3, hours=2))
    returned = ok(
        await api.post(
            f"{base}/return",
            json={
                "odometer_km": 10_450,
                "fuel_level": 75,
                "at": iso(start + timedelta(days=3, hours=2)),
            },
        )
    )
    assert returned["status"] == "completed"
    # 450 - 300 km x 0.20 = 30; vonesë 1 ditë = 40; 25% x 80 = 20
    assert (returned["extra_km_charge"], returned["late_fee"], returned["fuel_charge"]) == (
        "30.00",
        "40.00",
        "20.00",
    )
    assert returned["extra_charges_total"] == "90.00"
    assert ok(await api.get(f"/api/v1/cars/{car_id}"))["is_active"]
    assert ok(await api.patch(f"/api/v1/cars/{car_id}", json={}))["odometer_km"] == 10_450


async def test_returning_customer_is_reused(api: AsyncClient) -> None:
    car_id = await _car(api)
    first = ok(await book(api, car_id, future(0), 1, email="Arta@Example.com"), 201)
    second = ok(await book(api, car_id, future(5), 1, email="arta@example.com"), 201)
    detail = [ok(await api.get(f"/api/v1/bookings/{b['id']}")) for b in (first, second)]
    assert detail[0]["customer"]["id"] == detail[1]["customer"]["id"]


async def test_stranger_cannot_overwrite_customer_contact(api: AsyncClient) -> None:
    """Kushdo që di emailin bën rezervim, por emri/telefoni i klientit s'ndryshojnë."""
    car_id = await _car(api)
    first = ok(await book(api, car_id, future(0), 1), 201)
    body = {"email": "arta@example.com", "full_name": "Sulmues", "phone": "+000000000"}
    second = ok(await book(api, car_id, future(5), 1, customer=body), 201)
    old, new = [ok(await api.get(f"/api/v1/bookings/{b['id']}")) for b in (first, second)]
    assert (old["customer"]["full_name"], old["customer"]["phone"]) == (
        "Arta Hoxha",
        "+355691234567",
    )
    assert (old["contact_name"], old["contact_phone"]) == ("Arta Hoxha", "+355691234567")
    assert (new["contact_name"], new["contact_phone"]) == ("Sulmues", "+000000000")


async def test_new_customer_in_two_concurrent_bookings(
    api: AsyncClient, engine: AsyncEngine
) -> None:
    """I njëjti email i ri në dy rezervime njëkohësisht: s'ka 500, një klient i vetëm."""
    cars = [await _car(api, plate) for plate in ("AA111AA", "BB222BB", "CC333CC")]
    responses = await asyncio.gather(
        *(book(api, car_id, future(0), 1, email="ri@example.com") for car_id in cars)
    )
    assert [r.status_code for r in responses] == [201, 201, 201], [r.text for r in responses]
    async with engine.connect() as conn:
        count = await conn.scalar(text("SELECT count(*) FROM customers"))
    assert count == 1


# ---------------------------------------------------------------- Mbivendosjet


async def test_overlapping_booking_is_rejected_and_freed_after_cancel(api: AsyncClient) -> None:
    car_id = await _car(api)
    first = ok(await book(api, car_id, future(0), 3), 201)
    assert (await book(api, car_id, future(2), 3)).status_code == 409
    ok(await book(api, car_id, future(3), 1), 201)  # [) - nis kur mbaron i pari

    ok(await api.post(f"/api/v1/bookings/{first['id']}/cancel", json={"reason": "Test"}))
    ok(await book(api, car_id, future(1), 1), 201)


async def test_concurrent_bookings_only_one_wins(api: AsyncClient, engine: AsyncEngine) -> None:
    car_id = await _car(api)
    responses = await asyncio.gather(
        *(book(api, car_id, future(0), 3, email=f"klient{i}@example.com") for i in range(5))
    )
    statuses = sorted(r.status_code for r in responses)
    assert statuses == [201, 409, 409, 409, 409], [r.text for r in responses]
    async with engine.connect() as conn:
        count = await conn.scalar(text("SELECT count(*) FROM bookings"))
    assert count == 1


async def test_concurrent_cancel_and_pickup_only_one_wins(api: AsyncClient) -> None:
    """FOR UPDATE: veprimi i dytë pret dhe sheh statusin e ri.

    Pa të, të dy kalonin dhe rezervimi mbetej "active" me cancelled_at (ose anasjelltas),
    dhe klienti merrte email anulimi për një makinë që e kishte marrë.
    """
    car_id = await _car(api)
    for day in range(5):
        booking_id = ok(await book(api, car_id, future(day * 3), 1), 201)["id"]
        base = f"/api/v1/bookings/{booking_id}"
        cancel, pickup = await asyncio.gather(
            api.post(f"{base}/cancel", json={"reason": "Test"}),
            api.post(f"{base}/pickup", json={"odometer_km": 1, "fuel_level": 100}),
        )
        assert sorted([cancel.status_code, pickup.status_code]) == [200, 409]
        detail = ok(await api.get(base))
        if cancel.status_code == 200:
            assert (detail["status"], detail["picked_up_at"]) == ("cancelled", None)
        else:
            assert (detail["status"], detail["cancelled_at"]) == ("active", None)


async def test_double_confirm_sends_one_email(api: AsyncClient, engine: AsyncEngine) -> None:
    car_id = await _car(api)
    booking_id = ok(await book(api, car_id, future(0), 1), 201)["id"]
    responses = await asyncio.gather(
        *(api.post(f"/api/v1/bookings/{booking_id}/confirm") for _ in range(3))
    )
    assert sorted(r.status_code for r in responses) == [200, 409, 409]
    async with engine.connect() as conn:
        emails = await conn.scalar(
            text("SELECT count(*) FROM outbound_emails WHERE kind = 'booking_confirmed'")
        )
    assert emails == 1


async def test_early_pickup_blocks_the_car_until_planned_start(api: AsyncClient) -> None:
    car_id = await _car(api)
    start = future(10)
    booking_id = ok(await book(api, car_id, start, 2), 201)["id"]
    ok(
        await api.post(
            f"/api/v1/bookings/{booking_id}/pickup", json={"odometer_km": 1, "fuel_level": 100}
        )
    )
    # Makina është te klienti që sot: s'mund t'i rezervohet dikujt tjetër para datës.
    assert (await book(api, car_id, future(2), 3, email="tjeter@example.com")).status_code == 409


async def test_early_pickup_is_refused_when_car_is_booked_before(api: AsyncClient) -> None:
    car_id = await _car(api)
    ok(await book(api, car_id, future(2), 2, email="tjeter@example.com"), 201)
    booking_id = ok(await book(api, car_id, future(10), 2), 201)["id"]
    response = await api.post(
        f"/api/v1/bookings/{booking_id}/pickup", json={"odometer_km": 1, "fuel_level": 100}
    )
    assert response.status_code == 409, response.text


# ---------------------------------------------------------------- Savepoint-et


@pytest.fixture
def duplicate_reference(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[str]]:
    references = iter(["DUPREF01", "DUPREF01", "NEWREF02"])
    used: list[str] = []

    def fake() -> str:
        used.append(next(references))
        return used[-1]

    monkeypatch.setattr(booking_service, "_new_reference", fake)
    yield used


async def test_reference_collision_retries_inside_savepoint(
    api: AsyncClient, duplicate_reference: list[str]
) -> None:
    car_id = await _car(api)
    seat = ok(
        await api.post(
            "/api/v1/extras",
            json={
                "code": "gps",
                "name": {"sq": "GPS"},
                "pricing": "per_day",
                "price": "5",
            },
        ),
        201,
    )
    first = ok(await book(api, car_id, future(0), 1), 201)
    # I dyti përplaset me DUPREF01, savepoint-i kthehet mbrapsht dhe provohet NEWREF02.
    second = ok(await book(api, car_id, future(5), 2, extras=[{"extra_id": seat["id"]}]), 201)
    assert (first["reference"], second["reference"]) == ("DUPREF01", "NEWREF02")
    assert second["extras"][0]["total"] == "10.00"  # shtesat u ruajtën pas provës së dytë
    assert ok(await api.get("/api/v1/bookings"))["total"] == 2


# ---------------------------------------------------------------- Skadimi i pending


async def test_stale_pending_bookings_are_expired(
    api: AsyncClient, app: FastAPI, engine: AsyncEngine
) -> None:
    car_id = await _car(api)
    stale = ok(await book(api, car_id, future(0), 2), 201)
    fresh = ok(await book(api, car_id, future(10), 2), 201)
    confirmed = ok(await book(api, car_id, future(20), 2), 201)
    ok(await api.post(f"/api/v1/bookings/{confirmed['id']}/confirm"))
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE bookings SET created_at = now() - interval '25 hours' WHERE id IN (:a, :b)"
            ),
            {"a": stale["id"], "b": confirmed["id"]},
        )

    count = await expire_pending_bookings(app.state.sessionmaker, timedelta(hours=24))
    assert count == 1
    statuses = {
        b["id"]: (b["status"], b["cancellation_reason"])
        for b in ok(await api.get("/api/v1/bookings"))["items"]
    }
    assert statuses[stale["id"]][0] == "cancelled"
    assert "24 orësh" in statuses[stale["id"]][1]
    assert statuses[fresh["id"]][0] == "pending"
    assert statuses[confirmed["id"]][0] == "confirmed"
    ok(await book(api, car_id, future(0), 2), 201)  # makina u lirua


# ---------------------------------------------------------------- Lista e adminit


async def test_admin_list_filters(api: AsyncClient) -> None:
    car_id = await _car(api)
    a = ok(await book(api, car_id, future(0), 2, email="arta@example.com"), 201)
    b = ok(await book(api, car_id, future(10), 2, email="besi@example.com"), 201)
    ok(await api.post(f"/api/v1/bookings/{b['id']}/confirm"))

    def ids(page: dict[str, object]) -> list[int]:
        return [item["id"] for item in page["items"]]  # type: ignore[attr-defined, index]

    assert ids(ok(await api.get("/api/v1/bookings", params={"q": "besi"}))) == [b["id"]]
    assert ids(ok(await api.get("/api/v1/bookings", params={"status": "pending"}))) == [a["id"]]
    window = {"from": iso(future(1)), "to": iso(future(1, hour=12))}
    assert ids(ok(await api.get("/api/v1/bookings", params=window))) == [a["id"]]
    ordered = ok(await api.get("/api/v1/bookings", params={"order": "pickup_asc"}))
    assert ids(ordered) == [a["id"], b["id"]]
    page = ok(
        await api.get("/api/v1/bookings", params={"limit": 1, "offset": 1, "order": "pickup_asc"})
    )
    assert (ids(page), page["total"]) == ([b["id"]], 2)


# ---------------------------------------------------------------- Ndryshimet e rezervimit


async def test_search_treats_wildcards_literally(api: AsyncClient) -> None:
    car_id = await _car(api)
    ok(await book(api, car_id, future(0), 1, email="ana_k@example.com"), 201)
    ok(await book(api, car_id, future(5), 1, email="anaxk@example.com"), 201)

    async def total(q: str) -> int:
        return int(ok(await api.get("/api/v1/bookings", params={"q": q}))["total"])

    assert await total("%%") == 0  # më parë: të gjitha rezervimet
    assert await total("ana_k") == 1  # "_" s'përputhet me "x"
    assert await total("ana") == 2


async def test_reschedule_within_own_period_and_conflict(api: AsyncClient) -> None:
    car_id = await _car(api)
    first = ok(await book(api, car_id, future(0), 3), 201)
    ok(await book(api, car_id, future(10), 2), 201)
    path = f"/api/v1/bookings/{first['id']}/reschedule"

    # Zgjatje që mbivendoset vetëm me veten -> lejohet.
    moved = ok(
        await api.post(path, json={"pickup_at": iso(future(1)), "return_at": iso(future(5))})
    )
    assert (moved["rental_days"], moved["total_price"]) == (4, "160.00")
    clash = await api.post(path, json={"pickup_at": iso(future(1)), "return_at": iso(future(11))})
    assert clash.status_code == 409


async def test_change_car_before_pickup(api: AsyncClient) -> None:
    yaris = await _car(api, "AA123BB")
    tiguan = await _car(api, "BB456CC", daily_price="70")
    booking = ok(await book(api, yaris, future(0), 3), 201)
    changed = ok(
        await api.post(f"/api/v1/bookings/{booking['id']}/change-car", json={"car_id": tiguan})
    )
    assert (changed["car"]["plate"], changed["total_price"]) == ("BB456CC", "210.00")
    ok(await book(api, yaris, future(0), 3), 201)  # makina e parë u lirua
    assert (await book(api, tiguan, future(1), 1)).status_code == 409


async def test_swap_during_rental_blocks_new_car_only_from_swap_time(
    api: AsyncClient, clock: FakeClock
) -> None:
    yaris = await _car(api, "AA123BB", full_tank_price="60")
    tiguan = await _car(api, "BB456CC", full_tank_price="95")
    start = future(0)
    rental = ok(await book(api, yaris, start, 4), 201)
    # Tiguan-i është te një klient tjetër deri në ditën e 2-të.
    ok(await book(api, tiguan, start - timedelta(days=2), 4, email="tjeter@example.com"), 201)

    base = f"/api/v1/bookings/{rental['id']}"
    clock.at(start + timedelta(days=2))  # ora e ndërrimit (rezervimet e reja: pas saj)
    ok(
        await api.post(
            f"{base}/pickup", json={"odometer_km": 10_000, "fuel_level": 100, "at": iso(start)}
        )
    )
    swap = {
        "car_id": tiguan,
        "reason": "Defekt",
        "returned_odometer_km": 10_100,
        "returned_fuel_level": 50,
        "odometer_km": 20_000,
        "fuel_level": 100,
    }
    too_early = await api.post(
        f"{base}/swap-car", json=swap | {"at": iso(start + timedelta(days=1))}
    )
    assert too_early.status_code == 409

    swapped = ok(
        await api.post(f"{base}/swap-car", json=swap | {"at": iso(start + timedelta(days=2))})
    )
    assert swapped["car"]["plate"] == "BB456CC"
    assert len(swapped["swaps"]) == 1

    ok(await book(api, yaris, start + timedelta(days=3), 2), 201)  # Yaris-i u lirua
    assert (await book(api, tiguan, start + timedelta(days=3), 1)).status_code == 409

    clock.at(start + timedelta(days=4))
    returned = ok(
        await api.post(
            f"{base}/return",
            json={
                "odometer_km": 20_100,
                "fuel_level": 80,
                "at": iso(start + timedelta(days=4)),
            },
        )
    )
    # 50% x 60 + 20% x 95
    assert returned["fuel_charge"] == "49.00"


async def test_enums_are_stored_as_values_for_sql_constraints(
    api: AsyncClient, engine: AsyncEngine
) -> None:
    # Kufizimi EXCLUDE dhe vlerat default në SQL përdorin "pending", jo "PENDING".
    car_id = await _car(api)
    ok(await book(api, car_id, future(0), 1), 201)
    async with engine.connect() as conn:
        status, source = (await conn.execute(text("SELECT status, source FROM bookings"))).one()
        fuel = await conn.scalar(text("SELECT fuel FROM cars"))
    assert (status, source, fuel) == ("pending", "app", "hybrid")


async def test_history_records_creation_actions_and_expiry(
    api: AsyncClient, app: FastAPI, engine: AsyncEngine
) -> None:
    car_id = await _car(api)
    first = ok(await book(api, car_id, future(0), 2), 201)
    ok(await api.post(f"/api/v1/bookings/{first['id']}/confirm"))
    stale = ok(await book(api, car_id, future(10), 2), 201)
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE bookings SET created_at = now() - interval '2 days' WHERE id = :id"),
            {"id": stale["id"]},
        )
    await expire_pending_bookings(app.state.sessionmaker, timedelta(hours=24))

    async with engine.connect() as conn:
        rows = (
            await conn.execute(
                text("SELECT booking_id, action, actor FROM booking_events ORDER BY id")
            )
        ).all()
    assert [tuple(r) for r in rows] == [
        (first["id"], "created", "Klienti (aplikacioni)"),
        (first["id"], "confirmed", "API"),
        (stale["id"], "created", "Klienti (aplikacioni)"),
        (stale["id"], "expired", "Sistemi"),
    ]
