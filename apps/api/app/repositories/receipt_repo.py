"""
Receipt-Repository: Liest und schreibt receipt-Daten in fynestra_v2.db.

Phase 5D: receipt.vendor_id hat echten FK auf vendor(id) ON DELETE RESTRICT
Goal 2 Belegzentrale: optionaler booking_id-Kontext verknuepft den neuen Receipt
atomar mit bank_transaction -> expense, falls diese Kette bereits echt existiert.
Goal 9 Import-Review: pending/verified-Receipts koennen mit echtem Dateipfad,
Inbox-Herkunft und Booking-Kontext als operative Queue bearbeitet werden.

Nicht implementiert:
- neue Expense-Erzeugung fuer ungematchte Bankbuchungen
- Status linked manuell setzen (linked entsteht nur durch echte Expense-Verknuepfung)
"""
import hashlib
import uuid
from pathlib import Path
import aiosqlite
from typing import List, Optional
from dataclasses import dataclass
from string import hexdigits

from app.repositories.audit_repo import append_audit

# Intentionally no _DATE_PATTERN regex — semantische Validierung via strptime
# (regex-only wuerde 9999-99-99 akzeptieren)
from datetime import datetime as _datetime

_VALID_DOCUMENT_TYPES = {'rechnungseingang', 'rechnungsausgang', 'sonstige', 'kasse'}


@dataclass
class ReceiptResult:
    id: str
    vendor_id: Optional[str]
    document_type: Optional[str]
    file_path: Optional[str]
    mime_type: Optional[str]
    vendor_name: Optional[str]
    invoice_number: Optional[str]
    document_date: Optional[str]
    gross_amount: Optional[float]
    vat_amount: Optional[float]
    file_sha256: Optional[str]
    source_external_id: Optional[str]
    status: str
    notes: Optional[str]
    created_at: str
    linked_expense_id: Optional[str] = None
    linked_booking_id: Optional[str] = None
    linked_booking_date: Optional[str] = None
    linked_booking_counterparty: Optional[str] = None
    linked_booking_purpose: Optional[str] = None
    linked_booking_amount: Optional[float] = None
    linked_booking_status: Optional[str] = None
    booking_link_status: Optional[str] = None


@dataclass
class ReceiptCreateInput:
    vendor_id: Optional[str] = None
    document_type: Optional[str] = None
    file_path: Optional[str] = None
    mime_type: Optional[str] = None
    file_sha256: Optional[str] = None
    source_external_id: Optional[str] = None
    document_date: Optional[str] = None
    invoice_number: Optional[str] = None
    gross_amount: Optional[float] = None
    vat_amount: Optional[float] = None
    notes: Optional[str] = None
    booking_id: Optional[str] = None


_UNSET = object()


@dataclass
class ReceiptDuplicateResult:
    id: str
    file_sha256: Optional[str]
    source_external_id: Optional[str]
    file_path: Optional[str]


@dataclass
class ReceiptUpdateInput:
    vendor_id: object = _UNSET
    document_type: object = _UNSET
    document_date: object = _UNSET
    invoice_number: object = _UNSET
    gross_amount: object = _UNSET
    vat_amount: object = _UNSET
    notes: object = _UNSET
    status: object = _UNSET
    rename_filename: object = _UNSET


_RECEIPT_SELECT_SQL = """
    SELECT
        r.*,
        v.name AS vendor_name,
        e.id AS linked_expense_id,
        bt.id AS linked_booking_id,
        bt.date AS linked_booking_date,
        bt.counterparty AS linked_booking_counterparty,
        bt.purpose AS linked_booking_purpose,
        bt.amount AS linked_booking_amount,
        bt.status AS linked_booking_status
    FROM receipt r
    LEFT JOIN vendor v ON v.id = r.vendor_id
    LEFT JOIN expense e ON e.receipt_id = r.id
    LEFT JOIN bank_transaction bt ON bt.id = (
        SELECT bt2.id
        FROM bank_transaction bt2
        WHERE bt2.expense_id = e.id
          AND bt2.status = 'matched'
        ORDER BY bt2.date DESC, bt2.id DESC
        LIMIT 1
    )
"""

