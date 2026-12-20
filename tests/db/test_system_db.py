"""Gjendja e sistemit: /metrics (Prometheus) dhe /admin/sistemi, me databazë."""

from datetime import UTC, datetime, timedelta

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from rental.modules.bookings.emails import outbox_stats
from tests.db.conftest import ADMIN, _staff, book, future, login, make_car, make_category, ok

pytestmark = pytest.mark.db


async def _bookings_with_emails(api: AsyncClient, engine: AsyncEngine) -> None:
    """Dy rezervime -> 4 emaile në pritje (klienti + stafi); njëri dështoi, njëri u dërgua."""
    car_id = await make_car(api, await make_category(api), "AA123BB")
    ok(await book(api, car_id, future(0), 1, email="a@example.com"), 201)
    ok(await book(api, car_id, future(5), 1, email="b@example.com"), 201)
    async with engine.begin() as conn:
        ids = (await conn.execute(text("SELECT id FROM outbound_emails ORDER BY id"))).scalars()
        first, second, third, _ = list(ids)
        await conn.execute(
            text("UPDATE outbound_emails SET status = 'failed', attempts = 6 WHERE id = :id"),
            {"id": first},
        )
        await conn.execute(
            text("UPDATE outbound_emails SET status = 'sent', sent_at = now() WHERE id = :id"),
            {"id": second},
        )
        # Një email që po riprovohet dhe pret prej një ore (detyra s'po e dërgon).
        await conn.execute(
            text("UPDATE outbound_emails SET attempts = 2, next_attempt_at = :at WHERE id = :id"),
            {"id": third, "at": datetime.now(UTC) - timedelta(hours=1)},
        )


async def test_outbox_stats(api: AsyncClient, engine: AsyncEngine) -> None:
    await _bookings_with_emails(api, engine)
    async with async_sessionmaker(engine)() as session:
        stats = await outbox_stats(session, datetime.now(UTC))
    assert (stats.pending, stats.retrying, stats.failed) == (2, 1, 1)
    assert (stats.sent_last_day, stats.failed_last_day) == (1, 1)
    assert 3500 < stats.overdue_seconds < 3700


TOKEN = "m" * 40


@pytest.fixture(autouse=True)
def metrics_token(app: FastAPI) -> None:
    app.state.settings = app.state.settings.model_copy(update={"metrics_token": SecretStr(TOKEN)})


async def test_prometheus_endpoint(api: AsyncClient, engine: AsyncEngine) -> None:
    await _bookings_with_emails(api, engine)
    response = await api.get("/metrics", headers={"Authorization": f"Bearer {TOKEN}"})
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain; version=0.0.4")
    body = response.text
    assert 'rental_email_outbox{state="pending"} 2' in body
    assert 'rental_email_outbox{state="failed"} 1' in body
    assert 'rental_email_last_day{result="sent"} 1' in body
    assert 'route="/api/v1/bookings"' in body  # kërkesat e mësipërme u matën


async def test_prometheus_needs_the_metrics_token_not_the_admin_key(app: FastAPI) -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        response = await c.get("/metrics", headers={"Authorization": f"Bearer {TOKEN}"})
        admin = await c.get("/metrics", headers=ADMIN)
    assert response.status_code == 200
    assert admin.status_code == 401


async def test_system_page_for_superuser_only(
    app: FastAPI, panel: AsyncClient, api: AsyncClient, engine: AsyncEngine
) -> None:
    await _bookings_with_emails(api, engine)
    app.state.metrics.job_failed("email_outbox", 0.1, ConnectionError("SMTP s'përgjigjet"))
    page = await panel.get("/admin/sistemi")
    assert page.status_code == 200
    html = page.text
    assert 'href="/admin/sistemi" aria-current="page"' in html
    assert "Dërgimi i emaileve" in html and "Po dështon" in html
    assert "ConnectionError: SMTP s&#39;përgjigjet" in html
    assert "Emaile të dështuara (24 orë)" in html
    assert "<code>POST /api/v1/bookings</code>" in html

    await _staff(app, "arta@kompania.al", "Arta", superuser=False)
    regular = await login(app, "arta@kompania.al")
    try:
        assert (await regular.get("/admin/sistemi")).status_code == 403
        assert "/admin/sistemi" not in (await regular.get("/admin")).text
    finally:
        await regular.aclose()
