"""Service-layer unit tests for BillingService (LYN-12).

Covers fee-type / discount / ledger calculation logic named in the story's
acceptance criteria: each gets a happy path plus at least one edge or
validation case. The DB session is fully mocked (`mock_session` fixture from
conftest.py) — no real database.
"""
from datetime import date
from decimal import Decimal
from unittest.mock import MagicMock

import pytest
from sqlalchemy import inspect
from sqlalchemy.exc import IntegrityError

from app.models import FeeType, Discount, FeeLedger, Payment
from app.schemas import (
    CreateFeeTypeRequest,
    UpdateFeeTypeRequest,
    CreateDiscountRequest,
    AssignFeeRequest,
    UpdateFeeLedgerRequest,
    RecordPaymentRequest,
)
from app.services import BillingService

pytestmark = pytest.mark.asyncio


def _scalars_result(items):
    result = MagicMock()
    result.scalars.return_value.all.return_value = items
    return result


def _scalar_result(value):
    result = MagicMock()
    result.scalar.return_value = value
    return result


def _first_result(value):
    result = MagicMock()
    result.scalars.return_value.first.return_value = value
    return result


# ---------------------------------------------------------------------------
# Fee types
# ---------------------------------------------------------------------------
class TestFeeTypeLogic:
    async def test_create_fee_type_happy_path(self, mock_session):
        service = BillingService(mock_session)
        data = CreateFeeTypeRequest(name="Tuition", amount=Decimal("100.00"), currency="AUD", frequency="TERMLY")

        fee_type = await service.create_fee_type(school_id=1, data=data, user_id=7)

        assert isinstance(fee_type, FeeType)
        assert fee_type.school_id == 1
        assert fee_type.name == "Tuition"
        assert fee_type.amount == Decimal("100.00")
        assert fee_type.created_by_user_id == 7
        mock_session.add.assert_called_once_with(fee_type)
        mock_session.flush.assert_awaited_once()

    async def test_update_fee_type_happy_path(self, mock_session):
        existing = FeeType(id=1, school_id=1, name="Old Name", amount=Decimal("50.00"), currency="AUD", frequency="ONE_TIME")
        mock_session.get.return_value = existing
        service = BillingService(mock_session)

        updated = await service.update_fee_type(
            fee_type_id=1, school_id=1, data=UpdateFeeTypeRequest(name="New Name", amount=Decimal("75.00"))
        )

        assert updated.name == "New Name"
        assert updated.amount == Decimal("75.00")
        mock_session.flush.assert_awaited_once()

    async def test_update_fee_type_not_found_raises_value_error(self, mock_session):
        """Edge case: fee type does not exist at all."""
        mock_session.get.return_value = None
        service = BillingService(mock_session)

        with pytest.raises(ValueError, match="Fee type not found"):
            await service.update_fee_type(fee_type_id=999, school_id=1, data=UpdateFeeTypeRequest(name="X"))

    async def test_update_fee_type_cross_school_raises_value_error(self, mock_session):
        """Edge case: fee type exists but belongs to a different school —
        must not be silently updatable across school boundaries."""
        existing = FeeType(id=1, school_id=2, name="Other School Fee", amount=Decimal("50.00"), currency="AUD", frequency="ONE_TIME")
        mock_session.get.return_value = existing
        service = BillingService(mock_session)

        with pytest.raises(ValueError, match="Fee type not found"):
            await service.update_fee_type(fee_type_id=1, school_id=1, data=UpdateFeeTypeRequest(name="X"))

    async def test_deactivate_fee_type_issues_update_and_flush(self, mock_session):
        service = BillingService(mock_session)
        await service.deactivate_fee_type(fee_type_id=1, school_id=1)
        mock_session.execute.assert_awaited_once()
        mock_session.flush.assert_awaited_once()

    async def test_list_fee_types_happy_path(self, mock_session):
        fee_types = [FeeType(id=1, school_id=1, name="A", amount=Decimal("1"), currency="AUD", frequency="ONE_TIME")]
        mock_session.execute.return_value = _scalars_result(fee_types)
        service = BillingService(mock_session)

        result = await service.list_fee_types(school_id=1)

        assert result == fee_types


