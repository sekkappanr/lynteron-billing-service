"""SQLAlchemy models for Billing Service.

Owns: fee_type, discount, fee_ledger, payment
"""

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger, Boolean, Date, DateTime, ForeignKey,
    Index, Numeric, String, Text, UniqueConstraint, func, text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from lynteronlib.database import Base


class FeeType(Base):
    """Admin-defined fee category for a school."""

    __tablename__ = "fee_type"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    public_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), default=uuid.uuid4, unique=True, nullable=False)
    school_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="AUD")
    frequency: Mapped[str] = mapped_column(String(20), nullable=False, default="ONE_TIME")
    # ONE_TIME | MONTHLY | TERMLY | ANNUAL
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_by_user_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())

    ledger_entries: Mapped[list["FeeLedger"]] = relationship(back_populates="fee_type")

    __table_args__ = (
        Index("ix_ft_school", "school_id", "is_active"),
    )


class Discount(Base):
    """Admin-defined discount scheme for a school."""

    __tablename__ = "discount"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    public_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), default=uuid.uuid4, unique=True, nullable=False)
    school_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    discount_type: Mapped[str] = mapped_column(String(20), nullable=False, default="PERCENTAGE")
    # PERCENTAGE | FIXED_AMOUNT
    value: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_by_user_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())

    __table_args__ = (
        Index("ix_disc_school", "school_id", "is_active"),
    )


class FeeLedger(Base):
    """Individual fee record per student."""

    __tablename__ = "fee_ledger"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    public_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), default=uuid.uuid4, unique=True, nullable=False)
    school_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    student_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    fee_type_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("fee_type.id"), nullable=False)
    class_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    original_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    discount_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("discount.id"), nullable=True)
    discount_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False, default=Decimal("0"))
    net_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    amount_paid: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False, default=Decimal("0"))
    due_date: Mapped[datetime] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="PENDING")
    # PENDING | PARTIAL | PAID | OVERDUE | WAIVED
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    assigned_by_user_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())

    fee_type: Mapped["FeeType"] = relationship(back_populates="ledger_entries")
    discount: Mapped["Discount | None"] = relationship()
    payments: Mapped[list["Payment"]] = relationship(back_populates="fee_ledger")

    @property
    def balance(self) -> Decimal:
        return self.net_amount - self.amount_paid

    __table_args__ = (
        Index("ix_fl_school_student", "school_id", "student_id", "status"),
        Index("ix_fl_school_status", "school_id", "status"),
        Index("ix_fl_due_date", "school_id", "due_date"),
    )


class Payment(Base):
    """Payment record against a fee ledger entry."""

    __tablename__ = "payment"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    public_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), default=uuid.uuid4, unique=True, nullable=False)
    school_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    fee_ledger_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("fee_ledger.id"), nullable=False)
    amount_paid: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    payment_method: Mapped[str] = mapped_column(String(30), nullable=False, default="CASH")
    # CASH | BANK_TRANSFER | CHEQUE | ONLINE
    payment_reference: Mapped[str | None] = mapped_column(String(100), nullable=True)
    # DEF-18: de-duplication key for a retried/double-submitted request.
    # Defaults to payment_reference when the caller does not send one.
    idempotency_key: Mapped[str | None] = mapped_column(String(100), nullable=True)
    paid_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    recorded_by_user_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    # Future gateway fields
    gateway: Mapped[str | None] = mapped_column(String(30), nullable=True)
    gateway_payment_id: Mapped[str | None] = mapped_column(String(200), nullable=True)
    gateway_status: Mapped[str | None] = mapped_column(String(30), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())

    fee_ledger: Mapped["FeeLedger"] = relationship(back_populates="payments")

    __table_args__ = (
        Index("ix_pay_school_ledger", "school_id", "fee_ledger_id"),
        Index("ix_pay_school_date", "school_id", "paid_at"),
        # DEF-18: one payment per idempotency key per ledger entry. Partial so
        # that the pre-existing rows (and callers that send no key) are unaffected.
        Index(
            "uq_pay_idempotency",
            "school_id",
            "fee_ledger_id",
            "idempotency_key",
            unique=True,
            postgresql_where=text("idempotency_key IS NOT NULL"),
        ),
    )
