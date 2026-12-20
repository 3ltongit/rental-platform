"""Metrikat e aplikacionit: koha e përgjigjes, detyrat në sfond dhe (te bookings/health.py)
radha e emaileve.

Në memorien e procesit, si kufizuesit (një proces për klient, shih Dockerfile): fillojnë nga
zero pas çdo rinisjeje. Shfaqen te paneli (/admin/sistemi) dhe në formatin e Prometheus te
/metrics (me X-API-Key), për një sistem monitorimi nëse klienti ka një të tillë.
"""

import logging
import time
from collections.abc import Iterable
from dataclasses import dataclass, field

from starlette.types import ASGIApp, Message, Receive, Scope, Send

logger = logging.getLogger(__name__)

# Kufijtë e histogramit të kohës së përgjigjes (sekonda), si te Prometheus.
BUCKETS = (0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0)
# Kërkesat më të ngadalta se kaq shënohen në log (WARNING).
SLOW_REQUEST_SECONDS = 2.0
# Metoda të tjera (çdo fjalë pranohet nga HTTP) mblidhen te "OTHER": përndryshe çdo metodë e
# shpikur do të krijonte një seri të re në memorie.
KNOWN_METHODS = frozenset({"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"})
UNMATCHED = "(pa rrugë)"  # 404: s'mbahen sipas URL-së, që numri i serive të mos rritet pa kufi


@dataclass
class RouteStats:
    count: int = 0
    errors: int = 0  # përgjigje 5xx
    total_seconds: float = 0.0
    # buckets[i] = sa kërkesa zgjatën <= BUCKETS[i]; të tjerat vetëm te `count`.
    buckets: list[int] = field(default_factory=lambda: [0] * len(BUCKETS))

    def observe(self, seconds: float, status: int) -> None:
        self.count += 1
        self.total_seconds += seconds
        if status >= 500:
            self.errors += 1
        for i, bound in enumerate(BUCKETS):
            if seconds <= bound:
                self.buckets[i] += 1

    @property
    def average(self) -> float:
        return self.total_seconds / self.count if self.count else 0.0

    def quantile(self, q: float) -> float | None:
        """Kufiri i sipërm i bucket-it ku bie kuantili (p.sh. 0.95); None = mbi 10 s."""
        if not self.count:
            return 0.0
        needed = q * self.count
        for bound, cumulative in zip(BUCKETS, self.buckets, strict=True):
            if cumulative >= needed:
                return bound
        return None


@dataclass
class JobStats:
    runs: int = 0
    failures: int = 0
    last_success: float | None = None  # time.time()
    last_failure: float | None = None
    last_error: str | None = None
    last_duration: float = 0.0


class Metrics:
    def __init__(self) -> None:
        self.started = time.time()
        self.routes: dict[tuple[str, str], RouteStats] = {}
        self.jobs: dict[str, JobStats] = {}

    def observe_request(self, method: str, route: str, status: int, seconds: float) -> None:
        self.routes.setdefault((method, route), RouteStats()).observe(seconds, status)

    def job(self, name: str) -> JobStats:
        return self.jobs.setdefault(name, JobStats())

    def job_succeeded(self, name: str, seconds: float) -> None:
        stats = self.job(name)
        stats.runs += 1
        stats.last_success = time.time()
        stats.last_duration = seconds

    def job_failed(self, name: str, seconds: float, error: BaseException) -> None:
        stats = self.job(name)
        stats.runs += 1
        stats.failures += 1
        stats.last_failure = time.time()
        stats.last_duration = seconds
        stats.last_error = f"{type(error).__name__}: {error}"[:300]


def route_label(scope: Scope) -> str:
    """Shablloni i rrugës (p.sh. /api/v1/cars/{car_id}), jo URL-ja: kufizon numrin e serive.

    FastAPI e vendos rrugën te scope["route"], por për routerët e përfshirë me prefiks
    (/api/v1) rruga ka vetëm pjesën e vet (/cars/{car_id}): prefiksi gjendet si pjesa e
    URL-së para pjesës që përputhet me rrugën. Mount-et (/static, /media) dallohen nga
    root_path; pa asnjërën (404) -> UNMATCHED.
    """
    path: str = scope.get("path", "")
    route = scope.get("route")
    template = str(getattr(route, "path_format", None) or getattr(route, "path", None) or "")
    regex = getattr(route, "path_regex", None)
    if template and regex is not None:
        for i, char in enumerate(path):
            if char == "/" and regex.fullmatch(path[i:]):
                return path[:i] + template
        return template
    root = scope.get("root_path", "")
    if route is None and root and path.startswith(root):
        return f"{root}/{{path}}"
    return UNMATCHED


