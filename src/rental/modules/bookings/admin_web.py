"""Paneli i adminit për rezervimet (HTML + HTMX). Kërkon login të stafit.

    /admin                         paneli i ditës
    /admin/rezervimet              lista me filtra
    /admin/rezervimet/{id}         detaji + veprimet
    POST /admin/rezervimet/{id}/<veprimi>   kthen detajin e përditësuar

Logjika është e njëjta me API-në (BookingAdminService); këtu vetëm lexohen formularët
dhe shfaqen rezultatet. Çdo veprim regjistrohet në histori me emrin e punonjësit.
"""

from collections.abc import Awaitable, Callable
from datetime import datetime, time, timedelta
from typing import Annotated, Any
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Request, status
from fastapi.responses import HTMLResponse
from pydantic import ValidationError

from rental.core import clock
from rental.core.database import SessionDep
from rental.core.exceptions import DomainError
from rental.core.forms import FormField
from rental.core.templates import LABELS
from rental.modules.bookings.admin import ALLOWED_FROM, CLAIMABLE, Actor, BookingAdminService
from rental.modules.bookings.deps import BookingServiceDep, ExtraServiceDep
from rental.modules.bookings.models import Booking, BookingStatus, ExtraPricing
from rental.modules.bookings.repository import BookingRepository
from rental.modules.bookings.schemas import (
    BookingFilters,
    CancelIn,
    ChangeCarIn,
    ExtraCreate,
    ExtraUpdate,
    HandoverIn,
    RescheduleIn,
    ReturnIn,
    SwapCarIn,
)
from rental.modules.fleet.alerts import car_alerts
from rental.modules.fleet.deps import FleetServiceDep
from rental.modules.staff.auth import CurrentStaff, current_staff, require_superuser
from rental.modules.staff.deps import StaffServiceDep
from rental.modules.staff.panel import register_crud
from rental.modules.staff.web import render_admin

router = APIRouter(
    prefix="/admin",
    tags=["admin-web"],
    include_in_schema=False,
    dependencies=[Depends(current_staff)],  # çdo faqe kërkon login (dhe CSRF për POST)
)

S = BookingStatus
PAGE_SIZE = 25


def get_panel_service(
    staff: CurrentStaff, session: SessionDep, fleet: FleetServiceDep
) -> BookingAdminService:
    actor = Actor(staff.full_name, staff_id=staff.id, is_superuser=staff.is_superuser)
    return BookingAdminService(BookingRepository(session), fleet, actor=actor)


PanelServiceDep = Annotated[BookingAdminService, Depends(get_panel_service)]


def _tz(request: Request) -> ZoneInfo:
    tz: ZoneInfo = request.app.state.settings.tz
    return tz


def _local_input(value: datetime, tz: ZoneInfo) -> str:
    """Për <input type=datetime-local>."""
    return value.astimezone(tz).strftime("%Y-%m-%dT%H:%M")


def _parse_local(value: str, tz: ZoneInfo) -> datetime | None:
    """Si te faqja publike: vlerat me offset refuzohen (replace() do e ndryshonte orën)."""
    try:
        parsed = datetime.fromisoformat(value) if value else None
    except ValueError:
        return None
    if parsed is None or parsed.tzinfo is not None:
        return None
    return parsed.replace(tzinfo=tz)


# ---------------------------------------------------------------- Paneli i ditës


@router.get("", response_class=HTMLResponse)
async def dashboard(request: Request, service: PanelServiceDep) -> HTMLResponse:
    tz = _tz(request)
    now = clock.utcnow()
    today = datetime.combine(now.astimezone(tz).date(), time(0), tzinfo=tz)
    tomorrow = today + timedelta(days=1)

    async def section(**filters: Any) -> list[Booking]:
        items, _ = await service.list(BookingFilters(limit=50, order="pickup_asc", **filters))
        return list(items)

    context = {
        "today": today,
        # Të miat: rezervimet e hapura që punonjësi ka marrë në menaxhim.
        "mine": await section(
            status=[S.PENDING, S.CONFIRMED, S.ACTIVE], assigned_staff_id=service.actor.staff_id
        ),
        "pickups": await section(
            status=[S.PENDING, S.CONFIRMED], pickup_from=today, pickup_to=tomorrow
        ),
        "returns": await section(status=[S.ACTIVE], return_from=today, return_to=tomorrow),
        "overdue": await section(status=[S.ACTIVE], return_to=now),
        "pending": await section(status=[S.PENDING]),
        # Makinat aktive me dokumente/servis që skadojnë së shpejti ose kanë skaduar.
        "fleet_alerts": [
            (car, alerts)
            for car in await service.fleet.list_all_cars()
            if car.is_active and (alerts := car_alerts(car, today.date()))
        ],
    }
    return render_admin(request, "admin/dashboard.html", context)


