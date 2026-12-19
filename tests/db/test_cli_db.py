"""Komandat e terminalit mbi Postgres (si `docker compose exec app python -m rental.cli`)."""

import io

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from rental import cli
from rental.core.config import Settings
from rental.core.exceptions import DomainError
from rental.modules.staff.service import _hasher
from tests.db.conftest import DB_URL

pytestmark = pytest.mark.db
PASSWORD = "fjalekalim-i-forte-123"


@pytest.fixture(autouse=True)
def cli_database(monkeypatch: pytest.MonkeyPatch, engine: AsyncEngine, settings: Settings) -> None:
    db_settings = settings.model_copy(update={"database_url": DB_URL})
    monkeypatch.setattr(cli, "get_settings", lambda: db_settings)


async def run(monkeypatch: pytest.MonkeyPatch, *argv: str, stdin: str = PASSWORD) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO(stdin + "\n"))
    await cli._run(cli.build_parser().parse_args(list(argv)))


async def _staff(engine: AsyncEngine, email: str) -> tuple[str, bool, int]:
    async with engine.connect() as conn:
        row = (
            await conn.execute(
                text(
                    "SELECT password_hash, is_superuser, session_version FROM staff "
                    "WHERE email = :email"
                ),
                {"email": email},
            )
        ).one()
    return row[0], row[1], row[2]


async def test_create_superuser_and_regular_staff(
    monkeypatch: pytest.MonkeyPatch, engine: AsyncEngine, capsys: pytest.CaptureFixture[str]
) -> None:
    await run(
        monkeypatch,
        "create-staff",
        "Pronari@Kompania.al",
        "Pronari",
        "--superuser",
        "--password-stdin",
    )
    await run(monkeypatch, "create-staff", "arta@kompania.al", "Arta Hoxha", "--password-stdin")
    out = capsys.readouterr().out
    assert "U krijua llogaria (superuser): pronari@kompania.al (Pronari)" in out
    assert "U krijua llogaria (përdorues): arta@kompania.al (Arta Hoxha)" in out
    password_hash, is_superuser, _ = await _staff(engine, "pronari@kompania.al")
    assert is_superuser and _hasher.verify(PASSWORD, password_hash)
    assert not (await _staff(engine, "arta@kompania.al"))[1]


async def test_duplicate_account_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    await run(monkeypatch, "create-staff", "arta@kompania.al", "Arta", "--password-stdin")
    with pytest.raises(DomainError, match="Ekziston tashmë"):
        await run(monkeypatch, "create-staff", "ARTA@kompania.al", "Arta", "--password-stdin")


async def test_set_password_closes_other_sessions(
    monkeypatch: pytest.MonkeyPatch, engine: AsyncEngine
) -> None:
    await run(monkeypatch, "create-staff", "arta@kompania.al", "Arta", "--password-stdin")
    new = "fjalekalim-i-ri-456"
    await run(monkeypatch, "set-password", "Arta@Kompania.al", "--password-stdin", stdin=new)
    password_hash, _, version = await _staff(engine, "arta@kompania.al")
    assert _hasher.verify(new, password_hash) and version == 2


async def test_make_superuser(monkeypatch: pytest.MonkeyPatch, engine: AsyncEngine) -> None:
    await run(monkeypatch, "create-staff", "arta@kompania.al", "Arta", "--password-stdin")
    await run(monkeypatch, "make-superuser", "arta@kompania.al")
    assert (await _staff(engine, "arta@kompania.al"))[1]


@pytest.mark.parametrize("command", ["set-password", "make-superuser"])
async def test_unknown_account(monkeypatch: pytest.MonkeyPatch, command: str) -> None:
    extra = ["--password-stdin"] if command == "set-password" else []
    with pytest.raises(DomainError, match="S'ka llogari"):
        await run(monkeypatch, command, "askush@kompania.al", *extra)
