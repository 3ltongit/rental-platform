"""Rolet në panel (superuser / përdorues) dhe marrja e rezervimeve, mbi Postgres."""

import asyncio
from collections.abc import AsyncIterator

import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from tests.db.conftest import _csrf, _staff, book, future, login, make_car, make_category, ok

pytestmark = pytest.mark.db

HTMX = {"HX-Request": "true"}


@pytest.fixture
async def team(app: FastAPI) -> AsyncIterator[dict[str, AsyncClient]]:
    """Një superuser dhe dy përdorues të zakonshëm, secili i loguar."""
    await _staff(app, "boss@k.al", "Pronari", superuser=True)
    await _staff(app, "besa@k.al", "Besa", superuser=False)
    await _staff(app, "drita@k.al", "Drita", superuser=False)
    clients = {name: await login(app, f"{name}@k.al") for name in ("boss", "besa", "drita")}
    yield clients
    for client in clients.values():
        await client.aclose()


async def _post(client: AsyncClient, url: str, data: dict[str, str] | None = None) -> object:
    headers = {"X-CSRF-Token": await _csrf(client)} | HTMX
    return await client.post(url, data=data or {}, headers=headers)


async def _booking(api: AsyncClient) -> int:
    car_id = await make_car(api, await make_category(api), "AA123BB")
    return int(ok(await book(api, car_id, future(0), 3), 201)["id"])


async def test_claim_then_only_owner_acts(team: dict[str, AsyncClient], api: AsyncClient) -> None:
    booking = await _booking(api)
    base = f"/admin/rezervimet/{booking}"

    blocked = await _post(team["besa"], f"{base}/konfirmo")
    assert blocked.status_code == 403  # type: ignore[attr-defined]
    assert "Merreni fillimisht" in blocked.text  # type: ignore[attr-defined]

    claimed = await _post(team["besa"], f"{base}/merr")
    assert "në menaxhimin tuaj" in claimed.text  # type: ignore[attr-defined]
    assert (await _post(team["besa"], f"{base}/konfirmo")).status_code == 200  # type: ignore[attr-defined]

    # Drita e sheh, por s'vepron dot.
    page = await team["drita"].get(base)
    assert page.status_code == 200 and "menaxhohet nga <strong>Besa</strong>" in page.text
    assert f'hx-post="/admin/rezervimet/{booking}/dorezo"' not in page.text
    denied = await _post(team["drita"], f"{base}/anulo", {"reason": "provë"})
    assert denied.status_code == 403  # type: ignore[attr-defined]
    taken = await _post(team["drita"], f"{base}/merr")
    assert taken.status_code == 409  # type: ignore[attr-defined]
    assert ok(await api.get(f"/api/v1/bookings/{booking}"))["status"] == "confirmed"


async def test_simultaneous_claims_only_one_wins(
    team: dict[str, AsyncClient], api: AsyncClient
) -> None:
    booking = await _booking(api)
    url = f"/admin/rezervimet/{booking}/merr"
    results = await asyncio.gather(_post(team["besa"], url), _post(team["drita"], url))
    codes = sorted(r.status_code for r in results)  # type: ignore[attr-defined]
    assert codes == [200, 409]
    history = (await team["boss"].get(f"/admin/rezervimet/{booking}")).text
    assert history.count("U mor në menaxhim") == 1  # një marrje e vetme në histori


async def test_release_and_superuser_assignment(
    app: FastAPI, team: dict[str, AsyncClient], api: AsyncClient
) -> None:
    booking = await _booking(api)
    base = f"/admin/rezervimet/{booking}"
    await _post(team["besa"], f"{base}/merr")
    await _post(team["besa"], f"{base}/liro")
    await _post(team["drita"], f"{base}/merr")

    async with app.state.sessionmaker() as session:
        from rental.modules.staff.repository import StaffRepository

        besa = await StaffRepository(session).get_by_email("besa@k.al")
        assert besa is not None
        besa_id = besa.id
    # Vetëm superuseri cakton; edhe kur e ka dikush tjetër.
    assert (
        await _post(team["drita"], f"{base}/cakto", {"staff_id": str(besa_id)})
    ).status_code == 403  # type: ignore[attr-defined]
    invalid = await _post(team["boss"], f"{base}/cakto", {"staff_id": "abc"})
    assert invalid.status_code == 400 and "Zgjidhni një punonjës" in invalid.text  # type: ignore[attr-defined]
    assigned = await _post(team["boss"], f"{base}/cakto", {"staff_id": str(besa_id)})
    assert "iu caktua Besa" in assigned.text  # type: ignore[attr-defined]
    # Superuseri vepron edhe pa e marrë.
    assert (await _post(team["boss"], f"{base}/konfirmo")).status_code == 200  # type: ignore[attr-defined]

    history = (await team["boss"].get(base)).text
    for label in ("U mor në menaxhim", "U lirua", "U caktua"):
        assert label in history


