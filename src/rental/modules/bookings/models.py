from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import TYPE_CHECKING

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    Index,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import TSTZRANGE, ExcludeConstraint, Range
from sqlalchemy.orm import Mapped, mapped_column, relationship

from rental.core.database import Base, TimestampMixin, Translated, str_enum

if TYPE_CHECKING:
    from rental.modules.customers.models import Customer
    from rental.modules.fleet.models import Car, Location
    from rental.modules.staff.models import Staff


class BookingStatus(StrEnum):
    PENDING = "pending"
    CONFIRMED = "confirmed"
    ACTIVE = "active"  # makina është te klienti
    COMPLETED = "completed"
    CANCELLED = "cancelled"


# Statuset që e zënë makinën.
BLOCKING_STATUSES = (BookingStatus.PENDING, BookingStatus.CONFIRMED, BookingStatus.ACTIVE)


class BookingSource(StrEnum):
    WEB = "web"
    APP = "app"
    PHONE = "phone"
    OFFICE = "office"


# Rezervimet që bën vetë klienti (faqja, aplikacioni), pa stafin.
PUBLIC_SOURCES = (BookingSource.WEB, BookingSource.APP)


class ExtraPricing(StrEnum):
    PER_DAY = "per_day"  # p.sh. karrige fëmije 5 €/ditë
    PER_BOOKING = "per_booking"  # p.sh. pastrim 15 € një herë


