"""Metrikat në memorie: koha e përgjigjes, detyrat në sfond, formati i Prometheus."""

import asyncio
from datetime import timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr

from rental.core.config import Settings
from rental.core.metrics import UNMATCHED, Metrics, RouteStats, prometheus_lines
from rental.main import create_app
from rental.modules.bookings.jobs import run_periodically


def test_route_stats_average_quantile_and_errors() -> None:
    stats = RouteStats()
    for seconds in [0.01] * 90 + [0.3] * 9 + [20.0]:
        stats.observe(seconds, 200)
    stats.observe(0.02, 503)
    assert stats.count == 101 and stats.errors == 1
    assert stats.quantile(0.5) == 0.05
    assert stats.quantile(0.95) == 0.5  # 99 nga 101 brenda 0.5 s
    assert stats.quantile(1.0) is None  # një kërkesë mbi 10 s
    assert RouteStats().quantile(0.95) == 0.0
    assert stats.average == pytest.approx((0.9 + 2.7 + 20 + 0.02) / 101)


def test_jobs_record_successes_and_failures() -> None:
    metrics = Metrics()
    metrics.job_succeeded("email_outbox", 0.2)
    metrics.job_failed("email_outbox", 0.1, ConnectionError("db ra"))
    job = metrics.jobs["email_outbox"]
    assert (job.runs, job.failures, job.last_error) == (2, 1, "ConnectionError: db ra")
    assert job.last_success is not None and job.last_failure is not None


def test_prometheus_format() -> None:
    metrics = Metrics()
    metrics.observe_request("GET", '/makinat/{ref}"x', 200, 0.07)
    metrics.observe_request("GET", '/makinat/{ref}"x', 500, 3.0)
    metrics.job_failed("pending_expiry", 0.1, RuntimeError("x"))
    text = "\n".join(prometheus_lines(metrics, "1.2.3"))
    labels = 'method="GET",route="/makinat/{ref}\\"x"'  # thonjëzat escape-ohen
    assert 'rental_info{version="1.2.3"} 1' in text
    assert f'rental_http_request_duration_seconds_bucket{{{labels},le="0.05"}} 0' in text
    assert f'rental_http_request_duration_seconds_bucket{{{labels},le="0.1"}} 1' in text
    assert f'rental_http_request_duration_seconds_bucket{{{labels},le="+Inf"}} 2' in text
    assert f"rental_http_request_duration_seconds_count{{{labels}}} 2" in text
    assert f"rental_http_server_errors_total{{{labels}}} 1" in text
    assert 'rental_job_failures_total{job="pending_expiry"} 1' in text
    assert 'rental_job_last_success_timestamp_seconds{job="pending_expiry"} 0' in text


async def test_middleware_labels_requests_by_route_template(settings: Settings) -> None:
    app = create_app(settings)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        await c.get("/health")
        await c.get("/en/privatesia")  # pa prefiksin e gjuhës
        await c.get("/nuk-ekziston-123")
        await c.get("/nuk-ekziston-456")
        await c.get("/static/css/app.css")
    routes = app.state.metrics.routes
    assert routes[("GET", "/health")].count == 1
    assert routes[("GET", "/privatesia")].count == 1
    assert routes[("GET", UNMATCHED)].count == 2  # 404-at s'krijojnë seri të reja
    assert routes[("GET", "/static/{path}")].count == 1


async def test_metrics_endpoint_requires_its_own_token(settings: Settings) -> None:
    # Pa RENTAL_METRICS_TOKEN: /metrics s'hapet, as me çelësin e adminit.
    app = create_app(settings)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        assert (await c.get("/metrics")).status_code == 401
        admin_key = {"Authorization": "Bearer test-admin-key", "X-API-Key": "test-admin-key"}
        assert (await c.get("/metrics", headers=admin_key)).status_code == 401

    with_token = settings.model_copy(update={"metrics_token": SecretStr("m" * 40)})
    app = create_app(with_token)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        wrong = await c.get("/metrics", headers={"Authorization": "Bearer gabim"})
        assert wrong.status_code == 401
        admin = await c.get("/metrics", headers={"Authorization": "Bearer test-admin-key"})
        assert admin.status_code == 401  # çelësi i adminit s'vlen këtu


async def test_unknown_methods_share_one_series(settings: Settings) -> None:
    app = create_app(settings)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        for i in range(20):
            await c.request(f"X{i}", "/health")
        await c.request("GET", "/health")
    routes = app.state.metrics.routes
    assert routes[("OTHER", "/health")].count == 20
    assert {method for method, _ in routes} == {"OTHER", "GET"}


async def test_periodic_job_reports_to_metrics() -> None:
    metrics = Metrics()
    runs = 0
    done = asyncio.Event()

    async def job() -> None:
        nonlocal runs
        runs += 1
        if runs == 1:
            raise RuntimeError("databaza s'përgjigjet")
        if runs == 3:
            done.set()

    task = asyncio.create_task(
        run_periodically(job, timedelta(milliseconds=1), name="test", metrics=metrics)
    )
    await asyncio.wait_for(done.wait(), timeout=10)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    stats = metrics.jobs["test"]
    assert stats.failures == 1 and stats.runs >= 3
    assert stats.last_error == "RuntimeError: databaza s'përgjigjet"


async def test_routes_of_prefixed_routers_keep_the_prefix(settings: Settings) -> None:
    app = create_app(settings)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        await c.get("/metrics")  # 401, por rruga njihet
        await c.get("/api/v1/bookings/123", headers={"X-API-Key": "gabim"})
    routes = app.state.metrics.routes
    assert ("GET", "/metrics") in routes
    assert ("GET", "/api/v1/bookings/{booking_id}") in routes
