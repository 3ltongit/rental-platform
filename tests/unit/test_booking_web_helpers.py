"""Ndihmësit e faqeve publike të rezervimit (bookings/web.py), pa databazë."""

from datetime import UTC, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from pydantic import BaseModel, Field, ValidationError
from starlette.datastructures import FormData

from rental.modules.bookings.models import Extra, ExtraPricing
from rental.modules.bookings.web import (
    _extra_choices,
    _field_errors,
    _human_message,
    _optional_id,
    _period,
)

TZ = ZoneInfo("Europe/Tirane")
NOW = datetime(2027, 6, 1, 8, 0, tzinfo=UTC)


# ---------------------------------------------------------------- Datat e kërkimit


def test_period_without_dates_is_not_an_error() -> None:
    period = _period("", "", TZ, NOW)
    assert (period.valid, period.error) == (False, None)


def test_valid_period_is_read_in_the_company_timezone() -> None:
    period = _period("2027-06-02T10:00", "2027-06-05T10:00", TZ, NOW)
    assert period.valid
    assert period.pickup_at == datetime(2027, 6, 2, 10, 0, tzinfo=TZ)


@pytest.mark.parametrize(
    ("nga", "deri", "error"),
    [
        ("dje", "2027-06-05T10:00", "Datat nuk janë të vlefshme."),
        ("2027-06-05T10:00", "2027-06-02T10:00", "Koha e kthimit duhet të jetë pas"),
        ("2027-05-01T10:00", "2027-05-03T10:00", "nuk mund të jetë në të kaluarën"),
        # Me offset: replace() do e ndërronte në heshtje në orën e Tiranës.
        ("2027-06-02T10:00+05:00", "2027-06-05T10:00", "Datat nuk janë të vlefshme."),
    ],
)
def test_invalid_periods_explain_why(nga: str, deri: str, error: str) -> None:
    period = _period(nga, deri, TZ, NOW)
    assert not period.valid
    assert period.error is not None and error in period.error


# ---------------------------------------------------------------- Shtesat dhe ID-të


def _extra(extra_id: int) -> Extra:
    return Extra(
        id=extra_id,
        code=f"e{extra_id}",
        name={"sq": "Shtesë"},
        pricing=ExtraPricing.PER_DAY,
        price=Decimal("5"),
        max_quantity=3,
        is_active=True,
    )


def test_extra_choices_skip_zero_empty_and_garbage() -> None:
    form = FormData([("extra_1", "2"), ("extra_2", "0"), ("extra_3", "abc"), ("extra_4", "")])
    extras = [_extra(i) for i in (1, 2, 3, 4, 5)]  # 5: s'është në formular
    choices = _extra_choices(form, extras)
    assert [(c.extra_id, c.quantity) for c in choices] == [(1, 2)]


@pytest.mark.parametrize(("value", "expected"), [("7", 7), ("", None), ("x7", None), (None, None)])
def test_optional_id(value: object, expected: int | None) -> None:
    assert _optional_id(value) == expected


# ---------------------------------------------------------------- Mesazhet e validimit


class _Sample(BaseModel):
    name: str = Field(min_length=2, max_length=5)


@pytest.mark.parametrize(
    ("error", "message"),
    [
        ({"type": "missing"}, "Kjo fushë është e detyrueshme."),
        ({"type": "string_too_short", "input": ""}, "Kjo fushë është e detyrueshme."),
        ({"type": "string_too_short", "input": "a"}, "Teksti është shumë i shkurtër."),
        ({"type": "string_too_long", "input": "abcdef"}, "Teksti është shumë i gjatë."),
        ({"type": "date_from_datetime_parsing"}, "Data nuk është e vlefshme."),
        (
            {"type": "value_error", "msg": "value is not a valid email address"},
            "Email-i nuk është i vlefshëm.",
        ),
        ({"type": "value_error", "msg": "Value error, Diçka tjetër."}, "Diçka tjetër."),
        ({"type": "int_parsing"}, "Vlerë e pavlefshme."),
    ],
)
def test_human_message(error: dict[str, str], message: str) -> None:
    assert _human_message(error) == message


def test_field_errors_map_to_form_fields_and_keep_the_first() -> None:
    with pytest.raises(ValidationError) as exc:
        _Sample.model_validate({"name": "abcdefgh"})
    assert _field_errors(exc.value) == {"form": "Teksti është shumë i gjatë."}