# ---------------------------------------------------------------------------
# Discounts
# ---------------------------------------------------------------------------
class TestDiscountLogic:
    async def test_create_discount_happy_path(self, mock_session):
        service = BillingService(mock_session)
        data = CreateDiscountRequest(name="Sibling", discount_type="PERCENTAGE", value=Decimal("10"))

        discount = await service.create_discount(school_id=1, data=data, user_id=7)

        assert isinstance(discount, Discount)
        assert discount.discount_type == "PERCENTAGE"
        assert discount.value == Decimal("10")
        mock_session.add.assert_called_once_with(discount)
        mock_session.flush.assert_awaited_once()

    async def test_list_discounts_happy_path(self, mock_session):
        discounts = [Discount(id=1, school_id=1, name="A", discount_type="PERCENTAGE", value=Decimal("5"))]
        mock_session.execute.return_value = _scalars_result(discounts)
        service = BillingService(mock_session)

        result = await service.list_discounts(school_id=1)

        assert result == discounts


# ---------------------------------------------------------------------------
# Fee assignment / discount calculation
# ---------------------------------------------------------------------------
class TestAssignFeeCalculation:
    async def test_assign_fee_requires_student_ids_or_class_id(self, mock_session):
        """Validation case: neither target is provided."""
        service = BillingService(mock_session)
        data = AssignFeeRequest(fee_type_id=1, due_date=date(2026, 12, 1))

        with pytest.raises(ValueError, match="Either student_ids or class_id must be provided"):
            await service.assign_fee(school_id=1, data=data, user_id=7)

    async def test_assign_fee_rejects_both_student_ids_and_class_id(self, mock_session):
        """Validation case: both targets provided is ambiguous and rejected."""
        service = BillingService(mock_session)
        data = AssignFeeRequest(fee_type_id=1, student_ids=[100], class_id=5, due_date=date(2026, 12, 1))

        with pytest.raises(ValueError, match="not both"):
            await service.assign_fee(school_id=1, data=data, user_id=7)

    async def test_assign_fee_unknown_fee_type_raises_value_error(self, mock_session):
        mock_session.get.return_value = None
        service = BillingService(mock_session)
        data = AssignFeeRequest(fee_type_id=999, student_ids=[100], due_date=date(2026, 12, 1))

        with pytest.raises(ValueError, match="Fee type not found"):
            await service.assign_fee(school_id=1, data=data, user_id=7)

    async def test_assign_fee_no_discount_nets_full_amount(self, mock_session):
        """Happy path: no discount_id -> net_amount == original fee amount."""
        fee_type = FeeType(id=1, school_id=1, name="Tuition", amount=Decimal("100.00"), currency="AUD", frequency="ONE_TIME")
        mock_session.get.return_value = fee_type
        service = BillingService(mock_session)
        data = AssignFeeRequest(fee_type_id=1, student_ids=[100, 101], due_date=date(2026, 12, 1))

        entries = await service.assign_fee(school_id=1, data=data, user_id=7)

        assert len(entries) == 2
        for entry in entries:
            assert entry.original_amount == Decimal("100.00")
            assert entry.discount_amount == Decimal("0")
            assert entry.net_amount == Decimal("100.00")
            assert entry.status == "PENDING"
        mock_session.flush.assert_awaited_once()

    async def test_assign_fee_percentage_discount_reduces_net_amount(self, mock_session):
        """Edge case: PERCENTAGE discount must be computed off the fee
        amount, not a flat subtraction."""
        fee_type = FeeType(id=1, school_id=1, name="Tuition", amount=Decimal("100.00"), currency="AUD", frequency="ONE_TIME")
        discount = Discount(id=5, school_id=1, name="Sibling", discount_type="PERCENTAGE", value=Decimal("10"))

        async def _get(model, pk):
            return fee_type if model is FeeType else discount

        mock_session.get.side_effect = _get
        service = BillingService(mock_session)
        data = AssignFeeRequest(
            fee_type_id=1, student_ids=[100], due_date=date(2026, 12, 1), discount_id=5
        )

        entries = await service.assign_fee(school_id=1, data=data, user_id=7)

        assert entries[0].discount_amount == Decimal("10.00")
        assert entries[0].net_amount == Decimal("90.00")

    async def test_assign_fee_fixed_amount_discount(self, mock_session):
        fee_type = FeeType(id=1, school_id=1, name="Tuition", amount=Decimal("100.00"), currency="AUD", frequency="ONE_TIME")
        discount = Discount(id=5, school_id=1, name="Flat", discount_type="FIXED_AMOUNT", value=Decimal("15.00"))

        async def _get(model, pk):
            return fee_type if model is FeeType else discount

        mock_session.get.side_effect = _get
        service = BillingService(mock_session)
        data = AssignFeeRequest(
            fee_type_id=1, student_ids=[100], due_date=date(2026, 12, 1), discount_id=5
        )

        entries = await service.assign_fee(school_id=1, data=data, user_id=7)

        assert entries[0].discount_amount == Decimal("15.00")
        assert entries[0].net_amount == Decimal("85.00")

    async def test_assign_fee_populates_fee_type_relationship(self, mock_session):
        """DEF-36: every new entry must carry the already-loaded fee type in
        memory. Without it the router's `entry.fee_type.name` access emits a
        lazy-load outside the greenlet context and the request 500s."""
        fee_type = FeeType(id=1, school_id=1, name="Tuition", amount=Decimal("100.00"), currency="AUD", frequency="ONE_TIME")
        mock_session.get.return_value = fee_type
        service = BillingService(mock_session)
        data = AssignFeeRequest(fee_type_id=1, student_ids=[100, 101], due_date=date(2026, 12, 1))

        entries = await service.assign_fee(school_id=1, data=data, user_id=7)

        assert [e.fee_type for e in entries] == [fee_type, fee_type]
        assert all("fee_type" in inspect(e).dict for e in entries)


