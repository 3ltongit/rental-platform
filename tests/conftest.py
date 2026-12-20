import os

os.environ.setdefault("RENTAL_ADMIN_API_KEY", "test-admin-key")
os.environ.setdefault("RENTAL_SECRET_KEY", "test-secret-key-test-secret-key-0123")
os.environ.setdefault("RENTAL_ENVIRONMENT", "test")

from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from rental.core.config import Settings
from rental.main import create_app


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Testet `db` anashkalohen kur s'ka Postgres (p.sh. lokalisht); në CI ekzekutohen."""
    if os.environ.get("RENTAL_TEST_DATABASE_URL"):
        return
    skip = pytest.mark.skip(reason="RENTAL_TEST_DATABASE_URL s'është vendosur")
    for item in items:
        if "db" in item.keywords:
            item.add_marker(skip)


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        _env_file=None,  # pa .env-in lokal: testet s'varen nga cilësimet e zhvilluesit
        admin_api_key="test-admin-key",  # type: ignore[arg-type]
        environment="test",
        media_dir=tmp_path / "media",
        booking_rate_limit=0,  # testet krijojnë shumë rezervime; një test i dedikuar e provon
        booking_pow_max_number=0,  # proof-of-work: testet e dedikuara e ndezin
    )


@pytest.fixture
async def client(settings: Settings) -> AsyncIterator[AsyncClient]:
    app = create_app(settings)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c
