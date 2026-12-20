"""Faqet publike: kërkimi i makinave sipas datave dhe rezervimi (HTML + HTMX).

Rrjedha:
    /makinat?nga=..&deri=..     lista; me data: vetëm makinat e lira + çmimi total
    /rezervo/{car_id}           formulari i rezervimit
    POST /rezervo/{id}/cmimi    çmimi live (HTMX, në çdo ndryshim të formularit)
    POST /rezervo/{id}          krijimi -> faqja e konfirmimit (pa URL të veçantë:
                                referenca s'duhet të mjaftojë për të parë të dhënat)
"""

import re
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from pydantic import ValidationError
from starlette.datastructures import FormData

from rental.core import clock
from rental.core.exceptions import DomainError, NotFoundError
from rental.core.i18n import localized_path, request_lang, translate_error
from rental.core.templates import is_htmx
from rental.modules.bookings.deps import (
    BookingServiceDep,
    ExtraServiceDep,
    booking_challenge,
    booking_rate_slot,
    check_booking_proof,
)
from rental.modules.bookings.models import BookingSource, Extra
from rental.modules.bookings.pricing import calculate_price
from rental.modules.bookings.schemas import BookingCreate, ExtraChoice
from rental.modules.fleet.deps import CategoryServiceDep, LocationServiceDep
from rental.modules.fleet.models import Car

router = APIRouter(tags=["web"], include_in_schema=False)

# Fushat e BookingCreate -> emrat e fushave në formular (për mesazhet e gabimeve).
_FIELD_NAMES = {
    ("pickup_at",): "nga",
    ("return_at",): "deri",
    ("customer", "email"): "email",
    ("customer", "full_name"): "full_name",
    ("driver", "full_name"): "full_name",
    ("customer", "phone"): "phone",
    ("driver", "birth_date"): "birth_date",
    ("driver", "license_number"): "license_number",
    ("driver", "license_issued_on"): "license_issued_on",
    ("flight_number",): "flight_number",
    ("notes",): "notes",
}
HONEYPOT = "website"  # fushë e fshehur: e plotësojnë vetëm botët
POW_FIELD = "pow"  # zgjidhja e sfidës (static/js/pow.js), shih core/pow.py


@dataclass
class Period:
    """Datat e zgjedhura në faqe, si tekst (për formularin) dhe si kohë me zonë."""

    nga: str = ""
    deri: str = ""
    pickup_at: datetime | None = None
    return_at: datetime | None = None
    error: str | None = None

    @property
    def valid(self) -> bool:
        return self.pickup_at is not None and self.return_at is not None and not self.error


@dataclass
class FormState:
    values: dict[str, str] = field(default_factory=dict)
    errors: dict[str, str] = field(default_factory=dict)
    message: str | None = None


def _localized(request: Request, path: str) -> str:
    """Adresa brenda faqes në gjuhën e kërkesës ("/makinat" -> "/en/makinat")."""
    default: str = request.app.state.settings.default_language
    return localized_path(path, request_lang(request), default)


def _templates(request: Request) -> Jinja2Templates:
    templates: Jinja2Templates = request.app.state.templates
    return templates


def _tz(request: Request) -> ZoneInfo:
    tz: ZoneInfo = request.app.state.settings.tz
    return tz


def _parse_local(value: str, tz: ZoneInfo) -> datetime | None:
    """'2027-06-01T10:00' nga <input type=datetime-local> -> kohë me zonë; None nëse s'lexohet.

    Një vlerë me offset (p.sh. "+05:00") s'vjen nga formulari; me replace() offset-i do
    zëvendësohej në heshtje dhe ora do ndryshonte kuptim, ndaj refuzohet.
    """
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed.replace(tzinfo=tz) if parsed.tzinfo is None else None


def _period(nga: str, deri: str, tz: ZoneInfo, now: datetime) -> Period:
    period = Period(nga=nga, deri=deri)
    if not nga or not deri:
        return period
    period.pickup_at = _parse_local(nga, tz)
    period.return_at = _parse_local(deri, tz)
    if period.pickup_at is None or period.return_at is None:
        period.error = "Datat nuk janë të vlefshme."
        return period
    if period.return_at <= period.pickup_at:
        period.error = "Koha e kthimit duhet të jetë pas kohës së marrjes."
    elif period.pickup_at < now:
        period.error = "Koha e marrjes nuk mund të jetë në të kaluarën."
    return period


