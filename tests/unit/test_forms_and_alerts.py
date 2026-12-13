"""Formularët e panelit (të përshkruar si të dhëna) dhe paralajmërimet e flotës."""

from datetime import date
from decimal import Decimal

import pytest
from pydantic import ValidationError

from rental.core.forms import FormField, field_errors, parse_form, values_from, values_from_form
from rental.modules.fleet.alerts import car_alerts
from rental.modules.fleet.models import Car, Fuel
from rental.modules.fleet.schemas import CarUpdate, CategoryCreate

FIELDS = [
    FormField("name", "Emri", "translated", required=True),
    FormField("features", "Pajisjet", "list"),
    FormField("is_active", "Aktive", "checkbox"),
    FormField("deposit", "Depozita", "decimal"),
    FormField("color", "Ngjyra"),
]


def test_parse_form_handles_each_kind() -> None:
    form = {
        "name__sq": " Ekonomike ",
        "name__en": "",
        "features": "ac, bluetooth ,, gps",
        "is_active": "on",
        "deposit": "200",
        "color": "   ",
    }
    assert parse_form(FIELDS, form, ["sq", "en"]) == {
        "name": {"sq": "Ekonomike"},  # gjuhët bosh hiqen
        "features": ["ac", "bluetooth", "gps"],
        "is_active": True,
        "deposit": "200",
        "color": None,  # bosh -> None (skema vendos nëse lejohet)
    }


def test_unchecked_checkbox_and_empty_translation() -> None:
    data = parse_form(FIELDS, {"name__sq": ""}, ["sq"])
    assert (data["is_active"], data["name"], data["features"]) == (False, None, [])


def test_values_round_trip_for_redisplay() -> None:
    form = {"name__sq": "SUV", "features": "ac", "deposit": "x"}
    values = values_from_form(FIELDS, form, ["sq", "en"])
    assert values["name"] == {"sq": "SUV", "en": ""}
    assert (values["deposit"], values["is_active"]) == ("x", False)


def test_values_from_object() -> None:
    car = Car(features=["ac", "gps"], fuel=Fuel.DIESEL, deposit=Decimal("200.00"), is_active=True)
    values = values_from([*FIELDS, FormField("fuel", "Karburanti", "select")], car)
    assert (values["features"], values["fuel"], values["deposit"]) == (
        "ac, gps",
        "diesel",
        "200.00",
    )


def test_field_errors_point_to_fields_and_model_rules() -> None:
    with pytest.raises(ValidationError) as missing:
        CategoryCreate.model_validate({"name": None, "slug": "Me Hapesire"})
    errors = field_errors(missing.value)
    assert errors["name"] == "Kjo fushë është e detyrueshme."
    assert errors["slug"] == "Formati nuk është i saktë."

    with pytest.raises(ValidationError) as rule:
        CarUpdate.model_validate({"daily_price": None})
    assert "daily_price" in field_errors(rule.value)["__form__"]


# ---------------------------------------------------------------- Skadencat

TODAY = date(2027, 6, 1)


def test_alerts_for_expired_soon_and_far_documents() -> None:
    car = Car(
        insurance_expires_on=date(2027, 5, 20),  # skadoi
        inspection_expires_on=date(2027, 6, 15),  # për 14 ditë
        registration_expires_on=date(2028, 1, 1),  # larg
    )
    alerts = car_alerts(car, TODAY)
    assert [(a.text.split(":")[0], a.overdue) for a in alerts] == [
        ("Siguracioni", True),
        ("Kolaudimi", False),
    ]
    assert "14 ditë" in alerts[1].text


def test_service_alert_by_km() -> None:
    assert car_alerts(Car(odometer_km=49_700, next_service_km=50_000), TODAY)[0].overdue is False
    assert car_alerts(Car(odometer_km=50_100, next_service_km=50_000), TODAY)[0].overdue is True
    assert car_alerts(Car(odometer_km=40_000, next_service_km=50_000), TODAY) == []


def test_no_dates_no_alerts() -> None:
    assert car_alerts(Car(), TODAY) == []


@pytest.mark.parametrize(
    ("text", "slug"),
    [
        ("VW Golf 1.6 TDI", "vw-golf-1-6-tdi"),
        ("Škoda Fabia", "skoda-fabia"),
        ("Citroën C3", "citroen-c3"),
        ("Përzgjedhje Çelik", "perzgjedhje-celik"),
        ("  !!  ", "makine"),
    ],
)
def test_slugify(text: str, slug: str) -> None:
    from rental.modules.fleet.models import slugify

    assert slugify(text) == slug
