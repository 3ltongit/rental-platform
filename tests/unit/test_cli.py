"""Komandat e terminalit: rrugët e gabimit, që ndalen para databazës."""

import io

import pytest

from rental import cli
from rental.core.config import Settings


@pytest.fixture(autouse=True)
def no_database(monkeypatch: pytest.MonkeyPatch, settings: Settings) -> None:
    # Motori krijohet, por s'lidhet kurrë: gabimet ndodhin para çdo query-je.
    monkeypatch.setattr(cli, "get_settings", lambda: settings)


def test_short_password_from_stdin_fails_with_message(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO("shkurt\n"))
    code = cli.main(["create-staff", "arta@kompania.al", "Arta", "--password-stdin"])
    assert code == 1
    assert "Gabim: Fjalëkalimi duhet të ketë të paktën 10 shenja." in capsys.readouterr().err


def test_interactive_passwords_must_match(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    answers = iter(["fjalekalim-i-gjate-1", "fjalekalim-i-gjate-2"])
    monkeypatch.setattr(cli.getpass, "getpass", lambda prompt: next(answers))
    assert cli.main(["set-password", "arta@kompania.al"]) == 1
    assert "Fjalëkalimet nuk përputhen." in capsys.readouterr().err


def test_command_is_required() -> None:
    with pytest.raises(SystemExit) as exc:
        cli.main([])
    assert exc.value.code == 2
