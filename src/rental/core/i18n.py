"""Faqja publike në disa gjuhë.

- Gjuha e parazgjedhur (shqip) s'ka prefiks: /makinat. Të tjerat po: /en/makinat.
  `LanguageMiddleware` e heq prefiksin para rrugëve, që asnjë rrugë të mos dyfishohet,
  dhe e vendos gjuhën te `request.state.lang`.
- Tekstet: burimi është shqipja; përkthimet janë te `rental/web/locales/<gjuha>.json`
  ({"Autoveturat": "Cars"}), dhe klienti mund t'i mbishkruajë te `branding/locales/<gjuha>.json`.
  Kur mungon një përkthim shfaqet shqipja.
- Shumësi: `ngettext("{n} autoveturë", "{n} makina", n)`. Në katalog, forma njëjës është çelësi
  dhe shumësi ka prapashtesën "|plural":
  {"{n} autoveturë": "{n} car", "{n} autoveturë|plural": "{n} cars"}.
"""

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from starlette.types import ASGIApp, Receive, Scope, Send

LOCALES_DIR = Path(__file__).resolve().parent.parent / "web" / "locales"
PLURAL_SUFFIX = "|plural"

Catalogs = dict[str, dict[str, str]]


def load_catalogs(languages: Sequence[str], default: str, branding_dir: Path) -> Catalogs:
    catalogs: Catalogs = {}
    for lang in languages:
        if lang == default:
            continue  # burimi: s'ka nevojë për katalog
        catalog: dict[str, str] = {}
        for folder in (LOCALES_DIR, branding_dir / "locales"):  # klienti mbishkruan
            path = folder / f"{lang}.json"
            if path.is_file():
                catalog |= json.loads(path.read_text(encoding="utf-8"))
        catalogs[lang] = catalog
    return catalogs


class Translator:
    def __init__(self, catalog: Mapping[str, str] | None) -> None:
        self.catalog = catalog or {}

    def gettext(self, message: str, **params: Any) -> str:
        text = self.catalog.get(message) or message
        return text.format(**params) if params else text

    def ngettext(self, singular: str, plural: str, n: int, **params: Any) -> str:
        if n == 1:
            text = self.catalog.get(singular) or singular
        else:
            text = self.catalog.get(singular + PLURAL_SUFFIX) or plural
        return text.format(n=n, **params)


def lang_prefix(lang: str, default: str) -> str:
    return "" if lang == default else f"/{lang}"


def localized_path(path: str, lang: str, default: str) -> str:
    """ "/makinat" -> "/en/makinat" në anglisht; "/" -> "/en"."""
    prefix = lang_prefix(lang, default)
    if not prefix:
        return path
    return prefix if path == "/" else prefix + path


# Këto s'kanë version sipas gjuhës: /en/admin, /en/api... -> 404, jo paneli/API-ja.
UNPREFIXED = frozenset(
    {"admin", "api", "static", "media", "brand", "health", "metrics", "robots.txt", "sitemap.xml"}
)


class LanguageMiddleware:
    """/en/makinat -> rruga /makinat me request.state.lang = "en"."""

    def __init__(self, app: ASGIApp, languages: Sequence[str], default: str) -> None:
        self.app = app
        self.prefixed = {lang for lang in languages if lang != default}
        self.default = default

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            lang = self.default
            path: str = scope["path"]
            first, _, rest = path.lstrip("/").partition("/")
            if first in self.prefixed and rest.partition("/")[0] not in UNPREFIXED:
                lang = first
                path = "/" + rest
                scope = dict(scope)
                scope["path"] = path
                scope["raw_path"] = path.encode()
            scope.setdefault("state", {})["lang"] = lang
        await self.app(scope, receive, send)


def build_translators(
    languages: Sequence[str], default: str, branding_dir: Path
) -> dict[str, Translator]:
    catalogs = load_catalogs(languages, default, branding_dir)
    return {lang: Translator(catalogs.get(lang)) for lang in languages}


def request_lang(request: Any) -> str:
    state = getattr(request, "state", None)
    return str(getattr(state, "lang", "") or request.app.state.settings.default_language)


def translator_for(request: Any) -> Translator:
    """Përkthyesi i gjuhës së kërkesës (për tekstet që krijohen në Python)."""
    translators: dict[str, Translator] = request.app.state.translators
    return translators.get(request_lang(request)) or Translator(None)


def translate_error(request: Any, exc: Any) -> str:
    """DomainError -> mesazh në gjuhën e faqes (me parametrat e tij)."""
    return translator_for(request).gettext(exc.template, **exc.params)