RECEIPT_INBOX_NOTES_PREFIX = 'Inbox-Upload aus Belegzentrale. Originalpfad: '
RECEIPT_SOURCE_IMPORT_PREFIX = 'Quellenimport aus Belegsuche.'


@dataclass(frozen=True)
class ReceiptNoteContext:
    source: Optional[str] = None
    original_path: Optional[str] = None
    external_id: Optional[str] = None
    review_receipt_id: Optional[str] = None


def _to_result(r: aiosqlite.Row, booking_link_status: Optional[str] = None) -> ReceiptResult:
    keys = set(r.keys())
    return ReceiptResult(
        id=str(r['id']),
        vendor_id=r['vendor_id'],
        document_type=r['document_type'] if 'document_type' in keys else None,
        file_path=r['file_path'],
        mime_type=r['mime_type'],
        vendor_name=r['vendor_name'] if 'vendor_name' in keys else None,
        invoice_number=r['invoice_number'],
        document_date=r['document_date'],
        gross_amount=float(r['gross_amount']) if r['gross_amount'] is not None else None,
        vat_amount=float(r['vat_amount']) if r['vat_amount'] is not None else None,
        file_sha256=r['file_sha256'] if 'file_sha256' in keys else None,
        source_external_id=r['source_external_id'] if 'source_external_id' in keys else None,
        status=str(r['status']),
        notes=r['notes'],
        created_at=str(r['created_at']),
        linked_expense_id=r['linked_expense_id'] if 'linked_expense_id' in keys else None,
        linked_booking_id=r['linked_booking_id'] if 'linked_booking_id' in keys else None,
        linked_booking_date=r['linked_booking_date'] if 'linked_booking_date' in keys else None,
        linked_booking_counterparty=r['linked_booking_counterparty'] if 'linked_booking_counterparty' in keys else None,
        linked_booking_purpose=r['linked_booking_purpose'] if 'linked_booking_purpose' in keys else None,
        linked_booking_amount=float(r['linked_booking_amount']) if 'linked_booking_amount' in keys and r['linked_booking_amount'] is not None else None,
        linked_booking_status=r['linked_booking_status'] if 'linked_booking_status' in keys else None,
        booking_link_status=booking_link_status,
    )


async def _fetch_booking(db: aiosqlite.Connection, booking_id: str) -> aiosqlite.Row:
    db.row_factory = aiosqlite.Row
    row = await (await db.execute(
        """
        SELECT id, status, vendor_id, expense_id, source_file
        FROM bank_transaction
        WHERE id = ?
        """,
        (booking_id,),
    )).fetchone()
    if row is None:
        raise ValueError('Kontobewegung nicht gefunden.')
    return row


async def _fetch_expense(db: aiosqlite.Connection, expense_id: str) -> aiosqlite.Row:
    db.row_factory = aiosqlite.Row
    row = await (await db.execute(
        'SELECT * FROM expense WHERE id = ?',
        (expense_id,),
    )).fetchone()
    if row is None:
        raise ValueError('Expense nicht gefunden.')
    return row


async def _fetch_receipt(db: aiosqlite.Connection, receipt_id: str) -> aiosqlite.Row:
    db.row_factory = aiosqlite.Row
    row = await (await db.execute(
        'SELECT * FROM receipt WHERE id = ?',
        (receipt_id,),
    )).fetchone()
    if row is None:
        raise ValueError('Receipt nicht gefunden.')
    return row


async def _fetch_receipt_with_context(db: aiosqlite.Connection, receipt_id: str) -> aiosqlite.Row:
    db.row_factory = aiosqlite.Row
    row = await (await db.execute(
        '{} WHERE r.id = ?'.format(_RECEIPT_SELECT_SQL),
        (receipt_id,),
    )).fetchone()
    if row is None:
        raise ValueError('Receipt nicht gefunden.')
    return row


