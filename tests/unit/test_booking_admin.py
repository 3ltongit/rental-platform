"""Administrimi i rezervimeve - me repository të rremë."""

from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy.dialects.postgresql import Range

from rental.core.exceptions import ConflictError, DomainError, ForbiddenError, NotFoundError
from rental.modules.bookings.admin import Actor, BookingAdminService
from rental.modules.bookings.models import Booking, BookingExtra, BookingStatus, ExtraPricing
from rental.modules.bookings.pricing import extra_km_charge
from rental.modules.bookings.schemas import (
    BookingFilters,
    ChangeCarIn,
    HandoverIn,
    RescheduleIn,
    ReturnIn,
    SwapCarIn,
)
from rental.modules.fleet.models import Car, CarCategory, Fuel, Transmission
from rental.modules.fleet.service import FleetService
from rental.modules.staff.models import Staff
from tests.unit.fakes import FakeCarRepository

NOW = datetime(2027, 6, 2, 10, 0, tzinfo=UTC)
S = BookingStatus


class FakeBookingAdminRepository:
    def __init__(self) -> None:
        self.bookings: dict[int, Booking] = {}
        # Periudhat e zëna nga rezervime të tjera të së njëjtës makinë.
        self.taken: list[tuple[datetime, datetime]] = []
        self.checked_exclude_id: int | None = None
        self.locked: list[int] = []  # get_for_update u thirr për këto

    async def is_car_available(
        self, car_id: int, start: datetime, end: datetime, *, exclude_id: int | None = None
    ) -> bool:
        self.checked_exclude_id = exclude_id
        return all(end <= s or start >= e for s, e in self.taken)

    async def get(self, booking_id: int) -> Booking | None:
        return self.bookings.get(booking_id)

    async def get_for_update(self, booking_id: int) -> Booking | None:
        self.locked.append(booking_id)
        return self.bookings.get(booking_id)

    async def list(self, filters: BookingFilters) -> tuple[Sequence[Booking], int]:
        items = [
            b for b in self.bookings.values() if not filters.status or b.status in filters.status
        ]
        return items[filters.offset : filters.offset + filters.limit], len(items)

    async def save(self, booking: Booking) -> Booking:
        self.bookings[booking.id] = booking
        return booking


def _setup(
    status: BookingStatus = S.PENDING,
    *,
    km_limit: int | None = None,
    full_tank_price: Decimal | None = None,
) -> tuple[BookingAdminService, Booking, Car]:
    cars = FakeCarRepository()
    car = Car(
        id=1,
        plate="AA123BB",
        brand="Toyota",
        model="Yaris",
        year=2023,
        transmission=Transmission.MANUAL,
        fuel=Fuel.DIESEL,
        daily_price=Decimal("40"),
        odometer_km=50_000,
        is_active=True,
    )
    cars.cars[1] = car
    booking = Booking(
        id=1,
        reference="ABCD1234",
        car_id=1,
        customer_id=1,
        period=Range(NOW, NOW + timedelta(days=3), bounds="[)"),
        car_period=Range(NOW, NOW + timedelta(days=3), bounds="[)"),
        status=status,
        contact_name="Arta",
        contact_phone="+355691234567",
        language="sq",
        rental_days=3,
        daily_price=Decimal("40"),
        discount_rate=Decimal("0.10"),
        discount_min_days=7,
        full_tank_price=full_tank_price,
        daily_km_limit=km_limit,
        extra_km_price=Decimal("0.20") if km_limit else None,
        driver_name="Arta",
        driver_birth_date=date(1995, 1, 1),
    )
    booking.base_price = Decimal("120.00")
    booking.discount = Decimal("0.00")
    booking.location_fees = Decimal("0.00")
    booking.extras_total = Decimal("0.00")
    booking.total_price = Decimal("120.00")
    booking.currency = "EUR"
    booking.extras = []
    repo = FakeBookingAdminRepository()
    repo.bookings[1] = booking
    return BookingAdminService(repo, FleetService(cars)), booking, car


def _handover(km: int, fuel: int = 100, at: datetime | None = None) -> HandoverIn:
    return HandoverIn(odometer_km=km, fuel_level=fuel, at=at)


def _return(km: int, fuel: int = 100, at: datetime | None = None, **waive: bool) -> ReturnIn:
    return ReturnIn(odometer_km=km, fuel_level=fuel, at=at, **waive)


# ---------------------------------------------------------------- Rrjedha e plotë


