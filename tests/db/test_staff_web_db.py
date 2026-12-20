"""Faqet e stafit në panel (staff/web.py): format, rivendosja e fjalëkalimit, llogaria."""

from collections.abc import AsyncIterator

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from tests.db.conftest import PASSWORD, _csrf, _staff, login

pytestmark = pytest.mark.db


@pytest.fixture
async def boss(app: FastAPI) -> AsyncIterator[AsyncClient]:
    await _staff(app, "boss@k.al", "Pronari", superuser=True)
    client = await login(app, "boss@k.al")
    yield client
    await client.aclose()


async def test_staff_pages_render_for_superuser(app: FastAPI, boss: AsyncClient) -> None:
    member_id = await _staff(app, "arta@k.al", "Arta Hoxha", superuser=False)
    new = await boss.get("/admin/stafi/e-re")
    edit = await boss.get(f"/admin/stafi/{member_id}")
    account = await boss.get("/admin/llogaria")
    assert new.status_code == edit.status_code == account.status_code == 200
    assert 'name="password"' in new.text
    assert "Arta Hoxha" in edit.text and "arta@k.al" in edit.text
    assert 'name="current_password"' in account.text


async def test_superuser_resets_a_password_and_closes_that_members_sessions(
    app: FastAPI, boss: AsyncClient
) -> None:
    member_id = await _staff(app, "arta@k.al", "Arta", superuser=False)
    arta = await login(app, "arta@k.al")
    url = f"/admin/stafi/{member_id}/fjalekalimi"
    token = await _csrf(boss)

    short = await boss.post(url, data={"csrf_token": token, "password": "shkurt"})
    assert short.status_code == 400 and "të paktën 10 shenja" in short.text
    assert (await arta.get("/admin")).status_code == 200  # asgjë s'ndryshoi

    reset = await boss.post(url, data={"csrf_token": token, "password": "fjalekalim-i-ri-77"})
    assert reset.status_code == 303
    assert reset.headers["location"] == f"/admin/stafi/{member_id}?fjalekalimi=1"
    # Sesioni i vjetër i Artës mbyllet; me fjalëkalimin e ri hyn sërish.
    assert (await arta.get("/admin")).status_code == 303
    await arta.aclose()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as again:
        relogin = await again.post(
            "/admin/hyrja", data={"email": "arta@k.al", "password": "fjalekalim-i-ri-77"}
        )
    assert relogin.status_code == 303


async def test_own_new_passwords_must_match(boss: AsyncClient) -> None:
    response = await boss.post(
        "/admin/llogaria",
        data={
            "csrf_token": await _csrf(boss),
            "current_password": PASSWORD,
            "new_password": "fjalekalim-i-ri-99",
            "repeat_password": "fjalekalim-tjeter-99",
        },
    )
    assert response.status_code == 400 and "nuk përputhen" in response.text
    assert (await boss.get("/admin")).status_code == 200  # fjalëkalimi s'ndryshoi, sesioni vazhdon


async def test_parallel_login_attempts_respect_the_limit(
    app: FastAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Më parë: 40 prova paralele nga një IP kontrolloheshin të gjitha (kufiri 5) dhe Argon2
    bllokonte event loop-in. Tani provat zënë vendin para kontrollit."""
    import asyncio

    from rental.modules.staff import service

    await _staff(app, "pronari@k.al", "Pronari")
    checks = 0
    original = service._hasher.verify_and_update

    def counting(password: str, password_hash: str) -> tuple[bool, str | None]:
        nonlocal checks
        checks += 1
        return original(password, password_hash)

    monkeypatch.setattr(service._hasher, "verify_and_update", counting)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:

        async def attempt() -> int:
            data = {"email": "pronari@k.al", "password": "gabim-gabim-gabim"}
            return (await c.post("/admin/hyrja", data=data)).status_code

        codes = await asyncio.gather(*(attempt() for _ in range(20)))
        assert (codes.count(401), codes.count(429)) == (5, 15)
        assert checks == 5
        # Fjalëkalimi i saktë: edhe ky bllokohet tani (çifti ka 5 prova).
        blocked = await c.post("/admin/hyrja", data={"email": "pronari@k.al", "password": PASSWORD})
        assert blocked.status_code == 429