async def _receipt_exists(db: aiosqlite.Connection, receipt_id: Optional[str]) -> bool:
    if not receipt_id:
        return False
    row = await (await db.execute(
        'SELECT 1 FROM receipt WHERE id = ?',
        (receipt_id,),
    )).fetchone()
    return row is not None


async def _now_sqlite(db: aiosqlite.Connection) -> str:
    row = await (await db.execute("SELECT datetime('now') AS ts")).fetchone()
    return str(row['ts'])


def _normalize_optional_text(value: object) -> Optional[str]:
    if value is _UNSET:
        raise ValueError('UNSET darf hier nicht normalisiert werden.')
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _normalize_document_type(value: object) -> Optional[str]:
    document_type = _normalize_optional_text(value)
    if document_type is None:
        return None
    if document_type not in _VALID_DOCUMENT_TYPES:
        raise ValueError('document_type ist ungueltig. Erlaubt: {}'.format(sorted(_VALID_DOCUMENT_TYPES)))
    return document_type


def _validate_sha256(file_sha256: Optional[str]) -> Optional[str]:
    if file_sha256 is None:
        return None
    normalized = file_sha256.strip().lower()
    if len(normalized) != 64 or any(char not in hexdigits.lower() for char in normalized):
        raise ValueError('file_sha256 ist kein gueltiger SHA-256-Hash.')
    return normalized


def _validate_source_external_id(source_external_id: Optional[str]) -> Optional[str]:
    if source_external_id is None:
        return None
    normalized = source_external_id.strip()
    if not normalized:
        return None
    if '\n' in normalized or '\r' in normalized:
        raise ValueError('source_external_id darf keine Zeilenumbrueche enthalten.')
    return normalized[:240]


def _hash_existing_receipt_file(file_path: Optional[str]) -> Optional[str]:
    if not file_path:
        return None
    path = Path(file_path)
    try:
        if not path.is_file():
            return None
        hasher = hashlib.sha256()
        with path.open('rb') as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b''):
                hasher.update(chunk)
        return hasher.hexdigest()
    except OSError:
        return None


def _receipt_audit_snapshot(row: aiosqlite.Row) -> dict[str, object]:
    return {
        'id': str(row['id']),
        'vendor_id': row['vendor_id'],
        'document_type': row['document_type'] if 'document_type' in row.keys() else None,
        'file_path': row['file_path'],
        'mime_type': row['mime_type'],
        'invoice_number': row['invoice_number'],
        'document_date': row['document_date'],
        'gross_amount': float(row['gross_amount']) if row['gross_amount'] is not None else None,
        'vat_amount': float(row['vat_amount']) if row['vat_amount'] is not None else None,
        'file_sha256': row['file_sha256'] if 'file_sha256' in row.keys() else None,
        'source_external_id': row['source_external_id'] if 'source_external_id' in row.keys() else None,
        'status': str(row['status']),
        'notes': row['notes'],
        'updated_at': str(row['updated_at']),
    }


def split_receipt_notes(notes: Optional[str]) -> tuple[Optional[str], Optional[str]]:
    context, user_notes = split_receipt_note_context(notes)
    return context.original_path if context else None, user_notes


def split_receipt_note_context(notes: Optional[str]) -> tuple[Optional[ReceiptNoteContext], Optional[str]]:
    if not notes:
        return None, None
    if notes.startswith(RECEIPT_INBOX_NOTES_PREFIX):
        remainder = notes[len(RECEIPT_INBOX_NOTES_PREFIX):]
        original_path_raw, separator, tail = remainder.partition('\n')
        original_path = original_path_raw.strip() or None
        user_notes = tail.lstrip() if separator else ''
        cleaned_notes = user_notes.strip() or None
        return ReceiptNoteContext(source='receipt_inbox', original_path=original_path), cleaned_notes
    if not notes.startswith(RECEIPT_SOURCE_IMPORT_PREFIX):
        return None, notes

    header, separator, tail = notes.partition('\n\n')
    metadata: dict[str, str] = {}
    for line in header.splitlines()[1:]:
        key, has_sep, value = line.partition(':')
        if not has_sep:
            continue
        metadata[key.strip().lower()] = value.strip()
    context = ReceiptNoteContext(
        source=metadata.get('quelle') or None,
        original_path=metadata.get('originalpfad') or None,
        external_id=metadata.get('externe-id') or None,
        review_receipt_id=metadata.get('review-receipt') or None,
    )
    cleaned_notes = tail.strip() or None if separator else None
    return context, cleaned_notes


