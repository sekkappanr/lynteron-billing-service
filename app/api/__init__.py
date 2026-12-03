"""Billing Service API routes."""

import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from lynteronlib.auth import require_roles, require_school_access
from lynteronlib.auth.access_control import ensure_student_access
from ..schemas import (
    FeeTypeResponse,
    CreateFeeTypeRequest,
    UpdateFeeTypeRequest,
    DiscountResponse,
    CreateDiscountRequest,
    FeeLedgerResponse,
    AssignFeeRequest,
    UpdateFeeLedgerRequest,
    PaymentResponse,
    RecordPaymentRequest,
    BillingSummaryResponse,
    StudentFeeStatusResponse,
    PaginatedResponse,
)
from ..services import BillingService
from ..dependencies import get_session

logger = logging.getLogger(__name__)

billing_router = APIRouter(tags=["Billing"])


def _ledger_response(entry) -> FeeLedgerResponse:
    r = FeeLedgerResponse.model_validate(entry)
    r.fee_type_name = entry.fee_type.name if entry.fee_type else None
    return r


@billing_router.get("/summary/{school_id}", response_model=BillingSummaryResponse)
async def get_billing_summary(
    school_id: int,
    session: AsyncSession = Depends(get_session),
    current_user=Depends(require_roles("ADMIN", "OWNER")),
):
    require_school_access(current_user, school_id)
    service = BillingService(session)
    try:
        return await service.get_summary(school_id)
    except Exception as exc:
        logger.exception("Failed to get billing summary: %s", exc)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Failed to get summary")


@billing_router.get("/fee-types/{school_id}", response_model=list[FeeTypeResponse])
async def list_fee_types(
    school_id: int,
    session: AsyncSession = Depends(get_session),
    current_user=Depends(require_roles("ADMIN", "OWNER")),
):
    require_school_access(current_user, school_id)
    service = BillingService(session)
    try:
        fee_types = await service.list_fee_types(school_id)
        return [FeeTypeResponse.model_validate(ft) for ft in fee_types]
    except Exception as exc:
        logger.exception("Failed to list fee types: %s", exc)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Failed to list fee types")


@billing_router.post("/fee-types/{school_id}", response_model=FeeTypeResponse, status_code=status.HTTP_201_CREATED)
async def create_fee_type(
    school_id: int,
    request: CreateFeeTypeRequest,
    session: AsyncSession = Depends(get_session),
    current_user=Depends(require_roles("ADMIN", "OWNER")),
):
    require_school_access(current_user, school_id)
    service = BillingService(session)
    try:
        fee_type = await service.create_fee_type(school_id, request, current_user.user_id)
        await session.commit()
        return FeeTypeResponse.model_validate(fee_type)
    except Exception as exc:
        await session.rollback()
        logger.exception("Failed to create fee type: %s", exc)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Failed to create fee type")


@billing_router.patch("/fee-types/{school_id}/{fee_type_id}", response_model=FeeTypeResponse)
async def update_fee_type(
    school_id: int,
    fee_type_id: int,
    request: UpdateFeeTypeRequest,
    session: AsyncSession = Depends(get_session),
    current_user=Depends(require_roles("ADMIN", "OWNER")),
):
    require_school_access(current_user, school_id)
    service = BillingService(session)
    try:
        fee_type = await service.update_fee_type(fee_type_id, school_id, request)
        await session.commit()
        return FeeTypeResponse.model_validate(fee_type)
    except ValueError as exc:
        await session.rollback()
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except Exception as exc:
        await session.rollback()
        logger.exception("Failed to update fee type: %s", exc)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Failed to update fee type")


@billing_router.delete("/fee-types/{school_id}/{fee_type_id}", status_code=status.HTTP_204_NO_CONTENT)
async def deactivate_fee_type(
    school_id: int,
    fee_type_id: int,
    session: AsyncSession = Depends(get_session),
    current_user=Depends(require_roles("ADMIN", "OWNER")),
):
    require_school_access(current_user, school_id)
    service = BillingService(session)
    try:
        await service.deactivate_fee_type(fee_type_id, school_id)
        await session.commit()
        return None
    except Exception as exc:
        await session.rollback()
        logger.exception("Failed to deactivate fee type: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Failed to deactivate fee type"
        )


@billing_router.get("/discounts/{school_id}", response_model=list[DiscountResponse])
async def list_discounts(
    school_id: int,
    session: AsyncSession = Depends(get_session),
    current_user=Depends(require_roles("ADMIN", "OWNER")),
):
    require_school_access(current_user, school_id)
    service = BillingService(session)
    try:
        discounts = await service.list_discounts(school_id)
        return [DiscountResponse.model_validate(d) for d in discounts]
    except Exception as exc:
        logger.exception("Failed to list discounts: %s", exc)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Failed to list discounts")


@billing_router.post("/discounts/{school_id}", response_model=DiscountResponse, status_code=status.HTTP_201_CREATED)
async def create_discount(
    school_id: int,
    request: CreateDiscountRequest,
    session: AsyncSession = Depends(get_session),
    current_user=Depends(require_roles("ADMIN", "OWNER")),
):
    require_school_access(current_user, school_id)
    service = BillingService(session)
    try:
        discount = await service.create_discount(school_id, request, current_user.user_id)
        await session.commit()
        return DiscountResponse.model_validate(discount)
    except Exception as exc:
        await session.rollback()
        logger.exception("Failed to create discount: %s", exc)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Failed to create discount")


