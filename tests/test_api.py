"""Endpoint tests for Billing Service (LYN-12).

Covers the ledger and payment routes named in the story's acceptance
criteria: authorized caller -> 2xx; cross-school school_id -> 403 (DEF-2
regression lock on require_school_access); STUDENT reading another
student's ledger -> 403 (DEF-7 regression lock on ensure_student_access);
missing/invalid auth -> 401/403.
"""
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException
from httpx import AsyncClient, ASGITransport

from app.main import app
from app.services import BillingService

pytestmark = pytest.mark.asyncio


# ---------------------------------------------------------------------------
# Fixtures / helpers
# ---------------------------------------------------------------------------
@pytest.fixture
async def client():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


def make_fee_type(**overrides):
    ft = MagicMock()
    ft.id = overrides.get("id", 1)
    ft.public_id = overrides.get("public_id", uuid.uuid4())
    ft.school_id = overrides.get("school_id", 1)
    ft.name = overrides.get("name", "Tuition")
    ft.description = overrides.get("description", None)
    ft.amount = overrides.get("amount", Decimal("100.00"))
    ft.currency = overrides.get("currency", "AUD")
    ft.frequency = overrides.get("frequency", "TERMLY")
    ft.is_active = overrides.get("is_active", True)
    ft.created_at = overrides.get("created_at", datetime.now(timezone.utc))
    return ft


def make_discount(**overrides):
    d = MagicMock()
    d.id = overrides.get("id", 1)
    d.public_id = overrides.get("public_id", uuid.uuid4())
    d.school_id = overrides.get("school_id", 1)
    d.name = overrides.get("name", "Sibling Discount")
    d.discount_type = overrides.get("discount_type", "PERCENTAGE")
    d.value = overrides.get("value", Decimal("10.00"))
    d.is_active = overrides.get("is_active", True)
    d.created_at = overrides.get("created_at", datetime.now(timezone.utc))
    return d


def make_ledger_entry(**overrides):
    e = MagicMock()
    e.id = overrides.get("id", 1)
    e.public_id = overrides.get("public_id", uuid.uuid4())
    e.school_id = overrides.get("school_id", 1)
    e.student_id = overrides.get("student_id", 100)
    e.fee_type_id = overrides.get("fee_type_id", 1)
    e.class_id = overrides.get("class_id", None)
    e.original_amount = overrides.get("original_amount", Decimal("100.00"))
    e.discount_amount = overrides.get("discount_amount", Decimal("0.00"))
    e.net_amount = overrides.get("net_amount", Decimal("100.00"))
    e.amount_paid = overrides.get("amount_paid", Decimal("0.00"))
    e.balance = overrides.get("balance", Decimal("100.00"))
    e.due_date = overrides.get("due_date", date(2026, 12, 1))
    e.status = overrides.get("status", "PENDING")
    e.notes = overrides.get("notes", None)
    e.created_at = overrides.get("created_at", datetime.now(timezone.utc))
    e.fee_type = overrides.get("fee_type", None)
    # Not real ORM columns — FeeLedgerResponse reads these via from_attributes,
    # and a bare MagicMock auto-vivifies any attribute access instead of
    # raising AttributeError (which is what a real FeeLedger instance would
    # do, letting pydantic fall back to the Optional[str] default of None).
    e.fee_type_name = overrides.get("fee_type_name", None)
    e.student_name = overrides.get("student_name", None)
    return e


def make_payment(**overrides):
    p = MagicMock()
    p.id = overrides.get("id", 1)
    p.public_id = overrides.get("public_id", uuid.uuid4())
    p.school_id = overrides.get("school_id", 1)
    p.fee_ledger_id = overrides.get("fee_ledger_id", 1)
    p.amount_paid = overrides.get("amount_paid", Decimal("50.00"))
    p.payment_method = overrides.get("payment_method", "CASH")
    p.payment_reference = overrides.get("payment_reference", None)
    p.paid_at = overrides.get("paid_at", datetime.now(timezone.utc))
    p.notes = overrides.get("notes", None)
    p.gateway = overrides.get("gateway", None)
    p.created_at = overrides.get("created_at", datetime.now(timezone.utc))
    return p


FORBIDDEN = HTTPException(status_code=403, detail="Access to this school is not permitted")


# ---------------------------------------------------------------------------
# Health / metrics
# ---------------------------------------------------------------------------
class TestHealthAndMetrics:
    async def test_health_returns_200(self, client):
        resp = await client.get("/health")
        assert resp.status_code == 200

    async def test_metrics_returns_200(self, client):
        resp = await client.get("/metrics")
        assert resp.status_code == 200


