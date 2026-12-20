from datetime import datetime

from sqlalchemy import String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from rental.core.database import Base, TimestampMixin


class Customer(Base, TimestampMixin):
    __tablename__ = "customers"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True)  # gjithmonë me shkronja të vogla
    full_name: Mapped[str] = mapped_column(String(120))
    phone: Mapped[str] = mapped_column(String(40))
    country: Mapped[str | None] = mapped_column(String(2))  # ISO, p.sh. "AL", "IT"
    language: Mapped[str] = mapped_column(String(5), server_default="sq")  # për emailet
    # Për llogari në aplikacionin celular më vonë; bosh = klient pa llogari.
    password_hash: Mapped[str | None] = mapped_column(String(255))

    is_blacklisted: Mapped[bool] = mapped_column(server_default=text("false"))
    blacklist_reason: Mapped[str | None] = mapped_column(String(255))
    internal_notes: Mapped[str | None] = mapped_column(Text)
    # Kur u fshinë të dhënat personale (afati i ruajtjes, bookings/retention.py).
    anonymized_at: Mapped[datetime | None]