def compose_receipt_notes(original_path: Optional[str], user_notes: Optional[str]) -> Optional[str]:
    if not original_path:
        return user_notes

    parts = ['{}{}'.format(RECEIPT_INBOX_NOTES_PREFIX, original_path)]
    if user_notes:
        parts.append(user_notes)
    return '\n\n'.join(parts)


def compose_receipt_note_context(context: Optional[ReceiptNoteContext], user_notes: Optional[str]) -> Optional[str]:
    if not context or not context.source:
        return user_notes
    if context.source == 'receipt_inbox':
        return compose_receipt_notes(context.original_path, user_notes)

    parts = [RECEIPT_SOURCE_IMPORT_PREFIX]
    parts.append('Quelle: {}'.format(context.source))
    if context.original_path:
        parts.append('Originalpfad: {}'.format(context.original_path))
    if context.external_id:
        parts.append('Externe-ID: {}'.format(context.external_id))
    if context.review_receipt_id:
        parts.append('Review-Receipt: {}'.format(context.review_receipt_id))
    header = '\n'.join(parts)
    if user_notes:
        return '{}\n\n{}'.format(header, user_notes)
    return header


def _build_rename_target(current_path: Path, requested_name: str) -> Path:
    candidate_name = requested_name.strip()
    if not candidate_name:
        raise ValueError('Bitte einen Dateinamen angeben.')
    if candidate_name in {'.', '..'} or '/' in candidate_name or '\\' in candidate_name:
        raise ValueError('Dateiname darf keine Ordnerpfade enthalten.')

    current_suffix = current_path.suffix
    requested_path = Path(candidate_name)
    requested_suffix = requested_path.suffix
    if requested_suffix:
        if current_suffix and requested_suffix.lower() != current_suffix.lower():
            raise ValueError('Dateiendung darf nicht geaendert werden.')
        final_name = requested_path.name
    else:
        final_name = '{}{}'.format(candidate_name, current_suffix)

    target = current_path.with_name(final_name)
    if target == current_path:
        return target

    stem = target.stem
    suffix = target.suffix
    counter = 2
    while target.exists():
        target = current_path.with_name('{}-{}{}'.format(stem, counter, suffix))
        counter += 1
    return target


async def _insert_receipt(db: aiosqlite.Connection, data: ReceiptCreateInput) -> str:
    rid = 'r-{}'.format(uuid.uuid4().hex[:12])
    await db.execute(
        '''INSERT INTO receipt
           (id, vendor_id, document_type, file_path, mime_type, invoice_number, document_date,
            gross_amount, vat_amount, file_sha256, source_external_id, status, notes)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?)''',
        (
            rid,
            data.vendor_id,
            data.document_type,
            data.file_path,
            data.mime_type,
            data.invoice_number,
            data.document_date,
            data.gross_amount,
            data.vat_amount,
            data.file_sha256,
            data.source_external_id,
            data.notes,
        ),
    )
    return rid


