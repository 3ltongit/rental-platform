"""Shërbimi i rezervimeve me repository të rreme - pa databazë."""

from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest

from rental.core.exceptions import ConflictError, DomainError, NotFoundError, TooManyRequestsError
from rental.modules.bookings.models import Booking, BookingSource, Extra, ExtraPricing
from rental.modules.bookings.pricing import Discount
from rental.modules.bookings.repository import DuplicateReferenceError
from rental.modules.bookings.schemas import BookingCreate, BookingRead
from rental.modules.bookings.service import BookingService, location_fees
from rental.modules.customers.service import CustomerService
from rental.modules.fleet.models import Car, CarCategory, Fuel, Location, Transmission
from rental.modules.fleet.service import FleetService
from tests.unit.fakes import FakeCarRepository, FakeCustomerRepository

NOW = datetime(2027, 6, 1, 8, 0, tzinfo=UTC)
PICKUP = datetime(2027, 6, 2, 10, 0, tzinfo=UTC)
WEB = BookingSource.WEB


class FakeBookingRepository:
    def __init__(
        self, *, available: bool = True, taken_references: int = 0, open_pending: int = 0
    ) -> None:
        self.available = available
        self.open_pending = open_pending  # rezervime publike në pritje me të njëjtin kontakt
        self.taken_references = taken_references  # sa herë referenca "ekziston"
        self.added: list[Booking] = []
        self.tried_references: list[str] = []
        self.extras: dict[int, Extra] = {
            1: Extra(
                id=1,
                code="child_seat",
                name={"sq": "Karrige fëmije"},
                pricing=ExtraPricing.PER_DAY,
                price=Decimal("5"),
                max_total=None,
                max_quantity=2,
                is_active=True,
            )
        }

    async def is_car_available(self, car_id: int, start: datetime, end: datetime) -> bool:
        return self.available

    async def count_open_pending(self, email: str, phone: str) -> int:
        return self.open_pending

    async def get_extras(self, extra_ids: Sequence[int]) -> Sequence[Extra]:
        return [self.extras[i] for i in extra_ids if i in self.extras]

    async def add(self, booking: Booking) -> Booking:
        self.tried_references.append(booking.reference)
        if len(self.tried_references) <= self.taken_references:
            raise DuplicateReferenceError
        booking.id = len(self.added) + 1
        self.added.append(booking)
        return booking


def _service(repo: FakeBookingRepository, languages: tuple[str, ...] = ()) -> BookingService:
    cars = FakeCarRepository()
    category = CarCategory(
        name={"sq": "Ekonomike"},
        slug="ekonomike",
        deposit=Decimal("200"),
        min_driver_age=21,
        min_license_years=2,
    )
    cars.cars[1] = Car(
        id=1,
        category=category,
        plate="AA123BB",
        brand="Toyota",
        model="Yaris",
        year=2023,
        seats=5,
        transmission=Transmission.AUTOMATIC,
        fuel=Fuel.HYBRID,
        daily_price=Decimal("40"),
        is_active=True,
    )
    cars.locations[1] = Location(id=1, name={"sq": "Rinas"}, fee=Decimal("20"), is_active=True)
    customers = CustomerService(FakeCustomerRepository(), "sq")
    return BookingService(
        repo,
        FleetService(cars),
        customers,
        "EUR",
        discount=Discount(rate=Decimal("0.10"), min_days=7),
        languages=languages,
    )


def _data(**overrides: object) -> BookingCreate:
    values: dict[str, object] = {
        "car_id": 1,
        "pickup_at": PICKUP,
        "return_at": PICKUP + timedelta(days=3),
        "customer": {
            "email": "arta@example.com",
            "full_name": "Arta Hoxha",
            "phone": "+355691234567",
        },
        "driver": {
            "full_name": "Arta Hoxha",
            "birth_date": date(1995, 3, 10),
            "license_number": "AL123456",
            "license_issued_on": date(2015, 5, 1),
        },
    }
    return BookingCreate.model_validate(values | overrides)


async def test_booking_is_priced_and_saved() -> None:
    repo = FakeBookingRepository()
    booking = await _service(repo).create_booking(
        _data(pickup_location_id=1, extras=[{"extra_id": 1, "quantity": 2}]), source=WEB, now=NOW
    )
    # 3 ditë x 40 + 20 aeroporti + 2 karrige x 5 € x 3 ditë
    assert (booking.base_price, booking.location_fees, booking.extras_total) == (
        Decimal("120.00"),
        Decimal("20.00"),
        Decimal("30.00"),
    )
    assert booking.total_price == Decimal("170.00")
    assert booking.deposit == Decimal("200")  # nga kategoria
    assert booking.currency == "EUR"
    assert repo.added == [booking]


