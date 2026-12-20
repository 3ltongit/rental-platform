"""Afati i ruajtjes: të dhënat personale anonimizohen pas përfundimit të qerasë."""

from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from rental import cli
from rental.core.config import Settings
from rental.core.exceptions import DomainError
from rental.modules.bookings import retention
from tests.db.conftest import DB_URL, book, future, make_car, make_category, ok

pytestmark = pytest.mark.db

NOW = datetime.now(UTC)
RETENTION = timedelta(days=3 * 365)
OLD = NOW - timedelta(days=4 * 365)  # përtej afatit
RECENT = NOW - timedelta(days=365)  # brenda afatit


async def _booking(api: AsyncClient, car_id: int, slot: int, email: str) -> int:
    return int(ok(await book(api, car_id, future(slot * 5), 2, email=email), 201)["id"])


async def _sql(engine: AsyncEngine, sql: str, **params: object) -> None:
    async with engine.begin() as conn:
        await conn.execute(text(sql), params)


async def _completed(engine: AsyncEngine, booking_id: int, returned_at: datetime) -> None:
    await _sql(
        engine,
        "UPDATE bookings SET status = 'completed', returned_at = :at WHERE id = :id",
        at=returned_at,
        id=booking_id,
    )


async def _row(engine: AsyncEngine, sql: str, **params: object) -> tuple[object, ...]:
    async with engine.connect() as conn:
        return tuple((await conn.execute(text(sql), params)).one())


async def _anonymize(engine: AsyncEngine) -> retention.RetentionResult:
    async with async_sessionmaker(engine)() as session, session.begin():
        return await retention.anonymize_before(session, NOW - RETENTION, NOW)


@pytest.fixture
async def car_id(api: AsyncClient) -> int:
    return await make_car(api, await make_category(api), "AA123BB")


async def test_old_closed_bookings_and_their_customers_are_anonymized(
    api: AsyncClient, engine: AsyncEngine, car_id: int
) -> None:
    done = await _booking(api, car_id, 0, "e-vjeter@example.com")
    cancelled = await _booking(api, car_id, 1, "anuluar@example.com")
    recent = await _booking(api, car_id, 2, "e-re@example.com")
    ok(
        await api.post(
            f"/api/v1/bookings/{cancelled}/cancel", json={"reason": "Arta s'erdhi, tel. 069..."}
        )
    )
    await _completed(engine, done, OLD)
    await _completed(engine, recent, RECENT)
    await _sql(
        engine, "UPDATE bookings SET cancelled_at = :at WHERE id = :id", at=OLD, id=cancelled
    )
    await _sql(engine, "UPDATE customers SET created_at = :at", at=OLD)

    assert await _anonymize(engine) == retention.RetentionResult(bookings=2, customers=2)

    for booking_id in (done, cancelled):
        row = await _row(
            engine,
            "SELECT contact_name, contact_phone, driver_name, driver_birth_date::text, "
            "driver_license_number, customer_notes, cancellation_reason, total_price > 0, "
            "anonymized_at IS NOT NULL FROM bookings WHERE id = :id",
            id=booking_id,
        )
        assert row == ("Anonim", "", "Anonim", "1900-01-01", "", None, None, True, True)
        emails = await _row(
            engine, "SELECT count(*) FROM outbound_emails WHERE booking_id = :id", id=booking_id
        )
        assert emails == (0,)
    history = await _row(
        engine,
        "SELECT string_agg(action || ':' || coalesce(details, '-'), ',' ORDER BY id) "
        "FROM booking_events WHERE booking_id = :id",
        id=cancelled,
    )
    assert history == ("created:-,cancelled:-,anonymized:-",)  # arsyeja e anulimit u fshi

    customer = await _row(
        engine,
        "SELECT c.email, c.full_name, c.phone FROM customers c "
        "JOIN bookings b ON b.customer_id = c.id WHERE b.id = :id",
        id=done,
    )
    assert customer[1:] == ("Anonim", "")
    assert str(customer[0]).startswith("anonim-") and str(customer[0]).endswith("@anonim.invalid")

    # Brenda afatit: asgjë s'preket.
    untouched = await _row(
        engine,
        "SELECT b.contact_name, c.email FROM bookings b JOIN customers c "
        "ON c.id = b.customer_id WHERE b.id = :id",
        id=recent,
    )
    assert untouched == ("Arta Hoxha", "e-re@example.com")

    # Një herë e mjafton.
    assert await _anonymize(engine) == retention.RetentionResult(bookings=0, customers=0)