async def test_full_lifecycle() -> None:
    service, booking, car = _setup()
    await service.confirm(1)
    assert booking.status is S.CONFIRMED

    await service.pick_up(1, _handover(50_100, 100), now=NOW)
    assert (booking.status, booking.picked_up_at, booking.pickup_odometer_km) == (
        S.ACTIVE,
        NOW,
        50_100,
    )
    assert car.odometer_km == 50_100

    back = NOW + timedelta(days=3)
    await service.return_car(1, _return(50_400, 75), now=back)
    assert (booking.status, booking.returned_at, booking.return_fuel_level) == (
        S.COMPLETED,
        back,
        75,
    )
    assert booking.extra_km_charge == Decimal("0.00")  # pa kufi km
    assert car.odometer_km == 50_400


async def test_walk_in_can_be_picked_up_without_confirmation() -> None:
    service, booking, _ = _setup(S.PENDING)
    await service.pick_up(1, _handover(50_000), now=NOW)
    assert booking.status is S.ACTIVE


async def test_cancel_records_time_and_reason() -> None:
    service, booking, _ = _setup(S.CONFIRMED)
    await service.cancel(1, "Klienti anuloi me telefon", now=NOW)
    assert (booking.status, booking.cancelled_at, booking.cancellation_reason) == (
        S.CANCELLED,
        NOW,
        "Klienti anuloi me telefon",
    )


# ---------------------------------------------------------------- Kalimet e ndaluara


@pytest.mark.parametrize(
    ("status", "action"),
    [
        (S.CONFIRMED, "confirm"),
        (S.CANCELLED, "confirm"),
        (S.ACTIVE, "cancel"),  # makina është te klienti: duhet kthyer, jo anuluar
        (S.COMPLETED, "cancel"),
        (S.CANCELLED, "pick_up"),
        (S.ACTIVE, "pick_up"),
        (S.CONFIRMED, "return_car"),
        (S.COMPLETED, "return_car"),
    ],
)
async def test_invalid_transitions_are_rejected(status: BookingStatus, action: str) -> None:
    service, booking, _ = _setup(status)
    calls = {
        "confirm": lambda: service.confirm(1),
        "cancel": lambda: service.cancel(1, "arsye", now=NOW),
        "pick_up": lambda: service.pick_up(1, _handover(50_000), now=NOW),
        "return_car": lambda: service.return_car(1, _return(60_000), now=NOW),
    }
    with pytest.raises(ConflictError):
        await calls[action]()
    assert booking.status is status  # asgjë nuk ndryshoi


async def test_missing_booking_raises_not_found() -> None:
    service, _, _ = _setup()
    with pytest.raises(NotFoundError):
        await service.confirm(99)


# ---------------------------------------------------------------- Bllokimi i rreshtit


@pytest.mark.parametrize(
    "action",
    ["confirm", "cancel", "pick_up", "notes", "release", "assign"],
)
async def test_every_change_loads_the_booking_locked(action: str) -> None:
    """Pa FOR UPDATE, konfirmo + anulo njëkohësisht kalonin të dyja (statusi i rastësishëm)."""
    service, _, _ = _setup()
    staff = Staff(id=7, full_name="Besi", is_active=True)
    calls = {
        "confirm": lambda: service.confirm(1),
        "cancel": lambda: service.cancel(1, "Klienti anuloi", now=NOW),
        "pick_up": lambda: service.pick_up(1, _handover(50_000), now=NOW),
        "notes": lambda: service.update_notes(1, "shënim"),
        "release": lambda: service.release(1),
        "assign": lambda: service.assign(1, staff, now=NOW),
    }
    await calls[action]()
    assert service.repo.locked == [1]  # type: ignore[attr-defined]


# ---------------------------------------------------------------- Dorëzimi para kohe


async def test_early_pickup_occupies_the_car_from_handover() -> None:
    """Përndryshe makina, që është te klienti, mund t'i rezervohej dikujt tjetër."""
    service, booking, _ = _setup(S.CONFIRMED)
    early = NOW - timedelta(days=2)
    await service.pick_up(1, _handover(50_000, at=early), now=early)
    assert booking.car_period.lower == early
    assert booking.car_period.upper == NOW + timedelta(days=3)
    assert booking.period.lower == NOW  # çmimi dhe datat e rezervimit s'ndryshojnë
    assert service.repo.checked_exclude_id == 1  # type: ignore[attr-defined]


async def test_early_pickup_is_rejected_when_someone_else_has_the_car() -> None:
    service, booking, _ = _setup(S.CONFIRMED)
    service.repo.taken.append((NOW - timedelta(days=1), NOW))  # type: ignore[attr-defined]
    early = NOW - timedelta(days=2)
    with pytest.raises(ConflictError, match="herët"):
        await service.pick_up(1, _handover(50_000, at=early), now=early)
    assert (booking.status, booking.car_period.lower) == (S.CONFIRMED, NOW)


