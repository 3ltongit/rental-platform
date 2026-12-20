"""Afati i ruajtjes: anonimizimi i të dhënave personale të rezervimeve të vjetra.

`RENTAL_DATA_RETENTION_DAYS` ditë pas përfundimit të qerasë (kthimi i makinës ose anulimi)
fshihen të dhënat që identifikojnë klientin dhe shoferin. Rezervimi mbetet, me datat, makinën
dhe çmimet (kontabiliteti, statistikat), por pa emër, telefon, datëlindje, patentë, shënime
apo emaile. Rezervimet e hapura (pending, confirmed, active) s'preken kurrë.

Klienti anonimizohet kur s'i ka mbetur asnjë rezervim me të dhëna. Klientët në listën e zezë
mbahen më gjatë vetëm nëse `RENTAL_BLACKLIST_RETENTION_DAYS` është më i madh se afati i
përgjithshëm (numëruar nga qeraja e tyre e fundit), që stafi t'i njohë nëse rezervojnë sërish;
pastaj anonimizohen dhe dalin nga lista e zezë.

Me UPDATE në masë, si `expire_pending`: i sigurt edhe kur ekzekutohet paralelisht, dhe një
rezervim anonimizohet vetëm një herë (`anonymized_at`). S'kthehet mbrapsht, përveç nga
kopjet (backup) më të vjetra se afati, që fshihen vetë pas BACKUP_KEEP_DAYS.
"""

import logging
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import (
    ColumnElement,
    delete,
    exists,
    func,
    insert,
    literal,
    or_,
    select,
    update,
)
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from rental.modules.bookings.models import Booking, BookingEvent, BookingStatus, OutboundEmail
from rental.modules.customers.models import Customer

# Booking lidhet me Car/Location: modelet e flotës duhet të jenë të regjistruara edhe kur ky
# modul përdoret jashtë aplikacionit (rental.cli), përndryshe SQLAlchemy s'i gjen.
from rental.modules.fleet import models as _fleet_models  # noqa: F401

logger = logging.getLogger(__name__)

RETENTION_CHECK_INTERVAL = timedelta(hours=24)
ANONYMOUS = "Anonim"
# Fushat e detyrueshme të datave s'mund të mbeten bosh: zëvendësohen me këtë vlerë.
ANONYMOUS_DATE = date(1900, 1, 1)
CLOSED_STATUSES = (BookingStatus.COMPLETED, BookingStatus.CANCELLED)


@dataclass(frozen=True)
class RetentionResult:
    bookings: int
    customers: int


def _ended_at() -> ColumnElement[datetime]:
    """Kur përfundoi qeraja: kthimi, anulimi, ose (për të dhëna të vjetra) fundi i planifikuar."""
    return func.coalesce(Booking.returned_at, Booking.cancelled_at, func.upper(Booking.period))


def _due_bookings(cutoff: datetime) -> tuple[ColumnElement[bool], ...]:
    return (
        Booking.anonymized_at.is_(None),
        Booking.status.in_(CLOSED_STATUSES),
        _ended_at() < cutoff,
    )


def _due_customers(
    cutoff: datetime, blacklist_cutoff: datetime | None = None
) -> tuple[ColumnElement[bool], ...]:
    """`blacklist_cutoff`: kufiri për listën e zezë (afat më i gjatë); None = si të tjerët."""
    has_open_data = exists().where(
        Booking.customer_id == Customer.id, Booking.anonymized_at.is_(None)
    )
    last_rental_end = (
        select(func.max(_ended_at())).where(Booking.customer_id == Customer.id).scalar_subquery()
    )
    blacklist_expired = func.coalesce(last_rental_end, Customer.created_at) < min(
        cutoff, blacklist_cutoff or cutoff
    )
    return (
        Customer.anonymized_at.is_(None),
        Customer.created_at < cutoff,
        ~has_open_data,
        or_(Customer.is_blacklisted.is_(False), blacklist_expired),
    )