async def test_pickup_in_the_past_is_rejected() -> None:
    with pytest.raises(DomainError):
        await _service(FakeBookingRepository()).create_booking(
            _data(pickup_at=NOW - timedelta(hours=1)), source=WEB, now=NOW
        )


async def test_booking_too_far_ahead_is_rejected() -> None:
    later = NOW + timedelta(days=366)
    with pytest.raises(DomainError, match="365 ditë përpara"):
        await _service(FakeBookingRepository()).create_booking(
            _data(pickup_at=later, return_at=later + timedelta(days=2)), source=WEB, now=NOW
        )


async def test_booking_longer_than_limit_is_rejected() -> None:
    """Pa kufi, një rezervim 10-vjeçar (197.100 €) e bllokonte makinën."""
    service = _service(FakeBookingRepository())
    ok = await service.quote(1, PICKUP, PICKUP + timedelta(days=90), now=NOW)
    assert ok.price.days == 90
    with pytest.raises(DomainError, match="deri në 90 ditë"):
        await service.quote(1, PICKUP, PICKUP + timedelta(days=91), now=NOW)


async def test_too_young_driver_is_rejected() -> None:
    driver = _data().driver.model_copy(update={"birth_date": date(2007, 1, 1)})
    with pytest.raises(DomainError, match="21 vjeç"):
        await _service(FakeBookingRepository()).create_booking(
            _data(driver=driver), source=WEB, now=NOW
        )


async def test_driver_age_uses_the_local_pickup_date() -> None:
    """Marrje në 00:30 në Tiranë (23:30 UTC e ditës së mëparshme), ditën kur shoferi mbush 21
    vjeç: lejohet. Me datën UTC do të refuzohej si 20-vjeçar."""
    from zoneinfo import ZoneInfo

    tirana = ZoneInfo("Europe/Tirane")
    pickup = datetime(2026, 12, 10, 0, 30, tzinfo=tirana).astimezone(UTC)
    driver = _data().driver.model_copy(update={"birth_date": date(2005, 12, 10)})
    data = _data(driver=driver).model_copy(
        update={"pickup_at": pickup, "return_at": pickup + timedelta(days=2)}
    )
    service = _service(FakeBookingRepository())
    service.tz = tirana
    booking = await service.create_booking(data, source=WEB, now=pickup - timedelta(days=3))
    assert booking.driver_birth_date == date(2005, 12, 10)
    service.tz = UTC  # me UTC: 9 dhjetor, ende 20 vjeç
    with pytest.raises(DomainError, match="21 vjeç"):
        await service.create_booking(data, source=WEB, now=pickup - timedelta(days=3))


async def test_contact_with_open_pending_bookings_is_limited() -> None:
    service = _service(FakeBookingRepository(open_pending=2))
    with pytest.raises(TooManyRequestsError, match="presin konfirmim"):
        await service.create_booking(_data(), source=WEB, now=NOW, public=True)
    # Stafi (paneli, API me çelës) s'kufizohet: rezervon për klientin.
    booking = await service.create_booking(_data(), source=WEB, now=NOW)
    assert booking.source == WEB


async def test_too_new_license_is_rejected() -> None:
    driver = _data().driver.model_copy(update={"license_issued_on": date(2026, 1, 1)})
    with pytest.raises(DomainError, match="Patenta"):
        await _service(FakeBookingRepository()).create_booking(
            _data(driver=driver), source=WEB, now=NOW
        )


async def test_unknown_pickup_location_is_rejected() -> None:
    with pytest.raises(NotFoundError):
        await _service(FakeBookingRepository()).create_booking(
            _data(pickup_location_id=99), source=WEB, now=NOW
        )


async def test_unknown_extra_is_rejected() -> None:
    with pytest.raises(NotFoundError):
        await _service(FakeBookingRepository()).create_booking(
            _data(extras=[{"extra_id": 99}]), source=WEB, now=NOW
        )


async def test_too_many_extras_are_rejected() -> None:
    with pytest.raises(DomainError, match="deri në 2"):
        await _service(FakeBookingRepository()).create_booking(
            _data(extras=[{"extra_id": 1, "quantity": 3}]), source=WEB, now=NOW
        )


async def test_taken_car_is_rejected() -> None:
    with pytest.raises(ConflictError):
        await _service(FakeBookingRepository(available=False)).create_booking(
            _data(), source=WEB, now=NOW
        )


async def test_naive_datetime_is_rejected() -> None:
    with pytest.raises(ValueError, match="timezone"):
        _data(pickup_at=datetime(2027, 6, 2, 10, 0))


async def test_reference_collision_retries_with_new_reference() -> None:
    repo = FakeBookingRepository(taken_references=2)
    booking = await _service(repo).create_booking(_data(), source=WEB, now=NOW)
    assert repo.added == [booking]
    assert len(set(repo.tried_references)) == 3  # çdo provë me referencë të re


