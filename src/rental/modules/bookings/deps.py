from typing import Annotated

from fastapi import Depends, Request

from rental.core.database import SessionDep
from rental.core.exceptions import TooManyRequestsError
from rental.core.ratelimit import RateLimiter
from rental.modules.bookings.admin import BookingAdminService
from rental.modules.bookings.extras import ExtraService
from rental.modules.bookings.pricing import Discount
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
        max_rental_days=settings.max_rental_days,
        max_advance_days=settings.max_booking_advance_days,
        languages=settings.site_languages,
        discount=Discount.from_percent(
            settings.long_rental_discount_percent, settings.long_rental_discount_min_days
        ),
    )


BookingServiceDep = Annotated[BookingService, Depends(get_booking_service)]


def get_extra_service(session: SessionDep) -> ExtraService:
    return ExtraService(ExtraRepository(session))


ExtraServiceDep = Annotated[ExtraService, Depends(get_extra_service)]


def get_booking_admin_service(session: SessionDep, fleet: FleetServiceDep) -> BookingAdminService:
    return BookingAdminService(BookingRepository(session), fleet)


BookingAdminServiceDep = Annotated[BookingAdminService, Depends(get_booking_admin_service)]


# ---------------------------------------------------------------- Kufizimi i rezervimeve


def _client_ip(request: Request) -> str:
    # Pas Caddy-t: uvicorn --proxy-headers e vendos nga X-Forwarded-For.
    return request.client.host if request.client else "?"


def check_booking_rate(request: Request) -> None:
    """Para krijimit: a ka krijuar kjo IP shumë rezervime këtë orë?"""
    limiter: RateLimiter | None = request.app.state.booking_limiter
    if limiter is not None and not limiter.allowed(_client_ip(request)):
        raise TooManyRequestsError(
            "Shumë rezervime nga e njëjta adresë. Provoni përsëri më vonë ose na kontaktoni."
        )


def record_booking(request: Request) -> None:
    """Pas krijimit: numërohen vetëm rezervimet e krijuara, jo gabimet e formularit."""
    limiter: RateLimiter | None = request.app.state.booking_limiter
    if limiter is not None:
        limiter.record(_client_ip(request))