async def _link_receipt_to_booking_expense(
    db: aiosqlite.Connection,
    *,
    booking: aiosqlite.Row,
    receipt_id: str,
) -> str:
    if booking['status'] != 'matched' or not booking['expense_id']:
        return 'not_linked_no_expense'

    expense = await _fetch_expense(db, str(booking['expense_id']))
    if await _receipt_exists(db, expense['receipt_id']):
        raise ValueError('Diese Expense hat bereits einen Receipt-Link.')

    receipt = await _fetch_receipt(db, receipt_id)
    if receipt['vendor_id'] is not None and receipt['vendor_id'] != expense['vendor_id']:
        raise ValueError('Receipt gehoert zu einem anderen Lieferanten.')

    receipt_linked_elsewhere = await (await db.execute(
        'SELECT id FROM expense WHERE receipt_id = ? AND id <> ? LIMIT 1',
        (receipt_id, expense['id']),
    )).fetchone()
    if receipt_linked_elsewhere:
        raise ValueError('Receipt ist bereits mit einer anderen Expense verknuepft.')

    changed_at = await _now_sqlite(db)
    expense_before = {
        'id': expense['id'],
        'receipt_id': expense['receipt_id'],
    }
    receipt_before = {
        'id': receipt['id'],
        'status': receipt['status'],
        'vendor_id': receipt['vendor_id'],
        'updated_at': receipt['updated_at'],
    }
    receipt_after_vendor_id = receipt['vendor_id'] or expense['vendor_id']

    cursor = await db.execute(
        'UPDATE expense SET receipt_id = ? WHERE id = ? AND receipt_id IS NULL',
        (receipt_id, expense['id']),
    )
    if cursor.rowcount != 1:
        raise ValueError('Diese Expense hat bereits einen Receipt-Link.')
    await db.execute(
        """
        UPDATE receipt
        SET status = 'linked',
            vendor_id = COALESCE(vendor_id, ?),
            updated_at = ?
        WHERE id = ?
        """,
        (expense['vendor_id'], changed_at, receipt_id),
    )

    task_rows = await (await db.execute(
        """
        SELECT id, status, note, resolved_receipt_id, resolved_at, closed_at
        FROM receipt_task
        WHERE expense_id = ?
          AND status = 'open'
        """,
        (expense['id'],),
    )).fetchall()
    await db.execute(
        """
        UPDATE receipt_task
        SET status = 'resolved',
            resolved_receipt_id = ?,
            resolved_at = ?,
            closed_at = ?
        WHERE expense_id = ?
          AND status = 'open'
        """,
        (receipt_id, changed_at, changed_at, expense['id']),
    )

    await append_audit(
        db,
        entity_type='expense',
        entity_id=str(expense['id']),
        action='update',
        before=expense_before,
        after={'id': expense['id'], 'receipt_id': receipt_id},
        reason='Receipt aus Belegzentrale mit bestehender Expense verknuepft. Keine Steuer-KZ-Ableitung.',
    )
    await append_audit(
        db,
        entity_type='receipt',
        entity_id=receipt_id,
        action='update',
        before=receipt_before,
        after={'id': receipt_id, 'status': 'linked', 'vendor_id': receipt_after_vendor_id, 'updated_at': changed_at},
        reason='Receipt als mit Expense verknuepft markiert.',
    )
    for task in task_rows:
        await append_audit(
            db,
            entity_type='receipt_task',
            entity_id=str(task['id']),
            action='update',
            before=dict(task),
            after={
                **dict(task),
                'status': 'resolved',
                'resolved_receipt_id': receipt_id,
                'resolved_at': changed_at,
                'closed_at': changed_at,
                'receipt_invoice_number': receipt['invoice_number'],
                'receipt_file_path': receipt['file_path'],
            },
            reason='Beleg-Aufgabe durch echte Receipt-Verknuepfung geloest.',
        )

    return 'linked'


async def fetch_receipts(
    db: aiosqlite.Connection,
    status: Optional[str] = None,
    year: Optional[int] = None,
) -> List[ReceiptResult]:
    conditions: List[str] = []
    params: List[object] = []

    if status:
        conditions.append('r.status = ?')
        params.append(status)
    if year:
        conditions.append("strftime('%Y', r.document_date) = ?")
        params.append(str(year))

    where = 'WHERE {}'.format(' AND '.join(conditions)) if conditions else ''
    sql = '{} {} ORDER BY r.document_date DESC, r.created_at DESC'.format(_RECEIPT_SELECT_SQL, where)

    async with db.execute(sql, params) as cur:
        rows = await cur.fetchall()
    return [_to_result(r) for r in rows]