async def test_handover_times_cannot_be_in_the_future() -> None:
    """Një kthim "nesër" e mbyllte rezervimin sot dhe e lironte makinën që s'është kthyer."""
    service, booking, _ = _setup(S.CONFIRMED)
    later = NOW + timedelta(hours=1)
    with pytest.raises(DomainError, match="dorëzimit nuk mund të jetë në të ardhmen"):
        await service.pick_up(1, _handover(50_000, at=later), now=NOW)
    await service.pick_up(1, _handover(50_000, at=NOW + timedelta(minutes=4)), now=NOW)  # ora
    with pytest.raises(DomainError, match="kthimit nuk mund të jetë në të ardhmen"):
        await service.return_car(1, _return(50_100, at=NOW + timedelta(days=1)), now=NOW)
    assert booking.status is S.ACTIVE


async def test_extending_after_early_pickup_keeps_the_car_occupied_from_handover() -> None:
    service, booking, _ = _setup(S.CONFIRMED)
    early = NOW - timedelta(days=1)
    await service.pick_up(1, _handover(50_000, at=early), now=early)
    await service.reschedule(1, _reschedule(NOW, 5), now=NOW)
    assert (booking.car_period.lower, booking.car_period.upper) == (early, NOW + timedelta(days=5))


# ---------------------------------------------------------------- Kthimi


async def test_return_odometer_cannot_go_backwards() -> None:
    service, booking, _ = _setup(S.CONFIRMED)
    await service.pick_up(1, _handover(50_100), now=NOW)
    with pytest.raises(DomainError, match="Kilometrazhi"):
        await service.return_car(1, _return(50_000), now=NOW + timedelta(days=3))
    assert booking.status is S.ACTIVE


async def test_return_cannot_be_before_pickup() -> None:
    service, _, _ = _setup(S.CONFIRMED)
    await service.pick_up(1, _handover(50_100), now=NOW)
    with pytest.raises(DomainError):
        await service.return_car(1, _return(50_200, at=NOW - timedelta(hours=1)), now=NOW)


async def test_extra_km_are_charged_on_return() -> None:
    service, booking, _ = _setup(S.CONFIRMED, km_limit=200)  # 3 ditë x 200 = 600 km
    await service.pick_up(1, _handover(50_000), now=NOW)
    await service.return_car(1, _return(50_750), now=NOW + timedelta(days=3))
    assert booking.extra_km_charge == Decimal("30.00")  # 150 km x 0.20 €


async def test_odometer_on_car_never_decreases() -> None:
    service, _, car = _setup(S.CONFIRMED)
    await service.pick_up(1, _handover(49_000), now=NOW)  # gabim shtypi i stafit
    assert car.odometer_km == 50_000


@pytest.mark.parametrize(
    ("driven", "limit", "price", "expected"),
    [
        (500, None, None, "0.00"),
        (500, 200, Decimal("0.25"), "0.00"),  # brenda kufirit (3 x 200 = 600)
        (700, 200, Decimal("0.25"), "25.00"),
    ],
)
def test_extra_km_charge(
    driven: int, limit: int | None, price: Decimal | None, expected: str
) -> None:
    assert extra_km_charge(driven, limit, 3, price) == Decimal(expected)


# ---------------------------------------------------------------- Të tjera


async def test_internal_notes_can_be_set_and_cleared() -> None:
    service, booking, _ = _setup()
    await service.update_notes(1, "Klient VIP")
    assert booking.internal_notes == "Klient VIP"
    await service.update_notes(1, None)
    assert booking.internal_notes is None


async def test_list_filters_by_status() -> None:
    service, _, _ = _setup(S.CONFIRMED)
    items, total = await service.list(BookingFilters(status=[S.PENDING]))
    assert (list(items), total) == ([], 0)
    items, total = await service.list(BookingFilters(status=[S.CONFIRMED]))
    assert total == 1


def test_handover_fuel_level_is_a_percentage() -> None:
    with pytest.raises(ValueError, match="100"):
        HandoverIn(odometer_km=1, fuel_level=120)


# ---------------------------------------------------------------- Vonesa dhe karburanti

DUE = NOW + timedelta(days=3)  # ora e planifikuar e kthimit


async def _returned(
    *, at: datetime, pickup_fuel: int = 100, return_fuel: int = 100, **kwargs: object
) -> Booking:
    waive = {k: bool(v) for k, v in kwargs.items() if k.startswith("waive_")}
    setup = {k: v for k, v in kwargs.items() if not k.startswith("waive_")}
    service, booking, _ = _setup(S.CONFIRMED, **setup)  # type: ignore[arg-type]
    await service.pick_up(1, _handover(50_000, pickup_fuel), now=NOW)
    await service.return_car(1, _return(50_300, return_fuel, at, **waive), now=at)
    return booking


