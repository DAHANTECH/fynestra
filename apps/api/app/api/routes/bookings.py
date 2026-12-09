from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from typing import List, Literal, Optional
import aiosqlite

from app.core.database import get_v2_db
from app.repositories.booking_repo import (
    BookingResult,
    fetch_booking_years,
    fetch_bookings,
    run_document_matching,
    save_booking_match_review,
)

router = APIRouter(tags=['bookings'])

_VALID_STATUS = {'matched', 'unmatched', 'ignored'}

BookingStatus = Literal['matched', 'unmatched', 'ignored']
ReceiptDocumentType = Literal['rechnungseingang', 'rechnungsausgang', 'sonstige', 'kasse']
MatchSuggestionKind = Literal['payment_context', 'receipt_candidate', 'order_context']
MatchSuggestionSource = Literal['paypal', 'stripe', 'receipt', 'woocommerce']


class BookingMatchSuggestionItem(BaseModel):
    id: str
    kind: MatchSuggestionKind
    confidence: int
    label: str
    detail: str
    source: MatchSuggestionSource
    amount_delta: Optional[float] = None
    payment_source: Optional[Literal['paypal', 'stripe']] = None
    payment_external_id: Optional[str] = None
    payment_occurred_at: Optional[str] = None
    payment_gross_amount: Optional[float] = None
    payment_fee_amount: Optional[float] = None
    payment_net_amount: Optional[float] = None
    receipt_id: Optional[str] = None
    receipt_invoice_number: Optional[str] = None
    receipt_document_date: Optional[str] = None
    receipt_gross_amount: Optional[float] = None
    receipt_file_path: Optional[str] = None
    actionable: bool
    order_id: Optional[str] = None
    order_external_id: Optional[str] = None
    order_number: Optional[str] = None
    order_date: Optional[str] = None
    order_status: Optional[str] = None
    order_total_brutto: Optional[float] = None
    order_currency: Optional[str] = None
    review_status: Optional[Literal['confirmed', 'rejected']] = None
    review_note: Optional[str] = None
    reviewed_at: Optional[str] = None


class BookingItem(BaseModel):
    id: str
    date: str
    counterparty: str
    purpose: str
    amount: float
    status: BookingStatus
    source_file: str
    vendor_name: Optional[str] = None
    expense_cost_type: Optional[Literal['BETRIEBSAUSG', 'PRIVATAUSG', 'GEMISCHT']] = None
    has_expense: bool
    expense_id: Optional[str] = None
    expense_amount_netto: Optional[float] = None
    receipt_id: Optional[str] = None
    receipt_status: Optional[str] = None
    receipt_document_type: Optional[ReceiptDocumentType] = None
    receipt_file_path: Optional[str] = None
    receipt_invoice_number: Optional[str] = None
    receipt_document_date: Optional[str] = None
    receipt_gross_amount: Optional[float] = None
    receipt_vat_amount: Optional[float] = None
    open_receipt_task_id: Optional[str] = None
    open_receipt_task_note: Optional[str] = None
    matching_review_status: Optional[Literal['confirmed', 'rejected']] = None
    matching_reviewed_at: Optional[str] = None
    matching_suggestions: List[BookingMatchSuggestionItem] = Field(default_factory=list)


class BookingYearsResponse(BaseModel):
    years: List[int]
    fallback_year: int


class BookingMatchReviewRequest(BaseModel):
    suggestion_id: str
    status: Literal['confirmed', 'rejected']
    note: Optional[str] = None


class BookingMatchReviewResponse(BaseModel):
    booking: BookingItem
    note: str


class DocumentMatchRunRequest(BaseModel):
    year: Optional[int] = None


class DocumentMatchRunResponse(BaseModel):
    id: str
    scope_year: Optional[int] = None
    status: Literal['success', 'noop', 'partial', 'error']
    bookings_scanned: int
    suggestions_active: int
    suggestions_created: int
    suggestions_updated: int
    suggestions_stale: int
    error_count: int
    message: str


