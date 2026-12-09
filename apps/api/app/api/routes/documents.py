"""Belege-Zentrale: Import-Fassade fuer echte Dokument-/Bankbewegungs-Workflows."""
from app.repositories.company_profile_repo import fetch_company_profile
from typing import Iterable, Literal, Optional
from pathlib import Path
from dataclasses import dataclass
import calendar
import hashlib
import inspect
import json
import os
from datetime import date as _date, datetime as _datetime, timezone as _timezone, timedelta as _timedelta

import aiosqlite
import httpx
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
import io

from app.core.config import settings
from app.core.database import get_v2_db
from app.repositories.document_upload_event_repo import (
    DocumentUploadEventInput,
    fetch_latest_document_upload_status,
    record_document_upload_event,
)
from app.repositories.document_source_sync_repo import (
    DocumentSourceSyncEventInput,
    count_woocommerce_order_context,
    fetch_woocommerce_klaerungsbestand,
    fetch_latest_document_source_sync_status,
    record_document_source_sync_event,
    upsert_payment_source_items,
)
from app.repositories.document_receipt_package_repo import (
    build_document_receipt_package,
    fetch_bookings_for_receipt_package,
)
from app.repositories.document_dedup_repo import cleanup_document_duplicates
from app.repositories.credential_repo import get_credentials, DEFAULT_RECEIPT_UPLOAD_TARGET_URL
from app.repositories.datev_assignment_repo import (
    DatevAssignmentRunInput,
    DatevAssignmentSourceFileInput,
    create_datev_assignment_run,
    create_datev_assignment_worklist_run,
    fetch_datev_assignment_run,
    fetch_datev_assignment_worklist_run,
    list_datev_assignment_runs,
    upsert_datev_assignment_feedback,
)
from app.repositories import gmail_scan_repo as scan_repo
from app.repositories import dedup_index_repo
from app.services import google_drive_oauth
from app.services.google_drive_upload import GoogleDriveUploadError, upload_file_to_folder
from app.repositories.receipt_repo import (
    ReceiptCreateInput,
    ReceiptNoteContext,
    compose_receipt_note_context,
    create_receipt,
    find_receipt_duplicate,
)
from app.repositories.tax_package_import_repo import commit_fyrst_import_draft, create_fyrst_import_draft, set_draft_storage
from app.services.fyrst_csv_archive import archive_fyrst_csv
from app.services.fyrst_source import FyrstSourceError, list_fyrst_source, read_fyrst_source
from app.services.fyrst_csv_import import FyrstCsvValidationError, parse_fyrst_csv_bytes
from app.services.datev_assignment_parser import (
    DatevAssignmentCsvValidationError,
    parse_datev_assignment_csv_bytes,
)
from app.services.datev_assignment_matcher import build_datev_assignment_match_preview_from_parsed
from app.services.payment_source_sync import fetch_paypal_transactions, fetch_stripe_balance_transactions
from app.services.receipt_storage import (
    MAX_RECEIPT_UPLOAD_BYTES,
    detect_receipt_type,
    receipt_content_sha256,
    receipt_inbox_dir,
    stored_receipt_filename,
)
from app.services.woocommerce_customer_sync import (
    herkunft_gruende_aufteilen, prüffall_meldung, prüffall_offen, sync_woocommerce_customers)
from app.services import gmail_beleg_scan as gscan
from app.services import beleg_dedup_key
from app.services import google_drive_read
from fastapi.concurrency import run_in_threadpool

router = APIRouter(tags=['documents'])

ReceiptDocumentType = Literal['rechnungseingang', 'rechnungsausgang', 'sonstige', 'kasse']
DocumentUploadSource = Literal['receipt_inbox', 'google_drive_import']

_DEFAULT_DRIVE_INBOX_CANDIDATES = tuple(settings.fynestra_inbox_dirs)

_DATEV_ARBEITSLISTE_DIR = Path(os.environ.get(
    'FYNESTRA_DATEV_ARBEITSLISTE_DIR',
    str(settings.datev_arbeitsliste_dir),
))


@dataclass(frozen=True)
class DocumentReceiptImportCandidate:
    original_filename: str
    original_path: str
    data: bytes
    content_type_hint: str = ''
    source_external_id: Optional[str] = None


class DocumentFyrstImportDraftSummary(BaseModel):
    id: str
    filename: str
    file_sha256: str
    target_year: Optional[int] = None
    format: Literal['fyrst_raw', 'fyrst_categorized', 'datev_kontobewegungen', 'bank_standard']
    status: Literal['validated', 'has_errors', 'invalid']
    row_count: int
    valid_count: int
    importable_count: int
    duplicate_count: int
    error_count: int
    total_inflow: float
    total_outflow: float
    covered_months: list[int]
    missing_months: list[int]
    out_of_year_count: int


class DocumentFyrstImportDraftRow(BaseModel):
    id: str
    draft_id: str
    row_no: int
    row_status: Literal['valid', 'error']
    duplicate_scope: Literal['none', 'existing_booking', 'existing_draft', 'batch', 'out_of_year', 'not_applicable']
    booking_date: Optional[str] = None
    year: Optional[int] = None
    month: Optional[int] = None
    direction: Optional[Literal['inflow', 'outflow']] = None
    counterparty: str
    purpose: str
    amount: Optional[float] = None
    import_key: Optional[str] = None
    error_message: Optional[str] = None


class DocumentFyrstImportDraftStorage(BaseModel):
    storage_target: Optional[Literal['drive', 'local']] = None
    storage_status: Optional[Literal['archived', 'reused', 'skipped', 'failed', 'source']] = None
    drive_file_id: Optional[str] = None
    drive_file_url: Optional[str] = None
    local_path: Optional[str] = None
    storage_message: Optional[str] = None


class DocumentFyrstImportDraftResponse(BaseModel):
    draft: DocumentFyrstImportDraftSummary
    preview_rows: list[DocumentFyrstImportDraftRow]
    storage: Optional[DocumentFyrstImportDraftStorage] = None
    note: str


class DocumentFyrstImportDraftCommitRequest(BaseModel):
    confirmed: bool


class DocumentFyrstImportDraftCommitResponse(BaseModel):
    draft_id: str
    status: Literal['committed', 'partial', 'noop']
    inserted_count: int
    already_committed_count: int
    skipped_duplicate_count: int
    skipped_not_importable_count: int
    bank_transaction_ids: list[str]
    note: str


class DocumentReceiptPackageRequest(BaseModel):
    booking_ids: list[str]
    year: int
    scope: Literal['selected', 'filtered', 'year']
    scope_context: Literal['default', 'import_focus'] = 'default'


class DocumentReceiptInboxUploadedItem(BaseModel):
    receipt_id: str
    document_type: Optional[ReceiptDocumentType] = None
    original_filename: str
    original_path: str
    stored_filename: str
    file_path: str
    file_sha256: str
    content_type: Literal['application/pdf', 'image/png', 'image/jpeg', 'image/webp']
    size_bytes: int


class DocumentReceiptInboxRejectedItem(BaseModel):
    original_filename: str
    original_path: str
    reason: str


class DocumentReceiptInboxUploadResponse(BaseModel):
    created: list[DocumentReceiptInboxUploadedItem]
    rejected: list[DocumentReceiptInboxRejectedItem]
    created_count: int
    rejected_count: int
    duplicate_count: int
    total_count: int
    note: str


class DocumentUploadStatusItem(BaseModel):
    source: Literal['fyrst_csv', 'receipt_inbox', 'google_drive_import']
    kind: Optional[Literal['fyrst_csv_upload', 'receipt_inbox_upload']] = None
    last_upload_at: Optional[str] = None
    last_filename: Optional[str] = None
    file_sha256: Optional[str] = None
    document_type: Optional[ReceiptDocumentType] = None
    period_start: Optional[str] = None
    period_end: Optional[str] = None
    scan_path: Optional[str] = None
    item_count: int = 0
    created_count: int = 0
    duplicate_count: int = 0
    rejected_count: int = 0


class DocumentUploadStatusResponse(BaseModel):
    sources: list[DocumentUploadStatusItem]


class DocumentSourceSyncStatusItem(BaseModel):
    source: Literal['fyrst_csv', 'receipt_inbox', 'google_drive', 'paypal', 'stripe', 'woocommerce', 'gmail', 'hubspot']
    action: Optional[str] = None
    status: Optional[Literal['success', 'partial', 'error', 'noop']] = None
    last_synced_at: Optional[str] = None
    period_start: Optional[str] = None
    period_end: Optional[str] = None
    item_count: int = 0
    imported_count: int = 0
    updated_count: int = 0
    duplicate_count: int = 0
    fee_count: int = 0
    error_count: int = 0
    message: Optional[str] = None


class DocumentSourceSyncStatusResponse(BaseModel):
    sources: list[DocumentSourceSyncStatusItem]


class WooCommerceKlaerungsbestandResponse(BaseModel):
    """Der offene Klärungsbestand der WooCommerce-Belege, aus der Datenbank gezählt.

    ⛔ Nicht zu verwechseln mit den Zählern in `DocumentSourceSyncResponse`. Die melden, was
    EIN Lauf verändert hat; ein zweiter Sync ohne Änderung im Shop meldet dort 0, obwohl
    dieselben Belege offen bleiben. Erst diese Antwort erlaubt der Revenue-Seite die Aussage
    "nichts offen" - und nur dann, wenn auch die unbestimmten Zahlen 0 sind.
    """

    year: Optional[int] = None
    gesamt: int
    herkunft_offen: int
    herkunft_fibu_gesperrt: int
    herkunft_unbestimmt: int
    zu_pruefen: int
    steuerdrift: int
    steuerdrift_unbestimmt: int


class DocumentSourceSyncResponse(BaseModel):
    source: Literal['paypal', 'stripe', 'woocommerce']
    status: Literal['success', 'partial', 'error', 'noop']
    period_start: Optional[str] = None
    period_end: Optional[str] = None
    item_count: int
    imported_count: int
    updated_count: int
    duplicate_count: int
    fee_count: int
    error_count: int
    message: str
    # Nur WooCommerce: Aufteilungen und Prüffälle der Versandherkunft aus dem Sync (P2-2, P2-5).
    herkunft_prueffaelle: list[dict] = []


class DocumentDedupCleanupRequest(BaseModel):
    apply: bool = False


class DocumentReceiptDuplicateGroupItem(BaseModel):
    key: str
    canonical_id: str
    duplicate_ids: list[str]
    reason: str


class DocumentUnsafeDuplicateGroupItem(BaseModel):
    key: str
    receipt_ids: list[str]
    reason: str


class DocumentDedupCleanupResponse(BaseModel):
    applied: bool
    receipts_seen: int
    duplicate_groups_found: int
    unsafe_groups_found: int
    receipt_duplicate_groups: list[DocumentReceiptDuplicateGroupItem]
    unsafe_receipt_groups: list[DocumentUnsafeDuplicateGroupItem]
    receipts_merged: int
    receipt_hashes_backfilled: int
    upload_events_removed: int
    source_sync_events_removed: int
    note: str


class DocumentDatevAssignmentSourceFileCreate(BaseModel):
    role: Literal['bank', 'receipts']
    filename: str
    file_sha256: Optional[str] = None
    size_bytes: Optional[int] = None
    row_count: int = 0
    status: Literal['registered', 'parsed', 'invalid'] = 'registered'
    error_message: Optional[str] = None


class DocumentDatevAssignmentImportRunCreate(BaseModel):
    title: Optional[str] = None
    period_start: Optional[str] = None
    period_end: Optional[str] = None
    note: Optional[str] = None
    source_files: list[DocumentDatevAssignmentSourceFileCreate] = []


class DocumentDatevAssignmentRunSummary(BaseModel):
    id: str
    title: Optional[str] = None
    status: Literal['draft', 'ready', 'error', 'archived']
    period_start: Optional[str] = None
    period_end: Optional[str] = None
    note: Optional[str] = None
    source_file_count: int
    bank_row_count: int
    receipt_row_count: int
    work_item_count: int
    feedback_count: int
    created_at: str
    updated_at: str


class DocumentDatevAssignmentSourceFile(BaseModel):
    id: str
    run_id: str
    role: Literal['bank', 'receipts']
    filename: str
    file_sha256: Optional[str] = None
    size_bytes: Optional[int] = None
    row_count: int
    status: Literal['registered', 'parsed', 'invalid']
    error_message: Optional[str] = None
    created_at: str


class DocumentDatevAssignmentImportRunResponse(BaseModel):
    run: DocumentDatevAssignmentRunSummary
    source_files: list[DocumentDatevAssignmentSourceFile]
    note: str


class DocumentDatevAssignmentImportRunListResponse(BaseModel):
    runs: list[DocumentDatevAssignmentRunSummary]


class DocumentDatevAssignmentBankPreviewRow(BaseModel):
    row_no: int
    booking_date: Optional[str] = None
    amount: Optional[float] = None
    currency: str
    counterparty: str
    purpose: str
    datev_document_count: Optional[int] = None
    datev_checked: Optional[bool] = None
    row_key: str
    error_message: Optional[str] = None


class DocumentDatevAssignmentReceiptPreviewRow(BaseModel):
    row_no: int
    document_date: Optional[str] = None
    gross_amount: Optional[float] = None
    currency: str
    document_type: str
    vendor_name: str
    invoice_number: str
    datev_document_id: str
    row_key: str
    error_message: Optional[str] = None


class DocumentDatevAssignmentParsePreviewResponse(BaseModel):
    role: Literal['bank', 'receipts']
    filename: str
    file_sha256: str
    row_count: int
    valid_count: int
    error_count: int
    header: list[str]
    bank_rows: list[DocumentDatevAssignmentBankPreviewRow]
    receipt_rows: list[DocumentDatevAssignmentReceiptPreviewRow]
    note: str


