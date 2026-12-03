"""Pydantic v2 request/response schemas for Billing Service."""

from pydantic import BaseModel, ConfigDict, Field
from decimal import Decimal
from datetime import datetime, date
import uuid
from typing import Optional


class FeeTypeResponse(BaseModel):
    """Response model for a fee type."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    public_id: uuid.UUID
    school_id: int
    name: str
    description: Optional[str] = None
    amount: Decimal
    currency: str
    frequency: str
    is_active: bool
    created_at: datetime


class CreateFeeTypeRequest(BaseModel):
    """Request to create a new fee type."""

    name: str
    description: Optional[str] = None
    amount: Decimal
    currency: str = "AUD"
    frequency: str = "ONE_TIME"  # ONE_TIME | MONTHLY | TERMLY | ANNUAL


class UpdateFeeTypeRequest(BaseModel):
    """Request to update a fee type."""

    name: Optional[str] = None
    description: Optional[str] = None
    amount: Optional[Decimal] = None
    currency: Optional[str] = None
    frequency: Optional[str] = None
    is_active: Optional[bool] = None


class DiscountResponse(BaseModel):
    """Response model for a discount."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    public_id: uuid.UUID
    school_id: int
    name: str
    discount_type: str
    value: Decimal
    is_active: bool
    created_at: datetime


class CreateDiscountRequest(BaseModel):
    """Request to create a new discount."""

    name: str
    discount_type: str = "PERCENTAGE"  # PERCENTAGE | FIXED_AMOUNT
    value: Decimal


class FeeLedgerResponse(BaseModel):
    """Response model for a fee ledger entry."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    public_id: uuid.UUID
    school_id: int
    student_id: int
    fee_type_id: int
    class_id: Optional[int] = None
    original_amount: Decimal
    discount_amount: Decimal
    net_amount: Decimal
    amount_paid: Decimal
    balance: Decimal
    due_date: date
    status: str
    notes: Optional[str] = None
    created_at: datetime
    fee_type_name: Optional[str] = None
    student_name: Optional[str] = None


class AssignFeeRequest(BaseModel):
    """Request to assign fees to students."""

    fee_type_id: int
    student_ids: Optional[list[int]] = None
    class_id: Optional[int] = None
    due_date: date
    discount_id: Optional[int] = None
    notes: Optional[str] = None


class UpdateFeeLedgerRequest(BaseModel):
    """Request to update a fee ledger entry."""

    status: Optional[str] = None
    notes: Optional[str] = None


class PaymentResponse(BaseModel):
    """Response model for a payment."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    public_id: uuid.UUID
    school_id: int
    fee_ledger_id: int
    amount_paid: Decimal
    payment_method: str
    payment_reference: Optional[str] = None
    paid_at: datetime
    notes: Optional[str] = None
    gateway: Optional[str] = None
    created_at: datetime


class RecordPaymentRequest(BaseModel):
    """Request to record a payment."""

    fee_ledger_id: int
    amount_paid: Decimal
    payment_method: str = "CASH"  # CASH | BANK_TRANSFER | CHEQUE | ONLINE
    payment_reference: Optional[str] = None
    notes: Optional[str] = None
    # DEF-18: de-duplicates a retried/double-submitted request against the same
    # ledger entry. Falls back to payment_reference when not supplied.
    idempotency_key: Optional[str] = Field(default=None, max_length=100)


class BillingSummaryResponse(BaseModel):
    """School-level billing summary."""

    school_id: int
    total_assigned: Decimal
    total_collected: Decimal
    total_pending: Decimal
    total_overdue: Decimal
    student_count_overdue: int
    currency: str = "AUD"


class StudentFeeStatusResponse(BaseModel):
    """Per-student fee status summary."""

    student_id: int
    student_name: Optional[str] = None
    total_fees: Decimal
    amount_paid: Decimal
    balance: Decimal
    overdue_count: int
    pending_count: int
    last_payment_at: Optional[datetime] = None


class PaginatedResponse(BaseModel):
    """Generic paginated response wrapper."""

    items: list
    total: int
    page: int
    page_size: int