# ---------------------------------------------------------------------------
# Billing summary
# ---------------------------------------------------------------------------
class TestBillingSummary:
    async def test_get_summary_200(self, client):
        summary = {
            "school_id": 1,
            "total_assigned": "1000.00",
            "total_collected": "400.00",
            "total_pending": "500.00",
            "total_overdue": "100.00",
            "student_count_overdue": 2,
            "currency": "AUD",
        }
        with patch.object(BillingService, "get_summary", new=AsyncMock(return_value=summary)):
            resp = await client.get("/summary/1")
        assert resp.status_code == 200
        assert resp.json()["school_id"] == 1


# ---------------------------------------------------------------------------
# Fee types
# ---------------------------------------------------------------------------
class TestFeeTypes:
    async def test_list_fee_types_200(self, client):
        with patch.object(BillingService, "list_fee_types", new=AsyncMock(return_value=[make_fee_type()])):
            resp = await client.get("/fee-types/1")
        assert resp.status_code == 200
        assert resp.json()[0]["name"] == "Tuition"

    async def test_create_fee_type_201(self, client):
        with patch.object(BillingService, "create_fee_type", new=AsyncMock(return_value=make_fee_type())):
            resp = await client.post(
                "/fee-types/1",
                json={"name": "Tuition", "amount": "100.00", "currency": "AUD", "frequency": "TERMLY"},
            )
        assert resp.status_code == 201
        assert resp.json()["name"] == "Tuition"

    async def test_update_fee_type_404_when_not_found(self, client):
        with patch.object(BillingService, "update_fee_type", new=AsyncMock(side_effect=ValueError("Fee type not found"))):
            resp = await client.patch("/fee-types/1/999", json={"name": "New Name"})
        assert resp.status_code == 404

    async def test_deactivate_fee_type_204(self, client):
        with patch.object(BillingService, "deactivate_fee_type", new=AsyncMock(return_value=None)):
            resp = await client.delete("/fee-types/1/1")
        assert resp.status_code == 204


# ---------------------------------------------------------------------------
# Discounts
# ---------------------------------------------------------------------------
class TestDiscounts:
    async def test_list_discounts_200(self, client):
        with patch.object(BillingService, "list_discounts", new=AsyncMock(return_value=[make_discount()])):
            resp = await client.get("/discounts/1")
        assert resp.status_code == 200
        assert resp.json()[0]["discount_type"] == "PERCENTAGE"

    async def test_create_discount_201(self, client):
        with patch.object(BillingService, "create_discount", new=AsyncMock(return_value=make_discount())):
            resp = await client.post(
                "/discounts/1",
                json={"name": "Sibling Discount", "discount_type": "PERCENTAGE", "value": "10.00"},
            )
        assert resp.status_code == 201


# ---------------------------------------------------------------------------
# Assign fee
# ---------------------------------------------------------------------------
class TestAssignFee:
    _payload = {
        "fee_type_id": 1,
        "student_ids": [100, 101],
        "due_date": "2026-12-01",
    }

    async def test_assign_fee_201(self, client):
        entries = [make_ledger_entry(student_id=100), make_ledger_entry(student_id=101)]
        with patch.object(BillingService, "assign_fee", new=AsyncMock(return_value=entries)):
            resp = await client.post("/assign/1", json=self._payload)
        assert resp.status_code == 201
        assert len(resp.json()) == 2

    async def test_assign_fee_400_on_validation_error(self, client):
        """Neither student_ids nor class_id provided -> service raises ValueError -> 400."""
        with patch.object(
            BillingService, "assign_fee",
            new=AsyncMock(side_effect=ValueError("Either student_ids or class_id must be provided")),
        ):
            resp = await client.post(
                "/assign/1", json={"fee_type_id": 1, "due_date": "2026-12-01"}
            )
        assert resp.status_code == 400


# ---------------------------------------------------------------------------
# Ledger
# ---------------------------------------------------------------------------
class TestLedger:
    async def test_list_ledger_200(self, client):
        with patch.object(
            BillingService, "list_ledger", new=AsyncMock(return_value=([make_ledger_entry()], 1))
        ):
            resp = await client.get("/ledger/1")
        assert resp.status_code == 200
        body = resp.json()
        assert body["total"] == 1
        assert len(body["items"]) == 1

    async def test_update_ledger_200(self, client):
        with patch.object(
            BillingService, "update_ledger", new=AsyncMock(return_value=make_ledger_entry(status="WAIVED"))
        ):
            resp = await client.patch("/ledger/1/1", json={"status": "WAIVED"})
        assert resp.status_code == 200
        assert resp.json()["status"] == "WAIVED"

    async def test_update_ledger_404_when_not_found(self, client):
        with patch.object(
            BillingService, "update_ledger", new=AsyncMock(side_effect=ValueError("Ledger entry not found"))
        ):
            resp = await client.patch("/ledger/1/999", json={"status": "WAIVED"})
        assert resp.status_code == 404


