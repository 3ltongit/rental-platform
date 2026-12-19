"""kontakti dhe gjuha te rezervimi

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-19 22:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

COLUMNS = (
    ("contact_name", sa.String(length=120)),
    ("contact_phone", sa.String(length=40)),
    ("language", sa.String(length=5)),
)


def upgrade() -> None:
    for name, type_ in COLUMNS:
        op.add_column("bookings", sa.Column(name, type_, nullable=True))
    # Rezervimet ekzistuese: kontakti merret nga klienti (e vetmja e dhënë që kemi).
    op.execute(
        "UPDATE bookings b SET contact_name = c.full_name, contact_phone = c.phone, "
        "language = c.language FROM customers c WHERE c.id = b.customer_id"
    )
    for name, _ in COLUMNS:
        op.alter_column("bookings", name, nullable=False)


def downgrade() -> None:
    for name, _ in reversed(COLUMNS):
        op.drop_column("bookings", name)