def _default_period(tz: ZoneInfo, now: datetime) -> tuple[str, str]:
    """Nesër në 10:00, për 3 ditë - vlerat fillestare të formularit."""
    tomorrow = now.astimezone(tz).date() + timedelta(days=1)
    start = datetime.combine(tomorrow, time(10, 0))
    return start.isoformat(timespec="minutes"), (start + timedelta(days=3)).isoformat(
        timespec="minutes"
    )


# ---------------------------------------------------------------- Lista e makinave


@dataclass
class CarFilters:
    """Filtrat e listës (nga URL-ja, që kërkimi të ndahet me link)."""

    kategoria: str = ""  # slug
    transmisioni: str = ""
    karburanti: str = ""
    vende: int = 0  # të paktën
    rendit: str = "cmimi"  # "cmimi" (lirë -> shtrenjtë) ose "cmimi_zbrites"

    @property
    def active(self) -> bool:
        return bool(self.kategoria or self.transmisioni or self.karburanti or self.vende)

    def apply(self, cars: list[Car]) -> list[Car]:
        result = [
            car
            for car in cars
            if (not self.kategoria or car.category.slug == self.kategoria)
            and (not self.transmisioni or car.transmission.value == self.transmisioni)
            and (not self.karburanti or car.fuel.value == self.karburanti)
            and car.seats >= self.vende
        ]
        return sorted(result, key=lambda c: c.daily_price, reverse=self.rendit == "cmimi_zbrites")


@router.get("/makinat", response_class=HTMLResponse)
async def cars_page(
    request: Request,
    service: BookingServiceDep,
    categories: CategoryServiceDep,
    nga: str = "",
    deri: str = "",
    kategoria: str = "",
    transmisioni: str = "",
    karburanti: str = "",
    vende: int = 0,
    rendit: str = "cmimi",
) -> HTMLResponse:
    now = clock.utcnow()
    period = _period(nga, deri, _tz(request), now)
    filters = CarFilters(kategoria, transmisioni, karburanti, max(0, vende), rendit)
    all_cars = list(await service.fleet.list_cars())
    cars = filters.apply(all_cars)
    totals: dict[int, Decimal] = {}
    if period.valid:
        assert period.pickup_at and period.return_at  # noqa: S101 - valid e garanton
        available = await service.available_car_ids(period.pickup_at, period.return_at)
        cars = [car for car in cars if car.id in available]
        for car in cars:
            price = calculate_price(
                car.daily_price, period.pickup_at, period.return_at, discount=service.discount
            )
            totals[car.id] = price.base_price - price.discount
    if not nga and not deri:
        period.nga, period.deri = _default_period(_tz(request), now)

    context = {
        "cars": cars,
        "period": period,
        "totals": totals,
        "filters": filters,
        # Vetëm kategoritë që kanë makina (s'ka kuptim një filtër bosh).
        "categories": [
            c
            for c in await categories.list_active()
            if any(x.category_id == c.id for x in all_cars)
        ],
        "transmissions": sorted({c.transmission.value for c in all_cars}),
        "fuels": sorted({c.fuel.value for c in all_cars}),
    }
    # Kërkesë HTMX -> vetëm lista; kërkesë normale -> faqja e plotë.
    name = "partials/car_list.html" if is_htmx(request) else "fleet/list.html"
    return _templates(request).TemplateResponse(request, name, context)


# ---------------------------------------------------------------- Faqja kryesore

FEATURED_CARS = 4


@router.get("/", response_class=HTMLResponse)
async def home(
    request: Request,
    service: BookingServiceDep,
    categories: CategoryServiceDep,
    locations: LocationServiceDep,
) -> HTMLResponse:
    cars = list(await service.fleet.list_cars())  # nga më e lira
    # Në krye: makinat me foto (duken më mirë), pastaj të tjerat.
    featured = sorted(cars, key=lambda c: not c.images)[:FEATURED_CARS]
    category_cards = []
    for category in await categories.list_active():
        in_category = [c for c in cars if c.category_id == category.id]
        if not in_category:
            continue
        cover = next((c.images[0] for c in in_category if c.images), None)
        category_cards.append(
            {
                "category": category,
                "count": len(in_category),
                "from_price": min(c.daily_price for c in in_category),
                "cover": cover,
            }
        )
    nga, deri = _default_period(_tz(request), clock.utcnow())
    context = {
        "featured": featured,
        "category_cards": category_cards,
        "locations": await locations.list_active(),
        "period": Period(nga=nga, deri=deri),
        "totals": {},
        "car_count": len(cars),
        "min_price": min((c.daily_price for c in cars), default=None),
    }
    return _templates(request).TemplateResponse(request, "home.html", context)


