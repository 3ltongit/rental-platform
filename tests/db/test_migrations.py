"""Migrimet mbi Postgres të vërtetë."""

import pytest

from tests.db.conftest import run_alembic

pytestmark = pytest.mark.db


def test_models_match_migrations(migrated: None) -> None:
    # `alembic check` dështon nëse modelet kanë ndryshime pa migrim.
    result = run_alembic("check")
    assert result.returncode == 0, result.stdout + result.stderr


def test_downgrade_and_upgrade_again(migrated: None) -> None:
    for args in (("downgrade", "base"), ("upgrade", "head")):
        result = run_alembic(*args)
        assert result.returncode == 0, result.stderr