async def test_return_within_grace_period_is_not_late() -> None:
    booking = await _returned(at=DUE + timedelta(minutes=59))
    assert (booking.late_days, booking.late_fee) == (0, Decimal("0.00"))


async def test_late_return_is_charged_per_started_day() -> None:
    booking = await _returned(at=DUE + timedelta(hours=2))
    assert (booking.late_days, booking.late_fee) == (1, Decimal("40.00"))
    booking = await _returned(at=DUE + timedelta(days=1, hours=2))
    assert (booking.late_days, booking.late_fee) == (2, Decimal("80.00"))


async def test_early_return_is_not_charged() -> None:
    booking = await _returned(at=DUE - timedelta(days=1))
    assert booking.late_fee == Decimal("0.00")


async def test_missing_fuel_is_charged_by_percentage() -> None:
    booking = await _returned(
        at=DUE, pickup_fuel=100, return_fuel=75, full_tank_price=Decimal("80")
    )
    assert booking.fuel_charge == Decimal("20.00")  # 25% x 80 €


async def test_more_fuel_than_pickup_is_not_refunded() -> None:
    booking = await _returned(
        at=DUE, pickup_fuel=50, return_fuel=100, full_tank_price=Decimal("80")
    )
    assert booking.fuel_charge == Decimal("0.00")


async def test_no_full_tank_price_means_no_fuel_charge() -> None:
    booking = await _returned(at=DUE, pickup_fuel=100, return_fuel=10)
    assert booking.fuel_charge == Decimal("0.00")


async def test_staff_can_waive_fees_but_lateness_is_still_recorded() -> None:
    booking = await _returned(
        at=DUE + timedelta(hours=5),
        return_fuel=50,
        full_tank_price=Decimal("80"),
        waive_late_fee=True,
        waive_fuel_charge=True,
    )
    assert (booking.late_days, booking.late_fee, booking.fuel_charge) == (
        1,
        Decimal(0),
        Decimal(0),
    )


async def test_extra_charges_total_sums_all_fees() -> None:
    booking = await _returned(
        at=DUE + timedelta(hours=2),
        return_fuel=50,
        full_tank_price=Decimal("80"),
        km_limit=50,  # 3 x 50 = 150 km të lejuara, u bënë 300 -> 150 x 0.20 = 30 €
    )
    assert booking.extra_charges_total == Decimal("30.00") + Decimal("40.00") + Decimal("40.00")


# ---------------------------------------------------------------- Ndryshimi i datave

BEFORE = NOW - timedelta(days=1)  # "tani" për rezervimet që s'kanë nisur


def _reschedule(start: datetime, days: float) -> RescheduleIn:
    return RescheduleIn(pickup_at=start, return_at=start + timedelta(days=days))


async def test_reschedule_reprices_with_frozen_daily_price() -> None:
    service, booking, car = _setup(S.CONFIRMED)
    car.daily_price = Decimal("99")  # çmimi i makinës ndryshoi më vonë
    later = NOW + timedelta(days=10)
    await service.reschedule(1, _reschedule(later, 5), now=BEFORE)
    assert (booking.pickup_at, booking.rental_days, booking.total_price) == (
        later,
        5,
        Decimal("200.00"),  # 5 x 40 €, jo 5 x 99 €
    )


async def test_reschedule_applies_weekly_discount_and_keeps_location_fees() -> None:
    service, booking, _ = _setup(S.PENDING)
    booking.location_fees = Decimal("20.00")
    await service.reschedule(1, _reschedule(NOW, 7), now=BEFORE)
    # 7 x 40 = 280 - 10% = 252 + 20 pika
    assert (booking.discount, booking.total_price) == (Decimal("28.00"), Decimal("272.00"))


async def test_reschedule_reprices_per_day_extras_with_cap() -> None:
    service, booking, _ = _setup(S.CONFIRMED)
    seat = BookingExtra(
        extra_id=1,
        quantity=1,
        pricing=ExtraPricing.PER_DAY,
        unit_price=Decimal("5"),
        max_total=Decimal("25"),
        total=Decimal("15"),
    )
    booking.extras = [seat]
    await service.reschedule(1, _reschedule(NOW, 10), now=BEFORE)
    assert (seat.total, booking.extras_total) == (Decimal("25.00"), Decimal("25.00"))