# ---------------------------------------------------------------- Faqja e makinës

SIMILAR_CARS = 3


@router.get("/makinat/{ref}", response_class=HTMLResponse)
async def car_page(
    request: Request, ref: str, service: BookingServiceDep, nga: str = "", deri: str = ""
) -> Response:
    """Faqja prezantuese: /makinat/3-toyota-yaris (mjafton edhe /makinat/3)."""
    match = re.match(r"\d+", ref)
    if match is None:
        raise NotFoundError("Autovetura nuk u gjet.")
    car = await service.fleet.get_car(int(match.group()))  # 404 edhe për të çaktivizuarat
    if ref != car.slug:
        # Një adresë e vetme për çdo makinë (SEO); datat e zgjedhura ruhen.
        query = f"?{request.url.query}" if request.url.query else ""
        target = _localized(request, f"/makinat/{car.slug}")
        return RedirectResponse(f"{target}{query}", status_code=status.HTTP_301_MOVED_PERMANENTLY)

    if not nga or not deri:
        nga, deri = _default_period(_tz(request), clock.utcnow())
    similar = [
        other
        for other in await service.fleet.list_cars()
        if other.category_id == car.category_id and other.id != car.id
    ][:SIMILAR_CARS]
    cover = car.images[0] if car.images else None
    context = {
        "car": car,
        "similar": similar,
        "period": Period(nga=nga, deri=deri),
        "totals": {},
        # Për ndarjen në rrjete sociale duhet adresë e plotë.
        "og_image": f"{str(request.base_url).rstrip('/')}/media/{cover.path}" if cover else None,
        "canonical": f"{str(request.base_url).rstrip('/')}"
        + _localized(request, f"/makinat/{car.slug}"),
    }
    return _templates(request).TemplateResponse(request, "fleet/detail.html", context)


# ---------------------------------------------------------------- Formulari i rezervimit


async def _form_context(
    request: Request,
    car: Car,
    state: FormState,
    extras: ExtraServiceDep,
    locations: LocationServiceDep,
) -> dict[str, Any]:
    return {
        "car": car,
        "state": state,
        "extras": await extras.list_active(),
        "locations": await locations.list_active(),
        "honeypot": HONEYPOT,
        # Çdo formular merr sfidë të re: edhe kur rishfaqet me gabime (zgjidhja vlen një herë).
        "pow_challenge": booking_challenge(request),
    }


@router.get("/rezervo/{car_id}", response_class=HTMLResponse)
async def booking_page(
    request: Request,
    car_id: int,
    service: BookingServiceDep,
    extras: ExtraServiceDep,
    locations: LocationServiceDep,
    nga: str = "",
    deri: str = "",
) -> HTMLResponse:
    car = await service.fleet.get_car(car_id)
    if not nga or not deri:
        nga, deri = _default_period(_tz(request), clock.utcnow())
    state = FormState(values={"nga": nga, "deri": deri})
    context = await _form_context(request, car, state, extras, locations)
    return _templates(request).TemplateResponse(request, "booking/page.html", context)


def _extra_choices(form: FormData, extras: list[Extra]) -> list[ExtraChoice]:
    choices = []
    for extra in extras:
        raw = str(form.get(f"extra_{extra.id}", "0") or "0")
        quantity = int(raw) if raw.isdigit() else 0
        if quantity > 0:
            choices.append(ExtraChoice(extra_id=extra.id, quantity=quantity))
    return choices


def _optional_id(value: object) -> int | None:
    text = str(value or "")
    return int(text) if text.isdigit() else None


@router.post("/rezervo/{car_id}/cmimi", response_class=HTMLResponse)
async def booking_quote(
    request: Request, car_id: int, service: BookingServiceDep, extras: ExtraServiceDep
) -> HTMLResponse:
    """Çmimi live: thirret nga HTMX sa herë ndryshon formulari."""
    form = await request.form()
    now = clock.utcnow()
    period = _period(str(form.get("nga", "")), str(form.get("deri", "")), _tz(request), now)
    context: dict[str, Any] = {"quote": None, "error": period.error}
    if period.valid:
        assert period.pickup_at and period.return_at  # noqa: S101
        try:
            context["quote"] = await service.quote(
                car_id,
                period.pickup_at,
                period.return_at,
                pickup_location_id=_optional_id(form.get("pickup_location_id")),
                dropoff_location_id=_optional_id(form.get("dropoff_location_id")),
                extras=_extra_choices(form, list(await extras.list_active())),
                now=now,
            )
        except DomainError as exc:
            context["error"] = translate_error(request, exc)
    return _templates(request).TemplateResponse(request, "booking/_quote.html", context)


