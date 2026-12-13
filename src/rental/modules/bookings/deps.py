from typing import Annotated

from fastapi import Depends, Request

from rental.core.database import SessionDep
from rental.modules.bookings.admin import BookingAdminService
from rental.modules.bookings.extras import ExtraService
from rental.modules.bookings.repository import BookingRepository, ExtraRepository
from rental.modules.bookings.service import BookingService
from rental.modules.customers.deps import CustomerServiceDep
from rental.modules.fleet.deps import FleetServiceDep


def get_booking_service(
    request: Request,
    session: SessionDep,
    fleet: FleetServiceDep,
    customers: CustomerServiceDep,
) -> BookingService:
    settings = request.app.state.settings
    return BookingService(
        BookingRepository(session),
        fleet,
        customers,
        settings.currency,
        staff_emails=settings.staff_notify_emails,
    )


BookingServiceDep = Annotated[BookingService, Depends(get_booking_service)]


def get_extra_service(session: SessionDep) -> ExtraService:
    return ExtraService(ExtraRepository(session))


ExtraServiceDep = Annotated[ExtraService, Depends(get_extra_service)]


def get_booking_admin_service(session: SessionDep, fleet: FleetServiceDep) -> BookingAdminService:
    return BookingAdminService(BookingRepository(session), fleet)


BookingAdminServiceDep = Annotated[BookingAdminService, Depends(get_booking_admin_service)]