async def test_reschedule_excludes_itself_from_availability() -> None:
    service, _, _ = _setup(S.CONFIRMED)
    await service.reschedule(1, _reschedule(NOW, 4), now=BEFORE)
    assert service.repo.checked_exclude_id == 1  # type: ignore[attr-defined]


async def test_reschedule_uses_the_discount_rule_frozen_on_the_booking() -> None:
    """Rregulli i ri i konfigurimit s'prek rezervimet ekzistuese."""
    service, booking, _ = _setup(S.CONFIRMED)
    booking.discount_rate, booking.discount_min_days = Decimal("0.20"), 5
    await service.reschedule(1, _reschedule(NOW, 5), now=BEFORE)
    assert (booking.base_price, booking.discount) == (Decimal("200.00"), Decimal("40.00"))


async def test_reschedule_into_taken_period_is_rejected() -> None:
    service, booking, _ = _setup(S.CONFIRMED)
    service.repo.taken.append((NOW + timedelta(days=4), NOW + timedelta(days=6)))  # type: ignore[attr-defined]
    with pytest.raises(ConflictError):
        await service.reschedule(1, _reschedule(NOW, 5), now=BEFORE)
    assert booking.total_price == Decimal("120.00")  # asgjë nuk ndryshoi


async def test_reschedule_into_the_past_is_rejected() -> None:
    service, _, _ = _setup(S.CONFIRMED)
    with pytest.raises(DomainError):
        await service.reschedule(1, _reschedule(NOW - timedelta(days=2), 3), now=NOW)


async def test_active_booking_can_extend_return_only() -> None:
    service, booking, _ = _setup(S.CONFIRMED)
    await service.pick_up(1, _handover(50_000), now=NOW)
    await service.reschedule(1, _reschedule(NOW, 5), now=NOW + timedelta(days=1))
    assert (booking.rental_days, booking.total_price) == (5, Decimal("200.00"))


async def test_active_booking_cannot_move_pickup() -> None:
    service, _, _ = _setup(S.CONFIRMED)
    await service.pick_up(1, _handover(50_000), now=NOW)
    with pytest.raises(DomainError, match="kthimit"):
        await service.reschedule(1, _reschedule(NOW + timedelta(hours=1), 3), now=NOW)


async def test_active_booking_cannot_end_in_the_past() -> None:
    service, _, _ = _setup(S.CONFIRMED)
    await service.pick_up(1, _handover(50_000), now=NOW)
    with pytest.raises(DomainError):
        await service.reschedule(1, _reschedule(NOW, 1), now=NOW + timedelta(days=2))


@pytest.mark.parametrize("status", [S.CANCELLED, S.COMPLETED])
async def test_closed_bookings_cannot_be_rescheduled(status: BookingStatus) -> None:
    service, _, _ = _setup(status)
    with pytest.raises(ConflictError):
        await service.reschedule(1, _reschedule(NOW, 3), now=BEFORE)


async def test_reschedule_is_recorded_in_history_not_notes() -> None:
    service, booking, _ = _setup(S.CONFIRMED)
    booking.internal_notes = "Klient VIP"
    await service.reschedule(1, _reschedule(NOW, 5), now=BEFORE)
    assert booking.internal_notes == "Klient VIP"  # shënimet e stafit s'preken
    [event] = booking.events
    assert (event.action, event.actor) == ("rescheduled", "API")
    assert event.details is not None and "120.00 -> 200.00 EUR" in event.details


def test_reschedule_requires_return_after_pickup() -> None:
    with pytest.raises(ValueError, match="kthimit"):
        _reschedule(NOW, 0)


# ---------------------------------------------------------------- Ndërrimi i makinës


def _second_car(**overrides: object) -> Car:
    category = CarCategory(deposit=Decimal("500"), min_driver_age=25, min_license_years=3)
    car = Car(
        id=2,
        category=category,
        plate="BB456CC",
        brand="VW",
        model="Tiguan",
        year=2024,
        transmission=Transmission.AUTOMATIC,
        fuel=Fuel.DIESEL,
        daily_price=Decimal("70"),
        daily_km_limit=250,
        extra_km_price=Decimal("0.30"),
        full_tank_price=Decimal("95"),
        is_active=True,
    )
    for key, value in overrides.items():
        setattr(car, key, value)
    return car


def _setup_swap(
    status: BookingStatus = S.CONFIRMED, **car_overrides: object
) -> tuple[BookingAdminService, Booking, Car]:
    service, booking, old_car = _setup(status, full_tank_price=Decimal("60"))
    booking.car = old_car
    booking.deposit = Decimal("200")
    booking.driver_birth_date = date(1990, 1, 1)
    booking.driver_license_issued_on = date(2010, 1, 1)
    new_car = _second_car(**car_overrides)
    service.fleet.repo.cars[2] = new_car  # type: ignore[attr-defined]
    return service, booking, new_car


