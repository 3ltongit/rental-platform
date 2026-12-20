"""Pika e hyrjes: `uvicorn --factory rental.main:create_app`."""

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from importlib.metadata import version

from fastapi import APIRouter, FastAPI, status
from fastapi.responses import JSONResponse
from sqlalchemy import text

from rental.core.assets import CachedStaticFiles
from rental.core.config import Settings, get_settings
from rental.core.database import create_engine, create_sessionmaker
from rental.core.email import create_sender
from rental.core.exceptions import register_exception_handlers
from rental.core.i18n import LanguageMiddleware, build_translators
from rental.core.logs import configure_logging
from rental.core.metrics import Metrics, MetricsMiddleware
from rental.core.pow import ReplayGuard
from rental.core.ratelimit import RateLimiter
from rental.core.security import SecurityHeadersMiddleware
from rental.core.templates import DEFAULT_TEMPLATES, create_templates
from rental.modules.bookings import admin_web as bookings_admin_web
from rental.modules.bookings import api as bookings_api
from rental.modules.bookings import jobs as bookings_jobs
from rental.modules.bookings import web as bookings_web
from rental.modules.bookings.emails import EmailRenderer, send_due_emails
from rental.modules.bookings.retention import RETENTION_CHECK_INTERVAL, anonymize_expired_data
from rental.modules.fleet import admin_web as fleet_admin_web
from rental.modules.fleet import api as fleet_api
from rental.modules.fleet import seo as fleet_seo
from rental.modules.pages import web as pages_web
from rental.modules.privacy import web as privacy_web
from rental.modules.staff import web as staff_web
from rental.modules.staff.auth import register_auth
from rental.modules.system import web as system_web

logger = logging.getLogger(__name__)

