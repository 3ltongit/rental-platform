"""Shabllonet në disa gjuhë: përkthimet, tekstet nga databaza, lidhjet."""

from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import pytest

from rental.core.config import Settings
from rental.core.i18n import LanguageMiddleware, Translator, localized_path
from rental.core.templates import create_templates


def _render(settings: Settings, source: str, lang: str = "sq", **context: Any) -> str:
    env = create_templates(settings).env
    request = SimpleNamespace(
        state=SimpleNamespace(lang=lang),
        url=SimpleNamespace(path="/makinat", query="kategoria=suv"),
    )
    return env.from_string(source).render(request=request, **context)


def test_tr_uses_page_language_then_default_then_any(settings: Settings) -> None:
    both = {"sq": "Aeroporti", "en": "Airport"}
    assert _render(settings, "{{ v | tr }}", "sq", v=both) == "Aeroporti"
    assert _render(settings, "{{ v | tr }}", "en", v=both) == "Airport"
    assert _render(settings, "{{ v | tr }}", "en", v={"sq": "Zyra"}) == "Zyra"  # pa anglisht
    assert _render(settings, "{{ v | tr }}", "en", v={"it": "Ufficio"}) == "Ufficio"
    assert _render(settings, "{{ v | tr }}", "en", v=None) == ""


def test_gettext_and_labels_follow_language(settings: Settings) -> None:
    assert _render(settings, '{{ _("Autoveturat") }}', "sq") == "Autoveturat"
    assert _render(settings, '{{ _("Autoveturat") }}', "en") == "Cars"
    assert _render(settings, '{{ "diesel" | label }}', "en") == "Diesel"
    assert _render(settings, '{{ "diesel" | label }}', "sq") == "Naftë"


def test_plurals(settings: Settings) -> None:
    source = '{{ _n("{n} autoveturë", "{n} autovetura", count) }}'
    assert _render(settings, source, "sq", count=1) == "1 autoveturë"
    assert _render(settings, source, "sq", count=3) == "3 autovetura"
    assert _render(settings, source, "en", count=1) == "1 car"
    assert _render(settings, source, "en", count=3) == "3 cars"


def test_urls_keep_language_and_query(settings: Settings) -> None:
    assert _render(settings, '{{ url("/makinat") }}', "en") == "/en/makinat"
    assert _render(settings, '{{ url("/") }}', "en") == "/en"
    assert _render(settings, '{{ url("/makinat") }}', "sq") == "/makinat"
    links = _render(settings, "{% for l in lang_urls() %}{{ l.lang }}={{ l.href }};{% endfor %}")
    assert links == "sq=/makinat?kategoria=suv;en=/en/makinat?kategoria=suv;"


def test_translator_falls_back_to_source() -> None:
    t = Translator({"Faleminderit": "Thank you", "Mosha {age}": "Age {age}"})
    assert t.gettext("Faleminderit") == "Thank you"
    assert t.gettext("Pa përkthim") == "Pa përkthim"
    assert t.gettext("Mosha {age}", age=25) == "Age 25"


@pytest.mark.parametrize(
    ("path", "lang", "expected"),
    [("/makinat", "en", "/en/makinat"), ("/", "en", "/en"), ("/makinat", "sq", "/makinat")],
)
def test_localized_path(path: str, lang: str, expected: str) -> None:
    assert localized_path(path, lang, "sq") == expected


@pytest.mark.parametrize(
    ("path", "route", "lang"),
    [
        ("/en/makinat/3-yaris", "/makinat/3-yaris", "en"),
        ("/en", "/", "en"),
        ("/en/", "/", "en"),
        ("/makinat", "/makinat", "sq"),
        ("/english", "/english", "sq"),  # vetëm segmenti i plotë "en"
        ("/admin/en", "/admin/en", "sq"),
        ("/en/admin", "/en/admin", "sq"),  # paneli s'ka version anglisht -> 404
        ("/en/api/v1/cars", "/en/api/v1/cars", "sq"),
    ],
)
async def test_language_middleware_strips_prefix(path: str, route: str, lang: str) -> None:
    seen: dict[str, Any] = {}

    async def app(scope: Any, receive: Any, send: Any) -> None:
        seen.update(path=scope["path"], lang=scope["state"]["lang"])

    await LanguageMiddleware(app, ["sq", "en"], "sq")({"type": "http", "path": path}, None, None)  # type: ignore[arg-type]
    assert (seen["path"], seen["lang"]) == (route, lang)


def test_cover_uses_client_photo_when_present(settings: Settings, tmp_path: Any) -> None:
    assert create_templates(settings).env.globals["cover_url"] is None  # ilustrimi
    branding = tmp_path / "branding"
    (branding / "static").mkdir(parents=True)
    (branding / "static" / "cover.webp").write_bytes(b"x")
    custom = settings.model_copy(update={"branding_dir": branding})
    assert create_templates(custom).env.globals["cover_url"] == "/brand/cover.webp"


def test_html_to_text_keeps_content_and_links() -> None:
    from rental.modules.bookings.emails import html_to_text

    markup = (
        "<html><head><style>p{color:red}</style></head><body>"
        "<h1>Faleminderit!</h1><p>Referenca: <strong>AB12CD34</strong></p>"
        "<table><tr><td>Gjithsej</td><td>120.00 EUR</td></tr></table>"
        '<p><a href="https://shembull.al/makinat">Shiko makinat</a> &amp; më shumë</p>'
        "</body></html>"
    )
    text = html_to_text(markup)
    assert "color:red" not in text and "<" not in text
    assert "Faleminderit!" in text and "Referenca: AB12CD34" in text
    assert "Gjithsej 120.00 EUR" in text
    assert "Shiko makinat (https://shembull.al/makinat) & më shumë" in text


@pytest.mark.parametrize(
    ("percent", "text", "active"),
    [("10", "10", True), ("12.50", "12.5", True), ("100", "100", True), ("0", "0", False)],
)
def test_discount_from_settings_is_shown_without_trailing_zeros(
    settings: Settings, percent: str, text: str, active: bool
) -> None:
    configured = settings.model_copy(update={"long_rental_discount_percent": Decimal(percent)})
    discount = create_templates(configured).env.globals["discount"]
    assert (discount["percent"], discount["active"]) == (text, active)  # type: ignore[index]
