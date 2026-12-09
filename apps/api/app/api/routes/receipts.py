from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, field_validator
from typing import List, Literal, Optional
import aiosqlite

from app.core.database import get_v2_db
from app.repositories.credential_repo import get_credentials
from app.repositories.document_upload_event_repo import DocumentUploadEventInput, record_document_upload_event
from app.repositories.receipt_repo import (
    fetch_receipts, fetch_receipt_by_id, create_receipt, update_receipt, link_receipt_to_booking,
    split_receipt_note_context, ReceiptCreateInput, ReceiptNoteContext, ReceiptUpdateInput, compose_receipt_note_context,
    find_receipt_duplicate,
)
from app.services.receipt_source_search import (
    ReceiptSourceImportPayload,
    ReceiptSourceSearchContext,
    ReceiptSourceSearchHit as ReceiptSourceSearchHitData,
    ReceiptSourceSearchResult as ReceiptSourceSearchResultData,
    import_google_drive_hit,
    search_receipt_source,
)
from app.services.receipt_storage import detect_receipt_type, receipt_content_sha256, receipt_inbox_dir, stored_receipt_filename

router = APIRouter(tags=['receipts'])

_VALID_STATUS = {'pending', 'verified', 'linked'}

ReceiptStatus = Literal['pending', 'verified', 'linked']
EditableReceiptStatus = Literal['pending', 'verified']
ReceiptSourceSearchService = Literal['gmail', 'google_drive']
ReceiptDocumentType = Literal['rechnungseingang', 'rechnungsausgang', 'sonstige', 'kasse']

class ReceiptUploadContext(BaseModel):
    source: Literal['receipt_inbox', 'google_drive_import']
    original_path: Optional[str] = None
    review_receipt_id: Optional[str] = None


class ReceiptBookingContext(BaseModel):
    booking_id: str
    expense_id: Optional[str] = None
    booking_date: Optional[str] = None
    counterparty: str
    purpose: str
    amount: float
    status: Literal['matched', 'unmatched', 'ignored']


class ReceiptItem(BaseModel):
    id: str
    vendor_id: Optional[str] = None
    vendor_name: Optional[str] = None
    document_type: Optional[ReceiptDocumentType] = None
    file_path: Optional[str] = None
    mime_type: Optional[str] = None
    invoice_number: Optional[str] = None
    document_date: Optional[str] = None
    gross_amount: Optional[float] = None
    vat_amount: Optional[float] = None
    status: ReceiptStatus
    notes: Optional[str] = None
    created_at: str
    upload_context: Optional[ReceiptUploadContext] = None
    booking_context: Optional[ReceiptBookingContext] = None
    booking_link_status: Optional[Literal['linked', 'not_linked_no_expense']] = None


class ReceiptCreate(BaseModel):
    """Minimal-Payload fuer manuell angelegten Beleg.
    file_path und mime_type sind nicht unterstuetzt (kein Upload in Phase 5E).
    status wird immer auf 'pending' gesetzt."""
    vendor_id: Optional[str] = None
    document_type: Optional[ReceiptDocumentType] = None
    document_date: Optional[str] = None
    invoice_number: Optional[str] = None
    gross_amount: Optional[float] = None
    vat_amount: Optional[float] = None
    notes: Optional[str] = None
    booking_id: Optional[str] = None

    @field_validator('gross_amount')
    @classmethod
    def _gross_non_negative(cls, v: Optional[float]) -> Optional[float]:
        if v is not None and v < 0:
            raise ValueError('gross_amount darf nicht negativ sein')
        return v

    @field_validator('vat_amount')
    @classmethod
    def _vat_non_negative(cls, v: Optional[float]) -> Optional[float]:
        if v is not None and v < 0:
            raise ValueError('vat_amount darf nicht negativ sein')
        return v


class ReceiptUpdate(BaseModel):
    vendor_id: Optional[str] = None
    document_type: Optional[ReceiptDocumentType] = None
    document_date: Optional[str] = None
    invoice_number: Optional[str] = None
    gross_amount: Optional[float] = None
    vat_amount: Optional[float] = None
    notes: Optional[str] = None
    status: Optional[EditableReceiptStatus] = None
    rename_filename: Optional[str] = None

    @field_validator('gross_amount')
    @classmethod
    def _update_gross_non_negative(cls, v: Optional[float]) -> Optional[float]:
        if v is not None and v < 0:
            raise ValueError('gross_amount darf nicht negativ sein')
        return v

    @field_validator('vat_amount')
    @classmethod
    def _update_vat_non_negative(cls, v: Optional[float]) -> Optional[float]:
        if v is not None and v < 0:
            raise ValueError('vat_amount darf nicht negativ sein')
        return v


