from datetime import datetime

from sqlalchemy import String, text
from sqlalchemy.orm import Mapped, mapped_column

from rental.core.database import Base, TimestampMixin


class Staff(Base, TimestampMixin):
    __tablename__ = "staff"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True)  # gjithmonë me shkronja të vogla
    full_name: Mapped[str] = mapped_column(String(120))
    password_hash: Mapped[str] = mapped_column(String(255))  # Argon2
    is_active: Mapped[bool] = mapped_column(server_default=text("true"))
    # Rritet kur ndryshon fjalëkalimi: sesionet e vjetra bëhen të pavlefshme.
    session_version: Mapped[int] = mapped_column(server_default=text("1"))
    last_login_at: Mapped[datetime | None]
