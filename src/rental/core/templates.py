"""Jinja2 me mbishkrim për klientin.

Kërkohet fillimisht në `branding/templates/` të klientit, pastaj te shabllonet standarde.
Kështu një klient mund të ketë faqe kryesore të ndryshme pa prekur kodin e përbashkët.
"""

from pathlib import Path

from fastapi import Request
from fastapi.templating import Jinja2Templates
from jinja2 import ChoiceLoader, Environment, FileSystemLoader, select_autoescape

from rental.core.config import Settings
from rental.core.database import Translated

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
    "picked_up": "Makina u dorëzua",
    "returned": "Makina u kthye",
    "rescheduled": "Datat u ndryshuan",
    "car_changed": "Makina u ndryshua",
    "car_swapped": "Makina u ndërrua gjatë qerasë",
    "notes_updated": "Shënimet u përditësuan",
    "claimed": "U mor në menaxhim",
    "released": "U lirua",
    "assigned": "U caktua",
}


def create_templates(settings: Settings) -> Jinja2Templates:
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
    env.globals["currency"] = settings.currency
    env.globals["default_language"] = settings.default_language
    env.globals["tagline"] = settings.tagline
    env.globals["contact"] = {
        "phone": settings.contact_phone,
        # tel: pa hapësira; wa.me: vetëm shifra
        "phone_href": "tel:"
        + "".join(c for c in settings.contact_phone or "" if c in "+0123456789"),
        "whatsapp": "".join(c for c in settings.contact_whatsapp or "" if c.isdigit()) or None,
        "email": settings.contact_email,
        "address": settings.contact_address,
    }

    def translate(value: Translated | None) -> str:
        # Gjuha e parazgjedhur, përndryshe çfarëdo përkthimi që ekziston.
        if not value:
            return ""
        return value.get(settings.default_language) or next(iter(value.values()))

    env.filters["tr"] = translate
    env.filters["label"] = lambda value: LABELS.get(str(value), str(value))
    # Kohët ruhen në UTC; klientit i shfaqen në zonën e kompanisë.
    env.filters["local"] = lambda value, fmt="%d.%m.%Y %H:%M": value.astimezone(
        settings.tz
    ).strftime(fmt)
    return Jinja2Templates(env=env)


def is_htmx(request: Request) -> bool:
    """HTMX dërgon këtë header; atëherë kthejmë vetëm copën e faqes."""
    return request.headers.get("HX-Request") == "true"
