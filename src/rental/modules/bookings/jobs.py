"""Detyra në sfond të rezervimeve. Nisen nga `main.py` gjatë jetës së aplikacionit."""

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from rental.core.metrics import Metrics
from rental.modules.bookings.admin import BookingAdminService
from rental.modules.bookings.repository import BookingRepository
from rental.modules.fleet.repository import CarRepository
from rental.modules.fleet.service import FleetService

logger = logging.getLogger(__name__)

EXPIRY_CHECK_INTERVAL = timedelta(minutes=5)


async def expire_pending_bookings(
    sessionmaker: async_sessionmaker[AsyncSession], max_age: timedelta
) -> int:
    async with sessionmaker() as session, session.begin():
        service = BookingAdminService(
            BookingRepository(session), FleetService(CarRepository(session))
        )
        count = await service.expire_pending(max_age, now=datetime.now(UTC))
    if count:
        logger.info("U anuluan automatikisht %d rezervime pending të skaduara.", count)
    return count


async def run_periodically(
    job: Callable[[], Awaitable[object]],
    interval: timedelta,
    *,
    name: str = "job",
    metrics: Metrics | None = None,
) -> None:
    """Ekzekuton `job` menjëherë dhe pastaj çdo `interval`, derisa të ndalet (cancel).

    Një gabim (p.sh. databaza s'përgjigjet) regjistrohet, por nuk e ndal ciklin. Me `metrics`
    numërohen ekzekutimet, dështimet dhe suksesi i fundit (paneli: /admin/sistemi).
    """
    while True:
        start = time.perf_counter()
        try:
            await job()
        except Exception as exc:
            logger.exception("Detyra në sfond %s dështoi; do provohet përsëri.", name)
            if metrics is not None:
                metrics.job_failed(name, time.perf_counter() - start, exc)
        else:
            if metrics is not None:
                metrics.job_succeeded(name, time.perf_counter() - start)
        await asyncio.sleep(interval.total_seconds())
