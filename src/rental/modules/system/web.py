"""Gjendja e sistemit: /metrics (Prometheus, me RENTAL_METRICS_TOKEN) dhe /admin/sistemi.

Burimet: core/metrics.py (koha e përgjigjes, detyrat në sfond, në memorie) dhe kutia dalëse
e emaileve (databaza, bookings/emails.py).
"""

import secrets
import time
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Request, status
from fastapi.responses import HTMLResponse, PlainTextResponse

from rental.core.database import SessionDep
from rental.core.metrics import UNMATCHED, Metrics, prometheus_lines
from rental.modules.bookings.emails import OutboxStats, outbox_stats
from rental.modules.staff.auth import SuperUser
from rental.modules.staff.web import render_admin

router = APIRouter(tags=["system"], include_in_schema=False)
admin_router = APIRouter(prefix="/admin", tags=["admin-web"], include_in_schema=False)

# Emrat e detyrave te paneli (te /metrics mbeten si në kod).
JOB_NAMES = {
    "pending_expiry": "Anulimi i rezervimeve pa konfirmim",
    "email_outbox": "Dërgimi i emaileve",
    "data_retention": "Anonimizimi i të dhënave të vjetra",
}
# Paneli tregon rrugët më të ngadalta (sipas p95), jo të gjitha.
SLOWEST_ROUTES = 15


def _metrics(request: Request) -> Metrics:
    metrics: Metrics = request.app.state.metrics
    return metrics


def _authorized(request: Request) -> bool:
    """`Authorization: Bearer <RENTAL_METRICS_TOKEN>` (Prometheus: `authorization`).

    Jo çelësi i adminit: ai lejon edhe ndryshimin e rezervimeve dhe të flotës.
    """
    token = request.app.state.settings.metrics_token
    auth = request.headers.get("Authorization", "")
    if token is None or not auth.lower().startswith("bearer "):
        return False
    return secrets.compare_digest(auth[7:].strip(), token.get_secret_value())


def _outbox_lines(stats: OutboxStats) -> list[str]:
    lines = [
        "# HELP rental_email_outbox Emailet në kutinë dalëse sipas gjendjes.",
        "# TYPE rental_email_outbox gauge",
    ]
    for state, value in (
        ("pending", stats.pending),
        ("retrying", stats.retrying),
        ("failed", stats.failed),
    ):
        lines.append(f'rental_email_outbox{{state="{state}"}} {value}')
    lines += [
        "# HELP rental_email_outbox_overdue_seconds Vonesa e emailit më të vjetër që pret.",
        "# TYPE rental_email_outbox_overdue_seconds gauge",
        f"rental_email_outbox_overdue_seconds {stats.overdue_seconds:.0f}",
        "# HELP rental_email_last_day Emailet e 24 orëve të fundit sipas rezultatit.",
        "# TYPE rental_email_last_day gauge",
        f'rental_email_last_day{{result="sent"}} {stats.sent_last_day}',
        f'rental_email_last_day{{result="failed"}} {stats.failed_last_day}',
    ]
    return lines


@router.get("/metrics", response_class=PlainTextResponse)
async def prometheus(request: Request, session: SessionDep) -> PlainTextResponse:
    if not _authorized(request):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Token i pavlefshëm.")
    stats = await outbox_stats(session, datetime.now(UTC))
    lines = [*prometheus_lines(_metrics(request), request.app.version), *_outbox_lines(stats)]
    return PlainTextResponse(
        "\n".join(lines) + "\n", media_type="text/plain; version=0.0.4; charset=utf-8"
    )


def _ago(timestamp: float | None, now: float) -> str:
    if timestamp is None:
        return "asnjëherë"
    seconds = int(now - timestamp)
    if seconds < 60:
        return f"{seconds} s më parë"
    if seconds < 3600:
        return f"{seconds // 60} min më parë"
    if seconds < 86400:
        return f"{seconds // 3600} orë më parë"
    return f"{seconds // 86400} ditë më parë"


def _duration(seconds: float) -> str:
    if seconds < 60:
        return f"{seconds:.0f} s"
    if seconds < 3600:
        return f"{seconds / 60:.0f} min"
    if seconds < 86400:
        return f"{seconds / 3600:.1f} orë"
    return f"{seconds / 86400:.1f} ditë"


def _ms(seconds: float | None) -> str:
    return "> 10 s" if seconds is None else f"{seconds * 1000:.0f} ms"


@admin_router.get("/sistemi", response_class=HTMLResponse)
async def system_page(request: Request, me: SuperUser, session: SessionDep) -> HTMLResponse:
    metrics = _metrics(request)
    now = time.time()
    jobs = [
        {
            "name": JOB_NAMES.get(name, name),
            "runs": job.runs,
            "failures": job.failures,
            "last_success": _ago(job.last_success, now),
            "last_failure": _ago(job.last_failure, now) if job.last_failure else None,
            "last_error": job.last_error,
            # Gabimi i fundit ka ndodhur pas suksesit të fundit: detyra s'po punon tani.
            "failing": job.last_failure is not None
            and (job.last_success is None or job.last_failure > job.last_success),
        }
        for name, job in sorted(metrics.jobs.items())
    ]
    routes = sorted(
        (
            (method, route, stats)
            for (method, route), stats in metrics.routes.items()
            if route != UNMATCHED
        ),
        key=lambda item: (item[2].quantile(0.95) or float("inf"), item[2].average),
        reverse=True,
    )[:SLOWEST_ROUTES]
    context: dict[str, Any] = {
        "uptime": _duration(now - metrics.started),
        "version": request.app.version,
        "jobs": jobs,
        "outbox": await outbox_stats(session, datetime.now(UTC)),
        "overdue": _duration,
        "routes": [
            {
                "method": method,
                "route": route,
                "count": stats.count,
                "errors": stats.errors,
                "average": _ms(stats.average),
                "p95": _ms(stats.quantile(0.95)),
            }
            for method, route, stats in routes
        ],
        "requests": sum(s.count for s in metrics.routes.values()),
        "server_errors": sum(s.errors for s in metrics.routes.values()),
    }
    return render_admin(request, "admin/system/page.html", context)