async def count_due(
    session: AsyncSession, cutoff: datetime, blacklist_cutoff: datetime | None = None
) -> RetentionResult:
    """Sa do të anonimizoheshin tani (për `--dry-run`). Klientët numërohen pa llogaritur
    rezervimet që do të anonimizoheshin në të njëjtin hap, ndaj numri real mund të jetë më i madh.
    """
    bookings = await session.scalar(
        select(func.count()).select_from(Booking).where(*_due_bookings(cutoff))
    )
    customers = await session.scalar(
        select(func.count()).select_from(Customer).where(*_due_customers(cutoff, blacklist_cutoff))
    )
    return RetentionResult(bookings or 0, customers or 0)


async def anonymize_before(
    session: AsyncSession,
    cutoff: datetime,
    now: datetime,
    blacklist_cutoff: datetime | None = None,
) -> RetentionResult:
    result = await session.scalars(
        update(Booking)
        .where(*_due_bookings(cutoff))
        .values(
            contact_name=ANONYMOUS,
            contact_phone="",
            driver_name=ANONYMOUS,
            driver_birth_date=ANONYMOUS_DATE,
            driver_license_number="",
            driver_license_issued_on=ANONYMOUS_DATE,
            driver_license_country=None,
            flight_number=None,
            customer_notes=None,
            internal_notes=None,
            cancellation_reason=None,
            anonymized_at=now,
        )
        .returning(Booking.id)
        .execution_options(synchronize_session=False)
    )
    booking_ids = list(result.all())
    if booking_ids:
        # Emailet (adresa e marrësit) s'duhen më: janë dërguar ose kanë dështuar prej vitesh.
        await session.execute(
            delete(OutboundEmail).where(OutboundEmail.booking_id.in_(booking_ids))
        )
        # Arsyeja e anulimit është tekst i lirë (mund të ketë të dhëna personale); historia
        # tjetër (km, karburanti, emrat e stafit) mbetet.
        await session.execute(
            update(BookingEvent)
            .where(BookingEvent.booking_id.in_(booking_ids), BookingEvent.action == "cancelled")
            .values(details=None)
        )
        await session.execute(
            insert(BookingEvent).from_select(
                ["booking_id", "action", "actor", "created_at"],
                select(Booking.id, literal("anonymized"), literal("Sistemi"), literal(now)).where(
                    Booking.id.in_(booking_ids)
                ),
            )
        )

    customers = await session.scalars(
        update(Customer)
        .where(*_due_customers(cutoff, blacklist_cutoff))
        .values(
            # Emaili është unik: adresë e pavlefshme (.invalid) me ID-në. Nëse personi rezervon
            # sërish, krijohet një klient i ri.
            email=func.concat("anonim-", Customer.id, "@anonim.invalid"),
            full_name=ANONYMOUS,
            phone="",
            country=None,
            password_hash=None,
            internal_notes=None,
            is_blacklisted=False,  # një klient pa emër/email s'njihet më
            blacklist_reason=None,
            anonymized_at=now,
        )
        .returning(Customer.id)
        .execution_options(synchronize_session=False)
    )
    return RetentionResult(len(booking_ids), len(list(customers.all())))


async def anonymize_expired_data(
    sessionmaker: async_sessionmaker[AsyncSession],
    retention: timedelta,
    blacklist_retention: timedelta | None = None,
) -> RetentionResult:
    """Detyra në sfond (main.py): një herë në nisje dhe pastaj çdo 24 orë."""
    now = datetime.now(UTC)
    blacklist_cutoff = now - blacklist_retention if blacklist_retention else None
    async with sessionmaker() as session, session.begin():
        result = await anonymize_before(session, now - retention, now, blacklist_cutoff)
    if result.bookings or result.customers:
        logger.info(
            "Afati i ruajtjes: u anonimizuan %d rezervime dhe %d klientë.",
            result.bookings,
            result.customers,
        )
    return result
