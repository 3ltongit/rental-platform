"""Vetëm këtu bëhen pyetjet për makinat. Shërbimi nuk shkruan SQL."""

from collections.abc import Sequence

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from rental.modules.fleet.models import Car, CarCategory, CarImage, Location


class CarRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(self, car_id: int) -> Car | None:
        return await self.session.get(Car, car_id)

    async def list_active(self) -> Sequence[Car]:
        result = await self.session.scalars(
            select(Car).where(Car.is_active.is_(True)).order_by(Car.daily_price)
        )
        return result.all()

    async def list_all(self) -> Sequence[Car]:
        """Edhe të çaktivizuarat (për panelin)."""
        result = await self.session.scalars(
            select(Car).order_by(Car.is_active.desc(), Car.brand, Car.model, Car.id)
        )
        return result.all()

    async def exists_plate(self, plate: str) -> bool:
        result = await self.session.scalar(select(Car.id).where(Car.plate == plate))
        return result is not None

    async def exists_vin(self, vin: str) -> bool:
        result = await self.session.scalar(select(Car.id).where(Car.vin == vin))
        return result is not None

    async def category_exists(self, category_id: int) -> bool:
        return await self.session.get(CarCategory, category_id) is not None

    async def get_location(self, location_id: int) -> Location | None:
        return await self.session.get(Location, location_id)

    async def save(self, car: Car) -> Car:
        self.session.add(car)
        await self.session.flush()
        # Një makinë e re s'i ka lidhjet të ngarkuara; leximi i tyre më vonë do të
        # provonte një query sinkron (MissingGreenlet në async). I ngarkojmë këtu.
        await self.session.refresh(car, attribute_names=["images", "category", "location"])
        return car


class CategoryRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(self, category_id: int) -> CarCategory | None:
        return await self.session.get(CarCategory, category_id)

    async def list_active(self) -> Sequence[CarCategory]:
        result = await self.session.scalars(
            select(CarCategory)
            .where(CarCategory.is_active.is_(True))
            .order_by(CarCategory.sort_order, CarCategory.id)
        )
        return result.all()

    async def list_all(self) -> Sequence[CarCategory]:
        result = await self.session.scalars(
            select(CarCategory).order_by(CarCategory.sort_order, CarCategory.id)
        )
        return result.all()

    async def exists_slug(self, slug: str) -> bool:
        result = await self.session.scalar(select(CarCategory.id).where(CarCategory.slug == slug))
        return result is not None

    async def save(self, category: CarCategory) -> CarCategory:
        self.session.add(category)
        await self.session.flush()
        return category


class LocationRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(self, location_id: int) -> Location | None:
        return await self.session.get(Location, location_id)

    async def list_active(self) -> Sequence[Location]:
        result = await self.session.scalars(
            select(Location)
            .where(Location.is_active.is_(True))
            .order_by(Location.sort_order, Location.id)
        )
        return result.all()

    async def list_all(self) -> Sequence[Location]:
        result = await self.session.scalars(
            select(Location).order_by(Location.sort_order, Location.id)
        )
        return result.all()

    async def save(self, location: Location) -> Location:
        self.session.add(location)
        await self.session.flush()
        return location


class CarImageRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def car_exists(self, car_id: int) -> bool:
        return await self.session.get(Car, car_id) is not None

    async def count(self, car_id: int) -> int:
        result = await self.session.scalar(
            select(func.count()).select_from(CarImage).where(CarImage.car_id == car_id)
        )
        return result or 0

    async def list_for_car(self, car_id: int) -> Sequence[CarImage]:
        result = await self.session.scalars(
            select(CarImage)
            .where(CarImage.car_id == car_id)
            .order_by(CarImage.sort_order, CarImage.id)
        )
        return result.all()

    async def get(self, car_id: int, image_id: int) -> CarImage | None:
        image = await self.session.get(CarImage, image_id)
        return image if image is not None and image.car_id == car_id else None

    async def save(self, image: CarImage) -> CarImage:
        self.session.add(image)
        await self.session.flush()
        return image

    async def delete(self, image: CarImage) -> None:
        await self.session.delete(image)
        await self.session.flush()