async def test_gives_up_after_too_many_collisions() -> None:
    repo = FakeBookingRepository(taken_references=100)
    with pytest.raises(RuntimeError):
        await _service(repo).create_booking(_data(), source=WEB, now=NOW)
    assert len(repo.tried_references) == 5


async def test_api_response_shows_full_price_breakdown() -> None:
    booking = await _service(FakeBookingRepository()).create_booking(
        _data(extras=[{"extra_id": 1}]), source=WEB, now=NOW
    )
    booking.extras[0].extra_id = 1
    read = BookingRead.model_validate(booking)
    assert (read.pickup_at, read.rental_days, read.total_price) == (
        PICKUP,
        3,
        Decimal("135.00"),
    )
    assert read.extras[0].total == Decimal("15.00")


def _location(id: int, fee: str) -> Location:
    return Location(id=id, name={"sq": f"Pika {id}"}, fee=Decimal(fee), is_active=True)


def test_same_location_fee_is_charged_once() -> None:
    airport = _location(1, "20")
    assert location_fees(airport, airport) == Decimal("20")


def test_different_locations_are_each_charged() -> None:
    assert location_fees(_location(1, "20"), _location(2, "15")) == Decimal("35")


def test_no_locations_no_fee() -> None:
    assert location_fees(None, None) == Decimal("0")


async def test_admin_response_includes_car_customer_and_driver() -> None:
    from rental.modules.bookings.schemas import BookingAdminRead
    from rental.modules.customers.models import Customer

    service = _service(FakeBookingRepository())
    booking = await service.create_booking(_data(flight_number="W6 4321"), source=WEB, now=NOW)
    # Në databazë këto i mbush SQLAlchemy; këtu i vendosim me dorë.
    booking.car = await service.fleet.get_car(1)
    booking.customer = Customer(
        id=1,
        email="arta@example.com",
        full_name="Arta",
        phone="1",
        language="sq",
        is_blacklisted=False,
    )
    booking.created_at = NOW
    booking.extra_km_charge = booking.late_fee = booking.fuel_charge = Decimal(0)
    booking.late_days = 0
    read = BookingAdminRead.model_validate(booking)
    assert (read.car.plate, read.customer.email, read.driver_license_number) == (
        "AA123BB",
        "arta@example.com",
        "AL123456",
    )
    assert read.flight_number == "W6 4321"


async def test_booking_keeps_its_own_contact_and_language() -> None:
    repo = FakeBookingRepository()
    data = _data()
    data.customer.language = "en"
    booking = await _service(repo).create_booking(data, source=WEB, now=NOW)
    assert (booking.contact_name, booking.contact_phone, booking.language) == (
        "Arta Hoxha",
        "+355691234567",
        "en",
    )
    assert booking.emails[0].language == "en"


async def test_strangers_booking_does_not_overwrite_existing_customer() -> None:
    """Kushdo që di emailin e dikujt s'duhet t'i ndryshojë emrin/telefonin."""
    repo = FakeBookingRepository()
    service = _service(repo)
    first = await service.create_booking(_data(), source=WEB, now=NOW)
    later = PICKUP + timedelta(days=10)
    second = await service.create_booking(
        _data(
            pickup_at=later,
            return_at=later + timedelta(days=1),
            customer={"email": "ARTA@example.com", "full_name": "Sulmues", "phone": "+000000000"},
        ),
        source=WEB,
        now=NOW,
    )
    assert first.customer_id == second.customer_id
    customer = await service.customers.repo.get_by_email("arta@example.com")
    assert customer is not None
    assert (customer.full_name, customer.phone) == ("Arta Hoxha", "+355691234567")
    assert (first.contact_name, second.contact_name) == ("Arta Hoxha", "Sulmues")


async def test_booking_freezes_the_discount_rule() -> None:
    booking = await _service(FakeBookingRepository()).create_booking(_data(), source=WEB, now=NOW)
    assert (booking.discount_rate, booking.discount_min_days) == (Decimal("0.10"), 7)


async def test_unsupported_language_falls_back_to_the_default() -> None:
    """Një gjuhë që faqja s'e ka (p.sh. "xx" nga API-ja) s'ruhet te klienti dhe rezervimi."""
    data = _data()
    data.customer.language = "xx"
    service = _service(FakeBookingRepository(), languages=("sq", "en"))
    booking = await service.create_booking(data, source=WEB, now=NOW)
    customer = await service.customers.repo.get_by_email("arta@example.com")
    assert customer is not None
    assert (booking.language, customer.language, booking.emails[0].language) == ("sq", "sq", "sq")
