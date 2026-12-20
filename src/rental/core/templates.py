"""Jinja2 me mbishkrim për klientin.

Kërkohet fillimisht në `branding/templates/` të klientit, pastaj te shabllonet standarde.
Kështu një klient mund të ketë faqe kryesore të ndryshme pa prekur kodin e përbashkët.
"""

from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from fastapi import Request
from fastapi.templating import Jinja2Templates
from jinja2 import ChoiceLoader, Environment, FileSystemLoader, pass_context, select_autoescape
from jinja2.runtime import Context
from markupsafe import Markup

from rental.core.assets import AssetVersions
from rental.core.config import Settings
from rental.core.database import Translated
from rental.core.i18n import Translator, build_translators, localized_path

DEFAULT_TEMPLATES = Path(__file__).resolve().parent.parent / "web" / "templates"

# Etiketat në faqe për vlerat teknike (karburanti, transmisioni...).
# Një klient mund t'i ndryshojë duke mbishkruar shabllonin, pa prekur kodin.
LABELS = {
    "manual": "Manuale",
    "automatic": "Automatike",
    "petrol": "Benzinë",
    "diesel": "Naftë",
    "lpg": "Gaz",
    "petrol_lpg": "Benzinë-gaz",
    "hybrid": "Hibride",
    "electric": "Elektrike",
    "office": "Zyrë",
    "airport": "Aeroport",
    "port": "Port",
    "hotel": "Hotel",
    "other": "Tjetër",
    "per_day": "në ditë",
    "per_booking": "një herë",
    # Pajisjet e makinave (kodet e lira te Car.features; të panjohurat shfaqen si janë)
    "ac": "Kondicioner",
    "climate": "Klimë automatike",
    "bluetooth": "Bluetooth",
    "usb": "USB",
    "gps": "Navigacion GPS",
    "carplay": "Apple CarPlay",
    "android_auto": "Android Auto",
    "cruise_control": "Kontroll i shpejtësisë",
    "parking_sensors": "Sensorë parkimi",
    "rear_camera": "Kamerë mbrapa",
    "heated_seats": "Ndenjëse me ngrohje",
    "sunroof": "Tavan xhami",
    "4x4": "4x4",
    "isofix": "Isofix (karrige fëmije)",
    # Historia e rezervimit
    "created": "U krijua",
    "confirmed": "U konfirmua",
    "cancelled": "U anulua",
    "expired": "Skadoi pa konfirmim",
    "picked_up": "Autovetura u dorëzua",
    "returned": "Autovetura u kthye",
    "rescheduled": "Datat u ndryshuan",
    "car_changed": "Autovetura u ndryshua",
    "car_swapped": "Autovetura u ndërrua gjatë qerasë",
    "notes_updated": "Shënimet u përditësuan",
    "claimed": "U mor në menaxhim",
    "released": "U lirua",
    "assigned": "U caktua",
    "anonymized": "Të dhënat personale u fshinë",
}


