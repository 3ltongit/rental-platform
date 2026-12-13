"""Formularët e panelit të përshkruar si të dhëna.

Çdo formular është një listë `FormField`. Nga kjo:
- shablloni `admin/_form_fields.html` shfaq fushat (me vlerat dhe gabimet),
- `parse_form()` e kthen formularin e dërguar në dict për skemën Pydantic,
- `values_from()` merr vlerat nga një objekt ekzistues (për ndryshim),
- `field_errors()` i kthen gabimet e Pydantic në mesazhe pranë fushave.

Validimi mbetet te skemat (CarCreate, CarUpdate...): paneli dhe API-ja zbatojnë
saktësisht të njëjtat rregulla.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import Enum
from typing import Any, Literal

from pydantic import ValidationError

Kind = Literal[
    "text", "number", "decimal", "date", "select", "checkbox", "textarea", "translated", "list"
]


@dataclass(frozen=True)
class FormField:
    name: str
    label: str
    kind: Kind = "text"
    required: bool = False
    help: str | None = None
    group: str = ""
    # Për "select": lista (vlera, etiketa); funksion kur varet nga databaza.
    options: Sequence[tuple[str, str]] | None = None
    wide: bool = False  # zë gjithë rreshtin
    attrs: Mapping[str, str] = field(default_factory=dict)  # p.sh. {"min": "0"}


def _clean(value: str) -> str | None:
    value = value.strip()
    return value or None


def parse_form(
    fields: Sequence[FormField], form: Mapping[str, Any], languages: Sequence[str]
) -> dict[str, Any]:
    """Formulari HTML -> dict për skemën. Fushat bosh bëhen None (skema vendos nëse lejohen)."""
    data: dict[str, Any] = {}
    for f in fields:
        if f.kind == "checkbox":
            data[f.name] = f.name in form
        elif f.kind == "translated":
            texts = {lang: _clean(str(form.get(f"{f.name}__{lang}", ""))) for lang in languages}
            present = {lang: text for lang, text in texts.items() if text}
            data[f.name] = present or None
        elif f.kind == "list":
            raw = str(form.get(f.name, ""))
            data[f.name] = [item.strip() for item in raw.split(",") if item.strip()]
        else:
            data[f.name] = _clean(str(form.get(f.name, "")))
    return data


def _as_text(value: Any) -> Any:
    if value is None:
        return ""
    if isinstance(value, Enum):
        return str(value.value)
    if isinstance(value, bool):
        return value
    if isinstance(value, (Decimal, int, date)):
        return str(value)
    if isinstance(value, list):
        return ", ".join(str(v) for v in value)
    return value  # str ose dict (tekst shumëgjuhësh)


def values_from(fields: Sequence[FormField], obj: object) -> dict[str, Any]:
    """Vlerat e një objekti ekzistues, në formën që i pret shablloni."""
    return {f.name: _as_text(getattr(obj, f.name, None)) for f in fields}


def values_from_form(
    fields: Sequence[FormField], form: Mapping[str, Any], languages: Sequence[str]
) -> dict[str, Any]:
    """Vlerat e dërguara, që formulari të rishfaqet ashtu siç u plotësua."""
    values: dict[str, Any] = {}
    for f in fields:
        if f.kind == "checkbox":
            values[f.name] = f.name in form
        elif f.kind == "translated":
            values[f.name] = {lang: str(form.get(f"{f.name}__{lang}", "")) for lang in languages}
        else:
            values[f.name] = str(form.get(f.name, ""))
    return values


_MESSAGES: dict[str, str] = {
    "missing": "Kjo fushë është e detyrueshme.",
    "string_too_short": "Teksti është shumë i shkurtër.",
    "string_too_long": "Teksti është shumë i gjatë.",
    "string_pattern_mismatch": "Formati nuk është i saktë.",
    "int_parsing": "Shkruani një numër të plotë.",
    "decimal_parsing": "Shkruani një numër (p.sh. 35.50).",
    "date_from_datetime_parsing": "Data nuk është e vlefshme.",
    "date_parsing": "Data nuk është e vlefshme.",
    "greater_than": "Vlera duhet të jetë më e madhe.",
    "greater_than_equal": "Vlera është shumë e vogël.",
    "less_than_equal": "Vlera është shumë e madhe.",
    "decimal_max_places": "Lejohen deri në 2 shifra pas presjes.",
    "enum": "Zgjidhni një nga mundësitë.",
    "dict_type": "Kjo fushë është e detyrueshme.",
}


def field_errors(exc: ValidationError) -> dict[str, str]:
    """Gabimet e Pydantic -> {emri_i_fushës: mesazh}; gabimet e përgjithshme te "__form__"."""
    errors: dict[str, str] = {}
    for error in exc.errors():
        name = next((p for p in error["loc"] if isinstance(p, str)), "__form__")
        if error["type"] in _MESSAGES:
            message = _MESSAGES[error["type"]]
        else:
            message = str(error["msg"]).removeprefix("Value error, ")
        # Gabimet e validatorëve të modelit (p.sh. kufiri i km) s'kanë fushë.
        errors.setdefault(name if error["loc"] else "__form__", message)
    return errors