# ---------------------------------------------------------------------------
# Ledger
# ---------------------------------------------------------------------------
class TestLedgerLogic:
    async def test_update_ledger_happy_path(self, mock_session):
        ledger = FeeLedger(
            id=1, school_id=1, student_id=100, fee_type_id=1,
            original_amount=Decimal("100"), net_amount=Decimal("100"), due_date=date(2026, 12, 1),
            status="PENDING",
        )
        mock_session.get.return_value = ledger
        service = BillingService(mock_session)

        updated = await service.update_ledger(
            ledger_id=1, school_id=1, data=UpdateFeeLedgerRequest(status="WAIVED", notes="waived by admin")
        )

        assert updated.status == "WAIVED"
        assert updated.notes == "waived by admin"
        mock_session.flush.assert_awaited_once()

    async def test_update_ledger_not_found_raises_value_error(self, mock_session):
        mock_session.get.return_value = None
        service = BillingService(mock_session)

        with pytest.raises(ValueError, match="Ledger entry not found"):
            await service.update_ledger(ledger_id=999, school_id=1, data=UpdateFeeLedgerRequest(status="WAIVED"))

    async def test_update_ledger_cross_school_raises_value_error(self, mock_session):
        """Edge case: ledger entry belongs to a different school."""
        ledger = FeeLedger(
            id=1, school_id=2, student_id=100, fee_type_id=1,
            original_amount=Decimal("100"), net_amount=Decimal("100"), due_date=date(2026, 12, 1),
            status="PENDING",
        )
        mock_session.get.return_value = ledger
        service = BillingService(mock_session)

        with pytest.raises(ValueError, match="Ledger entry not found"):
            await service.update_ledger(ledger_id=1, school_id=1, data=UpdateFeeLedgerRequest(status="WAIVED"))

    async def test_mark_overdue_returns_row_count(self, mock_session):
        mock_session.execute.return_value = MagicMock(rowcount=3)
        service = BillingService(mock_session)

        count = await service.mark_overdue(school_id=1)

        assert count == 3
        mock_session.flush.assert_awaited_once()


