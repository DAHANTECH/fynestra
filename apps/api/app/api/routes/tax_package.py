"""Steuerpaket-Laeufe und Datenquellen-Readiness."""
from typing import Literal, Optional
import html
import io
import subprocess

import aiosqlite
from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import HTMLResponse, StreamingResponse
from datetime import date as _date, datetime as _dt, timezone as _tz
from pydantic import BaseModel, Field, field_validator, model_validator

from app.core.config import settings
from app.core.database import get_v2_db
from app.repositories.credential_repo import get_credentials, list_status
from app.repositories.tax_package_bundle_repo import (
    TaxPackageBundleResult,
    TaxPackageGesperrt,
    _package_country,
    build_tax_package_bundle,
    prüfe_offene_punkte,
    tax_package_bundle_folder_name,
)
from app.repositories.tax_package_import_repo import commit_fyrst_import_draft, create_fyrst_import_draft
from app.repositories.tax_package_matching_repo import (
    cancel_fyrst_receipt_task,
    cancel_fyrst_receipt_tasks_bulk,
    create_fyrst_missing_receipt_task,
    fetch_fyrst_match_review,
    fetch_fyrst_receipt_tasks,
    ignore_fyrst_booking,
    link_fyrst_missing_receipt,
    match_fyrst_booking_to_belegtransaktion,
    match_fyrst_booking_to_expense,
    reopen_fyrst_receipt_task,
    undo_fyrst_booking_match,
)
from app.repositories.tax_package_repo import (
    apply_vorsteuer_kontierungsentscheidung,
    delete_package_run,
    fetch_package_runs_for_year,
    fetch_vorsteuer_kontierungsziele,
    upsert_package_run,
    validate_package_period,
)
from app.repositories.tax_report_repo import period_window
from app.services import google_drive_oauth, payout_csv_source
from app.services.fyrst_csv_archive import archive_fyrst_csv
from app.services.fyrst_csv_import import FyrstCsvValidationError, parse_fyrst_csv_bytes
from app.services.google_drive_upload import GoogleDriveUploadError, upload_zip_bundle
from app.services.tax_package_drive_sync_export import (
    export_tax_package_zip_to_drive_sync,
    fynestra_final_drive_base,
)

router = APIRouter(tags=['tax-package'])


