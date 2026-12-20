"""Në prodhim aplikacioni s'niset me konfigurim që duket se punon por s'punon."""

from typing import Any

import pytest
from pydantic import ValidationError

from rental.core.config import Settings

GOOD_KEY = "k" * 43


def _prod(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "environment": "prod",
        "admin_api_key": GOOD_KEY,
        "secret_key": "s" * 43,
        "email_backend": "smtp",
        "smtp_host": "smtp.example.com",
        "email_from": "Rent <rezervime@example.com>",
    }
    return Settings(**(values | overrides))


def test_valid_production_settings() -> None:
    assert _prod().environment == "prod"


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"email_backend": "console"}, "RENTAL_EMAIL_BACKEND"),
        ({"smtp_host": None}, "RENTAL_SMTP_HOST"),
        ({"email_from": None}, "RENTAL_EMAIL_FROM"),
        ({"smtp_tls": "none"}, "RENTAL_SMTP_TLS=none"),
        ({"metrics_token": "short"}, "RENTAL_METRICS_TOKEN duhet"),
        ({"admin_api_key": "short"}, "RENTAL_ADMIN_API_KEY duhet"),
        (
            {"admin_api_key": "ndrysho-me-nje-vlere-te-gjate-te-rastesishme"},
            "RENTAL_ADMIN_API_KEY ka ende vlerën shembull",
        ),
        (
            {"secret_key": "ndrysho-me-nje-vlere-tjeter-te-gjate-te-rastesishme"},
            "RENTAL_SECRET_KEY ka ende vlerën shembull",
        ),
    ],
)
def test_unsafe_production_settings_are_refused(overrides: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        _prod(**overrides)


def test_production_allows_plain_smtp_to_a_local_relay() -> None:
    assert _prod(smtp_tls="none", smtp_host="localhost").smtp_tls == "none"


def test_development_allows_console_and_short_keys() -> None:
    settings = Settings(environment="dev", admin_api_key="k", email_backend="console")  # type: ignore[arg-type]
    assert settings.email_backend == "console"
