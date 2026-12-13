from datetime import date
from decimal import Decimal
from typing import Annotated

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    computed_field,
    model_validator,
)

from rental.core.database import Translated
from rental.core.schemas import Money, PatchModel, SortOrder, TranslatedText, to_cents
from rental.core.storage import media_url
from rental.modules.fleet.models import Fuel, LocationKind, Transmission

# ---------------------------------------------------------------- Makinat
# Tipet e fushave përdoren njësoj te krijimi (CarCreate) dhe te ndryshimi (CarUpdate).


def _normalize_code(value: str) -> str:
    """'aa 123 bb' -> 'AA123BB' (targa, VIN)."""
    return value.replace(" ", "").upper()


Plate = Annotated[str, AfterValidator(_normalize_code), Field(min_length=2, max_length=20)]
Vin = Annotated[str, AfterValidator(_normalize_code), Field(min_length=17, max_length=17)]
Name60 = Annotated[str, Field(min_length=1, max_length=60)]
Text40 = Annotated[str, Field(max_length=40)]
Year = Annotated[int, Field(ge=1990, le=2100)]
Seats = Annotated[int, Field(ge=1, le=9)]
Doors = Annotated[int, Field(ge=2, le=6)]
Luggage = Annotated[int, Field(ge=0, le=20)]
Features = Annotated[list[Annotated[str, Field(min_length=1, max_length=40)]], Field(max_length=50)]
DailyPrice = Annotated[
    Decimal, Field(gt=0, max_digits=10, decimal_places=2), AfterValidator(to_cents)
]
Km = Annotated[int, Field(ge=0)]
KmLimit = Annotated[int, Field(gt=0)]
DriverAge = Annotated[int, Field(ge=18, le=99)]
LicenseYears = Annotated[int, Field(ge=0, le=50)]
KM_LIMIT_NEEDS_PRICE = "Kur ka kufi kilometrash, duhet çmimi për km shtesë."


class CarPublic(BaseModel):
    """Fushat që i sheh klienti."""

    category_id: int
    location_id: int | None = None
    brand: Name60
    model: Name60
    year: Year
    engine: Text40 | None = None
    color: Text40 | None = None
    seats: Seats = 5
    doors: Doors = 5
    luggage: Luggage | None = None
    transmission: Transmission
    fuel: Fuel
    features: Features = Field(default_factory=list)
    description: TranslatedText | None = None

    daily_price: DailyPrice
    daily_km_limit: KmLimit | None = None
    extra_km_price: Money | None = None
    full_tank_price: Money | None = None  # bosh = karburanti që mungon nuk faturohet

    @model_validator(mode="after")
    def km_limit_needs_price(self) -> "CarPublic":
        if self.daily_km_limit is not None and self.extra_km_price is None:
            raise ValueError(KM_LIMIT_NEEDS_PRICE)
        return self


class CarCreate(CarPublic):
    """Hyrja e adminit: publike + mbishkrimet e rregullave + të dhënat e brendshme."""

    # Bosh = merret vlera e kategorisë.
    deposit: Money | None = None
    min_driver_age: DriverAge | None = None
    min_license_years: LicenseYears | None = None

    plate: Plate
    vin: Vin | None = None
    odometer_km: Km | None = None
    insurance_expires_on: date | None = None
    inspection_expires_on: date | None = None
    registration_expires_on: date | None = None
    next_service_km: Km | None = None
    next_service_on: date | None = None
    internal_notes: str | None = Field(default=None, max_length=5000)


class CarUpdate(PatchModel):
    """PATCH: dërgohen vetëm fushat që ndryshojnë. `null` pastron fushat opsionale."""

    NOT_NULL = frozenset(
        {"category_id", "brand", "model", "year", "seats", "doors", "transmission", "fuel"}
        | {"features", "daily_price", "plate", "is_active"}
    )

    category_id: int | None = None
    location_id: int | None = None
    brand: Name60 | None = None
    model: Name60 | None = None
    year: Year | None = None
    engine: Text40 | None = None
    color: Text40 | None = None
    seats: Seats | None = None
    doors: Doors | None = None
    luggage: Luggage | None = None
    transmission: Transmission | None = None
    fuel: Fuel | None = None
    features: Features | None = None
    description: TranslatedText | None = None
    daily_price: DailyPrice | None = None
    daily_km_limit: KmLimit | None = None
    extra_km_price: Money | None = None
    full_tank_price: Money | None = None
    deposit: Money | None = None
    min_driver_age: DriverAge | None = None
    min_license_years: LicenseYears | None = None
    plate: Plate | None = None
    vin: Vin | None = None
    odometer_km: Km | None = None
    insurance_expires_on: date | None = None
    inspection_expires_on: date | None = None
    registration_expires_on: date | None = None
    next_service_km: Km | None = None
    next_service_on: date | None = None
    internal_notes: str | None = Field(default=None, max_length=5000)
    is_active: bool | None = None


class CarImageRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    path: str
    thumb_path: str
    width: int
    height: int
    alt: Translated | None
    sort_order: int

    @computed_field  # type: ignore[prop-decorator]
    @property
    def url(self) -> str:
        return media_url(self.path)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def thumb_url(self) -> str:
        return media_url(self.thumb_path)


class CarImageUpdate(PatchModel):
    NOT_NULL = frozenset({"sort_order"})

    alt: TranslatedText | None = None
    sort_order: SortOrder | None = None


class CarRead(CarPublic):
    """Dalja publike: pa targë, VIN apo të dhëna të brendshme."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    is_active: bool
    images: list[CarImageRead]
    # Rregullat përfundimtare (të makinës ose të kategorisë).
    deposit: Decimal = Field(validation_alias="effective_deposit")
    min_driver_age: int = Field(validation_alias="effective_min_driver_age")
    min_license_years: int = Field(validation_alias="effective_min_license_years")


class CarAdminRead(CarCreate):
    """Dalja për adminin: gjithçka, me vlerat e makinës ashtu siç janë ruajtur."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    is_active: bool
    images: list[CarImageRead]


# ---------------------------------------------------------------- Kategoritë

Slug = Annotated[str, Field(min_length=2, max_length=80, pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$")]
Path255 = Annotated[str, Field(max_length=255)]


class CategoryCreate(BaseModel):
    name: TranslatedText
    slug: Slug  # p.sh. "ekonomike", "suv-7-vende"
    description: TranslatedText | None = None
    image_path: Path255 | None = None
    deposit: Money = Decimal(0)
    min_driver_age: DriverAge = 21
    min_license_years: LicenseYears = 1
    sort_order: SortOrder = 0


class CategoryUpdate(PatchModel):
    NOT_NULL = frozenset(
        {"name", "slug", "deposit", "min_driver_age", "min_license_years", "sort_order"}
        | {"is_active"}
    )

    name: TranslatedText | None = None
    slug: Slug | None = None
    description: TranslatedText | None = None
    image_path: Path255 | None = None
    deposit: Money | None = None
    min_driver_age: DriverAge | None = None
    min_license_years: LicenseYears | None = None
    sort_order: SortOrder | None = None
    is_active: bool | None = None


class CategoryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: Translated
    slug: str
    description: Translated | None
    image_path: str | None
    deposit: Decimal
    min_driver_age: int
    min_license_years: int
    sort_order: int
    is_active: bool


# ---------------------------------------------------------------- Pikat

MapsUrl = Annotated[str, Field(max_length=500, pattern=r"^https://")]


class LocationCreate(BaseModel):
    name: TranslatedText
    kind: LocationKind = LocationKind.OFFICE
    city: str = Field(min_length=2, max_length=80)
    address: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=40)
    google_maps_url: MapsUrl | None = None
    instructions: TranslatedText | None = None
    fee: Money = Decimal(0)
    sort_order: SortOrder = 0


class LocationUpdate(PatchModel):
    NOT_NULL = frozenset({"name", "kind", "city", "fee", "sort_order", "is_active"})

    name: TranslatedText | None = None
    kind: LocationKind | None = None
    city: str | None = Field(default=None, min_length=2, max_length=80)
    address: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=40)
    google_maps_url: MapsUrl | None = None
    instructions: TranslatedText | None = None
    fee: Money | None = None
    sort_order: SortOrder | None = None
    is_active: bool | None = None


class LocationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: Translated
    kind: LocationKind
    city: str
    address: str | None
    phone: str | None
    google_maps_url: str | None
    instructions: Translated | None
    fee: Decimal
    sort_order: int
    is_active: bool
