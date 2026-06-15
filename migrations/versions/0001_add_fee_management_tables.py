"""Add fee management tables.

Revision ID: 0001
Revises:
Create Date: 2026-06-15
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create fee management tables."""
    op.execute("SET search_path TO billing")

    # Create fee_type table
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS fee_type (
            id BIGSERIAL PRIMARY KEY,
            public_id UUID NOT NULL UNIQUE DEFAULT gen_random_uuid(),
            school_id BIGINT NOT NULL,
            name VARCHAR(100) NOT NULL,
            description TEXT,
            amount NUMERIC(12,2) NOT NULL,
            currency VARCHAR(3) NOT NULL DEFAULT 'AUD',
            frequency VARCHAR(20) NOT NULL DEFAULT 'ONE_TIME',
            is_active BOOLEAN NOT NULL DEFAULT true,
            created_by_user_id BIGINT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_ft_school ON fee_type (school_id, is_active)")

    # Create discount table
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS discount (
            id BIGSERIAL PRIMARY KEY,
            public_id UUID NOT NULL UNIQUE DEFAULT gen_random_uuid(),
            school_id BIGINT NOT NULL,
            name VARCHAR(100) NOT NULL,
            discount_type VARCHAR(20) NOT NULL DEFAULT 'PERCENTAGE',
            value NUMERIC(10,2) NOT NULL,
            is_active BOOLEAN NOT NULL DEFAULT true,
            created_by_user_id BIGINT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_disc_school ON discount (school_id, is_active)")

    # Create fee_ledger table
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS fee_ledger (
            id BIGSERIAL PRIMARY KEY,
            public_id UUID NOT NULL UNIQUE DEFAULT gen_random_uuid(),
            school_id BIGINT NOT NULL,
            student_id BIGINT NOT NULL,
            fee_type_id BIGINT NOT NULL REFERENCES fee_type(id),
            class_id BIGINT,
            original_amount NUMERIC(12,2) NOT NULL,
            discount_id BIGINT REFERENCES discount(id),
            discount_amount NUMERIC(12,2) NOT NULL DEFAULT 0,
            net_amount NUMERIC(12,2) NOT NULL,
            amount_paid NUMERIC(12,2) NOT NULL DEFAULT 0,
            balance NUMERIC(12,2) GENERATED ALWAYS AS (net_amount - amount_paid) STORED,
            due_date DATE NOT NULL,
            status VARCHAR(20) NOT NULL DEFAULT 'PENDING',
            notes TEXT,
            assigned_by_user_id BIGINT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_fl_school_student ON fee_ledger (school_id, student_id, status)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_fl_school_status ON fee_ledger (school_id, status)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_fl_due_date ON fee_ledger (school_id, due_date)")

    # Create payment table
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS payment (
            id BIGSERIAL PRIMARY KEY,
            public_id UUID NOT NULL UNIQUE DEFAULT gen_random_uuid(),
            school_id BIGINT NOT NULL,
            fee_ledger_id BIGINT NOT NULL REFERENCES fee_ledger(id),
            amount_paid NUMERIC(12,2) NOT NULL,
            payment_method VARCHAR(30) NOT NULL DEFAULT 'CASH',
            payment_reference VARCHAR(100),
            paid_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            notes TEXT,
            recorded_by_user_id BIGINT,
            gateway VARCHAR(30),
            gateway_payment_id VARCHAR(200),
            gateway_status VARCHAR(30),
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_pay_school_ledger ON payment (school_id, fee_ledger_id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_pay_school_date ON payment (school_id, paid_at)")


def downgrade() -> None:
    """Drop fee management tables."""
    op.execute("SET search_path TO billing")
    op.execute("DROP TABLE IF EXISTS payment")
    op.execute("DROP TABLE IF EXISTS fee_ledger")
    op.execute("DROP TABLE IF EXISTS discount")
    op.execute("DROP TABLE IF EXISTS fee_type")