async def test_change_car_reprices_with_new_car_terms() -> None:
    service, booking, new_car = _setup_swap()
    await service.change_car(1, ChangeCarIn(car_id=2), now=BEFORE)
    assert (booking.car_id, booking.car) == (2, new_car)
    assert (booking.daily_price, booking.total_price, booking.deposit) == (
        Decimal("70"),
        Decimal("210.00"),  # 3 x 70
        Decimal("500"),  # depozita e kategorisë së re
    )
    assert (booking.daily_km_limit, booking.full_tank_price) == (250, Decimal("95"))


async def test_change_car_can_keep_price_for_free_upgrade() -> None:
    service, booking, _ = _setup_swap()
    await service.change_car(1, ChangeCarIn(car_id=2, keep_price=True), now=BEFORE)
    assert booking.car_id == 2
    assert (booking.daily_price, booking.total_price, booking.deposit) == (
        Decimal("40"),
        Decimal("120.00"),
        Decimal("200"),
    )
    assert booking.daily_km_limit is None  # kushtet e km mbeten
    assert booking.full_tank_price == Decimal("95")  # rezervuari është i makinës së re


async def test_change_car_rejects_taken_car() -> None:
    service, booking, _ = _setup_swap()
    service.repo.taken.append((NOW, NOW + timedelta(days=1)))  # type: ignore[attr-defined]
    with pytest.raises(ConflictError):
        await service.change_car(1, ChangeCarIn(car_id=2), now=BEFORE)
    assert booking.car_id == 1


async def test_change_car_checks_driver_against_new_car_rules() -> None:
    service, booking, _ = _setup_swap()
    booking.driver_birth_date = date(2004, 1, 1)  # 23 vjeç; makina e re kërkon 25
    with pytest.raises(DomainError, match="25 vjeç"):
        await service.change_car(1, ChangeCarIn(car_id=2), now=BEFORE)


async def test_change_car_rejects_inactive_or_unknown_car() -> None:
    service, _, _ = _setup_swap(is_active=False)
    with pytest.raises(NotFoundError):
        await service.change_car(1, ChangeCarIn(car_id=2), now=BEFORE)
    with pytest.raises(NotFoundError):
        await service.change_car(1, ChangeCarIn(car_id=99), now=BEFORE)


async def test_change_to_same_car_is_rejected() -> None:
    service, _, _ = _setup_swap()
    with pytest.raises(DomainError):
        await service.change_car(1, ChangeCarIn(car_id=1), now=BEFORE)


@pytest.mark.parametrize("status", [S.ACTIVE, S.COMPLETED, S.CANCELLED])
async def test_change_car_only_before_pickup(status: BookingStatus) -> None:
    service, _, _ = _setup_swap(status)
    with pytest.raises(ConflictError):
        await service.change_car(1, ChangeCarIn(car_id=2), now=BEFORE)


async def test_change_car_is_recorded_in_history() -> None:
    service, booking, _ = _setup_swap()
    await service.change_car(1, ChangeCarIn(car_id=2), now=BEFORE)
    [event] = booking.events
    assert event.action == "car_changed"
    assert event.details is not None
    assert "Toyota Yaris (AA123BB) -> VW Tiguan (BB456CC)" in event.details
    assert "120.00 -> 210.00 EUR" in event.details


# ---------------------------------------------------------------- Ndërrimi gjatë qerasë

SWAP_AT = NOW + timedelta(days=1)


def _swap(**overrides: object) -> SwapCarIn:
    values: dict[str, object] = {
        "car_id": 2,
        "reason": "Defekt motori",
        "returned_odometer_km": 50_200,
        "returned_fuel_level": 50,
        "odometer_km": 30_000,
        "fuel_level": 100,
        "at": SWAP_AT,
    }
    return SwapCarIn.model_validate(values | overrides)


async def _active_with_swap_car(**car_overrides: object) -> tuple[BookingAdminService, Booking]:
    service, booking, _ = _setup_swap(S.CONFIRMED, **car_overrides)
    booking.car_period = booking.period
    await service.pick_up(1, _handover(50_000, 100), now=NOW)
    return service, booking