async def fetch_receipt_by_id(
    db: aiosqlite.Connection,
    receipt_id: str,
) -> ReceiptResult:
    row = await _fetch_receipt_with_context(db, receipt_id)
    return _to_result(row)


async def validate_vendor_exists(db: aiosqlite.Connection, vendor_id: str) -> bool:
    """Prüft ob vendor_id in v2 vendor-Tabelle existiert."""
    async with db.execute('SELECT 1 FROM vendor WHERE id = ?', (vendor_id,)) as cur:
        return await cur.fetchone() is not None


async def find_receipt_duplicate(
    db: aiosqlite.Connection,
    *,
    file_sha256: Optional[str] = None,
    source_external_id: Optional[str] = None,
) -> Optional[ReceiptDuplicateResult]:
    normalized_hash = _validate_sha256(file_sha256)
    normalized_source = _validate_source_external_id(source_external_id)
    conditions: list[str] = []
    params: list[object] = []

    if normalized_hash:
        conditions.append('file_sha256 = ?')
        params.append(normalized_hash)
    if normalized_source:
        conditions.append('source_external_id = ?')
        params.append(normalized_source)
        conditions.append('notes LIKE ?')
        params.append('%Externe-ID: {}%'.format(normalized_source))

    if not conditions:
        return None

    db.row_factory = aiosqlite.Row
    row = await (await db.execute(
        """
        SELECT id, file_sha256, source_external_id, file_path
        FROM receipt
        WHERE {}
        ORDER BY created_at DESC, id DESC
        LIMIT 1
        """.format(' OR '.join(conditions)),
        params,
    )).fetchone()
    if row is None:
        if not normalized_hash:
            return None
        legacy_rows = await (await db.execute(
            """
            SELECT id, file_sha256, source_external_id, file_path
            FROM receipt
            WHERE file_sha256 IS NULL
              AND file_path IS NOT NULL
            ORDER BY created_at DESC, id DESC
            """
        )).fetchall()
        for legacy_row in legacy_rows:
            existing_hash = _hash_existing_receipt_file(legacy_row['file_path'])
            if existing_hash != normalized_hash:
                continue
            await db.execute(
                'UPDATE receipt SET file_sha256 = ? WHERE id = ? AND file_sha256 IS NULL',
                (normalized_hash, legacy_row['id']),
            )
            return ReceiptDuplicateResult(
                id=str(legacy_row['id']),
                file_sha256=normalized_hash,
                source_external_id=legacy_row['source_external_id'],
                file_path=legacy_row['file_path'],
            )
        return None
    return ReceiptDuplicateResult(
        id=str(row['id']),
        file_sha256=row['file_sha256'],
        source_external_id=row['source_external_id'],
        file_path=row['file_path'],
    )