async def test_open_bookings_and_blacklisted_customers_are_kept(
    api: AsyncClient, engine: AsyncEngine, car_id: int
) -> None:
    old = await _booking(api, car_id, 0, "aktiv@example.com")
    pending = await _booking(api, car_id, 1, "aktiv@example.com")
    blocked = await _booking(api, car_id, 2, "i-bllokuar@example.com")
    await _completed(engine, old, OLD)
    await _completed(engine, blocked, OLD)
    # Edhe një pending me data shumë të vjetra s'preket: rezervimi s'ka përfunduar.
    await _sql(
        engine,
        "UPDATE bookings SET period = tstzrange(:a, :b), car_period = tstzrange(:a, :b) "
        "WHERE id = :id",
        a=OLD,
        b=OLD + timedelta(days=1),
        id=pending,
    )
    await _sql(
        engine,
        "UPDATE customers SET is_blacklisted = true, blacklist_reason = 'dëmtoi makinën' "
        "WHERE email = 'i-bllokuar@example.com'",
    )
    await _sql(engine, "UPDATE customers SET created_at = :at", at=OLD)

    # Lista e zezë me afat më të gjatë (5 vjet nga qeraja e fundit, 4 vjet më parë): mbahet.
    five_years = NOW - timedelta(days=5 * 365)
    async with async_sessionmaker(engine)() as session, session.begin():
        kept = await retention.anonymize_before(session, NOW - RETENTION, NOW, five_years)
    # Dy rezervimet e mbyllura po; asnjë klient: njëri ka një pending, tjetri është i bllokuar.
    assert kept == retention.RetentionResult(bookings=2, customers=0)
    assert await _row(engine, "SELECT contact_name FROM bookings WHERE id = :id", id=pending) == (
        "Arta Hoxha",
    )
    assert await _row(
        engine, "SELECT blacklist_reason FROM customers WHERE email = 'i-bllokuar@example.com'"
    ) == ("dëmtoi makinën",)

    # Pa afat të veçantë: edhe klienti i bllokuar anonimizohet dhe del nga lista e zezë.
    assert await _anonymize(engine) == retention.RetentionResult(bookings=0, customers=1)
    assert await _row(
        engine,
        "SELECT full_name, is_blacklisted, blacklist_reason FROM customers "
        "WHERE email LIKE 'anonim-%'",
    ) == ("Anonim", False, None)


async def test_background_job_uses_the_retention_period(
    api: AsyncClient, engine: AsyncEngine, car_id: int
) -> None:
    done = await _booking(api, car_id, 0, "a@example.com")
    await _completed(engine, done, OLD)
    sessionmaker: async_sessionmaker[AsyncSession] = async_sessionmaker(engine)
    result = await retention.anonymize_expired_data(sessionmaker, RETENTION)
    assert result.bookings == 1
    # Klienti u krijua sot: mbahet (afati numërohet edhe nga krijimi i tij).
    assert result.customers == 0


# ---------------------------------------------------------------- Komanda në terminal


@pytest.fixture
def cli_settings(monkeypatch: pytest.MonkeyPatch, settings: Settings) -> Settings:
    db_settings = settings.model_copy(update={"database_url": DB_URL, "data_retention_days": 1095})
    monkeypatch.setattr(cli, "get_settings", lambda: db_settings)
    return db_settings


async def test_cli_dry_run_counts_without_changing(
    api: AsyncClient,
    engine: AsyncEngine,
    car_id: int,
    cli_settings: Settings,
    capsys: pytest.CaptureFixture[str],
) -> None:
    done = await _booking(api, car_id, 0, "a@example.com")
    await _completed(engine, done, OLD)
    await cli._run(cli.build_parser().parse_args(["anonymize", "--dry-run"]))
    assert "1 rezervime" in capsys.readouterr().out
    assert await _row(engine, "SELECT anonymized_at FROM bookings WHERE id = :id", id=done) == (
        None,
    )

    await cli._run(cli.build_parser().parse_args(["anonymize"]))
    assert "U anonimizuan 1 rezervime" in capsys.readouterr().out


async def test_cli_requires_a_retention_period(
    engine: AsyncEngine, cli_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    no_period = cli_settings.model_copy(update={"data_retention_days": 0})
    monkeypatch.setattr(cli, "get_settings", lambda: no_period)
    with pytest.raises(DomainError, match="Afati"):
        await cli._run(cli.build_parser().parse_args(["anonymize"]))