class Extra(Base, TimestampMixin):
    """Katalogu i shërbimeve shtesë: karrige fëmije, GPS, shofer shtesë, sigurim i plotë."""

    __tablename__ = "extras"
    __table_args__ = (
        CheckConstraint("price >= 0", name="price_not_negative"),
        CheckConstraint("max_quantity >= 1", name="max_quantity_positive"),
        CheckConstraint("max_total IS NULL OR max_total >= 0", name="max_total_not_negative"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(40), unique=True)  # p.sh. "child_seat"
    name: Mapped[Translated]
    description: Mapped[Translated | None]
    pricing: Mapped[ExtraPricing] = mapped_column(str_enum(ExtraPricing))
    price: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    # Tavan për një rezervim (p.sh. GPS 5 €/ditë, por jo më shumë se 50 €). Bosh = pa tavan.
    max_total: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    max_quantity: Mapped[int] = mapped_column(server_default=text("1"))
    sort_order: Mapped[int] = mapped_column(server_default=text("0"))
    is_active: Mapped[bool] = mapped_column(server_default=text("true"))


class Booking(Base, TimestampMixin):
    __tablename__ = "bookings"
    __table_args__ = (
        # Databaza vetë ndalon dy rezervime aktive të mbivendosura për të njëjtën makinë.
        # Kërkon: CREATE EXTENSION btree_gist (në migrimin e parë).
        ExcludeConstraint(
            ("car_id", "="),
            ("car_period", "&&"),
            name="no_overlapping_bookings",
            using="gist",
            where=text(f"status IN ({', '.join(repr(str(s)) for s in BLOCKING_STATUSES)})"),
        ),
        CheckConstraint("total_price >= 0", name="total_price_not_negative"),
        CheckConstraint(
            "pickup_fuel_level IS NULL OR pickup_fuel_level BETWEEN 0 AND 100",
            name="pickup_fuel_level_range",
        ),
        CheckConstraint(
            "return_fuel_level IS NULL OR return_fuel_level BETWEEN 0 AND 100",
            name="return_fuel_level_range",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    reference: Mapped[str] = mapped_column(String(12), unique=True)
    car_id: Mapped[int] = mapped_column(ForeignKey("cars.id"))
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"), index=True)
    pickup_location_id: Mapped[int | None] = mapped_column(ForeignKey("locations.id"))
    dropoff_location_id: Mapped[int | None] = mapped_column(ForeignKey("locations.id"))

    # [marrja, kthimi) me orë dhe zonë kohore.
    period: Mapped[Range[datetime]] = mapped_column(TSTZRANGE)
    # Kur është e zënë makina AKTUALE. E njëjtë me `period`, përveç pas një ndërrimi
    # gjatë qerasë: atëherë fillon nga koha e ndërrimit. Mbi këtë kontrollohen mbivendosjet.
    car_period: Mapped[Range[datetime]] = mapped_column(TSTZRANGE)
    status: Mapped[BookingStatus] = mapped_column(
        str_enum(BookingStatus), server_default=BookingStatus.PENDING
    )
    source: Mapped[BookingSource] = mapped_column(
        str_enum(BookingSource), server_default=BookingSource.WEB
    )

    # ------------------------------------------------ Kontakti për KËTË rezervim
    # Ashtu siç u shkrua në formular. Klienti (njihet nga emaili) nuk mbishkruhet: përndryshe
    # kushdo që di emailin e dikujt do t'i ndryshonte emrin/telefonin në rezervimet e tij.
    contact_name: Mapped[str] = mapped_column(String(120))
    contact_phone: Mapped[str] = mapped_column(String(40))
    language: Mapped[str] = mapped_column(String(5))  # emailet e këtij rezervimi

    # ------------------------------------------------ Shoferi (kontrolli i moshës/patentës)
    driver_name: Mapped[str] = mapped_column(String(120))
    driver_birth_date: Mapped[date]
    driver_license_number: Mapped[str] = mapped_column(String(40))
    driver_license_issued_on: Mapped[date]
    driver_license_country: Mapped[str | None] = mapped_column(String(2))

    flight_number: Mapped[str | None] = mapped_column(String(20))
    customer_notes: Mapped[str | None] = mapped_column(Text)
    internal_notes: Mapped[str | None] = mapped_column(Text)

    # ------------------------------------------------ Çmimi, i ngrirë në momentin e rezervimit
    # Ndryshimet e mëvonshme të çmimeve nuk prekin rezervimet ekzistuese.
    currency: Mapped[str] = mapped_column(String(3))
    daily_price: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    rental_days: Mapped[int]
    base_price: Mapped[Decimal] = mapped_column(Numeric(10, 2))  # ditët x çmimi ditor
    discount: Mapped[Decimal] = mapped_column(Numeric(10, 2), server_default=text("0"))
    # Rregulli i zbritjes në momentin e rezervimit (për rillogaritjen kur ndryshojnë datat).
    discount_rate: Mapped[Decimal] = mapped_column(Numeric(5, 4))  # 0.1000 = 10%
    discount_min_days: Mapped[int]
    location_fees: Mapped[Decimal] = mapped_column(Numeric(10, 2), server_default=text("0"))
    extras_total: Mapped[Decimal] = mapped_column(Numeric(10, 2), server_default=text("0"))
    total_price: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    deposit: Mapped[Decimal] = mapped_column(Numeric(10, 2), server_default=text("0"))
    daily_km_limit: Mapped[int | None]
    extra_km_price: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    full_tank_price: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))

    # ------------------------------------------------ Dorëzimi dhe kthimi (plotëson stafi)
    picked_up_at: Mapped[datetime | None]
    pickup_odometer_km: Mapped[int | None]
    pickup_fuel_level: Mapped[int | None]  # përqindje 0-100
    returned_at: Mapped[datetime | None]
    return_odometer_km: Mapped[int | None]
    return_fuel_level: Mapped[int | None]
    # ------------------------------------------------ Tarifat në kthim (mbi totalin e rezervuar)
    # (km të bëra - kufiri x ditët) x çmimi për km shtesë
    extra_km_charge: Mapped[Decimal] = mapped_column(Numeric(10, 2), server_default=text("0"))
    # Ditë vonese (pas tolerancës) x çmimi ditor
    late_days: Mapped[int] = mapped_column(server_default=text("0"))
    late_fee: Mapped[Decimal] = mapped_column(Numeric(10, 2), server_default=text("0"))
    # Përqindja që mungon x çmimi i rimbushjes së plotë
    fuel_charge: Mapped[Decimal] = mapped_column(Numeric(10, 2), server_default=text("0"))

    cancelled_at: Mapped[datetime | None]
    cancellation_reason: Mapped[str | None] = mapped_column(String(255))
    # Kur u fshinë të dhënat personale (afati i ruajtjes, bookings/retention.py).
    anonymized_at: Mapped[datetime | None]

    # Punonjësi që e ka marrë në menaxhim; të tjerët s'veprojnë mbi të (përveç superuserit).
    assigned_staff_id: Mapped[int | None] = mapped_column(
        ForeignKey("staff.id", ondelete="SET NULL"), index=True
    )
    assigned_at: Mapped[datetime | None]

    car: Mapped["Car"] = relationship(lazy="selectin")
    assigned_staff: Mapped["Staff | None"] = relationship(lazy="selectin")
    pickup_location: Mapped["Location | None"] = relationship(
        lazy="selectin", foreign_keys=[pickup_location_id]
    )
    dropoff_location: Mapped["Location | None"] = relationship(
        lazy="selectin", foreign_keys=[dropoff_location_id]
    )
    customer: Mapped["Customer"] = relationship(lazy="selectin")
    extras: Mapped[list["BookingExtra"]] = relationship(
        lazy="selectin", cascade="all, delete-orphan", back_populates="booking"
    )
    events: Mapped[list["BookingEvent"]] = relationship(
        lazy="selectin",
        cascade="all, delete-orphan",
        order_by="BookingEvent.id",
        back_populates="booking",
    )
    emails: Mapped[list["OutboundEmail"]] = relationship(
        lazy="selectin",
        cascade="all, delete-orphan",
        order_by="OutboundEmail.id",
        back_populates="booking",
    )
    swaps: Mapped[list["BookingCarSwap"]] = relationship(
        lazy="selectin",
        cascade="all, delete-orphan",
        order_by="BookingCarSwap.swapped_at",
        back_populates="booking",
    )

    @property
    def extra_charges_total(self) -> Decimal:
        """Çfarë paguhet në kthim, mbi totalin e rezervuar."""
        return self.extra_km_charge + self.late_fee + self.fuel_charge

    @property
    def pickup_at(self) -> datetime:
        assert self.period.lower is not None  # noqa: S101
        return self.period.lower

    @property
    def return_at(self) -> datetime:
        assert self.period.upper is not None  # noqa: S101
        return self.period.upper


class BookingExtra(Base):
    """Një shtesë e zgjedhur në rezervim, me çmimin e momentit."""

    __tablename__ = "booking_extras"
    __table_args__ = (
        UniqueConstraint("booking_id", "extra_id"),
        CheckConstraint("quantity >= 1", name="quantity_positive"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    booking_id: Mapped[int] = mapped_column(ForeignKey("bookings.id", ondelete="CASCADE"))
    extra_id: Mapped[int] = mapped_column(ForeignKey("extras.id"))
    quantity: Mapped[int]
    pricing: Mapped[ExtraPricing] = mapped_column(str_enum(ExtraPricing))
    unit_price: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    max_total: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))  # për rillogaritje
    total: Mapped[Decimal] = mapped_column(Numeric(10, 2))

    booking: Mapped[Booking] = relationship(back_populates="extras")


class BookingCarSwap(Base, TimestampMixin):
    """Ndërrim makine gjatë qerasë (prishje, aksident...).

    Makina e vjetër kthehet me `from_*`, e reja jepet me `to_*`.
    Çmimi i qerasë nuk ndryshon; km dhe karburanti llogariten për secilën makinë.
    """

    __tablename__ = "booking_car_swaps"
    __table_args__ = (
        CheckConstraint("from_fuel_level BETWEEN 0 AND 100", name="from_fuel_level_range"),
        CheckConstraint("to_fuel_level BETWEEN 0 AND 100", name="to_fuel_level_range"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    booking_id: Mapped[int] = mapped_column(
        ForeignKey("bookings.id", ondelete="CASCADE"), index=True
    )
    from_car_id: Mapped[int] = mapped_column(ForeignKey("cars.id"))
    to_car_id: Mapped[int] = mapped_column(ForeignKey("cars.id"))
    swapped_at: Mapped[datetime]
    reason: Mapped[str] = mapped_column(String(255))

    # Makina e vjetër në kthim
    from_odometer_km: Mapped[int]
    from_fuel_level: Mapped[int]
    from_full_tank_price: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    # Makina e re në dorëzim
    to_odometer_km: Mapped[int]
    to_fuel_level: Mapped[int]

    booking: Mapped[Booking] = relationship(back_populates="swaps")


class BookingEvent(Base):
    """Historia e rezervimit: çfarë ndodhi, kur dhe kush e bëri."""

    __tablename__ = "booking_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    booking_id: Mapped[int] = mapped_column(
        ForeignKey("bookings.id", ondelete="CASCADE"), index=True
    )
    action: Mapped[str] = mapped_column(String(40))  # p.sh. "confirmed", "picked_up"
    # Emri, jo lidhje me stafin: historia mbetet edhe kur një llogari fshihet.
    actor: Mapped[str] = mapped_column(String(120))
    details: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    booking: Mapped[Booking] = relationship(back_populates="events")


class EmailKind(StrEnum):
    BOOKING_RECEIVED = "booking_received"  # klientit: rezervimi u regjistrua
    BOOKING_CONFIRMED = "booking_confirmed"  # klientit: stafi e konfirmoi
    BOOKING_CANCELLED = "booking_cancelled"  # klientit: u anulua / skadoi
    STAFF_NEW_BOOKING = "staff_new_booking"  # stafit: rezervim i ri


class EmailStatus(StrEnum):
    PENDING = "pending"
    SENT = "sent"
    FAILED = "failed"  # u dha pas shumë provash


class OutboundEmail(Base):
    """Kutia dalëse: emaili ruhet në të njëjtin transaksion me ndryshimin që e shkakton,
    dhe dërgohet nga detyra në sfond (me riprovim). Përmbajtja krijohet në dërgim."""

    __tablename__ = "outbound_emails"
    __table_args__ = (Index("ix_outbound_emails_due", "status", "next_attempt_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    booking_id: Mapped[int] = mapped_column(
        ForeignKey("bookings.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[EmailKind] = mapped_column(str_enum(EmailKind))
    recipient: Mapped[str] = mapped_column(String(255))
    language: Mapped[str] = mapped_column(String(5))
    status: Mapped[EmailStatus] = mapped_column(
        str_enum(EmailStatus), server_default=EmailStatus.PENDING
    )
    attempts: Mapped[int] = mapped_column(server_default=text("0"))
    next_attempt_at: Mapped[datetime] = mapped_column(server_default=func.now())
    last_error: Mapped[str | None] = mapped_column(Text)
    sent_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    booking: Mapped[Booking] = relationship(back_populates="emails", lazy="selectin")
