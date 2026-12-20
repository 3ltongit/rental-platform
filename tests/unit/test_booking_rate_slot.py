"""Kufiri i rezervimeve sipas IP-së: zihet para krijimit, lirohet kur krijimi dështon."""

import asyncio
from types import SimpleNamespace
from typing import cast

import pytest
from fastapi import Request

from rental.core.exceptions import ConflictError, TooManyRequestsError
from rental.core.ratelimit import RateLimiter
from rental.modules.bookings.deps import booking_rate_slot


def _request(limiter: RateLimiter | None, ip: str = "1.2.3.4") -> Request:
    app = SimpleNamespace(state=SimpleNamespace(booking_limiter=limiter))
    return cast(Request, SimpleNamespace(app=app, client=SimpleNamespace(host=ip)))


async def test_parallel_requests_cannot_exceed_the_limit() -> None:
    limiter = RateLimiter(2, window=3600)
    created: list[int] = []

    async def create(n: int) -> None:
        with booking_rate_slot(_request(limiter)):
            await asyncio.sleep(0.01)  # krijimi zgjat: të tjerat nisin ndërkohë
            created.append(n)

    results = await asyncio.gather(*(create(n) for n in range(5)), return_exceptions=True)
    assert len(created) == 2
    assert sum(isinstance(r, TooManyRequestsError) for r in results) == 3


async def test_failed_creation_frees_the_slot() -> None:
    limiter = RateLimiter(1, window=3600)
    with pytest.raises(ConflictError), booking_rate_slot(_request(limiter)):
        raise ConflictError("Makina është e zënë.")
    with booking_rate_slot(_request(limiter)):  # vendi u lirua
        pass
    with pytest.raises(TooManyRequestsError), booking_rate_slot(_request(limiter)):
        pass


async def test_without_limiter_nothing_is_limited() -> None:
    for _ in range(3):
        with booking_rate_slot(_request(None)):
            pass
