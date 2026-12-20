"""Paneli i adminit mbi Postgres: hyrja, sesionet, CSRF dhe veprimet."""

import os
import subprocess
import sys
from datetime import UTC, datetime

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from rental.modules.staff.repository import StaffRepository
from rental.modules.staff.service import StaffService
from tests.db.conftest import (
    DB_URL,
    PASSWORD,
    PROJECT_ROOT,
    _csrf,
    _staff,
    book,
    future,
    make_car,
    make_category,
    ok,
    run_alembic,
)

pytestmark = pytest.mark.db

# ---------------------------------------------------------------- Hyrja


async def test_panel_requires_login(app: FastAPI) -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        page = await c.get("/admin/rezervimet")
        assert (page.status_code, page.headers["location"]) == (
            303,
            "/admin/hyrja?next=/admin/rezervimet",
        )
        htmx = await c.get("/admin/rezervimet", headers={"HX-Request": "true"})
        assert (htmx.status_code, htmx.headers["HX-Redirect"]) == (
            204,
            "/admin/hyrja?next=/admin/rezervimet",
        )


async def test_login_sets_secure_session_cookie(app: FastAPI) -> None:
    await _staff(app)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        response = await c.post(
            "/admin/hyrja",
            data={"email": "besa@kompania.al", "password": PASSWORD, "next": "/admin/rezervimet"},
        )
        assert (response.status_code, response.headers["location"]) == (303, "/admin/rezervimet")
        cookie = response.headers["set-cookie"].lower()
        assert "httponly" in cookie and "path=/admin" in cookie and "samesite=lax" in cookie
        assert "Besa Kola" in (await c.get("/admin")).text


async def test_wrong_password_and_unknown_email_look_the_same(app: FastAPI) -> None:
    await _staff(app)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        wrong = await c.post("/admin/hyrja", data={"email": "besa@kompania.al", "password": "x"})
        unknown = await c.post("/admin/hyrja", data={"email": "nuk@ka.al", "password": "x"})
    assert wrong.status_code == unknown.status_code == 401
    assert "Email-i ose fjalëkalimi është i gabuar" in wrong.text
    assert "Email-i ose fjalëkalimi është i gabuar" in unknown.text


async def test_too_many_failures_block_even_the_right_password(app: FastAPI) -> None:
    await _staff(app)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        for _ in range(5):
            await c.post("/admin/hyrja", data={"email": "besa@kompania.al", "password": "x"})
        blocked = await c.post(
            "/admin/hyrja", data={"email": "besa@kompania.al", "password": PASSWORD}
        )
    assert blocked.status_code == 429


async def test_failures_from_another_address_do_not_lock_the_owner_out(app: FastAPI) -> None:
    await _staff(app)
    attacker = ASGITransport(app=app, client=("6.6.6.6", 1234))
    async with AsyncClient(transport=attacker, base_url="http://test") as c:
        for _ in range(5):
            await c.post("/admin/hyrja", data={"email": "besa@kompania.al", "password": "x"})
        assert (
            await c.post("/admin/hyrja", data={"email": "besa@kompania.al", "password": "x"})
        ).status_code == 429
    owner = ASGITransport(app=app, client=("1.1.1.1", 1234))
    async with AsyncClient(transport=owner, base_url="http://test") as c:
        response = await c.post(
            "/admin/hyrja", data={"email": "besa@kompania.al", "password": PASSWORD}
        )
    assert response.status_code == 303


async def test_next_cannot_redirect_outside_panel(app: FastAPI) -> None:
    await _staff(app)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        for evil in ("https://evil.example", "//evil.example", "/makinat"):
            response = await c.post(
                "/admin/hyrja",
                data={"email": "besa@kompania.al", "password": PASSWORD, "next": evil},
            )
            assert response.headers["location"] == "/admin"


async def test_deactivated_staff_is_logged_out_immediately(
    app: FastAPI, panel: AsyncClient
) -> None:
    assert (await panel.get("/admin")).status_code == 200
    async with app.state.sessionmaker() as session, session.begin():
        staff = await StaffRepository(session).get_by_email("besa@kompania.al")
        assert staff is not None
        staff.is_active = False
    assert (await panel.get("/admin")).status_code == 303


async def test_password_change_ends_other_sessions(app: FastAPI, panel: AsyncClient) -> None:
    async with app.state.sessionmaker() as session, session.begin():
        repo = StaffRepository(session)
        staff = await repo.get_by_email("besa@kompania.al")
        assert staff is not None
        await StaffService(repo).set_password(staff.id, "fjalekalim-tjeter-456")
    assert (await panel.get("/admin")).status_code == 303


async def test_logout_clears_session(app: FastAPI, panel: AsyncClient) -> None:
    stolen = dict(panel.cookies)  # p.sh. një kopje e vjedhur e cookie-t
    response = await panel.post("/admin/dalja", data={"csrf_token": await _csrf(panel)})
    assert response.status_code == 303
    assert (await panel.get("/admin")).status_code == 303
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test", cookies=stolen
    ) as thief:
        assert (await thief.get("/admin")).status_code == 303  # s'vlen më pas daljes