async def test_swap_moves_booking_to_new_car_from_swap_time() -> None:
    service, booking = await _active_with_swap_car()
    await service.swap_car(1, _swap(), now=SWAP_AT)
    assert (booking.car_id, booking.status) == (2, S.ACTIVE)
    # Makina e re zihet vetëm nga ndërrimi; periudha e klientit (çmimi) s'ndryshon.
    assert (booking.car_period.lower, booking.car_period.upper) == (SWAP_AT, DUE)
    assert (booking.period.lower, booking.total_price) == (NOW, Decimal("120.00"))
    [swap] = booking.swaps
    assert (swap.from_car_id, swap.to_car_id, swap.reason) == (1, 2, "Defekt motori")
    assert swap.from_full_tank_price == Decimal("60")  # makina e vjetër


async def test_swap_updates_both_odometers() -> None:
    service, _ = await _active_with_swap_car()
    await service.swap_car(1, _swap(), now=SWAP_AT)
    cars = service.fleet.repo.cars  # type: ignore[attr-defined]
    assert (cars[1].odometer_km, cars[2].odometer_km) == (50_200, 30_000)


async def test_return_after_swap_charges_each_car_separately() -> None:
    service, booking = await _active_with_swap_car()
    booking.daily_km_limit, booking.extra_km_price = 100, Decimal("0.20")  # 3 x 100 = 300 km
    await service.swap_car(1, _swap(), now=SWAP_AT)  # makina 1: 200 km, karburant 100 -> 50
    await service.return_car(1, _return(30_250, 80), now=DUE)  # makina 2: 250 km, 100 -> 80
    # 450 km - 300 = 150 km x 0.20
    assert booking.extra_km_charge == Decimal("30.00")
    # 50% x 60 € (e vjetra) + 20% x 95 € (e reja)
    assert booking.fuel_charge == Decimal("49.00")


async def test_return_after_swap_validates_against_new_car_odometer() -> None:
    service, _ = await _active_with_swap_car()
    await service.swap_car(1, _swap(), now=SWAP_AT)
    with pytest.raises(DomainError, match="30000"):
        await service.return_car(1, _return(29_999), now=DUE)


async def test_swap_requires_new_car_to_be_free_until_return() -> None:
    service, booking = await _active_with_swap_car()
    service.repo.taken.append((DUE - timedelta(hours=1), DUE + timedelta(days=1)))  # type: ignore[attr-defined]
    with pytest.raises(ConflictError):
        await service.swap_car(1, _swap(), now=SWAP_AT)
    assert (booking.car_id, booking.swaps) == (1, [])


async def test_swap_ignores_new_car_bookings_before_swap_time() -> None:
    service, _ = await _active_with_swap_car()
    # Makina e re ishte te një klient tjetër deri pak para ndërrimit.
    service.repo.taken.append((NOW - timedelta(days=5), SWAP_AT))  # type: ignore[attr-defined]
    await service.swap_car(1, _swap(), now=SWAP_AT)


async def test_swap_checks_driver_against_new_car() -> None:
    service, booking = await _active_with_swap_car()
    booking.driver_birth_date = date(2004, 1, 1)  # makina e re kërkon 25 vjeç
    with pytest.raises(DomainError, match="25 vjeç"):
        await service.swap_car(1, _swap(), now=SWAP_AT)


async def test_swap_odometer_cannot_go_backwards() -> None:
    service, _ = await _active_with_swap_car()
    with pytest.raises(DomainError, match="Kilometrazhi"):
        await service.swap_car(1, _swap(returned_odometer_km=49_000), now=SWAP_AT)


async def test_swap_must_happen_before_planned_return() -> None:
    service, _ = await _active_with_swap_car()
    with pytest.raises(DomainError, match="para orës"):
        await service.swap_car(1, _swap(at=DUE), now=DUE)


@pytest.mark.parametrize("status", [S.PENDING, S.CONFIRMED, S.COMPLETED])
async def test_swap_only_during_rental(status: BookingStatus) -> None:
    service, _, _ = _setup_swap(status)
    with pytest.raises(ConflictError):
        await service.swap_car(1, _swap(), now=SWAP_AT)


async def test_two_swaps_chain_correctly() -> None:
    service, booking = await _active_with_swap_car()
    await service.swap_car(1, _swap(), now=SWAP_AT)
    third = _second_car(id=3, plate="CC789DD", brand="Fiat", model="Panda", full_tank_price=None)
    service.fleet.repo.cars[3] = third  # type: ignore[attr-defined]
    later = SWAP_AT + timedelta(hours=12)
    await service.swap_car(
        1,
        _swap(
            car_id=3,
            returned_odometer_km=30_100,
            returned_fuel_level=90,
            odometer_km=10_000,
            fuel_level=100,
            at=later,
        ),
        now=later,
    )
    assert [s.to_car_id for s in booking.swaps] == [2, 3]
    await service.return_car(1, _return(10_050, 100), now=DUE)
    # 50% x 60 (makina 1) + 10% x 95 (makina 2) + 0 (makina 3 pa çmim rimbushjeje)
    assert booking.fuel_charge == Decimal("39.50")