class TaxPackageRunUpsert(BaseModel):
    package_type: Literal['de_paket', 'de_ustva', 'at_uva', 'oss', 'jahresabschluss']
    period_year: int
    period_kind: Literal['monat', 'quartal', 'jahr']
    period_index: int
    status: Literal['prepared', 'submitted', 'paid']
    package_ref: Optional[str] = None
    protocol_ref: Optional[str] = None
    note: Optional[str] = None
    submitted_at_override: Optional[str] = None

    @field_validator('submitted_at_override', mode='before')
    @classmethod
    def _normalize_submitted_at_override(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        try:
            d = _date.fromisoformat(str(v).strip())
        except ValueError:
            raise ValueError('submitted_at_override muss ein ISO-Datum sein (YYYY-MM-DD)')
        # Einheitliches UTC-Zeitstempel-Format wie _now_sql()
        return _dt(d.year, d.month, d.day, tzinfo=_tz.utc).isoformat()

    @model_validator(mode='after')
    def _check_period(self) -> 'TaxPackageRunUpsert':
        validate_package_period(self.package_type, self.period_kind, self.period_index)
        return self


class TaxPackageBundleBuildRequest(BaseModel):
    package_type: Literal['de_paket', 'de_ustva', 'at_uva', 'oss', 'jahresabschluss']
    period_year: int
    period_kind: Literal['monat', 'quartal', 'jahr']
    period_index: int
    confirmed: bool
    drive_folder_ref: Optional[str] = None
    # ⛔ Bewusstes Übergehen der Auslieferungssperre. Ohne dieses Flag bricht der Bau ab,
    # solange offene oder nicht bestimmte Positionen in der Periode stehen. Mit dem Flag
    # entsteht das Paket, der Mailentwurf trägt die Warnung dann im Kopf.
    sperre_uebergehen: bool = False

    @model_validator(mode='after')
    def _check_period(self) -> 'TaxPackageBundleBuildRequest':
        validate_package_period(self.package_type, self.period_kind, self.period_index)
        return self


class TaxPackageDriveUploadRequest(BaseModel):
    package_type: Literal['de_paket', 'de_ustva', 'at_uva', 'oss', 'jahresabschluss']
    period_year: int
    period_kind: Literal['monat', 'quartal', 'jahr']
    period_index: int
    confirmed: bool
    drive_upload_confirmed: bool
    drive_parent_ref: Optional[str] = None
    persist_package_ref: bool = True
    # Siehe TaxPackageBundleBuildRequest.sperre_uebergehen: ohne dieses Flag bricht der Bau
    # ab, solange offene oder nicht bestimmte Positionen stehen.
    sperre_uebergehen: bool = False

    @model_validator(mode='after')
    def _check_period(self) -> 'TaxPackageDriveUploadRequest':
        validate_package_period(self.package_type, self.period_kind, self.period_index)
        return self


class TaxPackageDriveUploadResponse(BaseModel):
    mode: Literal['drive-write-confirmed']
    package_type: str
    period_year: int
    period_kind: str
    period_index: int
    folder_id: str
    folder_name: str
    folder_url: str
    file_id: str
    file_name: str
    file_url: str
    created: bool
    package_ref_saved: bool
    package_ref: str
    file_count: int
    warning_count: int


class TaxPackageDriveSyncExportResponse(BaseModel):
    mode: Literal['local-drive-sync-export']
    package_type: str
    period_year: int
    period_kind: str
    period_index: int
    folder_name: str
    folder_url: str
    local_path: str
    archived_path: Optional[str] = None
    package_ref_saved: bool
    package_ref: str
    file_count: int
    warning_count: int
    written_file_count: int
    receipt_coverage_status: str
    missing_receipt_count: int
    coverage_manifest_path: Optional[str] = None
    exported_folders: list[dict] = Field(default_factory=list)


class TaxPackageSourceReadiness(BaseModel):
    id: Literal['fyrst_csv', 'woocommerce', 'paypal', 'stripe', 'stripe_csv', 'paypal_csv', 'gmail', 'tank_inbox']
    label: str
    kind: Literal['csv', 'api', 'imap', 'inbox']
    # Fachliche Quellen-Kategorie - gehoert an die Quellen-Definition, NICHT ins Frontend (P3 #4).
    # 'umsatz' = Steuer-KZ-/Kontoquelle, 'beleg' = Beleg-/Nachweis-Quelle. Pflichtfeld: eine neue
    # Quelle MUSS sich hier einordnen und kann nicht still in der Umsatz-Gruppe des UI landen.
    category: Literal['umsatz', 'beleg']
    local_first: Literal['possible', 'partial', 'not_possible']
    ui_status: Literal['manual_ready', 'needs_credentials', 'configured', 'connection_error', 'planned', 'blocked']
    configured: bool
    testable: bool
    connection_status: Literal['untested', 'ok', 'error', 'not_applicable']
    last_message: Optional[str] = None
    coverage: str
    decision: str
    action_label: str
    action_enabled: bool
    action_reason: str
    evidence: list[str]
    next_step: str
    month_grid: Optional[list[str]] = None


class TaxPackageSourceOrchestration(BaseModel):
    default_mode: Literal['polling_background_task']
    job_status_storage: Literal['persistent_import_job_required']
    sse_required: bool
    note: str


class DriveFolderLink(BaseModel):
    label: str
    url: str


class TaxPackageSourceReadinessResponse(BaseModel):
    sources: list[TaxPackageSourceReadiness]
    orchestration: TaxPackageSourceOrchestration
    # Kanonische Buchhaltungs-Ordner auf Google Drive (Belege-Eingang, Beleg-DB,
    # Kontoauszug-SSOT) - feste Ordner-IDs, damit das Cockpit direkt dorthin verlinkt.
    drive_folders: list[DriveFolderLink] = []


class FyrstImportDraftSummary(BaseModel):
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


class FyrstImportDraftRow(BaseModel):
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


class FyrstImportDraftStorage(BaseModel):
    storage_target: Optional[Literal['drive', 'local']] = None
    storage_status: Optional[Literal['archived', 'reused', 'skipped', 'failed']] = None
    drive_file_id: Optional[str] = None
    drive_file_url: Optional[str] = None
    local_path: Optional[str] = None
    storage_message: Optional[str] = None


class FyrstImportDraftResponse(BaseModel):
    draft: FyrstImportDraftSummary
    preview_rows: list[FyrstImportDraftRow]
    storage: Optional[FyrstImportDraftStorage] = None
    note: str


class FyrstImportDraftCommitRequest(BaseModel):
    confirmed: bool


class FyrstImportDraftCommitResponse(BaseModel):
    draft_id: str
    status: Literal['committed', 'partial', 'noop']
    inserted_count: int
    already_committed_count: int
    skipped_duplicate_count: int
    skipped_not_importable_count: int
    bank_transaction_ids: list[str]
    note: str


FyrstMatchStatus = Literal['unmatched', 'matched', 'ignored']
FyrstMatchReviewStatus = Literal['unmatched', 'matched', 'ignored', 'missing_receipt']
FyrstReceiptTaskStatus = Literal['all', 'open', 'resolved', 'cancelled']
FyrstReceiptTaskSort = Literal['priority', 'age_desc', 'vendor']


class FyrstMatchVendorSuggestion(BaseModel):
    id: str
    name: str
    category_id: Optional[str] = None
    category_name: Optional[str] = None
    cost_type: Optional[str] = None
    score: int
    reasons: list[str]
    last_expense_date: Optional[str] = None


class FyrstMatchExpenseSuggestion(BaseModel):
    id: str
    vendor_id: str
    vendor_name: str
    category_id: Optional[str] = None
    category_name: Optional[str] = None
    amount_netto: float
    vat_rate: float
    date: str
    notes: Optional[str] = None
    receipt_id: Optional[str] = None
    score: int
    reasons: list[str]
    already_linked: bool
    source: Literal['expense', 'belegtransaktion'] = 'expense'


class FyrstMatchBelegtransaktionDetail(BaseModel):
    id: str
    vendor_id: str
    vendor_name: str
    brutto: Optional[float] = None
    netto: Optional[float] = None
    date: str
    month: int
    year: int
    beleg_path: Optional[str] = None
    notes: Optional[str] = None
    payment_status: str
    payment_date: Optional[str] = None
    invoice_number: Optional[str] = None


class FyrstMatchExpenseDetail(BaseModel):
    id: str
    vendor_id: str
    vendor_name: str
    category_id: Optional[str] = None
    category_name: Optional[str] = None
    cost_type: Optional[str] = None
    amount_netto: float
    vat_rate: float
    date: str
    month: int
    year: int
    receipt_id: Optional[str] = None
    notes: Optional[str] = None
    import_key: Optional[str] = None


class FyrstMatchReceiptDetail(BaseModel):
    id: str
    vendor_id: Optional[str] = None
    file_path: Optional[str] = None
    mime_type: Optional[str] = None
    invoice_number: Optional[str] = None
    document_date: Optional[str] = None
    gross_amount: Optional[float] = None
    vat_amount: Optional[float] = None
    status: str
    notes: Optional[str] = None


class FyrstMatchReceiptTaskDetail(BaseModel):
    id: str
    status: str
    note: Optional[str] = None
    created_at: str


class FyrstMatchReviewItem(BaseModel):
    id: str
    date: str
    month: int
    year: int
    direction: Optional[Literal['inflow', 'outflow']] = None
    counterparty: str
    purpose: str
    amount: float
    status: FyrstMatchStatus
    source_file: str
    vendor_id: Optional[str] = None
    vendor_name: Optional[str] = None
    expense_id: Optional[str] = None
    expense_vendor_name: Optional[str] = None
    reconciliation_status: Literal['open', 'ignored', 'missing_expense', 'missing_receipt', 'matched_with_receipt']
    reconciliation_label: str
    receipt_check: Literal['ok', 'missing', 'not_applicable']
    receipt_issue: Optional[str] = None
    expense_detail: Optional[FyrstMatchExpenseDetail] = None
    receipt_detail: Optional[FyrstMatchReceiptDetail] = None
    receipt_task: Optional[FyrstMatchReceiptTaskDetail] = None
    belegtransaktion_detail: Optional[FyrstMatchBelegtransaktionDetail] = None
    vendor_suggestions: list[FyrstMatchVendorSuggestion]
    expense_suggestions: list[FyrstMatchExpenseSuggestion]
    beleg_suggestions: list[FyrstMatchExpenseSuggestion] = []


class FyrstMatchReviewSummary(BaseModel):
    year: Optional[int] = None
    status: FyrstMatchReviewStatus
    total: int
    unmatched_count: int
    matched_count: int
    ignored_count: int
    missing_receipt_count: int


class FyrstMatchReviewResponse(BaseModel):
    summary: FyrstMatchReviewSummary
    items: list[FyrstMatchReviewItem]
    note: str


class FyrstMatchRequest(BaseModel):
    expense_id: Optional[str] = None
    belegtransaktion_id: Optional[str] = None
    confirmed: bool


class FyrstIgnoreRequest(BaseModel):
    confirmed: bool
    reason: Optional[str] = None


class FyrstUndoRequest(BaseModel):
    confirmed: bool


class FyrstReceiptTaskRequest(BaseModel):
    confirmed: bool
    note: Optional[str] = None


class FyrstReceiptLinkRequest(BaseModel):
    confirmed: bool
    receipt_id: str


class FyrstReceiptTaskCancelRequest(BaseModel):
    confirmed: bool
    reason: Optional[str] = None


class FyrstReceiptTaskBulkCancelRequest(BaseModel):
    confirmed: bool
    task_ids: list[str]
    reason: Optional[str] = None


class FyrstReceiptTaskReopenRequest(BaseModel):
    confirmed: bool
    reason: Optional[str] = None


class FyrstMatchActionResponse(BaseModel):
    booking_id: str
    status: FyrstMatchStatus
    vendor_id: Optional[str] = None
    expense_id: Optional[str] = None
    belegtransaktion_id: Optional[str] = None
    note: str


class FyrstReceiptTaskActionResponse(BaseModel):
    booking_id: str
    expense_id: str
    task_id: str
    status: str
    note: str


class FyrstReceiptLinkActionResponse(BaseModel):
    booking_id: str
    expense_id: str
    receipt_id: str
    note: str


class FyrstReceiptTaskCandidateReceipt(BaseModel):
    id: str
    vendor_id: Optional[str] = None
    file_path: Optional[str] = None
    invoice_number: Optional[str] = None
    document_date: Optional[str] = None
    gross_amount: Optional[float] = None
    status: str


class FyrstReceiptTaskHistoryEntry(BaseModel):
    changed_at: str
    action: str
    status: Optional[str] = None
    reason: Optional[str] = None
    receipt_id: Optional[str] = None
    receipt_invoice_number: Optional[str] = None
    receipt_file_path: Optional[str] = None


class FyrstReceiptTaskListItem(BaseModel):
    id: str
    status: Literal['open', 'resolved', 'cancelled']
    source: str
    bank_transaction_id: Optional[str] = None
    expense_id: str
    vendor_id: Optional[str] = None
    vendor_name: Optional[str] = None
    amount: float
    booking_date: Optional[str] = None
    created_at: str
    closed_at: Optional[str] = None
    resolved_at: Optional[str] = None
    resolved_receipt_id: Optional[str] = None
    cancel_reason: Optional[str] = None
    receipt_invoice_number: Optional[str] = None
    receipt_file_path: Optional[str] = None
    note: Optional[str] = None
    age_days: int
    candidate_receipts: list[FyrstReceiptTaskCandidateReceipt] = Field(default_factory=list)
    history: list[FyrstReceiptTaskHistoryEntry] = Field(default_factory=list)


class FyrstReceiptTaskListSummary(BaseModel):
    year: Optional[int] = None
    status: FyrstReceiptTaskStatus
    total: int
    open_count: int
    resolved_count: int
    cancelled_count: int


class FyrstReceiptTaskListResponse(BaseModel):
    summary: FyrstReceiptTaskListSummary
    items: list[FyrstReceiptTaskListItem]
    note: str


class FyrstReceiptTaskStatusActionResponse(BaseModel):
    task_id: str
    status: Literal['open', 'resolved', 'cancelled']
    note: str


class FyrstReceiptTaskBulkStatusActionResponse(BaseModel):
    requested_count: int
    updated_count: int
    skipped_count: int
    task_ids: list[str]
    status: Literal['cancelled']
    note: str


class VorsteuerKontierungsentscheidungApplyRequest(BaseModel):
    confirmed: bool
    vendor_id: str
    category_id: str
    expected_previous_category_id: Optional[str] = None
    expected_datev_konto: str
    reason: Optional[str] = None


class VorsteuerKontierungsentscheidungApplyResponse(BaseModel):
    vendor_id: str
    vendor_name: str
    previous_category_id: Optional[str] = None
    previous_category_name: Optional[str] = None
    category_id: str
    category_name: str
    datev_konto: str
    datev_konto_name: str
    updated: bool
    note: str


class VorsteuerKontierungszielItem(BaseModel):
    category_id: str
    category_name: str
    cost_type: str
    datev_konto: str
    datev_konto_name: str


class VorsteuerKontierungszielResponse(BaseModel):
    items: list[VorsteuerKontierungszielItem]
    note: str


def _integration_status(by_service: dict, service: str) -> tuple[bool, Literal['untested', 'ok', 'error'], Optional[str]]:
    item = by_service.get(service)
    if not item:
        return False, 'untested', None
    status = item.get('status') if item.get('status') in {'untested', 'ok', 'error'} else 'untested'
    return bool(item.get('configured')), status, item.get('last_message')


def _credential_ui_status(
    configured: bool,
    connection_status: Literal['untested', 'ok', 'error'],
) -> Literal['needs_credentials', 'configured', 'connection_error', 'planned']:
    if not configured:
        return 'needs_credentials'
    if connection_status == 'ok':
        return 'configured'
    if connection_status == 'error':
        return 'connection_error'
    return 'planned'


async def _table_exists(db: aiosqlite.Connection, table: str) -> bool:
    row = await (await db.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name = ?",
        (table,),
    )).fetchone()
    return row is not None


