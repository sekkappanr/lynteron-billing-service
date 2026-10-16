"""Billing write-path regression locks against a real async engine (DEF-36, DEF-18).

The rest of the suite mocks the session, so it cannot observe either failure
mode that hit these two routes: a synchronous relationship access on a freshly
written row (DEF-36 — raises MissingGreenlet under AsyncSession and surfaces as
a blanket 500), or a duplicate INSERT plus a double ledger increment (DEF-18 —
only visible by counting rows). These tests therefore drive the real service
against aiosqlite (already a dev dependency).
"""
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import BigInteger, func, inspect, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.ext.compiler import compiles

from app.api import _ledger_response
from app.models import FeeLedger, FeeType, Payment
from app.schemas import AssignFeeRequest, RecordPaymentRequest
from app.services import BillingService

pytestmark = pytest.mark.asyncio


@compiles(BigInteger, "sqlite")
def _bigint_as_integer(type_, compiler, **kw):
    """sqlite only autoincrements an INTEGER PRIMARY KEY, not a BIGINT one."""
    return "INTEGER"


@pytest.fixture
async def session():
    engine = create_async_engine("sqlite+aiosqlite://")
    async with engine.begin() as conn:
        await conn.run_sync(FeeType.metadata.create_all)
    # expire_on_commit=False mirrors lynteronlib.database.get_session_factory
    maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with maker() as s:
        s.add(
            FeeType(
                school_id=1, name="Tuition", amount=Decimal("100.00"),
                currency="AUD", frequency="ONE_TIME", is_active=True,
            )
        )
        await s.commit()
        yield s
    await engine.dispose()


async def test_assign_fee_entries_serialize_without_lazy_load(session):
    """DEF-36: the router serializes the returned entries right after commit."""
    service = BillingService(session)
    data = AssignFeeRequest(fee_type_id=1, student_ids=[6, 7], due_date=date(2026, 12, 31))

    entries = await service.assign_fee(school_id=1, data=data, user_id=7)
    await session.commit()

    assert "fee_type" not in inspect(entries[0]).unloaded
    # The exact call the router makes after committing. Before DEF-36 this
    # raised MissingGreenlet.
    responses = [_ledger_response(e) for e in entries]
    assert [r.fee_type_name for r in responses] == ["Tuition", "Tuition"]
    assert [r.student_id for r in responses] == [6, 7]
    assert all(r.net_amount == Decimal("100.00") and r.balance == Decimal("100.00") for r in responses)


async def test_repeated_record_payment_writes_one_row_and_one_increment(session):
    """DEF-18: a client retry of the same payment must not double-apply."""
    service = BillingService(session)
    entries = await service.assign_fee(
        school_id=1,
        data=AssignFeeRequest(fee_type_id=1, student_ids=[6], due_date=date(2026, 12, 31)),
        user_id=7,
    )
    await session.commit()
    ledger_id = entries[0].id

    data = RecordPaymentRequest(
        fee_ledger_id=ledger_id, amount_paid=Decimal("40.00"), payment_reference="RCPT-001"
    )
    first, first_created = await service.record_payment(school_id=1, data=data, user_id=7)
    await session.commit()
    replay, replay_created = await service.record_payment(school_id=1, data=data, user_id=7)
    await session.commit()

    assert first_created is True
    assert replay_created is False
    assert replay.id == first.id

    payment_count = await session.scalar(
        select(func.count()).select_from(Payment).where(Payment.fee_ledger_id == ledger_id)
    )
    assert payment_count == 1

    ledger = await session.get(FeeLedger, ledger_id)
    assert ledger.amount_paid == Decimal("40.00")
    assert ledger.status == "PARTIAL"


async def test_distinct_payments_on_one_ledger_entry_are_both_recorded(session):
    """Two genuine instalments with distinct references must both apply."""
    service = BillingService(session)
    entries = await service.assign_fee(
        school_id=1,
        data=AssignFeeRequest(fee_type_id=1, student_ids=[6], due_date=date(2026, 12, 31)),
        user_id=7,
    )
    await session.commit()
    ledger_id = entries[0].id

    for reference in ("RCPT-001", "RCPT-002"):
        _, created = await service.record_payment(
            school_id=1,
            data=RecordPaymentRequest(
                fee_ledger_id=ledger_id, amount_paid=Decimal("50.00"), payment_reference=reference
            ),
            user_id=7,
        )
        await session.commit()
        assert created is True

    ledger = await session.get(FeeLedger, ledger_id)
    assert ledger.amount_paid == Decimal("100.00")
    assert ledger.status == "PAID"