async def test_reschedule_after_swap_keeps_new_car_period_start() -> None:
    service, booking = await _active_with_swap_car()
    await service.swap_car(1, _swap(), now=SWAP_AT)
    await service.reschedule(1, _reschedule(NOW, 5), now=SWAP_AT)
    assert (booking.car_period.lower, booking.car_period.upper) == (
        SWAP_AT,
        NOW + timedelta(days=5),
    )


async def test_every_admin_action_is_recorded_with_actor() -> None:
    service, booking, _ = _setup(S.PENDING)
    service.actor = Actor("Besa (stafi)")
    await service.confirm(1)
    await service.pick_up(1, _handover(50_000), now=NOW)
    await service.return_car(1, _return(50_100, 100), now=DUE)
    await service.update_notes(1, "OK")
    assert [(e.action, e.actor) for e in booking.events] == [
        ("confirmed", "Besa (stafi)"),
        ("picked_up", "Besa (stafi)"),
        ("returned", "Besa (stafi)"),
        ("notes_updated", "Besa (stafi)"),
    ]
    assert all(e.created_at is not None for e in booking.events)


# ---------------------------------------------------------------- Përgjegjësi i rezervimit

BESA = Actor("Besa", staff_id=10)
DRITA = Actor("Drita", staff_id=20)
BOSS = Actor("Pronari", staff_id=1, is_superuser=True)


def _assign_fake_claim(service: BookingAdminService) -> None:
    """Imiton UPDATE-in atomik të repository-t: merret vetëm nëse s'ka përgjegjës."""

    async def claim(booking_id: int, staff_id: int, now: datetime) -> tuple[bool, Booking]:
        booking = service.repo.bookings[booking_id]  # type: ignore[attr-defined]
        if booking.assigned_staff_id is not None:
            return False, booking
        booking.assigned_staff_id, booking.assigned_at = staff_id, now
        return True, booking

    service.repo.claim = claim  # type: ignore[attr-defined]


def _as(actor: Actor, status: BookingStatus = S.PENDING) -> tuple[BookingAdminService, Booking]:
    service, booking, _ = _setup(status)
    service.actor = actor
    _assign_fake_claim(service)
    return service, booking


async def test_staff_must_claim_before_acting() -> None:
    service, booking = _as(BESA)
    with pytest.raises(ForbiddenError, match="Merreni fillimisht"):
        await service.confirm(1)
    await service.claim(1, now=NOW)
    await service.confirm(1)
    assert (booking.status, booking.assigned_staff_id) == (S.CONFIRMED, 10)
    assert [e.action for e in booking.events] == ["claimed", "confirmed"]


async def test_colleague_cannot_act_or_claim_taken_booking() -> None:
    service, booking = _as(BESA)
    await service.claim(1, now=NOW)
    service.actor = DRITA
    with pytest.raises(ForbiddenError, match="menaxhohet nga"):
        await service.confirm(1)
    with pytest.raises(ForbiddenError):
        await service.update_notes(1, "x")
    with pytest.raises(ForbiddenError):
        await service.release(1)
    with pytest.raises(ConflictError, match="u mor ndërkohë"):
        await service.claim(1, now=NOW)
    assert booking.assigned_staff_id == 10


async def test_owner_can_release_and_then_anyone_can_claim() -> None:
    service, booking = _as(BESA)
    await service.claim(1, now=NOW)
    await service.release(1)
    assert booking.assigned_staff_id is None
    service.actor = DRITA
    await service.claim(1, now=NOW)
    assert booking.assigned_staff_id == 20


async def test_superuser_acts_on_anything_and_reassigns() -> None:
    service, booking = _as(BESA)
    await service.claim(1, now=NOW)
    service.actor = BOSS
    await service.confirm(1)  # pa e marrë
    drita = Staff(id=20, full_name="Drita", is_active=True)
    await service.assign(1, drita, now=NOW)
    assert booking.assigned_staff_id == 20
    assert booking.events[-1].action == "assigned"


async def test_only_superuser_can_assign() -> None:
    service, _ = _as(BESA)
    with pytest.raises(ForbiddenError):
        await service.assign(1, Staff(id=20, full_name="Drita", is_active=True), now=NOW)


@pytest.mark.parametrize("status", [S.COMPLETED, S.CANCELLED])
async def test_closed_bookings_cannot_be_claimed(status: BookingStatus) -> None:
    service, _ = _as(BESA, status)
    with pytest.raises(ConflictError):
        await service.claim(1, now=NOW)
