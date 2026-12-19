from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from rental.core.database import Translated
from rental.core.schemas import Money, PatchModel, SortOrder, TranslatedText
from rental.modules.bookings.models import BookingSource, BookingStatus, ExtraPricing
from rental.modules.customers.schemas import CustomerIn, CustomerRead


class DriverIn(BaseModel):
    full_name: str = Field(min_length=2, max_length=120)
    birth_date: date
    license_number: str = Field(min_length=3, max_length=40)
    license_issued_on: date
    license_country: str | None = Field(default=None, min_length=2, max_length=2)


class ExtraChoice(BaseModel):
    extra_id: int
    quantity: int = Field(default=1, ge=1, le=10)


class BookingCreate(BaseModel):
    car_id: int
    # Me zonë kohore, p.sh. "2027-06-01T10:00:00+02:00".
    pickup_at: AwareDatetime
    return_at: AwareDatetime
    pickup_location_id: int | None = None
    dropoff_location_id: int | None = None
    customer: CustomerIn
    driver: DriverIn
    extras: list[ExtraChoice] = Field(default_factory=list, max_length=20)
    flight_number: str | None = Field(default=None, max_length=20)
    notes: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def check_input(self) -> "BookingCreate":
        if self.return_at <= self.pickup_at:
            raise ValueError("Koha e kthimit duhet të jetë pas kohës së marrjes.")
        ids = [e.extra_id for e in self.extras]
        if len(ids) != len(set(ids)):
            raise ValueError("E njëjta shtesë është zgjedhur dy herë.")
        return self


class BookingCreateIn(BookingCreate):
    """Hyrja e API-së. `source` (p.sh. "phone", "office") vetëm me X-API-Key: përndryshe
    kushdo do ta paraqiste rezervimin e tij si të regjistruar nga zyra."""

    source: BookingSource | None = None


class BookingExtraRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    extra_id: int
    quantity: int
    pricing: ExtraPricing
    unit_price: Decimal
    total: Decimal


class BookingRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    reference: str
    car_id: int
    status: BookingStatus
    pickup_at: datetime
    return_at: datetime
    pickup_location_id: int | None
    dropoff_location_id: int | None
    currency: str
    rental_days: int
    daily_price: Decimal
    base_price: Decimal
    discount: Decimal
    location_fees: Decimal
    extras_total: Decimal
    total_price: Decimal
    deposit: Decimal
    daily_km_limit: int | None
    extra_km_price: Decimal | None
    full_tank_price: Decimal | None
    extras: list[BookingExtraRead]


# ---------------------------------------------------------------- Katalogu i shtesave

ExtraCode = Annotated[str, Field(min_length=2, max_length=40, pattern=r"^[a-z0-9]+(_[a-z0-9]+)*$")]
MaxQuantity = Annotated[int, Field(ge=1, le=10)]


class ExtraCreate(BaseModel):
    code: ExtraCode  # p.sh. "child_seat", "gps", "full_insurance"
    name: TranslatedText
    description: TranslatedText | None = None
    pricing: ExtraPricing
    price: Money
    max_total: Money | None = None  # tavan për një rezervim; bosh = pa tavan
    max_quantity: MaxQuantity = 1
    sort_order: SortOrder = 0


class ExtraUpdate(PatchModel):
    NOT_NULL = frozenset(
        {"code", "name", "pricing", "price", "max_quantity", "sort_order", "is_active"}
    )

    code: ExtraCode | None = None
    name: TranslatedText | None = None
    description: TranslatedText | None = None
    pricing: ExtraPricing | None = None
    price: Money | None = None
    max_total: Money | None = None
    max_quantity: MaxQuantity | None = None
    sort_order: SortOrder | None = None
    is_active: bool | None = None


class ExtraRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    code: str
    name: Translated
    description: Translated | None
    pricing: ExtraPricing
    price: Decimal
    max_total: Decimal | None
    max_quantity: int
    sort_order: int
    is_active: bool


# ---------------------------------------------------------------- Administrimi i rezervimeve


