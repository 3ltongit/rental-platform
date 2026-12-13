"""Shërbimi testohet me një repository të rremë - pa databazë."""

from decimal import Decimal

import pytest

from rental.core.exceptions import ConflictError, NotFoundError
from rental.modules.fleet.models import Car, CarCategory, Fuel, Transmission
from rental.modules.fleet.schemas import CarCreate, CarRead
from rental.modules.fleet.service import FleetService
from tests.unit.fakes import FakeCarRepository


def _car_data(plate: str = "AA 123 BB") -> CarCreate:
    return CarCreate(
        category_id=1,
        plate=plate,
        brand="Toyota",
        model="Yaris",
        year=2023,
        transmission=Transmission.AUTOMATIC,
        fuel=Fuel.HYBRID,
        daily_price=Decimal("35.00"),
    )


async def test_create_car_normalizes_plate() -> None:
    service = FleetService(FakeCarRepository())
    car = await service.create_car(_car_data())
    assert car.plate == "AA123BB"


async def test_duplicate_plate_is_rejected() -> None:
    service = FleetService(FakeCarRepository())
    await service.create_car(_car_data())
    with pytest.raises(ConflictError):
        await service.create_car(_car_data("aa123bb"))


async def test_missing_car_raises_not_found() -> None:
    with pytest.raises(NotFoundError):
        await FleetService(FakeCarRepository()).get_car(99)


async def test_unknown_category_is_rejected() -> None:
    data = _car_data().model_copy(update={"category_id": 7})
    with pytest.raises(NotFoundError):
        await FleetService(FakeCarRepository()).create_car(data)


async def test_unknown_location_is_rejected() -> None:
    data = _car_data().model_copy(update={"location_id": 3})
    with pytest.raises(NotFoundError):
        await FleetService(FakeCarRepository()).create_car(data)


@pytest.mark.parametrize("fuel", [Fuel.LPG, Fuel.PETROL_LPG])
async def test_lpg_cars_can_be_created(fuel: Fuel) -> None:
    data = _car_data().model_copy(update={"fuel": fuel})
    car = await FleetService(FakeCarRepository()).create_car(data)
    assert car.fuel == fuel


def _car_with_category(**overrides: object) -> Car:
    category = CarCategory(
        name={"sq": "Ekonomike"},
        slug="ekonomike",
        deposit=Decimal("200"),
        min_driver_age=21,
        min_license_years=1,
    )
    car = Car(
        id=1,
        category=category,
        category_id=1,
        plate="AA123BB",
        vin="WVWZZZ1JZXW000001",
        brand="Toyota",
        model="Yaris",
        year=2023,
        seats=5,
        doors=5,
        features=["ac"],
        transmission=Transmission.AUTOMATIC,
        fuel=Fuel.HYBRID,
        daily_price=Decimal("35"),
        is_active=True,
        images=[],
    )
    for key, value in overrides.items():
        setattr(car, key, value)
    return car


def test_car_uses_category_rules_by_default() -> None:
    read = CarRead.model_validate(_car_with_category())
    assert (read.deposit, read.min_driver_age) == (Decimal("200"), 21)


def test_car_can_override_category_rules() -> None:
    read = CarRead.model_validate(_car_with_category(deposit=Decimal("1000"), min_driver_age=25))
    assert (read.deposit, read.min_driver_age) == (Decimal("1000"), 25)


def test_public_car_hides_internal_data() -> None:
    data = CarRead.model_validate(_car_with_category()).model_dump()
    assert "plate" not in data
    assert "vin" not in data


def test_km_limit_requires_price() -> None:
    with pytest.raises(ValueError, match="km"):
        CarCreate.model_validate(_car_data().model_dump() | {"daily_km_limit": 200})