async def test_mine_section_and_filter(team: dict[str, AsyncClient], api: AsyncClient) -> None:
    booking = await _booking(api)
    await _post(team["besa"], f"/admin/rezervimet/{booking}/merr")
    reference = ok(await api.get(f"/api/v1/bookings/{booking}"))["reference"]
    mine = await team["besa"].get("/admin/rezervimet", params={"pergjegjesi": "une"})
    assert reference in mine.text
    free = await team["besa"].get("/admin/rezervimet", params={"pergjegjesi": "pa"})
    assert reference not in free.text
    assert (
        reference
        not in (await team["drita"].get("/admin/rezervimet", params={"pergjegjesi": "une"})).text
    )


async def test_regular_staff_cannot_manage_fleet_or_staff(team: dict[str, AsyncClient]) -> None:
    for path in ("/admin/flota", "/admin/flota/kategorite", "/admin/shtesat", "/admin/stafi"):
        response = await team["besa"].get(path)
        assert response.status_code == 403, path
        assert "vetëm për superuserin" in response.text
    nav = (await team["besa"].get("/admin")).text
    assert 'href="/admin/flota"' not in nav and 'href="/admin/stafi"' not in nav
    assert (await team["boss"].get("/admin/flota")).status_code == 200


async def test_superuser_creates_and_manages_staff(
    app: FastAPI, team: dict[str, AsyncClient]
) -> None:
    boss = team["boss"]
    token = await _csrf(boss)
    created = await boss.post(
        "/admin/stafi/e-re",
        data={
            "csrf_token": token,
            "full_name": "Ana Leka",
            "email": "ANA@k.al",
            "password": "fjalekalim-ana-1",
        },
    )
    assert created.status_code == 303
    assert "ana@k.al" in (await boss.get("/admin/stafi")).text

    short = await boss.post(
        "/admin/stafi/e-re",
        data={
            "csrf_token": token,
            "full_name": "X Y",
            "email": "x@k.al",
            "password": "short",
        },
    )
    assert short.status_code == 400 and "të paktën 10" in short.text

    async with app.state.sessionmaker() as session:
        from rental.modules.staff.repository import StaffRepository

        repo = StaffRepository(session)
        ana = await repo.get_by_email("ana@k.al")
        boss_account = await repo.get_by_email("boss@k.al")
        assert ana is not None and boss_account is not None
        ana_id, boss_id = ana.id, boss_account.id

    deactivated = await boss.post(
        f"/admin/stafi/{ana_id}",
        data={
            "csrf_token": token,
            "full_name": "Ana Leka",  # pa is_active -> çaktivizohet
        },
    )
    assert deactivated.status_code == 303
    assert "Joaktiv" in (await boss.get("/admin/stafi")).text

    self_demote = await boss.post(
        f"/admin/stafi/{boss_id}",
        data={
            "csrf_token": token,
            "full_name": "Pronari",
            "is_active": "on",
        },
    )
    assert self_demote.status_code == 400
    assert "vetes" in self_demote.text


async def test_last_superuser_cannot_be_removed(app: FastAPI) -> None:
    await _staff(app, "one@k.al", "I vetmi", superuser=True)
    await _staff(app, "two@k.al", "I dyti", superuser=True)
    async with app.state.sessionmaker() as session, session.begin():
        from rental.modules.staff.repository import StaffRepository
        from rental.modules.staff.service import StaffService

        repo = StaffRepository(session)
        one, two = await repo.get_by_email("one@k.al"), await repo.get_by_email("two@k.al")
        assert one is not None and two is not None
        service = StaffService(repo)
        # I dyti hiq rolin -> lejohet (mbetet "one")
        await service.update(two.id, full_name="I dyti", is_superuser=False, is_active=True, by=one)
        # Tani "one" është i vetmi; "two" s'është më superuser, kështu që s'mund ta prekë.
    async with app.state.sessionmaker() as session:
        from rental.core.exceptions import DomainError, ForbiddenError
        from rental.modules.staff.repository import StaffRepository
        from rental.modules.staff.service import StaffService

        repo = StaffRepository(session)
        one, two = await repo.get_by_email("one@k.al"), await repo.get_by_email("two@k.al")
        assert one is not None and two is not None
        with pytest.raises(ForbiddenError):
            await StaffService(repo).update(
                one.id, full_name="x y", is_superuser=False, is_active=False, by=two
            )
        with pytest.raises(DomainError, match="vetes"):
            await StaffService(repo).update(
                one.id, full_name="I vetmi", is_superuser=False, is_active=True, by=one
            )


async def test_change_own_password(app: FastAPI, team: dict[str, AsyncClient]) -> None:
    besa = team["besa"]
    token = await _csrf(besa)
    wrong = await besa.post(
        "/admin/llogaria",
        data={
            "csrf_token": token,
            "current_password": "gabim",
            "new_password": "fjalekalim-i-ri-99",
            "repeat_password": "fjalekalim-i-ri-99",
        },
    )
    assert wrong.status_code == 400 and "aktual nuk është i saktë" in wrong.text
    from tests.db.conftest import PASSWORD

    changed = await besa.post(
        "/admin/llogaria",
        data={
            "csrf_token": token,
            "current_password": PASSWORD,
            "new_password": "fjalekalim-i-ri-99",
            "repeat_password": "fjalekalim-i-ri-99",
        },
    )
    assert changed.status_code == 303
    assert (await besa.get("/admin")).status_code == 200  # ky sesion vazhdon me cookie të re
