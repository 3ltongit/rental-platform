"""Konfigurimi i aplikacionit.

Gjithçka që ndryshon nga një klient te tjetri vjen nga variablat e mjedisit (`.env`),
jo nga kodi. Kështu i njëjti image Docker shërben për të gjithë klientët.
"""

from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Çelësat e prodhimit: të paktën kaq shkronja (secrets.token_urlsafe(32) jep 43).
MIN_PROD_KEY_LENGTH = 32
# Vlerat shembull te .env.example: një instalim që i lë ashtu s'duhet të niset.
_EXAMPLE_PREFIX = "ndrysho-me-nje-vlere"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_prefix="RENTAL_",
        extra="ignore",
    )

    # Aplikacioni
    environment: Literal["dev", "test", "prod"] = "dev"
    debug: bool = False
    # Mesazhet e aplikacionit në stderr (docker compose logs app).
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    # Mbron API-në e adminit (header `X-API-Key`), p.sh. për integrime.
    admin_api_key: SecretStr
    # Vetëm për leximin e /metrics (Prometheus). Bosh = /metrics i çaktivizuar. I ndarë nga
    # admin_api_key: sistemi i monitorimit s'duhet të mund të ndryshojë rezervime.
    metrics_token: SecretStr | None = None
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
    # Zbritja për qera të gjata (p.sh. 10% nga 7 ditë e lart). 0 = pa zbritje.
    long_rental_discount_percent: Decimal = Field(default=Decimal(10), ge=0, le=100)
    long_rental_discount_min_days: int = Field(default=7, ge=1)
    # Orët që zgjedh klienti në faqe ("10:00") interpretohen në këtë zonë.
    timezone: str = "Europe/Tirane"
    branding_dir: Path = Path("branding")

    # Kontaktet e kompanisë (koka, fundi i faqes, butoni i WhatsApp). Bosh = s'shfaqen.
    contact_phone: str | None = None  # p.sh. "+355 69 123 4567"
    contact_whatsapp: str | None = None  # numër ndërkombëtar, p.sh. "355691234567"
    contact_email: str | None = None
    contact_address: str | None = None
    # Emri ligjor i kompanisë (kontrolluesi i të dhënave te politika e privatësisë), p.sh.
    # "Auto Alba shpk, NIPT L12345678A". Bosh = emri i kompanisë.
    legal_name: str | None = None
    tagline: str = "Autovetura me qera, pa surpriza në çmim."
    # Orari i punës, si tekst në gjuhën kryesore (p.sh. "Çdo ditë, 08:00-22:00"). Bosh = s'shfaqet.
    opening_hours: str | None = None
    opening_hours_en: str | None = None  # përkthimi (faqja në anglisht); bosh = si më sipër
    # Rrjetet sociale: adresa e plotë e profilit (https://...). Bosh = s'shfaqet.
    social_facebook: str | None = None
    social_instagram: str | None = None
    social_tiktok: str | None = None
    social_youtube: str | None = None

    # Fotot e ngarkuara (shërbehen te /media). Në Docker: volum i përhershëm.
    media_dir: Path = Path("media")
    max_upload_mb: int = Field(default=10, ge=1, le=50)

    # Infrastruktura
    database_url: str = "postgresql+asyncpg://rental:rental@localhost:5432/rental"

    # Rezervimet "pending" që s'konfirmohen brenda kësaj kohe anulohen automatikisht
    # dhe makina lirohet. 0 = mos i anulo kurrë.
    pending_expiry_hours: int = Field(default=24, ge=0)
    # Kufijtë e një rezervimi të ri (faqja dhe API-ja): qera më e gjatë / më larg në kohë
    # bëhet me zyrën. Pa ta, një rezervim 10-vjeçar e bllokonte makinën.
    max_rental_days: int = Field(default=90, ge=1)
    max_booking_advance_days: int = Field(default=365, ge=1)
    # Rezervime të reja nga e njëjta IP brenda një ore (0 = pa kufi). Kundër botëve që
    # bllokojnë flotën me rezervime pending.
    booking_rate_limit: int = Field(default=10, ge=0)
    # Proof-of-work te rezervimi publik (core/pow.py): sa numra provon shfletuesi, mesatarisht
    # gjysma (~1 s). 0 = pa sfidë (testet, ose kur ka një mbrojtje tjetër përpara).
    booking_pow_max_number: int = Field(default=50_000, ge=0, le=10_000_000)
    # Të dhënat personale të klientit/shoferit anonimizohen kaq ditë pas përfundimit të
    # qerasë (kthimi ose anulimi). 0 = asnjëherë. Shih bookings/retention.py dhe README.
    data_retention_days: int = Field(default=0, ge=0)
    # Klientët në listën e zezë mbahen kaq ditë nga qeraja e tyre e fundit (që stafi t'i njohë),
    # pastaj anonimizohen si të tjerët. 0 = njësoj si data_retention_days.
    blacklist_retention_days: int = Field(default=0, ge=0)

    # Adresa publike e faqes (për lidhjet në emaile), p.sh. "https://www.autoalba.al".
    site_url: str = "http://localhost:8000"

    # Emailet: "console" = vetëm në log (zhvillim), "smtp" = dërgim i vërtetë.
    email_backend: Literal["console", "smtp"] = "console"
    email_from: str | None = None  # p.sh. "Auto Alba <rezervime@autoalba.al>"
    # Ngjyra kryesore në emaile (klientët e emailit s'lexojnë theme.css).
    brand_color: str = Field(default="#1d4ed8", pattern=r"^#[0-9a-fA-F]{6}$")
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_username: str | None = None
    smtp_password: SecretStr | None = None
    smtp_tls: Literal["starttls", "ssl", "none"] = "starttls"
    # Sa shpesh dërgohen emailet në pritje (0 = asnjëherë automatikisht, p.sh. në teste).
    email_send_interval_seconds: int = Field(default=15, ge=0)
    # Kush njoftohet për rezervimet e reja (bosh = askush).
    staff_notify_emails: list[str] = Field(default_factory=list)

    # Pagesat: shto emrin këtu kur shtohet një ofrues i ri te payments/providers.
    payment_provider: Literal["cash"] = "cash"

    @field_validator("social_facebook", "social_instagram", "social_tiktok", "social_youtube")
    @classmethod
    def _https_url(cls, value: str | None) -> str | None:
        if value is not None and not value.startswith("https://"):
            raise ValueError("Lidhja e rrjetit social duhet të nisë me https://")
        return value or None

    @field_validator("timezone")
    @classmethod
    def _known_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError(f"Zonë kohore e panjohur: {value}") from exc
        return value

    @model_validator(mode="after")
    def _safe_for_production(self) -> "Settings":
        """Në prodhim: refuzo nisjen me konfigurim që do të dukej se punon por s'punon.

        P.sh. me `console` emailet shënoheshin "dërguar" pa u dërguar kurrë.
        """
        if self.environment != "prod":
            return self
        problems: list[str] = []
        if self.email_backend != "smtp":
            problems.append("RENTAL_EMAIL_BACKEND duhet të jetë 'smtp' (console s'dërgon)")
        else:
            if not self.smtp_host:
                problems.append("RENTAL_SMTP_HOST mungon")
            if not self.email_from:
                problems.append("RENTAL_EMAIL_FROM mungon")
            local = self.smtp_host in ("localhost", "127.0.0.1", "::1")
            if self.smtp_tls == "none" and not local:
                problems.append(
                    "RENTAL_SMTP_TLS=none dërgon fjalëkalimin SMTP pa enkriptim "
                    "(lejohet vetëm për një server lokal)"
                )
        keys = [
            ("RENTAL_ADMIN_API_KEY", self.admin_api_key),
            ("RENTAL_SECRET_KEY", self.secret_key),
        ]
        if self.metrics_token is not None:
            keys.append(("RENTAL_METRICS_TOKEN", self.metrics_token))
        for name, key in keys:
            value = key.get_secret_value()
            if value.startswith(_EXAMPLE_PREFIX):
                problems.append(f"{name} ka ende vlerën shembull të .env.example")
            elif len(value) < MIN_PROD_KEY_LENGTH:
                problems.append(f"{name} duhet të ketë të paktën {MIN_PROD_KEY_LENGTH} shkronja")
        if problems:
            raise ValueError("Konfigurim i pasigurt për prodhim: " + "; ".join(problems))
        return self

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)


@lru_cache
def get_settings() -> Settings:
    return Settings()  # vlerat vijnë nga mjedisi (.env)