class DocumentDatevAssignmentMatchCandidateResponse(BaseModel):
    receipt_row_key: str
    receipt_row_no: int
    vendor_name: str
    invoice_number: str
    datev_document_id: str
    document_date: Optional[str] = None
    gross_amount: Optional[float] = None
    amount_delta: Optional[float] = None
    score: int
    reasons: list[str]
    direction_mismatch: bool = False


class DocumentDatevAssignmentWorkItemPreviewRow(BaseModel):
    bank_row_key: str
    bank_row_no: int
    booking_date: Optional[str] = None
    bank_amount: Optional[float] = None
    counterparty: str
    purpose: str
    status: Literal[
        'zuordnen',
        'beleg_da',
        'pruefen',
        'fehlt',
        'bestaetigt',
        'erledigt',
        'gebucht',
        'privat',
        'einnahme',
        'intern',
    ]
    confidence: int
    provider_name: str
    datev_search_term: str
    receipt_row_key: Optional[str] = None
    receipt_row_no: Optional[int] = None
    receipt_amount: Optional[float] = None
    amount_delta: Optional[float] = None
    reasons: list[str]
    note: str
    candidates: list[DocumentDatevAssignmentMatchCandidateResponse]


class DocumentDatevAssignmentMatchSummaryResponse(BaseModel):
    total_bank_rows: int
    work_item_count: int
    matched_count: int
    review_count: int
    missing_count: int
    no_receipt_needed_count: int
    invalid_bank_row_count: int
    invalid_receipt_row_count: int


class DocumentDatevAssignmentMatchPreviewResponse(BaseModel):
    summary: DocumentDatevAssignmentMatchSummaryResponse
    items: list[DocumentDatevAssignmentWorkItemPreviewRow]
    note: str


class DocumentDatevAssignmentPersistedWorkItem(DocumentDatevAssignmentWorkItemPreviewRow):
    id: str
    run_id: str
    stored_status: Literal[
        'zuordnen',
        'pruefen',
        'fehlt',
        'bestaetigt',
        'erledigt',
        'privat',
        'einnahme',
        'intern',
    ]
    feedback_status: Optional[Literal[
        'offen',
        'erledigt',
        'belegnummer_stimmt',
        'belegnummer_falsch',
        'beleg_vorhanden',
        'beleg_fehlt',
    ]] = None
    corrected_invoice_number: Optional[str] = None
    feedback_note: Optional[str] = None
    feedback_updated_at: Optional[str] = None


class DocumentDatevAssignmentWorklistRunResponse(DocumentDatevAssignmentImportRunResponse):
    summary: DocumentDatevAssignmentMatchSummaryResponse
    items: list[DocumentDatevAssignmentPersistedWorkItem]


class DocumentDatevAssignmentFeedbackUpdate(BaseModel):
    feedback_status: Literal[
        'offen',
        'erledigt',
        'belegnummer_stimmt',
        'belegnummer_falsch',
        'beleg_vorhanden',
        'beleg_fehlt',
    ]
    corrected_invoice_number: Optional[str] = None
    note: Optional[str] = None


def _period_from_year_months(year: Optional[int], months: list[int]) -> tuple[Optional[str], Optional[str]]:
    if year is None or not months:
        return None, None
    valid_months = sorted(month for month in set(months) if 1 <= month <= 12)
    if not valid_months:
        return None, None
    first_month = valid_months[0]
    last_month = valid_months[-1]
    last_day = calendar.monthrange(year, last_month)[1]
    return f'{year}-{first_month:02d}-01', f'{year}-{last_month:02d}-{last_day:02d}'


def _period_from_fyrst_rows(rows: Iterable[object]) -> tuple[Optional[str], Optional[str]]:
    booking_dates = sorted(
        row.booking_date
        for row in rows
        if getattr(row, 'is_valid', False) and getattr(row, 'booking_date', None) is not None
    )
    if not booking_dates:
        return None, None
    return booking_dates[0].isoformat(), booking_dates[-1].isoformat()


def _period_from_datev_assignment_bank_rows(rows: Iterable[object]) -> tuple[Optional[str], Optional[str]]:
    booking_dates = sorted(
        row.booking_date
        for row in rows
        if getattr(row, 'is_valid', False) and getattr(row, 'booking_date', None) is not None
    )
    if not booking_dates:
        return None, None
    return str(booking_dates[0]), str(booking_dates[-1])


def _normalized_source_external_id(source: DocumentUploadSource, original_path: str) -> str:
    normalized_path = '/'.join(part for part in Path(original_path).parts if part not in {'', '.', '..'})
    normalized_path = normalized_path.casefold().strip() or Path(original_path).name.casefold().strip()
    digest = hashlib.sha256(normalized_path.encode('utf-8')).hexdigest()[:32]
    prefix = 'google_drive_local' if source == 'google_drive_import' else 'receipt_inbox'
    return f'{prefix}:{digest}'


def _manual_receipt_source_external_id(original_path: str) -> Optional[str]:
    normalized_path = original_path.strip().replace('\\', '/')
    if '/' not in normalized_path:
        return None
    return _normalized_source_external_id('receipt_inbox', normalized_path)


def _compose_upload_notes(
    source: DocumentUploadSource,
    original_path: str,
    source_external_id: Optional[str],
) -> str:
    if source == 'receipt_inbox':
        return 'Inbox-Upload aus Belegzentrale. Originalpfad: {}'.format(original_path)
    return compose_receipt_note_context(
        ReceiptNoteContext(
            source='google_drive_import',
            original_path=original_path,
            external_id=source_external_id,
        ),
        None,
    ) or 'Quellenimport aus Belegsuche.'


def _configured_drive_inbox_path(credentials: Optional[dict]) -> Optional[Path]:
    path_value = str((credentials or {}).get('local_receipt_inbox_path') or '').strip()
    return Path(path_value).expanduser() if path_value else None


def _configured_receipt_upload_storage_path(credentials: Optional[dict]) -> Optional[Path]:
    path_value = str((credentials or {}).get('local_upload_folder_path') or '').strip()
    if not path_value:
        return None
    path = Path(path_value).expanduser()
    if not path.is_absolute():
        raise ValueError('Lokaler Beleg-Zielordner muss ein absoluter Pfad sein.')
    allowed_roots = [settings.db_path.parent.resolve()]
    try:
        home = Path.home().resolve()
        allowed_roots.append(home)
    except RuntimeError:
        pass
    resolved = path.resolve(strict=False)
    if not any(resolved == root or root in resolved.parents for root in allowed_roots):
        raise ValueError('Lokaler Beleg-Zielordner muss im FYNESTRA-Datenordner oder im Benutzerordner liegen.')
    path = resolved
    path.mkdir(parents=True, exist_ok=True)
    if not path.is_dir():
        raise ValueError('Lokaler Beleg-Zielordner ist kein Ordner: {}'.format(path))
    return path


def _resolve_drive_inbox_path(folder_path: Optional[str], configured_path: Optional[Path] = None) -> Path:
    if folder_path:
        path = Path(folder_path).expanduser()
        if not path.is_dir():
            raise ValueError('Drive-Inbox-Ordner nicht gefunden: {}'.format(path))
        return path
    if configured_path is not None:
        if not configured_path.is_dir():
            raise ValueError('Konfigurierter Drive-Inbox-Ordner nicht gefunden: {}'.format(configured_path))
        return configured_path
    for path in _DEFAULT_DRIVE_INBOX_CANDIDATES:
        if path.is_dir():
            return path
    if not _DEFAULT_DRIVE_INBOX_CANDIDATES:
        raise ValueError('Kein Inbox-Ordner konfiguriert. FYNESTRA_INBOX_DIRS als JSON-Liste oder mit Doppelpunkt getrennten Pfaden setzen.')
    candidates = ', '.join(str(path) for path in _DEFAULT_DRIVE_INBOX_CANDIDATES)
    raise ValueError('Kein lokaler Google-Drive-Inbox-Ordner gefunden. Geprüfte Pfade: {}'.format(candidates))


def _scan_drive_inbox_candidates(root: Path) -> tuple[list[DocumentReceiptImportCandidate], list[DocumentReceiptInboxRejectedItem], int]:
    candidates: list[DocumentReceiptImportCandidate] = []
    rejected: list[DocumentReceiptInboxRejectedItem] = []
    total_count = 0
    for path in sorted(root.rglob('*')):
        if not path.is_file():
            continue
        total_count += 1
        try:
            relative_path = path.relative_to(root).as_posix()
        except ValueError:
            relative_path = path.name
        original_path = 'Google Drive Inbox/{}'.format(relative_path)
        try:
            size_bytes = path.stat().st_size
        except OSError as exc:
            rejected.append(DocumentReceiptInboxRejectedItem(
                original_filename=path.name,
                original_path=original_path,
                reason='Datei konnte nicht gelesen werden: {}'.format(exc.__class__.__name__),
            ))
            continue
        if size_bytes > MAX_RECEIPT_UPLOAD_BYTES:
            rejected.append(DocumentReceiptInboxRejectedItem(
                original_filename=path.name,
                original_path=original_path,
                reason='Datei zu gross (max 20 MB)',
            ))
            continue
        try:
            data = path.read_bytes()
        except OSError as exc:
            rejected.append(DocumentReceiptInboxRejectedItem(
                original_filename=path.name,
                original_path=original_path,
                reason='Datei konnte nicht gelesen werden: {}'.format(exc.__class__.__name__),
            ))
            continue
        candidates.append(DocumentReceiptImportCandidate(
            original_filename=path.name,
            original_path=original_path,
            data=data,
            content_type_hint='',
            source_external_id=_normalized_source_external_id('google_drive_import', original_path),
        ))
    return candidates, rejected, total_count


async def _import_receipt_candidates(
    v2_db: aiosqlite.Connection,
    candidates: list[DocumentReceiptImportCandidate],
    *,
    source: DocumentUploadSource,
    document_type: Optional[ReceiptDocumentType] = None,
    storage_dir: Optional[Path] = None,
    initial_rejected: Optional[list[DocumentReceiptInboxRejectedItem]] = None,
    total_count: Optional[int] = None,
    event_filename: Optional[str] = None,
    scan_path: Optional[str] = None,
) -> DocumentReceiptInboxUploadResponse:
    created: list[DocumentReceiptInboxUploadedItem] = []
    rejected: list[DocumentReceiptInboxRejectedItem] = list(initial_rejected or [])
    stored_paths: list[Path] = []
    seen_hashes: dict[str, str] = {}
    duplicate_count = 0

    try:
        await v2_db.execute('BEGIN IMMEDIATE')
        for candidate in candidates:
            original_filename = candidate.original_filename.strip() or 'beleg'
            original_path = candidate.original_path.strip() or original_filename
            data = candidate.data

            if not data:
                rejected.append(DocumentReceiptInboxRejectedItem(
                    original_filename=original_filename,
                    original_path=original_path,
                    reason='Leere Datei',
                ))
                continue

            if len(data) > MAX_RECEIPT_UPLOAD_BYTES:
                rejected.append(DocumentReceiptInboxRejectedItem(
                    original_filename=original_filename,
                    original_path=original_path,
                    reason='Datei zu gross (max 20 MB)',
                ))
                continue

            try:
                content_type, ext = detect_receipt_type(data, candidate.content_type_hint)
            except ValueError as exc:
                rejected.append(DocumentReceiptInboxRejectedItem(
                    original_filename=original_filename,
                    original_path=original_path,
                    reason=str(exc),
                ))
                continue

            file_sha256 = receipt_content_sha256(data)
            batch_duplicate_path = seen_hashes.get(file_sha256)
            if batch_duplicate_path is not None:
                duplicate_count += 1
                rejected.append(DocumentReceiptInboxRejectedItem(
                    original_filename=original_filename,
                    original_path=original_path,
                    reason='Dublettenprüfung: identischer Dateiinhalt bereits in dieser Auswahl ({})'.format(batch_duplicate_path),
                ))
                continue

            source_external_id = candidate.source_external_id
            if source_external_id is None and source == 'google_drive_import':
                source_external_id = _normalized_source_external_id(source, original_path)
            duplicate = await find_receipt_duplicate(
                v2_db,
                file_sha256=file_sha256,
                source_external_id=source_external_id,
            )
            if duplicate is not None:
                duplicate_count += 1
                rejected.append(DocumentReceiptInboxRejectedItem(
                    original_filename=original_filename,
                    original_path=original_path,
                    reason='Dublettenprüfung: Datei oder Pfad bereits als Beleg vorhanden ({})'.format(duplicate.id),
                ))
                continue
            seen_hashes[file_sha256] = original_path

            stored_filename = stored_receipt_filename(original_path, original_filename, ext)
            target = (storage_dir or receipt_inbox_dir()) / stored_filename
            target.write_bytes(data)
            stored_paths.append(target)

            receipt = await create_receipt(
                v2_db,
                ReceiptCreateInput(
                    document_type=document_type,
                    file_path=str(target),
                    mime_type=content_type,
                    file_sha256=file_sha256,
                    source_external_id=source_external_id,
                    notes=_compose_upload_notes(source, original_path, source_external_id),
                ),
            )
            created.append(DocumentReceiptInboxUploadedItem(
                receipt_id=receipt.id,
                document_type=document_type,
                original_filename=original_filename,
                original_path=original_path,
                stored_filename=stored_filename,
                file_path=str(target),
                file_sha256=file_sha256,
                content_type=content_type,  # type: ignore[arg-type]
                size_bytes=len(data),
            ))
            # F3: lokalen Import in den Dedup-Index aufnehmen, damit ein spaeterer Gmail-Import
            # denselben Beleg nicht erneut nach Drive hochlaedt (vorher schrieben nur backfill +
            # gmail_import hinein -> der Drive-Scan-Pfad war die Luecke). SHA fix; semantic_key
            # best-effort aus dem (oft nicht kanonischen) Inbox-Dateinamen -> meist None, dann nur
            # SHA-Dedup. commit=False: Teil der EINEN Receipt+Datei+Dedup-Transaktion (Rollback-sicher).
            sem_nr, sem_betrag = beleg_dedup_key.parse_canonical_filename(original_filename)
            await dedup_index_repo.record(
                v2_db,
                source_sha256=file_sha256,
                semantic_key=beleg_dedup_key.semantic_key(sem_nr, sem_betrag),
                dedup_source='local_receipt_import',
                source_ref=receipt.id,
                beleg_nr=sem_nr,
                betrag=sem_betrag,
                ziel_dateiname=stored_filename,
                commit=False,
            )
        await record_document_upload_event(
            v2_db,
            DocumentUploadEventInput(
                kind='receipt_inbox_upload',
                source=source,
                filename=event_filename,
                document_type=document_type,
                scan_path=scan_path,
                item_count=total_count if total_count is not None else len(candidates),
                created_count=len(created),
                duplicate_count=duplicate_count,
                rejected_count=len(rejected),
            ),
        )
        await v2_db.commit()
    except Exception:
        for path in stored_paths:
            if path.exists():
                path.unlink()
        await v2_db.rollback()
        raise

    note_source = 'Drive-Inbox-Scan' if source == 'google_drive_import' else 'Bulk-Inbox'
    note = (
        '{} abgeschlossen. {} Belege als pending gespeichert, {} verworfen, {} Dubletten erkannt.'
        .format(note_source, len(created), len(rejected), duplicate_count)
    )
    return DocumentReceiptInboxUploadResponse(
        created=created,
        rejected=rejected,
        created_count=len(created),
        rejected_count=len(rejected),
        duplicate_count=duplicate_count,
        total_count=total_count if total_count is not None else len(candidates),
        note=note,
    )


