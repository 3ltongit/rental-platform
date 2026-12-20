"""Paneli i adminit për flotën: makinat (me fotot), kategoritë dhe pikat."""

from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, File, Request, UploadFile, status
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from rental.core.database import SessionDep
from rental.core.exceptions import DomainError
from rental.core.forms import FormField, values_from
from rental.core.imaging import process_image_async
from rental.core.storage import read_image
from rental.core.templates import LABELS
from rental.modules.fleet.alerts import car_alerts
from rental.modules.fleet.deps import (
    CarImageServiceDep,
    CategoryServiceDep,
    FleetServiceDep,
    LocationServiceDep,
)
from rental.modules.fleet.models import Fuel, LocationKind, Transmission
from rental.modules.fleet.schemas import (
    CarCreate,
    CarUpdate,
    CategoryCreate,
    CategoryUpdate,
    LocationCreate,
    LocationUpdate,
)
from rental.modules.staff.auth import require_superuser
from rental.modules.staff.panel import form_page, register_crud, save_form
from rental.modules.staff.web import render_admin

router = APIRouter(
    prefix="/admin/flota",
    tags=["admin-web"],
    include_in_schema=False,
    dependencies=[Depends(require_superuser)],  # flota: vetëm superuseri
)


def _enum_options(enum: Any) -> list[tuple[str, str]]:
    return [(m.value, LABELS.get(m.value, m.value)) for m in enum]


def _today(request: Request) -> Any:
    return datetime.now(UTC).astimezone(request.app.state.settings.tz).date()


# ---------------------------------------------------------------- Përshkrimi i formularëve

BASIC, PRICE, RULES, INTERNAL = (
    "Të dhënat bazë",
    "Çmimi dhe kilometrat",
    "Rregullat e qerasë (bosh = sipas kategorisë)",
    "Të brendshme (s'i sheh klienti)",
)
ACTIVE = FormField("is_active", "Aktive (shfaqet dhe rezervohet)", "checkbox", wide=True)

CAR_FIELDS = [
    FormField("category_id", "Kategoria", "select", required=True, group=BASIC),
    FormField("location_id", "Pika ku ndodhet", "select", group=BASIC),
    FormField("brand", "Marka", required=True, group=BASIC),
    FormField("model", "Modeli", required=True, group=BASIC),
    FormField("year", "Viti", "number", required=True, group=BASIC, attrs={"min": "1990"}),
    FormField("engine", "Motori", group=BASIC, help="p.sh. 1.6 TDI"),
    FormField("color", "Ngjyra", group=BASIC),
    FormField(
        "transmission",
        "Transmisioni",
        "select",
        required=True,
        group=BASIC,
        options=_enum_options(Transmission),
    ),
    FormField(
        "fuel", "Karburanti", "select", required=True, group=BASIC, options=_enum_options(Fuel)
    ),
    FormField(
        "seats", "Vende", "number", required=True, group=BASIC, attrs={"min": "1", "max": "9"}
    ),
    FormField(
        "doors", "Dyer", "number", required=True, group=BASIC, attrs={"min": "2", "max": "6"}
    ),
    FormField("luggage", "Valixhe", "number", group=BASIC, attrs={"min": "0"}),
    FormField(
        "features",
        "Pajisjet",
        "list",
        group=BASIC,
        wide=True,
        help="Të ndara me presje, p.sh. ac, bluetooth, gps",
    ),
    FormField(
        "description", "Përshkrimi", "translated", group=BASIC, wide=True, attrs={"multiline": "1"}
    ),
    FormField("daily_price", "Çmimi ditor", "decimal", required=True, group=PRICE),
    FormField(
        "daily_km_limit", "Kufiri i km në ditë", "number", group=PRICE, help="Bosh = pa kufi"
    ),
    FormField("extra_km_price", "Çmimi për km shtesë", "decimal", group=PRICE),
    FormField(
        "full_tank_price",
        "Çmimi i rimbushjes së plotë",
        "decimal",
        group=PRICE,
        help="Bosh = karburanti s'faturohet",
    ),
    FormField("deposit", "Depozita", "decimal", group=RULES),
    FormField("min_driver_age", "Mosha minimale", "number", group=RULES),
    FormField("min_license_years", "Vite patentë minimum", "number", group=RULES),
    FormField("plate", "Targa", required=True, group=INTERNAL),
    FormField("vin", "VIN", group=INTERNAL, help="17 shenja"),
    FormField("odometer_km", "Kilometrazhi", "number", group=INTERNAL),
    FormField("insurance_expires_on", "Siguracioni skadon", "date", group=INTERNAL),
    FormField("inspection_expires_on", "Kolaudimi skadon", "date", group=INTERNAL),
    FormField("registration_expires_on", "Leja e qarkullimit skadon", "date", group=INTERNAL),
    FormField("next_service_on", "Servisi i radhës (data)", "date", group=INTERNAL),
    FormField("next_service_km", "Servisi i radhës (km)", "number", group=INTERNAL),
    FormField("internal_notes", "Shënime", "textarea", group=INTERNAL, wide=True),
]
CAR_DEFAULTS = {
    "seats": "5",
    "doors": "5",
    "year": str(datetime.now(UTC).year),
    "transmission": "manual",
    "fuel": "diesel",
}

