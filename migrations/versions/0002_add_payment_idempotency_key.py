"""Add payment idempotency key (DEF-18).

Revision ID: 0002
Revises: 0001
Create Date: 2026-10-16
"""
from alembic import op


# revision identifiers, used by Alembic.
revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Add payment.idempotency_key plus its partial unique index.

    The column starts NULL for every existing row, so the unique index can
    never collide with historical payment data (unlike a constraint placed
    directly on the free-text payment_reference column).
    """
    op.execute("SET search_path TO billing")
    op.execute("ALTER TABLE payment ADD COLUMN IF NOT EXISTS idempotency_key VARCHAR(100)")
    op.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS uq_pay_idempotency
            ON payment (school_id, fee_ledger_id, idempotency_key)
            WHERE idempotency_key IS NOT NULL
        """
    )


def downgrade() -> None:
    """Drop the idempotency key column and its index."""
    op.execute("SET search_path TO billing")
    op.execute("DROP INDEX IF EXISTS uq_pay_idempotency")
    op.execute("ALTER TABLE payment DROP COLUMN IF EXISTS idempotency_key")
