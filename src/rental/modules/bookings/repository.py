from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import (
    ColumnElement,
    Select,
    and_,
    exists,
    func,
    insert,
    literal,
    or_,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import Range
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from rental.core.exceptions import ConflictError
from rental.modules.bookings.models import (
    BLOCKING_STATUSES,
    PUBLIC_SOURCES,
    Booking,
    BookingEvent,
    BookingStatus,
    EmailKind,
    Extra,
    OutboundEmail,
)
from rental.modules.bookings.schemas import BookingFilters
from rental.modules.customers.models import Customer


class DuplicateReferenceError(Exception):
    """Referenca e gjeneruar ekziston tashmë. Shërbimi provon me një tjetër."""


class BookingRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def is_car_available(
        self, car_id: int, start: datetime, end: datetime, *, exclude_id: int | None = None
    ) -> bool:
        """`exclude_id`: rezervimi që po ndryshohet nuk konflikton me veten."""
        overlap = select(Booking.id).where(Booking.car_id == car_id, _occupying(start, end))
        if exclude_id is not None:
            overlap = overlap.where(Booking.id != exclude_id)
        taken = await self.session.scalar(select(exists(overlap)))
        return not taken

    async def count_open_pending(self, email: str, phone: str) -> int:
        """Rezervimet publike ende pa konfirmim me këtë email ose telefon (klientë njëlloj)."""
        count = await self.session.scalar(
            select(func.count())
            .select_from(Booking)
            .join(Customer, Customer.id == Booking.customer_id)
            .where(
                Booking.status == BookingStatus.PENDING,
                Booking.source.in_(PUBLIC_SOURCES),
                or_(Customer.email == email, Booking.contact_phone == phone),
            )
        )
        return count or 0

    async def busy_car_ids(self, start: datetime, end: datetime) -> set[int]:
        """Makinat e zëna (pjesërisht) në [start, end) - një query për gjithë listën."""
        result = await self.session.scalars(
            select(Booking.car_id).where(_occupying(start, end)).distinct()
        )
        return set(result.all())

    async def get(self, booking_id: int) -> Booking | None:
        return await self.session.get(Booking, booking_id)

    async def get_for_update(self, booking_id: int) -> Booking | None:
        """Për veprimet që e ndryshojnë: SELECT ... FOR UPDATE deri në fund të transaksionit.

        Dy veprime njëkohësisht (p.sh. konfirmo + anulo, ose dorëzimi + skadimi automatik)
        radhiten: i dyti pret dhe pastaj sheh statusin e ri. `populate_existing`: gjendja
        e freskët nga databaza, jo objekti i vjetër në sesion.
        """
        return await self.session.get(
            Booking, booking_id, with_for_update=True, populate_existing=True
        )

    async def list(self, filters: BookingFilters) -> tuple[Sequence[Booking], int]:
        """Rezervimet sipas filtrave + numri total (për faqosjen)."""
        query = self._filtered(filters)
        total = await self.session.scalar(select(func.count()).select_from(query.subquery()))
        ordering = {
            "pickup_asc": func.lower(Booking.period).asc(),
            "pickup_desc": func.lower(Booking.period).desc(),
            "created_desc": Booking.created_at.desc(),
        }[filters.order]
        result = await self.session.scalars(
            query.order_by(ordering, Booking.id.desc()).limit(filters.limit).offset(filters.offset)
        )
        return result.all(), total or 0

    def _filtered(self, filters: BookingFilters) -> Select[Booking]:
        query = select(Booking)
        if filters.status:
            query = query.where(Booking.status.in_(filters.status))
        if filters.car_id is not None:
            query = query.where(Booking.car_id == filters.car_id)
        if filters.assigned_staff_id is not None:
            query = query.where(Booking.assigned_staff_id == filters.assigned_staff_id)
        if filters.unassigned:
            query = query.where(Booking.assigned_staff_id.is_(None))
        if filters.customer_id is not None:
            query = query.where(Booking.customer_id == filters.customer_id)
        if filters.from_ or filters.to:
            # Kufi bosh = i pafund nga ajo anë.
            query = query.where(
                Booking.period.overlaps(Range(filters.from_, filters.to, bounds="[)"))
            )
        pickup, returned = func.lower(Booking.period), func.upper(Booking.period)
        for column, value, op in (
            (pickup, filters.pickup_from, "ge"),
            (pickup, filters.pickup_to, "lt"),
            (returned, filters.return_from, "ge"),
            (returned, filters.return_to, "lt"),
        ):
            if value is not None:
                query = query.where(column >= value if op == "ge" else column < value)
        if filters.q:
            pattern = f"%{_escape_like(filters.q.strip())}%"
            columns = (
                Booking.reference,
                Booking.driver_name,
                Booking.contact_name,
                Customer.email,
                Customer.full_name,
            )
            query = query.join(Customer, Customer.id == Booking.customer_id).where(
                or_(*(column.ilike(pattern, escape="\\") for column in columns))
            )
        return query

    async def expire_pending(self, created_before: datetime, now: datetime, reason: str) -> int:
        """Anulon me një UPDATE të vetëm; i sigurt edhe kur ekzekutohet paralelisht."""
        result = await self.session.scalars(
            update(Booking)
            .where(Booking.status == BookingStatus.PENDING, Booking.created_at < created_before)
            .values(status=BookingStatus.CANCELLED, cancelled_at=now, cancellation_reason=reason)
            .returning(Booking.id)
            .execution_options(synchronize_session=False)
        )
        expired = list(result.all())
        if expired:
            await self.session.execute(
                insert(OutboundEmail).from_select(
                    ["booking_id", "kind", "recipient", "language"],
                    select(
                        Booking.id,
                        literal(EmailKind.BOOKING_CANCELLED.value),
                        Customer.email,
                        Booking.language,
                    )
                    .join(Customer, Customer.id == Booking.customer_id)
                    .where(Booking.id.in_(expired)),
                )
            )
            await self.session.execute(
                insert(BookingEvent),
                [
                    {
                        "booking_id": booking_id,
                        "action": "expired",
                        "actor": "Sistemi",
                        "details": reason,
                        "created_at": now,
                    }
                    for booking_id in expired
                ],
            )
        return len(expired)

    async def claim(self, booking_id: int, staff_id: int, now: datetime) -> tuple[bool, Booking]:
        """Merr rezervimin vetëm nëse është pa përgjegjës - një UPDATE atomik në databazë."""
        result = await self.session.scalars(
            update(Booking)
            .where(Booking.id == booking_id, Booking.assigned_staff_id.is_(None))
            .values(assigned_staff_id=staff_id, assigned_at=now)
            .returning(Booking.id)
            .execution_options(synchronize_session=False)
        )
        claimed = result.first() is not None
        # Gjendja e freskët nga databaza (objekti në sesion mund të jetë i vjetër).
        booking = await self.session.get(Booking, booking_id, populate_existing=True)
        assert booking is not None  # noqa: S101 - u ngarkua para thirrjes
        return claimed, booking

    async def save(self, booking: Booking) -> Booking:
        try:
            async with self.session.begin_nested():
                self.session.add(booking)
        except IntegrityError as exc:
            _raise_if_overlap(exc)
            raise
        return booking

    async def get_extras(self, extra_ids: Sequence[int]) -> Sequence[Extra]:
        if not extra_ids:
            return []
        result = await self.session.scalars(select(Extra).where(Extra.id.in_(extra_ids)))
        return result.all()

    async def add(self, booking: Booking) -> Booking:
        try:
            # Savepoint: nëse INSERT-i dështon, kthehet mbrapsht vetëm ai,
            # jo gjithë transaksioni. Kështu mund të provohet përsëri.
            async with self.session.begin_nested():
                self.session.add(booking)
        except IntegrityError as exc:
            error = str(exc.orig)
            if "uq_bookings_reference" in error:
                raise DuplicateReferenceError from exc
            _raise_if_overlap(exc)
            raise
        return booking


def _escape_like(text: str) -> str:
    """Teksti i kërkimit fjalë për fjalë: "%" dhe "_" s'janë shenja zëvendësimi."""
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _occupying(start: datetime, end: datetime) -> ColumnElement[bool]:
    """Rezervimet që e mbajnë makinën në [start, end).

    Përveç mbivendosjes: një qera aktive që ka kaluar orën e kthimit (klienti është vonë)
    e mban makinën derisa të regjistrohet kthimi, pavarësisht datave të kërkuara; nuk
    dihet kur do të kthehet. Kufizimi EXCLUDE në databazë s'e mbulon këtë rast.
    """
    return and_(
        Booking.status.in_(BLOCKING_STATUSES),
        or_(
            Booking.car_period.overlaps(Range(start, end, bounds="[)")),
            and_(
                Booking.status == BookingStatus.ACTIVE,
                func.upper(Booking.car_period) <= func.now(),
            ),
        ),
    )


def _raise_if_overlap(exc: IntegrityError) -> None:
    # Mbrojtja e fundit: kufizimi EXCLUDE kapi një rezervim të njëkohshëm.
    if "no_overlapping_bookings" in str(exc.orig):
        raise ConflictError("Autovetura sapo u rezervua nga dikush tjetër.") from exc


class ExtraRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(self, extra_id: int) -> Extra | None:
        return await self.session.get(Extra, extra_id)

    async def list_active(self) -> Sequence[Extra]:
        result = await self.session.scalars(
            select(Extra).where(Extra.is_active.is_(True)).order_by(Extra.sort_order, Extra.id)
        )
        return result.all()

    async def list_all(self) -> Sequence[Extra]:
        result = await self.session.scalars(select(Extra).order_by(Extra.sort_order, Extra.id))
        return result.all()

    async def exists_code(self, code: str) -> bool:
        result = await self.session.scalar(select(Extra.id).where(Extra.code == code))
        return result is not None

    async def save(self, extra: Extra) -> Extra:
        self.session.add(extra)
        await self.session.flush()
        return extra