async def create_receipt(
    db: aiosqlite.Connection,
    data: ReceiptCreateInput,
) -> ReceiptResult:
    """
    Legt einen neuen Beleg an. Status ist immer 'pending'.
    vendor_id wird gegen v2 vendor(id) validiert (FK-konform).
    file_path / mime_type sind nur fuer echte serverseitige Upload-Flows gedacht.
    """
    if (data.file_path is None) != (data.mime_type is None):
        raise ValueError('file_path und mime_type muessen gemeinsam gesetzt werden')
    data.file_sha256 = _validate_sha256(data.file_sha256)
    data.source_external_id = _validate_source_external_id(data.source_external_id)

    if data.vendor_id is not None:
        if not await validate_vendor_exists(db, data.vendor_id):
            raise ValueError('vendor_id "{}" nicht in v2 vendor-Tabelle'.format(data.vendor_id))

    if data.document_type is not None and data.document_type not in _VALID_DOCUMENT_TYPES:
        raise ValueError('document_type ist ungueltig. Erlaubt: {}'.format(sorted(_VALID_DOCUMENT_TYPES)))

    if data.document_date is not None:
        try:
            _datetime.strptime(data.document_date, '%Y-%m-%d')
        except ValueError:
            raise ValueError('document_date ist kein gueltiges Datum (YYYY-MM-DD): "{}"'.format(data.document_date))

    if data.gross_amount is not None and data.gross_amount < 0:
        raise ValueError('gross_amount darf nicht negativ sein')

    if data.vat_amount is not None:
        if data.vat_amount < 0:
            raise ValueError('vat_amount darf nicht negativ sein')
        if data.gross_amount is None:
            raise ValueError('vat_amount erfordert gross_amount')
        if data.vat_amount > data.gross_amount:
            raise ValueError('vat_amount ({}) darf gross_amount ({}) nicht uebersteigen'.format(
                data.vat_amount, data.gross_amount))

    if data.booking_id:
        await db.execute('BEGIN IMMEDIATE')
        try:
            booking = await _fetch_booking(db, data.booking_id)
            if booking['status'] == 'matched' and booking['expense_id']:
                expense = await _fetch_expense(db, str(booking['expense_id']))
                if await _receipt_exists(db, expense['receipt_id']):
                    raise ValueError('Diese Expense hat bereits einen Receipt-Link.')
            rid = await _insert_receipt(db, data)
            booking_link_status = await _link_receipt_to_booking_expense(
                db,
                booking=booking,
                receipt_id=rid,
            )
            row = await _fetch_receipt(db, rid)
            return _to_result(row, booking_link_status=booking_link_status)
        except Exception:
            await db.rollback()
            raise

    rid = await _insert_receipt(db, data)
    async with db.execute('SELECT * FROM receipt WHERE id = ?', (rid,)) as cur:
        row = await cur.fetchone()
    return _to_result(row)


async def link_receipt_to_booking(
    db: aiosqlite.Connection,
    *,
    receipt_id: str,
    booking_id: str,
) -> ReceiptResult:
    await db.execute('BEGIN IMMEDIATE')
    try:
        receipt = await _fetch_receipt(db, receipt_id)
        if str(receipt['status']) == 'linked':
            raise ValueError('Dieser Beleg ist bereits verknuepft.')

        booking = await _fetch_booking(db, booking_id)
        booking_link_status = await _link_receipt_to_booking_expense(
            db,
            booking=booking,
            receipt_id=receipt_id,
        )
        if booking_link_status != 'linked':
            raise ValueError(
                'Diese Kontobewegung hat noch keine echte Expense-Grundlage und kann hier nicht direkt verknuepft werden.'
            )

        await db.commit()
        return await fetch_receipt_by_id(db, receipt_id)
    except Exception:
        await db.rollback()
        raise


