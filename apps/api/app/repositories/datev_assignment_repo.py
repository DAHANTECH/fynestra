"""Persistence for the Belege DATEV-Zuordnung worklist."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
import json
from typing import Optional
import uuid

import aiosqlite

_VALID_FILE_ROLES = {'bank', 'receipts'}
_VALID_FILE_STATUS = {'registered', 'parsed', 'invalid'}
_VALID_WORK_ITEM_STATUS = {'zuordnen', 'pruefen', 'fehlt', 'erledigt', 'privat', 'einnahme', 'intern'}
_VALID_FEEDBACK_STATUS = {
    'offen',
    'erledigt',
    'belegnummer_stimmt',
    'belegnummer_falsch',
    'beleg_vorhanden',
    'beleg_fehlt',
}


@dataclass(frozen=True)
class DatevAssignmentSourceFileInput:
    role: str
    filename: str
    file_sha256: Optional[str] = None
    size_bytes: Optional[int] = None
    row_count: int = 0
    status: str = 'registered'
    error_message: Optional[str] = None


@dataclass(frozen=True)
class DatevAssignmentRunInput:
    title: Optional[str] = None
    period_start: Optional[str] = None
    period_end: Optional[str] = None
    note: Optional[str] = None
    source_files: tuple[DatevAssignmentSourceFileInput, ...] = ()


@dataclass(frozen=True)
class DatevAssignmentSourceFile:
    id: str
    run_id: str
    role: str
    filename: str
    file_sha256: Optional[str]
    size_bytes: Optional[int]
    row_count: int
    status: str
    error_message: Optional[str]
    created_at: str


@dataclass(frozen=True)
class DatevAssignmentRunSummary:
    id: str
    title: Optional[str]
    status: str
    period_start: Optional[str]
    period_end: Optional[str]
    note: Optional[str]
    source_file_count: int
    bank_row_count: int
    receipt_row_count: int
    work_item_count: int
    feedback_count: int
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class DatevAssignmentRunDetail:
    run: DatevAssignmentRunSummary
    source_files: list[DatevAssignmentSourceFile]


@dataclass(frozen=True)
class DatevAssignmentWorkItem:
    id: str
    run_id: str
    bank_row_key: str
    bank_row_no: int
    booking_date: Optional[str]
    bank_amount: Optional[float]
    counterparty: str
    purpose: str
    status: str
    stored_status: str
    confidence: int
    provider_name: str
    datev_search_term: str
    receipt_row_key: Optional[str]
    receipt_row_no: Optional[int]
    receipt_amount: Optional[float]
    amount_delta: Optional[float]
    note: str
    feedback_status: Optional[str]
    corrected_invoice_number: Optional[str]
    feedback_note: Optional[str]
    feedback_updated_at: Optional[str]


@dataclass(frozen=True)
class DatevAssignmentRunWorklistDetail:
    run: DatevAssignmentRunSummary
    source_files: list[DatevAssignmentSourceFile]
    work_items: list[DatevAssignmentWorkItem]
    invalid_bank_row_count: int
    invalid_receipt_row_count: int


def _new_id(prefix: str) -> str:
    return '{}-{}'.format(prefix, uuid.uuid4().hex[:12])


def _normalize_text(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None


def _validate_optional_date(name: str, value: Optional[str]) -> None:
    if value is None:
        return
    try:
        parsed = date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError('{} ist kein gueltiges ISO-Datum.'.format(name)) from exc
    if parsed.isoformat() != value:
        raise ValueError('{} ist kein gueltiges ISO-Datum.'.format(name))


def _validate_optional_sha256(file_sha256: Optional[str]) -> None:
    if file_sha256 is None:
        return
    if len(file_sha256) != 64 or any(char not in '0123456789abcdef' for char in file_sha256):
        raise ValueError('file_sha256 ist kein gueltiger SHA-256-Hash.')


def _validate_source_file(file: DatevAssignmentSourceFileInput) -> None:
    if file.role not in _VALID_FILE_ROLES:
        raise ValueError('DATEV-Quelldatei-Rolle ist ungueltig.')
    if file.status not in _VALID_FILE_STATUS:
        raise ValueError('DATEV-Quelldatei-Status ist ungueltig.')
    if not _normalize_text(file.filename):
        raise ValueError('DATEV-Quelldatei braucht einen Dateinamen.')
    _validate_optional_sha256(file.file_sha256)
    if file.size_bytes is not None and file.size_bytes < 0:
        raise ValueError('size_bytes darf nicht negativ sein.')
    if file.row_count < 0:
        raise ValueError('row_count darf nicht negativ sein.')


def _stored_work_item_status(status: str) -> str:
    if status in _VALID_WORK_ITEM_STATUS:
        return status
    return 'pruefen'


def _validate_feedback_status(feedback_status: str) -> None:
    if feedback_status not in _VALID_FEEDBACK_STATUS:
        raise ValueError('DATEV-Zuordnungsfeedback-Status ist ungueltig.')


def _summary_from_row(row: aiosqlite.Row) -> DatevAssignmentRunSummary:
    return DatevAssignmentRunSummary(
        id=str(row['id']),
        title=row['title'],
        status=str(row['status']),
        period_start=row['period_start'],
        period_end=row['period_end'],
        note=row['note'],
        source_file_count=int(row['source_file_count']),
        bank_row_count=int(row['bank_row_count']),
        receipt_row_count=int(row['receipt_row_count']),
        work_item_count=int(row['work_item_count']),
        feedback_count=int(row['feedback_count']),
        created_at=str(row['created_at']),
        updated_at=str(row['updated_at']),
    )


def _source_file_from_row(row: aiosqlite.Row) -> DatevAssignmentSourceFile:
    return DatevAssignmentSourceFile(
        id=str(row['id']),
        run_id=str(row['run_id']),
        role=str(row['role']),
        filename=str(row['filename']),
        file_sha256=row['file_sha256'],
        size_bytes=row['size_bytes'],
        row_count=int(row['row_count']),
        status=str(row['status']),
        error_message=row['error_message'],
        created_at=str(row['created_at']),
    )


def _work_item_from_row(row: aiosqlite.Row) -> DatevAssignmentWorkItem:
    suggested_status = row['suggested_status'] or row['status']
    return DatevAssignmentWorkItem(
        id=str(row['id']),
        run_id=str(row['run_id']),
        bank_row_key=str(row['bank_row_key']),
        bank_row_no=int(row['bank_row_no']),
        booking_date=row['booking_date'],
        bank_amount=row['bank_amount'],
        counterparty=row['counterparty'] or '',
        purpose=row['purpose'] or '',
        status=str(suggested_status),
        stored_status=str(row['status']),
        confidence=int(row['confidence'] or 0),
        provider_name=row['provider_name'] or '',
        datev_search_term=row['datev_search_term'] or '',
        receipt_row_key=row['receipt_row_key'],
        receipt_row_no=row['receipt_row_no'],
        receipt_amount=row['receipt_amount'],
        amount_delta=row['amount_delta'],
        note=row['note'] or '',
        feedback_status=row['feedback_status'],
        corrected_invoice_number=row['corrected_invoice_number'],
        feedback_note=row['feedback_note'],
        feedback_updated_at=row['feedback_updated_at'],
    )


_RUN_SUMMARY_SQL = """
SELECT
    r.id,
    r.title,
    r.status,
    r.period_start,
    r.period_end,
    r.note,
    r.created_at,
    r.updated_at,
    (SELECT COUNT(*) FROM document_datev_assignment_source_file sf WHERE sf.run_id = r.id) AS source_file_count,
    (SELECT COUNT(*) FROM document_datev_assignment_bank_row br WHERE br.run_id = r.id) AS bank_row_count,
    (SELECT COUNT(*) FROM document_datev_assignment_receipt_row rr WHERE rr.run_id = r.id) AS receipt_row_count,
    (SELECT COUNT(*) FROM document_datev_assignment_work_item wi WHERE wi.run_id = r.id) AS work_item_count,
    (SELECT COUNT(*) FROM document_datev_assignment_feedback fb WHERE fb.run_id = r.id) AS feedback_count