CATEGORY_FIELDS = [
    FormField("name", "Emri", "translated", required=True),
    FormField(
        "slug",
        "Slug (për URL)",
        required=True,
        help="Shkronja të vogla, numra dhe vizë, p.sh. ekonomike, suv-7-vende",
    ),
    FormField("description", "Përshkrimi", "translated", wide=True, attrs={"multiline": "1"}),
    FormField("deposit", "Depozita", "decimal", required=True),
    FormField("min_driver_age", "Mosha minimale e shoferit", "number", required=True),
    FormField("min_license_years", "Vite patentë minimum", "number", required=True),
    FormField("sort_order", "Renditja", "number", required=True, help="Më i vogli del i pari"),
]
CATEGORY_DEFAULTS = {
    "deposit": "0",
    "min_driver_age": "21",
    "min_license_years": "1",
    "sort_order": "0",
}

LOCATION_FIELDS = [
    FormField("name", "Emri", "translated", required=True),
    FormField("kind", "Lloji", "select", required=True, options=_enum_options(LocationKind)),
    FormField("city", "Qyteti", required=True),
    FormField("address", "Adresa"),
    FormField("phone", "Telefoni"),
    FormField(
        "google_maps_url", "Linku i Google Maps", wide=True, help="Duhet të fillojë me https://"
    ),
    FormField(
        "instructions",
        "Udhëzime për klientin",
        "translated",
        wide=True,
        attrs={"multiline": "1"},
        help="p.sh. Na gjeni te dalja e mbërritjeve",
    ),
    FormField("fee", "Tarifa e pikës", "decimal", required=True),
    FormField("sort_order", "Renditja", "number", required=True),
]
LOCATION_DEFAULTS = {"kind": "office", "fee": "0", "sort_order": "0"}


def _with_active(fields: list[FormField]) -> list[FormField]:
    return [*fields, replace(ACTIVE, group=fields[0].group)]


# ---------------------------------------------------------------- Makinat


@router.get("", response_class=HTMLResponse)
async def cars(request: Request, fleet: FleetServiceDep) -> HTMLResponse:
    today = _today(request)
    items = [(car, car_alerts(car, today)) for car in await fleet.list_all_cars()]
    return render_admin(request, "admin/fleet/cars.html", {"cars": items, "tab": "cars"})


async def _car_options(
    categories: CategoryServiceDep, locations: LocationServiceDep
) -> dict[str, Any]:
    return {
        "category_id": [
            (str(c.id), c.name.get("sq") or next(iter(c.name.values())))
            for c in await categories.list_all()
        ],
        "location_id": [("", "—")]
        + [
            (str(loc.id), f"{next(iter(loc.name.values()))}, {loc.city}")
            for loc in await locations.list_all()
        ],
    }


@router.get("/makina/e-re", response_class=HTMLResponse)
async def new_car(
    request: Request, categories: CategoryServiceDep, locations: LocationServiceDep
) -> HTMLResponse:
    options = await _car_options(categories, locations)
    if not options["category_id"]:
        return render_admin(request, "admin/fleet/need_category.html", {"tab": "cars"})
    return form_page(
        request,
        title="Autoveturë e re",
        back_url="/admin/flota",
        fields=CAR_FIELDS,
        values=CAR_DEFAULTS,
        options=options,
        extra={"tab": "cars"},
    )


@router.post("/makina/e-re")
async def create_car(
    request: Request,
    session: SessionDep,
    fleet: FleetServiceDep,
    categories: CategoryServiceDep,
    locations: LocationServiceDep,
) -> Response:
    options = await _car_options(categories, locations)
    return await save_form(
        request,
        session,
        fields=CAR_FIELDS,
        schema=CarCreate,
        save=fleet.create_car,
        success_url="/admin/flota?ruajtur=1",
        render_again=lambda values, errors, code: form_page(
            request,
            title="Autoveturë e re",
            back_url="/admin/flota",
            fields=CAR_FIELDS,
            values=values,
            errors=errors,
            options=options,
            extra={"tab": "cars"},
            status_code=code,
        ),
    )


def _car_page(
    request: Request,
    car: Any,
    options: dict[str, Any],
    *,
    photo_error: str | None = None,
    **kwargs: Any,
) -> HTMLResponse:
    fields = _with_active(CAR_FIELDS)
    return form_page(
        request,
        title=f"{car.brand} {car.model} · {car.plate}",
        back_url="/admin/flota",
        fields=fields,
        options=options,
        extra={
            "tab": "cars",
            "car": car,
            "alerts": car_alerts(car, _today(request)),
            "after_form": "admin/fleet/_car_images.html",
            "photo_error": photo_error,  # ngarkimi i fotos dështoi (shih upload_car_photo)
        },
        **kwargs,
    )


