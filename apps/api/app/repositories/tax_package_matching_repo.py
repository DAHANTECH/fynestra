"""FYRST-Rohbuchungen kontrolliert mit vorhandenen Expenses und Receipts bearbeiten.

Schreibpfade:
- Matching/Ignore/Undo: bank_transaction.status/vendor_id/expense_id und audit_log
- Beleg-Klaerfall: receipt_task
- Receipt-Link: expense.receipt_id, receipt.status/vendor_id/updated_at, receipt_task-Aufloesung und audit_log
- Beleg-Match (additiver Link): belegtransaktion.paid_via_bank_transaction_id/payment_status/
  payment_date und audit_log; bank_transaction.expense_id bleibt dabei NULL

Es werden keine Expenses oder Receipts erzeugt und keine Steuer-Kennziffern abgeleitet.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Optional
import uuid

import aiosqlite

from app.repositories.audit_repo import append_audit


_FYRST_FILTER = "(bt.id LIKE 'bt-fyrst-%' OR bt.id LIKE 'bt-datev-%' OR bt.id LIKE 'bt-bank-%' OR LOWER(bt.source_file) LIKE '%fyrst%' OR LOWER(bt.source_file) LIKE '%kontobewegungen%')"
_VALID_REVIEW_STATUS = {'unmatched', 'matched', 'ignored', 'missing_receipt'}
_VALID_TASK_STATUS = {'all', 'open', 'resolved', 'cancelled'}
_VALID_TASK_SORT = {'priority', 'age_desc', 'vendor'}


@dataclass
class FyrstMatchVendorSuggestion:
    id: str
    name: str
    category_id: Optional[str]
    category_name: Optional[str]
    cost_type: Optional[str]
    score: int
    reasons: list[str]
    last_expense_date: Optional[str]


@dataclass
class FyrstMatchExpenseSuggestion:
    id: str
    vendor_id: str
    vendor_name: str
    category_id: Optional[str]
    category_name: Optional[str]
    amount_netto: float
    vat_rate: float
    date: str
    notes: Optional[str]
    receipt_id: Optional[str]
    score: int
    reasons: list[str]
    already_linked: bool
    source: str = 'expense'


@dataclass
class FyrstMatchExpenseDetail:
    id: str
    vendor_id: str
    vendor_name: str
    category_id: Optional[str]
    category_name: Optional[str]
    cost_type: Optional[str]
    amount_netto: float
    vat_rate: float
    date: str
    month: int
    year: int
    receipt_id: Optional[str]
    notes: Optional[str]
    import_key: Optional[str]


@dataclass
class FyrstMatchBelegtransaktionDetail:
    id: str
    vendor_id: str
    vendor_name: str
    brutto: Optional[float]
    netto: Optional[float]
    date: str
    month: int
    year: int
    beleg_path: Optional[str]
    notes: Optional[str]
    payment_status: str
    payment_date: Optional[str]
    invoice_number: Optional[str]


@dataclass
class FyrstMatchReceiptDetail:
    id: str
    vendor_id: Optional[str]
    file_path: Optional[str]
    mime_type: Optional[str]
    invoice_number: Optional[str]
    document_date: Optional[str]
    gross_amount: Optional[float]
    vat_amount: Optional[float]
    status: str
    notes: Optional[str]


@dataclass
class FyrstMatchReceiptTaskDetail:
    id: str
    status: str
    note: Optional[str]
    created_at: str


@dataclass
class FyrstMatchReviewItem:
    id: str
    date: str
    month: int
    year: int
    direction: Optional[str]
    counterparty: str
    purpose: str
    amount: float
    status: str
    source_file: str
    vendor_id: Optional[str]
    vendor_name: Optional[str]
    expense_id: Optional[str]
    expense_vendor_name: Optional[str]
    reconciliation_status: str
    reconciliation_label: str
    receipt_check: str
    receipt_issue: Optional[str]
    expense_detail: Optional[FyrstMatchExpenseDetail]
    receipt_detail: Optional[FyrstMatchReceiptDetail]
    receipt_task: Optional[FyrstMatchReceiptTaskDetail]
    vendor_suggestions: list[FyrstMatchVendorSuggestion]
    expense_suggestions: list[FyrstMatchExpenseSuggestion]
    belegtransaktion_detail: Optional[FyrstMatchBelegtransaktionDetail] = None
    beleg_suggestions: list[FyrstMatchExpenseSuggestion] = field(default_factory=list)


@dataclass
class FyrstMatchReviewSummary:
    year: Optional[int]
    status: str
    total: int
    unmatched_count: int
    matched_count: int
    ignored_count: int
    missing_receipt_count: int


@dataclass
class FyrstMatchReviewResult:
    summary: FyrstMatchReviewSummary
    items: list[FyrstMatchReviewItem]


@dataclass
class FyrstMatchActionResult:
    booking_id: str
    status: str
    vendor_id: Optional[str]
    expense_id: Optional[str]
    note: str
    belegtransaktion_id: Optional[str] = None


@dataclass
class FyrstReceiptTaskActionResult:
    booking_id: str
    expense_id: str
    task_id: str
    status: str
    note: str


@dataclass
class FyrstReceiptLinkActionResult:
    booking_id: str
    expense_id: str
    receipt_id: str
    note: str


@dataclass
class FyrstReceiptTaskCandidateReceipt:
    id: str
    vendor_id: Optional[str]
    file_path: Optional[str]
    invoice_number: Optional[str]
    document_date: Optional[str]
    gross_amount: Optional[float]
    status: str


@dataclass
class FyrstReceiptTaskHistoryEntry:
    changed_at: str
    action: str
    status: Optional[str]
    reason: Optional[str]
    receipt_id: Optional[str]
    receipt_invoice_number: Optional[str]
    receipt_file_path: Optional[str]


@dataclass
class FyrstReceiptTaskListItem:
    id: str
    status: str
    source: str
    bank_transaction_id: Optional[str]
    expense_id: str
    vendor_id: Optional[str]
    vendor_name: Optional[str]
    amount: float
    booking_date: Optional[str]
    created_at: str
    closed_at: Optional[str]
    resolved_at: Optional[str]
    resolved_receipt_id: Optional[str]
    cancel_reason: Optional[str]
    receipt_invoice_number: Optional[str]
    receipt_file_path: Optional[str]
    note: Optional[str]
    age_days: int
    candidate_receipts: list[FyrstReceiptTaskCandidateReceipt]
    history: list[FyrstReceiptTaskHistoryEntry]


@dataclass
class FyrstReceiptTaskListSummary:
    year: Optional[int]
    status: str
    total: int
    open_count: int
    resolved_count: int
    cancelled_count: int


@dataclass
class FyrstReceiptTaskListResult:
    summary: FyrstReceiptTaskListSummary
    items: list[FyrstReceiptTaskListItem]


@dataclass
class FyrstReceiptTaskStatusActionResult:
    task_id: str
    status: str
    note: str


@dataclass
class FyrstReceiptTaskBulkStatusActionResult:
    requested_count: int
    updated_count: int
    skipped_count: int
    task_ids: list[str]
    status: str
    note: str


def _tokens(*parts: object) -> set[str]:
    text = ' '.join(str(p or '') for p in parts).lower()
    return {t for t in re.split(r'[^a-z0-9äöüß]+', text) if len(t) >= 3}


def _score_vendor(booking: aiosqlite.Row, vendor: aiosqlite.Row) -> tuple[int, list[str]]:
    booking_tokens = _tokens(booking['counterparty'], booking['purpose'])
    vendor_tokens = _tokens(vendor['name'])
    overlap = booking_tokens & vendor_tokens
    score = len(overlap) * 12
    reasons: list[str] = []
    if overlap:
        reasons.append('Name/Text: ' + ', '.join(sorted(overlap)[:3]))
    if vendor['last_expense_date']:
        score += 4
        reasons.append('hat bestehende Expenses')
    if vendor['cost_type'] == 'BETRIEBSAUSG':
        score += 2
        reasons.append('Betriebsausgabe')
    return min(score, 100), reasons


def _score_expense(booking: aiosqlite.Row, expense: aiosqlite.Row) -> tuple[int, list[str]]:
    score = 0
    reasons: list[str] = []
    booking_amount = round(float(booking['amount'] or 0), 2)
    net_amount = round(float(expense['amount_netto'] or 0), 2)
    gross_amount = round(float(expense['receipt_gross_amount']), 2) if expense['receipt_gross_amount'] is not None else None
    if net_amount == booking_amount or gross_amount == booking_amount:
        score += 55
        reasons.append('Betrag identisch' if net_amount == booking_amount else 'Bruttobetrag identisch')
    if expense['date'] == booking['date']:
        score += 25
        reasons.append('Datum identisch')
    elif str(expense['date'])[:7] == str(booking['date'])[:7]:
        score += 12
        reasons.append('gleicher Monat')
    booking_tokens = _tokens(booking['counterparty'], booking['purpose'])
    expense_tokens = _tokens(expense['vendor_name'], expense['notes'], expense['category_name'])
    overlap = booking_tokens & expense_tokens
    if overlap:
        score += min(18, len(overlap) * 6)
        reasons.append('Texttreffer: ' + ', '.join(sorted(overlap)[:3]))
    if expense['receipt_id']:
        score += 3
        reasons.append('Beleg verknuepft')
    return min(score, 100), reasons


def _reconciliation_state(row: aiosqlite.Row) -> tuple[str, str, str, Optional[str]]:
    if row['status'] == 'unmatched':
        return 'open', 'Offen', 'not_applicable', None
    if row['status'] == 'ignored':
        return 'ignored', 'Ignoriert', 'not_applicable', None
    if not row['expense_id']:
        if row['bl_id']:
            if row['bl_beleg_path']:
                return 'matched_with_receipt', 'Gematcht mit Beleg (Belegtransaktion)', 'ok', None
            return 'missing_receipt', 'Klärfall: Beleg fehlt', 'missing', 'Die verknüpfte Belegtransaktion hat keinen Belegpfad.'
        return 'missing_expense', 'Klärfall: keine Expense-Zuordnung', 'not_applicable', 'Gematchte Bankbuchung ohne Expense-Link.'
    if not row['expense_detail_id']:
        return 'missing_expense', 'Klärfall: Expense nicht gefunden', 'not_applicable', 'Der gespeicherte Expense-Link zeigt auf keine vorhandene Expense.'
    if not row['detail_receipt_id']:
        return 'missing_receipt', 'Klärfall: Beleg fehlt', 'missing', 'Die gematchte Expense hat keinen receipt_id.'
    if not row['receipt_detail_id']:
        return 'missing_receipt', 'Klärfall: Belegreferenz fehlt', 'missing', 'Die gematchte Expense verweist auf einen nicht vorhandenen Beleg.'
    return 'matched_with_receipt', 'Gematcht mit Beleg', 'ok', None


def _expense_detail_from_row(row: aiosqlite.Row) -> Optional[FyrstMatchExpenseDetail]:
    if not row['expense_detail_id']:
        return None
    return FyrstMatchExpenseDetail(
        id=str(row['expense_detail_id']),
        vendor_id=str(row['expense_detail_vendor_id']),
        vendor_name=str(row['expense_detail_vendor_name'] or row['expense_detail_vendor_id']),
        category_id=row['expense_detail_category_id'],
        category_name=row['expense_detail_category_name'],
        cost_type=row['expense_detail_cost_type'],
        amount_netto=float(row['expense_detail_amount_netto'] or 0),
        vat_rate=float(row['expense_detail_vat_rate'] or 0),
        date=str(row['expense_detail_date']),
        month=int(row['expense_detail_month']),
        year=int(row['expense_detail_year']),
        receipt_id=row['detail_receipt_id'],
        notes=row['expense_detail_notes'],
        import_key=row['expense_detail_import_key'],
    )


def _belegtransaktion_detail_from_row(row: aiosqlite.Row) -> Optional[FyrstMatchBelegtransaktionDetail]:
    if not row['bl_id']:
        return None
    return FyrstMatchBelegtransaktionDetail(
        id=str(row['bl_id']),
        vendor_id=str(row['bl_vendor_id']),
        vendor_name=str(row['bl_vendor_name'] or row['bl_vendor_id']),
        brutto=float(row['bl_brutto']) if row['bl_brutto'] is not None else None,
        netto=float(row['bl_netto']) if row['bl_netto'] is not None else None,
        date=str(row['bl_date']),
        month=int(row['bl_month']),
        year=int(row['bl_year']),
        beleg_path=row['bl_beleg_path'],
        notes=row['bl_notes'],
        payment_status=str(row['bl_payment_status']),
        payment_date=row['bl_payment_date'],
        invoice_number=row['bl_invoice_number'],
    )


def _receipt_detail_from_row(row: aiosqlite.Row) -> Optional[FyrstMatchReceiptDetail]:
    if not row['receipt_detail_id']:
        return None
    return FyrstMatchReceiptDetail(
        id=str(row['receipt_detail_id']),
        vendor_id=row['receipt_detail_vendor_id'],
        file_path=row['receipt_detail_file_path'],
        mime_type=row['receipt_detail_mime_type'],
        invoice_number=row['receipt_detail_invoice_number'],
        document_date=row['receipt_detail_document_date'],
        gross_amount=float(row['receipt_detail_gross_amount']) if row['receipt_detail_gross_amount'] is not None else None,
        vat_amount=float(row['receipt_detail_vat_amount']) if row['receipt_detail_vat_amount'] is not None else None,
        status=str(row['receipt_detail_status']),
        notes=row['receipt_detail_notes'],
    )


def _receipt_task_from_row(row: aiosqlite.Row) -> Optional[FyrstMatchReceiptTaskDetail]:
    if not row['receipt_task_id']:
        return None
    return FyrstMatchReceiptTaskDetail(
        id=str(row['receipt_task_id']),
        status=str(row['receipt_task_status']),
        note=row['receipt_task_note'],
        created_at=str(row['receipt_task_created_at']),
    )


def _json_obj(raw: Optional[str]) -> dict:
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _history_action(action: str, before: dict, after: dict) -> str:
    before_status = before.get('status')
    after_status = after.get('status')
    if action == 'create':
        return 'Angelegt'
    if after_status == 'resolved':
        return 'Gelöst'
    if after_status == 'cancelled':
        return 'Storniert'
    if before_status == 'cancelled' and after_status == 'open':
        return 'Wieder geöffnet'
    if after_status == 'open':
        return 'Offen'
    return 'Aktualisiert'


def _history_reason(action: str, before: dict, after: dict) -> Optional[str]:
    before_status = before.get('status')
    after_status = after.get('status')
    if action == 'create':
        value = after.get('note')
    elif after_status == 'cancelled':
        value = after.get('cancel_reason')
    elif before_status == 'cancelled' and after_status == 'open':
        value = after.get('reopen_reason')
    else:
        value = None
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


async def _fetch_receipt_task_history(
    db: aiosqlite.Connection,
    task_ids: list[str],
) -> dict[str, list[FyrstReceiptTaskHistoryEntry]]:
    if not task_ids:
        return {}
    placeholders = ','.join('?' for _unused in task_ids)
    rows = await (await db.execute(
        f"""
        SELECT entity_id, action, changed_at, before_json, after_json, reason
        FROM audit_log
        WHERE entity_type = 'receipt_task'
          AND entity_id IN ({placeholders})
        ORDER BY changed_at ASC, rowid ASC
        """,
        task_ids,
    )).fetchall()

    parsed_rows: list[tuple[aiosqlite.Row, dict, dict]] = []
    for row in rows:
        before = _json_obj(row['before_json'])
        after = _json_obj(row['after_json'])
        parsed_rows.append((row, before, after))

    history_by_task: dict[str, list[FyrstReceiptTaskHistoryEntry]] = {}
    for row, before, after in parsed_rows:
        task_id = str(row['entity_id'])
        receipt_id = after.get('resolved_receipt_id') or before.get('resolved_receipt_id')
        if not isinstance(receipt_id, str) or not receipt_id:
            receipt_id = None
        entry = FyrstReceiptTaskHistoryEntry(
            changed_at=str(row['changed_at']),
            action=_history_action(str(row['action']), before, after),
            status=after.get('status') if isinstance(after.get('status'), str) else None,
            reason=_history_reason(str(row['action']), before, after),
            receipt_id=receipt_id,
            receipt_invoice_number=after.get('receipt_invoice_number') if isinstance(after.get('receipt_invoice_number'), str) else None,
            receipt_file_path=after.get('receipt_file_path') if isinstance(after.get('receipt_file_path'), str) else None,
        )
        history_by_task.setdefault(task_id, []).append(entry)
    return history_by_task


async def _fetch_booking_for_update(db: aiosqlite.Connection, booking_id: str) -> aiosqlite.Row:
    db.row_factory = aiosqlite.Row
    row = await (await db.execute(
        f"""
        SELECT bt.*, v.name AS vendor_name, ev.name AS expense_vendor_name
        FROM bank_transaction bt
        LEFT JOIN vendor v ON v.id = bt.vendor_id
        LEFT JOIN expense e ON e.id = bt.expense_id
        LEFT JOIN vendor ev ON ev.id = e.vendor_id
        WHERE bt.id = ? AND {_FYRST_FILTER}
        """,
        (booking_id,),
    )).fetchone()
    if row is None:
        raise ValueError('FYRST-Rohbuchung nicht gefunden.')
    return row


async def _fetch_expense(db: aiosqlite.Connection, expense_id: str) -> aiosqlite.Row:
    row = await (await db.execute(
        """
        SELECT e.*, v.name AS vendor_name
        FROM expense e
        JOIN vendor v ON v.id = e.vendor_id
        WHERE e.id = ?
        """,
        (expense_id,),
    )).fetchone()
    if row is None:
        raise ValueError('Expense nicht gefunden.')
    return row


async def _fetch_belegtransaktion_for_update(db: aiosqlite.Connection, belegtransaktion_id: str) -> aiosqlite.Row:
    db.row_factory = aiosqlite.Row
    row = await (await db.execute(
        """
        SELECT bl.*, v.name AS vendor_name
        FROM belegtransaktion bl
        LEFT JOIN vendor v ON v.id = bl.vendor_id
        WHERE bl.id = ?
        """,
        (belegtransaktion_id,),
    )).fetchone()
    if row is None:
        raise ValueError('Belegtransaktion nicht gefunden.')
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


async def _fetch_receipt_task_for_update(db: aiosqlite.Connection, task_id: str) -> aiosqlite.Row:
    db.row_factory = aiosqlite.Row
    row = await (await db.execute(
        'SELECT * FROM receipt_task WHERE id = ?',
        (task_id,),
    )).fetchone()
    if row is None:
        raise ValueError('Beleg-Aufgabe nicht gefunden.')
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


async def _table_exists(db: aiosqlite.Connection, table: str) -> bool:
    row = await (await db.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table,),
    )).fetchone()
    return row is not None


async def _table_columns(db: aiosqlite.Connection, table: str) -> set[str]:
    rows = await (await db.execute(f"PRAGMA table_info({table})")).fetchall()
    return {str(row['name']) for row in rows}


_BL_REQUIRED_COLUMNS = {
    'id', 'type', 'is_cancelled', 'vendor_id', 'date', 'month', 'year', 'brutto', 'netto',
    'ust_rate', 'beleg_path', 'notes', 'payment_status', 'payment_date', 'invoice_number',
    'paid_via_bank_transaction_id',
}

_BL_UNDO_RESTORE_KEYS = {'paid_via_bank_transaction_id', 'payment_status', 'payment_date'}


async def _belegtransaktion_match_schema_available(db: aiosqlite.Connection) -> bool:
    """Belegtransaktion-Match ist nur nutzbar, wenn Tabelle und alle benötigten Spalten existieren.

    Manche Test-Fixtures bauen belegtransaktion mit einem älteren/schlankeren Schema
    (z.B. ohne paid_via_bank_transaction_id) für andere Zwecke - in diesem Kontext ist
    der additive Beleg-Match-Weg schlicht nicht anwendbar, nicht defekt.
    """
    if not await _table_exists(db, 'belegtransaktion'):
        return False
    columns = await _table_columns(db, 'belegtransaktion')
    return _BL_REQUIRED_COLUMNS.issubset(columns)


async def _expense_linked_elsewhere(db: aiosqlite.Connection, expense_id: str, booking_id: str) -> Optional[str]:
    row = await (await db.execute(
        """
        SELECT id
        FROM bank_transaction
        WHERE expense_id = ?
          AND id <> ?
          AND status = 'matched'
        LIMIT 1
        """,
        (expense_id, booking_id),
    )).fetchone()
    return str(row['id']) if row else None


async def _vendor_suggestions(db: aiosqlite.Connection, booking: aiosqlite.Row, limit: int) -> list[FyrstMatchVendorSuggestion]:
    rows = await (await db.execute(
        """
        SELECT v.id, v.name, v.category_id, c.name AS category_name, c.cost_type,
               (SELECT MAX(e.date) FROM expense e WHERE e.vendor_id = v.id) AS last_expense_date
        FROM vendor v
        LEFT JOIN category c ON c.id = v.category_id
        WHERE v.status = 'active'
        ORDER BY v.name
        """
    )).fetchall()
    scored: list[FyrstMatchVendorSuggestion] = []
    for row in rows:
        score, reasons = _score_vendor(booking, row)
        if score <= 0:
            continue
        scored.append(FyrstMatchVendorSuggestion(
            id=str(row['id']),
            name=str(row['name']),
            category_id=row['category_id'],
            category_name=row['category_name'],
            cost_type=row['cost_type'],
            score=score,
            reasons=reasons,
            last_expense_date=row['last_expense_date'],
        ))
    scored.sort(key=lambda item: (-item.score, item.name.lower()))
    return scored[:limit]


async def _expense_suggestions(db: aiosqlite.Connection, booking: aiosqlite.Row, limit: int) -> list[FyrstMatchExpenseSuggestion]:
    if booking['direction'] != 'outflow':
        return []
    min_year = int(booking['year']) - 1
    max_year = int(booking['year']) + 1
    rows = await (await db.execute(
        """
        SELECT e.id, e.vendor_id, COALESCE(v.name, e.vendor_id) AS vendor_name,
               e.category_id, c.name AS category_name, e.amount_netto, e.vat_rate,
               e.date, e.notes, e.receipt_id, r.gross_amount AS receipt_gross_amount,
               CASE WHEN linked.id IS NULL THEN 0 ELSE 1 END AS already_linked
        FROM expense e
        JOIN vendor v ON v.id = e.vendor_id
        LEFT JOIN category c ON c.id = e.category_id
        LEFT JOIN receipt r ON r.id = e.receipt_id
        LEFT JOIN bank_transaction linked ON linked.expense_id = e.id AND linked.status = 'matched'
        WHERE e.year BETWEEN ? AND ?
          AND (linked.id IS NULL OR linked.id = ?)
        ORDER BY
          CASE
            WHEN r.gross_amount IS NULL THEN ABS(e.amount_netto - ?)
            ELSE MIN(ABS(e.amount_netto - ?), ABS(r.gross_amount - ?))
          END ASC,
          e.date DESC
        LIMIT 120
        """,
        (min_year, max_year, booking['id'], booking['amount'], booking['amount'], booking['amount']),
    )).fetchall()
    scored: list[FyrstMatchExpenseSuggestion] = []
    for row in rows:
        score, reasons = _score_expense(booking, row)
        if score <= 0:
            continue
        scored.append(FyrstMatchExpenseSuggestion(
            id=str(row['id']),
            vendor_id=str(row['vendor_id']),
            vendor_name=str(row['vendor_name']),
            category_id=row['category_id'],
            category_name=row['category_name'],
            amount_netto=float(row['amount_netto'] or 0),
            vat_rate=float(row['vat_rate'] or 0),
            date=str(row['date']),
            notes=row['notes'],
            receipt_id=row['receipt_id'],
            score=score,
            reasons=reasons,
            already_linked=bool(row['already_linked']),
        ))
    scored.sort(key=lambda item: (-item.score, item.date, item.vendor_name.lower()))
    return scored[:limit]


async def _belegtransaktion_suggestions(db: aiosqlite.Connection, booking: aiosqlite.Row, limit: int) -> list[FyrstMatchExpenseSuggestion]:
    if booking['direction'] != 'outflow':
        return []
    if not await _belegtransaktion_match_schema_available(db):
        return []
    min_year = int(booking['year']) - 1
    max_year = int(booking['year']) + 1
    rows = await (await db.execute(
        """
        SELECT bl.id, bl.vendor_id, COALESCE(v.name, bl.vendor_id) AS vendor_name,
               NULL AS category_id, NULL AS category_name,
               bl.netto AS amount_netto, bl.ust_rate AS vat_rate,
               bl.date, bl.notes, bl.beleg_path AS receipt_id, bl.brutto AS receipt_gross_amount,
               CASE WHEN bl.paid_via_bank_transaction_id = ? THEN 1 ELSE 0 END AS already_linked
        FROM belegtransaktion bl
        LEFT JOIN vendor v ON v.id = bl.vendor_id
        WHERE bl.type = 'expense'
          AND COALESCE(bl.is_cancelled, 0) = 0
          AND bl.year BETWEEN ? AND ?
          AND (bl.paid_via_bank_transaction_id IS NULL OR bl.paid_via_bank_transaction_id = ?)
        ORDER BY
          CASE
            WHEN bl.brutto IS NULL THEN ABS(bl.netto - ?)
            ELSE MIN(ABS(bl.netto - ?), ABS(bl.brutto - ?))
          END ASC,
          bl.date DESC
        LIMIT 120
        """,
        (booking['id'], min_year, max_year, booking['id'], booking['amount'], booking['amount'], booking['amount']),
    )).fetchall()
    scored: list[FyrstMatchExpenseSuggestion] = []
    for row in rows:
        score, reasons = _score_expense(booking, row)
        if score <= 0:
            continue
        scored.append(FyrstMatchExpenseSuggestion(
            id=str(row['id']),
            vendor_id=str(row['vendor_id']),
            vendor_name=str(row['vendor_name']),
            category_id=row['category_id'],
            category_name=row['category_name'],
            amount_netto=float(row['amount_netto'] or 0),
            vat_rate=float(row['vat_rate'] or 0),
            date=str(row['date']),
            notes=row['notes'],
            receipt_id=row['receipt_id'],
            score=score,
            reasons=reasons,
            already_linked=bool(row['already_linked']),
            source='belegtransaktion',
        ))
    scored.sort(key=lambda item: (-item.score, item.date, item.vendor_name.lower()))
    return scored[:limit]


async def fetch_fyrst_match_review(
    db: aiosqlite.Connection,
    *,
    year: Optional[int],
    status: str = 'unmatched',
    limit: int = 50,
    offset: int = 0,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    include_suggestions: bool = True,
) -> FyrstMatchReviewResult:
    if status not in _VALID_REVIEW_STATUS:
        raise ValueError('Ungueltiger Matching-Status.')
    db.row_factory = aiosqlite.Row
    # belegtransaktion existiert in der echten App-DB immer mit vollem Schema (Migration 008),
    # aber manche Test-Fixtures bauen die Tabelle bewusst gar nicht oder mit älterem Schema.
    belegtransaktion_available = await _belegtransaktion_match_schema_available(db)
    params: list[object] = []
    conditions = [_FYRST_FILTER]
    if year is not None:
        conditions.append('bt.year = ?')
        params.append(year)
    if date_from is not None:
        conditions.append('bt.date >= ?')
        params.append(date_from)
    if date_to is not None:
        conditions.append('bt.date < ?')
        params.append(date_to)
    where_base = ' AND '.join(conditions)
    summary = await (await db.execute(
        f"""
        SELECT
          SUM(CASE WHEN bt.status = 'unmatched' THEN 1 ELSE 0 END) AS unmatched_count,
          SUM(CASE WHEN bt.status = 'matched' THEN 1 ELSE 0 END) AS matched_count,
          SUM(CASE WHEN bt.status = 'ignored' THEN 1 ELSE 0 END) AS ignored_count,
          SUM(CASE
                WHEN bt.status = 'matched'
                 AND bt.expense_id IS NOT NULL
                 AND e.id IS NOT NULL
                 AND (e.receipt_id IS NULL OR r.id IS NULL)
                THEN 1 ELSE 0 END
          ) AS missing_receipt_count,
          COUNT(*) AS total
        FROM bank_transaction bt
        LEFT JOIN expense e ON e.id = bt.expense_id
        LEFT JOIN receipt r ON r.id = e.receipt_id
        WHERE {where_base}
        """,
        params,
    )).fetchone()
    status_condition = 'bt.status = ?'
    status_params: list[object] = [status]
    if status == 'missing_receipt':
        status_condition = """
            bt.status = 'matched'
            AND bt.expense_id IS NOT NULL
            AND e.id IS NOT NULL
            AND (e.receipt_id IS NULL OR r.id IS NULL)
        """
        status_params = []
    if belegtransaktion_available:
        bl_detail_select = """
               bl.id AS bl_id,
               bl.vendor_id AS bl_vendor_id,
               COALESCE(blv.name, bl.vendor_id) AS bl_vendor_name,
               bl.brutto AS bl_brutto,
               bl.netto AS bl_netto,
               bl.date AS bl_date,
               bl.month AS bl_month,
               bl.year AS bl_year,
               bl.beleg_path AS bl_beleg_path,
               bl.notes AS bl_notes,
               bl.payment_status AS bl_payment_status,
               bl.payment_date AS bl_payment_date,
               bl.invoice_number AS bl_invoice_number"""
        bl_detail_join = """
        LEFT JOIN belegtransaktion bl ON bl.paid_via_bank_transaction_id = bt.id
        LEFT JOIN vendor blv ON blv.id = bl.vendor_id"""
    else:
        bl_detail_select = """
               NULL AS bl_id, NULL AS bl_vendor_id, NULL AS bl_vendor_name,
               NULL AS bl_brutto, NULL AS bl_netto, NULL AS bl_date, NULL AS bl_month,
               NULL AS bl_year, NULL AS bl_beleg_path, NULL AS bl_notes,
               NULL AS bl_payment_status, NULL AS bl_payment_date, NULL AS bl_invoice_number"""
        bl_detail_join = ''
    item_rows = await (await db.execute(
        f"""
        SELECT bt.*, v.name AS vendor_name, ev.name AS expense_vendor_name,
               e.id AS expense_detail_id,
               e.vendor_id AS expense_detail_vendor_id,
               COALESCE(ev.name, e.vendor_id) AS expense_detail_vendor_name,
               e.category_id AS expense_detail_category_id,
               ec.name AS expense_detail_category_name,
               ec.cost_type AS expense_detail_cost_type,
               e.amount_netto AS expense_detail_amount_netto,
               e.vat_rate AS expense_detail_vat_rate,
               e.date AS expense_detail_date,
               e.month AS expense_detail_month,
               e.year AS expense_detail_year,
               e.receipt_id AS detail_receipt_id,
               e.notes AS expense_detail_notes,
               e.import_key AS expense_detail_import_key,
               r.id AS receipt_detail_id,
               r.vendor_id AS receipt_detail_vendor_id,
               r.file_path AS receipt_detail_file_path,
               r.mime_type AS receipt_detail_mime_type,
               r.invoice_number AS receipt_detail_invoice_number,
               r.document_date AS receipt_detail_document_date,
               r.gross_amount AS receipt_detail_gross_amount,
               r.vat_amount AS receipt_detail_vat_amount,
               r.status AS receipt_detail_status,
               r.notes AS receipt_detail_notes,
               rt.id AS receipt_task_id,
               rt.status AS receipt_task_status,
               rt.note AS receipt_task_note,
               rt.created_at AS receipt_task_created_at,
               {bl_detail_select}
        FROM bank_transaction bt
        LEFT JOIN vendor v ON v.id = bt.vendor_id
        LEFT JOIN expense e ON e.id = bt.expense_id
        LEFT JOIN vendor ev ON ev.id = e.vendor_id
        LEFT JOIN category ec ON ec.id = e.category_id
        LEFT JOIN receipt r ON r.id = e.receipt_id
        LEFT JOIN receipt_task rt ON rt.id = (
            SELECT rt2.id
            FROM receipt_task rt2
            WHERE rt2.expense_id = e.id
              AND rt2.status = 'open'
            ORDER BY rt2.created_at DESC, rt2.id DESC
            LIMIT 1
        )
        {bl_detail_join}
        WHERE {where_base} AND {status_condition}
        ORDER BY bt.date DESC, bt.amount DESC, bt.id
        LIMIT ?
        OFFSET ?
        """,
        [*params, *status_params, limit, offset],
    )).fetchall()

    items: list[FyrstMatchReviewItem] = []
    for row in item_rows:
        reconciliation_status, reconciliation_label, receipt_check, receipt_issue = _reconciliation_state(row)
        items.append(FyrstMatchReviewItem(
            id=str(row['id']),
            date=str(row['date']),
            month=int(row['month']),
            year=int(row['year']),
            direction=row['direction'] if 'direction' in row.keys() else None,
            counterparty=str(row['counterparty']),
            purpose=str(row['purpose']),
            amount=float(row['amount']),
            status=str(row['status']),
            source_file=str(row['source_file']),
            vendor_id=row['vendor_id'],
            vendor_name=row['vendor_name'],
            expense_id=row['expense_id'],
            expense_vendor_name=row['expense_vendor_name'],
            reconciliation_status=reconciliation_status,
            reconciliation_label=reconciliation_label,
            receipt_check=receipt_check,
            receipt_issue=receipt_issue,
            expense_detail=_expense_detail_from_row(row),
            receipt_detail=_receipt_detail_from_row(row),
            receipt_task=_receipt_task_from_row(row),
            belegtransaktion_detail=_belegtransaktion_detail_from_row(row),
            vendor_suggestions=await _vendor_suggestions(db, row, 3) if status == 'unmatched' and include_suggestions else [],
            expense_suggestions=await _expense_suggestions(db, row, 5) if status == 'unmatched' and include_suggestions else [],
            beleg_suggestions=await _belegtransaktion_suggestions(db, row, 5) if status == 'unmatched' and include_suggestions else [],
        ))

    return FyrstMatchReviewResult(
        summary=FyrstMatchReviewSummary(
            year=year,
            status=status,
            total=int(summary['total'] or 0),
            unmatched_count=int(summary['unmatched_count'] or 0),
            matched_count=int(summary['matched_count'] or 0),
            ignored_count=int(summary['ignored_count'] or 0),
            missing_receipt_count=int(summary['missing_receipt_count'] or 0),
        ),
        items=items,
    )


async def fetch_fyrst_receipt_tasks(
    db: aiosqlite.Connection,
    *,
    year: Optional[int],
    status: str = 'open',
    sort: str = 'priority',
    limit: int = 50,
    offset: int = 0,
) -> FyrstReceiptTaskListResult:
    if status not in _VALID_TASK_STATUS:
        raise ValueError('Ungueltiger Beleg-Aufgaben-Status.')
    if sort not in _VALID_TASK_SORT:
        raise ValueError('Ungueltige Beleg-Aufgaben-Sortierung.')
    db.row_factory = aiosqlite.Row
    params: list[object] = []
    conditions = ["rt.source = 'fyrst_matching'"]
    if year is not None:
        conditions.append('COALESCE(bt.year, e.year) = ?')
        params.append(year)
    where_base = ' AND '.join(conditions)
    summary = await (await db.execute(
        f"""
        SELECT
          COUNT(*) AS total,
          SUM(CASE WHEN rt.status = 'open' THEN 1 ELSE 0 END) AS open_count,
          SUM(CASE WHEN rt.status = 'resolved' THEN 1 ELSE 0 END) AS resolved_count,
          SUM(CASE WHEN rt.status = 'cancelled' THEN 1 ELSE 0 END) AS cancelled_count
        FROM receipt_task rt
        LEFT JOIN bank_transaction bt ON bt.id = rt.bank_transaction_id
        LEFT JOIN expense e ON e.id = rt.expense_id
        WHERE {where_base}
        """,
        params,
    )).fetchone()
    status_condition = '' if status == 'all' else ' AND rt.status = ?'
    status_params: list[object] = [] if status == 'all' else [status]
    order_by = {
        'priority': """
          CASE rt.status WHEN 'open' THEN 0 WHEN 'cancelled' THEN 1 ELSE 2 END,
          age_days DESC,
          LOWER(COALESCE(v.name, ev.name, rt.vendor_id, '')),
          rt.created_at DESC,
          rt.id DESC
        """,
        'age_desc': """
          age_days DESC,
          CASE rt.status WHEN 'open' THEN 0 WHEN 'cancelled' THEN 1 ELSE 2 END,
          rt.created_at DESC,
          rt.id DESC
        """,
        'vendor': """
          LOWER(COALESCE(v.name, ev.name, rt.vendor_id, '')),
          CASE rt.status WHEN 'open' THEN 0 WHEN 'cancelled' THEN 1 ELSE 2 END,
          age_days DESC,
          rt.id DESC
        """,
    }[sort]
    rows = await (await db.execute(
        f"""
        SELECT rt.id, rt.status, rt.source, rt.bank_transaction_id, rt.expense_id,
               rt.vendor_id, COALESCE(rt.vendor_id, e.vendor_id) AS candidate_vendor_id,
               COALESCE(v.name, ev.name, rt.vendor_id) AS vendor_name,
               COALESCE(bt.amount, e.amount_netto, 0) AS amount,
               COALESCE(bt.date, e.date) AS booking_date,
               rt.created_at, rt.closed_at, rt.resolved_at, rt.resolved_receipt_id, rt.cancel_reason,
               r.invoice_number AS receipt_invoice_number,
               r.file_path AS receipt_file_path,
               rt.note,
               CAST(MAX(0, julianday(COALESCE(rt.closed_at, datetime('now'))) - julianday(rt.created_at)) AS INTEGER) AS age_days
        FROM receipt_task rt
        LEFT JOIN bank_transaction bt ON bt.id = rt.bank_transaction_id
        LEFT JOIN expense e ON e.id = rt.expense_id
        LEFT JOIN vendor v ON v.id = rt.vendor_id
        LEFT JOIN vendor ev ON ev.id = e.vendor_id
        LEFT JOIN receipt r ON r.id = rt.resolved_receipt_id
        WHERE {where_base}{status_condition}
        ORDER BY {order_by}
        LIMIT ?
        OFFSET ?
        """,
        [*params, *status_params, limit, offset],
    )).fetchall()
    candidate_receipts_by_task: dict[str, list[FyrstReceiptTaskCandidateReceipt]] = {}
    open_task_rows = [row for row in rows if row['status'] == 'open']
    for row in open_task_rows:
        vendor_id = row['candidate_vendor_id']
        receipt_rows = await (await db.execute(
            """
            SELECT id, vendor_id, file_path, invoice_number, document_date, gross_amount, status
            FROM receipt
            WHERE status != 'linked'
              AND (vendor_id IS NULL OR vendor_id = ?)
            ORDER BY
              CASE WHEN vendor_id = ? THEN 0 ELSE 1 END,
              COALESCE(document_date, created_at) DESC,
              id DESC
            LIMIT 5
            """,
            (vendor_id, vendor_id),
        )).fetchall()
        candidate_receipts_by_task[str(row['id'])] = [
            FyrstReceiptTaskCandidateReceipt(
                id=str(receipt['id']),
                vendor_id=receipt['vendor_id'],
                file_path=receipt['file_path'],
                invoice_number=receipt['invoice_number'],
                document_date=receipt['document_date'],
                gross_amount=float(receipt['gross_amount']) if receipt['gross_amount'] is not None else None,
                status=str(receipt['status']),
            )
            for receipt in receipt_rows
        ]

    items = [
        FyrstReceiptTaskListItem(
            id=str(row['id']),
            status=str(row['status']),
            source=str(row['source']),
            bank_transaction_id=row['bank_transaction_id'],
            expense_id=str(row['expense_id']),
            vendor_id=row['vendor_id'],
            vendor_name=row['vendor_name'],
            amount=float(row['amount'] or 0),
            booking_date=row['booking_date'],
            created_at=str(row['created_at']),
            closed_at=row['closed_at'],
            resolved_at=row['resolved_at'],
            resolved_receipt_id=row['resolved_receipt_id'],
            cancel_reason=row['cancel_reason'],
            receipt_invoice_number=row['receipt_invoice_number'],
            receipt_file_path=row['receipt_file_path'],
            note=row['note'],
            age_days=int(row['age_days'] or 0),
            candidate_receipts=candidate_receipts_by_task.get(str(row['id']), []),
            history=[],
        )
        for row in rows
    ]
    history_by_task = await _fetch_receipt_task_history(db, [item.id for item in items])
    for item in items:
        item.history = history_by_task.get(item.id, [])
    return FyrstReceiptTaskListResult(
        summary=FyrstReceiptTaskListSummary(
            year=year,
            status=status,
            total=int(summary['total'] or 0),
            open_count=int(summary['open_count'] or 0),
            resolved_count=int(summary['resolved_count'] or 0),
            cancelled_count=int(summary['cancelled_count'] or 0),
        ),
        items=items,
    )


async def match_fyrst_booking_to_expense(
    db: aiosqlite.Connection,
    *,
    booking_id: str,
    expense_id: str,
    confirmed: bool,
) -> FyrstMatchActionResult:
    if not confirmed:
        raise ValueError('Matching muss explizit bestaetigt werden.')
    await db.execute('BEGIN IMMEDIATE')
    booking = await _fetch_booking_for_update(db, booking_id)
    expense = await _fetch_expense(db, expense_id)
    if booking['direction'] != 'outflow':
        raise ValueError('Nur Ausgangs-Bankbuchungen koennen mit Ausgaben-Expenses gematcht werden.')
    if booking['status'] == 'ignored':
        raise ValueError('Ignorierte Rohbuchung zuerst per Undo zuruecksetzen.')
    if booking['status'] == 'matched':
        if booking['expense_id'] == expense_id:
            return FyrstMatchActionResult(
                booking_id=booking_id,
                status='matched',
                vendor_id=booking['vendor_id'],
                expense_id=booking['expense_id'],
                note='Rohbuchung war bereits mit dieser Expense gematcht.',
            )
        raise ValueError('Rohbuchung ist bereits mit einer anderen Expense gematcht.')
    linked_id = await _expense_linked_elsewhere(db, expense_id, booking_id)
    if linked_id is not None:
        raise ValueError(f'Expense ist bereits mit Rohbuchung {linked_id} gematcht.')

    before = {
        'status': booking['status'],
        'vendor_id': booking['vendor_id'],
        'expense_id': booking['expense_id'],
    }
    await db.execute(
        """
        UPDATE bank_transaction
        SET status = 'matched', vendor_id = ?, expense_id = ?
        WHERE id = ? AND status = 'unmatched'
        """,
        (expense['vendor_id'], expense_id, booking_id),
    )
    after = {'status': 'matched', 'vendor_id': expense['vendor_id'], 'expense_id': expense_id}
    await append_audit(
        db,
        entity_type='bank_transaction',
        entity_id=booking_id,
        action='update',
        before=before,
        after=after,
        reason='FYRST-Rohbuchung manuell mit bestehender Expense gematcht. Keine Steuer-KZ-Ableitung.',
    )
    return FyrstMatchActionResult(
        booking_id=booking_id,
        status='matched',
        vendor_id=str(expense['vendor_id']),
        expense_id=expense_id,
        note='Rohbuchung wurde mit bestehender Expense gematcht.',
    )


async def match_fyrst_booking_to_belegtransaktion(
    db: aiosqlite.Connection,
    *,
    booking_id: str,
    belegtransaktion_id: str,
    confirmed: bool,
) -> FyrstMatchActionResult:
    """Bestätigt den Rückwärts-Link belegtransaktion.paid_via_bank_transaction_id.

    Additiver Matching-Weg neben match_fyrst_booking_to_expense: bank_transaction.expense_id
    bleibt NULL, der Beleg-Nachweis kommt stattdessen aus der verknüpften belegtransaktion.
    """
    if not confirmed:
        raise ValueError('Matching muss explizit bestätigt werden.')
    if not await _belegtransaktion_match_schema_available(db):
        raise ValueError('Belegtransaktion-Matching ist in dieser Datenbank nicht verfügbar (Schema unvollständig).')
    await db.execute('BEGIN IMMEDIATE')
    booking = await _fetch_booking_for_update(db, booking_id)
    beleg = await _fetch_belegtransaktion_for_update(db, belegtransaktion_id)
    if beleg['type'] != 'expense':
        raise ValueError('Nur Belegtransaktionen vom Typ expense können gematcht werden.')
    if bool(beleg['is_cancelled']):
        raise ValueError('Stornierte Belegtransaktionen können nicht gematcht werden.')
    if booking['direction'] != 'outflow':
        raise ValueError('Nur Ausgangs-Bankbuchungen können mit Belegtransaktionen gematcht werden.')
    if booking['status'] == 'ignored':
        raise ValueError('Ignorierte Rohbuchung zuerst per Undo zurücksetzen.')
    if booking['status'] == 'matched':
        if beleg['paid_via_bank_transaction_id'] == booking_id:
            return FyrstMatchActionResult(
                booking_id=booking_id,
                status='matched',
                vendor_id=booking['vendor_id'],
                expense_id=None,
                note='Rohbuchung war bereits mit dieser Belegtransaktion gematcht.',
                belegtransaktion_id=belegtransaktion_id,
            )
        raise ValueError('Rohbuchung ist bereits mit einer anderen Expense oder Belegtransaktion gematcht.')
    if beleg['paid_via_bank_transaction_id'] is not None and beleg['paid_via_bank_transaction_id'] != booking_id:
        raise ValueError(f"Belegtransaktion ist bereits mit Rohbuchung {beleg['paid_via_bank_transaction_id']} gematcht.")

    bank_before = {
        'status': booking['status'],
        'vendor_id': booking['vendor_id'],
        'expense_id': booking['expense_id'],
    }
    beleg_before = {
        'paid_via_bank_transaction_id': beleg['paid_via_bank_transaction_id'],
        'payment_status': beleg['payment_status'],
        'payment_date': beleg['payment_date'],
    }
    await db.execute(
        """
        UPDATE bank_transaction
        SET status = 'matched', vendor_id = ?, expense_id = NULL
        WHERE id = ? AND status = 'unmatched'
        """,
        (beleg['vendor_id'], booking_id),
    )
    await db.execute(
        """
        UPDATE belegtransaktion
        SET paid_via_bank_transaction_id = ?, payment_status = 'paid', payment_date = ?
        WHERE id = ?
          AND (paid_via_bank_transaction_id IS NULL OR paid_via_bank_transaction_id = ?)
        """,
        (booking_id, booking['date'], belegtransaktion_id, booking_id),
    )
    bank_after = {'status': 'matched', 'vendor_id': beleg['vendor_id'], 'expense_id': None}
    beleg_after = {'paid_via_bank_transaction_id': booking_id, 'payment_status': 'paid', 'payment_date': booking['date']}
    await append_audit(
        db,
        entity_type='bank_transaction',
        entity_id=booking_id,
        action='update',
        before=bank_before,
        after=bank_after,
        reason='FYRST-Rohbuchung manuell mit bestehender Belegtransaktion gematcht. Keine Steuer-KZ-Ableitung.',
    )
    await append_audit(
        db,
        entity_type='belegtransaktion',
        entity_id=belegtransaktion_id,
        action='update',
        before=beleg_before,
        after=beleg_after,
        reason='Belegtransaktion über FYRST-Matching mit Bankbuchung verknüpft. Keine Steuer-KZ-Ableitung.',
    )
    return FyrstMatchActionResult(
        booking_id=booking_id,
        status='matched',
        vendor_id=str(beleg['vendor_id']),
        expense_id=None,
        note='Rohbuchung wurde mit bestehender Belegtransaktion gematcht.',
        belegtransaktion_id=belegtransaktion_id,
    )


async def create_fyrst_missing_receipt_task(
    db: aiosqlite.Connection,
    *,
    booking_id: str,
    note: Optional[str],
    confirmed: bool,
) -> FyrstReceiptTaskActionResult:
    if not confirmed:
        raise ValueError('Beleg-Aufgabe muss explizit bestaetigt werden.')
    await db.execute('BEGIN IMMEDIATE')
    booking = await _fetch_booking_for_update(db, booking_id)
    if booking['status'] != 'matched' or not booking['expense_id']:
        raise ValueError('Beleg-Aufgabe ist nur fuer gematchte FYRST-Rohbuchungen mit Expense moeglich.')
    expense = await _fetch_expense(db, str(booking['expense_id']))
    if await _receipt_exists(db, expense['receipt_id']):
        raise ValueError('Diese Expense hat bereits einen Receipt-Link.')

    existing = await (await db.execute(
        """
        SELECT id, status, note, created_at
        FROM receipt_task
        WHERE expense_id = ?
          AND status = 'open'
        ORDER BY created_at DESC, id DESC
        LIMIT 1
        """,
        (expense['id'],),
    )).fetchone()
    if existing:
        return FyrstReceiptTaskActionResult(
            booking_id=booking_id,
            expense_id=str(expense['id']),
            task_id=str(existing['id']),
            status=str(existing['status']),
            note='Offene Beleg-Aufgabe existiert bereits.',
        )

    task_id = 'rt-' + uuid.uuid4().hex[:12]
    task_note = (note or '').strip()[:1000] or None
    after = {
        'id': task_id,
        'source': 'fyrst_matching',
        'bank_transaction_id': booking_id,
        'expense_id': expense['id'],
        'vendor_id': expense['vendor_id'],
        'status': 'open',
        'note': task_note,
    }
    await db.execute(
        """
        INSERT INTO receipt_task
          (id, source, bank_transaction_id, expense_id, vendor_id, status, note)
        VALUES (?, 'fyrst_matching', ?, ?, ?, 'open', ?)
        """,
        (task_id, booking_id, expense['id'], expense['vendor_id'], task_note),
    )
    await append_audit(
        db,
        entity_type='receipt_task',
        entity_id=task_id,
        action='create',
        before=None,
        after=after,
        reason='Beleg-Aufgabe aus FYRST-Klaerfall angelegt. Keine Steuer-KZ-Ableitung.',
    )
    return FyrstReceiptTaskActionResult(
        booking_id=booking_id,
        expense_id=str(expense['id']),
        task_id=task_id,
        status='open',
        note='Beleg-Aufgabe wurde angelegt. Der FYRST-Klaerfall bleibt offen bis ein echter Receipt verknuepft ist.',
    )


async def link_fyrst_missing_receipt(
    db: aiosqlite.Connection,
    *,
    booking_id: str,
    receipt_id: str,
    confirmed: bool,
) -> FyrstReceiptLinkActionResult:
    if not confirmed:
        raise ValueError('Receipt-Verknuepfung muss explizit bestaetigt werden.')
    await db.execute('BEGIN IMMEDIATE')
    booking = await _fetch_booking_for_update(db, booking_id)
    if booking['status'] != 'matched' or not booking['expense_id']:
        raise ValueError('Receipt kann nur mit gematchten FYRST-Rohbuchungen mit Expense verknuepft werden.')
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
    changed_at = await _now_sqlite(db)
    receipt_after_vendor_id = receipt['vendor_id'] or expense['vendor_id']
    await db.execute(
        'UPDATE expense SET receipt_id = ? WHERE id = ?',
        (receipt_id, expense['id']),
    )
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
        reason='Receipt aus FYRST-Klaerfall mit bestehender Expense verknuepft. Keine Steuer-KZ-Ableitung.',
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
    return FyrstReceiptLinkActionResult(
        booking_id=booking_id,
        expense_id=str(expense['id']),
        receipt_id=receipt_id,
        note='Receipt wurde verknuepft. Der FYRST-Klaerfall verschwindet aus dem Filter Fehlender Beleg.',
    )


async def cancel_fyrst_receipt_task(
    db: aiosqlite.Connection,
    *,
    task_id: str,
    reason: Optional[str],
    confirmed: bool,
) -> FyrstReceiptTaskStatusActionResult:
    if not confirmed:
        raise ValueError('Beleg-Aufgabe stornieren muss explizit bestaetigt werden.')
    await db.execute('BEGIN IMMEDIATE')
    task = await _fetch_receipt_task_for_update(db, task_id)
    if task['source'] != 'fyrst_matching':
        raise ValueError('Nur FYRST-Beleg-Aufgaben koennen hier storniert werden.')
    if task['status'] != 'open':
        raise ValueError('Nur offene Beleg-Aufgaben koennen storniert werden.')
    changed_at = await _now_sqlite(db)
    reason_text = (reason or '').strip()[:500] or None
    before = dict(task)
    after = {
        **before,
        'status': 'cancelled',
        'closed_at': changed_at,
        'cancel_reason': reason_text,
    }
    await db.execute(
        """
        UPDATE receipt_task
        SET status = 'cancelled',
            closed_at = ?,
            cancel_reason = ?
        WHERE id = ?
          AND status = 'open'
        """,
        (changed_at, reason_text, task_id),
    )
    await append_audit(
        db,
        entity_type='receipt_task',
        entity_id=task_id,
        action='update',
        before=before,
        after=after,
        reason='Beleg-Aufgabe aus FYRST-Klaerfall storniert. Keine Steuer-KZ-Ableitung.',
    )
    return FyrstReceiptTaskStatusActionResult(
        task_id=task_id,
        status='cancelled',
        note='Beleg-Aufgabe wurde storniert. Der FYRST-Klaerfall selbst bleibt datenbasiert unveraendert.',
    )


async def cancel_fyrst_receipt_tasks_bulk(
    db: aiosqlite.Connection,
    *,
    task_ids: list[str],
    reason: Optional[str],
    confirmed: bool,
) -> FyrstReceiptTaskBulkStatusActionResult:
    if not confirmed:
        raise ValueError('Sammel-Storno von Beleg-Aufgaben muss explizit bestaetigt werden.')
    unique_ids: list[str] = []
    seen: set[str] = set()
    for raw_id in task_ids:
        task_id = str(raw_id or '').strip()
        if task_id and task_id not in seen:
            seen.add(task_id)
            unique_ids.append(task_id)
    if not unique_ids:
        raise ValueError('Mindestens eine Beleg-Aufgabe muss ausgewaehlt werden.')
    if len(unique_ids) > 200:
        raise ValueError('Maximal 200 Beleg-Aufgaben koennen gleichzeitig bearbeitet werden.')

    await db.execute('BEGIN IMMEDIATE')
    placeholders = ','.join('?' for _unused in unique_ids)
    rows = await (
        await db.execute(
            f'SELECT * FROM receipt_task WHERE id IN ({placeholders})',
            unique_ids,
        )
    ).fetchall()
    by_id = {str(row['id']): row for row in rows}
    missing_ids = [task_id for task_id in unique_ids if task_id not in by_id]
    if missing_ids:
        raise ValueError(f'Beleg-Aufgabe nicht gefunden: {", ".join(missing_ids[:5])}')

    invalid_sources = [task_id for task_id in unique_ids if by_id[task_id]['source'] != 'fyrst_matching']
    if invalid_sources:
        raise ValueError('Nur FYRST-Beleg-Aufgaben koennen hier gesammelt storniert werden.')

    changed_at = await _now_sqlite(db)
    updated_ids: list[str] = []
    skipped_count = 0
    reason_text = (reason or '').strip()[:500] or None
    for task_id in unique_ids:
        task = by_id[task_id]
        if task['status'] != 'open':
            skipped_count += 1
            continue
        before = dict(task)
        after = {
            **before,
            'status': 'cancelled',
            'closed_at': changed_at,
            'cancel_reason': reason_text,
            'bulk': True,
        }
        await db.execute(
            """
            UPDATE receipt_task
            SET status = 'cancelled',
                closed_at = ?,
                cancel_reason = ?
            WHERE id = ?
              AND status = 'open'
            """,
            (changed_at, reason_text, task_id),
        )
        await append_audit(
            db,
            entity_type='receipt_task',
            entity_id=task_id,
            action='update',
            before=before,
            after=after,
            reason='Sammel-Storno aus FYRST-Beleg-Aufgaben. Keine Steuer-KZ-Ableitung.',
        )
        updated_ids.append(task_id)

    return FyrstReceiptTaskBulkStatusActionResult(
        requested_count=len(unique_ids),
        updated_count=len(updated_ids),
        skipped_count=skipped_count,
        task_ids=updated_ids,
        status='cancelled',
        note='Sammel-Storno abgeschlossen. Es wurden nur receipt_task-Statuswerte geaendert, keine Belege erzeugt und keine Steuer-Kennziffern abgeleitet.',
    )


async def reopen_fyrst_receipt_task(
    db: aiosqlite.Connection,
    *,
    task_id: str,
    reason: Optional[str],
    confirmed: bool,
) -> FyrstReceiptTaskStatusActionResult:
    if not confirmed:
        raise ValueError('Wiedereroeffnen der Beleg-Aufgabe muss explizit bestaetigt werden.')
    await db.execute('BEGIN IMMEDIATE')
    task = await _fetch_receipt_task_for_update(db, task_id)
    if task['source'] != 'fyrst_matching':
        raise ValueError('Nur FYRST-Beleg-Aufgaben koennen hier wieder geoeffnet werden.')
    if task['status'] != 'cancelled':
        raise ValueError('Nur stornierte Beleg-Aufgaben koennen wieder geoeffnet werden.')
    expense = await _fetch_expense(db, str(task['expense_id']))
    if await _receipt_exists(db, expense['receipt_id']):
        raise ValueError('Diese Expense hat bereits einen Receipt-Link. Die Beleg-Aufgabe kann nicht wieder geoeffnet werden.')
    existing_open = await (await db.execute(
        """
        SELECT id
        FROM receipt_task
        WHERE expense_id = ?
          AND status = 'open'
          AND id <> ?
        LIMIT 1
        """,
        (task['expense_id'], task_id),
    )).fetchone()
    if existing_open:
        raise ValueError('Fuer diese Expense existiert bereits eine offene Beleg-Aufgabe.')
    reason_text = (reason or '').strip()[:500] or None
    before = dict(task)
    after = {
        **before,
        'status': 'open',
        'closed_at': None,
        'cancel_reason': None,
        'reopen_reason': reason_text,
    }
    await db.execute(
        """
        UPDATE receipt_task
        SET status = 'open',
            closed_at = NULL,
            cancel_reason = NULL
        WHERE id = ?
          AND status = 'cancelled'
        """,
        (task_id,),
    )
    await append_audit(
        db,
        entity_type='receipt_task',
        entity_id=task_id,
        action='update',
        before=before,
        after=after,
        reason='Beleg-Aufgabe wieder geoeffnet. Keine Steuer-KZ-Ableitung.',
    )
    return FyrstReceiptTaskStatusActionResult(
        task_id=task_id,
        status='open',
        note='Beleg-Aufgabe wurde wieder geoeffnet. Es wurden keine Belege erzeugt und keine Steuer-Kennziffern abgeleitet.',
    )


async def ignore_fyrst_booking(
    db: aiosqlite.Connection,
    *,
    booking_id: str,
    reason: Optional[str],
    confirmed: bool,
) -> FyrstMatchActionResult:
    if not confirmed:
        raise ValueError('Ignorieren muss explizit bestaetigt werden.')
    await db.execute('BEGIN IMMEDIATE')
    booking = await _fetch_booking_for_update(db, booking_id)
    if booking['status'] == 'matched':
        raise ValueError('Gematchte Rohbuchung zuerst per Undo zuruecksetzen.')
    if booking['status'] == 'ignored':
        return FyrstMatchActionResult(
            booking_id=booking_id,
            status='ignored',
            vendor_id=booking['vendor_id'],
            expense_id=booking['expense_id'],
            note='Rohbuchung war bereits ignoriert.',
        )
    before = {'status': booking['status'], 'vendor_id': booking['vendor_id'], 'expense_id': booking['expense_id']}
    await db.execute(
        "UPDATE bank_transaction SET status = 'ignored', vendor_id = NULL, expense_id = NULL WHERE id = ? AND status = 'unmatched'",
        (booking_id,),
    )
    after = {'status': 'ignored', 'vendor_id': None, 'expense_id': None}
    await append_audit(
        db,
        entity_type='bank_transaction',
        entity_id=booking_id,
        action='update',
        before=before,
        after={**after, 'reason': (reason or '').strip()[:500] or None},
        reason='FYRST-Rohbuchung manuell ignoriert.',
    )
    return FyrstMatchActionResult(
        booking_id=booking_id,
        status='ignored',
        vendor_id=None,
        expense_id=None,
        note='Rohbuchung wurde ignoriert.',
    )


async def undo_fyrst_booking_match(
    db: aiosqlite.Connection,
    *,
    booking_id: str,
    confirmed: bool,
) -> FyrstMatchActionResult:
    if not confirmed:
        raise ValueError('Undo muss explizit bestätigt werden.')
    await db.execute('BEGIN IMMEDIATE')
    booking = await _fetch_booking_for_update(db, booking_id)
    if booking['status'] == 'unmatched':
        return FyrstMatchActionResult(
            booking_id=booking_id,
            status='unmatched',
            vendor_id=None,
            expense_id=None,
            note='Rohbuchung war bereits offen.',
        )

    linked_beleg = await (await db.execute(
        """
        SELECT id, paid_via_bank_transaction_id, payment_status, payment_date
        FROM belegtransaktion
        WHERE paid_via_bank_transaction_id = ?
        """,
        (booking_id,),
    )).fetchone() if await _belegtransaktion_match_schema_available(db) else None
    if linked_beleg is not None:
        audit_row = await (await db.execute(
            """
            SELECT before_json, after_json FROM audit_log
            WHERE entity_type = 'belegtransaktion' AND entity_id = ?
            ORDER BY changed_at DESC, rowid DESC
            LIMIT 1
            """,
            (linked_beleg['id'],),
        )).fetchone()
        # Fail-safe statt fail-open: nur restaurieren, wenn ein Audit-Eintrag existiert,
        # der GENAU diesen Booking-Link beschreibt (after_json referenziert booking_id) und
        # einen validen Vorzustand trägt. Sonst abbrechen statt einen Zustand zu erfinden.
        if audit_row is None:
            raise ValueError('Undo nicht möglich: kein Audit-Eintrag für den Belegtransaktion-Link gefunden.')
        after = _json_obj(audit_row['after_json'])
        if after.get('paid_via_bank_transaction_id') != booking_id:
            raise ValueError('Undo nicht möglich: Audit-Eintrag der Belegtransaktion passt nicht zu dieser Rohbuchung.')
        restore = _json_obj(audit_row['before_json'])
        if not audit_row['before_json'] or not restore:
            raise ValueError('Undo nicht möglich: Vorzustand der Belegtransaktion ist im Audit-Log nicht auffindbar.')
        if not _BL_UNDO_RESTORE_KEYS.issubset(restore.keys()):
            # Ein Teil-Snapshot (z.B. nur paid_via_bank_transaction_id) darf NIE dazu führen,
            # dass ein fehlender payment_status/payment_date-Key still zu 'unknown'/NULL wird -
            # das wäre wieder das erfundene Vorzustand-Problem, nur eine Ebene tiefer.
            raise ValueError('Undo nicht möglich: Vorzustand der Belegtransaktion im Audit-Log ist unvollständig.')
        restored_paid_via = restore.get('paid_via_bank_transaction_id')
        restored_payment_status = restore.get('payment_status') or 'unknown'
        restored_payment_date = restore.get('payment_date')
        beleg_before = {
            'paid_via_bank_transaction_id': linked_beleg['paid_via_bank_transaction_id'],
            'payment_status': linked_beleg['payment_status'],
            'payment_date': linked_beleg['payment_date'],
        }
        await db.execute(
            """
            UPDATE belegtransaktion
            SET paid_via_bank_transaction_id = ?, payment_status = ?, payment_date = ?
            WHERE id = ?
            """,
            (restored_paid_via, restored_payment_status, restored_payment_date, linked_beleg['id']),
        )
        await append_audit(
            db,
            entity_type='belegtransaktion',
            entity_id=str(linked_beleg['id']),
            action='update',
            before=beleg_before,
            after={
                'paid_via_bank_transaction_id': restored_paid_via,
                'payment_status': restored_payment_status,
                'payment_date': restored_payment_date,
            },
            reason='Belegtransaktion-Link durch FYRST-Undo auf den Vorzustand zurückgesetzt.',
        )

    before = {'status': booking['status'], 'vendor_id': booking['vendor_id'], 'expense_id': booking['expense_id']}
    await db.execute(
        "UPDATE bank_transaction SET status = 'unmatched', vendor_id = NULL, expense_id = NULL WHERE id = ?",
        (booking_id,),
    )
    after = {'status': 'unmatched', 'vendor_id': None, 'expense_id': None}
    await append_audit(
        db,
        entity_type='bank_transaction',
        entity_id=booking_id,
        action='update',
        before=before,
        after=after,
        reason='FYRST-Rohbuchung per Undo wieder in die Review-Liste gelegt.',
    )
    return FyrstMatchActionResult(
        booking_id=booking_id,
        status='unmatched',
        vendor_id=None,
        expense_id=None,
        note='Rohbuchung ist wieder offen.',
    )
