"""Databaza: Base e modeleve, motori async dhe sesioni për çdo kërkesë."""

from collections.abc import AsyncIterator
from datetime import datetime
from enum import StrEnum
from typing import Annotated, Any, ClassVar

from fastapi import Depends, Request
from sqlalchemy import DateTime, Enum, MetaData, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

# Emra të qëndrueshëm për indekset/kufizimet -> migrime Alembic të parashikueshme.
NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


# Tekst shumëgjuhësh: {"sq": "Aeroporti", "en": "Airport"}. Ruhet si JSONB.
# Në shabllone shfaqet me filtrin `tr`: {{ location.name | tr }}
Translated = dict[str, str]


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)
    type_annotation_map: ClassVar[dict[Any, Any]] = {
        Translated: JSONB,
        list[str]: JSONB,
        datetime: DateTime(timezone=True),  # gjithmonë me zonë kohore
    }


def str_enum(enum_cls: type[StrEnum]) -> Enum:
    """Kolonë VARCHAR për një StrEnum që ruan VLERËN ("pending"), jo emrin ("PENDING").

    SQLAlchemy si parazgjedhje ruan emrin; atëherë kufizimet në SQL (p.sh.
    `status IN ('pending', ...)`) dhe vlerat default nuk do të përputheshin kurrë.
    """
    return Enum(
        enum_cls,
        native_enum=False,
        length=20,
        values_callable=lambda members: [m.value for m in members],
        validate_strings=True,
    )


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


# Një pyetje e ngecur (p.sh. pritje për një bllokim) ndërpritet pas kaq kohe, në vend që të
# mbajë një lidhje dhe kërkesën pa fund. Shumë mbi pyetjet e zakonshme (milisekonda).
STATEMENT_TIMEOUT_MS = 30_000


def create_engine(database_url: str, *, echo: bool = False) -> AsyncEngine:
    connect_args: dict[str, Any] = {}
    if database_url.startswith("postgresql+asyncpg"):
        connect_args["server_settings"] = {"statement_timeout": str(STATEMENT_TIMEOUT_MS)}
    return create_async_engine(
        database_url, echo=echo, pool_pre_ping=True, connect_args=connect_args
    )


def create_sessionmaker(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False)


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    """Një sesion për kërkesë: commit në sukses, rollback në gabim."""
    sessionmaker: async_sessionmaker[AsyncSession] = request.app.state.sessionmaker
    async with sessionmaker() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


# scope="function": commit-i ndodh PARA se të dërgohet përgjigjja. Me default-in ("request")
# klienti mund të merrte 201 edhe kur commit-i dështon.
SessionDep = Annotated[AsyncSession, Depends(get_session, scope="function")]
