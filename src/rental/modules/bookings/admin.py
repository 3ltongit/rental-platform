"""Administrimi i rezervimeve: lista, konfirmimi, anulimi, dorëzimi dhe kthimi.

Rrjedha e statuseve:

    pending ──confirm──> confirmed ──pick_up──> active ──return_car──> completed
       │                    │
       └──────cancel────────┴──> cancelled

Datat ndryshohen (reschedule) në pending/confirmed; në active vetëm data e kthimit.
Makina ndërrohet (change_car) vetëm para marrjes: pending/confirmed.
Gjatë qerasë (active) makina ndërrohet me swap_car: kthehet e vjetra, jepet e reja.

Rezervimi i anuluar ose i përfunduar e liron makinën automatikisht
(kufizimi në databazë mbulon vetëm pending/confirmed/active).
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Protocol

from sqlalchemy.dialects.postgresql import Range

from rental.core.exceptions import ConflictError, DomainError, ForbiddenError, NotFoundError
from rental.modules.bookings.emails import queue_email
from rental.modules.bookings.models import (
    Booking,
    BookingCarSwap,
    BookingEvent,
    BookingStatus,
    EmailKind,
)
from rental.modules.bookings.pricing import (
    Discount,
    calculate_price,
    extra_km_charge,
    extra_total,
    fuel_charge,
    late_return_fee,
    rental_days,
)
from rental.modules.bookings.schemas import (
    BookingFilters,
    ChangeCarIn,
    HandoverIn,
    RescheduleIn,
    ReturnIn,
    SwapCarIn,
)
from rental.modules.bookings.service import check_driver
from rental.modules.fleet.service import FleetService
from rental.modules.staff.models import Staff

S = BookingStatus

# Nga cilat statuse lejohet çdo veprim.
ALLOWED_FROM: dict[str, frozenset[BookingStatus]] = {
    "confirm": frozenset({S.PENDING}),
    "cancel": frozenset({S.PENDING, S.CONFIRMED}),
    # Klienti që vjen direkt në zyrë: mund të dorëzohet edhe pa konfirmim të mëparshëm.
    "pick_up": frozenset({S.PENDING, S.CONFIRMED}),
    "return_car": frozenset({S.ACTIVE}),
    "reschedule": frozenset({S.PENDING, S.CONFIRMED, S.ACTIVE}),
    "change_car": frozenset({S.PENDING, S.CONFIRMED}),
    "swap_car": frozenset({S.ACTIVE}),
}


@dataclass(frozen=True)
class Leg:
    """Një pjesë e qerasë me një makinë: nga dorëzimi (ose ndërrimi) deri në kthim."""

    start_at: datetime
    start_odometer_km: int
    start_fuel_level: int
    end_odometer_km: int
    end_fuel_level: int
    full_tank_price: Decimal | None


def _current_leg_start(booking: Booking) -> tuple[datetime, int, int]:
    """Kur, me sa km dhe sa karburant u dha makina që klienti ka tani."""
    if booking.swaps:
        last = booking.swaps[-1]
        return last.swapped_at, last.to_odometer_km, last.to_fuel_level
    assert booking.picked_up_at is not None  # noqa: S101 - statusi active e garanton
    assert booking.pickup_odometer_km is not None  # noqa: S101
    assert booking.pickup_fuel_level is not None  # noqa: S101
    return booking.picked_up_at, booking.pickup_odometer_km, booking.pickup_fuel_level


def _legs(booking: Booking, end_odometer_km: int, end_fuel_level: int) -> list[Leg]:
    """Të gjitha pjesët e qerasë, e fundit mbyllet me vlerat e kthimit."""
    assert booking.picked_up_at is not None  # noqa: S101
    assert booking.pickup_odometer_km is not None  # noqa: S101
    assert booking.pickup_fuel_level is not None  # noqa: S101
    legs = []
    start = (booking.picked_up_at, booking.pickup_odometer_km, booking.pickup_fuel_level)
    for swap in booking.swaps:
        legs.append(
            Leg(*start, swap.from_odometer_km, swap.from_fuel_level, swap.from_full_tank_price)
        )
        start = (swap.swapped_at, swap.to_odometer_km, swap.to_fuel_level)
    legs.append(Leg(*start, end_odometer_km, end_fuel_level, booking.full_tank_price))
    return legs


def _frozen_discount(booking: Booking) -> Discount:
    """Rregulli i zbritjes që vlente kur u bë rezervimi (jo ai aktual i konfigurimit)."""
    return Discount(rate=booking.discount_rate, min_days=booking.discount_min_days)


# Ora e pajisjes së stafit mund të jetë pak përpara asaj të serverit.
CLOCK_TOLERANCE = timedelta(minutes=5)


def _check_not_future(at: datetime, now: datetime, what: str) -> None:
    """Dorëzimi, kthimi dhe ndërrimi regjistrojnë diçka që ka ndodhur.

    Një kthim "nesër" e mbyll rezervimin sot dhe e liron makinën, ndërkohë që është
    ende te klienti; një dorëzim "nesër" e zë makinën nga një moment i gabuar.
    """
    if at > now + CLOCK_TOLERANCE:
        raise DomainError(f"Koha e {what} nuk mund të jetë në të ardhmen.")


def _check_handback(booking: Booking, at: datetime, odometer_km: int, what: str) -> None:
    """Makina që klienti ka tani kthehet: koha dhe km s'mund të shkojnë mbrapsht."""
    start_at, start_km, _ = _current_leg_start(booking)
    if at < start_at:
        raise DomainError(f"Koha e {what} nuk mund të jetë para kohës së dorëzimit të autoveturës.")
    if odometer_km < start_km:
        raise DomainError(
            f"Kilometrazhi në {what} ({odometer_km}) nuk mund të jetë më i vogël "
            f"se në dorëzim ({start_km})."
        )


