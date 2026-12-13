"""PATCH për makinat - me repository të rremë."""

from decimal import Decimal
from typing import Any

import pytest
from pydantic import ValidationError

from rental.core.exceptions import ConflictError, DomainError, NotFoundError
from rental.modules.fleet.models import Car, CarCategory, Fuel, Location, Transmission
from rental.modules.fleet.schemas import CarAdminRead, CarCreate, CarUpdate
from rental.modules.fleet.service import FleetService
from tests.unit.fakes import FakeCarRepository


def _create(plate: str = "AA 123 BB", **extra: Any) -> CarCreate:
    return CarCreate.model_validate(
        {
            "category_id": 1,
            "plate": plate,
            "brand": "Toyota",
            "model": "Yaris",
            "year": 2023,
            "transmission": Transmission.AUTOMATIC,
            "fuel": Fuel.HYBRID,
            "daily_price": "35",
        }
        | extra
    )


async def _service_with_car(**extra: Any) -> tuple[FleetService, Car]:
    repo = FakeCarRepository()
    repo.category_ids.add(2)
    repo.locations[1] = Location(id=1, name={"sq": "Zyra"}, is_active=True)
    repo.locations[2] = Location(id=2, name={"sq": "E mbyllur"}, is_active=False)
    service = FleetService(repo)
    return service, await service.create_car(_create(**extra))


async def test_patch_without_plate_works() -> None:
    # Rast i zakonshëm: ndryshohet vetëm çmimi.
    service, car = await _service_with_car()
    await service.update_car(car.id, CarUpdate(daily_price=Decimal("40")))
    assert (car.daily_price, car.plate) == (Decimal("40"), "AA123BB")


async def test_patch_changes_only_sent_fields() -> None:
    service, car = await _service_with_car(color="E bardhë")
    await service.update_car(car.id, CarUpdate.model_validate({"odometer_km": 52000}))
    assert (car.odometer_km, car.color) == (52000, "E bardhë")


async def test_patch_can_clear_optional_field() -> None:
    service, car = await _service_with_car(color="E bardhë")
    await service.update_car(car.id, CarUpdate.model_validate({"color": None}))
    assert car.color is None


def test_patch_cannot_null_required_field() -> None:
    with pytest.raises(ValidationError, match="daily_price"):
        CarUpdate.model_validate({"daily_price": None})


async def test_plate_is_normalised_on_patch() -> None:
    service, car = await _service_with_car()
    await service.update_car(car.id, CarUpdate.model_validate({"plate": "bb 456 cc"}))
    assert car.plate == "BB456CC"


async def test_same_plate_is_not_a_conflict() -> None:
    service, car = await _service_with_car()
    await service.update_car(car.id, CarUpdate.model_validate({"plate": "aa123bb"}))
    assert car.plate == "AA123BB"


async def test_plate_of_another_car_is_rejected() -> None:
    service, car = await _service_with_car()
    await service.create_car(_create("BB 456 CC"))
    with pytest.raises(ConflictError):
        await service.update_car(car.id, CarUpdate.model_validate({"plate": "BB456CC"}))


async def test_duplicate_vin_is_rejected_on_create() -> None:
    service, _ = await _service_with_car(vin="wvwzzz1jzxw000001")
    with pytest.raises(ConflictError, match="VIN"):
        await service.create_car(_create("CC 789 DD", vin="WVWZZZ1JZXW000001"))


async def test_unknown_category_is_rejected() -> None:
    service, car = await _service_with_car()
    with pytest.raises(NotFoundError):
        await service.update_car(car.id, CarUpdate(category_id=99))


async def test_category_can_be_changed() -> None:
    service, car = await _service_with_car()
    await service.update_car(car.id, CarUpdate(category_id=2))
    assert car.category_id == 2


async def test_inactive_location_is_rejected() -> None:
    service, car = await _service_with_car()
    with pytest.raises(NotFoundError):
        await service.update_car(car.id, CarUpdate(location_id=2))


async def test_km_limit_without_price_is_rejected_on_merged_state() -> None:
    service, car = await _service_with_car()
    with pytest.raises(DomainError, match="km"):
        await service.update_car(car.id, CarUpdate(daily_km_limit=200))


async def test_km_limit_with_existing_price_is_accepted() -> None:
    service, car = await _service_with_car(daily_km_limit=200, extra_km_price="0.20")
    await service.update_car(car.id, CarUpdate(daily_km_limit=300))
    assert (car.daily_km_limit, car.extra_km_price) == (300, Decimal("0.20"))


async def test_removing_km_price_while_limit_exists_is_rejected() -> None:
    service, car = await _service_with_car(daily_km_limit=200, extra_km_price="0.20")
    with pytest.raises(DomainError):
        await service.update_car(car.id, CarUpdate.model_validate({"extra_km_price": None}))


async def test_inactive_car_can_be_reactivated() -> None:
    service, car = await _service_with_car()
    await service.update_car(car.id, CarUpdate(is_active=False))
    with pytest.raises(NotFoundError):
        await service.get_car(car.id)  # publiku nuk e sheh më
    await service.update_car(car.id, CarUpdate(is_active=True))
    assert (await service.get_car(car.id)) is car


async def test_missing_car_raises_not_found() -> None:
    service, _ = await _service_with_car()
    with pytest.raises(NotFoundError):
        await service.update_car(99, CarUpdate(seats=7))


async def test_admin_read_shows_internal_fields() -> None:
    _, car = await _service_with_car(vin="WVWZZZ1JZXW000001")
    car.category = CarCategory(deposit=Decimal("200"), min_driver_age=21, min_license_years=1)
    car.images = []
    data = CarAdminRead.model_validate(car).model_dump()
    assert (data["plate"], data["vin"]) == ("AA123BB", "WVWZZZ1JZXW000001")
    assert data["deposit"] is None  # vlera e ruajtur, jo ajo e kategorisë
