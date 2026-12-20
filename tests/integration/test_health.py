from httpx import ASGITransport, AsyncClient

from rental.core.config import Settings
from rental.main import create_app


async def test_health(client: AsyncClient) -> None:
    response = await client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


async def test_ready_is_503_when_the_database_is_unreachable(settings: Settings) -> None:
    # Porta 1: askush s'dëgjon atje, lidhja refuzohet menjëherë.
    app = create_app(
        settings.model_copy(
            update={"database_url": "postgresql+asyncpg://rental:x@127.0.0.1:1/rental"}
        )
    )
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        response = await c.get("/health/ready")
    assert response.status_code == 503
    assert response.json()["status"] == "unavailable"


async def test_openapi_is_served(client: AsyncClient) -> None:
    response = await client.get("/api/openapi.json")
    assert response.status_code == 200
    assert "/api/v1/cars" in response.json()["paths"]
