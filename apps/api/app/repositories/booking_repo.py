"""
Booking-Repository: Liest bank_transaction-Daten read-only.

Zuverlässige Felder (immer gefüllt):
  date, counterparty, purpose, amount, status, source_file

Bedingt gefüllt:
  vendor_id / vendor_name  — nur bei status='matched'
  expense_id               — nur bei status='matched'
  receipt_id / receipt_status — nur wenn die gematchte Expense einen echten Beleg hat

Nicht im Response:
  import_key  — interner Deduplizierungs-Key, kein fachlicher Wert
  month/year  — in date enthalten; für DB-seitige Filter genutzt

Status-Werte: 'matched' | 'unmatched' | 'ignored'
"""
import aiosqlite
from typing import List, Optional
from dataclasses import dataclass
from datetime import date, datetime
import uuid

from app.repositories.audit_repo import append_audit


@dataclass
class BookingMatchSuggestion:
    id: str
    kind: str
    confidence: int
    label: str
    detail: str
    source: str
    amount_delta: Optional[float]
    payment_source: Optional[str]
    payment_external_id: Optional[str]
    payment_occurred_at: Optional[str]
    payment_gross_amount: Optional[float]
    payment_fee_amount: Optional[float]
    payment_net_amount: Optional[float]
    receipt_id: Optional[str]
    receipt_invoice_number: Optional[str]
    receipt_document_date: Optional[str]
    receipt_gross_amount: Optional[float]
    receipt_file_path: Optional[str]
    actionable: bool
    order_id: Optional[str] = None
    order_external_id: Optional[str] = None
    order_number: Optional[str] = None
    order_date: Optional[str] = None
    order_status: Optional[str] = None
    order_total_brutto: Optional[float] = None
    order_currency: Optional[str] = None
    review_status: Optional[str] = None
    review_note: Optional[str] = None
    reviewed_at: Optional[str] = None


@dataclass
class BookingResult:
    id: str
    date: str
    counterparty: str
    purpose: str
    amount: float
    direction: Optional[str]
    status: str
    source_file: str
    vendor_id: Optional[str]
    vendor_name: Optional[str]  # None wenn unmatched/ignored
    expense_cost_type: Optional[str]
    has_expense: bool
    expense_id: Optional[str]
    expense_amount_netto: Optional[float]
    receipt_id: Optional[str]
    receipt_status: Optional[str]
    receipt_document_type: Optional[str]
    receipt_file_path: Optional[str]
    receipt_invoice_number: Optional[str]
    receipt_document_date: Optional[str]
    receipt_gross_amount: Optional[float]
    receipt_vat_amount: Optional[float]
    open_receipt_task_id: Optional[str]
    open_receipt_task_note: Optional[str]
    matching_review_status: Optional[str]
    matching_reviewed_at: Optional[str]
    matching_suggestions: list[BookingMatchSuggestion]


@dataclass
class BookingMatchReviewResult:
    booking: BookingResult
    note: str


@dataclass
class DocumentMatchRunResult:
    id: str
    scope_year: Optional[int]
    status: str
    bookings_scanned: int
    suggestions_active: int
    suggestions_created: int
    suggestions_updated: int
    suggestions_stale: int
    error_count: int
    message: str


_SELECT_SQL = """
    SELECT
        bt.id,
        bt.date,
        bt.counterparty,
        bt.purpose,
        bt.amount,
        bt.direction AS booking_direction,
        bt.status,
        bt.source_file,
        bt.vendor_id AS booking_vendor_id,
        v.name AS vendor_name,
        ec.cost_type AS expense_cost_type,
        CASE
            WHEN bt.status = 'matched' AND e.id IS NOT NULL THEN 1
            ELSE 0
        END AS has_expense,
        e.id AS expense_id,
        e.amount_netto AS expense_amount_netto,
        r.id AS receipt_id,
        r.status AS receipt_status,
        r.document_type AS receipt_document_type,
        r.file_path AS receipt_file_path,
        r.invoice_number AS receipt_invoice_number,
        r.document_date AS receipt_document_date,
        r.gross_amount AS receipt_gross_amount,
        r.vat_amount AS receipt_vat_amount,
        rt.id AS open_receipt_task_id,
        rt.note AS open_receipt_task_note,
        (
            SELECT dmr.status
            FROM document_match_review dmr
            WHERE dmr.bank_transaction_id = bt.id
            ORDER BY dmr.updated_at DESC, dmr.decided_at DESC, dmr.id DESC
            LIMIT 1
        ) AS matching_review_status,
        (
            SELECT dmr.updated_at
            FROM document_match_review dmr
            WHERE dmr.bank_transaction_id = bt.id
            ORDER BY dmr.updated_at DESC, dmr.decided_at DESC, dmr.id DESC
            LIMIT 1
        ) AS matching_reviewed_at
    FROM bank_transaction bt
    LEFT JOIN vendor v ON v.id = bt.vendor_id AND bt.status = 'matched'
    LEFT JOIN expense e ON e.id = bt.expense_id AND bt.status = 'matched'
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
"""