# /health/ready: sa pret databazën para se të thotë "s'jam gati".
READY_TIMEOUT_SECONDS = 3


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)
    engine = create_engine(settings.database_url, echo=settings.debug)
    sessionmaker = create_sessionmaker(engine)
    metrics = Metrics()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        tasks: list[asyncio.Task[None]] = []
        if settings.pending_expiry_hours:
            max_age = timedelta(hours=settings.pending_expiry_hours)
            tasks.append(
                asyncio.create_task(
                    bookings_jobs.run_periodically(
                        lambda: bookings_jobs.expire_pending_bookings(sessionmaker, max_age),
                        bookings_jobs.EXPIRY_CHECK_INTERVAL,
                        name="pending_expiry",
                        metrics=metrics,
                    )
                )
            )
        # Afati i ruajtjes së të dhënave personale (shih modules/bookings/retention.py).
        if settings.data_retention_days:
            retention = timedelta(days=settings.data_retention_days)
            blacklist = timedelta(days=settings.blacklist_retention_days) or None
            tasks.append(
                asyncio.create_task(
                    bookings_jobs.run_periodically(
                        lambda: anonymize_expired_data(sessionmaker, retention, blacklist),
                        RETENTION_CHECK_INTERVAL,
                        name="data_retention",
                        metrics=metrics,
                    )
                )
            )
        # Kutia dalëse e emaileve (shih modules/bookings/emails.py).
        if settings.email_send_interval_seconds:
            renderer = EmailRenderer(app.state.templates, settings)
            tasks.append(
                asyncio.create_task(
                    bookings_jobs.run_periodically(
                        lambda: send_due_emails(
                            sessionmaker, app.state.email_sender, renderer, now=datetime.now(UTC)
                        ),
                        timedelta(seconds=settings.email_send_interval_seconds),
                        name="email_outbox",
                        metrics=metrics,
                    )
                )
            )
        yield
        for task in tasks:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        await engine.dispose()

    app = FastAPI(
        title=f"{settings.company_name} API",
        version=version("rental"),
        debug=settings.debug,
        lifespan=lifespan,
        # Në prodhim pa dokumentacion publik: s'ka pse t'i tregojë kujtdo endpoint-et e adminit.
        docs_url=None if settings.environment == "prod" else "/api/docs",
        openapi_url=None if settings.environment == "prod" else "/api/openapi.json",
    )
    app.state.settings = settings
    app.state.sessionmaker = sessionmaker
    app.state.metrics = metrics
    app.state.email_sender = create_sender(settings)  # testet e zëvendësojnë
    app.state.booking_limiter = (
        RateLimiter(settings.booking_rate_limit, window=3600)
        if settings.booking_rate_limit
        else None
    )
    app.state.booking_pow_guard = ReplayGuard()  # zgjidhjet e përdorura (core/pow.py)
    app.state.translators = build_translators(
        settings.site_languages, settings.default_language, settings.branding_dir
    )
    app.state.templates = create_templates(settings, app.state.translators)

    register_exception_handlers(app)
    # E para = më e brendshmja: sheh rrugën e gjetur (pas LanguageMiddleware), p.sh. /makinat.
    app.add_middleware(MetricsMiddleware, metrics=metrics)
    app.add_middleware(SecurityHeadersMiddleware)
    # /en/... -> rrugët e zakonshme me request.state.lang = "en" (shih core/i18n.py)
    app.add_middleware(
        LanguageMiddleware,
        languages=settings.site_languages,
        default=settings.default_language,
    )
    register_auth(app)

    # JSON API: për aplikacionin celular dhe integrime.
    api_v1 = APIRouter(prefix="/api/v1")
    api_v1.include_router(fleet_api.router)
    api_v1.include_router(fleet_api.categories_router)
    api_v1.include_router(fleet_api.locations_router)
    api_v1.include_router(bookings_api.router)
    api_v1.include_router(bookings_api.admin_router)
    api_v1.include_router(bookings_api.extras_router)
    app.include_router(api_v1)

    # Faqet web (HTML + HTMX) dhe robots.txt/sitemap.xml.
    app.include_router(bookings_web.router)
    app.include_router(fleet_seo.router)
    app.include_router(privacy_web.router)
    app.include_router(pages_web.router)

    # Paneli i adminit (login me llogari stafi).
    app.include_router(staff_web.router)
    app.include_router(bookings_admin_web.router)
    app.include_router(fleet_admin_web.router)
    app.include_router(system_web.admin_router)
    app.include_router(system_web.router)

    # Skedarët statikë: të përbashkët + ata të klientit (logo, theme.css). Me `?v=<hash>`
    # (static_url/brand_url në shabllone) ruhen një vit në cache (core/assets.py).
    app.mount("/static", CachedStaticFiles(directory=DEFAULT_TEMPLATES.parent / "static"), "static")
    # Fotot e ngarkuara: emrat (uuid) s'ripërdoren kurrë, ndaj cache-i është gjithmonë i gjatë.
    settings.media_dir.mkdir(parents=True, exist_ok=True)
    app.mount(
        "/media", CachedStaticFiles(directory=settings.media_dir, immutable_names=True), "media"
    )
    branding_static = settings.branding_dir / "static"
    if branding_static.is_dir():
        app.mount("/brand", CachedStaticFiles(directory=branding_static), "brand")

    @app.get("/health", tags=["system"])
    async def health() -> dict[str, str]:
        """Liveness: procesi përgjigjet. S'prek databazën (një DB e rënë s'e rinis app-in)."""
        return {"status": "ok", "version": app.version}

    @app.get("/health/ready", tags=["system"], response_model=None)
    async def ready() -> dict[str, str] | JSONResponse:
        """Readiness: aplikacioni mund të shërbejë, d.m.th. databaza përgjigjet."""
        try:
            async with asyncio.timeout(READY_TIMEOUT_SECONDS), engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
        except Exception:
            logger.warning("readiness: databaza s'përgjigjet", exc_info=True)
            return JSONResponse(
                {"status": "unavailable", "version": app.version},
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        return {"status": "ok", "version": app.version}

    return app