class BookingFilters(BaseModel):
    """Filtrat e listës (query params)."""

    status: list[BookingStatus] = Field(default_factory=list)
    car_id: int | None = None
    customer_id: int | None = None
    assigned_staff_id: int | None = None  # rezervimet e një punonjësi
    unassigned: bool = False  # vetëm ato pa përgjegjës
    # Rezervimet që mbivendosen me [from_, to): p.sh. "kush merr/kthen makinë sot".
    from_: AwareDatetime | None = Field(default=None, alias="from")
    to: AwareDatetime | None = None
    q: str | None = Field(default=None, min_length=2, max_length=100)  # referencë, emër, email
    # Marrja / kthimi i planifikuar brenda [nga, deri): p.sh. "kush merr makinë sot".
    pickup_from: AwareDatetime | None = None
    pickup_to: AwareDatetime | None = None
    return_from: AwareDatetime | None = None
    return_to: AwareDatetime | None = None
    order: Literal["pickup_asc", "pickup_desc", "created_desc"] = "created_desc"
    limit: int = Field(default=50, ge=1, le=200)
    offset: int = Field(default=0, ge=0)


class CarSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    brand: str
    model: str
    plate: str


class BookingAdminRead(BookingRead):
    """Gjithçka për stafin: klienti, shoferi, shënimet, dorëzimi."""

    source: BookingSource
    created_at: datetime
    car: CarSummary
    customer: CustomerRead
    # Kontakti i dhënë për këtë rezervim (mund të ndryshojë nga ai i klientit).
    contact_name: str
    contact_phone: str
    language: str
    driver_name: str
    driver_birth_date: date
    driver_license_number: str
    driver_license_issued_on: date
    driver_license_country: str | None
    flight_number: str | None
    customer_notes: str | None
    internal_notes: str | None
    picked_up_at: datetime | None
    pickup_odometer_km: int | None
    pickup_fuel_level: int | None
    returned_at: datetime | None
    return_odometer_km: int | None
    return_fuel_level: int | None
    extra_km_charge: Decimal
    late_days: int
    late_fee: Decimal
    fuel_charge: Decimal
    extra_charges_total: Decimal  # paguhet në kthim, mbi total_price
    swaps: list["CarSwapRead"]
    cancelled_at: datetime | None
    cancellation_reason: str | None
    assigned_staff_id: int | None  # punonjësi përgjegjës në panel
    assigned_at: datetime | None


class BookingPage(BaseModel):
    items: list[BookingAdminRead]
    total: int
    limit: int
    offset: int


class CancelIn(BaseModel):
    reason: str = Field(min_length=2, max_length=255)


class HandoverIn(BaseModel):
    """Dorëzimi ose kthimi i makinës."""

    odometer_km: int = Field(ge=0)
    fuel_level: int = Field(ge=0, le=100)  # përqindje
    at: AwareDatetime | None = None  # bosh = tani


class ReturnIn(HandoverIn):
    """Kthimi: si dorëzimi, plus mundësia që stafi të falë tarifat."""

    waive_late_fee: bool = False
    waive_fuel_charge: bool = False


class RescheduleIn(BaseModel):
    pickup_at: AwareDatetime
    return_at: AwareDatetime

    @model_validator(mode="after")
    def check_order(self) -> "RescheduleIn":
        if self.return_at <= self.pickup_at:
            raise ValueError("Koha e kthimit duhet të jetë pas kohës së marrjes.")
        return self


class ChangeCarIn(BaseModel):
    car_id: int
    # false: klienti kërkon makinë tjetër -> çmimi, depozita, km sipas makinës së re.
    # true: kompania e zëvendëson (p.sh. upgrade falas) -> kushtet financiare mbeten.
    keep_price: bool = False


class SwapCarIn(BaseModel):
    """Ndërrim gjatë qerasë: kthimi i makinës aktuale + dorëzimi i së resë."""

    car_id: int
    reason: str = Field(min_length=2, max_length=255)  # p.sh. "Defekt motori"
    returned_odometer_km: int = Field(ge=0)
    returned_fuel_level: int = Field(ge=0, le=100)
    odometer_km: int = Field(ge=0)  # makina e re
    fuel_level: int = Field(ge=0, le=100)  # makina e re
    at: AwareDatetime | None = None  # bosh = tani


class CarSwapRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    from_car_id: int
    to_car_id: int
    swapped_at: datetime
    reason: str
    from_odometer_km: int
    from_fuel_level: int
    to_odometer_km: int
    to_fuel_level: int


class BookingNotesIn(BaseModel):
    internal_notes: str | None = Field(max_length=5000)
