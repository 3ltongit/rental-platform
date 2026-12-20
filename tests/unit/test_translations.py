"""Çdo tekst që sheh klienti duhet të ketë përkthim anglisht (dhe të njëjtat parametra)."""

import json
import re
import string
from pathlib import Path

import pytest

from rental.core.templates import LABELS

ROOT = Path(__file__).resolve().parents[2] / "src" / "rental"
TEMPLATES = ROOT / "web" / "templates"
CATALOG: dict[str, str] = json.loads((ROOT / "web" / "locales" / "en.json").read_text("utf-8"))

# Kodi Python ku krijohen mesazhe që mund të shfaqen në faqen publike.
PUBLIC_PYTHON = [
    "modules/bookings/web.py",
    "modules/bookings/deps.py",
    "modules/bookings/service.py",
    "modules/bookings/schemas.py",
    "modules/bookings/pricing.py",
    "modules/bookings/repository.py",
    "modules/customers/service.py",
]
# Etiketat e historisë shfaqen vetëm në panel (shqip).
ADMIN_ONLY_LABELS = {
    "created", "confirmed", "cancelled", "expired", "picked_up", "returned", "rescheduled",
    "car_changed", "car_swapped", "notes_updated", "claimed", "released", "assigned", "anonymized",
}  # fmt: skip


def _public_templates() -> list[Path]:
    return [p for p in TEMPLATES.rglob("*.html") if "admin" not in p.relative_to(TEMPLATES).parts]


def _template_keys() -> set[str]:
    keys: set[str] = set()
    for path in _public_templates():
        text = path.read_text("utf-8")
        for m in re.finditer(r"""_n\(\s*(["'])(.*?)\1\s*,\s*(["'])(.*?)\3""", text):
            keys |= {m.group(2), m.group(2) + "|plural"}
        keys |= {m.group(2) for m in re.finditer(r"""(?<![\w.])_\(\s*(["'])(.*?)\1""", text)}
    return keys


def _python_keys() -> set[str]:
    pattern = re.compile(
        r"""(?:DomainError|ConflictError|NotFoundError|ForbiddenError|TooManyRequestsError|ValueError)"""
        r"""\(\s*"""
        r"""((?:"[^"]*"\s*)+)|error\s*=\s*"([^"]+)"|return\s+"([^"]+)"|message="([^"]+)\""""
    )
    keys = set()
    for rel in PUBLIC_PYTHON:
        for m in pattern.finditer((ROOT / rel).read_text("utf-8")):
            if m.group(1):  # mund të jetë i ndarë në disa rreshta "..." "..."
                keys.add("".join(re.findall(r'"([^"]*)"', m.group(1))))
            else:
                keys.add(next(g for g in m.groups()[1:] if g))
    # Gabime nga flota që arrijnë te klienti (makina/pika që s'ekziston).
    return keys | {"Autovetura nuk u gjet.", "Pika e marrjes/dorëzimit nuk u gjet."}


def _label_keys() -> set[str]:
    return {text for code, text in LABELS.items() if code not in ADMIN_ONLY_LABELS}


@pytest.mark.parametrize(
    "source", [_template_keys, _python_keys, _label_keys], ids=["shabllonet", "kodi", "etiketat"]
)
def test_every_public_text_has_english_translation(source: object) -> None:
    keys = source()  # type: ignore[operator]
    assert keys, "s'u gjet asnjë tekst: kontrollo shprehjen e kërkimit"
    missing = sorted(k for k in keys if k not in CATALOG)
    assert not missing, "Mungojnë përkthimet anglisht për:\n" + "\n".join(missing)


def _fields(text: str) -> set[str]:
    return {name for _, name, _, _ in string.Formatter().parse(text) if name}


def test_translations_keep_the_same_placeholders() -> None:
    wrong = {
        key: value
        for key, value in CATALOG.items()
        if _fields(key.removesuffix("|plural")) != _fields(value)
    }
    assert not wrong, f"Parametrat ndryshojnë: {wrong}"
