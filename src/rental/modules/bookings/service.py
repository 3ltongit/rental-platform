import secrets
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta, tzinfo
from decimal import Decimal
from typing import Protocol

from sqlalchemy.dialects.postgresql import Range

from rental.core.exceptions import (
    ConflictError,
    DomainError,
    NotFoundError,
    TooManyRequestsError,
)
from rental.modules.bookings.emails import queue_email, queue_staff_emails
from rental.modules.bookings.models import (
    Booking,
    BookingEvent,
    BookingExtra,
    BookingSource,
    BookingStatus,
    EmailKind,
    Extra,
)
from rental.modules.bookings.pricing import (
    Discount,
    PriceBreakdown,
    calculate_price,
    extra_total,
    rental_days,
)
from rental.modules.bookings.repository import DuplicateReferenceError
from rental.modules.bookings.schemas import BookingCreate, ExtraChoice
from rental.modules.customers.service import CustomerService
from rental.modules.fleet.models import Car, Location
from rental.modules.fleet.service import FleetService


class BookingRepositoryProtocol(Protocol):
    async def is_car_available(self, car_id: int, start: datetime, end: datetime) -> bool: ...
    async def count_open_pending(self, email: str, phone: str) -> int: ...
    async def busy_car_ids(self, start: datetime, end: datetime) -> set[int]: ...
    async def get_extras(self, extra_ids: Sequence[int]) -> Sequence[Extra]: ...
    async def add(self, booking: Booking) -> Booking: ...


# Kush e krijoi rezervimin, sipas burimit (për historinë).
SOURCE_ACTORS = {
    BookingSource.WEB: "Klienti (web)",
    BookingSource.APP: "Klienti (aplikacioni)",
}

# 8 shifra hex = ~4 miliardë kombinime. Përplasjet janë shumë të rralla,
# por të mundshme: provojmë me një referencë të re disa herë.
REFERENCE_ATTEMPTS = 5

# Rezervime publike njëherësh në pritje (pa konfirmim) për të njëjtin email/telefon. Një klient
# i vërtetë rrallë ka më shumë; një bot që zë makina me të njëjtin kontakt ndalet këtu.
MAX_OPEN_PENDING_PER_CONTACT = 2


def _new_reference() -> str:
    return secrets.token_hex(4).upper()  # p.sh. "9F3A1C07"


def _years_between(start: date, end: date) -> int:
    """Vite të plota nga `start` deri në `end` (mosha, vjetërsia e patentës)."""
    return end.year - start.year - ((end.month, end.day) < (start.month, start.day))


def check_driver(car: Car, birth_date: date, license_issued_on: date, on: date) -> None:
    """Mosha dhe vjetërsia e patentës në datën `on` sipas rregullave të makinës."""
    if _years_between(birth_date, on) < car.effective_min_driver_age:
        raise DomainError(
            "Shoferi duhet të jetë të paktën {age} vjeç për këtë autoveturë.",
            age=car.effective_min_driver_age,
        )
    if _years_between(license_issued_on, on) < car.effective_min_license_years:
        raise DomainError(
            "Patenta duhet të jetë të paktën {years} vjeçare për këtë autoveturë.",
            years=car.effective_min_license_years,
        )


def location_fees(pickup: Location | None, dropoff: Location | None) -> Decimal:
    """Marrje dhe kthim në të njëjtën pikë -> tarifa paguhet një herë."""
    locations = {loc.id: loc for loc in (pickup, dropoff) if loc is not None}
    return sum((loc.fee for loc in locations.values()), Decimal(0))


@dataclass(frozen=True)
class Quote:
    """Çmimi i një rezervimi të mundshëm, pa e ruajtur. Përdoret edhe nga krijimi."""

    car: Car
    pickup: Location | None
    dropoff: Location | None
    price: PriceBreakdown
    extras: list[BookingExtra]

    @property
    def deposit(self) -> Decimal:
        return self.car.effective_deposit