def _to_booking_item(r: BookingResult) -> BookingItem:
    return BookingItem(
        id=r.id,
        date=r.date,
        counterparty=r.counterparty,
        purpose=r.purpose,
        amount=r.amount,
        status=r.status,    # type: ignore[arg-type]
        source_file=r.source_file,
        vendor_name=r.vendor_name,
        expense_cost_type=r.expense_cost_type,  # type: ignore[arg-type]
        has_expense=r.has_expense,
        expense_id=r.expense_id,
        expense_amount_netto=r.expense_amount_netto,
        receipt_id=r.receipt_id,
        receipt_status=r.receipt_status,
        receipt_document_type=r.receipt_document_type,  # type: ignore[arg-type]
        receipt_file_path=r.receipt_file_path,
        receipt_invoice_number=r.receipt_invoice_number,
        receipt_document_date=r.receipt_document_date,
        receipt_gross_amount=r.receipt_gross_amount,
        receipt_vat_amount=r.receipt_vat_amount,
        open_receipt_task_id=r.open_receipt_task_id,
        open_receipt_task_note=r.open_receipt_task_note,
        matching_review_status=r.matching_review_status,  # type: ignore[arg-type]
        matching_reviewed_at=r.matching_reviewed_at,
        matching_suggestions=[
            BookingMatchSuggestionItem(
                id=s.id,
                kind=s.kind,  # type: ignore[arg-type]
                confidence=s.confidence,
                label=s.label,
                detail=s.detail,
                source=s.source,  # type: ignore[arg-type]
                amount_delta=s.amount_delta,
                payment_source=s.payment_source,  # type: ignore[arg-type]
                payment_external_id=s.payment_external_id,
                payment_occurred_at=s.payment_occurred_at,
                payment_gross_amount=s.payment_gross_amount,
                payment_fee_amount=s.payment_fee_amount,
                payment_net_amount=s.payment_net_amount,
                receipt_id=s.receipt_id,
                receipt_invoice_number=s.receipt_invoice_number,
                receipt_document_date=s.receipt_document_date,
                receipt_gross_amount=s.receipt_gross_amount,
                receipt_file_path=s.receipt_file_path,
                actionable=s.actionable,
                order_id=s.order_id,
                order_external_id=s.order_external_id,
                order_number=s.order_number,
                order_date=s.order_date,
                order_status=s.order_status,
                order_total_brutto=s.order_total_brutto,
                order_currency=s.order_currency,
                review_status=s.review_status,  # type: ignore[arg-type]
                review_note=s.review_note,
                reviewed_at=s.reviewed_at,
            )
            for s in r.matching_suggestions
        ],
    )


@router.get('/bookings', response_model=List[BookingItem])
async def list_bookings(
    status: Optional[str]  = Query(default=None),
    search: Optional[str]  = Query(default=None),
    year:   Optional[int]  = Query(default=None),
    db: aiosqlite.Connection = Depends(get_v2_db),
) -> List[BookingItem]:
    if status and status not in _VALID_STATUS:
        raise HTTPException(
            status_code=422,
            detail='Ungültiger Status: {}. Erlaubt: {}'.format(status, sorted(_VALID_STATUS)),
        )
    # Migration 010 stellt bank_transaction in der v2-Datenbank bereit.
    results = await fetch_bookings(db, status=status, search=search, year=year)

    return [_to_booking_item(r) for r in results]


@router.post('/bookings/{booking_id}/match-review', response_model=BookingMatchReviewResponse)
async def review_booking_match_suggestion(
    booking_id: str,
    body: BookingMatchReviewRequest,
    db: aiosqlite.Connection = Depends(get_v2_db),
) -> BookingMatchReviewResponse:
    try:
        result = await save_booking_match_review(
            db,
            booking_id=booking_id,
            suggestion_id=body.suggestion_id,
            status=body.status,
            note=body.note,
        )
    except ValueError as exc:
        message = str(exc)
        status_code = 404 if 'nicht gefunden' in message else 422
        raise HTTPException(status_code=status_code, detail=message) from exc
    return BookingMatchReviewResponse(booking=_to_booking_item(result.booking), note=result.note)


@router.post('/bookings/matching-run', response_model=DocumentMatchRunResponse)
async def run_booking_document_matching(
    body: DocumentMatchRunRequest,
    db: aiosqlite.Connection = Depends(get_v2_db),
) -> DocumentMatchRunResponse:
    try:
        result = await run_document_matching(db, year=body.year)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return DocumentMatchRunResponse(
        id=result.id,
        scope_year=result.scope_year,
        status=result.status,  # type: ignore[arg-type]
        bookings_scanned=result.bookings_scanned,
        suggestions_active=result.suggestions_active,
        suggestions_created=result.suggestions_created,
        suggestions_updated=result.suggestions_updated,
        suggestions_stale=result.suggestions_stale,
        error_count=result.error_count,
        message=result.message,
    )


@router.get('/bookings/years', response_model=BookingYearsResponse)
async def list_booking_years(
    db: aiosqlite.Connection = Depends(get_v2_db),
) -> BookingYearsResponse:
    from datetime import date

    years = await fetch_booking_years(db)
    fallback_year = date.today().year
    return BookingYearsResponse(years=years or [fallback_year], fallback_year=fallback_year)