# ---------------------------------------------------------------------------
# Payments
# ---------------------------------------------------------------------------
class TestPaymentLogic:
    async def test_record_payment_not_found_raises_value_error(self, mock_session):
        mock_session.get.return_value = None
        service = BillingService(mock_session)
        data = RecordPaymentRequest(fee_ledger_id=999, amount_paid=Decimal("50.00"))

        with pytest.raises(ValueError, match="Ledger entry not found"):
            await service.record_payment(school_id=1, data=data, user_id=7)

    async def test_record_payment_partial_sets_status_partial(self, mock_session):
        """Happy path: a payment less than the net amount moves the ledger to PARTIAL."""
        ledger = FeeLedger(
            id=1, school_id=1, student_id=100, fee_type_id=1,
            original_amount=Decimal("100"), net_amount=Decimal("100"), amount_paid=Decimal("0"),
            due_date=date(2026, 12, 1), status="PENDING",
        )
        mock_session.get.return_value = ledger
        service = BillingService(mock_session)
        data = RecordPaymentRequest(fee_ledger_id=1, amount_paid=Decimal("40.00"))

        payment, created = await service.record_payment(school_id=1, data=data, user_id=7)

        assert isinstance(payment, Payment)
        assert created is True
        assert ledger.amount_paid == Decimal("40.00")
        assert ledger.status == "PARTIAL"

    async def test_record_payment_full_amount_sets_status_paid(self, mock_session):
        """Edge case: a payment that reaches or exceeds the net amount marks PAID."""
        ledger = FeeLedger(
            id=1, school_id=1, student_id=100, fee_type_id=1,
            original_amount=Decimal("100"), net_amount=Decimal("100"), amount_paid=Decimal("60"),
            due_date=date(2026, 12, 1), status="PARTIAL",
        )
        mock_session.get.return_value = ledger
        service = BillingService(mock_session)
        data = RecordPaymentRequest(fee_ledger_id=1, amount_paid=Decimal("40.00"))

        await service.record_payment(school_id=1, data=data, user_id=7)

        assert ledger.amount_paid == Decimal("100.00")
        assert ledger.status == "PAID"

    async def test_record_payment_replay_returns_original_without_reapplying(self, mock_session):
        """DEF-18: a retry carrying the same payment_reference must return the
        original payment and leave the ledger untouched."""
        ledger = FeeLedger(
            id=1, school_id=1, student_id=100, fee_type_id=1,
            original_amount=Decimal("100"), net_amount=Decimal("100"), amount_paid=Decimal("40"),
            due_date=date(2026, 12, 1), status="PARTIAL",
        )
        original = Payment(
            id=9, school_id=1, fee_ledger_id=1, amount_paid=Decimal("40.00"),
            payment_method="CASH", payment_reference="RCPT-001", idempotency_key="RCPT-001",
        )
        mock_session.get.return_value = ledger
        mock_session.execute.return_value = _first_result(original)
        service = BillingService(mock_session)
        data = RecordPaymentRequest(
            fee_ledger_id=1, amount_paid=Decimal("40.00"), payment_reference="RCPT-001"
        )

        payment, created = await service.record_payment(school_id=1, data=data, user_id=7)

        assert payment is original
        assert created is False
        assert ledger.amount_paid == Decimal("40")
        assert ledger.status == "PARTIAL"
        mock_session.add.assert_not_called()

    async def test_record_payment_explicit_idempotency_key_is_stored(self, mock_session):
        """DEF-18: an explicit key wins over payment_reference and is persisted
        so the partial unique index can catch a concurrent duplicate."""
        ledger = FeeLedger(
            id=1, school_id=1, student_id=100, fee_type_id=1,
            original_amount=Decimal("100"), net_amount=Decimal("100"), amount_paid=Decimal("0"),
            due_date=date(2026, 12, 1), status="PENDING",
        )
        mock_session.get.return_value = ledger
        mock_session.execute.return_value = _first_result(None)
        service = BillingService(mock_session)
        data = RecordPaymentRequest(
            fee_ledger_id=1, amount_paid=Decimal("25.00"),
            payment_reference="RCPT-002", idempotency_key="form-submit-abc",
        )

        payment, created = await service.record_payment(school_id=1, data=data, user_id=7)

        assert created is True
        assert payment.idempotency_key == "form-submit-abc"
        assert payment.payment_reference == "RCPT-002"
        assert ledger.amount_paid == Decimal("25.00")

    async def test_record_payment_concurrent_duplicate_returns_existing(self, mock_session):
        """DEF-18: losing the race on uq_pay_idempotency must resolve to the
        winning payment, not a 500 and not a double-applied ledger."""
        ledger = FeeLedger(
            id=1, school_id=1, student_id=100, fee_type_id=1,
            original_amount=Decimal("100"), net_amount=Decimal("100"), amount_paid=Decimal("50"),
            due_date=date(2026, 12, 1), status="PARTIAL",
        )
        winner = Payment(
            id=11, school_id=1, fee_ledger_id=1, amount_paid=Decimal("50.00"),
            payment_method="CASH", idempotency_key="dbl-click",
        )
        mock_session.get.return_value = ledger
        # 1st lookup (pre-check) finds nothing; the INSERT loses the race; the
        # 2nd lookup finds the payment the winning request committed.
        mock_session.execute.side_effect = [_first_result(None), _first_result(winner)]
        mock_session.flush.side_effect = [
            IntegrityError("INSERT", {}, Exception("duplicate key")),
            None,
        ]
        service = BillingService(mock_session)
        data = RecordPaymentRequest(
            fee_ledger_id=1, amount_paid=Decimal("50.00"), idempotency_key="dbl-click"
        )

        payment, created = await service.record_payment(school_id=1, data=data, user_id=7)

        assert payment is winner
        assert created is False
        assert ledger.amount_paid == Decimal("50")

    async def test_record_payment_without_key_is_not_deduplicated(self, mock_session):
        """A payment with neither key nor reference keeps today's behaviour —
        two genuine cash instalments must both be recorded."""
        ledger = FeeLedger(
            id=1, school_id=1, student_id=100, fee_type_id=1,
            original_amount=Decimal("100"), net_amount=Decimal("100"), amount_paid=Decimal("0"),
            due_date=date(2026, 12, 1), status="PENDING",
        )
        mock_session.get.return_value = ledger
        service = BillingService(mock_session)
        data = RecordPaymentRequest(fee_ledger_id=1, amount_paid=Decimal("30.00"))

        payment, created = await service.record_payment(school_id=1, data=data, user_id=7)

        assert created is True
        assert payment.idempotency_key is None
        mock_session.execute.assert_not_awaited()

    async def test_list_payments_happy_path(self, mock_session):
        payments = [Payment(id=1, school_id=1, fee_ledger_id=1, amount_paid=Decimal("10"), payment_method="CASH")]
        scalars_result = MagicMock()
        scalars_result.scalars.return_value.all.return_value = payments
        count_result = MagicMock()
        count_result.scalar.return_value = 1
        mock_session.execute.side_effect = [count_result, scalars_result]
        service = BillingService(mock_session)

        items, total = await service.list_payments(school_id=1)

        assert items == payments
        assert total == 1