# ---------------------------------------------------------------- Lista


@router.get("/rezervimet", response_class=HTMLResponse)
async def bookings_list(
    request: Request,
    service: PanelServiceDep,
    q: str = "",
    nga: str = "",
    deri: str = "",
    faqja: int = 1,
    pergjegjesi: str = "",
) -> HTMLResponse:
    tz = _tz(request)
    raw_status = request.query_params.get("status", "")  # "status" zë emrin e modulit fastapi
    start = _parse_local(f"{nga}T00:00", tz) if nga else None
    day_after = _parse_local(f"{deri}T00:00", tz) if deri else None
    end = day_after + timedelta(days=1) if day_after else None  # përfshin gjithë ditën "deri"
    page = max(1, faqja)
    filters = BookingFilters.model_validate(
        {
            "status": [raw_status] if raw_status in {s.value for s in S} else [],
            "q": q.strip() if len(q.strip()) >= 2 else None,
            "from": start,
            "to": end,
            "order": "pickup_desc",
            # "une" = të miat, "pa" = pa përgjegjës, numër = një punonjës i caktuar
            "assigned_staff_id": service.actor.staff_id
            if pergjegjesi == "une"
            else (int(pergjegjesi) if pergjegjesi.isdigit() else None),
            "unassigned": pergjegjesi == "pa",
            "limit": PAGE_SIZE,
            "offset": (page - 1) * PAGE_SIZE,
        }
    )
    items, total = await service.list(filters)
    context = {
        "bookings": items,
        "total": total,
        "page": page,
        "pages": max(1, -(-total // PAGE_SIZE)),
        "filters": {
            "q": q,
            "status": raw_status,
            "nga": nga,
            "deri": deri,
            "pergjegjesi": pergjegjesi,
        },
        "statuses": list(S),
    }
    is_htmx = request.headers.get("HX-Request") == "true"
    name = "admin/_booking_table.html" if is_htmx else "admin/bookings.html"
    return render_admin(request, name, context)


# ---------------------------------------------------------------- Detaji dhe veprimet


async def _detail_context(
    request: Request,
    booking: Booking,
    booking_service: BookingServiceDep,
    service: BookingAdminService,
    staff_service: StaffServiceDep,
) -> dict[str, Any]:
    tz = _tz(request)
    now = clock.utcnow()
    # Makinat që mund të zënë vendin e kësaj: të lira në periudhën përkatëse.
    candidates: list[Any] = []
    if booking.status in ALLOWED_FROM["change_car"] | ALLOWED_FROM["swap_car"]:
        start = max(now, booking.pickup_at) if booking.status is S.ACTIVE else booking.pickup_at
        if start < booking.return_at:
            free = await booking_service.available_car_ids(start, booking.return_at)
            candidates = [
                c
                for c in await booking_service.fleet.list_cars()
                if c.id in free and c.id != booking.car_id
            ]
    can_manage = service.can_manage(booking)
    return {
        "booking": booking,
        "can_manage": can_manage,
        "can_claim": booking.status in CLAIMABLE and booking.assigned_staff_id is None,
        "is_superuser": service.actor.is_superuser,
        # Superuseri ia cakton rezervimin kujtdo nga stafi aktiv.
        "team": [m for m in await staff_service.list_all() if m.is_active]
        if service.actor.is_superuser and booking.status in CLAIMABLE
        else [],
        # Veprimet shfaqen vetëm kur statusi i lejon DHE punonjësi është përgjegjës.
        "can": {
            action: can_manage and booking.status in allowed
            for action, allowed in ALLOWED_FROM.items()
        },
        "candidates": candidates,
        "pickup_input": _local_input(booking.pickup_at, tz),
        "return_input": _local_input(booking.return_at, tz),
        "now_input": _local_input(now, tz),
    }


@router.get("/rezervimet/{booking_id}", response_class=HTMLResponse)
async def booking_detail(
    request: Request,
    booking_id: int,
    service: PanelServiceDep,
    booking_service: BookingServiceDep,
    staff_service: StaffServiceDep,
) -> HTMLResponse:
    booking = await service.get(booking_id)
    context = await _detail_context(request, booking, booking_service, service, staff_service)
    return render_admin(request, "admin/booking_detail.html", context)


Action = Callable[[BookingAdminService, int, dict[str, str], ZoneInfo, datetime], Awaitable[Any]]


def _when(form: dict[str, str], key: str, tz: ZoneInfo) -> datetime | None:
    return _parse_local(form.get(key, ""), tz)


def _handover(form: dict[str, str], tz: ZoneInfo) -> dict[str, Any]:
    return {
        "odometer_km": form.get("odometer_km") or None,
        "fuel_level": form.get("fuel_level") or None,
        "at": _when(form, "at", tz),
    }


ACTIONS: dict[str, tuple[Action, str]] = {
    "merr": (
        lambda s, i, f, tz, now: s.claim(i, now=now),
        "Rezervimi është tani në menaxhimin tuaj.",
    ),
    "liro": (
        lambda s, i, f, tz, now: s.release(i),
        "Rezervimi u lirua; mund ta marrë kushdo.",
    ),
    "konfirmo": (
        lambda s, i, f, tz, now: s.confirm(i),
        "Rezervimi u konfirmua.",
    ),
    "anulo": (
        lambda s, i, f, tz, now: s.cancel(
            i, CancelIn.model_validate({"reason": f.get("reason", "").strip()}).reason, now=now
        ),
        "Rezervimi u anulua.",
    ),
    "dorezo": (
        lambda s, i, f, tz, now: s.pick_up(i, HandoverIn.model_validate(_handover(f, tz)), now=now),
        "Autovetura u dorëzua te klienti.",
    ),
    "kthim": (
        lambda s, i, f, tz, now: s.return_car(
            i,
            ReturnIn.model_validate(
                _handover(f, tz)
                | {
                    "waive_late_fee": "waive_late_fee" in f,
                    "waive_fuel_charge": "waive_fuel_charge" in f,
                }
            ),
            now=now,
        ),
        "Autovetura u kthye. Rezervimi u mbyll.",
    ),
    "datat": (
        lambda s, i, f, tz, now: s.reschedule(
            i,
            RescheduleIn.model_validate(
                {"pickup_at": _when(f, "pickup_at", tz), "return_at": _when(f, "return_at", tz)}
            ),
            now=now,
        ),
        "Datat u ndryshuan.",
    ),
    "makina": (
        lambda s, i, f, tz, now: s.change_car(
            i,
            ChangeCarIn.model_validate(
                {"car_id": f.get("car_id") or None, "keep_price": "keep_price" in f}
            ),
            now=now,
        ),
        "Autovetura u ndryshua.",
    ),
    "nderro": (
        lambda s, i, f, tz, now: s.swap_car(
            i,
            SwapCarIn.model_validate(
                {
                    "car_id": f.get("car_id") or None,
                    "reason": f.get("reason", "").strip(),
                    "returned_odometer_km": f.get("returned_odometer_km") or None,
                    "returned_fuel_level": f.get("returned_fuel_level") or None,
                    "odometer_km": f.get("odometer_km") or None,
                    "fuel_level": f.get("fuel_level") or None,
                    "at": _when(f, "at", tz),
                }
            ),
            now=now,
        ),
        "Autovetura u ndërrua.",
    ),
    "shenime": (
        lambda s, i, f, tz, now: s.update_notes(i, f.get("internal_notes", "").strip() or None),
        "Shënimet u ruajtën.",
    ),
}

FIELD_LABELS = {
    "reason": "Arsyeja",
    "odometer_km": "Kilometrazhi",
    "fuel_level": "Karburanti",
    "returned_odometer_km": "Kilometrazhi i autoveturës që kthehet",
    "returned_fuel_level": "Karburanti i autoveturës që kthehet",
    "car_id": "Autovetura",
    "pickup_at": "Marrja",
    "return_at": "Kthimi",
    "at": "Koha",
}


def _validation_message(exc: ValidationError) -> str:
    parts = []
    for error in exc.errors():
        field = next((str(p) for p in reversed(error["loc"]) if isinstance(p, str)), "")
        label = FIELD_LABELS.get(field, field or "Formulari")
        if error["type"] in ("missing", "int_type", "int_parsing", "datetime_type"):
            parts.append(f"{label}: plotësojeni.")
        elif error["type"] in ("greater_than_equal", "less_than_equal"):
            parts.append(f"{label}: vlerë jashtë kufijve.")
        else:
            parts.append(f"{label}: {str(error['msg']).removeprefix('Value error, ')}")
    return " ".join(dict.fromkeys(parts))


@router.post("/rezervimet/{booking_id}/{action}", response_class=HTMLResponse)
async def booking_action(
    request: Request,
    booking_id: int,
    action: str,
    service: PanelServiceDep,
    booking_service: BookingServiceDep,
    staff_service: StaffServiceDep,
    session: SessionDep,
) -> HTMLResponse:
    if action not in ACTIONS and action != "cakto":
        return HTMLResponse("Veprim i panjohur.", status_code=status.HTTP_404_NOT_FOUND)
    form = {k: str(v) for k, v in (await request.form()).items() if isinstance(v, str)}
    message: dict[str, str]
    code = status.HTTP_200_OK
    try:
        if action == "cakto":  # vetëm superuseri: ia jep rezervimin një punonjësi
            staff_id = form.get("staff_id", "")
            if not staff_id.isdigit():
                raise DomainError("Zgjidhni një punonjës.")
            member = await staff_service.get(int(staff_id))
            await service.assign(booking_id, member, now=clock.utcnow())
            success = f"Rezervimi iu caktua {member.full_name}."
        else:
            handler, success = ACTIONS[action]
            await handler(service, booking_id, form, _tz(request), clock.utcnow())
        message = {"kind": "success", "text": success}
    except (ValidationError, DomainError) as exc:
        # Asgjë nga veprimi i dështuar s'duhet ruajtur (sesioni bën commit në fund).
        await session.rollback()
        if isinstance(exc, ValidationError):
            message, code = {"kind": "error", "text": _validation_message(exc)}, 422
        else:
            message, code = {"kind": "error", "text": exc.message}, exc.status_code

    booking = await service.get(booking_id)
    context = await _detail_context(request, booking, booking_service, service, staff_service)
    context["message"] = message
    return render_admin(request, "admin/_booking_detail.html", context, status_code=code)


# ---------------------------------------------------------------- Katalogu i shtesave

EXTRA_FIELDS = [
    FormField("code", "Kodi", required=True, help="Shkronja të vogla dhe _, p.sh. child_seat"),
    FormField("name", "Emri", "translated", required=True),
    FormField("description", "Përshkrimi", "translated", wide=True, attrs={"multiline": "1"}),
    FormField(
        "pricing",
        "Si paguhet",
        "select",
        required=True,
        options=[(p.value, LABELS.get(p.value, p.value)) for p in ExtraPricing],
    ),
    FormField("price", "Çmimi", "decimal", required=True),
    FormField("max_total", "Tavani për rezervim", "decimal", help="Bosh = pa tavan"),
    FormField("max_quantity", "Sasia maksimale", "number", required=True),
    FormField("sort_order", "Renditja", "number", required=True),
]

register_crud(
    router,
    base="/admin",
    path="shtesat",
    tab="extras",
    title_new="Shtesë e re",
    list_template="admin/fleet/extras.html",
    fields=EXTRA_FIELDS,
    defaults={"pricing": "per_day", "max_quantity": "1", "sort_order": "0"},
    create_schema=ExtraCreate,
    update_schema=ExtraUpdate,
    service_dep=ExtraServiceDep,
    title_of=lambda e: f"Shtesa: {e.name.get('sq') or next(iter(e.name.values()))}",
    dependencies=[Depends(require_superuser)],  # katalogu: vetëm superuseri
)
