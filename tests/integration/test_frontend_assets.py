"""Skedarët statikë me version, ikonat, header-at e sigurisë, robots.txt (pa databazë)."""

import re
from pathlib import Path

from httpx import AsyncClient

from rental.core.assets import LONG_CACHE, SHORT_CACHE, AssetVersions
from rental.core.config import Settings
from rental.core.security import SECURITY_HEADERS
from rental.core.templates import create_templates


async def test_versioned_static_files_are_cached_for_a_year(client: AsyncClient) -> None:
    versioned = await client.get("/static/css/app.css?v=abc123")
    plain = await client.get("/static/css/app.css")
    assert versioned.headers["cache-control"] == LONG_CACHE
    assert plain.headers["cache-control"] == SHORT_CACHE


def test_asset_url_changes_when_the_file_changes(tmp_path: Path) -> None:
    (tmp_path / "app.css").write_text("body { color: red }")
    versions = AssetVersions()
    first = versions.url("/static", tmp_path, "app.css")
    assert re.fullmatch(r"/static/app\.css\?v=[0-9a-f]{10}", first)
    assert versions.url("/static", tmp_path, "app.css") == first  # e njëjta përmbajtje
    (tmp_path / "app.css").write_text("body { color: blue }")
    assert versions.url("/static", tmp_path, "app.css") != first
    # Skedar që s'ekziston (p.sh. klienti pa theme.css): lidhje pa version, pa gabim.
    assert versions.url("/brand", tmp_path, "theme.css") == "/brand/theme.css"


def test_icon_is_hidden_from_screen_readers_unless_labelled(settings: Settings) -> None:
    icon = create_templates(settings).env.globals["icon"]
    hidden = str(icon("pin"))  # type: ignore[operator]
    assert 'aria-hidden="true"' in hidden and "#pin" in hidden
    labelled = str(icon("phone", label='Tel "<b>"'))  # type: ignore[operator]
    assert 'role="img"' in labelled and "&lt;b&gt;" in labelled and "<b>" not in labelled


async def test_security_headers_on_every_response(client: AsyncClient) -> None:
    for path in ("/health", "/static/css/app.css", "/admin/hyrja"):
        response = await client.get(path)
        for name, value in SECURITY_HEADERS.items():
            assert response.headers[name] == value, (path, name)


async def test_robots_txt_hides_private_pages_and_points_to_sitemap(client: AsyncClient) -> None:
    text = (await client.get("/robots.txt")).text
    for line in ("Disallow: /admin", "Disallow: /rezervo/", "Disallow: /en/rezervo/"):
        assert line in text
    assert "Sitemap: http://localhost:8000/sitemap.xml" in text
