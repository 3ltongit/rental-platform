from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated, Any

from fastapi import Depends, Request

from rental.core import pow as proof_of_work
from rental.core.database import SessionDep
from rental.core.exceptions import DomainError, TooManyRequestsError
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
        tz=settings.tz,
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


@contextmanager
def booking_rate_slot(request: Request) -> Iterator[None]:
    """Zë një vend në kufirin e IP-së PARA krijimit dhe e liron nëse krijimi dështon.

    Kontrolli dhe zënia bëhen në një hap (`RateLimiter.acquire`): disa kërkesa paralele
    nga e njëjta IP s'mund ta kalojnë kufirin para se ndonjëra të numërohet. Numërohen
    vetëm rezervimet e krijuara, jo gabimet e formularit (makina e zënë etj.).
    """
    limiter: RateLimiter | None = request.app.state.booking_limiter
    if limiter is None:
        yield
        return
    ip = _client_ip(request)
    ticket = limiter.acquire(ip)
    if ticket is None:
        raise TooManyRequestsError(
            "Shumë rezervime nga e njëjta adresë. Provoni përsëri më vonë ose na kontaktoni."
        )
    try:
        yield
    except BaseException:
        limiter.release(ip, ticket)
        raise


# ---------------------------------------------------------------- Proof-of-work (core/pow.py)


def booking_challenge(request: Request) -> dict[str, Any] | None:
    """Sfida e re për formularin / klientin e API-së; None kur mbrojtja është e fikur."""
    settings = request.app.state.settings
    if not settings.booking_pow_max_number:
        return None
    return proof_of_work.create_challenge(
        settings.secret_key.get_secret_value(), settings.booking_pow_max_number
    )


def check_booking_proof(request: Request, payload: str | None) -> None:
    """Para çdo rezervimi publik: zgjidhja e sfidës, e saktë dhe e papërdorur."""
    settings = request.app.state.settings
    if not settings.booking_pow_max_number:
        return
    secret = settings.secret_key.get_secret_value()
    if not payload or not proof_of_work.verify(
        secret, payload, request.app.state.booking_pow_guard
    ):
        raise DomainError("Verifikimi kundër botëve dështoi. Provoni përsëri.")