def _booking_result_from_row(r: aiosqlite.Row) -> BookingResult:
    keys = set(r.keys())
    return BookingResult(
        id=str(r['id']),
        date=str(r['date']),
        counterparty=str(r['counterparty']),
        purpose=str(r['purpose']),
        amount=float(r['amount']),
        direction=r['booking_direction'],
        status=str(r['status']),
        source_file=str(r['source_file']),
        vendor_id=r['booking_vendor_id'],
        vendor_name=r['vendor_name'],
        expense_cost_type=r['expense_cost_type'],
        has_expense=bool(r['has_expense']),
        expense_id=r['expense_id'],
        expense_amount_netto=float(r['expense_amount_netto']) if r['expense_amount_netto'] is not None else None,
        receipt_id=r['receipt_id'],
        receipt_status=r['receipt_status'],
        receipt_document_type=r['receipt_document_type'],
        receipt_file_path=r['receipt_file_path'],
        receipt_invoice_number=r['receipt_invoice_number'],
        receipt_document_date=r['receipt_document_date'],
        receipt_gross_amount=float(r['receipt_gross_amount']) if r['receipt_gross_amount'] is not None else None,
        receipt_vat_amount=float(r['receipt_vat_amount']) if r['receipt_vat_amount'] is not None else None,
        open_receipt_task_id=r['open_receipt_task_id'],
        open_receipt_task_note=r['open_receipt_task_note'],
        matching_review_status=r['matching_review_status'] if 'matching_review_status' in keys else None,
        matching_reviewed_at=r['matching_reviewed_at'] if 'matching_reviewed_at' in keys else None,
        matching_suggestions=[],
    )


async def _hydrate_suggestions(db: aiosqlite.Connection, results: list[BookingResult]) -> list[BookingResult]:
    for result in results:
        result.matching_suggestions = await fetch_booking_match_suggestions(db, result)
    return results


async def fetch_bookings(
    db: aiosqlite.Connection,
    status: Optional[str] = None,
    search: Optional[str] = None,
    year: Optional[int] = None,
) -> List[BookingResult]:
    conditions: List[str] = []
    params: List[object] = []

    if status:
        conditions.append('bt.status = ?')
        params.append(status)

    if year:
        conditions.append('bt.year = ?')
        params.append(year)

    if search:
        conditions.append(
            "(LOWER(bt.counterparty) LIKE ? OR LOWER(bt.purpose) LIKE ?)"
        )
        pattern = '%{}%'.format(search.lower())
        params.extend([pattern, pattern])

    where  = 'WHERE {}'.format(' AND '.join(conditions)) if conditions else ''
    order  = 'ORDER BY bt.date DESC, bt.amount DESC'

    sql = '{} {} {}'.format(_SELECT_SQL, where, order)

    async with db.execute(sql, params) as cur:
        rows = await cur.fetchall()

    return await _hydrate_suggestions(db, [_booking_result_from_row(r) for r in rows])


async def fetch_booking_by_id(
    db: aiosqlite.Connection,
    booking_id: str,
) -> Optional[BookingResult]:
    row = await (await db.execute(
        '{} WHERE bt.id = ? LIMIT 1'.format(_SELECT_SQL),
        (booking_id,),
    )).fetchone()
    if row is None:
        return None
    results = await _hydrate_suggestions(db, [_booking_result_from_row(row)])
    return results[0]


def _round_money(value: float) -> float:
    return round(float(value) + 0.0000001, 2)


def _abs_money(value: Optional[float]) -> Optional[float]:
    if value is None:
        return None
    return _round_money(abs(float(value)))


def _money_delta(left: Optional[float], right: Optional[float]) -> Optional[float]:
    left_abs = _abs_money(left)
    right_abs = _abs_money(right)
    if left_abs is None or right_abs is None:
        return None
    return _round_money(left_abs - right_abs)


def _iso_date(value: Optional[str]) -> Optional[date]:
    if not value:
        return None
    try:
        return datetime.strptime(value[:10], '%Y-%m-%d').date()
    except ValueError:
        return None


def _date_distance(left: Optional[str], right: Optional[str]) -> Optional[int]:
    left_date = _iso_date(left)
    right_date = _iso_date(right)
    if not left_date or not right_date:
        return None
    return abs((left_date - right_date).days)


def _text_tokens(value: str) -> set[str]:
    normalized = ''.join(ch.lower() if ch.isalnum() else ' ' for ch in value)
    return {token for token in normalized.split() if len(token) >= 4}


def _match_tokens(value: str) -> set[str]:
    normalized = ''.join(ch.lower() if ch.isalnum() else ' ' for ch in value)
    return {token for token in normalized.split() if len(token) >= 2}


def _text_score(booking: BookingResult, *values: Optional[str]) -> int:
    booking_tokens = _text_tokens(' '.join([
        booking.counterparty or '',
        booking.purpose or '',
        booking.vendor_name or '',
    ]))
    if not booking_tokens:
        return 0
    candidate_tokens = _text_tokens(' '.join(value or '' for value in values))
    hits = booking_tokens.intersection(candidate_tokens)
    if len(hits) >= 2:
        return 10
    if len(hits) == 1:
        return 5
    return 0


def _order_identifier_score(
    booking: BookingResult,
    order: aiosqlite.Row,
    *context_values: Optional[str],
) -> int:
    identifiers = {
        token
        for token in _match_tokens(' '.join([
            str(order['order_number'] or ''),
            str(order['external_order_id'] or ''),
        ]))
        if any(ch.isdigit() for ch in token)
    }
    if not identifiers:
        return 0
    haystack = _match_tokens(' '.join([
        booking.counterparty or '',
        booking.purpose or '',
        booking.vendor_name or '',
        *(value or '' for value in context_values),
    ]))
    return 20 if identifiers.intersection(haystack) else 0


