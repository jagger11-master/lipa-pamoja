"""Tembo payment fields

Revision ID: 002
Revises: 001
Create Date: 2026-11-28 00:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "002"
down_revision: Union[str, None] = "001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("payments") as batch:
        batch.add_column(sa.Column("idempotency_key", sa.String(36), nullable=True))
        batch.add_column(sa.Column("channel", sa.String(30), nullable=True))
        batch.add_column(sa.Column("provider_status", sa.String(30), nullable=True))
        batch.add_column(sa.Column("provider_status_code", sa.String(40), nullable=True))
        batch.add_column(sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index("ix_payments_idempotency_key", "payments", ["idempotency_key"], unique=True)


def downgrade() -> None:
    op.drop_index("ix_payments_idempotency_key", table_name="payments")
    with op.batch_alter_table("payments") as batch:
        batch.drop_column("updated_at")
        batch.drop_column("provider_status_code")
        batch.drop_column("provider_status")
        batch.drop_column("channel")
        batch.drop_column("idempotency_key")
