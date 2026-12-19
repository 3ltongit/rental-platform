"""JSON API për flotën (aplikacioni celular)."""

from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, File, Form, Request, UploadFile, status
from fastapi.exceptions import RequestValidationError
from pydantic import TypeAdapter, ValidationError

from rental.core.imaging import process_image_async
from rental.core.schemas import TranslatedText
from rental.core.security import AdminDep
from rental.core.storage import read_image
from rental.modules.fleet.deps import (
    CarImageServiceDep,
    CategoryServiceDep,
    FleetServiceDep,
    LocationServiceDep,
)
from rental.modules.fleet.schemas import (
    CarAdminRead,
    CarCreate,
    CarImageRead,
    CarImageUpdate,
    CarRead,
    CarUpdate,
    CategoryCreate,
    CategoryRead,
    CategoryUpdate,
    LocationCreate,
    LocationRead,
    LocationUpdate,
)

router = APIRouter(prefix="/cars", tags=["fleet"])


@router.get("", response_model=list[CarRead])
async def list_cars(service: FleetServiceDep) -> list[CarRead]:
    return [CarRead.model_validate(c) for c in await service.list_cars()]


@router.get("/{car_id}", response_model=CarRead)
async def get_car(car_id: int, service: FleetServiceDep) -> CarRead:
    return CarRead.model_validate(await service.get_car(car_id))


@router.post(
    "", response_model=CarAdminRead, status_code=status.HTTP_201_CREATED, dependencies=[AdminDep]
)
async def create_car(data: CarCreate, service: FleetServiceDep) -> CarAdminRead:
    return CarAdminRead.model_validate(await service.create_car(data))


@router.patch("/{car_id}", response_model=CarAdminRead, dependencies=[AdminDep])
async def update_car(car_id: int, data: CarUpdate, service: FleetServiceDep) -> CarAdminRead:
    return CarAdminRead.model_validate(await service.update_car(car_id, data))


# ---------------------------------------------------------------- Kategoritë

categories_router = APIRouter(prefix="/categories", tags=["fleet"])


@categories_router.get("", response_model=list[CategoryRead])
async def list_categories(service: CategoryServiceDep) -> list[CategoryRead]:
    return [CategoryRead.model_validate(c) for c in await service.list_active()]


@categories_router.post(
    "", response_model=CategoryRead, status_code=status.HTTP_201_CREATED, dependencies=[AdminDep]
)
async def create_category(data: CategoryCreate, service: CategoryServiceDep) -> CategoryRead:
    return CategoryRead.model_validate(await service.create(data))


@categories_router.patch("/{category_id}", response_model=CategoryRead, dependencies=[AdminDep])
async def update_category(
    category_id: int, data: CategoryUpdate, service: CategoryServiceDep
) -> CategoryRead:
    return CategoryRead.model_validate(await service.update(category_id, data))


# ---------------------------------------------------------------- Pikat

locations_router = APIRouter(prefix="/locations", tags=["fleet"])


@locations_router.get("", response_model=list[LocationRead])
async def list_locations(service: LocationServiceDep) -> list[LocationRead]:
    return [LocationRead.model_validate(loc) for loc in await service.list_active()]


@locations_router.post(
    "", response_model=LocationRead, status_code=status.HTTP_201_CREATED, dependencies=[AdminDep]
)
async def create_location(data: LocationCreate, service: LocationServiceDep) -> LocationRead:
    return LocationRead.model_validate(await service.create(data))


@locations_router.patch("/{location_id}", response_model=LocationRead, dependencies=[AdminDep])
async def update_location(
    location_id: int, data: LocationUpdate, service: LocationServiceDep
) -> LocationRead:
    return LocationRead.model_validate(await service.update(location_id, data))


# ---------------------------------------------------------------- Fotot e makinave


@router.post(
    "/{car_id}/images",
    response_model=CarImageRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[AdminDep],
)
async def upload_car_image(
    car_id: int,
    request: Request,
    service: CarImageServiceDep,
    file: Annotated[UploadFile, File(description="JPEG, PNG ose WebP")],
    alt: Annotated[
        str | None, Form(description='JSON, p.sh. {"sq": "Pamje para", "en": "Front view"}')
    ] = None,
    sort_order: Annotated[int | None, Form(ge=0, le=10_000)] = None,
) -> CarImageRead:
    max_bytes = request.app.state.settings.max_upload_mb * 1_000_000
    data, _ = await read_image(file, max_bytes)  # kontroll i shpejtë i llojit dhe madhësisë
    alt_text = _parse_alt(alt)
    processed = await process_image_async(data)  # zvogëlim + heqje EXIF -> WebP
    image = await service.add(car_id, processed, alt=alt_text, sort_order=sort_order)
    return CarImageRead.model_validate(image)


def _parse_alt(raw: str | None) -> dict[str, str] | None:
    if not raw:
        return None
    try:
        return _ALT_ADAPTER.validate_json(raw)
    except ValidationError as exc:
        raise RequestValidationError(
            [{**e, "loc": ("body", "alt", *e["loc"])} for e in exc.errors()]
        ) from exc


_ALT_ADAPTER: TypeAdapter[dict[str, str]] = TypeAdapter(TranslatedText)


@router.patch("/{car_id}/images/{image_id}", response_model=CarImageRead, dependencies=[AdminDep])
async def update_car_image(
    car_id: int, image_id: int, data: CarImageUpdate, service: CarImageServiceDep
) -> CarImageRead:
    return CarImageRead.model_validate(await service.update(car_id, image_id, data))


@router.delete(
    "/{car_id}/images/{image_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[AdminDep],
)
async def delete_car_image(
    car_id: int, image_id: int, service: CarImageServiceDep, background: BackgroundTasks
) -> None:
    # Skedarët fshihen pasi të jetë dërguar përgjigjja, pra pas commit-it.
    background.add_task(service.delete_files, await service.delete(car_id, image_id))
