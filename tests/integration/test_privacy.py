"""Politika e privatësisë dhe pëlqimi për cookies."""

from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from rental.core.config import Settings
from rental.main import create_app

CONSENT_SCRIPT = (
    '<script type="text/plain" data-consent="analytics" src="https://example.com/a.js"></script>'
)


async def _client(settings: Settings) -> AsyncIterator[AsyncClient]:
    app = create_app(settings)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


@pytest.fixture
async def configured(settings: Settings) -> AsyncIterator[AsyncClient]:
    custom = settings.model_copy(
        update={
            "legal_name": "Auto Alba shpk, NIPT L12345678A",
            "contact_email": "info@autoalba.al",
            "data_retention_days": 1095,
        }
    )
    async for c in _client(custom):
        yield c


@pytest.fixture
async def with_consent(settings: Settings, tmp_path: Path) -> AsyncIterator[AsyncClient]:
    partials = tmp_path / "branding" / "templates" / "partials"
    partials.mkdir(parents=True)
    (partials / "consent_scripts.html").write_text(CONSENT_SCRIPT, "utf-8")
    async for c in _client(settings.model_copy(update={"branding_dir": tmp_path / "branding"})):
        yield c


async def test_policy_in_albanian_uses_the_configuration(configured: AsyncClient) -> None:
    page = await configured.get("/privatesia")
    assert page.status_code == 200
    html = page.text
    assert "<h1>Politika e privatësisë</h1>" in html
    assert "Auto Alba shpk, NIPT L12345678A" in html
    assert 'href="mailto:info@autoalba.al"' in html
    assert "<strong>3 vjet</strong>" in html
    assert "faqja publike nuk vendos cookies" in html


async def test_policy_in_english(configured: AsyncClient) -> None:
    html = (await configured.get("/en/privatesia")).text
    assert "<h1>Privacy policy</h1>" in html
    assert "<strong>3 years</strong>" in html
    assert 'href="/en/privatesia"' in html  # lidhja në fund të faqes, në anglisht


async def test_policy_without_retention_period(client: AsyncClient) -> None:
    html = (await client.get("/privatesia")).text
    assert "sa kërkojnë detyrimet tona" in html


async def test_without_optional_scripts_there_is_no_banner(client: AsyncClient) -> None:
    html = (await client.get("/privatesia")).text
    assert 'href="/privatesia">Politika e privatësisë</a>' in html  # fundi i faqes
    assert 'id="consent"' not in html
    assert "consent.js" not in html
    assert "data-consent-open" not in html


async def test_optional_scripts_get_banner_and_preferences(with_consent: AsyncClient) -> None:
    html = (await with_consent.get("/privatesia")).text
    assert 'id="consent"' in html and "consent.js" in html
    assert CONSENT_SCRIPT in html  # i bllokuar (type="text/plain") derisa të pranohet
    assert html.count("data-consent-open") == 2  # fundi i faqes + seksioni i cookies
    assert "<code>cookie_consent</code>" in html


async def test_policy_mentions_longer_blacklist_retention(settings: Settings) -> None:
    custom = settings.model_copy(
        update={"data_retention_days": 1095, "blacklist_retention_days": 1825}
    )
    async for c in _client(custom):
        sq = (await c.get("/privatesia")).text
        en = (await c.get("/en/privatesia")).text
    assert "<strong>3 vjet</strong>" in sq and "<strong>5 vjet</strong>" in sq
    assert "<strong>5 years</strong>" in en


async def test_policy_has_no_blacklist_exception_by_default(configured: AsyncClient) -> None:
    assert "Përjashtim:" not in (await configured.get("/privatesia")).text
