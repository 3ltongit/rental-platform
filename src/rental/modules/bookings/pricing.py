"""Llogaritja e çmimit: funksione të pastra, pa databazë -> të lehta për t'u testuar."""

import math
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from rental.core.exceptions import DomainError
from rental.modules.bookings.models import ExtraPricing

DAY = timedelta(hours=24)
# Vonesë e falur në kthim: 10:00 -> 10:59 të nesërmen numërohet ende 1 ditë.
GRACE_PERIOD = timedelta(minutes=59)
CENT = Decimal("0.01")


def _money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def rental_days(pickup_at: datetime, return_at: datetime) -> int:
    """Numri i periudhave 24-orëshe (të nisura), me tolerancën e vonesës."""
    duration = return_at - pickup_at
    if duration <= timedelta(0):
        raise DomainError("Koha e kthimit duhet të jetë pas kohës së marrjes.")
    return max(1, math.ceil((duration - GRACE_PERIOD) / DAY))


def extra_total(
    pricing: ExtraPricing, unit_price: Decimal, quantity: int, days: int, max_total: Decimal | None
) -> Decimal:
    total = unit_price * quantity * (days if pricing is ExtraPricing.PER_DAY else 1)
    if max_total is not None:
        total = min(total, max_total * quantity)
    return _money(total)


@dataclass(frozen=True)
class Discount:
    """Zbritja për qera të gjata: `rate` (0.10 = 10%) nga `min_days` ditë e lart.

    Vjen nga konfigurimi i klientit (RENTAL_LONG_RENTAL_DISCOUNT_*) dhe ngrihet te
    rezervimi, si çmimet e tjera: ndryshimi i rregullit s'prek rezervimet ekzistuese.
    """

    rate: Decimal
    min_days: int

    @classmethod
    def from_percent(cls, percent: Decimal, min_days: int) -> "Discount":
        return cls(rate=percent / 100, min_days=min_days)

    def amount(self, base_price: Decimal, days: int) -> Decimal:
        if self.rate <= 0 or days < self.min_days:
            return Decimal("0.00")
        return _money(base_price * self.rate)


@dataclass(frozen=True)
class PriceBreakdown:
    days: int
    base_price: Decimal
    discount: Decimal
    location_fees: Decimal
    extras_total: Decimal

    @property
    def total(self) -> Decimal:
        return self.base_price - self.discount + self.location_fees + self.extras_total


def calculate_price(
    daily_price: Decimal,
    pickup_at: datetime,
    return_at: datetime,
    *,
    discount: Discount,
    location_fees: Decimal = Decimal(0),
    extras_total: Decimal = Decimal(0),
) -> PriceBreakdown:
    days = rental_days(pickup_at, return_at)
    base = _money(daily_price * days)
    return PriceBreakdown(
        days=days,
        base_price=base,
        discount=discount.amount(base, days),
        location_fees=_money(location_fees),
        extras_total=_money(extras_total),
    )


def extra_km_charge(
    driven_km: int, daily_km_limit: int | None, days: int, extra_km_price: Decimal | None
) -> Decimal:
    """Tarifa për km mbi kufirin. Pa kufi (ose pa çmim) -> 0."""
    if daily_km_limit is None or extra_km_price is None:
        return Decimal("0.00")
    extra_km = max(0, driven_km - daily_km_limit * days)
    return _money(extra_km * extra_km_price)


@dataclass(frozen=True)
class LateReturn:
    days: int
    fee: Decimal


def late_return_fee(scheduled: datetime, returned: datetime, daily_price: Decimal) -> LateReturn:
    """Çdo periudhë 24-orëshe e nisur pas tolerancës = një ditë me çmimin ditor (pa zbritje)."""
    late = returned - scheduled - GRACE_PERIOD
    if late <= timedelta(0):
        return LateReturn(days=0, fee=Decimal("0.00"))
    days = math.ceil(late / DAY)
    return LateReturn(days=days, fee=_money(daily_price * days))


def fuel_charge(pickup_level: int, return_level: int, full_tank_price: Decimal | None) -> Decimal:
    """Përqindja që mungon x çmimi i rimbushjes së plotë. Më shumë karburant -> 0 (s'kthehet)."""
    if full_tank_price is None:
        return Decimal("0.00")
    missing = max(0, pickup_level - return_level)
    return _money(full_tank_price * missing / 100)
