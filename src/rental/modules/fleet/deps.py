from typing import Annotated

from fastapi import Depends, Request

from rental.core.database import SessionDep
from rental.core.storage import MediaStorage
from rental.modules.fleet.images import CarImageService
from rental.modules.fleet.repository import (
    CarImageRepository,
    CarRepository,
    CategoryRepository,
    LocationRepository,
)
from rental.modules.fleet.service import CategoryService, FleetService, LocationService


def get_fleet_service(session: SessionDep) -> FleetService:
    return FleetService(CarRepository(session))


def get_category_service(session: SessionDep) -> CategoryService:
    return CategoryService(CategoryRepository(session))


def get_location_service(session: SessionDep) -> LocationService:
    return LocationService(LocationRepository(session))


FleetServiceDep = Annotated[FleetService, Depends(get_fleet_service)]
CategoryServiceDep = Annotated[CategoryService, Depends(get_category_service)]
LocationServiceDep = Annotated[LocationService, Depends(get_location_service)]


def get_car_image_service(request: Request, session: SessionDep) -> CarImageService:
    return CarImageService(
        CarImageRepository(session), MediaStorage(request.app.state.settings.media_dir)
    )


CarImageServiceDep = Annotated[CarImageService, Depends(get_car_image_service)]