def _receipt_package_scope_label(
    scope: Literal['selected', 'filtered', 'year'],
    scope_context: Literal['default', 'import_focus'],
    booking_count: int,
    year: int,
) -> str:
    if scope == 'selected':
        return f'{booking_count} ausgewählte Kontobewegungen'
    if scope == 'filtered':
        if scope_context == 'import_focus':
            return f'{booking_count} neu importierte Kontobewegungen'
        return f'{booking_count} gefilterte Kontobewegungen'
    return f'{booking_count} Kontobewegungen im Jahr {year}'


def _datev_assignment_run_summary_response(run) -> DocumentDatevAssignmentRunSummary:
    return DocumentDatevAssignmentRunSummary(**run.__dict__)


def _datev_assignment_detail_response(detail, note: str) -> DocumentDatevAssignmentImportRunResponse:
    return DocumentDatevAssignmentImportRunResponse(
        run=_datev_assignment_run_summary_response(detail.run),
        source_files=[DocumentDatevAssignmentSourceFile(**source_file.__dict__) for source_file in detail.source_files],
        note=note,
    )


def _datev_assignment_summary_from_items(
    items: list[object],
    *,
    total_bank_rows: int,
    invalid_bank_row_count: int,
    invalid_receipt_row_count: int,
) -> DocumentDatevAssignmentMatchSummaryResponse:
    statuses = [str(getattr(item, 'status', '')) for item in items]
    return DocumentDatevAssignmentMatchSummaryResponse(
        total_bank_rows=total_bank_rows,
        work_item_count=len(items),
        matched_count=sum(1 for status in statuses if status in {'zuordnen', 'beleg_da'}),
        review_count=sum(1 for status in statuses if status == 'pruefen'),
        missing_count=sum(1 for status in statuses if status == 'fehlt'),
        no_receipt_needed_count=sum(1 for status in statuses if status in {'privat', 'einnahme', 'intern'}),
        invalid_bank_row_count=invalid_bank_row_count,
        invalid_receipt_row_count=invalid_receipt_row_count,
    )


def _datev_assignment_persisted_work_item_response(item) -> DocumentDatevAssignmentPersistedWorkItem:
    return DocumentDatevAssignmentPersistedWorkItem(
        id=item.id,
        run_id=item.run_id,
        bank_row_key=item.bank_row_key,
        bank_row_no=item.bank_row_no,
        booking_date=item.booking_date,
        bank_amount=item.bank_amount,
        counterparty=item.counterparty,
        purpose=item.purpose,
        status=item.status,
        stored_status=item.stored_status,
        confidence=item.confidence,
        provider_name=item.provider_name,
        datev_search_term=item.datev_search_term,
        receipt_row_key=item.receipt_row_key,
        receipt_row_no=item.receipt_row_no,
        receipt_amount=item.receipt_amount,
        amount_delta=item.amount_delta,
        reasons=[],
        note=item.note,
        candidates=[],
        feedback_status=item.feedback_status,
        corrected_invoice_number=item.corrected_invoice_number,
        feedback_note=item.feedback_note,
        feedback_updated_at=item.feedback_updated_at,
    )


def _datev_assignment_worklist_response(detail, note: str) -> DocumentDatevAssignmentWorklistRunResponse:
    items = [_datev_assignment_persisted_work_item_response(item) for item in detail.work_items]
    return DocumentDatevAssignmentWorklistRunResponse(
        run=_datev_assignment_run_summary_response(detail.run),
        source_files=[DocumentDatevAssignmentSourceFile(**source_file.__dict__) for source_file in detail.source_files],
        summary=_datev_assignment_summary_from_items(
            detail.work_items,
            total_bank_rows=detail.run.bank_row_count,
            invalid_bank_row_count=detail.invalid_bank_row_count,
            invalid_receipt_row_count=detail.invalid_receipt_row_count,
        ),
        items=items,
        note=note,
    )


def _current_datev_assignment_worklist_response() -> DocumentDatevAssignmentWorklistRunResponse:
    daten_path = _DATEV_ARBEITSLISTE_DIR / 'daten.js'
    status_path = _DATEV_ARBEITSLISTE_DIR / '_status.json'
    if not daten_path.exists():
        raise HTTPException(status_code=404, detail='Aktuelle DATEV-Arbeitsliste wurde lokal nicht gefunden.')

    raw = daten_path.read_text(encoding='utf-8')
    start = raw.find('[')
    end = raw.rfind('];')
    if start < 0 or end < start:
        raise HTTPException(status_code=422, detail='DATEV-Arbeitsliste konnte nicht aus daten.js gelesen werden.')

    try:
        clusters = json.loads(raw[start:end + 1])
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=422, detail='DATEV-Arbeitsliste enthaelt kein gueltiges Datenformat.') from exc
    if not isinstance(clusters, list):
        raise HTTPException(status_code=422, detail='DATEV-Arbeitsliste muss eine Cluster-Liste enthalten.')

    status_info: dict[str, object] = {}
    if status_path.exists():
        try:
            parsed_status = json.loads(status_path.read_text(encoding='utf-8'))
            parsed_status_info = parsed_status.get('info', {}) if isinstance(parsed_status, dict) else {}
            status_info = parsed_status_info if isinstance(parsed_status_info, dict) else {}
        except json.JSONDecodeError:
            status_info = {}

    mtime = _datetime.fromtimestamp(daten_path.stat().st_mtime, tz=_timezone.utc).isoformat()
    run_id = 'datev-current-{}'.format(hashlib.sha256(raw.encode('utf-8')).hexdigest()[:12])
    items: list[DocumentDatevAssignmentPersistedWorkItem] = []
    valid_stored_statuses = {'zuordnen', 'pruefen', 'fehlt', 'bestaetigt', 'erledigt', 'privat', 'einnahme', 'intern'}
    dates: list[str] = []

    def optional_number(value: object, field: str, cluster_index: int, entry_index: int) -> Optional[float]:
        if value is None or value == '':
            return None
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise HTTPException(status_code=422, detail='DATEV-Arbeitsliste enthaelt einen ungueltigen Zahlenwert fuer {} bei Cluster {}, Position {}.'.format(field, cluster_index, entry_index))
        return float(value)

    for cluster_index, cluster in enumerate(clusters, start=1):
        if not isinstance(cluster, dict):
            raise HTTPException(status_code=422, detail='DATEV-Arbeitsliste enthaelt einen ungueltigen Cluster bei Position {}.'.format(cluster_index))
        cluster_items = cluster.get('items', [])
        if not isinstance(cluster_items, list):
            raise HTTPException(status_code=422, detail='DATEV-Arbeitsliste enthaelt keine gueltige Item-Liste bei Cluster {}.'.format(cluster_index))
        for entry_index, entry in enumerate(cluster_items, start=1):
            if not isinstance(entry, dict):
                raise HTTPException(status_code=422, detail='DATEV-Arbeitsliste enthaelt einen ungueltigen Eintrag bei Cluster {}, Position {}.'.format(cluster_index, entry_index))
            row_no = len(items) + 1
            status = str(entry.get('status') or 'pruefen')
            if status not in {'zuordnen', 'beleg_da', 'pruefen', 'fehlt', 'bestaetigt', 'erledigt', 'gebucht', 'privat', 'einnahme', 'intern'}:
                status = 'pruefen'
            booking_date = entry.get('datum') or None
            if isinstance(booking_date, str) and booking_date:
                dates.append(booking_date)
            search_terms = []
            search_items = entry.get('suchliste') or []
            if not isinstance(search_items, list):
                search_items = []
            for search_item in search_items:
                if not isinstance(search_item, dict):
                    continue
                nr = str(search_item.get('nr') or '').strip()
                if nr:
                    search_terms.append(nr)
            single_search = str(entry.get('suche') or '').strip()
            datev_search_term = ', '.join(search_terms) if search_terms else single_search
            receipt_amount = optional_number(entry.get('netto'), 'netto', cluster_index, entry_index)
            bank_amount = optional_number(entry.get('brutto'), 'brutto', cluster_index, entry_index)
            fee_amount = optional_number(entry.get('entgelt'), 'entgelt', cluster_index, entry_index)
            original_usd_amount = optional_number(entry.get('usd'), 'usd', cluster_index, entry_index)
            amount_delta = None
            if bank_amount is not None and receipt_amount is not None:
                amount_delta = round(float(bank_amount) - float(receipt_amount), 2)
            provider = str(entry.get('produkt') or entry.get('beleg_gp') or entry.get('vendor') or cluster.get('vendor') or '').strip()
            counterparty = str(entry.get('vendor') or cluster.get('vendor') or '').strip()
            note_parts = []
            if fee_amount:
                note_parts.append('Split mit Bankentgelt {:.2f} EUR'.format(fee_amount))
            if original_usd_amount is not None:
                note_parts.append('Originalbetrag {:.2f} USD'.format(original_usd_amount))
            if entry.get('korrigiert'):
                note_parts.append('Aus Rueckmeldung korrigiert')
            if entry.get('korr_note'):
                note_parts.append(str(entry.get('korr_note')))
            if not note_parts:
                note_parts.append('Aus aktueller lokaler DATEV-Arbeitsliste importiert.')

            items.append(DocumentDatevAssignmentPersistedWorkItem(
                id='current-{}'.format(str(entry.get('id') or row_no)),
                run_id=run_id,
                bank_row_key=str(entry.get('id') or row_no),
                bank_row_no=row_no,
                booking_date=booking_date,
                bank_amount=bank_amount,
                counterparty=counterparty,
                purpose=str(entry.get('kategorie') or entry.get('produkt') or ''),
                status=status,  # type: ignore[arg-type]
                stored_status=status if status in valid_stored_statuses else 'pruefen',  # type: ignore[arg-type]
                confidence=100 if status in {'zuordnen', 'erledigt', 'gebucht', 'bestaetigt'} else 70 if status == 'beleg_da' else 40,
                provider_name=provider or counterparty,
                datev_search_term=datev_search_term,
                receipt_row_key=str(entry.get('beleg_nr') or '') or None,
                receipt_row_no=None,
                receipt_amount=receipt_amount,
                amount_delta=amount_delta,
                reasons=['Lokale DATEV-Arbeitsliste', 'Cluster: {}'.format(cluster.get('vendor') or counterparty)],
                note=' · '.join(note_parts),
                candidates=[],
                feedback_status='belegnummer_stimmt' if entry.get('korrigiert') else None,
                corrected_invoice_number=str(entry.get('beleg_nr') or '') or None,
                feedback_note=str(entry.get('korr_note') or '') or None,
                feedback_updated_at=None,
            ))

    statuses = [item.status for item in items]
    period_start = min(dates) if dates else status_info.get('kb_von')
    period_end = max(dates) if dates else status_info.get('kb_bis')
    summary = DocumentDatevAssignmentMatchSummaryResponse(
        total_bank_rows=int(status_info.get('kb_zeilen') or len(items)),
        work_item_count=len(items),
        matched_count=sum(1 for status in statuses if status in {'zuordnen', 'beleg_da', 'bestaetigt'}),
        review_count=sum(1 for status in statuses if status == 'pruefen'),
        missing_count=sum(1 for status in statuses if status == 'fehlt'),
        no_receipt_needed_count=sum(1 for status in statuses if status in {'privat', 'einnahme', 'intern'}),
        invalid_bank_row_count=0,
        invalid_receipt_row_count=0,
    )
    source_files = [
        DocumentDatevAssignmentSourceFile(
            id='current-bank',
            run_id=run_id,
            role='bank',
            filename='DATEV-Arbeitsliste/daten.js',
            file_sha256=hashlib.sha256(raw.encode('utf-8')).hexdigest(),
            size_bytes=daten_path.stat().st_size,
            row_count=int(status_info.get('kb_zeilen') or len(items)),
            status='parsed',
            error_message=None,
            created_at=mtime,
        ),
        DocumentDatevAssignmentSourceFile(
            id='current-receipts',
            run_id=run_id,
            role='receipts',
            filename='DATEV-Arbeitsliste/_status.json',
            file_sha256=None,
            size_bytes=status_path.stat().st_size if status_path.exists() else None,
            row_count=int(status_info.get('belege_zeilen') or 0),
            status='parsed',
            error_message=None,
            created_at=mtime,
        ),
    ]
    return DocumentDatevAssignmentWorklistRunResponse(
        run=DocumentDatevAssignmentRunSummary(
            id=run_id,
            title='Aktuelle DATEV-Arbeitsliste',
            status='ready',
            period_start=str(period_start) if period_start else None,
            period_end=str(period_end) if period_end else None,
            note='Aus lokaler DATEV-Arbeitsliste importiert.',
            source_file_count=2,
            bank_row_count=int(status_info.get('kb_zeilen') or len(items)),
            receipt_row_count=int(status_info.get('belege_zeilen') or 0),
            work_item_count=len(items),
            feedback_count=sum(1 for item in items if item.feedback_status is not None),
            created_at=mtime,
            updated_at=mtime,
        ),
        source_files=source_files,
        summary=summary,
        items=items,
        note='Aktuelle lokale DATEV-Arbeitsliste geladen. Es wurden keine Buchungen, Belege, Steuer-Kennziffern oder DATEV-Uploads erzeugt.',
    )