FROM document_datev_assignment_run r
"""


async def create_datev_assignment_run(
    db: aiosqlite.Connection,
    data: DatevAssignmentRunInput,
) -> DatevAssignmentRunDetail:
    _validate_optional_date('period_start', data.period_start)
    _validate_optional_date('period_end', data.period_end)
    if data.period_start and data.period_end and data.period_start > data.period_end:
        raise ValueError('period_start darf nicht nach period_end liegen.')

    seen_roles: set[str] = set()
    for source_file in data.source_files:
        _validate_source_file(source_file)
        if source_file.role in seen_roles:
            raise ValueError('Pro DATEV-Importlauf ist jede Quelldatei-Rolle nur einmal erlaubt.')
        seen_roles.add(source_file.role)

    run_id = _new_id('dar')
    await db.execute(
        """
        INSERT INTO document_datev_assignment_run
            (id, title, period_start, period_end, note)
        VALUES (?, ?, ?, ?, ?)
        """,
        (
            run_id,
            _normalize_text(data.title),
            data.period_start,
            data.period_end,
            _normalize_text(data.note),
        ),
    )
    for source_file in data.source_files:
        await db.execute(
            """
            INSERT INTO document_datev_assignment_source_file (
                id, run_id, role, filename, file_sha256, size_bytes, row_count, status, error_message
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                _new_id('dasf'),
                run_id,
                source_file.role,
                _normalize_text(source_file.filename),
                source_file.file_sha256,
                source_file.size_bytes,
                source_file.row_count,
                source_file.status,
                _normalize_text(source_file.error_message),
            ),
        )
    detail = await fetch_datev_assignment_run(db, run_id)
    if detail is None:
        raise RuntimeError('DATEV-Zuordnungs-Importlauf konnte nicht gelesen werden.')
    return detail