class ReceiptSourceSearchHit(BaseModel):
    id: str
    title: str
    subtitle: Optional[str] = None
    matched_on: str
    occurred_at: Optional[str] = None
    open_url: Optional[str] = None
    mime_type: Optional[str] = None
    import_supported: bool = False
    import_reason: Optional[str] = None


class ReceiptSourceSearchResult(BaseModel):
    service: ReceiptSourceSearchService
    scope_label: str
    scope_terms: List[str]
    warning: Optional[str] = None
    hits: List[ReceiptSourceSearchHit]


class ReceiptSourceImportRequest(BaseModel):
    service: Literal['google_drive', 'gmail']
    hit_id: str


class ReceiptSourceImportResponse(BaseModel):
    imported_receipt: ReceiptItem
    note: str


class ReceiptBookingLinkRequest(BaseModel):
    booking_id: str


class ReceiptBookingLinkResponse(BaseModel):
    receipt: ReceiptItem
    note: str


def _to_upload_context(original_path: Optional[str], file_path: Optional[str]) -> Optional[ReceiptUploadContext]:
    if not file_path:
        return None
    note_context = ReceiptNoteContext(source='receipt_inbox', original_path=original_path) if original_path else None
    if note_context and note_context.source:
        return ReceiptUploadContext(source='receipt_inbox', original_path=note_context.original_path)
    return None


def _to_booking_context(result) -> Optional[ReceiptBookingContext]:
    if not result.linked_booking_id or result.linked_booking_amount is None or not result.linked_booking_status:
        return None
    return ReceiptBookingContext(
        booking_id=result.linked_booking_id,
        expense_id=result.linked_expense_id,
        booking_date=result.linked_booking_date,
        counterparty=result.linked_booking_counterparty or '',
        purpose=result.linked_booking_purpose or '',
        amount=result.linked_booking_amount,
        status=result.linked_booking_status,  # type: ignore[arg-type]
    )


def _to_receipt_item(result) -> ReceiptItem:
    note_context, user_notes = split_receipt_note_context(result.notes)
    upload_context = None
    if result.file_path and note_context and note_context.source in {'receipt_inbox', 'google_drive_import'}:
        upload_context = ReceiptUploadContext(
            source=note_context.source,  # type: ignore[arg-type]
            original_path=note_context.original_path,
            review_receipt_id=note_context.review_receipt_id,
        )
    return ReceiptItem(
        id=result.id,
        vendor_id=result.vendor_id,
        vendor_name=result.vendor_name,
        document_type=result.document_type,  # type: ignore[arg-type]
        file_path=result.file_path,
        mime_type=result.mime_type,
        invoice_number=result.invoice_number,
        document_date=result.document_date,
        gross_amount=result.gross_amount,
        vat_amount=result.vat_amount,
        status=result.status,  # type: ignore[arg-type]
        notes=user_notes,
        created_at=result.created_at,
        upload_context=upload_context,
        booking_context=_to_booking_context(result),
        booking_link_status=result.booking_link_status,  # type: ignore[arg-type]
    )


def _to_source_search_context(receipt: ReceiptItem) -> ReceiptSourceSearchContext:
    return ReceiptSourceSearchContext(
        receipt_id=receipt.id,
        vendor_name=receipt.vendor_name,
        invoice_number=receipt.invoice_number,
        document_date=receipt.document_date,
        gross_amount=receipt.gross_amount,
        file_path=receipt.file_path,
        original_path=receipt.upload_context.original_path if receipt.upload_context else None,
        booking_counterparty=receipt.booking_context.counterparty if receipt.booking_context else None,
        booking_date=receipt.booking_context.booking_date if receipt.booking_context else None,
    )