@router.post(
    '/documents/datev-assignment/import-runs',
    response_model=DocumentDatevAssignmentImportRunResponse,
    status_code=201,
)
async def create_document_datev_assignment_import_run(
    body: DocumentDatevAssignmentImportRunCreate,
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> DocumentDatevAssignmentImportRunResponse:
    try:
        detail = await create_datev_assignment_run(
            v2_db,
            DatevAssignmentRunInput(
                title=body.title,
                period_start=body.period_start,
                period_end=body.period_end,
                note=body.note,
                source_files=tuple(
                    DatevAssignmentSourceFileInput(
                        role=file.role,
                        filename=file.filename,
                        file_sha256=file.file_sha256,
                        size_bytes=file.size_bytes,
                        row_count=file.row_count,
                        status=file.status,
                        error_message=file.error_message,
                    )
                    for file in body.source_files
                ),
            ),
        )
    except ValueError as exc:
        await v2_db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    return _datev_assignment_detail_response(
        detail,
        'DATEV-Zuordnungs-Importlauf angelegt. Es wurden keine Buchungen, Belege oder Steuer-Kennziffern erzeugt.',
    )


@router.get(
    '/documents/datev-assignment/import-runs',
    response_model=DocumentDatevAssignmentImportRunListResponse,
)
async def list_document_datev_assignment_import_runs(
    limit: int = Query(default=25, ge=1, le=100),
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> DocumentDatevAssignmentImportRunListResponse:
    runs = await list_datev_assignment_runs(v2_db, limit=limit)
    return DocumentDatevAssignmentImportRunListResponse(
        runs=[_datev_assignment_run_summary_response(run) for run in runs],
    )


@router.get(
    '/documents/datev-assignment/import-runs/{run_id}',
    response_model=DocumentDatevAssignmentImportRunResponse,
)
async def get_document_datev_assignment_import_run(
    run_id: str,
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> DocumentDatevAssignmentImportRunResponse:
    detail = await fetch_datev_assignment_run(v2_db, run_id)
    if detail is None:
        raise HTTPException(status_code=404, detail='DATEV-Zuordnungs-Importlauf nicht gefunden.')
    return _datev_assignment_detail_response(
        detail,
        'DATEV-Zuordnungs-Importlauf gelesen. Arbeitsliste, keine Buchung.',
    )


@router.get(
    '/documents/datev-assignment/current-worklist',
    response_model=DocumentDatevAssignmentWorklistRunResponse,
)
async def get_current_document_datev_assignment_worklist() -> DocumentDatevAssignmentWorklistRunResponse:
    return await run_in_threadpool(_current_datev_assignment_worklist_response)


@router.post(
    '/documents/datev-assignment/parse-preview',
    response_model=DocumentDatevAssignmentParsePreviewResponse,
)
async def preview_document_datev_assignment_csv(
    file: UploadFile = File(...),
) -> DocumentDatevAssignmentParsePreviewResponse:
    filename = file.filename or ''
    if not filename.lower().endswith('.csv'):
        raise HTTPException(status_code=422, detail='Bitte eine DATEV-CSV-Datei hochladen.')
    try:
        parsed = parse_datev_assignment_csv_bytes(await file.read(), filename=filename)
    except DatevAssignmentCsvValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    return DocumentDatevAssignmentParsePreviewResponse(
        role=parsed.kind,
        filename=filename,
        file_sha256=parsed.file_sha256,
        row_count=parsed.row_count,
        valid_count=parsed.valid_count,
        error_count=parsed.error_count,
        header=parsed.header,
        bank_rows=[
            DocumentDatevAssignmentBankPreviewRow(
                row_no=row.row_no,
                booking_date=row.booking_date,
                amount=row.amount,
                currency=row.currency,
                counterparty=row.counterparty,
                purpose=row.purpose,
                datev_document_count=row.datev_document_count,
                datev_checked=row.datev_checked,
                row_key=row.row_key,
                error_message=row.error_message,
            )
            for row in parsed.bank_rows[:50]
        ],
        receipt_rows=[
            DocumentDatevAssignmentReceiptPreviewRow(
                row_no=row.row_no,
                document_date=row.document_date,
                gross_amount=row.gross_amount,
                currency=row.currency,
                document_type=row.document_type,
                vendor_name=row.vendor_name,
                invoice_number=row.invoice_number,
                datev_document_id=row.datev_document_id,
                row_key=row.row_key,
                error_message=row.error_message,
            )
            for row in parsed.receipt_rows[:50]
        ],
        note='DATEV-CSV gelesen. Preview erzeugt keine Buchungen, Belege, Steuer-Kennziffern oder DATEV-Uploads.',
    )


@router.post(
    '/documents/datev-assignment/match-preview',
    response_model=DocumentDatevAssignmentMatchPreviewResponse,
)
async def preview_document_datev_assignment_matches(
    bank_file: UploadFile = File(...),
    receipts_file: UploadFile = File(...),
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> DocumentDatevAssignmentMatchPreviewResponse:
    bank_filename = bank_file.filename or ''
    receipts_filename = receipts_file.filename or ''
    if not bank_filename.lower().endswith('.csv') or not receipts_filename.lower().endswith('.csv'):
        raise HTTPException(status_code=422, detail='Bitte DATEV-CSV-Dateien fuer Kontobewegungen und Belege hochladen.')
    try:
        bank_csv = parse_datev_assignment_csv_bytes(await bank_file.read(), filename=bank_filename)
        receipt_csv = parse_datev_assignment_csv_bytes(await receipts_file.read(), filename=receipts_filename)
        profile = await fetch_company_profile(v2_db)
        preview = build_datev_assignment_match_preview_from_parsed(bank_csv, receipt_csv, profile=profile)
    except (DatevAssignmentCsvValidationError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    return DocumentDatevAssignmentMatchPreviewResponse(
        summary=DocumentDatevAssignmentMatchSummaryResponse(**preview.summary.__dict__),
        items=[
            DocumentDatevAssignmentWorkItemPreviewRow(
                bank_row_key=item.bank_row_key,
                bank_row_no=item.bank_row_no,
                booking_date=item.booking_date,
                bank_amount=item.bank_amount,
                counterparty=item.counterparty,
                purpose=item.purpose,
                status=item.status,
                confidence=item.confidence,
                provider_name=item.provider_name,
                datev_search_term=item.datev_search_term,
                receipt_row_key=item.receipt_row_key,
                receipt_row_no=item.receipt_row_no,
                receipt_amount=item.receipt_amount,
                amount_delta=item.amount_delta,
                reasons=item.reasons,
                note=item.note,
                candidates=[
                    DocumentDatevAssignmentMatchCandidateResponse(**candidate.__dict__)
                    for candidate in item.candidates
                ],
            )
            for item in preview.items[:100]
        ],
        note=preview.note,
    )


@router.post(
    '/documents/datev-assignment/worklist-runs',
    response_model=DocumentDatevAssignmentWorklistRunResponse,
    status_code=201,
)
async def create_document_datev_assignment_worklist_run(
    bank_file: UploadFile = File(...),
    receipts_file: UploadFile = File(...),
    title: Optional[str] = Form(default=None),
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> DocumentDatevAssignmentWorklistRunResponse:
    bank_filename = bank_file.filename or ''
    receipts_filename = receipts_file.filename or ''
    if not bank_filename.lower().endswith('.csv') or not receipts_filename.lower().endswith('.csv'):
        raise HTTPException(status_code=422, detail='Bitte DATEV-CSV-Dateien fuer Kontobewegungen und Belege hochladen.')
    try:
        bank_csv = parse_datev_assignment_csv_bytes(await bank_file.read(), filename=bank_filename)
        receipt_csv = parse_datev_assignment_csv_bytes(await receipts_file.read(), filename=receipts_filename)
        profile = await fetch_company_profile(v2_db)
        preview = build_datev_assignment_match_preview_from_parsed(bank_csv, receipt_csv, profile=profile)
        period_start, period_end = _period_from_datev_assignment_bank_rows(bank_csv.bank_rows)
        detail = await create_datev_assignment_worklist_run(
            v2_db,
            DatevAssignmentRunInput(
                title=title,
                period_start=period_start,
                period_end=period_end,
                note='Persistierte Arbeitsliste fuer manuelle DATEV-Belegzuordnung.',
                source_files=(
                    DatevAssignmentSourceFileInput(role='bank', filename=bank_filename),
                    DatevAssignmentSourceFileInput(role='receipts', filename=receipts_filename),
                ),
            ),
            bank_csv=bank_csv,
            receipt_csv=receipt_csv,
            match_preview=preview,
        )
    except (DatevAssignmentCsvValidationError, ValueError) as exc:
        await v2_db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    return _datev_assignment_worklist_response(
        detail,
        'DATEV-Zuordnungs-Arbeitsliste gespeichert. Es wurden keine Buchungen, Belege, Steuer-Kennziffern oder DATEV-Uploads erzeugt.',
    )


@router.get(
    '/documents/datev-assignment/worklist-runs/{run_id}',
    response_model=DocumentDatevAssignmentWorklistRunResponse,
)
async def get_document_datev_assignment_worklist_run(
    run_id: str,
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> DocumentDatevAssignmentWorklistRunResponse:
    detail = await fetch_datev_assignment_worklist_run(v2_db, run_id)
    if detail is None:
        raise HTTPException(status_code=404, detail='DATEV-Zuordnungs-Arbeitsliste nicht gefunden.')
    return _datev_assignment_worklist_response(
        detail,
        'DATEV-Zuordnungs-Arbeitsliste gelesen. Arbeitsliste, keine Buchung.',
    )


@router.patch(
    '/documents/datev-assignment/work-items/{work_item_id}/feedback',
    response_model=DocumentDatevAssignmentPersistedWorkItem,
)
async def update_document_datev_assignment_feedback(
    work_item_id: str,
    body: DocumentDatevAssignmentFeedbackUpdate,
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> DocumentDatevAssignmentPersistedWorkItem:
    try:
        item = await upsert_datev_assignment_feedback(
            v2_db,
            work_item_id=work_item_id,
            feedback_status=body.feedback_status,
            corrected_invoice_number=body.corrected_invoice_number,
            note=body.note,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        await v2_db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _datev_assignment_persisted_work_item_response(item)


@router.get('/documents/upload-status', response_model=DocumentUploadStatusResponse)
async def get_document_upload_status(
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> DocumentUploadStatusResponse:
    latest = {item.source: item for item in await fetch_latest_document_upload_status(v2_db)}
    sources: list[DocumentUploadStatusItem] = []
    for source in ('fyrst_csv', 'receipt_inbox', 'google_drive_import'):
        item = latest.get(source)
        if item is None:
            sources.append(DocumentUploadStatusItem(source=source))  # type: ignore[arg-type]
            continue
        sources.append(DocumentUploadStatusItem(
            source=item.source,  # type: ignore[arg-type]
            kind=item.kind,  # type: ignore[arg-type]
            last_upload_at=item.last_upload_at,
            last_filename=item.last_filename,
            file_sha256=item.file_sha256,
            document_type=item.document_type,  # type: ignore[arg-type]
            period_start=item.period_start,
            period_end=item.period_end,
            scan_path=item.scan_path,
            item_count=item.item_count,
            created_count=item.created_count,
            duplicate_count=item.duplicate_count,
            rejected_count=item.rejected_count,
        ))
    return DocumentUploadStatusResponse(sources=sources)


@router.get('/documents/source-sync-status', response_model=DocumentSourceSyncStatusResponse)
async def get_document_source_sync_status(
    year: Optional[int] = Query(default=None, ge=2000, le=2100),
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> DocumentSourceSyncStatusResponse:
    latest = {item.source: item for item in await fetch_latest_document_source_sync_status(v2_db, year=year)}
    sources: list[DocumentSourceSyncStatusItem] = []
    for source in ('fyrst_csv', 'receipt_inbox', 'google_drive', 'paypal', 'stripe', 'woocommerce', 'gmail', 'hubspot'):
        item = latest.get(source)
        if item is None:
            sources.append(DocumentSourceSyncStatusItem(source=source))  # type: ignore[arg-type]
            continue
        sources.append(DocumentSourceSyncStatusItem(
            source=item.source,  # type: ignore[arg-type]
            action=item.action,
            status=item.status,  # type: ignore[arg-type]
            last_synced_at=item.last_synced_at,
            period_start=item.period_start,
            period_end=item.period_end,
            item_count=item.item_count,
            imported_count=item.imported_count,
            updated_count=item.updated_count,
            duplicate_count=item.duplicate_count,
            fee_count=item.fee_count,
            error_count=item.error_count,
            message=item.message,
        ))
    return DocumentSourceSyncStatusResponse(sources=sources)


@router.get('/documents/woocommerce/klaerungsbestand',
            response_model=WooCommerceKlaerungsbestandResponse)
async def get_woocommerce_klaerungsbestand(
    year: Optional[int] = Query(default=None, ge=2000, le=2100),
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> WooCommerceKlaerungsbestandResponse:
    """Zählt, wie viele WooCommerce-Belege JETZT eine Klärung brauchen.

    Ohne `year` über alle Jahre. Der Sync läuft je Jahr, der Bestand ist aber auch
    jahresübergreifend eine sinnvolle Frage - ein Beleg aus 2024 bleibt offen, auch wenn
    gerade 2026 synchronisiert wird.
    """
    bestand = await fetch_woocommerce_klaerungsbestand(v2_db, year=year)
    return WooCommerceKlaerungsbestandResponse(
        year=year,
        gesamt=bestand.gesamt,
        herkunft_offen=bestand.herkunft_offen,
        herkunft_fibu_gesperrt=bestand.herkunft_fibu_gesperrt,
        herkunft_unbestimmt=bestand.herkunft_unbestimmt,
        zu_pruefen=bestand.zu_pruefen,
        steuerdrift=bestand.steuerdrift,
        steuerdrift_unbestimmt=bestand.steuerdrift_unbestimmt,
    )


@router.post('/documents/deduplicate', response_model=DocumentDedupCleanupResponse)
async def deduplicate_documents(
    body: DocumentDedupCleanupRequest,
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> DocumentDedupCleanupResponse:
    try:
        result = await cleanup_document_duplicates(v2_db, apply=body.apply)
    except ValueError as exc:
        await v2_db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    changed_count = (
        result.receipts_merged
        + result.receipt_hashes_backfilled
        + result.upload_events_removed
        + result.source_sync_events_removed
    )
    if not body.apply:
        note = (
            'Dubletten-Dry-Run abgeschlossen: {} sichere Receipt-Gruppen, {} unsichere Gruppen, '
            '{} bekannte Receipts. Es wurde nichts geschrieben.'
        ).format(result.duplicate_groups_found, result.unsafe_groups_found, result.receipts_seen)
    elif changed_count == 0:
        note = 'Dublettenbereinigung abgeschlossen: keine sicheren Dubletten zu bereinigen.'
    else:
        note = (
            'Dublettenbereinigung abgeschlossen: {} Receipts zusammengefuehrt, {} Legacy-Hashes nachgetragen, '
            '{} Upload-Events und {} Quellen-Sync-Events bereinigt.'
        ).format(
            result.receipts_merged,
            result.receipt_hashes_backfilled,
            result.upload_events_removed,
            result.source_sync_events_removed,
        )

    return DocumentDedupCleanupResponse(
        applied=result.applied,
        receipts_seen=result.receipts_seen,
        duplicate_groups_found=result.duplicate_groups_found,
        unsafe_groups_found=result.unsafe_groups_found,
        receipt_duplicate_groups=[
            DocumentReceiptDuplicateGroupItem(
                key=group.key,
                canonical_id=group.canonical_id,
                duplicate_ids=group.duplicate_ids,
                reason=group.reason,
            )
            for group in result.receipt_duplicate_groups
        ],
        unsafe_receipt_groups=[
            DocumentUnsafeDuplicateGroupItem(
                key=group.key,
                receipt_ids=group.receipt_ids,
                reason=group.reason,
            )
            for group in result.unsafe_receipt_groups
        ],
        receipts_merged=result.receipts_merged,
        receipt_hashes_backfilled=result.receipt_hashes_backfilled,
        upload_events_removed=result.upload_events_removed,
        source_sync_events_removed=result.source_sync_events_removed,
        note=note,
    )


async def _record_sync_error(
    db: aiosqlite.Connection,
    *,
    source: str,
    action: str,
    message: str,
    period_start: Optional[str] = None,
    period_end: Optional[str] = None,
) -> DocumentSourceSyncResponse:
    await record_document_source_sync_event(
        db,
        DocumentSourceSyncEventInput(
            source=source,
            action=action,
            status='error',
            period_start=period_start,
            period_end=period_end,
            error_count=1,
            message=message,
        ),
    )
    return DocumentSourceSyncResponse(
        source=source,  # type: ignore[arg-type]
        status='error',
        period_start=period_start,
        period_end=period_end,
        item_count=0,
        imported_count=0,
        updated_count=0,
        duplicate_count=0,
        fee_count=0,
        error_count=1,
        message=message,
    )


@router.post('/documents/sources/{source}/sync', response_model=DocumentSourceSyncResponse)
async def sync_document_source(
    source: Literal['paypal', 'stripe', 'woocommerce'],
    year: int = Query(..., ge=2000, le=2100),
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> DocumentSourceSyncResponse:
    creds = await get_credentials(v2_db, source)
    if not creds:
        return await _record_sync_error(
            v2_db,
            source=source,
            action='sync',
            message='Keine Zugangsdaten für {} hinterlegt.'.format(source),
            period_start=f'{year}-01-01',
            period_end=f'{year}-12-31',
        )

    try:
        if source == 'stripe':
            fetched = await fetch_stripe_balance_transactions(creds, year)
            upsert = await upsert_payment_source_items(v2_db, 'stripe', fetched.items)
            status: Literal['success', 'partial', 'error', 'noop'] = 'success' if upsert.seen else 'noop'
            message = '{} Stripe-Zahlungsereignisse gelesen, {} neu, {} aktualisiert, {} Fee-Zeilen.'.format(
                upsert.seen, upsert.inserted, upsert.updated, upsert.fee_count
            )
            await record_document_source_sync_event(
                v2_db,
                DocumentSourceSyncEventInput(
                    source='stripe',
                    action='sync',
                    status=status,
                    period_start=fetched.period_start,
                    period_end=fetched.period_end,
                    item_count=upsert.seen,
                    imported_count=upsert.inserted,
                    updated_count=upsert.updated,
                    duplicate_count=upsert.duplicate,
                    fee_count=upsert.fee_count,
                    message=message,
                ),
            )
            return DocumentSourceSyncResponse(
                source='stripe',
                status=status,
                period_start=fetched.period_start,
                period_end=fetched.period_end,
                item_count=upsert.seen,
                imported_count=upsert.inserted,
                updated_count=upsert.updated,
                duplicate_count=upsert.duplicate,
                fee_count=upsert.fee_count,
                error_count=0,
                message=message,
            )

        if source == 'paypal':
            fetched = await fetch_paypal_transactions(creds, year)
            upsert = await upsert_payment_source_items(v2_db, 'paypal', fetched.items)
            status = 'success' if upsert.seen else 'noop'
            message = '{} PayPal-Zahlungsereignisse gelesen, {} neu, {} aktualisiert, {} Fee-Zeilen.'.format(
                upsert.seen, upsert.inserted, upsert.updated, upsert.fee_count
            )
            await record_document_source_sync_event(
                v2_db,
                DocumentSourceSyncEventInput(
                    source='paypal',
                    action='sync',
                    status=status,
                    period_start=fetched.period_start,
                    period_end=fetched.period_end,
                    item_count=upsert.seen,
                    imported_count=upsert.inserted,
                    updated_count=upsert.updated,
                    duplicate_count=upsert.duplicate,
                    fee_count=upsert.fee_count,
                    message=message,
                ),
            )
            return DocumentSourceSyncResponse(
                source='paypal',
                status=status,
                period_start=fetched.period_start,
                period_end=fetched.period_end,
                item_count=upsert.seen,
                imported_count=upsert.inserted,
                updated_count=upsert.updated,
                duplicate_count=upsert.duplicate,
                fee_count=upsert.fee_count,
                error_count=0,
                message=message,
            )

        sync_signature = inspect.signature(sync_woocommerce_customers)
        if 'year' not in sync_signature.parameters:
            return await _record_sync_error(
                v2_db,
                source='woocommerce',
                action='sync',
                message='WooCommerce-Jahressync ist im aktuellen Service noch nicht verfügbar; globaler Shop-Sync wird in Belege nicht als Jahresstatus verbucht.',
                period_start=f'{year}-01-01',
                period_end=f'{year}-12-31',
            )

        summary = await sync_woocommerce_customers(v2_db, creds, year=year)
        context_total, context_paid = await count_woocommerce_order_context(v2_db, year)
        revenue_inserted = int(getattr(summary, 'revenue_inserted', 0) or 0)
        revenue_updated = int(getattr(summary, 'revenue_updated', 0) or 0)
        revenue_cancelled = int(getattr(summary, 'revenue_cancelled', 0) or 0)
        # Belege, die ohne Versandherkunft entstanden sind. Ein Lauf, der sie erzeugt, darf
        # nicht als glatter Erfolg gemeldet werden (Codex-Review 21.08.2026, P1). 'partial'
        # ist der bereits etablierte Status fuer "gelaufen, aber nicht sauber durch".
        # ⛔ Seit Migration 099 friert der Zustand NICHT mehr dauerhaft ein: der nächste
        # Sync revalidiert ihn (`REVALIDIERBAR`) und trägt die Herkunft nach, sobald die
        # Bestellung sie hergibt. Der früher hier stehende Satz "der Resync setzt sie nicht
        # nach" stammt aus der Zeit davor und war seit dem Provenienz-Slice falsch.
        revenue_ohne_herkunft = int(getattr(summary, 'revenue_ohne_herkunft', 0) or 0)
        # Bereits eingeordnete Belege, deren Betrag sich geaendert hat: die Einordnung
        # bleibt stehen (sie kann geprueft sein), gilt aber jetzt fuer eine andere Zahl.
        revenue_steuerdrift = int(getattr(summary, 'revenue_steuerdrift', 0) or 0)
        # Bestehende Belege, deren Attributregel der vorhandenen Steuerkennzeichnung
        # widerspricht. Getrennt gezaehlt, weil `revenue_ohne_herkunft` NEU angelegte
        # Belege meldet - ein Konflikt betrifft einen alten und taucht bei jedem Resync
        # erneut auf (Codex-Review 25.08.2026, Runde 5, P2).
        revenue_konflikte = int(getattr(summary, 'revenue_herkunft_konflikte', 0) or 0)
        # Aufteilungen und Prüffälle der Versandherkunft (P2-2, P2-5). Offen bleibt alles ausser
        # einer als Teilbelege angelegten Aufteilung; ohne sie meldete dieser Lauf Erfolg, obwohl
        # eine Bestellung auf ihre Herkunft wartet (Codex-Kettenreview 11.09.2026, P2).
        prüffälle = list(getattr(summary, 'herkunft_prueffaelle', None) or [])
        offene_prüffälle = [f for f in prüffälle if prüffall_offen(f)]
        status = ('partial' if (summary.errors or revenue_ohne_herkunft or revenue_steuerdrift
                                or revenue_konflikte or offene_prüffälle)
                  else ('success' if summary.orders_seen else 'noop'))
        message = (
            '{} WooCommerce-Bestellungen gelesen, {} bezahlte Bestellungen, '
            '{} Umsatzbelege neu, {} aktualisiert, {} storniert, '
            '{} Order-Kontexte im Jahr {} verfügbar.'
        ).format(
            summary.orders_seen,
            summary.paid_orders,
            revenue_inserted,
            revenue_updated,
            revenue_cancelled,
            context_paid,
            year,
        )
        if revenue_ohne_herkunft:
            # Die tatsaechlich aufgetretenen Gruende, nicht eine aufgezaehlte Vermutung.
            # ⛔ Der FiBu-Grund gehört NICHT unter die Nachtrag-Zusage: schreibfreigabe()
            # sperrt 2023 bis 2025 dauerhaft, ein weiterer Lauf erzeugt wieder
            # `fibu_protected`. Eine pauschale Zusage liesse den Nutzer auf eine Heilung
            # warten, die nicht kommen kann (Codex-Review 26.08.2026, P2). Die Aufteilung
            # steht EINMAL im Service, nicht je Route.
            uebrige, fibu_anzahl, uebrige_gruende = herkunft_gruende_aufteilen(
                revenue_ohne_herkunft, dict(getattr(summary, 'herkunft_gruende', None) or {}))
            gruende = ', '.join(f'{g}: {n}' for g, n in sorted(uebrige_gruende.items()))
            if uebrige:
                message += (
                    f' ⛔ {uebrige} davon ohne Versandherkunft angelegt'
                    f'{f" ({gruende})" if gruende else ""};'
                    ' der nächste Lauf bewertet sie neu, löst sie aber nur, wenn sich die'
                    ' Bestellung oder die Attributpflege im Shop geändert hat.'
                )
            if fibu_anzahl:
                message += (
                    f' ⛔ {fibu_anzahl} davon liegen in einem gegen die FiBu abgestimmten'
                    ' Jahr (2023 bis 2025); gesperrt ist dort nur eine automatische'
                    ' österreichische Zuordnung, eine deutsche trägt der nächste Lauf'
                    ' nach.'
                )
        if revenue_konflikte:
            message += (
                f' ⛔ {revenue_konflikte} bestehende Belege: die Attributregel widerspricht'
                ' der vorhandenen Steuerkennzeichnung; welche Seite stimmt, ist fachlich zu'
                ' klären.'
            )
        if revenue_steuerdrift:
            message += (
                f' ⛔ {revenue_steuerdrift} bereits eingeordnete Belege haben neue Beträge'
                ' bekommen; ihre steuerliche Einordnung bleibt stehen und gehört erneut'
                ' geprüft.'
            )
        for fall in prüffälle:
            message += (' ⛔ ' if prüffall_offen(fall) else ' ') + prüffall_meldung(fall)
        await record_document_source_sync_event(
            v2_db,
            DocumentSourceSyncEventInput(
                source='woocommerce',
                action='sync',
                status=status,
                period_start=f'{year}-01-01',
                period_end=f'{year}-12-31',
                item_count=summary.orders_seen,
                imported_count=revenue_inserted,
                updated_count=revenue_updated,
                duplicate_count=max(0, summary.orders_seen - summary.snapshots),
                error_count=len(summary.errors),
                message=message,
            ),
        )
        return DocumentSourceSyncResponse(
            source='woocommerce',
            status=status,
            period_start=f'{year}-01-01',
            period_end=f'{year}-12-31',
            item_count=summary.orders_seen,
            imported_count=revenue_inserted,
            updated_count=revenue_updated,
            duplicate_count=max(0, context_total - context_paid),
            fee_count=0,
            error_count=len(summary.errors),
            message=message,
            herkunft_prueffaelle=prüffälle,
        )
    except httpx.HTTPStatusError as exc:
        await v2_db.rollback()
        # Den echten HTTP-Status + die Fehlerursache aus dem Body durchreichen (z.B. invalid_client,
        # NOT_AUTHORIZED, ungueltiger Zeitraum) - aussagekraeftiger als ein nacktes 'HTTPStatusError'.
        body = (exc.response.text or '').strip().replace('\n', ' ')[:200]
        message = '{}-Sync fehlgeschlagen: HTTP {}{}'.format(
            source, exc.response.status_code, f' - {body}' if body else ''
        )
        return await _record_sync_error(
            v2_db,
            source=source,
            action='sync',
            message=message,
            period_start=f'{year}-01-01',
            period_end=f'{year}-12-31',
        )
    except Exception as exc:
        await v2_db.rollback()
        # Den Text der Ausnahme mitgeben, nicht nur ihren Klassennamen: der WooCommerce-Sync
        # bricht seit dem Attribut-Abruf mit praezise formulierten ValueErrors ab ("Attribut 13
        # liefert keine Terms", "nur 250 von 400 Zeilen geholt"). Nur 'ValueError' zu
        # protokollieren verwirft genau die Information, die zur Ursache fuehrt - derselbe
        # Grund wie im HTTPStatusError-Zweig darueber.
        grund = str(exc).strip().replace('\n', ' ')[:200]
        message = '{}-Sync fehlgeschlagen: {}{}'.format(
            source, exc.__class__.__name__, f' - {grund}' if grund else ''
        )
        return await _record_sync_error(
            v2_db,
            source=source,
            action='sync',
            message=message,
            period_start=f'{year}-01-01',
            period_end=f'{year}-12-31',
        )


@router.post('/documents/fyrst-csv/drafts', response_model=DocumentFyrstImportDraftResponse, status_code=201)
async def create_document_fyrst_csv_draft(
    year: Optional[int] = Query(default=None, ge=2000, le=2100),
    file: UploadFile = File(...),
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> DocumentFyrstImportDraftResponse:
    filename = file.filename or ''
    if not filename.lower().endswith('.csv'):
        raise HTTPException(status_code=422, detail='Bitte eine Kontoauszug-CSV-Datei hochladen.')

    try:
        data = await file.read()
        parsed = parse_fyrst_csv_bytes(data)
        result = await create_fyrst_import_draft(
            v2_db,
            filename=filename,
            target_year=year,
            parsed=parsed,
        )
        if result.draft.target_year is None:
            period_start, period_end = _period_from_fyrst_rows(parsed.rows)
        else:
            period_start, period_end = _period_from_year_months(result.draft.target_year, result.draft.covered_months)
        await record_document_upload_event(
            v2_db,
            DocumentUploadEventInput(
                kind='fyrst_csv_upload',
                source='fyrst_csv',
                filename=filename,
                file_sha256=result.draft.file_sha256,
                period_start=period_start,
                period_end=period_end,
                item_count=result.draft.row_count,
                created_count=0,
                duplicate_count=result.draft.duplicate_count,
                rejected_count=result.draft.error_count + result.draft.out_of_year_count,
            ),
        )
    except FyrstCsvValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    # Entwurf + Upload-Event zuerst sichern, damit der netzgebundene Drive-Upload nicht den DB-Lock haelt.
    await v2_db.commit()
    # Best-effort-Ablage der Roh-CSV (Drive bzw. lokal); blockiert den DB-Import nie.
    storage_ref = await archive_fyrst_csv(
        v2_db,
        draft_id=result.draft.id,
        file_sha256=result.draft.file_sha256,
        filename=filename,
        csv_bytes=data,
    )

    return DocumentFyrstImportDraftResponse(
        draft=DocumentFyrstImportDraftSummary(**result.draft.__dict__),
        preview_rows=[DocumentFyrstImportDraftRow(**row.__dict__) for row in result.preview_rows],
        storage=DocumentFyrstImportDraftStorage(**storage_ref.__dict__),
        note='Kontoauszug-Entwurf gespeichert. Es wurden keine echten Buchungen, Belege oder Steuer-Kennziffern geschrieben.',
    )


@router.post('/documents/fyrst-csv/drafts/{draft_id}/commit', response_model=DocumentFyrstImportDraftCommitResponse)
async def commit_document_fyrst_csv_draft(
    draft_id: str,
    body: DocumentFyrstImportDraftCommitRequest,
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> DocumentFyrstImportDraftCommitResponse:
    try:
        result = await commit_fyrst_import_draft(
            v2_db,
            draft_id=draft_id,
            confirmed=body.confirmed,
        )
    except ValueError as exc:
        await v2_db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    return DocumentFyrstImportDraftCommitResponse(
        draft_id=result.draft_id,
        status=result.status,
        inserted_count=result.inserted_count,
        already_committed_count=result.already_committed_count,
        skipped_duplicate_count=result.skipped_duplicate_count,
        skipped_not_importable_count=result.skipped_not_importable_count,
        bank_transaction_ids=result.bank_transaction_ids,
        note='Kontoauszug-Entwurf uebernommen. Es wurden nur offene bank_transaction-Rohbewegungen fuer die Belegzentrale geschrieben.',
    )


class DocumentFyrstSourceFile(BaseModel):
    ref: str
    name: str
    modified_time: Optional[str] = None
    size: Optional[int] = None


class DocumentFyrstSourceResponse(BaseModel):
    source_type: Optional[Literal['drive', 'local']] = None
    files: list[DocumentFyrstSourceFile]
    note: str


class DocumentFyrstSourceImportRequest(BaseModel):
    ref: str
    year: Optional[int] = None


@router.get('/documents/fyrst-csv/source', response_model=DocumentFyrstSourceResponse)
async def list_document_fyrst_source(
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> DocumentFyrstSourceResponse:
    """Listet die FYRST-CSV-Dateien in der konfigurierten Quelle (Drive-Ordner oder lokaler Ordner)."""
    try:
        listing = await list_fyrst_source(v2_db)
    except FyrstSourceError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return DocumentFyrstSourceResponse(
        source_type=listing.source_type,
        files=[DocumentFyrstSourceFile(**f.__dict__) for f in listing.files],
        note=listing.message,
    )


@router.post('/documents/fyrst-csv/source/draft', response_model=DocumentFyrstImportDraftResponse, status_code=201)
async def create_document_fyrst_source_draft(
    body: DocumentFyrstSourceImportRequest,
    year: Optional[int] = Query(default=None, ge=2000, le=2100),
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> DocumentFyrstImportDraftResponse:
    """Importiert eine CSV aus der Quelle (Drive/lokal) durch denselben Draft-Flow wie ein Upload.
    Es wird NICHT erneut abgelegt (die Datei ist bereits die Quelle)."""
    target_year = year if year is not None else body.year
    try:
        data, filename, source_type = await read_fyrst_source(v2_db, ref=body.ref)
        parsed = parse_fyrst_csv_bytes(data)
        result = await create_fyrst_import_draft(
            v2_db,
            filename=filename,
            target_year=target_year,
            parsed=parsed,
        )
        if result.draft.target_year is None:
            period_start, period_end = _period_from_fyrst_rows(parsed.rows)
        else:
            period_start, period_end = _period_from_year_months(result.draft.target_year, result.draft.covered_months)
        await record_document_upload_event(
            v2_db,
            DocumentUploadEventInput(
                kind='fyrst_csv_upload',
                source='fyrst_csv',
                filename=filename,
                file_sha256=result.draft.file_sha256,
                period_start=period_start,
                period_end=period_end,
                item_count=result.draft.row_count,
                created_count=0,
                duplicate_count=result.draft.duplicate_count,
                rejected_count=result.draft.error_count + result.draft.out_of_year_count,
            ),
        )
        # Herkunft am Entwurf vermerken. Status 'source' (NICHT 'reused'): ein aus der Quelle
        # gelesener Entwurf ist KEINE C1-Ablage - er darf nicht von der C1-Idempotenz
        # (find_archived_storage_by_sha256) als wiederverwendbare Ablage genommen werden.
        storage_ref = await set_draft_storage(
            v2_db,
            draft_id=result.draft.id,
            storage_target=source_type,
            storage_status='source',
            drive_file_id=body.ref if source_type == 'drive' else None,
            local_path=filename if source_type == 'local' else None,
            storage_message=f'Aus {"Google Drive" if source_type == "drive" else "lokalem Ordner"}-Quelle importiert: "{filename}".',
        )
    except FyrstSourceError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except FyrstCsvValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    return DocumentFyrstImportDraftResponse(
        draft=DocumentFyrstImportDraftSummary(**result.draft.__dict__),
        preview_rows=[DocumentFyrstImportDraftRow(**row.__dict__) for row in result.preview_rows],
        storage=DocumentFyrstImportDraftStorage(**storage_ref.__dict__),
        note='Kontoauszug-Entwurf aus der Quelle gelesen. Es wurden keine echten Buchungen, Belege oder Steuer-Kennziffern geschrieben.',
    )


@router.post('/documents/receipt-inbox', response_model=DocumentReceiptInboxUploadResponse, status_code=201)
async def upload_document_receipt_inbox(
    files: list[UploadFile] = File(...),
    relative_paths_json: Optional[str] = Form(default=None),
    document_type: Optional[ReceiptDocumentType] = Form(default=None),
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> DocumentReceiptInboxUploadResponse:
    if not files:
        raise HTTPException(status_code=422, detail='Bitte mindestens eine Belegdatei auswählen.')

    relative_paths: list[str]
    if relative_paths_json:
        try:
            parsed = json.loads(relative_paths_json)
        except json.JSONDecodeError as exc:
            raise HTTPException(status_code=422, detail='relative_paths_json ist kein gueltiges JSON.') from exc
        if not isinstance(parsed, list) or not all(isinstance(item, str) for item in parsed):
            raise HTTPException(status_code=422, detail='relative_paths_json muss ein String-Array sein.')
        relative_paths = parsed
        if len(relative_paths) != len(files):
            raise HTTPException(status_code=422, detail='Anzahl der relativen Pfade passt nicht zur Dateiliste.')
    else:
        relative_paths = [(file.filename or '').strip() or 'beleg' for file in files]

    candidates: list[DocumentReceiptImportCandidate] = []
    for index, file in enumerate(files):
        original_filename = (file.filename or '').strip() or 'beleg'
        original_path = relative_paths[index].strip() or original_filename
        candidates.append(DocumentReceiptImportCandidate(
            original_filename=original_filename,
            original_path=original_path,
            data=await file.read(),
            content_type_hint=file.content_type or '',
            source_external_id=_manual_receipt_source_external_id(original_path),
        ))

    try:
        receipt_upload_credentials = await get_credentials(v2_db, 'receipt_upload')
        storage_dir = _configured_receipt_upload_storage_path(receipt_upload_credentials)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    return await _import_receipt_candidates(
        v2_db,
        candidates,
        source='receipt_inbox',
        document_type=document_type,
        storage_dir=storage_dir,
        total_count=len(files),
    )


@router.post('/documents/google-drive-inbox/scan', response_model=DocumentReceiptInboxUploadResponse)
async def scan_document_google_drive_inbox(
    folder_path: Optional[str] = Query(default=None),
    document_type: Optional[ReceiptDocumentType] = Query(default=None),
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> DocumentReceiptInboxUploadResponse:
    try:
        credentials = await get_credentials(v2_db, 'google_drive')
        root = _resolve_drive_inbox_path(folder_path, _configured_drive_inbox_path(credentials))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    candidates, rejected, total_count = _scan_drive_inbox_candidates(root)
    result = await _import_receipt_candidates(
        v2_db,
        candidates,
        source='google_drive_import',
        document_type=document_type,
        initial_rejected=rejected,
        total_count=total_count,
        event_filename=root.name,
        scan_path=str(root),
    )
    drive_error_count = max(0, result.rejected_count - result.duplicate_count)
    drive_sync_status: Literal['success', 'partial', 'error', 'noop']
    if result.created_count > 0 and result.rejected_count == 0:
        drive_sync_status = 'success'
    elif result.created_count > 0:
        drive_sync_status = 'partial'
    elif drive_error_count > 0:
        drive_sync_status = 'error'
    else:
        drive_sync_status = 'noop'
    await record_document_source_sync_event(
        v2_db,
        DocumentSourceSyncEventInput(
            source='google_drive',
            action='scan_drive_inbox',
            status=drive_sync_status,
            item_count=result.total_count,
            imported_count=result.created_count,
            duplicate_count=result.duplicate_count,
            error_count=drive_error_count,
            message=result.note,
        ),
    )
    await v2_db.commit()
    return result


async def _drive_inbox_candidates_via_api(
    credentials: dict, *, folder_ref: str,
) -> tuple[list[DocumentReceiptImportCandidate], list[DocumentReceiptInboxRejectedItem], int]:
    """Liest die Belege-Inbox per Drive-API (drive.readonly) statt ueber einen lokalen Mount:
    listet die Dateien im Ordner, laedt jede herunter und baut Import-Kandidaten."""
    files = await google_drive_read.list_files_in_folder(credentials, folder_ref=folder_ref, recursive=True)
    candidates: list[DocumentReceiptImportCandidate] = []
    rejected: list[DocumentReceiptInboxRejectedItem] = []
    total = 0
    for f in files:
        total += 1
        original_path = 'Google Drive Inbox/{}'.format(f.relative_path or f.name)
        if f.size is not None and f.size > MAX_RECEIPT_UPLOAD_BYTES:
            rejected.append(DocumentReceiptInboxRejectedItem(
                original_filename=f.name, original_path=original_path, reason='Datei zu gross (max 20 MB)'))
            continue
        try:
            data = await google_drive_read.download_file_bytes(credentials, file_id=f.file_id)
        except google_drive_read.GoogleDriveReadError as exc:
            rejected.append(DocumentReceiptInboxRejectedItem(
                original_filename=f.name, original_path=original_path,
                reason='Download fehlgeschlagen: {}'.format(exc)[:200]))
            continue
        candidates.append(DocumentReceiptImportCandidate(
            original_filename=f.name, original_path=original_path,
            data=data, content_type_hint=f.mime_type, source_external_id=f.file_id))
    return candidates, rejected, total


@router.post('/documents/google-drive-inbox/scan-api', response_model=DocumentReceiptInboxUploadResponse)
async def scan_document_google_drive_inbox_api(
    document_type: Optional[ReceiptDocumentType] = Query(default=None),
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> DocumentReceiptInboxUploadResponse:
    """Scannt die Belege-Inbox per Drive-API (kein lokaler Mount noetig) und importiert die Belege
    ueber den bestehenden Dedup-Importpfad. Quelle = konfigurierter receipt_upload-Zielordner."""
    credentials = await get_credentials(v2_db, 'google_drive')
    if not credentials or not str(credentials.get('refresh_token') or '').strip():
        raise HTTPException(status_code=422, detail='Google Drive ist nicht verbunden. Bitte in den Integrationen verbinden.')
    receipt_cfg = await get_credentials(v2_db, 'receipt_upload') or {}
    folder_ref = str(receipt_cfg.get('upload_target_folder_url') or '').strip() or DEFAULT_RECEIPT_UPLOAD_TARGET_URL
    if not folder_ref:
        raise HTTPException(status_code=422, detail='Drive-Zielordner ist nicht konfiguriert.')
    try:
        candidates, rejected, total_count = await _drive_inbox_candidates_via_api(credentials, folder_ref=folder_ref)
    except google_drive_read.GoogleDriveReadError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    result = await _import_receipt_candidates(
        v2_db,
        candidates,
        source='google_drive_import',
        document_type=document_type,
        initial_rejected=rejected,
        total_count=total_count,
        event_filename='Belegeingang',
        scan_path=folder_ref,
    )
    drive_error_count = max(0, result.rejected_count - result.duplicate_count)
    drive_sync_status: Literal['success', 'partial', 'error', 'noop']
    if result.created_count > 0 and result.rejected_count == 0:
        drive_sync_status = 'success'
    elif result.created_count > 0:
        drive_sync_status = 'partial'
    elif drive_error_count > 0:
        drive_sync_status = 'error'
    else:
        drive_sync_status = 'noop'
    await record_document_source_sync_event(
        v2_db,
        DocumentSourceSyncEventInput(
            source='google_drive',
            action='scan_drive_inbox',
            status=drive_sync_status,
            item_count=result.total_count,
            imported_count=result.created_count,
            duplicate_count=result.duplicate_count,
            error_count=drive_error_count,
            message=result.note,
        ),
    )
    await v2_db.commit()
    return result


@router.post('/documents/receipt-package')
async def export_document_receipt_package(
    body: DocumentReceiptPackageRequest,
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> StreamingResponse:
    unique_ids = list(dict.fromkeys(body.booking_ids))
    if not unique_ids:
        raise HTTPException(status_code=422, detail='Bitte mindestens eine Kontobewegung für das Belegpaket auswählen.')

    bookings = await fetch_bookings_for_receipt_package(v2_db, unique_ids)
    if not bookings:
        raise HTTPException(status_code=404, detail='Für das Belegpaket wurden keine passenden Kontobewegungen gefunden.')
    if len(bookings) != len(unique_ids):
        raise HTTPException(
            status_code=422,
            detail='Der Exportumfang ist nicht mehr aktuell. Bitte Auswahl oder Filter in der Belegzentrale neu laden.',
        )
    if any(booking.year != body.year for booking in bookings):
        raise HTTPException(
            status_code=422,
            detail='Der Export enthält Kontobewegungen außerhalb des gewählten Jahres. Bitte die Belegliste neu filtern.',
        )

    package = build_document_receipt_package(
        bookings,
        year=body.year,
        scope=body.scope,
        scope_label=_receipt_package_scope_label(body.scope, body.scope_context, len(bookings), body.year),
    )
    filename = f'FYNESTRA_Belegpaket_{body.year}_{body.scope}.zip'
    headers = {
        'Content-Disposition': f'attachment; filename="{filename}"',
        'X-Fynestra-Exported-Receipts': str(package.exported_count),
        'X-Fynestra-Missing-Receipts': str(package.missing_count),
        'X-Fynestra-Unresolved-Receipts': str(package.unresolved_count),
        'X-Fynestra-Booking-Count': str(package.booking_count),
    }
    return StreamingResponse(
        io.BytesIO(package.zip_bytes),
        media_type='application/zip',
        headers=headers,
    )


# ---------------------------------------------------------------------------
# Gmail-Beleg-Scan (Option C, Slice 4) - read-only Trefferliste, KEIN Auto-Import.
# ---------------------------------------------------------------------------
class GmailScanRequest(BaseModel):
    mode: Literal['monat', 'quartal', 'jahr', 'zeitraum', 'retrospektiv']
    year: Optional[int] = None
    quarter: Optional[int] = None
    month: Optional[int] = None
    von: Optional[str] = None   # ISO, nur fuer mode='zeitraum'
    bis: Optional[str] = None


class GmailScanHit(BaseModel):
    gmail_message_id: str
    attachment_idx: int
    attachment_name: str
    betreff: str
    absender: str
    mail_datum: Optional[str] = None
    rechnungsdatum: Optional[str] = None
    betrag: Optional[float] = None
    beleg_typ: Optional[str] = None
    vorschlag_dateiname: Optional[str] = None
    status: str


class GmailScanResponse(BaseModel):
    hits: list[GmailScanHit]
    truncated: bool
    pdf_text_verfuegbar: bool   # pdfplumber installiert? sonst landen Hits in 'manuell'
    counts: dict


# --- Gmail-Beleg-Uebernahme (Import in die Belege-Inbox) ---
_BELEG_TYP_GUELTIG = {'EK', 'AR', 'EB', 'SO'}


class GmailImportItem(BaseModel):
    gmail_message_id: str
    attachment_idx: int = 0
    ziel_dateiname: str               # vom Scan vorgeschlagen, vor Uebernahme ggf. editiert
    beleg_typ: Optional[str] = None   # EK/AR/EB/SO; sonst -> None (kein Raten)
    rechnungsdatum: Optional[str] = None  # ISO; bestimmt serverseitig das period_label


class GmailImportRequest(BaseModel):
    items: list[GmailImportItem]


class GmailImportResultItem(BaseModel):
    gmail_message_id: str
    attachment_idx: int
    # 'importiert' | 'dublette' | 'duplicate_candidate' | 'nicht_referenzierbar' | 'fehler'
    status: str
    ziel_dateiname: Optional[str] = None
    file_url: Optional[str] = None
    detail: Optional[str] = None


class GmailImportResponse(BaseModel):
    results: list[GmailImportResultItem]
    counts: dict


# Wie weit nach Periodenende noch nach verspaetet zugestellten Belegen gesucht wird (Mail-Datum
# ist nur Vorfilter). Bewusst weit (Plattform-Statements/Jahresrechnungen treffen Monate spaeter ein).
_SPAETBELEG_TAIL_TAGE = 365


def _scan_period_bounds(
    req: GmailScanRequest,
) -> tuple[Optional[_date], Optional[_date], Optional[_date], Optional[_date]]:
    """(mail_von, mail_bis, period_von, period_end).

    mail_* = grosszuegiger IMAP-Vorfilter (Spaetbeleg-Rand) - NIE die Periodengrenze.
    period_* = die echte Steuerperiode; danach wird per Rechnungsdatum nachgefiltert. None = offen.
    """
    if req.mode == 'retrospektiv':
        return None, None, None, None
    if req.mode == 'zeitraum':
        try:
            von = _date.fromisoformat(req.von) if req.von else None
            bis = _date.fromisoformat(req.bis) if req.bis else None
        except ValueError as exc:
            raise HTTPException(status_code=422, detail='Ungueltiges Datum (ISO YYYY-MM-DD erwartet).') from exc
        mail_bis = bis + _timedelta(days=_SPAETBELEG_TAIL_TAGE) if bis is not None else None
        return von, mail_bis, von, bis
    if not req.year:
        raise HTTPException(status_code=422, detail='year erforderlich fuer diesen Modus.')
    if req.mode == 'jahr':
        start, end = _date(req.year, 1, 1), _date(req.year, 12, 31)
    elif req.mode == 'quartal':
        if req.quarter not in (1, 2, 3, 4):
            raise HTTPException(status_code=422, detail='quarter 1-4 erforderlich.')
        m0 = (req.quarter - 1) * 3 + 1
        start = _date(req.year, m0, 1)
        end = _date(req.year, m0 + 2, calendar.monthrange(req.year, m0 + 2)[1])
    elif req.mode == 'monat':
        if req.month not in range(1, 13):
            raise HTTPException(status_code=422, detail='month 1-12 erforderlich.')
        start = _date(req.year, req.month, 1)
        end = _date(req.year, req.month, calendar.monthrange(req.year, req.month)[1])
    else:  # pragma: no cover
        raise HTTPException(status_code=422, detail='ungueltiger mode.')
    # Belege treffen z.T. STARK verspaetet ein (Plattform-Statements, Jahresrechnungen) -> Mail-
    # Vorfilter mit weitem Tail (Perf-Opt, NIE Periodengrenze); die echte Periode bleibt exakt
    # ueber das Rechnungsdatum.
    return start, end + _timedelta(days=_SPAETBELEG_TAIL_TAGE), start, end


def _hit_in_periode(rechnungsdatum: Optional[str], period_von: Optional[_date], period_end: Optional[_date]) -> bool:
    """True, wenn das Rechnungsdatum in der echten Periode liegt (offene Grenzen = unbeschraenkt)."""
    if not rechnungsdatum:
        return False
    try:
        d = _date.fromisoformat(rechnungsdatum)
    except ValueError:
        return False
    if period_von is not None and d < period_von:
        return False
    if period_end is not None and d > period_end:
        return False
    return True


def _pdfplumber_vorhanden() -> bool:
    try:
        import pdfplumber  # noqa: F401
        return True
    except Exception:
        return False


@router.post('/documents/gmail-scan', response_model=GmailScanResponse)
async def gmail_scan(
    body: GmailScanRequest,
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> GmailScanResponse:
    creds = await get_credentials(v2_db, 'gmail')
    if not creds or not creds.get('email') or not creds.get('app_password'):
        raise HTTPException(status_code=422, detail='Gmail ist nicht konfiguriert (E-Mail + App-Passwort).')
    mail_von, mail_bis, period_von, period_end = _scan_period_bounds(body)

    # Blockierendes IMAP + CPU-lastige PDF-Verarbeitung KOMPLETT im Threadpool (nie im Event-Loop).
    try:
        scan_hits, truncated = await run_in_threadpool(
            gscan.scan_and_build_offline, creds['email'], creds['app_password'],
            von=mail_von, bis=mail_bis,
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail='Gmail-Scan fehlgeschlagen: {}'.format(exc.__class__.__name__)) from exc

    # Post-Filter nach RECHNUNGSDATUM auf die echte Periode (der Mail-Vorfilter war bewusst weiter).
    # Datierte Treffer ausserhalb der Periode raus; undatierte (manuell) bleiben (kein Raten).
    scan_hits = [
        h for h in scan_hits
        if h.rechnungsdatum is None or _hit_in_periode(h.rechnungsdatum, period_von, period_end)
    ]

    # Schnelle async DB-Pruefung (Dedup) auf dem Event-Loop - nur SQL.
    await gscan.mark_dubletten(v2_db, scan_hits)
    hits = [GmailScanHit(**gscan.hit_to_dict(h)) for h in scan_hits]

    counts = {
        'gesamt': len(hits),
        'neu': sum(1 for h in hits if h.status == 'neu'),
        'dublette': sum(1 for h in hits if h.status == 'dublette'),
        'manuell': sum(1 for h in hits if h.status == 'manuell'),
    }
    return GmailScanResponse(
        hits=hits, truncated=truncated,
        pdf_text_verfuegbar=_pdfplumber_vorhanden(),
        counts=counts,
    )


def _validate_ziel_dateiname(name: str) -> str:
    """Schuetzt vor Pfad-Traversal beim Drive-Write (der Name geht ungeprueft in die Drive-API).
    Kein Zeichen-Whitelist - der kanonische Naming-Schema-Output (Umlaute/Anbieter) bleibt gueltig;
    nur Verzeichnis-Anteile, '..' und Nicht-PDF werden hart abgewiesen."""
    n = (name or '').strip()
    if not n or '/' in n or '\\' in n or '..' in n or n in {'.', '..'} or n != os.path.basename(n):
        raise HTTPException(status_code=422, detail='Ungueltiger Ziel-Dateiname (kein Pfad erlaubt).')
    if not n.lower().endswith('.pdf'):
        raise HTTPException(status_code=422, detail='Ziel-Dateiname muss auf .pdf enden.')
    if len(n) > 200:
        raise HTTPException(status_code=422, detail='Ziel-Dateiname zu lang (max. 200 Zeichen).')
    return n


def _period_label_from_rechnungsdatum(iso: Optional[str]) -> Optional[str]:
    """YYYY-MM aus dem Rechnungsdatum - die Basis der Vollstaendigkeits-Kopplung. None bleibt None
    (kein geratenes Label fuer undatierte/Manuell-Belege)."""
    if not iso:
        return None
    try:
        d = _date.fromisoformat(iso)
    except ValueError:
        return None
    return f'{d.year:04d}-{d.month:02d}'


async def _release_gmail_claim(v2_db, *, gmail_message_id: str, attachment_idx: int) -> None:
    """Einen Gmail-Claim zuruecknehmen: processed_message invalidieren UND die zugehoerige
    dedup_index-Zeile entfernen. In den Fehlerpfaden VOR dem Upload ist das Entfernen ein No-op
    (es existiert noch keine dedup-Zeile), aber die Paarung haelt die Force-Reprocess-Invariante:
    wird ein bereits importierter Beleg bewusst erneut eingelesen, darf seine alte SHA-Zeile den
    Re-Upload NICHT als Dublette abweisen (sonst liefe der Force-Reprocess ins Leere)."""
    await scan_repo.invalidate_processed(v2_db, gmail_message_id, attachment_idx)
    await dedup_index_repo.remove_by_source_ref(v2_db, '{}:{}'.format(gmail_message_id, attachment_idx))


@router.post('/documents/gmail-import', response_model=GmailImportResponse)
async def gmail_import(
    body: GmailImportRequest,
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> GmailImportResponse:
    """Uebernimmt ausgewaehlte Gmail-Scan-Treffer in die Belege-Inbox auf Drive und macht die
    Dublette-Erkennung real (fuellt processed_message).

    Pro Treffer strikt: claim() ATOMAR VOR den Side-Effects -> PDF gezielt per Message-ID nachladen
    -> in die Belege-Inbox hochladen -> record_processed() finalisiert die Idempotenz-Zeile. Schlaegt
    ein Schritt nach dem Claim fehl, wird der Claim invalidiert (kein Sackgassen-Claim; Drive-Upload
    selbst ist idempotent, ein Retry erzeugt also keine Doppeldatei)."""
    if not body.items:
        raise HTTPException(status_code=422, detail='Keine Treffer zur Uebernahme ausgewaehlt.')

    # Alle Ziel-Dateinamen UND Rechnungsdaten VOR jedem Side-Effect validieren: ein ungueltiger Name
    # oder ein nicht-leeres, aber unparsbares Rechnungsdatum lehnt die ganze Charge ab, BEVOR
    # irgendetwas nach Drive geschrieben wird (keine Teil-Uebernahme/-Claims, kein still verworfenes
    # period_label - Faktentreue: ungueltig wird abgewiesen, nicht stumm zu None gemacht).
    namen = [_validate_ziel_dateiname(it.ziel_dateiname) for it in body.items]
    for it in body.items:
        if (it.rechnungsdatum or '').strip():
            try:
                _date.fromisoformat(it.rechnungsdatum)
            except ValueError as exc:
                raise HTTPException(
                    status_code=422,
                    detail='Ungueltiges Rechnungsdatum (ISO YYYY-MM-DD erwartet): {}'.format(it.rechnungsdatum),
                ) from exc

    gmail = await get_credentials(v2_db, 'gmail')
    if not gmail or not gmail.get('email') or not gmail.get('app_password'):
        raise HTTPException(status_code=422, detail='Gmail ist nicht konfiguriert (E-Mail + App-Passwort).')
    drive = await get_credentials(v2_db, 'google_drive')
    if not drive:
        raise HTTPException(status_code=422, detail='Google Drive ist nicht konfiguriert oder nicht autorisiert.')
    if not google_drive_oauth.credentials_have_drive_file_scope(drive):
        raise HTTPException(
            status_code=422,
            detail='Google Drive ist verbunden, aber der Schreibscope drive.file fehlt. Bitte Drive neu verbinden.',
        )
    # Konfiguriertes Beleg-Upload-Ziel respektieren (gleiche Inbox wie der uebrige Beleg-Workflow),
    # Fallback auf den Default. Nicht den Default hartcodieren.
    receipt_cfg = await get_credentials(v2_db, 'receipt_upload') or {}
    inbox_ref = (receipt_cfg.get('upload_target_folder_url') or '').strip() or DEFAULT_RECEIPT_UPLOAD_TARGET_URL
    if not inbox_ref:
        raise HTTPException(status_code=422, detail='Drive-Zielordner ist nicht konfiguriert.')

    results: list[GmailImportResultItem] = []
    for item, name in zip(body.items, namen):
        typ = item.beleg_typ if item.beleg_typ in _BELEG_TYP_GUELTIG else None
        base = dict(gmail_message_id=item.gmail_message_id, attachment_idx=item.attachment_idx)

        # 1. Atomar reservieren VOR jedem Side-Effect. Verliert der Claim, ist die Nachricht bereits
        #    (von einem parallelen Trigger / frueheren Lauf) verarbeitet -> Dublette, nicht doppelt.
        claimed = await scan_repo.claim(v2_db, gmail_message_id=item.gmail_message_id, attachment_idx=item.attachment_idx)
        if not claimed:
            results.append(GmailImportResultItem(**base, status='dublette', ziel_dateiname=name,
                                                 detail='Bereits verarbeitet (Idempotenz-SSOT).'))
            continue
        # Phase A - VOR dem Drive-Write (fetch + upload): scheitert hier etwas, ist KEIN Drive-File
        # entstanden -> Claim freigeben, ein spaeterer Versuch ist gefahrlos.
        try:
            fetched = await run_in_threadpool(
                gscan.fetch_attachment_by_message_id, gmail['email'], gmail['app_password'],
                message_id=item.gmail_message_id, attachment_idx=item.attachment_idx,
            )
            if fetched is None:
                await _release_gmail_claim(v2_db, gmail_message_id=item.gmail_message_id, attachment_idx=item.attachment_idx)
                results.append(GmailImportResultItem(**base, status='nicht_referenzierbar', ziel_dateiname=name,
                                                     detail='Mail oder Anhang nicht auffindbar.'))
                continue
            _fname, pdf_bytes = fetched
            sha = hashlib.sha256(pdf_bytes).hexdigest()
            # Live-Drive-Dedup VOR dem Upload (Architektur D): existiert der Beleg schon (Backfill
            # der Belegdatenbank ODER frueherer Import)? Beleg-Nr/Betrag aus dem kanonischen
            # Dateinamen ableiten - exakt wie der Backfill (keine Extraktions-Divergenz).
            # GRENZE (bewusst, Architektur D Abschnitt D): dieser Check + der record() nach dem Upload
            # sind nicht atomar. Zwei ZEITGLEICHE Importe verschiedener Message-IDs mit identischen
            # Bytes koennen beide hier durchlaufen, bevor einer record() erreicht -> ein sichtbarer
            # Doppel-Upload (UNIQUE(source_sha256) verwirft nur die zweite Index-Zeile, nicht das
            # zweite Drive-File). Das ist die SICHERE Richtung der Invariante (Doppel sichtbar/loeschbar,
            # kein Belegverlust). Die saubere Loesung ist der Single-Flight-Lock pro Mailbox-Scope
            # (Architektur D, eigener deferred Slice) - NICHT ein Pre-Upload-Reserve mit Rollback,
            # das im Fehlerfall einen echten Beleg verlieren koennte.
            semkey_nr, semkey_betrag = beleg_dedup_key.parse_canonical_filename(name)
            semkey = beleg_dedup_key.semantic_key(semkey_nr, semkey_betrag)
            dup_kind, dup_row = await dedup_index_repo.find_duplicate(
                v2_db, source_sha256=sha, semantic_key=semkey)
            if dup_kind == 'sha':
                # Byte-gleich = sichere Dublette. Claimed-Zeile als 'dublette' finalisieren (dauerhafter
                # SSOT-Marker, kein Re-Fetch beim naechsten Scan), KEIN Upload.
                await scan_repo.record_processed(
                    v2_db, gmail_message_id=item.gmail_message_id, attachment_idx=item.attachment_idx,
                    status='dublette', source_sha256=sha, beleg_typ=typ, ziel_dateiname=name,
                    rechnungsdatum=item.rechnungsdatum,
                    period_label=_period_label_from_rechnungsdatum(item.rechnungsdatum))
                results.append(GmailImportResultItem(**base, status='dublette', ziel_dateiname=name,
                                                     detail='Bereits in der Belegablage (identische Datei).'))
                continue
            if dup_kind == 'semantic':
                # Nur Zweitschluessel-Treffer (re-gerendert/andere Bytes) = WAHRSCHEINLICH, nicht
                # sicher. NICHT still verschlucken (Belegverlust): als 'manuell' finalisieren ->
                # haelt die Periode ueber period_offene_manuell offen, bis ein Mensch entscheidet.
                await scan_repo.record_processed(
                    v2_db, gmail_message_id=item.gmail_message_id, attachment_idx=item.attachment_idx,
                    status='manuell', source_sha256=sha, beleg_typ=typ, ziel_dateiname=name,
                    rechnungsdatum=item.rechnungsdatum,
                    period_label=_period_label_from_rechnungsdatum(item.rechnungsdatum))
                vorhandener = (dup_row or {}).get('ziel_dateiname') or (dup_row or {}).get('source_ref') or '?'
                results.append(GmailImportResultItem(
                    **base, status='duplicate_candidate', ziel_dateiname=name,
                    detail='Moeglicher Doppelbeleg (gleiche Belegnr+Betrag wie "{}") - bitte pruefen, '
                           'nicht automatisch hochgeladen.'.format(vorhandener)))
                continue
            uploaded = await upload_file_to_folder(
                drive,
                folder_ref=inbox_ref,
                filename=name,
                data=pdf_bytes,
                mime_type='application/pdf',
            )
        except GoogleDriveUploadError as exc:
            await _release_gmail_claim(v2_db, gmail_message_id=item.gmail_message_id, attachment_idx=item.attachment_idx)
            results.append(GmailImportResultItem(**base, status='fehler', ziel_dateiname=name, detail=str(exc)))
            continue
        except Exception as exc:  # noqa: BLE001 - Claim vor dem Upload nie haengen lassen
            await _release_gmail_claim(v2_db, gmail_message_id=item.gmail_message_id, attachment_idx=item.attachment_idx)
            results.append(GmailImportResultItem(**base, status='fehler', ziel_dateiname=name,
                                                 detail='Uebernahme fehlgeschlagen: {}'.format(exc.__class__.__name__)))
            continue

        # Phase B - der Drive-Upload ist erfolgt, die Datei EXISTIERT bereits. Ab hier den Claim NICHT
        # mehr freigeben: ein Retry wuerde sonst (No-Overwrite-Upload) eine zweite Datei anlegen. Die
        # 'claimed'-Zeile bleibt als Audit-/Reconciliation-Marker stehen (Datei sicher, kein Doppel).
        try:
            # Den TATSAECHLICH abgelegten Namen persistieren - der Drive-Helper haengt bei
            # Namenskollision ein Suffix an (nie ueberschreiben), die SSOT muss die Realitaet abbilden.
            # In die Dedup-Registry aufnehmen (vor der Idempotenz-Finalisierung): kuenftige Imports
            # und der naechste Backfill erkennen diesen Beleg dann per SHA/Zweitschluessel.
            await dedup_index_repo.record(
                v2_db, source_sha256=sha, semantic_key=semkey, dedup_source='gmail_import',
                source_ref='{}:{}'.format(item.gmail_message_id, item.attachment_idx),
                beleg_nr=semkey_nr, betrag=semkey_betrag, ziel_dateiname=uploaded.file_name,
            )
            await scan_repo.record_processed(
                v2_db,
                gmail_message_id=item.gmail_message_id,
                attachment_idx=item.attachment_idx,
                status='verarbeitet',
                source_sha256=sha,
                beleg_typ=typ,
                ziel_dateiname=uploaded.file_name,
                rechnungsdatum=item.rechnungsdatum,
                period_label=_period_label_from_rechnungsdatum(item.rechnungsdatum),
            )
        except Exception as exc:  # noqa: BLE001 - Datei liegt schon auf Drive: Claim halten, kein Doppel
            results.append(GmailImportResultItem(**base, status='fehler', ziel_dateiname=uploaded.file_name,
                                                 detail='Upload ok, Finalisierung fehlgeschlagen - Beleg bleibt '
                                                        'zur Abstimmung reserviert (kein Doppel-Upload).'))
            continue
        results.append(GmailImportResultItem(**base, status='importiert', ziel_dateiname=uploaded.file_name,
                                             file_url=uploaded.file_url))

    counts = {
        'gesamt': len(results),
        'importiert': sum(1 for r in results if r.status == 'importiert'),
        'dublette': sum(1 for r in results if r.status == 'dublette'),
        'duplicate_candidate': sum(1 for r in results if r.status == 'duplicate_candidate'),
        'nicht_referenzierbar': sum(1 for r in results if r.status == 'nicht_referenzierbar'),
        'fehler': sum(1 for r in results if r.status == 'fehler'),
    }
    return GmailImportResponse(results=results, counts=counts)
