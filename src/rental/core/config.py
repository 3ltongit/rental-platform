"""Konfigurimi i aplikacionit.

Gjithçka që ndryshon nga një klient te tjetri vjen nga variablat e mjedisit (`.env`),
jo nga kodi. Kështu i njëjti image Docker shërben për të gjithë klientët.
"""

from functools import lru_cache
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_prefix="RENTAL_",
        extra="ignore",
    )

    # Aplikacioni
    environment: Literal["dev", "test", "prod"] = "dev"
    debug: bool = False
    # Mbron API-në e adminit (header `X-API-Key`), p.sh. për integrime.
    admin_api_key: SecretStr
    # Nënshkruan cookie-t e sesionit të panelit. Ndryshimi i saj nxjerr jashtë gjithë stafin.
    secret_key: SecretStr = Field(min_length=32)

    # Klienti (branding)
    company_name: str = "Rent a Car"
    default_language: str = "sq"
    # Gjuhët e faqes publike; e para pa prefiks (/makinat), të tjerat me (/en/makinat).
    site_languages: list[str] = Field(default=["sq", "en"], min_length=1)
    # Gjuhët e përmbajtjes (emrat, përshkrimet): paneli shfaq një fushë për secilën.
    # Në .env: RENTAL_CONTENT_LANGUAGES='["sq", "en", "it"]'
    content_languages: list[str] = Field(default=["sq", "en"], min_length=1)
    currency: str = "EUR"
    # Orët që zgjedh klienti në faqe ("10:00") interpretohen në këtë zonë.
    timezone: str = "Europe/Tirane"
    branding_dir: Path = Path("branding")

    # Kontaktet e kompanisë (koka, fundi i faqes, butoni i WhatsApp). Bosh = s'shfaqen.
    contact_phone: str | None = None  # p.sh. "+355 69 123 4567"
    contact_whatsapp: str | None = None  # numër ndërkombëtar, p.sh. "355691234567"
    contact_email: str | None = None
    contact_address: str | None = None
    tagline: str = "Makina me qera, pa surpriza në çmim."

    # Fotot e ngarkuara (shërbehen te /media). Në Docker: volum i përhershëm.
    media_dir: Path = Path("media")
    max_upload_mb: int = Field(default=10, ge=1, le=50)

    # Infrastruktura
    database_url: str = "postgresql+asyncpg://rental:rental@localhost:5432/rental"

    # Rezervimet "pending" që s'konfirmohen brenda kësaj kohe anulohen automatikisht
    # dhe makina lirohet. 0 = mos i anulo kurrë.
    pending_expiry_hours: int = Field(default=24, ge=0)

    # Pagesat: shto emrin këtu kur shtohet një ofrues i ri te payments/providers.
    payment_provider: Literal["cash"] = "cash"

    @field_validator("timezone")
    @classmethod
    def _known_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError(f"Zonë kohore e panjohur: {value}") from exc
        return value

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)


@lru_cache
def get_settings() -> Settings:
    return Settings()  # vlerat vijnë nga mjedisi (.env)