def _percent_text(value: Decimal) -> str:
    """10 -> "10", 12.50 -> "12.5" (pa zero të tepërta pas presjes)."""
    text = f"{value:f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def create_templates(
    settings: Settings, translators: dict[str, Translator] | None = None
) -> Jinja2Templates:
    env = Environment(
        loader=ChoiceLoader(
            [
                FileSystemLoader(settings.branding_dir / "templates"),
                FileSystemLoader(DEFAULT_TEMPLATES),
            ]
        ),
        autoescape=select_autoescape(),
    )
    env.globals["company_name"] = settings.company_name
    # Skedarët statikë me hash në URL (cache afatgjatë, shih core/assets.py).
    versions = AssetVersions()
    static_root = DEFAULT_TEMPLATES.parent / "static"
    brand_root = settings.branding_dir / "static"
    env.globals["static_url"] = lambda path: versions.url("/static", static_root, path)
    env.globals["brand_url"] = lambda path: versions.url("/brand", brand_root, path)

    def icon(name: str, label: str | None = None) -> Markup:
        """Ikonë nga static/img/icons.svg; me `label` lexohet nga lexuesit e ekranit."""
        sprite = versions.url("/static", static_root, "img/icons.svg")
        a11y = (
            Markup('role="img" aria-label="{}"').format(label)
            if label
            else Markup('aria-hidden="true"')
        )
        # .format() i escape-on vetë argumentet.
        return Markup(
            '<svg class="icon icon-{0}" {1} focusable="false"><use href="{2}#{0}"></use></svg>'
        ).format(name, a11y, sprite)

    env.globals["icon"] = icon
    env.globals["now_year"] = lambda: datetime.now(settings.tz).year
    env.globals["currency"] = settings.currency
    # Zbritja për qera të gjata (faqja kryesore, faqja e makinës): {"percent": "10", ...}.
    env.globals["discount"] = {
        "percent": _percent_text(settings.long_rental_discount_percent),
        "min_days": settings.long_rental_discount_min_days,
        "active": settings.long_rental_discount_percent > 0,
    }
    env.globals["default_language"] = settings.default_language
    env.globals["tagline"] = settings.tagline
    env.globals["brand_color"] = settings.brand_color

    # Kopertina e faqes kryesore: foto e klientit nëse e ka (branding/static/cover.*),
    # përndryshe ilustrimi i vizatuar me ngjyrat e tij.
    # Ikonat dhe imazhi për rrjetet sociale: të klientit kur i ka te branding/static/,
    # përndryshe ikona e përgjithshme (dhe pa og:image kur s'ka as kopertinë).
    def brand_file(name: str) -> str | None:
        if not (brand_root / name).is_file():
            return None
        return versions.url("/brand", brand_root, name)

    env.globals["favicon_url"] = brand_file("favicon.svg") or versions.url(
        "/static", static_root, "img/favicon.svg"
    )
    env.globals["touch_icon_url"] = brand_file("apple-touch-icon.png")
    env.globals["og_image_url"] = brand_file("og-image.png")
    # Logoja e bardhë për fundin e errët të faqes; pa të, emri i kompanisë si tekst.
    env.globals["logo_white_url"] = brand_file("logo-white.svg")
    env.globals["social_links"] = [
        {"key": key, "name": name, "url": url}
        for key, name, url in (
            ("facebook", "Facebook", settings.social_facebook),
            ("instagram", "Instagram", settings.social_instagram),
            ("tiktok", "TikTok", settings.social_tiktok),
            ("youtube", "YouTube", settings.social_youtube),
        )
        if url
    ]
    # Orari sipas gjuhës: anglishtja ka fushën e vet, gjuhët e tjera marrin atë kryesor.
    env.globals["opening_hours"] = {
        lang: (settings.opening_hours_en if lang == "en" else None) or settings.opening_hours
        for lang in settings.site_languages
    }
    env.globals["legal_name"] = settings.legal_name

    def faq_entity(item: tuple[str, str]) -> dict[str, Any]:
        """(pyetja, përgjigjja) -> Question i schema.org, me përgjigjen si tekst i thjeshtë."""
        question, answer = item
        # Përgjigjet vijnë nga `{% set %}...{% endset %}` (Markup, me lidhje HTML).
        plain = answer.striptags() if isinstance(answer, Markup) else str(answer)
        text = " ".join(plain.split())
        return {
            "@type": "Question",
            "name": question,
            "acceptedAnswer": {"@type": "Answer", "text": text},
        }

    env.filters["faq_entity"] = faq_entity
    # Rregullat e qerasë që përmenden te pyetjet e shpeshta dhe kushtet (nga konfigurimi).
    env.globals["rental_rules"] = {
        "pending_expiry_hours": settings.pending_expiry_hours,
        "max_rental_days": settings.max_rental_days,
        "max_advance_days": settings.max_booking_advance_days,
    }
    env.globals["cover_url"] = next(
        (
            f"/brand/cover.{ext}"
            for ext in ("webp", "jpg", "jpeg", "png")
            if (settings.branding_dir / "static" / f"cover.{ext}").is_file()
        ),
        None,
    )
    env.globals["contact"] = {
        "phone": settings.contact_phone,
        # tel: pa hapësira; wa.me: vetëm shifra
        "phone_href": "tel:"
        + "".join(c for c in settings.contact_phone or "" if c in "+0123456789"),
        "whatsapp": "".join(c for c in settings.contact_whatsapp or "" if c.isdigit()) or None,
        "email": settings.contact_email,
        "address": settings.contact_address,
    }

    # Politika e privatësisë (privacy/policy.<gjuha>.html).
    env.globals["privacy"] = {
        "controller": settings.legal_name or settings.company_name,
        "retention_days": settings.data_retention_days,
        # > retention_days: lista e zezë ruhet më gjatë dhe politika duhet ta thotë.
        "blacklist_days": settings.blacklist_retention_days
        if settings.blacklist_retention_days > settings.data_retention_days > 0
        else 0,
    }
    # Skriptet opsionale të klientit (analitika, chat...): vetëm kur ekziston ky shabllon
    # te branding/templates/ shfaqen banner-i dhe lidhja "Preferencat e cookies".
    env.globals["consent_enabled"] = (
        settings.branding_dir / "templates" / "partials" / "consent_scripts.html"
    ).is_file()

    # ------------------------------------------------ Gjuhët (shih core/i18n.py)
    default = settings.default_language
    if translators is None:
        translators = build_translators(settings.site_languages, default, settings.branding_dir)

    def _lang(context: Context) -> str:
        request = context.get("request")
        lang = getattr(getattr(request, "state", None), "lang", default) if request else default
        return lang if lang in translators else default

    @pass_context
    def gettext(context: Context, message: str, **params: Any) -> str:
        return translators[_lang(context)].gettext(message, **params)

    @pass_context
    def ngettext(context: Context, singular: str, plural: str, n: int, **params: Any) -> str:
        return translators[_lang(context)].ngettext(singular, plural, n, **params)

    @pass_context
    def url(context: Context, path: str) -> str:
        """Lidhje brenda faqes në gjuhën aktuale: url("/makinat") -> "/en/makinat"."""
        return localized_path(path, _lang(context), default)

    @pass_context
    def lang_urls(context: Context) -> list[dict[str, Any]]:
        """E njëjta faqe (me filtrat/datat) në çdo gjuhë: për ndërruesin dhe hreflang."""
        request = context["request"]
        query = f"?{request.url.query}" if request.url.query else ""
        current = _lang(context)
        return [
            {
                "lang": lang,
                "href": localized_path(request.url.path, lang, default) + query,
                "path": localized_path(request.url.path, lang, default),
                "current": lang == current,
            }
            for lang in settings.site_languages
        ]

    @pass_context
    def translate(context: Context, value: Translated | None) -> str:
        """Teksti nga databaza në gjuhën e faqes; përndryshe shqip; përndryshe çfarëdo ka."""
        if not value:
            return ""
        lang = _lang(context)
        return value.get(lang) or value.get(default) or next(iter(value.values()))

    @pass_context
    def label(context: Context, value: object) -> str:
        code = str(getattr(value, "value", value))
        return gettext(context, LABELS.get(code, code))

    env.globals["_"] = gettext
    env.globals["_n"] = ngettext
    env.globals["url"] = url
    env.globals["lang_urls"] = lang_urls
    env.globals["current_lang"] = pass_context(_lang)
    env.filters["tr"] = translate
    env.filters["label"] = label
    # Kohët ruhen në UTC; klientit i shfaqen në zonën e kompanisë.
    env.filters["local"] = lambda value, fmt="%d.%m.%Y %H:%M": value.astimezone(
        settings.tz
    ).strftime(fmt)
    return Jinja2Templates(env=env)


def is_htmx(request: Request) -> bool:
    """HTMX dërgon këtë header; atëherë kthejmë vetëm copën e faqes."""
    return request.headers.get("HX-Request") == "true"
