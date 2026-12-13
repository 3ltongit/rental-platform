"""Tipe dhe baza të përbashkëta për skemat Pydantic të moduleve."""

from decimal import Decimal
from typing import Annotated, Any, ClassVar

from pydantic import AfterValidator, BaseModel, Field, model_validator


def to_cents(value: Decimal) -> Decimal:
    """ "45" -> 45.00: shumat dalin njësoj në përgjigje, para dhe pas ruajtjes."""
    return value.quantize(Decimal("0.01"))


# Shuma parash jo negative, me 2 shifra pas presjes.
Money = Annotated[Decimal, Field(ge=0, max_digits=10, decimal_places=2), AfterValidator(to_cents)]
SortOrder = Annotated[int, Field(ge=0, le=10_000)]


def _check_translated(value: dict[str, str]) -> dict[str, str]:
    cleaned = {lang.strip().lower(): text.strip() for lang, text in value.items()}
    if not cleaned or not all(cleaned.values()):
        raise ValueError('Duhet të paktën një përkthim jo bosh, p.sh. {"sq": "..."}.')
    if not all(2 <= len(lang) <= 5 and lang.isalpha() for lang in cleaned):
        raise ValueError('Gjuhët shënohen me kod, p.sh. "sq", "en", "it".')
    if any(len(text) > 2000 for text in cleaned.values()):
        raise ValueError("Teksti është shumë i gjatë (maks. 2000 shkronja).")
    return cleaned


# Tekst shumëgjuhësh i validuar: {"sq": "Aeroporti", "en": "Airport"}
TranslatedText = Annotated[dict[str, str], AfterValidator(_check_translated)]


class PatchModel(BaseModel):
    """Bazë për PATCH: dërgohen vetëm fushat që ndryshojnë.

    Fushat te `NOT_NULL` mund të mungojnë, por nuk mund të jenë `null`.
    """

    NOT_NULL: ClassVar[frozenset[str]] = frozenset()

    @model_validator(mode="after")
    def _reject_nulls(self) -> "PatchModel":
        nulls = sorted(
            name for name in self.model_fields_set & self.NOT_NULL if getattr(self, name) is None
        )
        if nulls:
            raise ValueError(f"Këto fusha nuk mund të jenë bosh: {', '.join(nulls)}")
        return self

    def changes(self) -> dict[str, Any]:
        return self.model_dump(exclude_unset=True)
