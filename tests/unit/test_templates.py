from rental.core.config import Settings
from rental.core.templates import create_templates


def _tr(settings: Settings, value: dict[str, str] | None) -> str:
    result: str = create_templates(settings).env.filters["tr"](value)
    return result


def test_tr_uses_default_language(settings: Settings) -> None:
    assert _tr(settings, {"en": "Airport", "sq": "Aeroporti"}) == "Aeroporti"


def test_tr_falls_back_to_any_translation(settings: Settings) -> None:
    assert _tr(settings, {"en": "Airport"}) == "Airport"


def test_tr_handles_missing_value(settings: Settings) -> None:
    assert _tr(settings, None) == ""