class BookingAdminRepositoryProtocol(Protocol):
    async def get(self, booking_id: int) -> Booking | None: ...
    async def get_for_update(self, booking_id: int) -> Booking | None: ...
    async def list(self, filters: BookingFilters) -> tuple[Sequence[Booking], int]: ...
    async def save(self, booking: Booking) -> Booking: ...
    async def is_car_available(
        self, car_id: int, start: datetime, end: datetime, *, exclude_id: int | None = None
    ) -> bool: ...
    async def expire_pending(self, created_before: datetime, now: datetime, reason: str) -> int: ...
    async def claim(
        self, booking_id: int, staff_id: int, now: datetime
    ) -> tuple[bool, Booking]: ...


@dataclass(frozen=True)
class Actor:
    """Kush po vepron. API-ja dhe sistemi (staff_id=None) s'kufizohen."""

    name: str
    staff_id: int | None = None
    is_superuser: bool = False

    @property
    def unrestricted(self) -> bool:
        return self.staff_id is None or self.is_superuser


API_ACTOR = Actor("API")
# Rezervimet që mund të merren në menaxhim (të mbyllurat s'kanë më çfarë të menaxhohet).
CLAIMABLE = frozenset({S.PENDING, S.CONFIRMED, S.ACTIVE})


class BookingAdminService:
    def __init__(
        self,
        repo: BookingAdminRepositoryProtocol,
        fleet: FleetService,
        *,
        actor: Actor = API_ACTOR,
    ) -> None:
        self.repo = repo
        self.fleet = fleet
        self.actor = actor

    async def list(self, filters: BookingFilters) -> tuple[Sequence[Booking], int]:
        return await self.repo.list(filters)

    async def get(self, booking_id: int) -> Booking:
        booking = await self.repo.get(booking_id)
        if booking is None:
            raise NotFoundError("Rezervimi nuk u gjet.")
        return booking

    async def _get_locked(self, booking_id: int) -> Booking:
        """Për çdo veprim që e ndryshon rezervimin: rreshti bllokohet deri në commit."""
        booking = await self.repo.get_for_update(booking_id)
        if booking is None:
            raise NotFoundError("Rezervimi nuk u gjet.")
        return booking

    async def confirm(self, booking_id: int) -> Booking:
        booking = await self._get_for("confirm", booking_id)
        booking.status = S.CONFIRMED
        self._record(booking, "confirmed")
        self._notify_customer(booking, EmailKind.BOOKING_CONFIRMED)
        return await self.repo.save(booking)

    async def cancel(self, booking_id: int, reason: str, *, now: datetime) -> Booking:
        booking = await self._get_for("cancel", booking_id)
        booking.status = S.CANCELLED
        booking.cancelled_at = now
        booking.cancellation_reason = reason
        self._record(booking, "cancelled", reason)
        self._notify_customer(booking, EmailKind.BOOKING_CANCELLED)
        return await self.repo.save(booking)

    async def pick_up(self, booking_id: int, data: HandoverIn, *, now: datetime) -> Booking:
        booking = await self._get_for("pick_up", booking_id)
        picked_up_at = data.at or now
        _check_not_future(picked_up_at, now, "dorëzimit")
        car_since = booking.car_period.lower if booking.car_period else None
        if car_since is not None and picked_up_at < car_since:
            # Klienti e merr makinën para orës së rezervuar: makina zihet që nga dorëzimi,
            # përndryshe dikush tjetër mund ta rezervonte në atë hapësirë.
            if not await self.repo.is_car_available(
                booking.car_id, picked_up_at, car_since, exclude_id=booking.id
            ):
                raise ConflictError(
                    "Autovetura është e rezervuar nga dikush tjetër para orës së marrjes; "
                    "s'mund të dorëzohet kaq herët."
                )
            booking.car_period = Range(picked_up_at, booking.car_period.upper, bounds="[)")
        booking.status = S.ACTIVE
        booking.picked_up_at = picked_up_at
        booking.pickup_odometer_km = data.odometer_km
        booking.pickup_fuel_level = data.fuel_level
        await self.fleet.record_odometer(booking.car_id, data.odometer_km)
        self._record(booking, "picked_up", f"{data.odometer_km} km, karburanti {data.fuel_level}%")
        return await self.repo.save(booking)

    async def return_car(self, booking_id: int, data: ReturnIn, *, now: datetime) -> Booking:
        booking = await self._get_for("return_car", booking_id)
        returned_at = data.at or now
        _check_not_future(returned_at, now, "kthimit")
        _check_handback(booking, returned_at, data.odometer_km, "kthimit")

        # Km dhe karburanti llogariten për çdo makinë (nëse u ndërrua gjatë qerasë).
        legs = _legs(booking, data.odometer_km, data.fuel_level)
        driven_km = sum(leg.end_odometer_km - leg.start_odometer_km for leg in legs)
        fuel = sum(
            (
                fuel_charge(leg.start_fuel_level, leg.end_fuel_level, leg.full_tank_price)
                for leg in legs
            ),
            Decimal(0),
        )
        late = late_return_fee(booking.return_at, returned_at, booking.daily_price)

        booking.status = S.COMPLETED
        booking.returned_at = returned_at
        booking.return_odometer_km = data.odometer_km
        booking.return_fuel_level = data.fuel_level
        booking.extra_km_charge = extra_km_charge(
            driven_km, booking.daily_km_limit, booking.rental_days, booking.extra_km_price
        )
        booking.late_days = late.days
        booking.late_fee = Decimal(0) if data.waive_late_fee else late.fee
        booking.fuel_charge = Decimal(0) if data.waive_fuel_charge else fuel
        await self.fleet.record_odometer(booking.car_id, data.odometer_km)
        self._record(
            booking,
            "returned",
            f"{data.odometer_km} km, karburanti {data.fuel_level}%. "
            f"Tarifa në kthim: {booking.extra_charges_total} {booking.currency}"
            + (" (vonesa e falur)" if data.waive_late_fee else "")
            + (" (karburanti i falur)" if data.waive_fuel_charge else ""),
        )
        return await self.repo.save(booking)

    async def swap_car(self, booking_id: int, data: SwapCarIn, *, now: datetime) -> Booking:
        """Ndërrim gjatë qerasë: kthehet makina aktuale dhe jepet një tjetër."""
        booking = await self._get_for("swap_car", booking_id)
        at = data.at or now
        _check_not_future(at, now, "ndërrimit")
        if data.car_id == booking.car_id:
            raise DomainError("Klienti e ka tashmë këtë autoveturë.")
        if at >= booking.return_at:
            raise DomainError("Ndërrimi duhet të ndodhë para orës së planifikuar të kthimit.")
        _check_handback(booking, at, data.returned_odometer_km, "ndërrimit")

        car = await self.fleet.get_car(data.car_id)  # vetëm makina aktive
        check_driver(car, booking.driver_birth_date, booking.driver_license_issued_on, at.date())
        if not await self.repo.is_car_available(
            car.id, at, booking.return_at, exclude_id=booking.id
        ):
            raise ConflictError("Autovetura e re nuk është e lirë deri në kthimin e planifikuar.")

        old_car = booking.car
        booking.swaps.append(
            BookingCarSwap(
                from_car_id=old_car.id,
                to_car_id=car.id,
                swapped_at=at,
                reason=data.reason,
                from_odometer_km=data.returned_odometer_km,
                from_fuel_level=data.returned_fuel_level,
                from_full_tank_price=booking.full_tank_price,
                to_odometer_km=data.odometer_km,
                to_fuel_level=data.fuel_level,
            )
        )
        # Makina e vjetër lirohet; e reja zihet vetëm nga ndërrimi deri në kthim.
        booking.car_id = car.id
        booking.car = car
        booking.car_period = Range(at, booking.return_at, bounds="[)")
        booking.full_tank_price = car.full_tank_price  # për karburantin në kthim
        await self.fleet.record_odometer(old_car.id, data.returned_odometer_km)
        await self.fleet.record_odometer(car.id, data.odometer_km)

        self._record(
            booking,
            "car_swapped",
            f"Autovetura u ndërrua gjatë qerasë ({data.reason}): "
            f"{old_car.brand} {old_car.model} ({old_car.plate}) -> "
            f"{car.brand} {car.model} ({car.plate}). Çmimi nuk ndryshoi.",
        )
        return await self.repo.save(booking)

    async def expire_pending(self, max_age: timedelta, *, now: datetime) -> int:
        """Anulon rezervimet pending më të vjetra se `max_age`. Kthen sa u anuluan."""
        hours = int(max_age.total_seconds() // 3600)
        reason = f"Anuluar automatikisht: nuk u konfirmua brenda {hours} orësh."
        return await self.repo.expire_pending(now - max_age, now, reason)

    async def reschedule(self, booking_id: int, data: RescheduleIn, *, now: datetime) -> Booking:
        """Ndryshon datat dhe rillogarit çmimin me çmimet e ngrira të rezervimit."""
        booking = await self._get_for("reschedule", booking_id)
        old_pickup, old_return, old_total = (
            booking.pickup_at,
            booking.return_at,
            booking.total_price,
        )

        if booking.status is S.ACTIVE:
            # Makina është te klienti: marrja ka ndodhur, ndryshohet vetëm kthimi.
            if data.pickup_at != old_pickup:
                raise DomainError(
                    "Autovetura është marrë: mund të ndryshohet vetëm data e kthimit."
                )
            if data.return_at <= now:
                raise DomainError("Data e re e kthimit duhet të jetë në të ardhmen.")
        elif data.pickup_at < now:
            raise DomainError("Koha e marrjes nuk mund të jetë në të kaluarën.")

        # Makina zihet nga marrja e planifikuar; por pas një ndërrimi gjatë qerasë ose një
        # dorëzimi para kohe, nga ai moment (ruhet te car_period).
        if booking.swaps or booking.status is S.ACTIVE:
            car_since = booking.car_period.lower
        else:
            car_since = data.pickup_at
        assert car_since is not None  # noqa: S101
        available = await self.repo.is_car_available(
            booking.car_id, car_since, data.return_at, exclude_id=booking.id
        )
        if not available:
            raise ConflictError("Autovetura nuk është e lirë në datat e reja.")

        price = calculate_price(
            booking.daily_price,
            data.pickup_at,
            data.return_at,
            discount=_frozen_discount(booking),
            location_fees=booking.location_fees,  # pikat nuk ndryshojnë
            extras_total=self._reprice_extras(booking, data),
        )
        booking.period = Range(data.pickup_at, data.return_at, bounds="[)")
        # Pas një ndërrimi gjatë qerasë, makina aktuale zihet nga ndërrimi, jo nga marrja.
        booking.car_period = Range(car_since, data.return_at, bounds="[)")
        booking.rental_days = price.days
        booking.base_price = price.base_price
        booking.discount = price.discount
        booking.extras_total = price.extras_total
        booking.total_price = price.total

        self._record(
            booking,
            "rescheduled",
            "Datat u ndryshuan: "
            f"{old_pickup:%Y-%m-%d %H:%M} deri {old_return:%Y-%m-%d %H:%M} -> "
            f"{data.pickup_at:%Y-%m-%d %H:%M} deri {data.return_at:%Y-%m-%d %H:%M}. "
            f"Totali: {old_total} -> {price.total} {booking.currency}.",
        )
        return await self.repo.save(booking)

    async def change_car(self, booking_id: int, data: ChangeCarIn, *, now: datetime) -> Booking:
        booking = await self._get_for("change_car", booking_id)
        if data.car_id == booking.car_id:
            raise DomainError("Rezervimi e ka tashmë këtë autoveturë.")
        car = await self.fleet.get_car(data.car_id)  # vetëm makina aktive
        check_driver(
            car,
            booking.driver_birth_date,
            booking.driver_license_issued_on,
            booking.pickup_at.date(),
        )
        available = await self.repo.is_car_available(
            car.id, booking.pickup_at, booking.return_at, exclude_id=booking.id
        )
        if not available:
            raise ConflictError("Autovetura e re nuk është e lirë në datat e rezervimit.")

        old_car, old_total = booking.car, booking.total_price
        # Të dyja: car_id përditësohet nga lidhja vetëm në flush.
        booking.car_id = car.id
        booking.car = car
        booking.full_tank_price = car.full_tank_price  # varet nga rezervuari i makinës
        if not data.keep_price:
            booking.daily_price = car.daily_price
            booking.deposit = car.effective_deposit
            booking.daily_km_limit = car.daily_km_limit
            booking.extra_km_price = car.extra_km_price
            price = calculate_price(
                car.daily_price,
                booking.pickup_at,
                booking.return_at,
                discount=_frozen_discount(booking),
                location_fees=booking.location_fees,
                extras_total=booking.extras_total,
            )
            booking.base_price = price.base_price
            booking.discount = price.discount
            booking.total_price = price.total

        terms = "çmimi u ruajt" if data.keep_price else "çmimi u rillogarit"
        self._record(
            booking,
            "car_changed",
            f"Autovetura u ndërrua: {old_car.brand} {old_car.model} ({old_car.plate}) -> "
            f"{car.brand} {car.model} ({car.plate}), {terms}. "
            f"Totali: {old_total} -> {booking.total_price} {booking.currency}.",
        )
        return await self.repo.save(booking)

    @staticmethod
    def _notify_customer(booking: Booking, kind: EmailKind) -> None:
        customer = booking.customer
        if customer is not None:  # në teste pa databazë mund të mungojë
            queue_email(booking, kind, customer.email, booking.language)

    def _record(self, booking: Booking, action: str, details: str | None = None) -> None:
        """Shton një rresht në historinë e rezervimit (kush, çfarë, kur)."""
        booking.events.append(
            BookingEvent(
                action=action,
                actor=self.actor.name,
                details=details,
                # Vendoset këtu (jo vetëm nga databaza) që të lexohet menjëherë pas ruajtjes.
                created_at=datetime.now(UTC),
            )
        )

    @staticmethod
    def _reprice_extras(booking: Booking, data: RescheduleIn) -> Decimal:
        days = rental_days(data.pickup_at, data.return_at)
        for item in booking.extras:
            item.total = extra_total(
                item.pricing, item.unit_price, item.quantity, days, item.max_total
            )
        return sum((item.total for item in booking.extras), Decimal(0))

    async def update_notes(self, booking_id: int, internal_notes: str | None) -> Booking:
        booking = await self._get_locked(booking_id)
        self._check_manager(booking)
        booking.internal_notes = internal_notes
        self._record(booking, "notes_updated")
        return await self.repo.save(booking)

    # ------------------------------------------------ Përgjegjësi i rezervimit

    def can_manage(self, booking: Booking) -> bool:
        return self.actor.unrestricted or booking.assigned_staff_id == self.actor.staff_id

    def _check_manager(self, booking: Booking) -> None:
        if self.can_manage(booking):
            return
        if booking.assigned_staff_id is None:
            raise ForbiddenError("Merreni fillimisht rezervimin në menaxhim.")
        owner = booking.assigned_staff.full_name if booking.assigned_staff else "një kolegu"
        raise ForbiddenError(f"Ky rezervim menaxhohet nga {owner}.")

    async def claim(self, booking_id: int, *, now: datetime) -> Booking:
        """Punonjësi e merr në menaxhim. Vetëm njëri ia del, edhe kur klikojnë njëkohësisht."""
        if self.actor.staff_id is None:
            raise DomainError("Vetëm një punonjës mund ta marrë rezervimin në menaxhim.")
        booking = await self.get(booking_id)
        if booking.status not in CLAIMABLE:
            raise ConflictError("Rezervimi është mbyllur; s'ka çfarë të menaxhohet.")
        claimed, booking = await self.repo.claim(booking_id, self.actor.staff_id, now)
        if not claimed:
            if booking.assigned_staff_id == self.actor.staff_id:
                return booking  # e kishte tashmë
            owner = booking.assigned_staff.full_name if booking.assigned_staff else "një kolegu"
            raise ConflictError(f"Rezervimi u mor ndërkohë nga {owner}.")
        self._record(booking, "claimed")
        return await self.repo.save(booking)

    async def release(self, booking_id: int) -> Booking:
        """Përgjegjësi e liron (ose superuseri), që ta marrë dikush tjetër."""
        booking = await self._get_locked(booking_id)
        if booking.assigned_staff_id is None:
            return booking
        self._check_manager(booking)
        previous = booking.assigned_staff.full_name if booking.assigned_staff else None
        booking.assigned_staff_id, booking.assigned_staff, booking.assigned_at = None, None, None
        self._record(booking, "released", previous)
        return await self.repo.save(booking)

    async def assign(self, booking_id: int, staff: Staff, *, now: datetime) -> Booking:
        """Vetëm superuseri: ia cakton rezervimin një punonjësi (edhe nëse e ka dikush tjetër)."""
        if not self.actor.unrestricted:
            raise ForbiddenError("Vetëm superuseri mund t'ia caktojë rezervimin dikujt tjetër.")
        if not staff.is_active:
            raise DomainError("Llogaria e këtij punonjësi është e çaktivizuar.")
        booking = await self._get_locked(booking_id)
        if booking.status not in CLAIMABLE:
            raise ConflictError("Rezervimi është mbyllur; s'ka çfarë të menaxhohet.")
        booking.assigned_staff_id, booking.assigned_staff, booking.assigned_at = (
            staff.id,
            staff,
            now,
        )
        self._record(booking, "assigned", staff.full_name)
        return await self.repo.save(booking)

    async def _get_for(self, action: str, booking_id: int) -> Booking:
        booking = await self._get_locked(booking_id)
        self._check_manager(booking)
        if booking.status not in ALLOWED_FROM[action]:
            raise ConflictError(
                f"Veprimi nuk lejohet për një rezervim me status '{booking.status}'."
            )
        return booking
