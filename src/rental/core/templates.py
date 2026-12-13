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

    def translate(value: Translated | None) -> str:
        # Gjuha e parazgjedhur, përndryshe çfarëdo përkthimi që ekziston.
        if not value:
            return ""
        return value.get(settings.default_language) or next(iter(value.values()))

    env.filters["tr"] = translate
    return Jinja2Templates(env=env)


def is_htmx(request: Request) -> bool:
    """HTMX dërgon këtë header; atëherë kthejmë vetëm copën e faqes."""
    return request.headers.get("HX-Request") == "true"