# ---------------------------------------------------------------------------
# Student ledger — DEF-7 regression lock (ensure_student_access)
# ---------------------------------------------------------------------------
class TestStudentLedger:
    """GET /ledger/{school_id}/student/{student_id} must delegate ownership
    checking to ensure_student_access (allow_parent=False). A STUDENT may
    only read their own ledger; removing that call from the route must make
    these tests fail."""

    async def test_get_student_ledger_200_when_access_granted(self, client):
        with patch("app.api.ensure_student_access", new=AsyncMock(return_value=MagicMock())), \
             patch.object(BillingService, "list_ledger", new=AsyncMock(return_value=([make_ledger_entry()], 1))):
            resp = await client.get("/ledger/1/student/100")
        assert resp.status_code == 200
        assert len(resp.json()) == 1

    async def test_get_student_ledger_404_when_student_not_found(self, client):
        with patch("app.api.ensure_student_access", new=AsyncMock(return_value=None)):
            resp = await client.get("/ledger/1/student/999")
        assert resp.status_code == 404

    async def test_get_student_ledger_403_for_other_students_ledger(self, client):
        """DEF-7: a STUDENT token for student A calling this route for
        student B must be denied by ensure_student_access before any ledger
        data is read. If the guard is removed from the route, this test
        fails because the patched side_effect never fires and the (unmocked)
        real service call path would 500/200 instead of 403."""
        deny = AsyncMock(side_effect=HTTPException(status_code=403, detail="Insufficient permissions"))
        list_ledger = AsyncMock()
        with patch("app.api.ensure_student_access", new=deny), \
             patch.object(BillingService, "list_ledger", new=list_ledger):
            resp = await client.get("/ledger/1/student/200")
        assert resp.status_code == 403
        deny.assert_awaited_once()
        list_ledger.assert_not_awaited()


# ---------------------------------------------------------------------------
# Student fee summary
# ---------------------------------------------------------------------------
class TestStudentFeeSummary:
    async def test_get_student_fee_summary_200(self, client):
        summary = [{
            "student_id": 100,
            "student_name": None,
            "total_fees": "100.00",
            "amount_paid": "0.00",
            "balance": "100.00",
            "overdue_count": 0,
            "pending_count": 1,
            "last_payment_at": None,
        }]
        with patch.object(BillingService, "get_student_fee_summary", new=AsyncMock(return_value=summary)):
            resp = await client.get("/students/1/fee-summary")
        assert resp.status_code == 200


# ---------------------------------------------------------------------------
# Payments
# ---------------------------------------------------------------------------
class TestPayments:
    async def test_record_payment_201(self, client):
        with patch.object(
            BillingService, "record_payment", new=AsyncMock(return_value=(make_payment(), True))
        ):
            resp = await client.post(
                "/payments/1",
                json={"fee_ledger_id": 1, "amount_paid": "50.00", "payment_method": "CASH"},
            )
        assert resp.status_code == 201
        assert resp.json()["amount_paid"] == "50.00"

    async def test_record_payment_replay_returns_200_and_original(self, client):
        """DEF-18: an idempotent replay is a 200 carrying the original payment,
        not a 201 for a second one."""
        original = make_payment(id=9, public_id=uuid.uuid4())
        with patch.object(
            BillingService, "record_payment", new=AsyncMock(return_value=(original, False))
        ):
            resp = await client.post(
                "/payments/1",
                json={
                    "fee_ledger_id": 1,
                    "amount_paid": "50.00",
                    "payment_reference": "RCPT-001",
                },
            )
        assert resp.status_code == 200
        assert resp.json()["public_id"] == str(original.public_id)

    async def test_record_payment_accepts_idempotency_key(self, client):
        """The route must pass an explicit key through to the service."""
        record = AsyncMock(return_value=(make_payment(), True))
        with patch.object(BillingService, "record_payment", new=record):
            resp = await client.post(
                "/payments/1",
                json={
                    "fee_ledger_id": 1,
                    "amount_paid": "50.00",
                    "idempotency_key": "form-submit-abc",
                },
            )
        assert resp.status_code == 201
        assert record.await_args.args[1].idempotency_key == "form-submit-abc"

    async def test_record_payment_404_when_ledger_not_found(self, client):
        with patch.object(
            BillingService, "record_payment", new=AsyncMock(side_effect=ValueError("Ledger entry not found"))
        ):
            resp = await client.post(
                "/payments/1",
                json={"fee_ledger_id": 999, "amount_paid": "50.00"},
            )
        assert resp.status_code == 404

    async def test_list_payments_200(self, client):
        with patch.object(
            BillingService, "list_payments", new=AsyncMock(return_value=([make_payment()], 1))
        ):
            resp = await client.get("/payments/1")
        assert resp.status_code == 200
        assert resp.json()["total"] == 1


