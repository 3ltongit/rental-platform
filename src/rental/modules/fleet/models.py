import re
import unicodedata
from datetime import date
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import CheckConstraint, ForeignKey, Numeric, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from rental.core.database import Base, TimestampMixin, Translated, str_enum


def slugify(text: str) -> str:
    """ "VW Golf 1.6 TDI" -> "vw-golf-1-6-tdi"; "Škoda" -> "skoda" (pa shenja diakritike)."""
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", ascii_text.lower()).strip("-") or "makine"


class Transmission(StrEnum):
    MANUAL = "manual"
    AUTOMATIC = "automatic"


class Fuel(StrEnum):
    PETROL = "petrol"
    DIESEL = "diesel"
    LPG = "lpg"  # vetëm gaz
    PETROL_LPG = "petrol_lpg"  # benzinë-gaz (bi-fuel): punon me të dyja
    HYBRID = "hybrid"
    ELECTRIC = "electric"


class LocationKind(StrEnum):
    OFFICE = "office"
    AIRPORT = "airport"
    PORT = "port"
    HOTEL = "hotel"
    OTHER = "other"


class Location(Base, TimestampMixin):
    """Pikë marrjeje/dorëzimi. Harta: vetëm një link Google Maps, pa API.

    Pa orar pune: pikat konsiderohen të hapura 24/7 (marrëveshja bëhet me telefon).
    """

    __tablename__ = "locations"
    __table_args__ = (CheckConstraint("fee >= 0", name="fee_not_negative"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[Translated]  # {"sq": "Aeroporti Rinas", "en": "Tirana Airport"}
    kind: Mapped[LocationKind] = mapped_column(
        str_enum(LocationKind), server_default=LocationKind.OFFICE
    )
    city: Mapped[str] = mapped_column(String(80))
    address: Mapped[str | None] = mapped_column(String(255))
    phone: Mapped[str | None] = mapped_column(String(40))
    google_maps_url: Mapped[str | None] = mapped_column(String(500))
    # P.sh. "Na gjeni te dalja e mbërritjeve, me tabelën me emrin tuaj."
    instructions: Mapped[Translated | None]
    # Tarifë shtesë kur makina merret/dorëzohet këtu (p.sh. aeroporti +20 €).
    fee: Mapped[Decimal] = mapped_column(Numeric(10, 2), server_default=text("0"))
    sort_order: Mapped[int] = mapped_column(server_default=text("0"))
    is_active: Mapped[bool] = mapped_column(server_default=text("true"))


class CarCategory(Base, TimestampMixin):
    """Grupim i makinave (Ekonomike, SUV, Luksoze...) dhe rregullat standarde të qerasë.

    Rregullat (depozita, mosha, patenta) mund të mbishkruhen te një makinë e veçantë.
    """

    __tablename__ = "car_categories"
    __table_args__ = (
        CheckConstraint("deposit >= 0", name="deposit_not_negative"),
        CheckConstraint("min_driver_age BETWEEN 18 AND 99", name="min_driver_age_range"),
        CheckConstraint("min_license_years >= 0", name="min_license_years_not_negative"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[Translated]  # {"sq": "Ekonomike", "en": "Economy"}
    slug: Mapped[str] = mapped_column(String(80), unique=True)  # për URL: /makinat/ekonomike
    description: Mapped[Translated | None]
    image_path: Mapped[str | None] = mapped_column(String(255))

    # Rregullat standarde të qerasë
    deposit: Mapped[Decimal] = mapped_column(Numeric(10, 2), server_default=text("0"))
    min_driver_age: Mapped[int] = mapped_column(server_default=text("21"))
    min_license_years: Mapped[int] = mapped_column(server_default=text("1"))

    sort_order: Mapped[int] = mapped_column(server_default=text("0"))
    is_active: Mapped[bool] = mapped_column(server_default=text("true"))


class Car(Base, TimestampMixin):
    __tablename__ = "cars"
    __table_args__ = (
        CheckConstraint("daily_price > 0", name="daily_price_positive"),
        CheckConstraint("seats BETWEEN 1 AND 9", name="seats_range"),
        CheckConstraint("deposit IS NULL OR deposit >= 0", name="deposit_not_negative"),
        CheckConstraint(
            "min_driver_age IS NULL OR min_driver_age BETWEEN 18 AND 99",
            name="min_driver_age_range",
        ),
        CheckConstraint(
            "min_license_years IS NULL OR min_license_years >= 0",
            name="min_license_years_not_negative",
        ),
        # Nëse ka kufi kilometrash, duhet të dihet sa kushton çdo km shtesë.
        CheckConstraint(
            "daily_km_limit IS NULL OR (daily_km_limit > 0 AND extra_km_price IS NOT NULL)",
            name="km_limit_has_price",
        ),
        CheckConstraint(
            "full_tank_price IS NULL OR full_tank_price >= 0", name="full_tank_price_not_negative"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    category_id: Mapped[int] = mapped_column(ForeignKey("car_categories.id"))
    # Pika ku ndodhet makina zakonisht.
    location_id: Mapped[int | None] = mapped_column(ForeignKey("locations.id"))

    # ------------------------------------------------ Publike (i sheh klienti)
    brand: Mapped[str] = mapped_column(String(60))
    model: Mapped[str] = mapped_column(String(60))
    year: Mapped[int]
    engine: Mapped[str | None] = mapped_column(String(40))  # p.sh. "1.6 TDI"
    color: Mapped[str | None] = mapped_column(String(40))
    seats: Mapped[int] = mapped_column(server_default=text("5"))
    doors: Mapped[int] = mapped_column(server_default=text("5"))
    luggage: Mapped[int | None]  # sa valixhe të mëdha nxë
    transmission: Mapped[Transmission] = mapped_column(str_enum(Transmission))
    fuel: Mapped[Fuel] = mapped_column(str_enum(Fuel))
    # Lista e lirë pajisjesh: ["ac", "bluetooth", "gps"]. Pajisje e re = pa migrim.
    features: Mapped[list[str]] = mapped_column(server_default=text("'[]'::jsonb"))
    description: Mapped[Translated | None]

    # ------------------------------------------------ Çmimi dhe kilometrat
    daily_price: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    daily_km_limit: Mapped[int | None]  # bosh = kilometra pa kufi
    extra_km_price: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    # Sa kushton rimbushja e plotë (me shërbimin); për elektriket: karikimi i plotë.
    # Bosh = nuk faturohet karburanti që mungon.
    full_tank_price: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))

    # ------------------------------------------------ Mbishkrim i rregullave të kategorisë
    # Bosh = merret vlera e kategorisë (shih effective_* më poshtë).
    deposit: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    min_driver_age: Mapped[int | None]
    min_license_years: Mapped[int | None]

    # ------------------------------------------------ Të brendshme (vetëm stafi)
    plate: Mapped[str] = mapped_column(String(20), unique=True)
    vin: Mapped[str | None] = mapped_column(String(17), unique=True)
    odometer_km: Mapped[int | None]
    insurance_expires_on: Mapped[date | None]
    inspection_expires_on: Mapped[date | None]  # kolaudimi
    registration_expires_on: Mapped[date | None]  # leja e qarkullimit / taksa vjetore
    next_service_km: Mapped[int | None]
    next_service_on: Mapped[date | None]
    internal_notes: Mapped[str | None] = mapped_column(Text)

    is_active: Mapped[bool] = mapped_column(server_default=text("true"))

    category: Mapped[CarCategory] = relationship(lazy="selectin")
    location: Mapped[Location | None] = relationship(lazy="selectin")
    images: Mapped[list["CarImage"]] = relationship(
        lazy="selectin",
        order_by="CarImage.sort_order",
        cascade="all, delete-orphan",
        back_populates="car",
    )

    @property
    def slug(self) -> str:
        """Për URL-në e faqes: "3-toyota-yaris". ID-ja në fillim e bën unike."""
        return f"{self.id}-{slugify(f'{self.brand} {self.model}')}"

    @property
    def effective_deposit(self) -> Decimal:
        return self.deposit if self.deposit is not None else self.category.deposit

    @property
    def effective_min_driver_age(self) -> int:
        if self.min_driver_age is not None:
            return self.min_driver_age
        return self.category.min_driver_age

    @property
    def effective_min_license_years(self) -> int:
        if self.min_license_years is not None:
            return self.min_license_years
        return self.category.min_license_years


class CarImage(Base, TimestampMixin):
    """Galeria e makinës. Foto me sort_order më të vogël është foto kryesore."""

    __tablename__ = "car_images"

    id: Mapped[int] = mapped_column(primary_key=True)
    car_id: Mapped[int] = mapped_column(ForeignKey("cars.id", ondelete="CASCADE"), index=True)
    path: Mapped[str] = mapped_column(String(255))  # versioni i plotë (deri 1920 px)
    thumb_path: Mapped[str] = mapped_column(String(255))  # për listat (deri 480 px)
    width: Mapped[int]  # të versionit të plotë; shfletuesi rezervon vendin para ngarkimit
    height: Mapped[int]
    alt: Mapped[Translated | None]  # përshkrim për aksesueshmëri/SEO
    sort_order: Mapped[int] = mapped_column(server_default=text("0"))

    car: Mapped[Car] = relationship(back_populates="images")
