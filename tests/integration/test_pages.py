"""Koka, fundi dhe faqet informuese (pyetjet e shpeshta, kushtet)."""

import json
import re
from collections.abc import AsyncIterator

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError

from rental.core.config import Settings
from rental.main import create_app


@pytest.fixture
async def site(settings: Settings) -> AsyncIterator[AsyncClient]:
    custom = settings.model_copy(
        update={
            "contact_phone": "+355 69 000 0000",
            "opening_hours": "Çdo ditë, 08:00-22:00",
            "opening_hours_en": "Every day, 08:00-22:00",
            "social_instagram": "https://www.instagram.com/shembull",
            "social_tiktok": "https://www.tiktok.com/@shembull",
            "legal_name": "Shembull shpk",
            "pending_expiry_hours": 12,
        }
    )
    app = create_app(custom)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


async def test_header_and_footer_links(site: AsyncClient) -> None:
    html = (await site.get("/pyetje-te-shpeshta")).text
    nav = html[html.index('id="site-nav"') : html.index("</nav>")]
    for path in ("/makinat", "/pyetje-te-shpeshta", "/kontakt"):
        assert f'href="{path}"' in nav
    assert 'aria-current="page">Pyetje të shpeshta' in nav
    assert 'class="menu-toggle" aria-controls="site-nav" aria-expanded="false" hidden' in html
    footer = html[html.index('<footer class="site-footer">') :]
    assert 'href="/kushtet-e-qerase"' in footer and 'href="/privatesia"' in footer
    assert 'aria-label="Instagram"' in footer and 'aria-label="TikTok"' in footer
    assert "Facebook" not in footer  # pa lidhje: s'shfaqet
    assert "Çdo ditë, 08:00-22:00" in footer
    assert "© " in footer and "Shembull shpk" in footer


async def test_footer_in_english_uses_english_hours(site: AsyncClient) -> None:
    footer = (await site.get("/en/kushtet-e-qerase")).text.split('<footer class="site-footer">')[1]
    assert "Every day, 08:00-22:00" in footer and 'href="/en/kontakt"' in footer


async def test_faq_page_with_structured_data(site: AsyncClient) -> None:
    html = (await site.get("/pyetje-te-shpeshta")).text
    assert "<h1>Pyetje të shpeshta</h1>" in html
    assert "brenda 12 orësh anulohen vetë" in html  # nga konfigurimi
    data = json.loads(
        re.search(r'<script type="application/ld\+json">(.*?)</script>', html, re.S).group(1)
    )  # type: ignore[union-attr]
    assert data["@type"] == "FAQPage" and len(data["mainEntity"]) == 9
    answers = " ".join(q["acceptedAnswer"]["text"] for q in data["mainEntity"])
    assert "<a" not in answers and "na kontaktoni" in answers  # teksti pa HTML


async def test_faq_and_terms_in_english(site: AsyncClient) -> None:
    faq = (await site.get("/en/pyetje-te-shpeshta")).text
    terms = (await site.get("/en/kushtet-e-qerase")).text
    assert "<h1>Frequently asked questions</h1>" in faq
    assert "<h1>Rental terms</h1>" in terms and "within 12 hours" in terms


async def test_terms_page(site: AsyncClient) -> None:
    html = (await site.get("/kushtet-e-qerase")).text
    assert "<h1>Kushtet e qerasë</h1>" in html
    assert "toleranca për kthimin është 59 minuta" in html


def test_social_links_must_be_https() -> None:
    with pytest.raises(ValidationError, match="https://"):
        Settings(admin_api_key="k", social_facebook="facebook.com/x")  # type: ignore[arg-type]
