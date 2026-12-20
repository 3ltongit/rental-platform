"""Fixture për testet me PostgreSQL të vërtetë.

Ekzekutohen vetëm kur `RENTAL_TEST_DATABASE_URL` është vendosur (në CI). Databaza
duhet të jetë vetëm për teste: tabelat pastrohen para çdo testi.
"""

import hashlib
import io
import os
import re
import subprocess
import sys
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient, Response
from PIL import Image
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from rental.core.config import Settings
from rental.core.database import Base
from rental.core.email import MemorySender
from rental.main import create_app
from rental.modules.staff.repository import StaffRepository
from rental.modules.staff.service import StaffService

DB_URL = os.environ.get("RENTAL_TEST_DATABASE_URL", "")
PROJECT_ROOT = Path(__file__).resolve().parents[2]
ADMIN = {"X-API-Key": "test-admin-key"}


def run_alembic(*args: str) -> subprocess.CompletedProcess[str]:
    """Alembic në proces më vete, si në prodhim (Dockerfile)."""
    env = os.environ | {"RENTAL_DATABASE_URL": DB_URL, "RENTAL_ADMIN_API_KEY": "x"}
    return subprocess.run(  # noqa: S603
        [sys.executable, "-m", "alembic", *args],
        cwd=PROJECT_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.fixture(scope="session")
def migrated() -> Iterator[None]:
    if not DB_URL:
        pytest.skip("RENTAL_TEST_DATABASE_URL s'është vendosur")
    for args in (("downgrade", "base"), ("upgrade", "head")):
        result = run_alembic(*args)
        assert result.returncode == 0, result.stderr
    yield


@pytest.fixture
async def engine(migrated: None) -> AsyncIterator[AsyncEngine]:
    engine = create_async_engine(DB_URL)
    tables = ", ".join(t.name for t in Base.metadata.sorted_tables)
    async with engine.begin() as conn:
        # Para testit (jo pas): nëse një test dështon, të dhënat mbeten për t'u parë.
        await conn.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
    yield engine
    await engine.dispose()


@pytest.fixture
async def app(engine: AsyncEngine, settings: Settings) -> AsyncIterator[FastAPI]:
    db_settings = settings.model_copy(
        # Detyrat në sfond s'nisen: testet i thërrasin vetë, që rezultati të jetë i sigurt.
        update={
            "database_url": DB_URL,
            "pending_expiry_hours": 0,
            "email_send_interval_seconds": 0,
            "staff_notify_emails": ["stafi@kompania.al"],
        }
    )
    app = create_app(db_settings)
    app.state.email_sender = MemorySender()
    async with app.router.lifespan_context(app):
        yield app


@pytest.fixture
async def api(app: FastAPI) -> AsyncIterator[AsyncClient]:
    """Klient me çelësin e adminit (endpoint-et publike e injorojnë)."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test", headers=ADMIN) as c:
        yield c


class FakeClock:
    """Ora e aplikacionit në teste: `clock.at(...)` e çon përpara (p.sh. për kthimin)."""

    def __init__(self) -> None:
        self.now: datetime | None = None  # None = ora e vërtetë

    def at(self, moment: datetime) -> None:
        self.now = moment

    def __call__(self) -> datetime:
        return self.now or datetime.now(UTC)


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> FakeClock:
    fake = FakeClock()
    monkeypatch.setattr("rental.core.clock.utcnow", fake)
    return fake


# ---------------------------------------------------------------- Ndihmës për të dhënat


def future(days: float, hour: int = 10) -> datetime:
    """Një kohë në të ardhmen (rezervimet s'mund të nisin në të kaluarën)."""
    base = datetime.now(UTC).replace(hour=hour, minute=0, second=0, microsecond=0)
    return base + timedelta(days=30 + days)


def iso(value: datetime) -> str:
    return value.isoformat()


def ok(response: Response, status: int = 200) -> Any:
    assert response.status_code == status, f"{response.status_code}: {response.text}"
    return response.json()


async def make_category(api: AsyncClient, slug: str = "ekonomike", **extra: Any) -> int:
    body = {"name": {"sq": slug.title()}, "slug": slug, "deposit": "200"} | extra
    return int(ok(await api.post("/api/v1/categories", json=body), 201)["id"])


async def make_location(api: AsyncClient, fee: str = "0", **extra: Any) -> int:
    body = {"name": {"sq": "Aeroporti"}, "kind": "airport", "city": "Tiranë", "fee": fee} | extra
    return int(ok(await api.post("/api/v1/locations", json=body), 201)["id"])


async def make_car(api: AsyncClient, category_id: int, plate: str, **extra: Any) -> int:
    body = {
        "category_id": category_id,
        "plate": plate,
        "brand": "Toyota",
        "model": "Yaris",
        "year": 2023,
        "transmission": "automatic",
        "fuel": "hybrid",
        "daily_price": "40",
    } | extra
    return int(ok(await api.post("/api/v1/cars", json=body), 201)["id"])


async def book(
    api: AsyncClient,
    car_id: int,
    start: datetime,
    days: float,
    *,
    email: str = "arta@example.com",
    phone: str | None = None,
    **extra: Any,
) -> Response:
    # Telefon i ndryshëm për çdo email (përndryshe do të ishin "i njëjti klient" për kufirin e
    # rezervimeve në pritje, shih service.MAX_OPEN_PENDING_PER_CONTACT).
    if phone is None:
        digest = int(hashlib.sha256(email.lower().encode()).hexdigest(), 16)
        phone = "+355691234567" if email == "arta@example.com" else f"+35569{digest % 10**7:07d}"
    body = {
        "car_id": car_id,
        "pickup_at": iso(start),
        "return_at": iso(start + timedelta(days=days)),
        "customer": {"email": email, "full_name": "Arta Hoxha", "phone": phone},
        "driver": {
            "full_name": "Arta Hoxha",
            "birth_date": "1990-03-10",
            "license_number": "AL123456",
            "license_issued_on": "2010-05-01",
        },
    } | extra
    return await api.post("/api/v1/bookings", json=body)


def jpeg_with_gps(width: int = 2400, height: int = 1600) -> bytes:
    exif = Image.Exif()
    exif[0x8825] = {1: "N", 2: (41.0, 19.0, 50.0), 3: "E", 4: (19.0, 49.0, 10.0)}
    out = io.BytesIO()
    Image.new("RGB", (width, height), "blue").save(out, format="JPEG", exif=exif)
    return out.getvalue()


# ---------------------------------------------------------------- Paneli i adminit

PASSWORD = "fjalekalim-i-forte-123"


async def _staff(
    app: FastAPI,
    email: str = "besa@kompania.al",
    name: str = "Besa Kola",
    *,
    superuser: bool = True,
) -> int:
    async with app.state.sessionmaker() as session, session.begin():
        service = StaffService(StaffRepository(session))
        staff = await service.create(email, name, PASSWORD, is_superuser=superuser)
        return staff.id


async def login(app: FastAPI, email: str) -> AsyncClient:
    """Klient i ri shfletuesi, i loguar me këtë email (mbyllet nga thirrësi)."""
    client = AsyncClient(transport=ASGITransport(app=app), base_url="http://test")
    response = await client.post("/admin/hyrja", data={"email": email, "password": PASSWORD})
    assert response.status_code == 303, response.text
    return client


@pytest.fixture
async def panel(app: FastAPI) -> AsyncIterator[AsyncClient]:
    """Klient i shfletuesit (pa çelës API), i loguar si superuser."""
    await _staff(app)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post(
            "/admin/hyrja",
            data={"email": "Besa@Kompania.al", "password": PASSWORD, "next": "/admin"},
        )
        assert response.status_code == 303, response.text
        yield client


async def _csrf(client: AsyncClient) -> str:
    page = await client.get("/admin")
    match = re.search(r'"X-CSRF-Token": "([0-9a-f]+)"', page.text)
    assert match, page.text
    return match.group(1)