async def create_datev_assignment_worklist_run(
    db: aiosqlite.Connection,
    data: DatevAssignmentRunInput,
    *,
    bank_csv,
    receipt_csv,
    match_preview,
) -> DatevAssignmentRunWorklistDetail:
    source_files = (
        DatevAssignmentSourceFileInput(
            role='bank',
            filename=data.source_files[0].filename if data.source_files else 'datev-kontobewegungen.csv',
            file_sha256=bank_csv.file_sha256,
            row_count=bank_csv.row_count,
            status='parsed',
        ),
        DatevAssignmentSourceFileInput(
            role='receipts',
            filename=data.source_files[1].filename if len(data.source_files) > 1 else 'datev-belege.csv',
            file_sha256=receipt_csv.file_sha256,
            row_count=receipt_csv.row_count,
            status='parsed',
        ),
    )
    detail = await create_datev_assignment_run(
        db,
        DatevAssignmentRunInput(
            title=data.title,
            period_start=data.period_start,
            period_end=data.period_end,
            note=data.note,
            source_files=source_files,
        ),
    )
    run_id = detail.run.id
    source_file_by_role = {source_file.role: source_file.id for source_file in detail.source_files}

    bank_row_id_by_key: dict[str, str] = {}
    for row in bank_csv.bank_rows:
        row_id = _new_id('dabr')
        bank_row_id_by_key[row.row_key] = row_id
        await db.execute(
            """
            INSERT INTO document_datev_assignment_bank_row (
                id, run_id, source_file_id, row_no, booking_date, amount, currency,
                counterparty, purpose, datev_document_count, datev_checked, row_key, raw_json, error_message
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                row_id,
                run_id,
                source_file_by_role.get('bank'),
                row.row_no,
                row.booking_date,
                row.amount,
                row.currency,
                row.counterparty,
                row.purpose,
                row.datev_document_count,
                None if row.datev_checked is None else int(row.datev_checked),
                row.row_key,
                json.dumps(row.raw, ensure_ascii=False, sort_keys=True),
                row.error_message,
            ),
        )

    receipt_row_id_by_key: dict[str, str] = {}
    for row in receipt_csv.receipt_rows:
        row_id = _new_id('darr')
        receipt_row_id_by_key[row.row_key] = row_id
        await db.execute(
            """
            INSERT INTO document_datev_assignment_receipt_row (
                id, run_id, source_file_id, row_no, document_date, gross_amount,
                currency, document_type, vendor_name, invoice_number,
                datev_document_id, row_key, raw_json, error_message
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                row_id,
                run_id,
                source_file_by_role.get('receipts'),
                row.row_no,
                row.document_date,
                row.gross_amount,
                row.currency,
                row.document_type,
                row.vendor_name,
                row.invoice_number,
                row.datev_document_id,
                row.row_key,
                json.dumps(row.raw, ensure_ascii=False, sort_keys=True),
                row.error_message,
            ),
        )

    persisted_bank_row_keys: set[str] = set()
    for item in match_preview.items:
        stored_status = _stored_work_item_status(item.status)
        persisted_bank_row_keys.add(item.bank_row_key)
        await db.execute(
            """
            INSERT INTO document_datev_assignment_work_item (
                id, run_id, bank_row_id, receipt_row_id, status, suggested_status,
                confidence, provider_name, datev_search_term, amount_delta, note
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                _new_id('dawi'),
                run_id,
                bank_row_id_by_key.get(item.bank_row_key),
                receipt_row_id_by_key.get(item.receipt_row_key) if item.receipt_row_key else None,
                stored_status,
                item.status,
                item.confidence,
                item.provider_name,
                item.datev_search_term,
                item.amount_delta,
                item.note,
            ),
        )

    for row in bank_csv.bank_rows:
        if row.row_key in persisted_bank_row_keys:
            continue
        await db.execute(
            """
            INSERT INTO document_datev_assignment_work_item (
                id, run_id, bank_row_id, receipt_row_id, status, suggested_status,
                confidence, provider_name, datev_search_term, amount_delta, note
            ) VALUES (?, ?, ?, NULL, 'pruefen', 'pruefen', 0, ?, '', NULL, ?)
            """,
            (
                _new_id('dawi'),
                run_id,
                bank_row_id_by_key.get(row.row_key),
                row.counterparty,
                'Kontobewegung liegt ausserhalb der automatischen Preview-Grenze und muss manuell geprueft werden.',
            ),
        )

    persisted = await fetch_datev_assignment_worklist_run(db, run_id)
    if persisted is None:
        raise RuntimeError('Persistierte DATEV-Zuordnungs-Arbeitsliste konnte nicht gelesen werden.')
    return persisted


async def list_datev_assignment_runs(
    db: aiosqlite.Connection,
    *,
    limit: int = 25,
) -> list[DatevAssignmentRunSummary]:
    db.row_factory = aiosqlite.Row
    if limit < 1 or limit > 100:
        raise ValueError('limit muss zwischen 1 und 100 liegen.')
    rows = await (await db.execute(
        _RUN_SUMMARY_SQL + ' ORDER BY r.created_at DESC, r.id DESC LIMIT ?',
        (limit,),
    )).fetchall()
    return [_summary_from_row(row) for row in rows]


async def fetch_datev_assignment_run(
    db: aiosqlite.Connection,
    run_id: str,
) -> Optional[DatevAssignmentRunDetail]:
    db.row_factory = aiosqlite.Row
    summary_row = await (await db.execute(
        _RUN_SUMMARY_SQL + ' WHERE r.id = ?',
        (run_id,),
    )).fetchone()
    if summary_row is None:
        return None
    source_rows = await (await db.execute(
        """
        SELECT *
        FROM document_datev_assignment_source_file
        WHERE run_id = ?
        ORDER BY CASE role WHEN 'bank' THEN 0 ELSE 1 END, created_at, id
        """,
        (run_id,),
    )).fetchall()
    return DatevAssignmentRunDetail(
        run=_summary_from_row(summary_row),
        source_files=[_source_file_from_row(row) for row in source_rows],
    )


async def fetch_datev_assignment_worklist_run(
    db: aiosqlite.Connection,
    run_id: str,
) -> Optional[DatevAssignmentRunWorklistDetail]:
    detail = await fetch_datev_assignment_run(db, run_id)
    if detail is None:
        return None
    work_items = await list_datev_assignment_work_items(db, run_id)
    invalid_bank_row = await (await db.execute(
        """
        SELECT COUNT(*) AS count
        FROM document_datev_assignment_bank_row
        WHERE run_id = ? AND error_message IS NOT NULL
        """,
        (run_id,),
    )).fetchone()
    invalid_receipt_row = await (await db.execute(
        """
        SELECT COUNT(*) AS count
        FROM document_datev_assignment_receipt_row
        WHERE run_id = ? AND error_message IS NOT NULL
        """,
        (run_id,),
    )).fetchone()
    return DatevAssignmentRunWorklistDetail(
        run=detail.run,
        source_files=detail.source_files,
        work_items=work_items,
        invalid_bank_row_count=int(invalid_bank_row['count']),
        invalid_receipt_row_count=int(invalid_receipt_row['count']),
    )


async def list_datev_assignment_work_items(
    db: aiosqlite.Connection,
    run_id: str,
) -> list[DatevAssignmentWorkItem]:
    db.row_factory = aiosqlite.Row
    rows = await (await db.execute(
        """
        SELECT
            wi.id,
            wi.run_id,
            wi.status,
            wi.suggested_status,
            wi.confidence,
            wi.provider_name,
            wi.datev_search_term,
            wi.amount_delta,
            wi.note,
            br.row_key AS bank_row_key,
            br.row_no AS bank_row_no,
            br.booking_date,
            br.amount AS bank_amount,
            br.counterparty,
            br.purpose,
            rr.row_key AS receipt_row_key,
            rr.row_no AS receipt_row_no,
            rr.gross_amount AS receipt_amount,
            fb.feedback_status,
            fb.corrected_invoice_number,
            fb.note AS feedback_note,
            fb.updated_at AS feedback_updated_at
        FROM document_datev_assignment_work_item wi
        LEFT JOIN document_datev_assignment_bank_row br ON br.id = wi.bank_row_id
        LEFT JOIN document_datev_assignment_receipt_row rr ON rr.id = wi.receipt_row_id
        LEFT JOIN document_datev_assignment_feedback fb ON fb.work_item_id = wi.id
        WHERE wi.run_id = ?
        ORDER BY COALESCE(br.row_no, 999999), wi.created_at, wi.id
        """,
        (run_id,),
    )).fetchall()
    return [_work_item_from_row(row) for row in rows]


async def upsert_datev_assignment_feedback(
    db: aiosqlite.Connection,
    *,
    work_item_id: str,
    feedback_status: str,
    corrected_invoice_number: Optional[str] = None,
    note: Optional[str] = None,
    actor: str = 'user',
) -> DatevAssignmentWorkItem:
    _validate_feedback_status(feedback_status)
    db.row_factory = aiosqlite.Row
    work_item_row = await (await db.execute(
        """
        SELECT id, run_id
        FROM document_datev_assignment_work_item
        WHERE id = ?
        """,
        (work_item_id,),
    )).fetchone()
    if work_item_row is None:
        raise LookupError('DATEV-Zuordnungsposition nicht gefunden.')

    await db.execute(
        """
        INSERT INTO document_datev_assignment_feedback (
            id, run_id, work_item_id, feedback_status, corrected_invoice_number, note, actor
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(work_item_id) DO UPDATE SET
            feedback_status = excluded.feedback_status,
            corrected_invoice_number = excluded.corrected_invoice_number,
            note = excluded.note,
            actor = excluded.actor,
            updated_at = datetime('now')
        """,
        (
            _new_id('dafb'),
            str(work_item_row['run_id']),
            work_item_id,
            feedback_status,
            _normalize_text(corrected_invoice_number),
            _normalize_text(note),
            _normalize_text(actor) or 'user',
        ),
    )
    work_items = await list_datev_assignment_work_items(db, str(work_item_row['run_id']))
    for item in work_items:
        if item.id == work_item_id:
            return item
    raise RuntimeError('Aktualisierte DATEV-Zuordnungsposition konnte nicht gelesen werden.')