def _date_score(distance: Optional[int]) -> int:
    if distance is None:
        return 0
    if distance == 0:
        return 8
    if distance <= 3:
        return 6
    if distance <= 14:
        return 3
    return 0


def _actionable(booking: BookingResult, receipt_id: Optional[str]) -> bool:
    return (
        booking.status == 'matched'
        and booking.has_expense
        and booking.expense_id is not None
        and booking.receipt_id is None
        and receipt_id is not None
    )


def _normalized_direction(booking: BookingResult) -> Optional[str]:
    if booking.direction in {'inflow', 'outflow'}:
        return booking.direction
    return None


async def _best_unlinked_receipt_for_amount(
    db: aiosqlite.Connection,
    *,
    booking: BookingResult,
    gross_amount: Optional[float],
    tolerance: float,
) -> Optional[aiosqlite.Row]:
    direction = _normalized_direction(booking)
    if direction is None:
        return None
    amount = _abs_money(gross_amount)
    if amount is None:
        return None
    row = await (await db.execute(
        """
        SELECT r.id, r.invoice_number, r.document_date, r.gross_amount, r.file_path, r.vendor_id, r.notes
        FROM receipt r
        WHERE r.gross_amount IS NOT NULL
          AND ABS(ABS(r.gross_amount) - ?) <= ?
          AND r.status <> 'linked'
          AND NOT EXISTS (
              SELECT 1
              FROM expense linked_expense
              WHERE linked_expense.receipt_id = r.id
          )
          AND (? IS NULL OR r.vendor_id IS NULL OR r.vendor_id = ?)
          AND (
              (? = 'inflow' AND r.document_type = 'rechnungsausgang')
              OR (? = 'outflow' AND r.document_type IN ('rechnungseingang', 'sonstige', 'kasse'))
          )
          AND (
              r.document_date IS NULL
              OR date(r.document_date) BETWEEN date(?, '-30 day') AND date(?, '+30 day')
          )
        ORDER BY
          CASE WHEN r.vendor_id = ? THEN 0 WHEN r.vendor_id IS NULL THEN 1 ELSE 2 END,
          CASE WHEN r.document_date IS NULL THEN 30 ELSE ABS(julianday(r.document_date) - julianday(?)) END,
          r.created_at DESC,
          r.id DESC
        LIMIT 1
        """,
        (
            amount,
            tolerance,
            booking.vendor_id,
            booking.vendor_id,
            direction,
            direction,
            booking.date,
            booking.date,
            booking.vendor_id,
            booking.date,
        ),
    )).fetchone()
    return row


async def _best_woocommerce_order_for_amount(
    db: aiosqlite.Connection,
    *,
    booking: BookingResult,
    gross_amount: Optional[float],
    tolerance: float,
    context_values: tuple[Optional[str], ...] = (),
) -> Optional[aiosqlite.Row]:
    if _normalized_direction(booking) != 'inflow':
        return None
    amount = _abs_money(gross_amount)
    if amount is None:
        return None
    rows = await (await db.execute(
        """
        SELECT
            id,
            external_order_id,
            order_number,
            date,
            status,
            paid,
            products_json,
            total_brutto,
            currency
        FROM customer_order_snapshot
        WHERE source = 'woocommerce'
          AND paid = 1
          AND total_brutto IS NOT NULL
          AND ABS(ABS(total_brutto) - ?) <= ?
          AND (currency IS NULL OR TRIM(currency) = '' OR UPPER(TRIM(currency)) = 'EUR')
          AND (
              date IS NULL
              OR date(date) BETWEEN date(?, '-30 day') AND date(?, '+30 day')
          )
        ORDER BY
          CASE WHEN date IS NULL THEN 30 ELSE ABS(julianday(date) - julianday(?)) END,
          updated_at DESC,
          id DESC
        """,
        (amount, tolerance, booking.date, booking.date, booking.date),
    )).fetchall()
    if not rows:
        return None

    scored_rows: list[tuple[int, int, int, str, aiosqlite.Row]] = []
    for row in rows:
        identifier_score = _order_identifier_score(booking, row, *context_values)
        if identifier_score <= 0:
            continue
        scored_rows.append((
            identifier_score,
            _text_score(
                booking,
                row['order_number'],
                row['external_order_id'],
                row['products_json'],
                row['status'],
                *context_values,
            ),
            -(_date_distance(booking.date, row['date']) or 30),
            str(row['id']),
            row,
        ))
    if not scored_rows:
        return None

    def score(item: tuple[int, int, int, str, aiosqlite.Row]) -> tuple[int, int, int, str]:
        return (
            item[0],
            item[1],
            item[2],
            item[3],
        )

    return max(scored_rows, key=score)[4]


def _order_fields(order: Optional[aiosqlite.Row]) -> dict[str, object]:
    if order is None:
        return {
            'order_id': None,
            'order_external_id': None,
            'order_number': None,
            'order_date': None,
            'order_status': None,
            'order_total_brutto': None,
            'order_currency': None,
        }
    return {
        'order_id': order['id'],
        'order_external_id': order['external_order_id'],
        'order_number': order['order_number'],
        'order_date': order['date'],
        'order_status': order['status'],
        'order_total_brutto': float(order['total_brutto']) if order['total_brutto'] is not None else None,
        'order_currency': order['currency'],
    }