def _month_range_label(min_period: Optional[str], max_period: Optional[str], count: int) -> str:
    if not min_period or not max_period or count <= 0:
        return 'keine Monatsabdeckung'
    if min_period == max_period:
        return min_period
    return f'{min_period} bis {max_period} ({count} Monate)'


async def _period_count_from_belegtransaktion(db: aiosqlite.Connection, source: str) -> tuple[int, str]:
    if not await _table_exists(db, 'belegtransaktion'):
        return 0, 'keine Live-Tabelle'
    row = await (await db.execute(
        """
        SELECT COUNT(*) AS count,
               MIN(year || '-' || printf('%02d', month)) AS min_period,
               MAX(year || '-' || printf('%02d', month)) AS max_period,
               COUNT(DISTINCT year || '-' || printf('%02d', month)) AS month_count
        FROM belegtransaktion
        WHERE is_cancelled = 0
          AND source = ?
        """,
        (source,),
    )).fetchone()
    count = int(row['count'] or 0)
    return count, _month_range_label(row['min_period'], row['max_period'], int(row['month_count'] or 0))


async def _period_count_from_bank_fyrst(db: aiosqlite.Connection) -> tuple[int, str]:
    if not await _table_exists(db, 'bank_transaction'):
        return 0, 'keine Live-Tabelle'
    row = await (await db.execute(
        """
        SELECT COUNT(*) AS count,
               MIN(year || '-' || printf('%02d', month)) AS min_period,
               MAX(year || '-' || printf('%02d', month)) AS max_period,
               COUNT(DISTINCT year || '-' || printf('%02d', month)) AS month_count
        FROM bank_transaction
        WHERE id LIKE 'bt-fyrst-%'
           OR id LIKE 'bt-bank-%'
           OR LOWER(COALESCE(source_file, '')) LIKE '%fyrst%'
        """
    )).fetchone()
    count = int(row['count'] or 0)
    return count, _month_range_label(row['min_period'], row['max_period'], int(row['month_count'] or 0))


async def _period_count_from_payment_source(db: aiosqlite.Connection, source: str) -> tuple[int, str]:
    if not await _table_exists(db, 'document_payment_source_item'):
        return 0, 'keine Live-Tabelle'
    row = await (await db.execute(
        """
        SELECT COUNT(*) AS count,
               MIN(substr(occurred_at, 1, 7)) AS min_period,
               MAX(substr(occurred_at, 1, 7)) AS max_period,
               COUNT(DISTINCT substr(occurred_at, 1, 7)) AS month_count
        FROM document_payment_source_item
        WHERE source = ?
          AND occurred_at IS NOT NULL
        """,
        (source,),
    )).fetchone()
    count = int(row['count'] or 0)
    return count, _month_range_label(row['min_period'], row['max_period'], int(row['month_count'] or 0))


async def _months_set_from_bank_fyrst(db: aiosqlite.Connection, year: int) -> set[str]:
    if not await _table_exists(db, 'bank_transaction'):
        return set()
    rows = await (await db.execute(
        """
        SELECT DISTINCT printf('%02d', month) AS m
        FROM bank_transaction
        WHERE year = ?
          AND (id LIKE 'bt-fyrst-%' OR id LIKE 'bt-bank-%' OR LOWER(COALESCE(source_file, '')) LIKE '%fyrst%')
        """,
        (year,),
    )).fetchall()
    return {row['m'] for row in rows}


async def _months_set_from_belegtransaktion(db: aiosqlite.Connection, year: int, source: str) -> set[str]:
    if not await _table_exists(db, 'belegtransaktion'):
        return set()
    rows = await (await db.execute(
        """
        SELECT DISTINCT printf('%02d', month) AS m
        FROM belegtransaktion
        WHERE year = ? AND source = ? AND is_cancelled = 0
        """,
        (year, source),
    )).fetchall()
    return {row['m'] for row in rows}


async def _months_set_from_payment_source(db: aiosqlite.Connection, year: int, source: str) -> set[str]:
    if not await _table_exists(db, 'document_payment_source_item'):
        return set()
    rows = await (await db.execute(
        """
        SELECT DISTINCT substr(occurred_at, 6, 2) AS m
        FROM document_payment_source_item
        WHERE substr(occurred_at, 1, 4) = ? AND source = ? AND occurred_at IS NOT NULL
        """,
        (str(year), source),
    )).fetchall()
    return {row['m'] for row in rows}


def _month_grid(year: int, months_set: set[str]) -> list[str]:
    today = _date.today()
    grid = []
    for m in range(1, 13):
        mm = f'{m:02d}'
        if mm in months_set:
            grid.append('has')
        elif year < today.year or (year == today.year and m < today.month):
            grid.append('miss')
        else:
            grid.append('open')
    return grid


async def _latest_sync_event(db: aiosqlite.Connection, source: str) -> Optional[str]:
    if not await _table_exists(db, 'document_source_sync_event'):
        return None
    row = await (await db.execute(
        """
        SELECT status, item_count, imported_count, occurred_at
        FROM document_source_sync_event
        WHERE source = ?
        ORDER BY occurred_at DESC
        LIMIT 1
        """,
        (source,),
    )).fetchone()
    if row is None:
        return None
    return f"letzter Sync {row['status']} am {row['occurred_at']} ({row['imported_count']}/{row['item_count']} importiert)"


def _coverage_text(count: int, months: str, fallback: str, sync: Optional[str] = None) -> str:
    if count <= 0:
        return f'Keine Live-Daten gefunden. {fallback}'
    suffix = f' · {sync}' if sync else ''
    return f'Live: {count} Zeilen, Monate {months}{suffix}.'


def _payout_csv_coverage_text(scan: payout_csv_source.PayoutCsvScan, label: str) -> str:
    # scan ist die EINE Wahrheit (Codex-Review-Fix): 'nicht prüfbar' (Mount fehlt/kaputt, Scan-
    # Fehler) wird NIE als 'keine Daten gefunden' maskiert, sondern nennt den Reader-Grund.
    if not scan.ok:
        return f'{label}-Rohdaten-Ordner nicht prüfbar: {scan.reason}'
    if not scan.periods:
        return f'Keine {label}-CSV im Rohdaten-Ordner gefunden ({payout_csv_source.PAYOUT_CSV_DIR}).'
    months = _month_range_label(scan.periods[0], scan.periods[-1], len(scan.periods))
    return f'{len(scan.periods)} {label}-CSV-Datei(en) im Rohdaten-Ordner, Monate {months}.'


def _payout_csv_year_months(scan: payout_csv_source.PayoutCsvScan, year: int) -> set[str]:
    prefix = f'{year}-'
    return {p.split('-', 1)[1] for p in scan.periods if p.startswith(prefix)}


async def _source_coverage(
    v2_db: aiosqlite.Connection,
    *,
    stripe_csv_scan: payout_csv_source.PayoutCsvScan,
    paypal_csv_scan: payout_csv_source.PayoutCsvScan,
) -> dict[str, str]:
    fyrst_count, fyrst_months = await _period_count_from_bank_fyrst(v2_db)
    wc_count, wc_months = await _period_count_from_belegtransaktion(v2_db, 'woocommerce')
    paypal_count, paypal_months = await _period_count_from_payment_source(v2_db, 'paypal')
    stripe_count, stripe_months = await _period_count_from_payment_source(v2_db, 'stripe')
    gmail_sync = await _latest_sync_event(v2_db, 'gmail')
    return {
        'fyrst_csv': _coverage_text(
            fyrst_count,
            fyrst_months,
            'FYRST bleibt CSV-/Bank-Source-of-Truth; bitte CSV-Entwurf prüfen.',
        ),
        'woocommerce': _coverage_text(
            wc_count,
            wc_months,
            'WooCommerce ist credential-seitig testbar, aber ohne Live-Belege im Steuerpaket.',
            await _latest_sync_event(v2_db, 'woocommerce'),
        ),
        'paypal': _coverage_text(
            paypal_count,
            paypal_months,
            'PayPal-Zahlungsitems sind noch nicht als Live-Datenbasis importiert.',
            await _latest_sync_event(v2_db, 'paypal'),
        ),
        'stripe': _coverage_text(
            stripe_count,
            stripe_months,
            'Stripe-Zahlungsitems sind noch nicht als Live-Datenbasis importiert.',
            await _latest_sync_event(v2_db, 'stripe'),
        ),
        'stripe_csv': _payout_csv_coverage_text(stripe_csv_scan, 'Stripe'),
        'paypal_csv': _payout_csv_coverage_text(paypal_csv_scan, 'PayPal'),
        'gmail': gmail_sync or 'Keine Live-Daten gefunden. Gmail ist nur als Belegsuche/Inbox angebunden, nicht als Steuer-KZ-Quelle.',
        'tank_inbox': 'Keine Live-Daten gefunden. Keine reproduzierbare lokale Steuerpaket-Quelle vorhanden.',
    }