async def update_receipt(
    db: aiosqlite.Connection,
    receipt_id: str,
    data: ReceiptUpdateInput,
) -> ReceiptResult:
    await db.execute('BEGIN IMMEDIATE')
    renamed_from: Optional[Path] = None
    renamed_to: Optional[Path] = None
    try:
        current = await _fetch_receipt(db, receipt_id)
        before = _receipt_audit_snapshot(current)
        fields: dict[str, object] = {}
        note_context, _existing_user_notes = split_receipt_note_context(current['notes'])

        if data.vendor_id is not _UNSET:
            vendor_id = _normalize_optional_text(data.vendor_id)
            if vendor_id is not None and not await validate_vendor_exists(db, vendor_id):
                raise ValueError('vendor_id "{}" nicht in v2 vendor-Tabelle'.format(vendor_id))
            fields['vendor_id'] = vendor_id

        if data.document_type is not _UNSET:
            fields['document_type'] = _normalize_document_type(data.document_type)

        if data.document_date is not _UNSET:
            document_date = _normalize_optional_text(data.document_date)
            if document_date is not None:
                try:
                    _datetime.strptime(document_date, '%Y-%m-%d')
                except ValueError as exc:
                    raise ValueError(
                        'document_date ist kein gueltiges Datum (YYYY-MM-DD): "{}"'.format(document_date)
                    ) from exc
            fields['document_date'] = document_date

        if data.invoice_number is not _UNSET:
            fields['invoice_number'] = _normalize_optional_text(data.invoice_number)

        if data.notes is not _UNSET:
            fields['notes'] = compose_receipt_note_context(
                note_context,
                _normalize_optional_text(data.notes),
            )

        if data.status is not _UNSET:
            next_status = _normalize_optional_text(data.status)
            if next_status not in {'pending', 'verified'}:
                raise ValueError('Status darf nur pending oder verified sein.')
            if str(current['status']) == 'linked' and next_status != 'linked':
                raise ValueError('Status verknuepfter Belege kann hier nicht manuell geaendert werden.')
            fields['status'] = next_status

        if data.gross_amount is not _UNSET:
            gross_amount = data.gross_amount
            if gross_amount is not None and float(gross_amount) < 0:
                raise ValueError('gross_amount darf nicht negativ sein')
            fields['gross_amount'] = float(gross_amount) if gross_amount is not None else None

        if data.vat_amount is not _UNSET:
            vat_amount = data.vat_amount
            if vat_amount is not None and float(vat_amount) < 0:
                raise ValueError('vat_amount darf nicht negativ sein')
            fields['vat_amount'] = float(vat_amount) if vat_amount is not None else None

        gross_effective = fields['gross_amount'] if 'gross_amount' in fields else (
            float(current['gross_amount']) if current['gross_amount'] is not None else None
        )
        vat_effective = fields['vat_amount'] if 'vat_amount' in fields else (
            float(current['vat_amount']) if current['vat_amount'] is not None else None
        )
        if vat_effective is not None:
            if gross_effective is None:
                raise ValueError('vat_amount erfordert gross_amount')
            if float(vat_effective) > float(gross_effective):
                raise ValueError('vat_amount ({}) darf gross_amount ({}) nicht uebersteigen'.format(
                    vat_effective, gross_effective))

        if data.rename_filename is not _UNSET:
            target_name = _normalize_optional_text(data.rename_filename)
            if target_name is None:
                raise ValueError('Bitte einen Dateinamen angeben.')
            file_path = current['file_path']
            if not file_path:
                raise ValueError('Dieser Beleg hat keine gespeicherte Datei.')
            if str(file_path).startswith('http://') or str(file_path).startswith('https://'):
                raise ValueError('Web-Links koennen hier nicht umbenannt werden.')
            current_path = Path(str(file_path))
            if not current_path.is_file():
                raise ValueError('Lokale Belegdatei am file_path nicht gefunden.')
            target_path = _build_rename_target(current_path, target_name)
            if target_path != current_path:
                current_path.rename(target_path)
                renamed_from = current_path
                renamed_to = target_path
                fields['file_path'] = str(target_path)

        if not fields:
            await db.rollback()
            return await fetch_receipt_by_id(db, receipt_id)

        changed_at = await _now_sqlite(db)
        fields['updated_at'] = changed_at

        assignments = ', '.join('{} = ?'.format(column) for column in fields.keys())
        params = list(fields.values()) + [receipt_id]
        await db.execute(
            'UPDATE receipt SET {} WHERE id = ?'.format(assignments),
            params,
        )

        updated_row = await _fetch_receipt(db, receipt_id)
        await append_audit(
            db,
            entity_type='receipt',
            entity_id=receipt_id,
            action='update',
            before=before,
            after=_receipt_audit_snapshot(updated_row),
            reason='Receipt in der Beleg-Review-Queue aktualisiert.',
        )
        await db.commit()
        return await fetch_receipt_by_id(db, receipt_id)
    except Exception:
        await db.rollback()
        if renamed_from is not None and renamed_to is not None and renamed_to.exists():
            renamed_to.rename(renamed_from)
        raise
