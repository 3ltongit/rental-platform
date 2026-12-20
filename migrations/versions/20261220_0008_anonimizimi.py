"""anonimizimi i të dhënave personale pas afatit të ruajtjes

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-20 18:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("bookings", sa.Column("anonymized_at", sa.DateTime(timezone=True)))
    op.add_column("customers", sa.Column("anonymized_at", sa.DateTime(timezone=True)))


def downgrade() -> None:
    op.drop_column("customers", "anonymized_at")
    op.drop_column("bookings", "anonymized_at")