@router.get("/makina/{car_id}", response_class=HTMLResponse)
async def edit_car(
    request: Request,
    car_id: int,
    fleet: FleetServiceDep,
    categories: CategoryServiceDep,
    locations: LocationServiceDep,
) -> HTMLResponse:
    car = await fleet.get_any_car(car_id)
    options = await _car_options(categories, locations)
    values = values_from(_with_active(CAR_FIELDS), car)
    return _car_page(request, car, options, values=values)


@router.post("/makina/{car_id}")
async def update_car(
    request: Request,
    car_id: int,
    session: SessionDep,
    fleet: FleetServiceDep,
    categories: CategoryServiceDep,
    locations: LocationServiceDep,
) -> Response:
    await fleet.get_any_car(car_id)  # 404 nëse s'ekziston
    options = await _car_options(categories, locations)

    async def save(data: CarUpdate) -> object:
        return await fleet.update_car(car_id, data)

    async def render_again(values: Any, errors: Any, code: int) -> Response:
        fresh = await fleet.get_any_car(car_id)  # rilexuar pas rollback-ut
        return _car_page(request, fresh, options, values=values, errors=errors, status_code=code)

    return await save_form(
        request,
        session,
        fields=_with_active(CAR_FIELDS),
        schema=CarUpdate,
        save=save,
        success_url=f"/admin/flota/makina/{car_id}?ruajtur=1",
        render_again=render_again,
    )


# ---------------------------------------------------------------- Fotot e makinës


@router.post("/makina/{car_id}/fotot")
async def upload_car_photo(
    request: Request,
    car_id: int,
    images: CarImageServiceDep,
    session: SessionDep,
    fleet: FleetServiceDep,
    categories: CategoryServiceDep,
    locations: LocationServiceDep,
    file: UploadFile = File(...),
) -> Response:
    try:
        data, _ = await read_image(file, request.app.state.settings.max_upload_mb * 1_000_000)
        await images.add(car_id, await process_image_async(data), alt=None, sort_order=None)
    except DomainError as exc:
        await session.rollback()
        # Faqja shfaqet direkt me gabimin. Më parë mesazhi kalonte në URL (?foto_gabim=...),
        # kështu që kushdo mund të ndërtonte një lidhje që shfaqte tekst arbitrar në panel.
        car = await fleet.get_any_car(car_id)
        options = await _car_options(categories, locations)
        values = values_from(_with_active(CAR_FIELDS), car)
        return _car_page(
            request,
            car,
            options,
            values=values,
            photo_error=exc.message,
            status_code=exc.status_code,
        )
    return RedirectResponse(
        f"/admin/flota/makina/{car_id}#fotot", status_code=status.HTTP_303_SEE_OTHER
    )


@router.post("/makina/{car_id}/fotot/{image_id}/kryesore")
async def main_car_photo(car_id: int, image_id: int, images: CarImageServiceDep) -> Response:
    await images.set_main(car_id, image_id)
    return RedirectResponse(
        f"/admin/flota/makina/{car_id}#fotot", status_code=status.HTTP_303_SEE_OTHER
    )


@router.post("/makina/{car_id}/fotot/{image_id}/fshi")
async def delete_car_photo(
    car_id: int, image_id: int, images: CarImageServiceDep, background: BackgroundTasks
) -> Response:
    # Skedarët fshihen pasi të jetë dërguar përgjigjja, pra pas commit-it.
    background.add_task(images.delete_files, await images.delete(car_id, image_id))
    return RedirectResponse(
        f"/admin/flota/makina/{car_id}#fotot", status_code=status.HTTP_303_SEE_OTHER
    )


# ---------------------------------------------------------------- Kategoritë dhe pikat


def _first_name(item: Any) -> str:
    return str(item.name.get("sq") or next(iter(item.name.values())))


register_crud(
    router,
    base="/admin/flota",
    path="kategorite",
    tab="categories",
    title_new="Kategori e re",
    list_template="admin/fleet/categories.html",
    fields=CATEGORY_FIELDS,
    defaults=CATEGORY_DEFAULTS,
    create_schema=CategoryCreate,
    update_schema=CategoryUpdate,
    service_dep=CategoryServiceDep,
    title_of=lambda c: f"Kategoria: {_first_name(c)}",
)
register_crud(
    router,
    base="/admin/flota",
    path="pikat",
    tab="locations",
    title_new="Pikë e re",
    list_template="admin/fleet/locations.html",
    fields=LOCATION_FIELDS,
    defaults=LOCATION_DEFAULTS,
    create_schema=LocationCreate,
    update_schema=LocationUpdate,
    service_dep=LocationServiceDep,
    title_of=lambda loc: f"Pika: {_first_name(loc)}",
)