def _order_label(order: Optional[aiosqlite.Row]) -> str:
    if order is None:
        return ''
    number = str(order['order_number'] or order['external_order_id'] or order['id'])
    return ' WooCommerce-Bestellung {} passt zum Bruttobetrag.'.format(number)


def _normalize_review_note(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    normalized = str(value).strip()
    return normalized[:500] or None


async def _review_rows_for_booking(
    db: aiosqlite.Connection,
    booking_id: str,
) -> dict[str, aiosqlite.Row]:
    rows = await (await db.execute(
        """
        SELECT suggestion_id, status, note, updated_at
        FROM document_match_review
        WHERE bank_transaction_id = ?
        """,
        (booking_id,),
    )).fetchall()
    return {str(row['suggestion_id']): row for row in rows}


def _apply_review_rows(
    suggestions: list[BookingMatchSuggestion],
    review_rows: dict[str, aiosqlite.Row],
) -> list[BookingMatchSuggestion]:
    for suggestion in suggestions:
        review = review_rows.get(suggestion.id)
        if review is None:
            continue
        suggestion.review_status = str(review['status'])
        suggestion.review_note = review['note']
        suggestion.reviewed_at = review['updated_at']
    return suggestions


def _suggestion_from_persisted_row(row: aiosqlite.Row) -> BookingMatchSuggestion:
    return BookingMatchSuggestion(
        id=str(row['suggestion_id']),
        kind=str(row['suggestion_kind']),
        confidence=int(row['confidence']),
        label=str(row['label']),
        detail=str(row['detail']),
        source=str(row['suggestion_source']),
        amount_delta=float(row['amount_delta']) if row['amount_delta'] is not None else None,
        payment_source=row['payment_source'],
        payment_external_id=row['payment_external_id'],
        payment_occurred_at=row['payment_occurred_at'],
        payment_gross_amount=float(row['payment_gross_amount']) if row['payment_gross_amount'] is not None else None,
        payment_fee_amount=float(row['payment_fee_amount']) if row['payment_fee_amount'] is not None else None,
        payment_net_amount=float(row['payment_net_amount']) if row['payment_net_amount'] is not None else None,
        receipt_id=row['receipt_id'],
        receipt_invoice_number=row['receipt_invoice_number'],
        receipt_document_date=row['receipt_document_date'],
        receipt_gross_amount=float(row['receipt_gross_amount']) if row['receipt_gross_amount'] is not None else None,
        receipt_file_path=row['receipt_file_path'],
        actionable=bool(row['actionable']),
        order_id=row['order_id'],
        order_external_id=row['order_external_id'],
        order_number=row['order_number'],
        order_date=row['order_date'],
        order_status=row['order_status'],
        order_total_brutto=float(row['order_total_brutto']) if row['order_total_brutto'] is not None else None,
        order_currency=row['order_currency'],
    )


async def _fetch_persisted_match_suggestions(
    db: aiosqlite.Connection,
    booking: BookingResult,
) -> list[BookingMatchSuggestion]:
    rows = await (await db.execute(
        """
        SELECT *
        FROM document_match_suggestion
        WHERE bank_transaction_id = ?
          AND status = 'active'
        ORDER BY confidence DESC, suggestion_kind, suggestion_id
        LIMIT 5
        """,
        (booking.id,),
    )).fetchall()
    if not rows:
        return []
    suggestions = [_suggestion_from_persisted_row(row) for row in rows]
    return _apply_review_rows(suggestions, await _review_rows_for_booking(db, booking.id))


async def fetch_booking_match_suggestions(
    db: aiosqlite.Connection,
    booking: BookingResult,
    *,
    tolerance: float = 0.02,
) -> list[BookingMatchSuggestion]:
    generated = await _generate_booking_match_suggestions(db, booking, tolerance=tolerance, apply_reviews=False)
    persisted = await _fetch_persisted_match_suggestions(db, booking)
    if persisted:
        persisted_ids = {suggestion.id for suggestion in persisted}
        current_persisted = [suggestion for suggestion in generated if suggestion.id in persisted_ids]
        return _apply_review_rows(current_persisted, await _review_rows_for_booking(db, booking.id))
    return _apply_review_rows(generated, await _review_rows_for_booking(db, booking.id))


async def _generate_booking_match_suggestions(
    db: aiosqlite.Connection,
    booking: BookingResult,
    *,
    tolerance: float = 0.02,
    apply_reviews: bool = True,
) -> list[BookingMatchSuggestion]:
    """Read-only Matching-Vorschläge aus echten Payment-/Receipt-Zeilen.

    Es werden keine Bankbewegungen, Expenses oder Receipts erzeugt. PayPal/Stripe
    dürfen über net_amount gegen die Bankbewegung matchen; gross_amount und fee_amount
    bleiben erklärender Kontext fuer den Bruttobeleg.
    """
    suggestions: list[BookingMatchSuggestion] = []
    seen_receipts: set[str] = set()
    seen_orders: set[str] = set()
    if booking.status != 'matched' or not booking.has_expense or booking.receipt_id is not None:
        return suggestions
    bank_amount = _abs_money(booking.amount)
    if bank_amount is None:
        return suggestions
    direction = _normalized_direction(booking)
    if direction is None:
        return suggestions

    payment_rows: list[aiosqlite.Row] = []
    if direction == 'inflow':
        payment_rows = await (await db.execute(
            """
            SELECT *
            FROM document_payment_source_item
            WHERE source IN ('paypal', 'stripe')
              AND net_amount IS NOT NULL
              AND (currency IS NULL OR TRIM(currency) = '' OR UPPER(TRIM(currency)) = 'EUR')
              AND ABS(ABS(net_amount) - ?) <= ?
              AND (
                  occurred_at IS NULL
                  OR date(substr(occurred_at, 1, 10)) BETWEEN date(?, '-14 day') AND date(?, '+14 day')
              )
            ORDER BY
              ABS(ABS(net_amount) - ?),
              CASE WHEN ABS(COALESCE(fee_amount, 0)) > 0.000001 THEN 0 ELSE 1 END,
              CASE WHEN occurred_at IS NULL THEN 30 ELSE ABS(julianday(substr(occurred_at, 1, 10)) - julianday(?)) END,
              updated_at DESC
            LIMIT 5
            """,
            (bank_amount, tolerance, booking.date, booking.date, bank_amount, booking.date),
        )).fetchall()

    for row in payment_rows:
        receipt = await _best_unlinked_receipt_for_amount(
            db,
            booking=booking,
            gross_amount=row['gross_amount'],
            tolerance=tolerance,
        )
        order = await _best_woocommerce_order_for_amount(
            db,
            booking=booking,
            gross_amount=row['gross_amount'],
            tolerance=tolerance,
            context_values=(row['counterparty'], row['description']),
        )
        receipt_id = str(receipt['id']) if receipt else None
        if receipt_id:
            seen_receipts.add(receipt_id)
        if order:
            seen_orders.add(str(order['id']))
        fee_amount = float(row['fee_amount'] or 0)
        net_amount = float(row['net_amount']) if row['net_amount'] is not None else None
        gross_amount = float(row['gross_amount']) if row['gross_amount'] is not None else None
        date_distance = _date_distance(booking.date, row['occurred_at'])
        confidence = 78 + _date_score(date_distance) + _text_score(
            booking,
            row['counterparty'],
            row['description'],
            receipt['invoice_number'] if receipt else None,
            receipt['file_path'] if receipt else None,
            order['order_number'] if order else None,
            order['external_order_id'] if order else None,
        )
        if abs(fee_amount) > 0.000001 and gross_amount is not None:
            confidence += 5
        if receipt_id:
            confidence += 6
        if order:
            confidence += 7
        confidence = min(99, confidence)
        provider = str(row['source'])
        provider_label = 'PayPal' if provider == 'paypal' else 'Stripe'
        fee_part = ''
        if gross_amount is not None and abs(fee_amount) > 0.000001 and net_amount is not None:
            fee_part = ' Brutto {:.2f} EUR minus Fee {:.2f} EUR ergibt netto {:.2f} EUR.'.format(
                gross_amount,
                fee_amount,
                net_amount,
            )
        receipt_part = ' Passender unverbundener Beleg gefunden.' if receipt_id else ' Noch kein passender unverbundener Beleg gefunden.'
        order_part = _order_label(order)
        suggestions.append(BookingMatchSuggestion(
            id='payment:{}:{}'.format(provider, row['external_id']),
            kind='payment_context',
            confidence=confidence,
            label='{}-Netto passt'.format(provider_label),
            detail='Bankbetrag passt zu einer echten {}-Nettozeile.{}{}{}'.format(provider_label, fee_part, order_part, receipt_part),
            source=provider,
            amount_delta=_money_delta(booking.amount, net_amount),
            payment_source=provider,
            payment_external_id=str(row['external_id']),
            payment_occurred_at=row['occurred_at'],
            payment_gross_amount=gross_amount,
            payment_fee_amount=fee_amount,
            payment_net_amount=net_amount,
            receipt_id=receipt_id,
            receipt_invoice_number=receipt['invoice_number'] if receipt else None,
            receipt_document_date=receipt['document_date'] if receipt else None,
            receipt_gross_amount=float(receipt['gross_amount']) if receipt and receipt['gross_amount'] is not None else None,
            receipt_file_path=receipt['file_path'] if receipt else None,
            actionable=_actionable(booking, receipt_id),
            **_order_fields(order),
        ))

    direct_order = await _best_woocommerce_order_for_amount(
        db,
        booking=booking,
        gross_amount=booking.amount,
        tolerance=tolerance,
    )
    if direct_order and str(direct_order['id']) not in seen_orders:
        order_total = float(direct_order['total_brutto']) if direct_order['total_brutto'] is not None else None
        receipt = await _best_unlinked_receipt_for_amount(
            db,
            booking=booking,
            gross_amount=order_total,
            tolerance=tolerance,
        )
        receipt_id = str(receipt['id']) if receipt else None
        if receipt_id:
            seen_receipts.add(receipt_id)
        date_distance = _date_distance(booking.date, direct_order['date'])
        confidence = min(94, 76 + _date_score(date_distance) + _text_score(
            booking,
            direct_order['order_number'],
            direct_order['external_order_id'],
            direct_order['products_json'],
            receipt['invoice_number'] if receipt else None,
            receipt['file_path'] if receipt else None,
        ) + (6 if receipt_id else 0))
        receipt_part = ' Passender unverbundener Beleg gefunden.' if receipt_id else ' Noch kein passender unverbundener Beleg gefunden.'
        suggestions.append(BookingMatchSuggestion(
            id='order:woocommerce:{}'.format(direct_order['external_order_id'] or direct_order['id']),
            kind='order_context',
            confidence=confidence,
            label='WooCommerce-Brutto passt',
            detail='Eine echte bezahlte WooCommerce-Bestellung passt betragsseitig zur Kontobewegung.{}'.format(receipt_part),
            source='woocommerce',
            amount_delta=_money_delta(booking.amount, order_total),
            payment_source=None,
            payment_external_id=None,
            payment_occurred_at=None,
            payment_gross_amount=None,
            payment_fee_amount=None,
            payment_net_amount=None,
            receipt_id=receipt_id,
            receipt_invoice_number=receipt['invoice_number'] if receipt else None,
            receipt_document_date=receipt['document_date'] if receipt else None,
            receipt_gross_amount=float(receipt['gross_amount']) if receipt and receipt['gross_amount'] is not None else None,
            receipt_file_path=receipt['file_path'] if receipt else None,
            actionable=_actionable(booking, receipt_id),
            **_order_fields(direct_order),
        ))

    direct_receipt = await _best_unlinked_receipt_for_amount(
        db,
        booking=booking,
        gross_amount=booking.amount,
        tolerance=tolerance,
    )
    if direct_receipt and str(direct_receipt['id']) not in seen_receipts:
        receipt_id = str(direct_receipt['id'])
        date_distance = _date_distance(booking.date, direct_receipt['document_date'])
        confidence = min(92, 76 + _date_score(date_distance) + _text_score(
            booking,
            direct_receipt['invoice_number'],
            direct_receipt['file_path'],
            direct_receipt['notes'],
        ))
        suggestions.append(BookingMatchSuggestion(
            id='receipt:{}'.format(receipt_id),
            kind='receipt_candidate',
            confidence=confidence,
            label='Belegbetrag passt',
            detail='Ein echter unverbundener Beleg passt betragsseitig zur Kontobewegung.',
            source='receipt',
            amount_delta=_money_delta(booking.amount, direct_receipt['gross_amount']),
            payment_source=None,
            payment_external_id=None,
            payment_occurred_at=None,
            payment_gross_amount=None,
            payment_fee_amount=None,
            payment_net_amount=None,
            receipt_id=receipt_id,
            receipt_invoice_number=direct_receipt['invoice_number'],
            receipt_document_date=direct_receipt['document_date'],
            receipt_gross_amount=float(direct_receipt['gross_amount']) if direct_receipt['gross_amount'] is not None else None,
            receipt_file_path=direct_receipt['file_path'],
            actionable=_actionable(booking, receipt_id),
        ))

    suggestions.sort(key=lambda item: (-item.confidence, item.kind, item.id))
    suggestions = suggestions[:5]
    if not apply_reviews:
        return suggestions
    return _apply_review_rows(suggestions, await _review_rows_for_booking(db, booking.id))


async def _fetch_bookings_for_match_run(
    db: aiosqlite.Connection,
    *,
    year: Optional[int],
) -> list[BookingResult]:
    conditions: list[str] = []
    params: list[object] = []
    if year is not None:
        conditions.append('bt.year = ?')
        params.append(year)
    where = 'WHERE {}'.format(' AND '.join(conditions)) if conditions else ''
    rows = await (await db.execute(
        '{} {} ORDER BY bt.date DESC, bt.id DESC'.format(_SELECT_SQL, where),
        params,
    )).fetchall()
    return [_booking_result_from_row(row) for row in rows]


def _match_run_message(result: DocumentMatchRunResult) -> str:
    if result.error_count > 0 and result.suggestions_active == 0:
        return 'Matching-Lauf fehlgeschlagen: {} Kontobewegungen konnten nicht geprüft werden.'.format(result.error_count)
    if result.error_count > 0:
        return 'Matching-Lauf teilweise abgeschlossen: {} aktive Vorschläge, {} Fehler.'.format(
            result.suggestions_active,
            result.error_count,
        )
    if result.suggestions_active == 0:
        return 'Matching-Lauf abgeschlossen: keine aktuellen Vorschläge gefunden.'
    return 'Matching-Lauf abgeschlossen: {} aktive Vorschläge gefunden.'.format(result.suggestions_active)


async def _persist_match_suggestion(
    db: aiosqlite.Connection,
    *,
    run_id: str,
    booking_id: str,
    suggestion: BookingMatchSuggestion,
) -> bool:
    existing = await (await db.execute(
        """
        SELECT id
        FROM document_match_suggestion
        WHERE bank_transaction_id = ? AND suggestion_id = ?
        """,
        (booking_id, suggestion.id),
    )).fetchone()
    row_id = str(existing['id']) if existing else 'dms-{}'.format(uuid.uuid4().hex[:12])
    await db.execute(
        """
        INSERT INTO document_match_suggestion
          (id, run_id, bank_transaction_id, suggestion_id, status, suggestion_kind,
           suggestion_source, confidence, label, detail, amount_delta, payment_source,
           payment_external_id, payment_occurred_at, payment_gross_amount,
           payment_fee_amount, payment_net_amount, receipt_id, receipt_invoice_number,
           receipt_document_date, receipt_gross_amount, receipt_file_path, actionable,
           order_id, order_external_id, order_number, order_date, order_status,
           order_total_brutto, order_currency, updated_at)
        VALUES
          (?, ?, ?, ?, 'active', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))
        ON CONFLICT(bank_transaction_id, suggestion_id) DO UPDATE SET
          run_id = excluded.run_id,
          status = 'active',
          suggestion_kind = excluded.suggestion_kind,
          suggestion_source = excluded.suggestion_source,
          confidence = excluded.confidence,
          label = excluded.label,
          detail = excluded.detail,
          amount_delta = excluded.amount_delta,
          payment_source = excluded.payment_source,
          payment_external_id = excluded.payment_external_id,
          payment_occurred_at = excluded.payment_occurred_at,
          payment_gross_amount = excluded.payment_gross_amount,
          payment_fee_amount = excluded.payment_fee_amount,
          payment_net_amount = excluded.payment_net_amount,
          receipt_id = excluded.receipt_id,
          receipt_invoice_number = excluded.receipt_invoice_number,
          receipt_document_date = excluded.receipt_document_date,
          receipt_gross_amount = excluded.receipt_gross_amount,
          receipt_file_path = excluded.receipt_file_path,
          actionable = excluded.actionable,
          order_id = excluded.order_id,
          order_external_id = excluded.order_external_id,
          order_number = excluded.order_number,
          order_date = excluded.order_date,
          order_status = excluded.order_status,
          order_total_brutto = excluded.order_total_brutto,
          order_currency = excluded.order_currency,
          updated_at = datetime('now')
        """,
        (
            row_id,
            run_id,
            booking_id,
            suggestion.id,
            suggestion.kind,
            suggestion.source,
            suggestion.confidence,
            suggestion.label,
            suggestion.detail,
            suggestion.amount_delta,
            suggestion.payment_source,
            suggestion.payment_external_id,
            suggestion.payment_occurred_at,
            suggestion.payment_gross_amount,
            suggestion.payment_fee_amount,
            suggestion.payment_net_amount,
            suggestion.receipt_id,
            suggestion.receipt_invoice_number,
            suggestion.receipt_document_date,
            suggestion.receipt_gross_amount,
            suggestion.receipt_file_path,
            1 if suggestion.actionable else 0,
            suggestion.order_id,
            suggestion.order_external_id,
            suggestion.order_number,
            suggestion.order_date,
            suggestion.order_status,
            suggestion.order_total_brutto,
            suggestion.order_currency,
        ),
    )
    return existing is None


async def _mark_stale_suggestions(
    db: aiosqlite.Connection,
    *,
    booking_id: str,
    current_ids: list[str],
) -> int:
    if current_ids:
        placeholders = ','.join('?' for _ in current_ids)
        cursor = await db.execute(
            """
            UPDATE document_match_suggestion
            SET status = 'stale', updated_at = datetime('now')
            WHERE bank_transaction_id = ?
              AND status = 'active'
              AND suggestion_id NOT IN ({})
            """.format(placeholders),
            [booking_id, *current_ids],
        )
    else:
        cursor = await db.execute(
            """
            UPDATE document_match_suggestion
            SET status = 'stale', updated_at = datetime('now')
            WHERE bank_transaction_id = ?
              AND status = 'active'
            """,
            (booking_id,),
        )
    return int(cursor.rowcount or 0)


async def run_document_matching(
    db: aiosqlite.Connection,
    *,
    year: Optional[int] = None,
) -> DocumentMatchRunResult:
    if year is not None and (year < 2000 or year > 2100):
        raise ValueError('Ungültiges Jahr.')

    run_id = 'dmr-{}'.format(uuid.uuid4().hex[:12])
    await db.execute(
        """
        INSERT INTO document_match_run
          (id, scope_year, status, message)
        VALUES
          (?, ?, 'running', 'Matching-Lauf gestartet.')
        """,
        (run_id, year),
    )

    bookings = await _fetch_bookings_for_match_run(db, year=year)
    suggestions_active = 0
    suggestions_created = 0
    suggestions_updated = 0
    suggestions_stale = 0
    error_count = 0

    for booking in bookings:
        try:
            suggestions = await _generate_booking_match_suggestions(db, booking, apply_reviews=False)
            current_ids = [suggestion.id for suggestion in suggestions]
            for suggestion in suggestions:
                created = await _persist_match_suggestion(
                    db,
                    run_id=run_id,
                    booking_id=booking.id,
                    suggestion=suggestion,
                )
                if created:
                    suggestions_created += 1
                else:
                    suggestions_updated += 1
            suggestions_active += len(suggestions)
            suggestions_stale += await _mark_stale_suggestions(
                db,
                booking_id=booking.id,
                current_ids=current_ids,
            )
        except Exception:
            error_count += 1

    status = 'success'
    if error_count and suggestions_active:
        status = 'partial'
    elif error_count:
        status = 'error'
    elif suggestions_active == 0:
        status = 'noop'

    result = DocumentMatchRunResult(
        id=run_id,
        scope_year=year,
        status=status,
        bookings_scanned=len(bookings),
        suggestions_active=suggestions_active,
        suggestions_created=suggestions_created,
        suggestions_updated=suggestions_updated,
        suggestions_stale=suggestions_stale,
        error_count=error_count,
        message='',
    )
    result.message = _match_run_message(result)
    await db.execute(
        """
        UPDATE document_match_run
        SET status = ?,
            bookings_scanned = ?,
            suggestions_active = ?,
            suggestions_created = ?,
            suggestions_updated = ?,
            suggestions_stale = ?,
            error_count = ?,
            message = ?,
            completed_at = datetime('now')
        WHERE id = ?
        """,
        (
            result.status,
            result.bookings_scanned,
            result.suggestions_active,
            result.suggestions_created,
            result.suggestions_updated,
            result.suggestions_stale,
            result.error_count,
            result.message,
            run_id,
        ),
    )
    await append_audit(
        db,
        entity_type='document_match_run',
        entity_id=run_id,
        action='create',
        before=None,
        after={
            'id': run_id,
            'scope_year': year,
            'status': result.status,
            'bookings_scanned': result.bookings_scanned,
            'suggestions_active': result.suggestions_active,
            'suggestions_created': result.suggestions_created,
            'suggestions_updated': result.suggestions_updated,
            'suggestions_stale': result.suggestions_stale,
            'error_count': result.error_count,
        },
        reason='Nicht-destruktiver Beleg-Matching-Lauf. Keine automatische Belegverknuepfung.',
    )
    return result


def _review_snapshot(row: Optional[aiosqlite.Row]) -> Optional[dict[str, object]]:
    if row is None:
        return None
    return {
        'id': row['id'],
        'bank_transaction_id': row['bank_transaction_id'],
        'suggestion_id': row['suggestion_id'],
        'status': row['status'],
        'note': row['note'],
        'suggestion_kind': row['suggestion_kind'],
        'suggestion_source': row['suggestion_source'],
        'confidence': int(row['confidence']),
        'receipt_id': row['receipt_id'],
        'order_id': row['order_id'],
        'payment_source': row['payment_source'],
        'payment_external_id': row['payment_external_id'],
        'amount_delta': float(row['amount_delta']) if row['amount_delta'] is not None else None,
        'decided_at': row['decided_at'],
        'updated_at': row['updated_at'],
    }


async def save_booking_match_review(
    db: aiosqlite.Connection,
    *,
    booking_id: str,
    suggestion_id: str,
    status: str,
    note: Optional[str] = None,
) -> BookingMatchReviewResult:
    if status not in {'confirmed', 'rejected'}:
        raise ValueError('Ungültiger Prüfstatus.')
    booking = await fetch_booking_by_id(db, booking_id)
    if booking is None:
        raise ValueError('Kontobewegung nicht gefunden.')
    suggestion = next((item for item in booking.matching_suggestions if item.id == suggestion_id), None)
    if suggestion is None:
        raise ValueError('Matching-Vorschlag nicht gefunden oder nicht mehr aktuell.')

    before_row = await (await db.execute(
        """
        SELECT *
        FROM document_match_review
        WHERE bank_transaction_id = ? AND suggestion_id = ?
        """,
        (booking_id, suggestion_id),
    )).fetchone()
    review_id = str(before_row['id']) if before_row else 'dmr-{}'.format(uuid.uuid4().hex[:12])
    normalized_note = _normalize_review_note(note)
    await db.execute(
        """
        INSERT INTO document_match_review
          (id, bank_transaction_id, suggestion_id, status, note, suggestion_kind,
           suggestion_source, confidence, receipt_id, order_id, payment_source,
           payment_external_id, amount_delta, decided_at, updated_at)
        VALUES
          (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'), datetime('now'))
        ON CONFLICT(bank_transaction_id, suggestion_id) DO UPDATE SET
          status = excluded.status,
          note = excluded.note,
          suggestion_kind = excluded.suggestion_kind,
          suggestion_source = excluded.suggestion_source,
          confidence = excluded.confidence,
          receipt_id = excluded.receipt_id,
          order_id = excluded.order_id,
          payment_source = excluded.payment_source,
          payment_external_id = excluded.payment_external_id,
          amount_delta = excluded.amount_delta,
          updated_at = datetime('now')
        """,
        (
            review_id,
            booking_id,
            suggestion.id,
            status,
            normalized_note,
            suggestion.kind,
            suggestion.source,
            suggestion.confidence,
            suggestion.receipt_id,
            suggestion.order_id,
            suggestion.payment_source,
            suggestion.payment_external_id,
            suggestion.amount_delta,
        ),
    )
    after_row = await (await db.execute(
        'SELECT * FROM document_match_review WHERE id = ?',
        (review_id,),
    )).fetchone()
    await append_audit(
        db,
        entity_type='document_match_review',
        entity_id=review_id,
        action='update' if before_row else 'create',
        before=_review_snapshot(before_row),
        after=_review_snapshot(after_row),
        reason='Matching-Vorschlag in der Belege-Zentrale manuell {}. Keine automatische Belegverknuepfung.'.format(
            'bestaetigt' if status == 'confirmed' else 'abgelehnt'
        ),
    )
    refreshed = await fetch_booking_by_id(db, booking_id)
    if refreshed is None:
        raise ValueError('Kontobewegung nicht gefunden.')
    return BookingMatchReviewResult(
        booking=refreshed,
        note='Vorschlag wurde {}.'.format('bestätigt' if status == 'confirmed' else 'abgelehnt'),
    )


async def fetch_booking_years(db: aiosqlite.Connection) -> List[int]:
    rows = await (await db.execute(
        """
        SELECT DISTINCT year
        FROM bank_transaction
        WHERE year BETWEEN 2000 AND 2100
        ORDER BY year DESC
        """
    )).fetchall()
    return [int(row['year']) for row in rows]
