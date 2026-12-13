"""Anulimi automatik i rezervimeve pending."""

import asyncio
from datetime import UTC, datetime, timedelta

import pytest

from rental.core.config import Settings
from rental.main import create_app
from rental.modules.bookings.admin import BookingAdminService
from rental.modules.bookings.jobs import run_periodically
from rental.modules.fleet.service import FleetService
from tests.unit.fakes import FakeCarRepository

NOW = datetime(2027, 6, 2, 10, 0, tzinfo=UTC)


class FakeExpiryRepository:
    def __init__(self) -> None:
        self.calls: list[tuple[datetime, datetime, str]] = []

    async def expire_pending(self, created_before: datetime, now: datetime, reason: str) -> int:
        self.calls.append((created_before, now, reason))
        return 3


async def test_expire_pending_uses_cutoff_and_reason() -> None:
    repo = FakeExpiryRepository()
    service = BookingAdminService(repo, FleetService(FakeCarRepository()))  # type: ignore[arg-type]
    count = await service.expire_pending(timedelta(hours=24), now=NOW)
    assert count == 3
    [(cutoff, now, reason)] = repo.calls
    assert (cutoff, now) == (NOW - timedelta(hours=24), NOW)
    assert "24 orësh" in reason


async def test_periodic_job_survives_errors_and_stops_on_cancel() -> None:
    runs = 0
    third_run = asyncio.Event()

    async def flaky_job() -> None:
        nonlocal runs
        runs += 1
        if runs == 3:
            third_run.set()
        if runs == 1:
            raise RuntimeError("databaza s'përgjigjet")

    task = asyncio.create_task(run_periodically(flaky_job, timedelta(milliseconds=1)))
    # Bujar: në një kompjuter të ngarkuar (CI) cikli mund të vonohet.
    await asyncio.wait_for(third_run.wait(), timeout=10)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert runs >= 3  # vazhdoi edhe pas gabimit të parë


@pytest.mark.parametrize(("hours", "expected_tasks"), [(0, 0), (24, 1)])
async def test_lifespan_starts_and_stops_expiry_task(
    hours: int, expected_tasks: int, settings: Settings
) -> None:
    settings = settings.model_copy(
        update={"pending_expiry_hours": hours, "email_send_interval_seconds": 0}
    )
    app = create_app(settings)
    before = asyncio.all_tasks()
    async with app.router.lifespan_context(app):
        started = asyncio.all_tasks() - before
        assert len(started) == expected_tasks
    assert all(t.done() for t in started)  # u ndal pastër në mbyllje


def test_negative_expiry_is_rejected() -> None:
    with pytest.raises(ValueError, match="pending_expiry_hours"):
        Settings(admin_api_key="k", pending_expiry_hours=-1)  # type: ignore[arg-type]