@router.get('/tax-package-runs')
async def list_tax_package_runs(
    year: int = Query(..., description='Steuerjahr der Paketperiode'),
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> dict:
    runs = await fetch_package_runs_for_year(v2_db, year)
    return {'runs': runs}


@router.put('/tax-package-runs')
async def put_tax_package_run(
    body: TaxPackageRunUpsert,
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> dict:
    run = await upsert_package_run(
        v2_db,
        package_type=body.package_type,
        period_year=body.period_year,
        period_kind=body.period_kind,
        period_index=body.period_index,
        status=body.status,
        package_ref=body.package_ref,
        protocol_ref=body.protocol_ref,
        note=body.note,
        submitted_at_override=body.submitted_at_override,
    )
    return {'run': run}


@router.delete('/tax-package-runs')
async def delete_tax_package_run(
    package_type: str = Query(..., description='Pakettyp, z.B. de_paket / at_uva'),
    period_year: int = Query(..., ge=2000, le=2100),
    period_kind: str = Query(..., description='monat / quartal / jahr'),
    period_index: int = Query(..., ge=1, le=12),
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> dict:
    """Nimmt eine Paket-Markierung zurueck (loescht den Lauf).

    Noetig, weil der Status sonst nur monoton vorwaerts kann. Damit lassen sich
    versehentliche/falsche Einreich-Markierungen sauber zuruecknehmen.
    """
    try:
        deleted = await delete_package_run(
            v2_db,
            package_type=package_type,
            period_year=period_year,
            period_kind=period_kind,
            period_index=period_index,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if not deleted:
        raise HTTPException(status_code=404, detail='Kein Paket-Lauf fuer diese Periode')
    return {'deleted': True}


def _fynestra_folder_suffix() -> str:
    """Provenienz-Marker fuer von DIESER App gebaute Pakete: 'FYNESTRA_<JJJJMMTT>'. Haelt das
    FYNESTRA-Paket vom (gleichnamigen) Monolith-Paket getrennt - kein Ueberschreiben beim
    Parallel-Testing, und im Drive-Ordnernamen ist sichtbar wer (FYNESTRA) wann (Datum) gebaut hat."""
    return f'FYNESTRA_{_date.today():%Y%m%d}'


def _drive_sync_folder_open_url(
    package_type: str,
    period_year: int,
    period_kind: str,
    period_index: int,
) -> str:
    return (
        '/api/tax-package/bundle/open-drive-sync-folder'
        f'?package_type={package_type}'
        f'&period_year={period_year}'
        f'&period_kind={period_kind}'
        f'&period_index={period_index}'
    )


def _months_for_drive_sync_export(period_kind: str, period_index: int) -> list[int]:
    if period_kind == 'monat':
        return [period_index]
    if period_kind == 'quartal':
        start = (period_index - 1) * 3 + 1
        return [start, start + 1, start + 2]
    raise ValueError('Drive-Sync-Export ist aktuell nur fuer DE-Monats- und DE-Quartalspakete aktiv.')


def _combined_receipt_coverage_status(statuses: list[str]) -> str:
    if 'unvollstaendig' in statuses:
        return 'unvollstaendig'
    if 'vollstaendig_mit_warnungen' in statuses:
        return 'vollstaendig_mit_warnungen'
    return 'vollstaendig'


@router.post('/tax-package/bundle')
async def build_tax_package_bundle_route(
    body: TaxPackageBundleBuildRequest,
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> StreamingResponse:
    try:
        package = await build_tax_package_bundle(
            v2_db,
            package_type=body.package_type,
            period_year=body.period_year,
            period_kind=body.period_kind,
            period_index=body.period_index,
            confirmed=body.confirmed,
            drive_folder_ref=body.drive_folder_ref,
            folder_suffix=_fynestra_folder_suffix(),
            sperre_uebergehen=body.sperre_uebergehen,
        )
    except TaxPackageGesperrt as exc:
        # 409 statt 422: die Anfrage ist gültig, der Datenbestand ist noch nicht so weit.
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    headers = {
        'Content-Disposition': f'attachment; filename="{package.filename}"',
        'X-Fynestra-Tax-Package-Folder': package.folder_name,
        'X-Fynestra-Tax-Package-Files': str(package.file_count),
        'X-Fynestra-Tax-Package-Included': str(package.included_count),
        'X-Fynestra-Tax-Package-Missing': str(package.missing_count),
        'X-Fynestra-Tax-Package-Warnings': str(package.warning_count),
        'X-Fynestra-Tax-Package-Mode': 'zip-only-no-drive-write',
        'X-Fynestra-Receipt-Coverage-Status': package.receipt_coverage_status,
        'X-Fynestra-Missing-Receipts': str(package.missing_receipt_count),
        'X-Fynestra-Coverage-Manifest': package.coverage_manifest_path or '',
    }
    return StreamingResponse(
        io.BytesIO(package.zip_bytes),
        media_type='application/zip',
        headers=headers,
    )


@router.post('/tax-package/bundle/drive-upload', response_model=TaxPackageDriveUploadResponse)
async def upload_tax_package_bundle_to_drive(
    body: TaxPackageDriveUploadRequest,
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> TaxPackageDriveUploadResponse:
    if not body.confirmed or not body.drive_upload_confirmed:
        raise HTTPException(status_code=422, detail='Drive-Upload muss explizit bestaetigt werden.')
    credentials = await get_credentials(v2_db, 'google_drive')
    if not credentials:
        raise HTTPException(status_code=422, detail='Google Drive ist nicht konfiguriert oder nicht autorisiert.')
    if not google_drive_oauth.credentials_have_drive_file_scope(credentials):
        raise HTTPException(
            status_code=422,
            detail='Google Drive ist verbunden, aber der Schreibscope drive.file fehlt. Bitte Drive neu verbinden.',
        )
    # EIN Provenienz-Suffix fuer Name UND Bau - sonst zeigt der drive_manifest_ref auf einen
    # anderen Ordner als der tatsaechlich gebaute (package.folder_name).
    _suffix = _fynestra_folder_suffix()
    folder_name = tax_package_bundle_folder_name(
        body.package_type,
        body.period_year,
        body.period_kind,
        body.period_index,
        _suffix,
    )
    drive_manifest_ref = body.drive_parent_ref or f'Google Drive: Meine Ablage/{folder_name}'
    try:
        package = await build_tax_package_bundle(
            v2_db,
            package_type=body.package_type,
            period_year=body.period_year,
            period_kind=body.period_kind,
            period_index=body.period_index,
            confirmed=True,
            drive_folder_ref=drive_manifest_ref,
            folder_suffix=_suffix,
            sperre_uebergehen=body.sperre_uebergehen,
        )
        uploaded = await upload_zip_bundle(
            credentials,
            folder_name=package.folder_name,
            filename=package.filename,
            zip_bytes=package.zip_bytes,
            parent_folder_ref=body.drive_parent_ref,
        )
    except TaxPackageGesperrt as exc:
        # 409 statt 422: die Anfrage ist gültig, der Datenbestand ist noch nicht so weit.
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except (ValueError, GoogleDriveUploadError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    package_ref_saved = False
    if body.persist_package_ref:
        await upsert_package_run(
            v2_db,
            package_type=body.package_type,
            period_year=body.period_year,
            period_kind=body.period_kind,
            period_index=body.period_index,
            status='prepared',
            # folder_url statt file_url: der "Drive oeffnen"-Button soll den ORDNER
            # oeffnen (nicht die einzelne ZIP-Datei), auch nach Reload.
            package_ref=uploaded.folder_url,
        )
        package_ref_saved = True

    return TaxPackageDriveUploadResponse(
        mode='drive-write-confirmed',
        package_type=body.package_type,
        period_year=body.period_year,
        period_kind=body.period_kind,
        period_index=body.period_index,
        folder_id=uploaded.folder_id,
        folder_name=uploaded.folder_name,
        folder_url=uploaded.folder_url,
        file_id=uploaded.file_id,
        file_name=uploaded.file_name,
        file_url=uploaded.file_url,
        created=uploaded.created,
        package_ref_saved=package_ref_saved,
        # Konsistent mit dem persistierten Wert (folder_url): der Ordner ist die
        # kanonische Paket-Referenz, nicht die einzelne ZIP-Datei.
        package_ref=uploaded.folder_url,
        file_count=package.file_count,
        warning_count=package.warning_count,
    )


@router.post('/tax-package/bundle/drive-sync-export', response_model=TaxPackageDriveSyncExportResponse)
async def export_tax_package_bundle_to_drive_sync(
    body: TaxPackageDriveUploadRequest,
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> TaxPackageDriveSyncExportResponse:
    if settings.app_env != 'live':
        raise HTTPException(
            status_code=422,
            detail='Drive-Sync-Export ist nur im Live-Modus aktiv; Demo/Dev schreibt nicht in den produktiven Drive-Mount.',
        )
    if not body.confirmed or not body.drive_upload_confirmed:
        raise HTTPException(status_code=422, detail='Drive-Export muss explizit bestaetigt werden.')
    if not (
        (body.package_type == 'de_paket' and body.period_kind in ('monat', 'quartal'))
        or (body.package_type == 'at_uva' and body.period_kind == 'quartal')
    ):
        raise HTTPException(status_code=422, detail='Drive-Sync-Export ist aktuell nur für DE-Monats-, DE-Quartals- und AT-Quartalspakete aktiv.')

    folder_name = tax_package_bundle_folder_name(
        body.package_type,
        body.period_year,
        body.period_kind,
        body.period_index,
        'FYNESTRA',
    )
    try:
        drive_base = fynestra_final_drive_base(body.period_year, _package_country(body.package_type))
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    exported_folders: list[dict] = []
    file_count = 0
    warning_count = 0
    written_file_count = 0
    archived_path: str | None = None
    coverage_statuses: list[str] = []
    missing_receipt_count = 0
    coverage_manifest_path: str | None = None
    exported = None
    # AT-Quartalspakete sind EIN Monolith-Bundle je Quartal (kein Monats-Split, s.
    # _build_monolith_quarterly_at_bundle) - eigener, sauber getrennter Zweig statt
    # _months_for_drive_sync_export zu verbiegen (das bleibt reine DE-Semantik: Quartal = 3
    # Monatsordner). is_single_folder bündelt beide "ein Ordner"-Fälle für die Response unten.
    is_single_folder = body.package_type == 'at_uva'
    try:
        if is_single_folder:
            package = await build_tax_package_bundle(
                v2_db,
                package_type=body.package_type,
                period_year=body.period_year,
                period_kind=body.period_kind,
                period_index=body.period_index,
                confirmed=True,
                drive_folder_ref=str(drive_base / folder_name),
                folder_suffix='FYNESTRA',
                sperre_uebergehen=body.sperre_uebergehen,
                online_links=False,
            )
            exported = export_tax_package_zip_to_drive_sync(
                zip_bytes=package.zip_bytes,
                zip_root_folder=package.folder_name,
                final_folder_name=package.folder_name,
                drive_base=drive_base,
            )
            file_count += package.file_count
            warning_count += package.warning_count
            written_file_count += len(exported.written_files)
            archived = str(exported.archived_path) if exported.archived_path else None
            archived_path = archived_path or archived
            coverage_statuses.append(package.receipt_coverage_status)
            missing_receipt_count += package.missing_receipt_count
            single_manifest_path = (
                str(exported.local_path / package.coverage_manifest_path)
                if package.coverage_manifest_path else None
            )
            coverage_manifest_path = coverage_manifest_path or single_manifest_path
            exported_folders.append({
                'period_kind': body.period_kind,
                'period_index': body.period_index,
                'folder_name': exported.folder_name,
                'local_path': str(exported.local_path),
                'archived_path': archived,
                'file_count': package.file_count,
                'warning_count': package.warning_count,
                'written_file_count': len(exported.written_files),
                'receipt_coverage_status': package.receipt_coverage_status,
                'missing_receipt_count': package.missing_receipt_count,
                'coverage_manifest_path': single_manifest_path,
            })
        else:
            # Erst alle Monate bauen (build_tax_package_bundle prüft die Sperre je Monat), dann
            # exportieren: jeder Export ersetzt den vorhandenen Monatsordner. Scheitert ein
            # späterer Monat, darf ein früherer noch nicht ersetzt sein.
            # Die Sperre aller Monate zuerst: der Bau verknüpft Belege und schreibt beleg_path
            # mit Commit. Scheiterte erst Juni an der Sperre, wären April und Mai in der DB
            # schon verändert.
            if not body.sperre_uebergehen:
                for month_index in _months_for_drive_sync_export(body.period_kind, body.period_index):
                    befund = await prüfe_offene_punkte(
                        v2_db, period_window(body.period_year, None, month_index))
                    if befund.gesperrt:
                        raise TaxPackageGesperrt(befund)
            month_packages: list[tuple[int, TaxPackageBundleResult]] = []
            for month_index in _months_for_drive_sync_export(body.period_kind, body.period_index):
                month_folder_name = tax_package_bundle_folder_name(
                    body.package_type,
                    body.period_year,
                    'monat',
                    month_index,
                    'FYNESTRA',
                )
                package = await build_tax_package_bundle(
                    v2_db,
                    package_type=body.package_type,
                    period_year=body.period_year,
                    period_kind='monat',
                    period_index=month_index,
                    confirmed=True,
                    drive_folder_ref=str(drive_base / month_folder_name),
                    folder_suffix='FYNESTRA',
                    sperre_uebergehen=body.sperre_uebergehen,
                )
                month_packages.append((month_index, package))
            for month_index, package in month_packages:
                exported = export_tax_package_zip_to_drive_sync(
                    zip_bytes=package.zip_bytes,
                    zip_root_folder=package.folder_name,
                    final_folder_name=package.folder_name,
                    drive_base=drive_base,
                )
                file_count += package.file_count
                warning_count += package.warning_count
                written_file_count += len(exported.written_files)
                archived = str(exported.archived_path) if exported.archived_path else None
                archived_path = archived_path or archived
                coverage_statuses.append(package.receipt_coverage_status)
                missing_receipt_count += package.missing_receipt_count
                month_manifest_path = (
                    str(exported.local_path / package.coverage_manifest_path)
                    if package.coverage_manifest_path else None
                )
                coverage_manifest_path = coverage_manifest_path or month_manifest_path
                exported_folders.append({
                    'period_kind': 'monat',
                    'period_index': month_index,
                    'folder_name': exported.folder_name,
                    'local_path': str(exported.local_path),
                    'archived_path': archived,
                    'file_count': package.file_count,
                    'warning_count': package.warning_count,
                    'written_file_count': len(exported.written_files),
                    'receipt_coverage_status': package.receipt_coverage_status,
                    'missing_receipt_count': package.missing_receipt_count,
                    'coverage_manifest_path': month_manifest_path,
                })
    except TaxPackageGesperrt as exc:
        # 409 statt 422: die Anfrage ist gültig, der Datenbestand ist noch nicht so weit.
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    folder_url = _drive_sync_folder_open_url(
        body.package_type,
        body.period_year,
        body.period_kind,
        body.period_index,
    )
    package_ref_saved = False
    if body.persist_package_ref:
        await upsert_package_run(
            v2_db,
            package_type=body.package_type,
            period_year=body.period_year,
            period_kind=body.period_kind,
            period_index=body.period_index,
            status='prepared',
            package_ref=folder_url,
            note=f'FYNESTRA Drive-Sync-Export erstellt: {folder_name}',
        )
        package_ref_saved = True

    return TaxPackageDriveSyncExportResponse(
        mode='local-drive-sync-export',
        package_type=body.package_type,
        period_year=body.period_year,
        period_kind=body.period_kind,
        period_index=body.period_index,
        folder_name=folder_name,
        folder_url=folder_url,
        local_path=str(exported.local_path) if (body.period_kind == 'monat' or is_single_folder) and exported is not None else str(drive_base),
        archived_path=archived_path,
        package_ref_saved=package_ref_saved,
        package_ref=folder_url,
        file_count=file_count,
        warning_count=warning_count,
        written_file_count=written_file_count,
        receipt_coverage_status=_combined_receipt_coverage_status(coverage_statuses),
        missing_receipt_count=missing_receipt_count,
        coverage_manifest_path=coverage_manifest_path if (body.period_kind == 'monat' or is_single_folder) else None,
        exported_folders=exported_folders,
    )


@router.get('/tax-package/bundle/open-drive-sync-folder', response_class=HTMLResponse)
async def open_tax_package_drive_sync_folder(
    package_type: str = Query(...),
    period_year: int = Query(..., ge=2000, le=2100),
    period_kind: str = Query(...),
    period_index: int = Query(..., ge=1, le=12),
) -> HTMLResponse:
    try:
        validate_package_period(package_type, period_kind, period_index)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if not (
        (package_type == 'de_paket' and period_kind in ('monat', 'quartal'))
        or (package_type == 'at_uva' and period_kind == 'quartal')
    ):
        raise HTTPException(status_code=422, detail='Drive-Sync-Ordneröffner ist aktuell nur für DE-Monats-, DE-Quartals- und AT-Quartalspakete aktiv.')

    try:
        drive_base = fynestra_final_drive_base(period_year, _package_country(package_type))
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    # AT-Quartalspakete sind EIN Ordner (kein Monats-Split, s. drive-sync-export oben) - der
    # Monats-Existenzcheck unten gilt daher nur für DE-Quartale.
    if package_type == 'de_paket' and period_kind == 'quartal':
        expected = [
            drive_base / tax_package_bundle_folder_name(package_type, period_year, 'monat', month, 'FYNESTRA')
            for month in _months_for_drive_sync_export(period_kind, period_index)
        ]
        missing = [folder for folder in expected if not folder.is_dir()]
        if missing:
            raise HTTPException(status_code=404, detail=f'Quartals-Monatsordner nicht gefunden: {missing[0]}')
        folder = drive_base
    else:
        folder_name = tax_package_bundle_folder_name(
            package_type,
            period_year,
            period_kind,
            period_index,
            'FYNESTRA',
        )
        folder = drive_base / folder_name
        if not folder.is_dir():
            raise HTTPException(status_code=404, detail=f'Paketordner nicht gefunden: {folder}')
    subprocess.Popen(['open', str(folder)])
    escaped_folder = html.escape(str(folder))
    return HTMLResponse(
        '<!doctype html><meta charset="utf-8">'
        '<title>FYNESTRA Steuerpaket</title>'
        f'<p>Ordner wird geoeffnet:<br><code>{escaped_folder}</code></p>'
    )


@router.get('/tax-package/source-readiness', response_model=TaxPackageSourceReadinessResponse)
async def list_tax_package_source_readiness(
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
    year: Optional[int] = Query(None, description='Steuerjahr für Monats-Coverage-Raster (Standard: laufendes Jahr)'),
) -> TaxPackageSourceReadinessResponse:
    effective_year = year if isinstance(year, int) else _date.today().year
    integrations = await list_status(v2_db)
    by_service = {item['service']: item for item in integrations}
    wc_configured, wc_status, wc_message = _integration_status(by_service, 'woocommerce')
    paypal_configured, paypal_status, paypal_message = _integration_status(by_service, 'paypal')
    stripe_configured, stripe_status, stripe_message = _integration_status(by_service, 'stripe')
    gmail_configured, gmail_status, gmail_message = _integration_status(by_service, 'gmail')
    # tank_inbox (Drive-Inbox-Scan) braucht dasselbe google_drive-OAuth wie der Scan-Endpunkt
    # (sonst 422). list_status hat den OAuth-Status (refresh_token vorhanden) bereits berechnet -
    # denselben kanonischen Wert wiederverwenden statt die Credentials erneut zu lesen/entschluesseln
    # (kein zweiter Read, keine zweite Wahrheit, die gegen den Scan-Gate driften koennte).
    drive_connected = bool(by_service.get('google_drive', {}).get('oauth_authorized'))
    receipt_cfg = await get_credentials(v2_db, 'receipt_upload') or {}
    bank_cfg = await get_credentials(v2_db, 'fyrst_csv') or {}
    inbox_configured = bool(receipt_cfg.get('upload_target_folder_url'))
    # EINE Scan-Wahrheit je Kanal (Codex-Review-Fix): dieselbe scan_periods()-Antwort speist
    # Coverage-Text, Monatsraster UND Mount-Status - keine zweite, separate is_dir()-Prüfung,
    # die auseinanderlaufen könnte.
    stripe_csv_scan = payout_csv_source.scan_periods('stripe')
    paypal_csv_scan = payout_csv_source.scan_periods('paypal')
    coverage_by_source = await _source_coverage(v2_db, stripe_csv_scan=stripe_csv_scan, paypal_csv_scan=paypal_csv_scan)
    fyrst_grid = _month_grid(effective_year, await _months_set_from_bank_fyrst(v2_db, effective_year))
    wc_grid = _month_grid(effective_year, await _months_set_from_belegtransaktion(v2_db, effective_year, 'woocommerce'))
    paypal_grid = _month_grid(effective_year, await _months_set_from_payment_source(v2_db, effective_year, 'paypal'))
    stripe_grid = _month_grid(effective_year, await _months_set_from_payment_source(v2_db, effective_year, 'stripe'))
    stripe_csv_grid = _month_grid(effective_year, _payout_csv_year_months(stripe_csv_scan, effective_year))
    paypal_csv_grid = _month_grid(effective_year, _payout_csv_year_months(paypal_csv_scan, effective_year))

    sources = [
        TaxPackageSourceReadiness(
            id='fyrst_csv',
            category='umsatz',
            label='Kontoauszug',
            kind='csv',
            local_first='possible',
            ui_status='manual_ready',
            configured=True,
            testable=False,
            connection_status='not_applicable',
            coverage=coverage_by_source['fyrst_csv'],
            decision='Lokal-first moeglich, aber nur als validierter CSV-Import, nicht als API-Sync.',
            action_label='CSV prüfen',
            action_enabled=True,
            action_reason='CSV-Datei auswaehlen und nur als Import-Entwurf validieren.',
            evidence=['apps/api/app/services/fyrst_csv_import.py'],
            next_step='Upload erzeugt einen Draft mit Monatsabdeckung, Dubletten und Vorschau.',
            month_grid=fyrst_grid,
        ),
        TaxPackageSourceReadiness(
            id='woocommerce',
            category='umsatz',
            label='WooCommerce',
            kind='api',
            local_first='partial',
            ui_status=_credential_ui_status(wc_configured, wc_status),
            configured=wc_configured,
            testable=True,
            connection_status=wc_status,
            last_message=wc_message,
            coverage=coverage_by_source['woocommerce'],
            decision='API lokal-first lesbar; Sync importiert Bestellungen und Umsatzbelege, Steuer-KZ bleiben in reports.',
            action_label='Jetzt synchronisieren',
            action_enabled=wc_configured,
            action_reason=(
                'Liest die WooCommerce-Bestellungen des Jahres und legt Umsatzbelege an (aktualisiert die Monatsabdeckung).'
                if wc_configured
                else 'Zugangsdaten fehlen - WooCommerce zuerst unter Integrationen verbinden.'
            ),
            evidence=['apps/api/app/services/connection_tests.py', 'apps/api/app/repositories/credential_repo.py'],
            next_step='Bestellungen in raw receipts/bookings importieren, Steuer-KZ bleiben in reports.',
            month_grid=wc_grid,
        ),
        TaxPackageSourceReadiness(
            id='paypal',
            category='umsatz',
            label='PayPal',
            kind='api',
            local_first='possible',
            ui_status=_credential_ui_status(paypal_configured, paypal_status),
            configured=paypal_configured,
            testable=True,
            connection_status=paypal_status,
            last_message=paypal_message,
            coverage=coverage_by_source['paypal'],
            decision='Lokal-first lesbar; Sync importiert Transaktionen und Fees read-only.',
            action_label='Jetzt synchronisieren',
            action_enabled=paypal_configured,
            action_reason=(
                'Liest die PayPal-Zahlungsereignisse und Fees des Jahres read-only (aktualisiert die Monatsabdeckung).'
                if paypal_configured
                else 'Zugangsdaten fehlen - PayPal zuerst unter Integrationen verbinden.'
            ),
            evidence=['apps/api/app/services/connection_tests.py', 'apps/api/app/repositories/credential_repo.py'],
            next_step='PayPal-Transaktionen, Fees und Payouts in Importjob mit persistentem Status ablegen.',
            month_grid=paypal_grid,
        ),
        TaxPackageSourceReadiness(
            id='stripe',
            category='umsatz',
            label='Stripe',
            kind='api',
            local_first='possible',
            ui_status=_credential_ui_status(stripe_configured, stripe_status),
            configured=stripe_configured,
            testable=True,
            connection_status=stripe_status,
            last_message=stripe_message,
            coverage=coverage_by_source['stripe'],
            decision='Lokal-first lesbar; Sync importiert Balance-Transaktionen und Fees read-only.',
            action_label='Jetzt synchronisieren',
            action_enabled=stripe_configured,
            action_reason=(
                'Liest die Stripe-Balance-Transaktionen und Fees des Jahres read-only (aktualisiert die Monatsabdeckung).'
                if stripe_configured
                else 'Zugangsdaten fehlen - Stripe zuerst unter Integrationen verbinden.'
            ),
            evidence=['apps/api/app/services/connection_tests.py', 'apps/api/app/repositories/credential_repo.py'],
            next_step='Stripe Charges, Fees und Payouts als raw bookings importieren.',
            month_grid=stripe_grid,
        ),
        TaxPackageSourceReadiness(
            id='stripe_csv',
            category='umsatz',
            label='Stripe-CSV (Rohdaten)',
            kind='csv',
            local_first='possible',
            ui_status='manual_ready' if stripe_csv_scan.ok else 'blocked',
            configured=True,
            testable=False,
            connection_status='not_applicable',
            last_message=None if stripe_csv_scan.ok else stripe_csv_scan.reason,
            coverage=coverage_by_source['stripe_csv'],
            decision='Deterministisch benannte Monats-CSV (stripe_JAHR-MONAT.csv) aus dem Rohdaten-Ordner - wird automatisch in DE-/AT-Steuerpakete eingebettet.',
            action_label='Automatisch eingebettet',
            action_enabled=False,
            action_reason='Kein manueller Schritt nötig - die CSV des Zielmonats wird beim Paketbau automatisch eingebettet; fehlt sie, erscheint ein Hinweis im Paket-Manifest.',
            evidence=['apps/api/app/services/payout_csv_source.py', 'apps/api/app/repositories/tax_package_bundle_repo.py'],
            next_step='Bereits automatisiert (Steuerpaket-Roadmap Slice 4, Zahlungskanal-CSV-Embed).',
            month_grid=stripe_csv_grid,
        ),
        TaxPackageSourceReadiness(
            id='paypal_csv',
            category='umsatz',
            label='PayPal-CSV (Rohdaten)',
            kind='csv',
            local_first='possible',
            ui_status='manual_ready' if paypal_csv_scan.ok else 'blocked',
            configured=True,
            testable=False,
            connection_status='not_applicable',
            last_message=None if paypal_csv_scan.ok else paypal_csv_scan.reason,
            coverage=coverage_by_source['paypal_csv'],
            decision='Deterministisch benannte Monats-CSV (paypal_JAHR-MONAT.csv) aus dem Rohdaten-Ordner - wird automatisch in DE-/AT-Steuerpakete eingebettet.',
            action_label='Automatisch eingebettet',
            action_enabled=False,
            action_reason='Kein manueller Schritt nötig - die CSV des Zielmonats wird beim Paketbau automatisch eingebettet; fehlt sie, erscheint ein Hinweis im Paket-Manifest.',
            evidence=['apps/api/app/services/payout_csv_source.py', 'apps/api/app/repositories/tax_package_bundle_repo.py'],
            next_step='Bereits automatisiert (Steuerpaket-Roadmap Slice 4, Zahlungskanal-CSV-Embed).',
            month_grid=paypal_csv_grid,
        ),
        TaxPackageSourceReadiness(
            id='gmail',
            category='beleg',
            label='Gmail',
            kind='imap',
            local_first='possible',
            ui_status=_credential_ui_status(gmail_configured, gmail_status),
            configured=gmail_configured,
            testable=True,
            connection_status=gmail_status,
            last_message=gmail_message,
            coverage=coverage_by_source['gmail'],
            decision='Lokal-first moeglich, aber nur als Beleg-Inbox, nicht als Steuer-KZ-Quelle.',
            action_label='Gmail-Belege durchsuchen',
            action_enabled=gmail_configured,
            action_reason='Oeffnet die Gmail-Belegsuche: Zeitraum waehlen, Treffer einzeln pruefen und uebernehmen.',
            evidence=['apps/api/app/services/connection_tests.py'],
            next_step='Bestehende Gmail-Beleguebernahme (Scan + Auswahl) ist live.',
        ),
        TaxPackageSourceReadiness(
            id='tank_inbox',
            category='beleg',
            label='Belege-Inbox (Drive)',
            kind='inbox',
            local_first='not_possible',
            # Ehrliche Readiness: der Scan laeuft nur mit verbundenem Google Drive (sonst 422).
            ui_status='manual_ready' if drive_connected and inbox_configured else 'needs_credentials',
            configured=drive_connected and inbox_configured,
            testable=False,
            connection_status='not_applicable',
            last_message=None if drive_connected and inbox_configured else 'Google Drive verbinden und den Belege-Inbox-Zielordner in den Integrationen setzen.',
            coverage=coverage_by_source['tank_inbox'],
            decision='Google-Drive-Ordner Belegeingang als Eingangskanal - per Drive-API scannbar.',
            action_label='Belege-Inbox scannen',
            action_enabled=drive_connected and inbox_configured,
            action_reason='Scannt den Drive-Ordner Belegeingang per Drive-API und importiert die Belege (mit Dubletten-Schutz).',
            evidence=['apps/api/app/api/routes/documents.py'],
            next_step='Drive-Inbox-Scan mit Importprotokoll als eigenen Slice bauen.',
        ),
    ]
    return TaxPackageSourceReadinessResponse(
        sources=sources,
        orchestration=TaxPackageSourceOrchestration(
            default_mode='polling_background_task',
            job_status_storage='persistent_import_job_required',
            sse_required=False,
            note='Default fuer echte Syncs: Background-Job starten, persistenten Job-Status pollen. SSE erst bei echtem Live-Log.',
        ),
        drive_folders=[
            DriveFolderLink(label=label, url=url)
            for label, url in (
                ('Belege-Inbox', receipt_cfg.get('upload_target_folder_url')),
                ('Belegdatenbank', receipt_cfg.get('receipt_database_folder_url')),
                ('Kontoauszüge (SSOT)', bank_cfg.get('drive_folder_url')),
            ) if url
        ],
    )


@router.get('/tax-package/vorsteuer-kontierungsziele', response_model=VorsteuerKontierungszielResponse)
async def list_vorsteuer_kontierungsziele(
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> VorsteuerKontierungszielResponse:
    items = await fetch_vorsteuer_kontierungsziele(v2_db)
    return VorsteuerKontierungszielResponse(
        items=[VorsteuerKontierungszielItem(**item.__dict__) for item in items],
        note='Nur bestehende aktive Default-SKR04-Mappings mit Vorsteuer-Kennziffer; es werden keine Konten, BU-Schluessel oder Steuer-KZ erzeugt.',
    )


@router.post('/tax-package/vorsteuer-kontierungsentscheidung/apply', response_model=VorsteuerKontierungsentscheidungApplyResponse)
async def apply_vorsteuer_kontierungsentscheidung_route(
    body: VorsteuerKontierungsentscheidungApplyRequest,
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> VorsteuerKontierungsentscheidungApplyResponse:
    try:
        result = await apply_vorsteuer_kontierungsentscheidung(
            v2_db,
            vendor_id=body.vendor_id,
            category_id=body.category_id,
            expected_previous_category_id=body.expected_previous_category_id,
            expected_datev_konto=body.expected_datev_konto,
            confirmed=body.confirmed,
            reason=body.reason,
        )
    except ValueError as exc:
        await v2_db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        await v2_db.rollback()
        raise HTTPException(status_code=500, detail='Kontierungsentscheidung konnte nicht gespeichert werden.') from exc
    return VorsteuerKontierungsentscheidungApplyResponse(**result.__dict__)


@router.post('/tax-package/fyrst-csv/drafts', response_model=FyrstImportDraftResponse, status_code=201)
async def create_fyrst_csv_draft(
    year: Optional[int] = Query(default=None, ge=2000, le=2100),
    file: UploadFile = File(...),
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> FyrstImportDraftResponse:
    filename = file.filename or ''
    if not filename.lower().endswith('.csv'):
        raise HTTPException(status_code=422, detail='Bitte eine CSV-Datei hochladen.')
    try:
        data = await file.read()
        parsed = parse_fyrst_csv_bytes(data)
        result = await create_fyrst_import_draft(
            v2_db,
            filename=filename,
            target_year=year,
            parsed=parsed,
        )
    except FyrstCsvValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    # Entwurf zuerst sichern, damit der (netzgebundene) Drive-Upload nicht den DB-Write-Lock haelt.
    await v2_db.commit()
    # Best-effort-Ablage der Roh-CSV (Drive bzw. lokal); blockiert den DB-Import nie.
    storage_ref = await archive_fyrst_csv(
        v2_db,
        draft_id=result.draft.id,
        file_sha256=result.draft.file_sha256,
        filename=filename,
        csv_bytes=data,
    )

    return FyrstImportDraftResponse(
        draft=FyrstImportDraftSummary(**result.draft.__dict__),
        preview_rows=[FyrstImportDraftRow(**row.__dict__) for row in result.preview_rows],
        storage=FyrstImportDraftStorage(**storage_ref.__dict__),
        note='Entwurf gespeichert. Es wurden keine echten Buchungen und keine Steuer-Kennziffern geschrieben.',
    )


@router.post('/tax-package/fyrst-csv/drafts/{draft_id}/commit', response_model=FyrstImportDraftCommitResponse)
async def commit_fyrst_csv_draft(
    draft_id: str,
    body: FyrstImportDraftCommitRequest,
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> FyrstImportDraftCommitResponse:
    try:
        result = await commit_fyrst_import_draft(
            v2_db,
            draft_id=draft_id,
            confirmed=body.confirmed,
        )
    except ValueError as exc:
        await v2_db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    return FyrstImportDraftCommitResponse(
        draft_id=result.draft_id,
        status=result.status,
        inserted_count=result.inserted_count,
        already_committed_count=result.already_committed_count,
        skipped_duplicate_count=result.skipped_duplicate_count,
        skipped_not_importable_count=result.skipped_not_importable_count,
        bank_transaction_ids=result.bank_transaction_ids,
        note='Kontoauszug-Entwurf uebernommen. Es wurden nur bank_transaction-Rohbuchungen geschrieben.',
    )


@router.get('/tax-package/fyrst-matching/review', response_model=FyrstMatchReviewResponse)
async def list_fyrst_matching_review(
    year: Optional[int] = Query(default=None, ge=2000, le=2100),
    status: FyrstMatchReviewStatus = Query(default='unmatched'),
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> FyrstMatchReviewResponse:
    try:
        offset_value = offset if isinstance(offset, int) else 0
        result = await fetch_fyrst_match_review(v2_db, year=year, status=status, limit=limit, offset=offset_value)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return FyrstMatchReviewResponse(
        summary=FyrstMatchReviewSummary(**result.summary.__dict__),
        items=[
            FyrstMatchReviewItem(
                **{
                    **item.__dict__,
                    'expense_detail': FyrstMatchExpenseDetail(**item.expense_detail.__dict__) if item.expense_detail else None,
                    'receipt_detail': FyrstMatchReceiptDetail(**item.receipt_detail.__dict__) if item.receipt_detail else None,
                    'receipt_task': FyrstMatchReceiptTaskDetail(**item.receipt_task.__dict__) if item.receipt_task else None,
                    'belegtransaktion_detail': FyrstMatchBelegtransaktionDetail(**item.belegtransaktion_detail.__dict__) if item.belegtransaktion_detail else None,
                    'vendor_suggestions': [FyrstMatchVendorSuggestion(**s.__dict__) for s in item.vendor_suggestions],
                    'expense_suggestions': [FyrstMatchExpenseSuggestion(**s.__dict__) for s in item.expense_suggestions],
                    'beleg_suggestions': [FyrstMatchExpenseSuggestion(**s.__dict__) for s in item.beleg_suggestions],
                }
            )
            for item in result.items
        ],
        note='Review-Liste aus FYRST-bank_transaction. Vorschlaege sind Hinweise, keine Steuer-KZ-Ableitung.',
    )


@router.get('/tax-package/fyrst-receipt-tasks', response_model=FyrstReceiptTaskListResponse)
async def list_fyrst_receipt_tasks_route(
    year: Optional[int] = Query(default=None, ge=2000, le=2100),
    status: FyrstReceiptTaskStatus = Query(default='open'),
    sort: FyrstReceiptTaskSort = 'priority',
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> FyrstReceiptTaskListResponse:
    try:
        result = await fetch_fyrst_receipt_tasks(v2_db, year=year, status=status, sort=sort, limit=limit, offset=offset)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return FyrstReceiptTaskListResponse(
        summary=FyrstReceiptTaskListSummary(**result.summary.__dict__),
        items=[
            FyrstReceiptTaskListItem(
                **{
                    **item.__dict__,
                    'candidate_receipts': [candidate.__dict__ for candidate in item.candidate_receipts],
                    'history': [entry.__dict__ for entry in item.history],
                }
            )
            for item in result.items
        ],
        note='Beleg-Aufgaben sind operative Klaerfaelle. Sie erzeugen keine Belege und keine Steuer-KZ.',
    )


@router.post('/tax-package/fyrst-matching/{booking_id}/match', response_model=FyrstMatchActionResponse)
async def match_fyrst_booking(
    booking_id: str,
    body: FyrstMatchRequest,
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> FyrstMatchActionResponse:
    if bool(body.expense_id) == bool(body.belegtransaktion_id):
        raise HTTPException(
            status_code=422,
            detail='Entweder expense_id oder belegtransaktion_id muss angegeben werden, nicht beides.',
        )
    try:
        if body.belegtransaktion_id:
            result = await match_fyrst_booking_to_belegtransaktion(
                v2_db,
                booking_id=booking_id,
                belegtransaktion_id=body.belegtransaktion_id,
                confirmed=body.confirmed,
            )
        else:
            result = await match_fyrst_booking_to_expense(
                v2_db,
                booking_id=booking_id,
                expense_id=body.expense_id,
                confirmed=body.confirmed,
            )
    except ValueError as exc:
        await v2_db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return FyrstMatchActionResponse(**result.__dict__)


@router.post('/tax-package/fyrst-matching/{booking_id}/receipt-task', response_model=FyrstReceiptTaskActionResponse)
async def create_fyrst_receipt_task_route(
    booking_id: str,
    body: FyrstReceiptTaskRequest,
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> FyrstReceiptTaskActionResponse:
    try:
        result = await create_fyrst_missing_receipt_task(
            v2_db,
            booking_id=booking_id,
            note=body.note,
            confirmed=body.confirmed,
        )
    except ValueError as exc:
        await v2_db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return FyrstReceiptTaskActionResponse(**result.__dict__)


@router.post('/tax-package/fyrst-matching/{booking_id}/link-receipt', response_model=FyrstReceiptLinkActionResponse)
async def link_fyrst_receipt_route(
    booking_id: str,
    body: FyrstReceiptLinkRequest,
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> FyrstReceiptLinkActionResponse:
    try:
        result = await link_fyrst_missing_receipt(
            v2_db,
            booking_id=booking_id,
            receipt_id=body.receipt_id,
            confirmed=body.confirmed,
        )
    except ValueError as exc:
        await v2_db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return FyrstReceiptLinkActionResponse(**result.__dict__)


@router.post('/tax-package/fyrst-receipt-tasks/bulk-cancel', response_model=FyrstReceiptTaskBulkStatusActionResponse)
async def bulk_cancel_fyrst_receipt_tasks_route(
    body: FyrstReceiptTaskBulkCancelRequest,
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> FyrstReceiptTaskBulkStatusActionResponse:
    try:
        result = await cancel_fyrst_receipt_tasks_bulk(
            v2_db,
            task_ids=body.task_ids,
            reason=body.reason,
            confirmed=body.confirmed,
        )
    except ValueError as exc:
        await v2_db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return FyrstReceiptTaskBulkStatusActionResponse(**result.__dict__)


@router.post('/tax-package/fyrst-receipt-tasks/{task_id}/cancel', response_model=FyrstReceiptTaskStatusActionResponse)
async def cancel_fyrst_receipt_task_route(
    task_id: str,
    body: FyrstReceiptTaskCancelRequest,
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> FyrstReceiptTaskStatusActionResponse:
    try:
        result = await cancel_fyrst_receipt_task(
            v2_db,
            task_id=task_id,
            reason=body.reason,
            confirmed=body.confirmed,
        )
    except ValueError as exc:
        await v2_db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return FyrstReceiptTaskStatusActionResponse(**result.__dict__)


@router.post('/tax-package/fyrst-receipt-tasks/{task_id}/reopen', response_model=FyrstReceiptTaskStatusActionResponse)
async def reopen_fyrst_receipt_task_route(
    task_id: str,
    body: FyrstReceiptTaskReopenRequest,
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> FyrstReceiptTaskStatusActionResponse:
    try:
        result = await reopen_fyrst_receipt_task(
            v2_db,
            task_id=task_id,
            reason=body.reason,
            confirmed=body.confirmed,
        )
    except ValueError as exc:
        await v2_db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return FyrstReceiptTaskStatusActionResponse(**result.__dict__)


@router.post('/tax-package/fyrst-matching/{booking_id}/ignore', response_model=FyrstMatchActionResponse)
async def ignore_fyrst_booking_route(
    booking_id: str,
    body: FyrstIgnoreRequest,
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> FyrstMatchActionResponse:
    try:
        result = await ignore_fyrst_booking(
            v2_db,
            booking_id=booking_id,
            reason=body.reason,
            confirmed=body.confirmed,
        )
    except ValueError as exc:
        await v2_db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return FyrstMatchActionResponse(**result.__dict__)


@router.post('/tax-package/fyrst-matching/{booking_id}/undo', response_model=FyrstMatchActionResponse)
async def undo_fyrst_booking_route(
    booking_id: str,
    body: FyrstUndoRequest,
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> FyrstMatchActionResponse:
    try:
        result = await undo_fyrst_booking_match(
            v2_db,
            booking_id=booking_id,
            confirmed=body.confirmed,
        )
    except ValueError as exc:
        await v2_db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return FyrstMatchActionResponse(**result.__dict__)
