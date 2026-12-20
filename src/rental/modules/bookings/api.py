from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Query, Request, status

from rental.core import clock
from rental.core.security import AdminDep, api_key_header, require_admin
from rental.modules.bookings.deps import (
    BookingAdminServiceDep,
    BookingServiceDep,
    ExtraServiceDep,
    booking_challenge,
    booking_rate_slot,
    check_booking_proof,
)
from rental.modules.bookings.models import BookingSource
from rental.modules.bookings.schemas import (
    BookingAdminRead,
    BookingCreateIn,
    BookingFilters,
    BookingNotesIn,
    BookingPage,
    BookingRead,
    CancelIn,
    ChangeCarIn,
    ExtraCreate,
    ExtraRead,
    ExtraUpdate,
    HandoverIn,
    RescheduleIn,
    ReturnIn,
    SwapCarIn,
)

router = APIRouter(prefix="/bookings", tags=["bookings"])


@router.get("/challenge")
async def booking_challenge_api(request: Request) -> dict[str, Any] | None:
    """Sfida proof-of-work për rezervimin publik (null = s'kërkohet). Gjej `number` ku
    SHA-256(salt + number) == challenge, dhe dërgoje te `X-Booking-Proof` si JSON i sfidës
    me `number` shtuar. Shih core/pow.py."""
    return booking_challenge(request)


@router.post("", response_model=BookingRead, status_code=status.HTTP_201_CREATED)
async def create_booking(
    request: Request,
    data: BookingCreateIn,
    service: BookingServiceDep,
    api_key: Annotated[str | None, Depends(api_key_header)],
    proof: Annotated[str | None, Header(alias="X-Booking-Proof")] = None,
) -> BookingRead:
    """Publike (aplikacioni), me `X-Booking-Proof` (shih /bookings/challenge).
    Me X-API-Key: pa kufizim, pa sfidë dhe me `source` (telefon, zyrë)."""
    source = data.source or BookingSource.APP
    if api_key is not None or data.source is not None:
        require_admin(request, api_key)  # 401 kur çelësi mungon ose është i gabuar
        booking = await service.create_booking(data, source=source, now=clock.utcnow())
    else:
        check_booking_proof(request, proof)
        with booking_rate_slot(request):
            booking = await service.create_booking(
                data, source=source, now=clock.utcnow(), public=True
            )
    return BookingRead.model_validate(booking)


# ---------------------------------------------------------------- Katalogu i shtesave

extras_router = APIRouter(prefix="/extras", tags=["bookings"])


@extras_router.get("", response_model=list[ExtraRead])
async def list_extras(service: ExtraServiceDep) -> list[ExtraRead]:
    return [ExtraRead.model_validate(e) for e in await service.list_active()]


@extras_router.post(
    "", response_model=ExtraRead, status_code=status.HTTP_201_CREATED, dependencies=[AdminDep]
)
async def create_extra(data: ExtraCreate, service: ExtraServiceDep) -> ExtraRead:
    return ExtraRead.model_validate(await service.create(data))


@extras_router.patch("/{extra_id}", response_model=ExtraRead, dependencies=[AdminDep])
async def update_extra(extra_id: int, data: ExtraUpdate, service: ExtraServiceDep) -> ExtraRead:
    return ExtraRead.model_validate(await service.update(extra_id, data))


# ---------------------------------------------------------------- Administrimi i rezervimeve

admin_router = APIRouter(prefix="/bookings", tags=["bookings-admin"], dependencies=[AdminDep])


@admin_router.get("", response_model=BookingPage)
async def list_bookings(
    filters: Annotated[BookingFilters, Query()], service: BookingAdminServiceDep
) -> BookingPage:
    items, total = await service.list(filters)
    return BookingPage(
        items=[BookingAdminRead.model_validate(b) for b in items],
        total=total,
        limit=filters.limit,
        offset=filters.offset,
    )


@admin_router.get("/{booking_id}", response_model=BookingAdminRead)
async def get_booking(booking_id: int, service: BookingAdminServiceDep) -> BookingAdminRead:
    return BookingAdminRead.model_validate(await service.get(booking_id))


@admin_router.post("/{booking_id}/confirm", response_model=BookingAdminRead)
async def confirm_booking(booking_id: int, service: BookingAdminServiceDep) -> BookingAdminRead:
    return BookingAdminRead.model_validate(await service.confirm(booking_id))


@admin_router.post("/{booking_id}/cancel", response_model=BookingAdminRead)
async def cancel_booking(
    booking_id: int, data: CancelIn, service: BookingAdminServiceDep
) -> BookingAdminRead:
    booking = await service.cancel(booking_id, data.reason, now=clock.utcnow())
    return BookingAdminRead.model_validate(booking)


@admin_router.post("/{booking_id}/pickup", response_model=BookingAdminRead)
async def pick_up_car(
    booking_id: int, data: HandoverIn, service: BookingAdminServiceDep
) -> BookingAdminRead:
    booking = await service.pick_up(booking_id, data, now=clock.utcnow())
    return BookingAdminRead.model_validate(booking)


@admin_router.post("/{booking_id}/return", response_model=BookingAdminRead)
async def return_car(
    booking_id: int, data: ReturnIn, service: BookingAdminServiceDep
) -> BookingAdminRead:
    booking = await service.return_car(booking_id, data, now=clock.utcnow())
    return BookingAdminRead.model_validate(booking)


@admin_router.post("/{booking_id}/reschedule", response_model=BookingAdminRead)
async def reschedule_booking(
    booking_id: int, data: RescheduleIn, service: BookingAdminServiceDep
) -> BookingAdminRead:
    booking = await service.reschedule(booking_id, data, now=clock.utcnow())
    return BookingAdminRead.model_validate(booking)


@admin_router.post("/{booking_id}/change-car", response_model=BookingAdminRead)
async def change_booking_car(
    booking_id: int, data: ChangeCarIn, service: BookingAdminServiceDep
) -> BookingAdminRead:
    booking = await service.change_car(booking_id, data, now=clock.utcnow())
    return BookingAdminRead.model_validate(booking)


@admin_router.post("/{booking_id}/swap-car", response_model=BookingAdminRead)
async def swap_booking_car(
    booking_id: int, data: SwapCarIn, service: BookingAdminServiceDep
) -> BookingAdminRead:
    booking = await service.swap_car(booking_id, data, now=clock.utcnow())
    return BookingAdminRead.model_validate(booking)


@admin_router.patch("/{booking_id}", response_model=BookingAdminRead)
async def update_booking_notes(
    booking_id: int, data: BookingNotesIn, service: BookingAdminServiceDep
) -> BookingAdminRead:
    booking = await service.update_notes(booking_id, data.internal_notes)
    return BookingAdminRead.model_validate(booking)