class MetricsMiddleware:
    """Mat çdo kërkesë HTTP sipas rrugës (shablloni, p.sh. /makinat/{ref}, jo URL-ja)."""

    def __init__(self, app: ASGIApp, metrics: Metrics) -> None:
        self.app = app
        self.metrics = metrics

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        start = time.perf_counter()
        status = 500  # nëse aplikacioni hedh gabim para përgjigjes

        async def send_wrapper(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            seconds = time.perf_counter() - start
            route = route_label(scope)
            method = scope["method"] if scope["method"] in KNOWN_METHODS else "OTHER"
            self.metrics.observe_request(method, route, status, seconds)
            if seconds >= SLOW_REQUEST_SECONDS:
                logger.warning(
                    "Kërkesë e ngadaltë: %s %s %.1f s (%d)",
                    scope["method"],
                    route,
                    seconds,
                    status,
                )


# ---------------------------------------------------------------- Formati i Prometheus


def _labels(**values: str) -> str:
    def escape(value: str) -> str:
        return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")

    return "{" + ",".join(f'{k}="{escape(v)}"' for k, v in values.items()) + "}"


def prometheus_lines(metrics: Metrics, version: str) -> Iterable[str]:
    yield "# HELP rental_info Versioni i aplikacionit."
    yield "# TYPE rental_info gauge"
    yield f"rental_info{_labels(version=version)} 1"
    yield "# HELP rental_start_time_seconds Kur u nis procesi (unix time)."
    yield "# TYPE rental_start_time_seconds gauge"
    yield f"rental_start_time_seconds {metrics.started:.0f}"

    yield "# HELP rental_http_request_duration_seconds Koha e përgjigjes sipas rrugës."
    yield "# TYPE rental_http_request_duration_seconds histogram"
    for (method, route), stats in sorted(metrics.routes.items()):
        base = {"method": method, "route": route}
        for bound, cumulative in zip(BUCKETS, stats.buckets, strict=True):
            yield (
                f"rental_http_request_duration_seconds_bucket{_labels(**base, le=str(bound))} "
                f"{cumulative}"
            )
        name = "rental_http_request_duration_seconds"
        yield f"{name}_bucket{_labels(**base, le='+Inf')} {stats.count}"
        yield f"{name}_sum{_labels(**base)} {stats.total_seconds:.6f}"
        yield f"{name}_count{_labels(**base)} {stats.count}"
    yield "# HELP rental_http_server_errors_total Përgjigjet 5xx sipas rrugës."
    yield "# TYPE rental_http_server_errors_total counter"
    for (method, route), stats in sorted(metrics.routes.items()):
        yield f"rental_http_server_errors_total{_labels(method=method, route=route)} {stats.errors}"

    yield "# HELP rental_job_runs_total Ekzekutimet e detyrave në sfond."
    yield "# TYPE rental_job_runs_total counter"
    for name, job in sorted(metrics.jobs.items()):
        yield f"rental_job_runs_total{_labels(job=name)} {job.runs}"
    yield "# HELP rental_job_failures_total Ekzekutimet e dështuara të detyrave në sfond."
    yield "# TYPE rental_job_failures_total counter"
    for name, job in sorted(metrics.jobs.items()):
        yield f"rental_job_failures_total{_labels(job=name)} {job.failures}"
    yield "# HELP rental_job_last_success_timestamp_seconds Suksesi i fundit (0 = asnjëherë)."
    yield "# TYPE rental_job_last_success_timestamp_seconds gauge"
    for name, job in sorted(metrics.jobs.items()):
        yield (
            f"rental_job_last_success_timestamp_seconds{_labels(job=name)} "
            f"{job.last_success or 0:.0f}"
        )