@billing_router.post("/assign/{school_id}", response_model=list[FeeLedgerResponse], status_code=status.HTTP_201_CREATED)
async def assign_fee(
    school_id: int,
    request: AssignFeeRequest,
    session: AsyncSession = Depends(get_session),
    current_user=Depends(require_roles("ADMIN", "OWNER")),
):
    require_school_access(current_user, school_id)
    service = BillingService(session)
    try:
        ledger_entries = await service.assign_fee(school_id, request, current_user.user_id)
        await session.commit()
        return [_ledger_response(le) for le in ledger_entries]
    except ValueError as exc:
        await session.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    except Exception as exc:
        await session.rollback()
        logger.exception("Failed to assign fee: %s", exc)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Failed to assign fee")


@billing_router.get("/ledger/{school_id}", response_model=PaginatedResponse)
async def list_ledger(
    school_id: int,
    status_filter: Optional[str] = None,
    student_id: Optional[int] = None,
    page: int = 1,
    page_size: int = 20,
    session: AsyncSession = Depends(get_session),
    current_user=Depends(require_roles("ADMIN", "OWNER")),
):
    require_school_access(current_user, school_id)
    service = BillingService(session)
    try:
        entries, total = await service.list_ledger(school_id, status_filter, student_id, page, page_size)
        return PaginatedResponse(
            items=[_ledger_response(e) for e in entries],
            total=total,
            page=page,
            page_size=page_size,
        )
    except Exception as exc:
        logger.exception("Failed to list ledger: %s", exc)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Failed to list ledger")


@billing_router.patch("/ledger/{school_id}/{ledger_id}", response_model=FeeLedgerResponse)
async def update_ledger(
    school_id: int,
    ledger_id: int,
    request: UpdateFeeLedgerRequest,
    session: AsyncSession = Depends(get_session),
    current_user=Depends(require_roles("ADMIN", "OWNER")),
):
    require_school_access(current_user, school_id)
    service = BillingService(session)
    try:
        ledger = await service.update_ledger(ledger_id, school_id, request)
        await session.commit()
        return FeeLedgerResponse.model_validate(ledger)
    except ValueError as exc:
        await session.rollback()
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except Exception as exc:
        await session.rollback()
        logger.exception("Failed to update ledger: %s", exc)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Failed to update ledger")


@billing_router.get("/ledger/{school_id}/student/{student_id}", response_model=list[FeeLedgerResponse])
async def get_student_ledger(
    school_id: int,
    student_id: int,
    session: AsyncSession = Depends(get_session),
    current_user=Depends(require_roles("ADMIN", "OWNER", "TEACHER", "STUDENT")),
):
    require_school_access(current_user, school_id)
    # DEF-7 / DEC-27: per-student ownership check, matching every other
    # STUDENT-reachable endpoint. A STUDENT may only read their own ledger; a
    # TEACHER only for a student in a class they are assigned to; ADMIN is
    # school-scoped; OWNER unrestricted. PARENT is not on this route.
    context = await ensure_student_access(
        session, current_user, student_id, allow_parent=False
    )
    if context is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Student not found"
        )
    service = BillingService(session)
    try:
        entries, _ = await service.list_ledger(school_id, student_id=student_id, page=1, page_size=100)
        return [_ledger_response(e) for e in entries]
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Failed to get student ledger: %s", exc)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Failed to get student ledger")


@billing_router.get("/students/{school_id}/fee-summary", response_model=list[StudentFeeStatusResponse])
async def get_student_fee_summary(
    school_id: int,
    session: AsyncSession = Depends(get_session),
    current_user=Depends(require_roles("ADMIN", "OWNER")),
):
    require_school_access(current_user, school_id)
    service = BillingService(session)
    try:
        summaries = await service.get_student_fee_summary(school_id)
        return summaries
    except Exception as exc:
        logger.exception("Failed to get student fee summary: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Failed to get student fee summary"
        )


@billing_router.post("/payments/{school_id}", response_model=PaymentResponse, status_code=status.HTTP_201_CREATED)
async def record_payment(
    school_id: int,
    request: RecordPaymentRequest,
    response: Response,
    session: AsyncSession = Depends(get_session),
    current_user=Depends(require_roles("ADMIN", "OWNER")),
):
    require_school_access(current_user, school_id)
    service = BillingService(session)
    try:
        payment, created = await service.record_payment(school_id, request, current_user.user_id)
        await session.commit()
        if not created:
            # DEF-18: idempotent replay — the original payment, not a new one.
            response.status_code = status.HTTP_200_OK
        return PaymentResponse.model_validate(payment)
    except ValueError as exc:
        await session.rollback()
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except Exception as exc:
        await session.rollback()
        logger.exception("Failed to record payment: %s", exc)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Failed to record payment")


@billing_router.get("/payments/{school_id}", response_model=PaginatedResponse)
async def list_payments(
    school_id: int,
    page: int = 1,
    page_size: int = 20,
    session: AsyncSession = Depends(get_session),
    current_user=Depends(require_roles("ADMIN", "OWNER")),
):
    require_school_access(current_user, school_id)
    service = BillingService(session)
    try:
        payments, total = await service.list_payments(school_id, page, page_size)
        return PaginatedResponse(
            items=[PaymentResponse.model_validate(p) for p in payments],
            total=total,
            page=page,
            page_size=page_size,
        )
    except Exception as exc:
        logger.exception("Failed to list payments: %s", exc)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Failed to list payments")