def _to_source_search_hit(hit: ReceiptSourceSearchHitData) -> ReceiptSourceSearchHit:
    return ReceiptSourceSearchHit(
        id=hit.id,
        title=hit.title,
        subtitle=hit.subtitle,
        matched_on=hit.matched_on,
        occurred_at=hit.occurred_at,
        open_url=hit.open_url,
        mime_type=hit.mime_type,
        import_supported=hit.import_supported,
        import_reason=hit.import_reason,
    )


def _to_source_search_result(result: ReceiptSourceSearchResultData) -> ReceiptSourceSearchResult:
    return ReceiptSourceSearchResult(
        service=result.service,
        scope_label=result.scope_label,
        scope_terms=result.scope_terms,
        warning=result.warning,
        hits=[_to_source_search_hit(hit) for hit in result.hits],
    )


async def _create_imported_receipt(
    db: aiosqlite.Connection,
    *,
    current_receipt_id: str,
    payload: ReceiptSourceImportPayload,
) -> ReceiptItem:
    external_ref = '{}:{}'.format(payload.service, payload.hit_id)
    file_sha256 = receipt_content_sha256(payload.data)
    duplicate = await find_receipt_duplicate(db, file_sha256=file_sha256, source_external_id=external_ref)
    if duplicate is not None:
        if duplicate.source_external_id == external_ref or duplicate.file_sha256 != file_sha256:
            raise ValueError('Dieser Treffer wurde bereits als Belegkandidat importiert.')
        raise ValueError('Diese Datei ist bereits als Beleg vorhanden ({}).'.format(duplicate.id))

    detected_content_type, ext = detect_receipt_type(payload.data, payload.mime_type)
    stored_filename = stored_receipt_filename(payload.original_path, payload.filename, ext)
    target = receipt_inbox_dir() / stored_filename
    target.write_bytes(payload.data)

    try:
        imported = await create_receipt(
            db,
            ReceiptCreateInput(
                file_path=str(target),
                mime_type=detected_content_type,
                file_sha256=file_sha256,
                source_external_id=external_ref,
                notes=compose_receipt_note_context(
                    ReceiptNoteContext(
                        source='google_drive_import',
                        original_path=payload.original_path,
                        external_id=external_ref,
                        review_receipt_id=current_receipt_id,
                    ),
                    None,
                ),
            ),
        )
        await record_document_upload_event(
            db,
            DocumentUploadEventInput(
                kind='receipt_inbox_upload',
                source='google_drive_import',
                filename=payload.filename,
                file_sha256=file_sha256,
                item_count=1,
                created_count=1,
                duplicate_count=0,
                rejected_count=0,
            ),
        )
    except Exception:
        if target.exists():
            target.unlink()
        raise
    return _to_receipt_item(imported)


@router.get('/receipts', response_model=List[ReceiptItem])
async def list_receipts(
    status: Optional[str] = Query(default=None),
    year: Optional[int] = Query(default=None),
    db: aiosqlite.Connection = Depends(get_v2_db),
) -> List[ReceiptItem]:
    if status and status not in _VALID_STATUS:
        # Eingabewert bewusst NICHT zurueckspiegeln (Konsistenz zur main.py-Linie:
        # 422 spiegeln nie den Request-Wert). Erlaubte Werte sind statisch, kein Leak.
        raise HTTPException(
            status_code=422,
            detail='Ungültiger Status. Erlaubt: {}'.format(sorted(_VALID_STATUS)),
        )
    results = await fetch_receipts(db, status=status, year=year)
    return [_to_receipt_item(r) for r in results]


