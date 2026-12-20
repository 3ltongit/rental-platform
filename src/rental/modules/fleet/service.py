"""Logjika e biznesit për flotën. Përdoret njësoj nga web-i dhe nga API-ja."""

from collections.abc import Sequence
from typing import Protocol

from rental.core.exceptions import ConflictError, DomainError, NotFoundError
from rental.modules.fleet.models import Car, CarCategory, Location
from rental.modules.fleet.schemas import (
    KM_LIMIT_NEEDS_PRICE,
    CarCreate,
    CarUpdate,
    CategoryCreate,
    CategoryUpdate,
    LocationCreate,
    LocationUpdate,
)


class CarRepositoryProtocol(Protocol):
    async def get(self, car_id: int) -> Car | None: ...
    async def list_active(self) -> Sequence[Car]: ...
    async def list_all(self) -> Sequence[Car]: ...
    async def exists_plate(self, plate: str) -> bool: ...
    async def exists_vin(self, vin: str) -> bool: ...
    async def category_exists(self, category_id: int) -> bool: ...
    async def get_location(self, location_id: int) -> Location | None: ...
    async def save(self, car: Car) -> Car: ...


class FleetService:
    def __init__(self, repo: CarRepositoryProtocol) -> None:
        self.repo = repo

    async def list_cars(self) -> Sequence[Car]:
        return await self.repo.list_active()

    async def list_all_cars(self) -> Sequence[Car]:
        return await self.repo.list_all()

    async def get_any_car(self, car_id: int) -> Car:
        """Edhe e çaktivizuar (për panelin)."""
        car = await self.repo.get(car_id)
        if car is None:
            raise NotFoundError("Autovetura nuk u gjet.")
        return car

    async def get_car(self, car_id: int) -> Car:
        car = await self.repo.get(car_id)
        if car is None or not car.is_active:
            raise NotFoundError("Autovetura nuk u gjet.")
        return car

    async def get_location(self, location_id: int | None) -> Location | None:
        """Pikë aktive ose None kur s'është zgjedhur. Përdoret edhe nga rezervimet."""
        if location_id is None:
            return None
        location = await self.repo.get_location(location_id)
        if location is None or not location.is_active:
            raise NotFoundError("Pika e marrjes/dorëzimit nuk u gjet.")
        return location

    async def create_car(self, data: CarCreate) -> Car:
        await self._check_unique(plate=data.plate, vin=data.vin)
        if not await self.repo.category_exists(data.category_id):
            raise NotFoundError("Kategoria nuk u gjet.")
        await self.get_location(data.location_id)
        return await self.repo.save(Car(**data.model_dump(), is_active=True))

    async def update_car(self, car_id: int, data: CarUpdate) -> Car:
        """Admini: edhe makinat e çaktivizuara mund të ndryshohen (p.sh. riaktivizohen)."""
        car = await self.repo.get(car_id)
        if car is None:
            raise NotFoundError("Autovetura nuk u gjet.")
        changes = data.changes()

        await self._check_unique(
            plate=changes.get("plate") if changes.get("plate") != car.plate else None,
            vin=changes.get("vin") if changes.get("vin") != car.vin else None,
        )
        if "category_id" in changes and not await self.repo.category_exists(changes["category_id"]):
            raise NotFoundError("Kategoria nuk u gjet.")
        if "location_id" in changes:
            await self.get_location(changes["location_id"])
        # Kufiri i km kontrollohet mbi gjendjen e re të plotë, jo vetëm mbi fushat e dërguara.
        km_limit = changes.get("daily_km_limit", car.daily_km_limit)
        km_price = changes.get("extra_km_price", car.extra_km_price)
        if km_limit is not None and km_price is None:
            raise DomainError(KM_LIMIT_NEEDS_PRICE)

        for field, value in changes.items():
            setattr(car, field, value)
        # Rezervimet ekzistuese nuk preken: çmimi dhe depozita janë të ngrira te rezervimi.
        return await self.repo.save(car)

    async def record_odometer(self, car_id: int, km: int) -> None:
        """Përdoret nga rezervimet në dorëzim/kthim. Kilometrazhi vetëm rritet."""
        car = await self.repo.get(car_id)
        if car is None:
            raise NotFoundError("Autovetura nuk u gjet.")
        if car.odometer_km is None or km > car.odometer_km:
            car.odometer_km = km
            await self.repo.save(car)

    async def _check_unique(self, *, plate: str | None, vin: str | None) -> None:
        if plate and await self.repo.exists_plate(plate):
            raise ConflictError(f"Targa {plate} ekziston tashmë.")
        if vin and await self.repo.exists_vin(vin):
            raise ConflictError(f"VIN {vin} ekziston tashmë.")


class CategoryRepositoryProtocol(Protocol):
    async def get(self, category_id: int) -> CarCategory | None: ...
    async def list_active(self) -> Sequence[CarCategory]: ...
    async def list_all(self) -> Sequence[CarCategory]: ...
    async def exists_slug(self, slug: str) -> bool: ...
    async def save(self, category: CarCategory) -> CarCategory: ...


class CategoryService:
    def __init__(self, repo: CategoryRepositoryProtocol) -> None:
        self.repo = repo

    async def list_active(self) -> Sequence[CarCategory]:
        return await self.repo.list_active()

    async def list_all(self) -> Sequence[CarCategory]:
        return await self.repo.list_all()

    async def get(self, category_id: int) -> CarCategory:
        category = await self.repo.get(category_id)
        if category is None:
            raise NotFoundError("Kategoria nuk u gjet.")
        return category

    async def create(self, data: CategoryCreate) -> CarCategory:
        if await self.repo.exists_slug(data.slug):
            raise ConflictError(f"Kategoria me slug '{data.slug}' ekziston tashmë.")
        return await self.repo.save(CarCategory(**data.model_dump(), is_active=True))

    async def update(self, category_id: int, data: CategoryUpdate) -> CarCategory:
        category = await self.repo.get(category_id)
        if category is None:
            raise NotFoundError("Kategoria nuk u gjet.")
        changes = data.changes()
        new_slug = changes.get("slug")
        if new_slug and new_slug != category.slug and await self.repo.exists_slug(new_slug):
            raise ConflictError(f"Kategoria me slug '{new_slug}' ekziston tashmë.")
        for field, value in changes.items():
            setattr(category, field, value)
        return await self.repo.save(category)


class LocationRepositoryProtocol(Protocol):
    async def get(self, location_id: int) -> Location | None: ...
    async def list_active(self) -> Sequence[Location]: ...
    async def list_all(self) -> Sequence[Location]: ...
    async def save(self, location: Location) -> Location: ...


class LocationService:
    def __init__(self, repo: LocationRepositoryProtocol) -> None:
        self.repo = repo

    async def list_active(self) -> Sequence[Location]:
        return await self.repo.list_active()

    async def list_all(self) -> Sequence[Location]:
        return await self.repo.list_all()

    async def get(self, location_id: int) -> Location:
        location = await self.repo.get(location_id)
        if location is None:
            raise NotFoundError("Pika nuk u gjet.")
        return location

    async def create(self, data: LocationCreate) -> Location:
        return await self.repo.save(Location(**data.model_dump(), is_active=True))

    async def update(self, location_id: int, data: LocationUpdate) -> Location:
        location = await self.repo.get(location_id)
        if location is None:
            raise NotFoundError("Pika nuk u gjet.")
        for field, value in data.changes().items():
            setattr(location, field, value)
        return await self.repo.save(location)