# ---------------------------------------------------------------------------
# Cross-school access — DEF-2 regression lock (require_school_access)
# ---------------------------------------------------------------------------
class TestCrossSchoolAccess:
    """Every money-movement route calls require_school_access(current_user,
    school_id) before touching data. Simulating a cross-school caller
    (require_school_access raises 403) must short-circuit every one of these
    routes. If require_school_access is ever removed from a route, its test
    fails because the patched side_effect never fires and the route falls
    through to a 2xx/other response instead of 403."""

    async def test_summary_403(self, client):
        with patch("app.api.require_school_access", side_effect=FORBIDDEN):
            resp = await client.get("/summary/999")
        assert resp.status_code == 403

    async def test_list_fee_types_403(self, client):
        with patch("app.api.require_school_access", side_effect=FORBIDDEN):
            resp = await client.get("/fee-types/999")
        assert resp.status_code == 403

    async def test_create_fee_type_403(self, client):
        with patch("app.api.require_school_access", side_effect=FORBIDDEN):
            resp = await client.post(
                "/fee-types/999",
                json={"name": "Tuition", "amount": "100.00"},
            )
        assert resp.status_code == 403

    async def test_list_discounts_403(self, client):
        with patch("app.api.require_school_access", side_effect=FORBIDDEN):
            resp = await client.get("/discounts/999")
        assert resp.status_code == 403

    async def test_assign_fee_403(self, client):
        with patch("app.api.require_school_access", side_effect=FORBIDDEN):
            resp = await client.post(
                "/assign/999",
                json={"fee_type_id": 1, "student_ids": [100], "due_date": "2026-12-01"},
            )
        assert resp.status_code == 403

    async def test_list_ledger_403(self, client):
        with patch("app.api.require_school_access", side_effect=FORBIDDEN):
            resp = await client.get("/ledger/999")
        assert resp.status_code == 403

    async def test_update_ledger_403(self, client):
        with patch("app.api.require_school_access", side_effect=FORBIDDEN):
            resp = await client.patch("/ledger/999/1", json={"status": "WAIVED"})
        assert resp.status_code == 403

    async def test_student_fee_summary_403(self, client):
        with patch("app.api.require_school_access", side_effect=FORBIDDEN):
            resp = await client.get("/students/999/fee-summary")
        assert resp.status_code == 403

    async def test_record_payment_403(self, client):
        with patch("app.api.require_school_access", side_effect=FORBIDDEN):
            resp = await client.post(
                "/payments/999",
                json={"fee_ledger_id": 1, "amount_paid": "50.00"},
            )
        assert resp.status_code == 403

    async def test_list_payments_403(self, client):
        with patch("app.api.require_school_access", side_effect=FORBIDDEN):
            resp = await client.get("/payments/999")
        assert resp.status_code == 403

    async def test_student_ledger_403(self, client):
        """The student-ledger route also calls require_school_access after
        ensure_student_access resolves the student's real school_id."""
        with patch("app.api.ensure_student_access", new=AsyncMock(return_value=MagicMock(school_id=999))), \
             patch("app.api.require_school_access", side_effect=FORBIDDEN):
            resp = await client.get("/ledger/999/student/100")
        assert resp.status_code == 403


# ---------------------------------------------------------------------------
# Auth enforcement — missing/invalid auth
# ---------------------------------------------------------------------------
class TestAuthEnforcement:
    """The auth dependency chain (Depends(require_roles(...)) -> ultimately
    lynteronlib.auth.get_current_user) is mocked to a single shared
    dependency callable. Overriding that dependency to raise lets us assert
    that a rejected/invalid token or an insufficient role propagates through
    every route as 401/403, without re-testing JWT decoding itself (that is
    lynteronlib's job, and the gateway is the actual signature-verification
    boundary per architecture)."""

    async def test_invalid_token_returns_401(self, client, app_module, fake_current_user_dep):
        async def _raise_401():
            raise HTTPException(status_code=401, detail="Invalid or expired token")

        app_module.dependency_overrides[fake_current_user_dep] = _raise_401
        try:
            resp = await client.get("/summary/1")
        finally:
            app_module.dependency_overrides.pop(fake_current_user_dep, None)
        assert resp.status_code == 401

    async def test_insufficient_role_returns_403(self, client, app_module, fake_current_user_dep):
        async def _raise_403():
            raise HTTPException(status_code=403, detail="Insufficient permissions")

        app_module.dependency_overrides[fake_current_user_dep] = _raise_403
        try:
            resp = await client.get("/fee-types/1")
        finally:
            app_module.dependency_overrides.pop(fake_current_user_dep, None)
        assert resp.status_code == 403


@pytest.fixture
def app_module():
    return app