# ---------------------------------------------------------------- CSRF dhe veprimet


async def _booking(api: AsyncClient, start: datetime | None = None) -> dict[str, object]:
    car_id = await make_car(api, await make_category(api), "AA123BB", odometer_km=10_000)
    return ok(await book(api, car_id, start or future(0), 3), 201)  # type: ignore[no-any-return]


async def test_actions_require_csrf_token(api: AsyncClient, panel: AsyncClient) -> None:
    booking = await _booking(api)
    response = await panel.post(f"/admin/rezervimet/{booking['id']}/konfirmo")
    assert response.status_code == 403
    assert ok(await api.get(f"/api/v1/bookings/{booking['id']}"))["status"] == "pending"


async def test_full_flow_from_panel_records_staff_name(
    api: AsyncClient, panel: AsyncClient
) -> None:
    booking = await _booking(api)
    base = f"/admin/rezervimet/{booking['id']}"
    headers = {"X-CSRF-Token": await _csrf(panel), "HX-Request": "true"}

    confirmed = await panel.post(f"{base}/konfirmo", headers=headers)
    assert confirmed.status_code == 200 and "Rezervimi u konfirmua" in confirmed.text
    picked = await panel.post(
        f"{base}/dorezo", data={"odometer_km": "10000", "fuel_level": "100"}, headers=headers
    )
    assert "Autovetura u dorëzua" in picked.text
    returned = await panel.post(
        f"{base}/kthim", data={"odometer_km": "10300", "fuel_level": "100"}, headers=headers
    )
    assert "Autovetura u kthye" in returned.text

    detail = ok(await api.get(f"/api/v1/bookings/{booking['id']}"))
    assert detail["status"] == "completed"
    page = await panel.get(base)
    assert page.text.count("Besa Kola") >= 4  # 3 veprime + emri në kokë
    assert "Klienti (aplikacioni)" in page.text


async def test_failed_action_shows_message_and_saves_nothing(
    api: AsyncClient, panel: AsyncClient
) -> None:
    booking = await _booking(api)
    base = f"/admin/rezervimet/{booking['id']}"
    headers = {"X-CSRF-Token": await _csrf(panel), "HX-Request": "true"}
    await panel.post(
        f"{base}/dorezo", data={"odometer_km": "10000", "fuel_level": "100"}, headers=headers
    )

    response = await panel.post(
        f"{base}/kthim", data={"odometer_km": "9000", "fuel_level": "100"}, headers=headers
    )
    assert response.status_code == 400
    assert "Kilometrazhi" in response.text
    detail = ok(await api.get(f"/api/v1/bookings/{booking['id']}"))
    assert (detail["status"], detail["return_odometer_km"]) == ("active", None)

    missing = await panel.post(f"{base}/anulo", data={"reason": ""}, headers=headers)
    assert missing.status_code in (409, 422)


async def test_dashboard_and_list(api: AsyncClient, panel: AsyncClient) -> None:
    booking = await _booking(api)
    dashboard = await panel.get("/admin")
    assert dashboard.status_code == 200
    assert booking["reference"] in dashboard.text  # te "Presin konfirmim"

    found = await panel.get("/admin/rezervimet", params={"q": "arta"})
    assert booking["reference"] in found.text
    none = await panel.get("/admin/rezervimet", params={"status": "cancelled"})
    assert booking["reference"] not in none.text


async def test_user_text_is_escaped_in_panel(api: AsyncClient, panel: AsyncClient) -> None:
    car_id = await make_car(api, await make_category(api), "AA123BB")
    created = ok(await book(api, car_id, future(0), 2, notes="<script>alert(1)</script>"), 201)
    page = await panel.get(f"/admin/rezervimet/{created['id']}")
    assert "<script>alert(1)</script>" not in page.text
    assert "&lt;script&gt;" in page.text


# ---------------------------------------------------------------- Komanda e terminalit


def _cli(*args: str, password: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603
        [sys.executable, "-m", "rental.cli", *args, "--password-stdin"],
        input=password + "\n",
        env=os.environ | {"RENTAL_DATABASE_URL": DB_URL},
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )


def test_cli_creates_staff_and_rejects_duplicates(migrated: None) -> None:
    email = f"cli-{datetime.now(UTC).timestamp():.0f}@kompania.al"
    first = _cli("create-staff", email, "Test CLI", password=PASSWORD)
    assert first.returncode == 0, first.stderr
    assert email in first.stdout
    again = _cli("create-staff", email, "Test CLI", password=PASSWORD)
    assert again.returncode == 1 and "Ekziston tashmë" in again.stderr
    short = _cli("create-staff", "x@k.al", "X", password="short")
    assert short.returncode == 1 and "të paktën" in short.stderr
    assert run_alembic("current").returncode == 0