@router.post("/rezervo/{car_id}", response_class=HTMLResponse)
async def booking_submit(
    request: Request,
    car_id: int,
    service: BookingServiceDep,
    extras: ExtraServiceDep,
    locations: LocationServiceDep,
) -> HTMLResponse:
    form = await request.form()
    values = {k: str(v) for k, v in form.items() if isinstance(v, str)}
    car = await service.fleet.get_car(car_id)
    templates = _templates(request)

    async def form_again(state: FormState, code: int) -> HTMLResponse:
        context = await _form_context(request, car, state, extras, locations)
        return templates.TemplateResponse(request, "booking/_form.html", context, status_code=code)

    if values.get(HONEYPOT):
        return await form_again(
            FormState(values, message="Kërkesa u refuzua."), status.HTTP_400_BAD_REQUEST
        )
    try:
        check_booking_proof(request, values.get(POW_FIELD))
    except DomainError as exc:
        return await form_again(
            FormState(values, message=translate_error(request, exc)), exc.status_code
        )

    now = clock.utcnow()
    period = _period(values.get("nga", ""), values.get("deri", ""), _tz(request), now)
    if period.error:
        return await form_again(
            FormState(values, errors={"deri": period.error}), status.HTTP_422_UNPROCESSABLE_CONTENT
        )

    try:
        data = BookingCreate.model_validate(
            {
                "car_id": car_id,
                "pickup_at": period.pickup_at,
                "return_at": period.return_at,
                "pickup_location_id": _optional_id(values.get("pickup_location_id")),
                "dropoff_location_id": _optional_id(values.get("dropoff_location_id")),
                "customer": {
                    "email": values.get("email", ""),
                    "full_name": values.get("full_name", ""),
                    "phone": values.get("phone", ""),
                    "language": request_lang(request),  # emailet në gjuhën e faqes
                },
                "driver": {
                    "full_name": values.get("full_name", ""),
                    "birth_date": values.get("birth_date") or None,
                    "license_number": values.get("license_number", ""),
                    "license_issued_on": values.get("license_issued_on") or None,
                },
                "extras": _extra_choices(form, list(await extras.list_active())),
                "flight_number": values.get("flight_number") or None,
                "notes": values.get("notes") or None,
            }
        )
    except ValidationError as exc:
        return await form_again(
            FormState(values, errors=_field_errors(exc)), status.HTTP_422_UNPROCESSABLE_CONTENT
        )

    try:
        with booking_rate_slot(request):
            booking = await service.create_booking(
                data, source=BookingSource.WEB, now=now, public=True
            )
    except DomainError as exc:
        return await form_again(
            FormState(values, message=translate_error(request, exc)), exc.status_code
        )

    context = {"booking": booking, "car": car, "email": data.customer.email}
    return templates.TemplateResponse(request, "booking/_confirmed.html", context)


def _field_errors(exc: ValidationError) -> dict[str, str]:
    errors: dict[str, str] = {}
    for error in exc.errors():
        loc = tuple(str(part) for part in error["loc"] if not isinstance(part, int))
        name = _FIELD_NAMES.get(loc, "form")
        errors.setdefault(name, _human_message(error))
    return errors


def _human_message(error: Any) -> str:
    kind = error.get("type", "")
    if kind == "missing" or (kind == "string_too_short" and not error.get("input")):
        return "Kjo fushë është e detyrueshme."
    if kind.startswith("value_error") and "email" in str(error.get("msg", "")).lower():
        return "Email-i nuk është i vlefshëm."
    if kind.startswith("date"):
        return "Data nuk është e vlefshme."
    if kind == "string_too_short":
        return "Teksti është shumë i shkurtër."
    if kind == "string_too_long":
        return "Teksti është shumë i gjatë."
    message = str(error.get("msg", "Vlerë e pavlefshme."))
    return message.removeprefix("Value error, ")
