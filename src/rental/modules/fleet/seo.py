"""Për motorët e kërkimit: robots.txt dhe sitemap.xml (faqet publike në çdo gjuhë)."""

from xml.sax.saxutils import escape, quoteattr

from fastapi import APIRouter, Request
from fastapi.responses import PlainTextResponse, Response

from rental.core.config import Settings
from rental.core.i18n import localized_path
from rental.modules.fleet.deps import FleetServiceDep
from rental.modules.pages.web import PAGE_PATHS

router = APIRouter(tags=["web"], include_in_schema=False)

# Faqet pa vlerë në kërkim: formulari i rezervimit, paneli, API-ja.
PRIVATE_PATHS = ("/rezervo/",)


def _settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


@router.get("/robots.txt", response_class=PlainTextResponse)
async def robots(request: Request) -> str:
    settings = _settings(request)
    site = settings.site_url.rstrip("/")
    lines = ["User-agent: *", "Disallow: /admin", "Disallow: /api/"]
    for lang in settings.site_languages:
        for path in PRIVATE_PATHS:
            lines.append(f"Disallow: {localized_path(path, lang, settings.default_language)}")
    lines += ["", f"Sitemap: {site}/sitemap.xml", ""]
    return "\n".join(lines)


@router.get("/sitemap.xml")
async def sitemap(request: Request, fleet: FleetServiceDep) -> Response:
    """Çdo faqe një herë për çdo gjuhë, me lidhjet hreflang drejt versioneve të tjera."""
    settings = _settings(request)
    site = settings.site_url.rstrip("/")
    languages, default = settings.site_languages, settings.default_language
    pages = [
        "/",
        "/makinat",
        *PAGE_PATHS,
        "/privatesia",
        *(f"/makinat/{car.slug}" for car in await fleet.list_cars()),
    ]

    entries = []
    for page in pages:
        alternates = "".join(
            f'<xhtml:link rel="alternate" hreflang={quoteattr(lang)} '
            f"href={quoteattr(site + localized_path(page, lang, default))}/>"
            for lang in languages
        )
        for lang in languages:
            loc = escape(site + localized_path(page, lang, default))
            entries.append(f"<url><loc>{loc}</loc>{alternates}</url>")

    body = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" '
        'xmlns:xhtml="http://www.w3.org/1999/xhtml">\n' + "\n".join(entries) + "\n</urlset>\n"
    )
    return Response(body, media_type="application/xml")
