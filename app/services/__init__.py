"""Business logic for Billing Service."""

import logging
from datetime import date
from decimal import Decimal
from typing import Optional

import httpx
from sqlalchemy import select, func, update, and_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import FeeType, Discount, FeeLedger, Payment
from ..schemas import (
    AssignFeeRequest,
    RecordPaymentRequest,
    CreateFeeTypeRequest,
    UpdateFeeTypeRequest,
    CreateDiscountRequest,
    UpdateFeeLedgerRequest,
    BillingSummaryResponse,
    StudentFeeStatusResponse,
)

logger = logging.getLogger(__name__)


class BillingService:
    """Service for managing fees, discounts, ledger entries, and payments."""

    def __init__(self, session: AsyncSession, roster_url: str = "http://roster-service:8000"):
        self.session = session
        self.roster_url = roster_url

    async def get_summary(self, school_id: int) -> BillingSummaryResponse:
        """Get school-level billing summary."""
        result = await self.session.execute(
            select(
                func.sum(FeeLedger.net_amount).label("total_assigned"),
                func.sum(FeeLedger.amount_paid).label("total_collected"),
                func.count(func.distinct(FeeLedger.student_id))
                .filter(FeeLedger.status == "OVERDUE")
                .label("student_count_overdue"),
            ).where(FeeLedger.school_id == school_id)
        )
        row = result.one()

        total_assigned = row.total_assigned or Decimal("0")
        total_collected = row.total_collected or Decimal("0")
        student_count_overdue = row.student_count_overdue or 0

        # Calculate pending and overdue
        pending_result = await self.session.execute(
            select(func.sum(FeeLedger.net_amount - FeeLedger.amount_paid).label("total")).where(
                and_(
                    FeeLedger.school_id == school_id,
                    FeeLedger.status.in_(["PENDING", "PARTIAL"]),
                )
            )
        )
        total_pending = pending_result.scalar() or Decimal("0")

        overdue_result = await self.session.execute(
            select(func.sum(FeeLedger.net_amount - FeeLedger.amount_paid).label("total")).where(
                and_(FeeLedger.school_id == school_id, FeeLedger.status == "OVERDUE")
            )
        )
        total_overdue = overdue_result.scalar() or Decimal("0")

        return BillingSummaryResponse(
            school_id=school_id,
            total_assigned=total_assigned,
            total_collected=total_collected,
            total_pending=total_pending,
            total_overdue=total_overdue,
            student_count_overdue=student_count_overdue,
            currency="AUD",
        )

    async def list_fee_types(self, school_id: int) -> list[FeeType]:
        """List all active fee types for a school."""
        result = await self.session.execute(
            select(FeeType)
            .where(FeeType.school_id == school_id)
            .order_by(FeeType.name)
        )
        return result.scalars().all()

    async def create_fee_type(self, school_id: int, data: CreateFeeTypeRequest, user_id: int) -> FeeType:
        """Create a new fee type."""
        fee_type = FeeType(
            school_id=school_id,
            name=data.name,
            description=data.description,
            amount=data.amount,
            currency=data.currency,
            frequency=data.frequency,
            created_by_user_id=user_id,
        )
        self.session.add(fee_type)
        await self.session.flush()
        return fee_type

    async def update_fee_type(self, fee_type_id: int, school_id: int, data: UpdateFeeTypeRequest) -> FeeType:
        """Update a fee type."""
        fee_type = await self.session.get(FeeType, fee_type_id)
        if not fee_type or fee_type.school_id != school_id:
            raise ValueError("Fee type not found")

        if data.name is not None:
            fee_type.name = data.name
        if data.description is not None:
            fee_type.description = data.description
        if data.amount is not None:
            fee_type.amount = data.amount
        if data.currency is not None:
            fee_type.currency = data.currency
        if data.frequency is not None:
            fee_type.frequency = data.frequency
        if data.is_active is not None:
            fee_type.is_active = data.is_active

        await self.session.flush()
        return fee_type

    async def deactivate_fee_type(self, fee_type_id: int, school_id: int) -> None:
        """Deactivate a fee type (soft delete)."""
        await self.session.execute(
            update(FeeType)
            .where(and_(FeeType.id == fee_type_id, FeeType.school_id == school_id))
            .values(is_active=False)
        )
        await self.session.flush()

    async def list_discounts(self, school_id: int) -> list[Discount]:
        """List all active discounts for a school."""
        result = await self.session.execute(
            select(Discount)
            .where(Discount.school_id == school_id, Discount.is_active == True)  # noqa: E712
            .order_by(Discount.name)
        )
        return result.scalars().all()

    async def create_discount(self, school_id: int, data: CreateDiscountRequest, user_id: int) -> Discount:
        """Create a new discount."""
        discount = Discount(
            school_id=school_id,
            name=data.name,
            discount_type=data.discount_type,
            value=data.value,
            created_by_user_id=user_id,
        )
        self.session.add(discount)
        await self.session.flush()
        return discount

    async def assign_fee(self, school_id: int, data: AssignFeeRequest, user_id: int) -> list[FeeLedger]:
        """Assign fees to students (individually or by class)."""
        # Validate that either student_ids or class_id is provided
        if not data.student_ids and not data.class_id:
            raise ValueError("Either student_ids or class_id must be provided")
        if data.student_ids and data.class_id:
            raise ValueError("Provide either student_ids or class_id, not both")

        # Get fee type
        fee_type = await self.session.get(FeeType, data.fee_type_id)
        if not fee_type or fee_type.school_id != school_id:
            raise ValueError("Fee type not found")

        # Resolve student IDs
        student_ids = data.student_ids or []
        if data.class_id:
            async with httpx.AsyncClient(timeout=10.0) as client:
                try:
                    resp = await client.get(
                        f"{self.roster_url}/v1/classes/{data.class_id}/enrollments",
                        headers={"Accept": "application/json"},
                    )
                    if resp.status_code == 200:
                        enrollments = resp.json()
                        if isinstance(enrollments, dict) and "items" in enrollments:
                            student_ids = [e["student_id"] for e in enrollments.get("items", [])]
                        elif isinstance(enrollments, list):
                            student_ids = [e["student_id"] for e in enrollments]
                except Exception as exc:
                    logger.warning("Failed to fetch class enrollments: %s", exc)
                    student_ids = []

        # Compute discount
        discount = None
        discount_amount = Decimal("0")
        if data.discount_id:
            discount = await self.session.get(Discount, data.discount_id)
            if discount and discount.school_id == school_id:
                if discount.discount_type == "PERCENTAGE":
                    discount_amount = fee_type.amount * discount.value / Decimal("100")
                else:
                    discount_amount = discount.value

        net_amount = fee_type.amount - discount_amount

        # Create fee ledger entries
        entries = []
        for student_id in student_ids:
            entry = FeeLedger(
                school_id=school_id,
                student_id=student_id,
                fee_type_id=data.fee_type_id,
                class_id=data.class_id,
                original_amount=fee_type.amount,
                discount_id=data.discount_id,
                discount_amount=discount_amount,
                net_amount=net_amount,
                due_date=data.due_date,
                status="PENDING",
                notes=data.notes,
                assigned_by_user_id=user_id,
            )
            # DEF-36: populate the many-to-one in memory from the fee type we
            # already hold. Without it the response serializer's synchronous
            # `entry.fee_type` access emits a lazy-load SELECT outside the
            # async greenlet context and the whole request 500s.
            entry.fee_type = fee_type
            self.session.add(entry)
            entries.append(entry)

        await self.session.flush()
        return entries

    async def list_ledger(
        self,
        school_id: int,
        status: Optional[str] = None,
        student_id: Optional[int] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[FeeLedger], int]:
        """List fee ledger entries with pagination and filtering."""
        query = select(FeeLedger).options(selectinload(FeeLedger.fee_type)).where(FeeLedger.school_id == school_id)

        if status:
            query = query.where(FeeLedger.status == status)
        if student_id:
            query = query.where(FeeLedger.student_id == student_id)

        # Get total count
        count_result = await self.session.execute(
            select(func.count()).select_from(FeeLedger).where(FeeLedger.school_id == school_id)
        )
        if status:
            count_result = await self.session.execute(
                select(func.count())
                .select_from(FeeLedger)
                .where(and_(FeeLedger.school_id == school_id, FeeLedger.status == status))
            )
        if student_id:
            count_result = await self.session.execute(
                select(func.count())
                .select_from(FeeLedger)
                .where(and_(FeeLedger.school_id == school_id, FeeLedger.student_id == student_id))
            )
        total = count_result.scalar() or 0

        # Apply pagination
        offset = (page - 1) * page_size
        query = query.order_by(FeeLedger.created_at.desc()).offset(offset).limit(page_size)

        result = await self.session.execute(query)
        return result.scalars().all(), total

    async def update_ledger(self, ledger_id: int, school_id: int, data: UpdateFeeLedgerRequest) -> FeeLedger:
        """Update a fee ledger entry."""
        ledger = await self.session.get(FeeLedger, ledger_id)
        if not ledger or ledger.school_id != school_id:
            raise ValueError("Ledger entry not found")

        if data.status is not None:
            ledger.status = data.status
        if data.notes is not None:
            ledger.notes = data.notes

        await self.session.flush()
        return ledger

    async def _find_payment_by_idempotency_key(
        self, school_id: int, fee_ledger_id: int, idempotency_key: str
    ) -> Optional[Payment]:
        """Return an already-recorded payment carrying this idempotency key."""
        result = await self.session.execute(
            select(Payment)
            .where(
                and_(
                    Payment.school_id == school_id,
                    Payment.fee_ledger_id == fee_ledger_id,
                    Payment.idempotency_key == idempotency_key,
                )
            )
            .limit(1)
        )
        return result.scalars().first()

    async def record_payment(
        self, school_id: int, data: RecordPaymentRequest, user_id: int
    ) -> tuple[Payment, bool]:
        """Record a payment against a fee ledger entry.

        Returns ``(payment, created)``. DEF-18: a repeat of the same request —
        same idempotency key (or, absent one, the same payment_reference) for
        the same ledger entry — returns the original payment and does not
        re-apply it to the ledger.
        """
        ledger = await self.session.get(FeeLedger, data.fee_ledger_id)
        if not ledger or ledger.school_id != school_id:
            raise ValueError("Ledger entry not found")

        idempotency_key = data.idempotency_key or data.payment_reference
        if idempotency_key:
            existing = await self._find_payment_by_idempotency_key(
                school_id, data.fee_ledger_id, idempotency_key
            )
            if existing is not None:
                return existing, False

        # Create payment
        payment = Payment(
            school_id=school_id,
            fee_ledger_id=data.fee_ledger_id,
            amount_paid=data.amount_paid,
            payment_method=data.payment_method,
            payment_reference=data.payment_reference,
            idempotency_key=idempotency_key,
            notes=data.notes,
            recorded_by_user_id=user_id,
        )
        try:
            # Savepoint so that losing the race on uq_pay_idempotency leaves the
            # surrounding transaction usable instead of aborting the request.
            async with self.session.begin_nested():
                self.session.add(payment)
                await self.session.flush()
        except IntegrityError:
            if not idempotency_key:
                raise
            existing = await self._find_payment_by_idempotency_key(
                school_id, data.fee_ledger_id, idempotency_key
            )
            if existing is None:
                raise
            logger.info(
                "Duplicate payment suppressed for ledger %s (idempotency key already recorded)",
                data.fee_ledger_id,
            )
            return existing, False

        # Update ledger amount_paid
        ledger.amount_paid += data.amount_paid

        # Recompute status
        if ledger.amount_paid >= ledger.net_amount:
            ledger.status = "PAID"
        elif ledger.amount_paid > Decimal("0"):
            ledger.status = "PARTIAL"

        await self.session.flush()
        return payment, True

    async def list_payments(
        self,
        school_id: int,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[Payment], int]:
        """List payments with pagination."""
        query = select(Payment).where(Payment.school_id == school_id)

        # Get total count
        count_result = await self.session.execute(
            select(func.count()).select_from(Payment).where(Payment.school_id == school_id)
        )
        total = count_result.scalar() or 0

        # Apply pagination
        offset = (page - 1) * page_size
        query = query.order_by(Payment.created_at.desc()).offset(offset).limit(page_size)

        result = await self.session.execute(query)
        return result.scalars().all(), total

    async def get_student_fee_summary(self, school_id: int) -> list[StudentFeeStatusResponse]:
        """Get fee summary by student."""
        # Group by student_id and aggregate
        result = await self.session.execute(
            select(
                FeeLedger.student_id,
                func.sum(FeeLedger.net_amount).label("total_fees"),
                func.sum(FeeLedger.amount_paid).label("amount_paid"),
                func.count(FeeLedger.id).filter(FeeLedger.status == "OVERDUE").label("overdue_count"),
                func.count(FeeLedger.id).filter(FeeLedger.status == "PENDING").label("pending_count"),
                func.max(Payment.paid_at).label("last_payment_at"),
            )
            .where(FeeLedger.school_id == school_id)
            .outerjoin(Payment)
            .group_by(FeeLedger.student_id)
        )

        summaries = []
        for row in result:
            total_fees = row.total_fees or Decimal("0")
            amount_paid = row.amount_paid or Decimal("0")
            summaries.append(
                StudentFeeStatusResponse(
                    student_id=row.student_id,
                    total_fees=total_fees,
                    amount_paid=amount_paid,
                    balance=total_fees - amount_paid,
                    overdue_count=row.overdue_count or 0,
                    pending_count=row.pending_count or 0,
                    last_payment_at=row.last_payment_at,
                )
            )

        return summaries

    async def mark_overdue(self, school_id: int) -> int:
        """Mark pending fees as overdue if past due date."""
        today = date.today()
        result = await self.session.execute(
            update(FeeLedger)
            .where(
                and_(
                    FeeLedger.school_id == school_id,
                    FeeLedger.due_date < today,
                    FeeLedger.status == "PENDING",
                )
            )
            .values(status="OVERDUE")
        )
        await self.session.flush()
        return result.rowcount or 0
