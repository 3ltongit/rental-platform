from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from rental.core.exceptions import DomainError
from rental.modules.bookings.models import ExtraPricing
from rental.modules.bookings.pricing import Discount, calculate_price, extra_total, rental_days

T0 = datetime(2027, 6, 1, 10, 0, tzinfo=UTC)
WEEKLY = Discount(rate=Decimal("0.10"), min_days=7)


def test_price_for_three_days() -> None:
    price = calculate_price(Decimal("40"), T0, T0 + timedelta(days=3), discount=WEEKLY)
    assert (price.days, price.total) == (3, Decimal("120.00"))


def test_discount_rule_is_configurable() -> None:
    monthly = Discount.from_percent(Decimal("15"), min_days=30)
    week = calculate_price(Decimal("40"), T0, T0 + timedelta(days=7), discount=monthly)
    month = calculate_price(Decimal("40"), T0, T0 + timedelta(days=30), discount=monthly)
    assert (week.discount, month.discount, month.total) == (
        Decimal("0.00"),
        Decimal("180.00"),
        Decimal("1020.00"),
    )
    none = Discount.from_percent(Decimal(0), min_days=7)
    assert calculate_price(Decimal("40"), T0, T0 + timedelta(days=7), discount=none).discount == 0


def test_weekly_discount_applies_from_seven_days() -> None:
    price = calculate_price(Decimal("40"), T0, T0 + timedelta(days=7), discount=WEEKLY)
    assert (price.base_price, price.discount, price.total) == (
        Decimal("280.00"),
        Decimal("28.00"),
        Decimal("252.00"),
    )


def test_fees_and_extras_are_added() -> None:
    price = calculate_price(
        Decimal("40"),
        T0,
        T0 + timedelta(days=2),
        discount=WEEKLY,
        location_fees=Decimal("20"),
        extras_total=Decimal("10"),
    )
    assert price.total == Decimal("110.00")


@pytest.mark.parametrize(
    ("duration", "days"),
    [
        (timedelta(hours=3), 1),  # më pak se një ditë = 1 ditë
        (timedelta(days=1, minutes=59), 1),  # brenda tolerancës
        (timedelta(days=1, hours=1), 2),  # jashtë tolerancës
        (timedelta(days=3), 3),
    ],
)
def test_rental_days_counts_started_24h_periods(duration: timedelta, days: int) -> None:
    assert rental_days(T0, T0 + duration) == days


def test_return_before_pickup_is_rejected() -> None:
    with pytest.raises(DomainError):
        rental_days(T0, T0)


def test_per_day_extra_respects_max_total() -> None:
    total = extra_total(ExtraPricing.PER_DAY, Decimal("5"), 1, days=20, max_total=Decimal("50"))
    assert total == Decimal("50.00")


def test_per_booking_extra_ignores_days() -> None:
    total = extra_total(ExtraPricing.PER_BOOKING, Decimal("15"), 2, days=5, max_total=None)
    assert total == Decimal("30.00")
