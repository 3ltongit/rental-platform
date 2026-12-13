import asyncio

from alembic import context
from sqlalchemy.engine import Connection

from rental.core.config import get_settings
from rental.core.database import Base, create_engine

# Importo të gjitha modelet që Alembic t'i shohë për --autogenerate.
from rental.modules.bookings import models as _bookings  # noqa: F401
from rental.modules.customers import models as _customers  # noqa: F401
from rental.modules.fleet import models as _fleet  # noqa: F401
from rental.modules.staff import models as _staff  # noqa: F401

target_metadata = Base.metadata


def include_name(name: str | None, type_: str, parent_names: object) -> bool:
    # Postgres krijon një indeks GiST për kufizimin EXCLUDE; ai s'është indeks i modelit.
    return not (type_ == "index" and name == "no_overlapping_bookings")


def run_migrations_offline() -> None:
    context.configure(
        url=get_settings().database_url,
        target_metadata=target_metadata,
        literal_binds=True,
        compare_type=True,
        include_name=include_name,
    )
    with context.begin_transaction():
        context.run_migrations()


def _run(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
        include_name=include_name,
    )
    with context.begin_transaction():
        context.run_migrations()


async def run_migrations_online() -> None:
    engine = create_engine(get_settings().database_url)
    async with engine.connect() as connection:
        await connection.run_sync(_run)
    await engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    asyncio.run(run_migrations_online())
