"""Administrimi i kategorive, pikave dhe shtesave - me repository të rreme."""

from collections.abc import Sequence
from decimal import Decimal
from typing import Any

import pytest
from pydantic import ValidationError

from rental.core.exceptions import ConflictError, NotFoundError
from rental.modules.bookings.extras import ExtraService
from rental.modules.bookings.models import Extra
from rental.modules.bookings.schemas import ExtraCreate, ExtraUpdate
from rental.modules.fleet.models import CarCategory, Location
from rental.modules.fleet.schemas import (
    CategoryCreate,
    CategoryUpdate,
    LocationCreate,
    LocationUpdate,
)
from rental.modules.fleet.service import CategoryService, LocationService


class FakeRepo:
    """Një repository i rremë i përgjithshëm, i mjaftueshëm për këto shërbime."""

    def __init__(self, unique_field: str | None = None) -> None:
        self.items: dict[int, Any] = {}
        self.unique_field = unique_field

    async def get(self, item_id: int) -> Any:
        return self.items.get(item_id)

    async def list_active(self) -> Sequence[Any]:
        return sorted((i for i in self.items.values() if i.is_active), key=lambda i: i.sort_order)

    async def _exists(self, value: str) -> bool:
        return any(getattr(i, self.unique_field or "") == value for i in self.items.values())

    exists_slug = _exists
    exists_code = _exists

    async def save(self, item: Any) -> Any:
        if item.id is None:
            item.id = len(self.items) + 1
        self.items[item.id] = item
        return item


# ---------------------------------------------------------------- Kategoritë


def _category(slug: str = "ekonomike", **extra: Any) -> CategoryCreate:
    return CategoryCreate.model_validate(
        {"name": {"sq": "Ekonomike", "en": "Economy"}, "slug": slug} | extra
    )


async def test_category_is_created_active_with_defaults() -> None:
    category = await CategoryService(FakeRepo("slug")).create(_category())
    assert isinstance(category, CarCategory)
    assert (category.is_active, category.min_driver_age, category.deposit) == (
        True,
        21,
        Decimal(0),
    )


async def test_duplicate_category_slug_is_rejected() -> None:
    service = CategoryService(FakeRepo("slug"))
    await service.create(_category())
    with pytest.raises(ConflictError):
        await service.create(_category())


async def test_category_patch_changes_only_sent_fields() -> None:
    service = CategoryService(FakeRepo("slug"))
    category = await service.create(_category(deposit="200"))
    await service.update(category.id, CategoryUpdate(min_driver_age=25))
    assert (category.min_driver_age, category.deposit) == (25, Decimal("200"))


async def test_category_slug_cannot_be_renamed_to_existing_one() -> None:
    service = CategoryService(FakeRepo("slug"))
    await service.create(_category("ekonomike"))
    suv = await service.create(_category("suv"))
    with pytest.raises(ConflictError):
        await service.update(suv.id, CategoryUpdate(slug="ekonomike"))


async def test_deactivated_category_is_hidden_from_list() -> None:
    service = CategoryService(FakeRepo("slug"))
    category = await service.create(_category())
    await service.update(category.id, CategoryUpdate(is_active=False))
    assert await service.list_active() == []


async def test_missing_category_raises_not_found() -> None:
    with pytest.raises(NotFoundError):
        await CategoryService(FakeRepo("slug")).update(99, CategoryUpdate(sort_order=1))


@pytest.mark.parametrize("slug", ["Ekonomike", "me hapesire", "-suv", "suv-"])
def test_invalid_slug_is_rejected(slug: str) -> None:
    with pytest.raises(ValidationError):
        _category(slug)


# ---------------------------------------------------------------- Validimet e përbashkëta


def test_patch_cannot_null_required_field() -> None:
    with pytest.raises(ValidationError, match="name"):
        CategoryUpdate.model_validate({"name": None})


def test_patch_can_clear_optional_field() -> None:
    assert CategoryUpdate.model_validate({"description": None}).changes() == {"description": None}


@pytest.mark.parametrize("name", [{}, {"sq": "  "}, {"shqip": "x", "1": "y"}])
def test_invalid_translations_are_rejected(name: dict[str, str]) -> None:
    with pytest.raises(ValidationError):
        _category(name=name)


def test_translations_are_cleaned() -> None:
    assert _category(name={" SQ ": " Ekonomike "}).name == {"sq": "Ekonomike"}


# ---------------------------------------------------------------- Pikat


async def test_location_create_and_patch() -> None:
    service = LocationService(FakeRepo())
    location = await service.create(
        LocationCreate.model_validate(
            {"name": {"sq": "Aeroporti Rinas"}, "kind": "airport", "city": "Tiranë", "fee": "20"}
        )
    )
    assert isinstance(location, Location)
    await service.update(location.id, LocationUpdate(fee=Decimal("25")))
    assert (location.fee, location.city) == (Decimal("25"), "Tiranë")


def test_maps_url_must_be_https() -> None:
    with pytest.raises(ValidationError):
        LocationCreate.model_validate(
            {"name": {"sq": "Zyra"}, "city": "Tiranë", "google_maps_url": "javascript:alert(1)"}
        )


# ---------------------------------------------------------------- Shtesat


def _extra(code: str = "child_seat") -> ExtraCreate:
    return ExtraCreate.model_validate(
        {"code": code, "name": {"sq": "Karrige fëmije"}, "pricing": "per_day", "price": "5"}
    )


async def test_extra_create_and_duplicate_code() -> None:
    service = ExtraService(FakeRepo("code"))
    extra = await service.create(_extra())
    assert isinstance(extra, Extra)
    with pytest.raises(ConflictError):
        await service.create(_extra())


async def test_extra_price_change() -> None:
    service = ExtraService(FakeRepo("code"))
    extra = await service.create(_extra())
    await service.update(extra.id, ExtraUpdate(price=Decimal("6"), max_total=Decimal("60")))
    assert (extra.price, extra.max_total) == (Decimal("6"), Decimal("60"))


def test_negative_extra_price_is_rejected() -> None:
    with pytest.raises(ValidationError):
        ExtraUpdate.model_validate({"price": "-1"})