class BookingService:
    def __init__(
        self,
        repo: BookingRepositoryProtocol,
        fleet: FleetService,
        customers: CustomerService,
        currency: str,
        staff_emails: Sequence[str] = (),
        *,
        max_rental_days: int = 90,
        max_advance_days: int = 365,
        discount: Discount,
        languages: Sequence[str] = (),
        tz: tzinfo = UTC,
    ) -> None:
        self.tz = tz  # zona e kompanisë: datat "kalendarike" (mosha e shoferit)
        self.repo = repo
        # Modulet komunikojnë përmes shërbimeve, jo repository-ve.
        self.fleet = fleet
        self.customers = customers
        self.currency = currency
        self.staff_emails = staff_emails  # kush njoftohet për rezervimet e reja
        self.max_rental_days = max_rental_days
        self.discount = discount  # rregulli aktual; ngrihet te çdo rezervim i ri
        self.languages = languages  # gjuhët e faqes; të tjerat (p.sh. "xx" nga API) injorohen
        self.max_advance = timedelta(days=max_advance_days)

    async def quote(
        self,
        car_id: int,
        pickup_at: datetime,
        return_at: datetime,
        *,
        pickup_location_id: int | None = None,
        dropoff_location_id: int | None = None,
        extras: Sequence[ExtraChoice] = (),
        now: datetime,
    ) -> Quote:
        """Kontrollon datat, disponueshmërinë, pikat, shtesat dhe llogarit çmimin."""
        if return_at <= pickup_at:
            raise DomainError("Koha e kthimit duhet të jetë pas kohës së marrjes.")
        if pickup_at < now:
            raise DomainError("Koha e marrjes nuk mund të jetë në të kaluarën.")
        if pickup_at > now + self.max_advance:
            raise DomainError(
                "Rezervimet pranohen deri në {days} ditë përpara. Për data më të largëta "
                "kontaktoni zyrën.",
                days=self.max_advance.days,
            )
        if rental_days(pickup_at, return_at) > self.max_rental_days:
            raise DomainError(
                "Qeraja mund të jetë deri në {days} ditë. Për periudha më të gjata "
                "kontaktoni zyrën.",
                days=self.max_rental_days,
            )
        car = await self.fleet.get_car(car_id)
        pickup = await self.fleet.get_location(pickup_location_id)
        dropoff = await self.fleet.get_location(dropoff_location_id)
        if not await self.repo.is_car_available(car.id, pickup_at, return_at):
            raise ConflictError("Autovetura nuk është e lirë në këto data.")

        booking_extras = await self._booking_extras(extras, rental_days(pickup_at, return_at))
        price = calculate_price(
            car.daily_price,
            pickup_at,
            return_at,
            discount=self.discount,
            location_fees=location_fees(pickup, dropoff),
            extras_total=sum((e.total for e in booking_extras), Decimal(0)),
        )
        return Quote(car, pickup, dropoff, price, booking_extras)

    async def available_car_ids(self, pickup_at: datetime, return_at: datetime) -> set[int]:
        """Makinat (nga ato aktive) që s'kanë rezervim në këtë periudhë."""
        busy = await self.repo.busy_car_ids(pickup_at, return_at)
        return {car.id for car in await self.fleet.list_cars()} - busy

    async def create_booking(
        self,
        data: BookingCreate,
        *,
        source: BookingSource,
        now: datetime,
        public: bool = False,
    ) -> Booking:
        """`public`: kërkesë pa stafin (faqja, aplikacioni pa çelës): kufiri sipas kontaktit."""
        quote = await self.quote(
            data.car_id,
            data.pickup_at,
            data.return_at,
            pickup_location_id=data.pickup_location_id,
            dropoff_location_id=data.dropoff_location_id,
            extras=data.extras,
            now=now,
        )
        car, price, extras = quote.car, quote.price, quote.extras
        if public:
            open_pending = await self.repo.count_open_pending(
                data.customer.email.strip().lower(), data.customer.phone
            )
            if open_pending >= MAX_OPEN_PENDING_PER_CONTACT:
                raise TooManyRequestsError(
                    "Keni tashmë rezervime që presin konfirmim. Ju lutemi prisni konfirmimin "
                    "ose na kontaktoni."
                )
        # Data lokale e marrjes (jo UTC): një marrje në 00:30 në Tiranë është 23:30 UTC e
        # ditës së mëparshme, dhe shoferi që mbush moshën atë ditë do të refuzohej.
        pickup_day = data.pickup_at.astimezone(self.tz).date()
        check_driver(car, data.driver.birth_date, data.driver.license_issued_on, pickup_day)
        if self.languages and data.customer.language not in self.languages:
            # Gjuhë që faqja s'e ka: emailet do binin te parazgjedhja, por vlera e pavlefshme
            # do mbetej e ruajtur te klienti dhe rezervimi.
            data.customer.language = None
        customer = await self.customers.get_or_create(data.customer)

        booking = Booking(
            car_id=car.id,
            customer_id=customer.id,
            pickup_location_id=data.pickup_location_id,
            dropoff_location_id=data.dropoff_location_id,
            period=Range(data.pickup_at, data.return_at, bounds="[)"),
            car_period=Range(data.pickup_at, data.return_at, bounds="[)"),
            status=BookingStatus.PENDING,
            source=source,
            contact_name=data.customer.full_name,
            contact_phone=data.customer.phone,
            # Gjuha e faqes ku u bë rezervimi; ndryshe, ajo e klientit.
            language=data.customer.language or customer.language,
            driver_name=data.driver.full_name,
            driver_birth_date=data.driver.birth_date,
            driver_license_number=data.driver.license_number,
            driver_license_issued_on=data.driver.license_issued_on,
            driver_license_country=data.driver.license_country,
            flight_number=data.flight_number,
            customer_notes=data.notes,
            currency=self.currency,
            daily_price=car.daily_price,
            rental_days=price.days,
            base_price=price.base_price,
            discount=price.discount,
            discount_rate=self.discount.rate,
            discount_min_days=self.discount.min_days,
            location_fees=price.location_fees,
            extras_total=price.extras_total,
            total_price=price.total,
            deposit=car.effective_deposit,
            daily_km_limit=car.daily_km_limit,
            extra_km_price=car.extra_km_price,
            full_tank_price=car.full_tank_price,
            extras=extras,
            events=[
                BookingEvent(
                    action="created",
                    actor=SOURCE_ACTORS.get(source, "API"),
                    created_at=datetime.now(UTC),
                )
            ],
        )
        # Kutia dalëse: ruhen bashkë me rezervimin, dërgohen nga detyra në sfond.
        queue_email(booking, EmailKind.BOOKING_RECEIVED, customer.email, booking.language)
        queue_staff_emails(booking, self.staff_emails)
        for _ in range(REFERENCE_ATTEMPTS):
            booking.reference = _new_reference()
            try:
                return await self.repo.add(booking)
            except DuplicateReferenceError:
                continue
        raise RuntimeError("Nuk u gjenerua dot një referencë unike për rezervimin.")

    async def _booking_extras(
        self, choices: Sequence[ExtraChoice], days: int
    ) -> list[BookingExtra]:
        found = {e.id: e for e in await self.repo.get_extras([c.extra_id for c in choices])}
        result = []
        for choice in choices:
            extra = found.get(choice.extra_id)
            if extra is None or not extra.is_active:
                raise NotFoundError("Shërbimi shtesë nuk u gjet.")
            if choice.quantity > extra.max_quantity:
                raise DomainError("Mund të zgjidhni deri në {n} copë.", n=extra.max_quantity)
            result.append(
                BookingExtra(
                    extra_id=extra.id,
                    quantity=choice.quantity,
                    pricing=extra.pricing,
                    unit_price=extra.price,
                    max_total=extra.max_total,
                    total=extra_total(
                        extra.pricing, extra.price, choice.quantity, days, extra.max_total
                    ),
                )
            )
        return result
