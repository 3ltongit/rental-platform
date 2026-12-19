"""rregulli i zbritjes te rezervimi

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-19 23:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("bookings", sa.Column("discount_rate", sa.Numeric(5, 4), nullable=True))
    op.add_column("bookings", sa.Column("discount_min_days", sa.Integer(), nullable=True))
    # Rezervimet ekzistuese u llogaritën me rregullin e mëparshëm (fiks në kod): 10% nga 7 ditë.
    op.execute("UPDATE bookings SET discount_rate = 0.10, discount_min_days = 7")
    op.alter_column("bookings", "discount_rate", nullable=False)
    op.alter_column("bookings", "discount_min_days", nullable=False)


def downgrade() -> None:
    op.drop_column("bookings", "discount_min_days")
    op.drop_column("bookings", "discount_rate")