@router.post('/receipts', response_model=ReceiptItem, status_code=201)
async def create_receipt_endpoint(
    body: ReceiptCreate,
    db: aiosqlite.Connection = Depends(get_v2_db),
) -> ReceiptItem:
    try:
        result = await create_receipt(
            db,
            ReceiptCreateInput(
                vendor_id=body.vendor_id,
                document_type=body.document_type,
                document_date=body.document_date,
                invoice_number=body.invoice_number,
                gross_amount=body.gross_amount,
                vat_amount=body.vat_amount,
                notes=body.notes,
                booking_id=body.booking_id,
            ),
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    return _to_receipt_item(result)


@router.get('/receipts/{receipt_id}', response_model=ReceiptItem)
async def get_receipt(
    receipt_id: str,
    db: aiosqlite.Connection = Depends(get_v2_db),
) -> ReceiptItem:
    try:
        result = await fetch_receipt_by_id(db, receipt_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return _to_receipt_item(result)


@router.get('/receipts/{receipt_id}/source-search', response_model=ReceiptSourceSearchResult)
async def search_receipt_source_endpoint(
    receipt_id: str,
    service: ReceiptSourceSearchService = Query(...),
    db: aiosqlite.Connection = Depends(get_v2_db),
) -> ReceiptSourceSearchResult:
    try:
        receipt_result = await fetch_receipt_by_id(db, receipt_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    credentials = await get_credentials(db, service)
    if not credentials:
        raise HTTPException(status_code=422, detail='Diese Quelle ist noch nicht einsatzbereit konfiguriert.')

    try:
        result = await search_receipt_source(service, credentials, _to_source_search_context(_to_receipt_item(receipt_result)))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    return _to_source_search_result(result)


@router.post('/receipts/{receipt_id}/source-import', response_model=ReceiptSourceImportResponse)
async def import_receipt_source_endpoint(
    receipt_id: str,
    body: ReceiptSourceImportRequest,
    db: aiosqlite.Connection = Depends(get_v2_db),
) -> ReceiptSourceImportResponse:
    try:
        await fetch_receipt_by_id(db, receipt_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    if body.service == 'gmail':
        raise HTTPException(
            status_code=422,
            detail='Gmail-Treffer bleiben in diesem Slice read-only, weil eine E-Mail mehrere Anhänge enthalten kann.',
        )
    if body.service != 'google_drive':
        raise HTTPException(status_code=422, detail='Diese Quelle unterstuetzt noch keinen direkten Import.')

    credentials = await get_credentials(db, body.service)
    if not credentials:
        raise HTTPException(status_code=422, detail='Diese Quelle ist noch nicht einsatzbereit konfiguriert.')

    try:
        payload = await import_google_drive_hit(credentials, body.hit_id)
        await db.execute('BEGIN IMMEDIATE')
        imported_receipt = await _create_imported_receipt(db, current_receipt_id=receipt_id, payload=payload)
        await db.commit()
    except ValueError as exc:
        await db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    return ReceiptSourceImportResponse(
        imported_receipt=imported_receipt,
        note='Treffer als neuer pending Belegkandidat in die Bulk-Inbox importiert. Der aktuell geoeffnete Beleg blieb unveraendert.',
    )


@router.patch('/receipts/{receipt_id}', response_model=ReceiptItem)
async def update_receipt_endpoint(
    receipt_id: str,
    body: ReceiptUpdate,
    db: aiosqlite.Connection = Depends(get_v2_db),
) -> ReceiptItem:
    payload = body.model_dump(exclude_unset=True)
    if not payload:
        raise HTTPException(status_code=422, detail='Bitte mindestens ein Feld aktualisieren.')

    try:
        result = await update_receipt(
            db,
            receipt_id,
            ReceiptUpdateInput(**payload),
        )
    except ValueError as exc:
        detail = str(exc)
        if detail == 'Receipt nicht gefunden.':
            raise HTTPException(status_code=404, detail=detail) from exc
        raise HTTPException(status_code=422, detail=detail) from exc

    return _to_receipt_item(result)


@router.post('/receipts/{receipt_id}/link-booking', response_model=ReceiptBookingLinkResponse)
async def link_receipt_booking_endpoint(
    receipt_id: str,
    body: ReceiptBookingLinkRequest,
    db: aiosqlite.Connection = Depends(get_v2_db),
) -> ReceiptBookingLinkResponse:
    try:
        result = await link_receipt_to_booking(
            db,
            receipt_id=receipt_id,
            booking_id=body.booking_id,
        )
    except ValueError as exc:
        detail = str(exc)
        if detail == 'Receipt nicht gefunden.' or detail == 'Kontobewegung nicht gefunden.':
            raise HTTPException(status_code=404, detail=detail) from exc
        raise HTTPException(status_code=422, detail=detail) from exc

    return ReceiptBookingLinkResponse(
        receipt=_to_receipt_item(result),
        note='Beleg wurde mit der ausgewaehlten Kontobewegung verknuepft. Es wurde nur ein echter Expense-Receipt-Link gesetzt.',
    )
