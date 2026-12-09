from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal, Optional

import aiosqlite


TaxPaymentKind = Literal['ust', 'oss_ust', 'est', 'gewst', 'soli', 'other_tax']
PaymentDirection = Literal['payment', 'refund']
TotalTaxStatus = Literal['final', 'partial', 'payments_only']


@dataclass
class TaxPaymentItem:
    id: str
    date: str
    booking_year: int
    counterparty: str
    purpose: str
    amount: float
    direction: PaymentDirection
    kind: TaxPaymentKind
    period_year: int
    period_quarter: Optional[int]
    period_month: Optional[int]
    period_label: str


@dataclass
class TaxPaymentSummaryItem:
    kind: TaxPaymentKind
    paid: float
    refunded: float
    net: float
    count: int


@dataclass
class TaxPaymentsResult:
    year: int
    payment_source_available: bool
    payments: list[TaxPaymentItem]
    summary: list[TaxPaymentSummaryItem]


@dataclass
class TaxLiabilityItem:
    id: str
    tax_year: int
    kind: TaxPaymentKind
    period_label: str
    period_month: Optional[int]
    period_quarter: Optional[int]
    due_date: Optional[str]
    amount: float
    credited_amount: float
    source_label: str
    source_file: str
    confidence: str
    notes: str


@dataclass
class TotalTaxSummaryItem:
    kind: TaxPaymentKind
    liability: float
    credited: float
    paid: float
    refunded: float
    net_paid: float
    open_amount: Optional[float]
    confidence: str
    source_labels: list[str]


@dataclass
class TotalTaxSummaryResult:
    year: int
    status: TotalTaxStatus
    payment_source_available: bool
    liabilities: list[TaxLiabilityItem]
    summary: list[TotalTaxSummaryItem]
    total_liability: Optional[float]
    total_credited: float
    total_paid: float
    total_refunded: float
    total_net_paid: float
    total_open: Optional[float]
    data_notes: list[str]


_KIND_ORDER: list[TaxPaymentKind] = ['ust', 'oss_ust', 'est', 'gewst', 'soli', 'other_tax']
_TOTAL_TAX_KINDS: list[TaxPaymentKind] = ['est', 'gewst', 'soli']


def _norm(value: str) -> str:
    return ''.join(ch.lower() if ch.isalnum() else ' ' for ch in value).strip()


def _has_word(text: str, word: str) -> bool:
    return re.search(rf'(^|\s){re.escape(word)}(\s|$)', text) is not None


def _is_tax_candidate(counterparty: str, purpose: str) -> bool:
    text = _norm(f'{counterparty} {purpose}')
    recipient_hit = any(token in text for token in ['finanzamt', 'finanzaemter', 'finanzc', 'bundeskasse'])
    return recipient_hit


def _classify_kind(counterparty: str, purpose: str) -> TaxPaymentKind:
    text = _norm(f'{counterparty} {purpose}')
    if 'gewerbesteuer' in text or _has_word(text, 'gewst'):
        return 'gewst'
    if 'einkommensteuer' in text or _has_word(text, 'est'):
        return 'est'
    if 'solidaritaet' in text or _has_word(text, 'soli'):
        return 'soli'
    if 'umsatzsteuer' in text or 'ums st' in text or _has_word(text, 'ust'):
        return 'ust'
    if 'bundeskasse' in text:
        return 'oss_ust'
    return 'other_tax'


def _extract_period(booking_year: int, purpose: str) -> tuple[int, Optional[int], Optional[int]]:
    text = _norm(purpose)
    year_match = re.search(r'\b(20\d{2})\b', text)
    period_year = int(year_match.group(1)) if year_match else booking_year

    q_match = re.search(r'\bq\s*([1-4])\b', text)
    if q_match:
        return period_year, int(q_match.group(1)), None

    roman = {
        'i': 1,
        'ii': 2,
        'iii': 3,
        'iv': 4,
        'qi': 1,
        'qii': 2,
        'qiii': 3,
        'qiv': 4,
    }
    roman_match = re.search(r'\b(qi|qii|qiii|qiv|i|ii|iii|iv)\s*(?:/|\s)\s*(20\d{2})\b', text)
    if roman_match:
        return int(roman_match.group(2)), roman[roman_match.group(1)], None

    vj_match = re.search(r'\b([1-4])\s*vj\b', text)
    if vj_match:
        return period_year, int(vj_match.group(1)), None

    oss_quarter_match = re.search(r'\b([1-4])\s*/\s*(20\d{2})\b', text)
    if oss_quarter_match:
        return int(oss_quarter_match.group(2)), int(oss_quarter_match.group(1)), None

    at_month_match = re.search(r'\bu\s*01(0[1-9]|1[0-2])(20\d{2})\b', text)
    if at_month_match:
        return int(at_month_match.group(2)), None, int(at_month_match.group(1))

    return period_year, None, None


def _period_label(year: int, quarter: Optional[int], month: Optional[int]) -> str:
    if quarter is not None:
        return f'Q{quarter} {year}'
    if month is not None:
        return f'{month:02d}/{year}'
    return str(year)


def _payment_direction(raw_direction: Optional[str]) -> PaymentDirection:
    return 'refund' if raw_direction == 'inflow' else 'payment'


async def fetch_tax_payments(db: aiosqlite.Connection, year: int) -> TaxPaymentsResult:
    db.row_factory = aiosqlite.Row
    if not await _table_exists(db, 'bank_transaction'):
        return TaxPaymentsResult(
            year=year,
            payment_source_available=False,
            payments=[],
            summary=[
                TaxPaymentSummaryItem(kind=kind, paid=0.0, refunded=0.0, net=0.0, count=0)
                for kind in _KIND_ORDER
            ],
        )
    rows = await (await db.execute(
        """
        SELECT id, date, year, counterparty, purpose, amount, direction
        FROM bank_transaction
        WHERE amount IS NOT NULL
          AND direction IN ('inflow', 'outflow')
        ORDER BY date ASC, id ASC
        """
    )).fetchall()

    payments: list[TaxPaymentItem] = []
    for row in rows:
        counterparty = str(row['counterparty'] or '')
        purpose = str(row['purpose'] or '')
        if not _is_tax_candidate(counterparty, purpose):
            continue
        booking_year = int(row['year'])
        period_year, period_quarter, period_month = _extract_period(booking_year, purpose)
        if period_year != year:
            continue
        kind = _classify_kind(counterparty, purpose)
        payments.append(TaxPaymentItem(
            id=str(row['id']),
            date=str(row['date']),
            booking_year=booking_year,
            counterparty=counterparty,
            purpose=purpose,
            amount=round(float(row['amount'] or 0), 2),
            direction=_payment_direction(row['direction'] if 'direction' in row.keys() else None),
            kind=kind,
            period_year=period_year,
            period_quarter=period_quarter,
            period_month=period_month,
            period_label=_period_label(period_year, period_quarter, period_month),
        ))

    summary: list[TaxPaymentSummaryItem] = []
    for kind in _KIND_ORDER:
        kind_payments = [item for item in payments if item.kind == kind]
        paid = round(sum(item.amount for item in kind_payments if item.direction == 'payment'), 2)
        refunded = round(sum(item.amount for item in kind_payments if item.direction == 'refund'), 2)
        summary.append(TaxPaymentSummaryItem(
            kind=kind,
            paid=paid,
            refunded=refunded,
            net=round(paid - refunded, 2),
            count=len(kind_payments),
        ))

    return TaxPaymentsResult(year=year, payment_source_available=True, payments=payments, summary=summary)


async def _table_exists(db: aiosqlite.Connection, table: str) -> bool:
    row = await (await db.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table,),
    )).fetchone()
    return row is not None


def _confidence_for(items: list[TaxLiabilityItem]) -> str:
    if not items:
        return 'low'
    if any(item.confidence == 'low' for item in items):
        return 'low'
    if any(item.confidence == 'medium' for item in items):
        return 'medium'
    return 'high'


def _allocate_est_soli_payment_spillover(
    paid_by_kind: dict[TaxPaymentKind, float],
    liability_by_kind: dict[TaxPaymentKind, float],
    credited_by_kind: dict[TaxPaymentKind, float],
) -> tuple[dict[TaxPaymentKind, float], float]:
    """Allocate combined ESt payments against Soli if the Bescheid amount matches both.

    German income-tax payments are frequently booked with an ESt purpose even
    when the payment amount covers ESt plus Solidaritaetszuschlag. Keep the raw
    bank booking unchanged, but distribute the recognized payment for the total
    tax summary so the Soli item is not shown as open when the combined payment
    already covers it.
    """
    allocated = dict(paid_by_kind)
    est_due = round(max(0.0, liability_by_kind.get('est', 0.0) - credited_by_kind.get('est', 0.0)), 2)
    soli_due = round(max(0.0, liability_by_kind.get('soli', 0.0) - credited_by_kind.get('soli', 0.0)), 2)
    est_paid = round(allocated.get('est', 0.0), 2)
    soli_paid = round(allocated.get('soli', 0.0), 2)
    if est_due <= 0 or soli_due <= 0 or soli_paid > 0 or est_paid <= est_due:
        return allocated, 0.0

    spillover = round(min(est_paid - est_due, soli_due), 2)
    allocated['est'] = round(est_paid - spillover, 2)
    allocated['soli'] = round(soli_paid + spillover, 2)
    return allocated, spillover


async def _fetch_tax_liabilities(db: aiosqlite.Connection, year: int) -> list[TaxLiabilityItem]:
    if not await _table_exists(db, 'finance_tax_liability'):
        return []
    rows = await (await db.execute(
        """
        SELECT *
        FROM finance_tax_liability
        WHERE tax_year = ?
        ORDER BY COALESCE(due_date, ''), kind, id
        """,
        (year,),
    )).fetchall()
    liabilities: list[TaxLiabilityItem] = []
    for row in rows:
        kind = str(row['kind'])
        if kind == 'other_tax':
            typed_kind: TaxPaymentKind = 'other_tax'
        elif kind in _TOTAL_TAX_KINDS:
            typed_kind = kind  # type: ignore[assignment]
        else:
            continue
        liabilities.append(TaxLiabilityItem(
            id=str(row['id']),
            tax_year=int(row['tax_year']),
            kind=typed_kind,
            period_label=str(row['period_label']),
            period_month=int(row['period_month']) if row['period_month'] is not None else None,
            period_quarter=int(row['period_quarter']) if row['period_quarter'] is not None else None,
            due_date=str(row['due_date']) if row['due_date'] else None,
            amount=round(float(row['amount'] or 0), 2),
            credited_amount=round(float(row['credited_amount'] or 0), 2) if 'credited_amount' in row.keys() else 0.0,
            source_label=str(row['source_label']),
            source_file=str(row['source_file'] or ''),
            confidence=str(row['confidence']),
            notes=str(row['notes'] or ''),
        ))
    return liabilities


async def fetch_total_tax_summary(db: aiosqlite.Connection, year: int) -> TotalTaxSummaryResult:
    db.row_factory = aiosqlite.Row
    liabilities = await _fetch_tax_liabilities(db, year)
    payment_result = await fetch_tax_payments(db, year)
    payment_source_available = payment_result.payment_source_available
    relevant_payments = [item for item in payment_result.payments if item.kind in _TOTAL_TAX_KINDS]
    # Eine geladene Bankquelle deckt nicht jedes Jahr ab (Importfenster z.B. ab 2025).
    # Für ein Jahr, dessen Zahlungen vor diesem Fenster liegen, ist ein offener Restbetrag
    # nicht bestimmbar - sonst erscheint eine vor dem Fenster getilgte Steuer fälschlich
    # voll offen. "Bestimmbar" = es gibt Zahlungen für das Jahr ODER das Jahr liegt im
    # (bzw. nach dem) Importfenster, sodass das Fehlen von Zahlungen ein echtes Offen bedeutet.
    coverage_start_year: Optional[int] = None
    if payment_source_available:
        coverage_row = await (await db.execute(
            "SELECT MIN(year) AS y FROM bank_transaction "
            "WHERE direction IN ('inflow', 'outflow') AND amount IS NOT NULL"
        )).fetchone()
        if coverage_row is not None and coverage_row['y'] is not None:
            coverage_start_year = int(coverage_row['y'])
    # Liegt das Jahr nachweislich vor dem bekannten Importfenster (Fenster bekannt +
    # Jahr älter), ist das Fehlen einer Zahlung kein echtes "offen". Dann ist der offene
    # Betrag nur für die Steuerarten bestimmbar, für die tatsächlich eine Zahlung/Erstattung
    # beobachtet wurde - sonst unbekannt (eine späte Einzelzahlung einer Art darf die anderen
    # Arten nicht fälschlich als voll offen ausweisen). Im/nach dem Fenster und bei unbekanntem
    # Fenster (keine Bankzeilen) bleibt das bisherige Verhalten (offener Restbetrag mechanisch).
    year_in_payment_window = (
        coverage_start_year is None or year >= coverage_start_year
    )

    summary: list[TotalTaxSummaryItem] = []
    notes: list[str] = ['Gesamtsteuer umfasst ESt, Gewerbesteuer und Soli. USt/OSS bleiben in der Umsatzsteuer-Kachel.']
    status: TotalTaxStatus = 'final'
    liability_by_kind = {
        kind: round(sum(item.amount for item in liabilities if item.kind == kind), 2)
        for kind in _TOTAL_TAX_KINDS
    }
    credited_by_kind = {
        kind: round(sum(item.credited_amount for item in liabilities if item.kind == kind), 2)
        for kind in _TOTAL_TAX_KINDS
    }
    paid_by_kind = {
        kind: round(sum(item.amount for item in relevant_payments if item.kind == kind and item.direction == 'payment'), 2)
        for kind in _TOTAL_TAX_KINDS
    }
    refunded_by_kind = {
        kind: round(sum(item.amount for item in relevant_payments if item.kind == kind and item.direction == 'refund'), 2)
        for kind in _TOTAL_TAX_KINDS
    }
    paid_by_kind, est_soli_spillover = _allocate_est_soli_payment_spillover(
        paid_by_kind,
        liability_by_kind,
        credited_by_kind,
    )
    if est_soli_spillover > 0:
        notes.append(
            'ESt-Bankzahlung rechnerisch auf ESt und Soli verteilt, weil der Betrag die offenen '
            f'Bescheidpositionen abdeckt ({est_soli_spillover:.2f} EUR Soli-Anteil).'
        )
    for kind in _TOTAL_TAX_KINDS:
        kind_liabilities = [item for item in liabilities if item.kind == kind]
        liability = liability_by_kind[kind]
        credited = credited_by_kind[kind]
        paid = paid_by_kind[kind]
        refunded = refunded_by_kind[kind]
        net_paid = round(paid - refunded, 2)
        # Pro Steuerart bestimmbar, wenn das Jahr im Fenster liegt ODER eine Zahlung/Erstattung
        # für genau diese Art beobachtet wurde.
        kind_payment_determinable = payment_source_available and (
            year_in_payment_window or paid > 0 or refunded > 0
        )
        if liability <= 0:
            open_amount = None
        elif liability - credited <= 0:
            # Bereits durch Anrechnung (Bescheid) gedeckt - bankunabhängig, auch ohne Bankquelle.
            open_amount = 0.0
        elif kind_payment_determinable:
            open_amount = round(max(0.0, liability - credited - net_paid), 2)
        else:
            # Keine Bankquelle ODER festgesetzte Last vor dem Importfenster ohne Zahlung dieser
            # Art -> offener Betrag unbekannt.
            open_amount = None
        summary.append(TotalTaxSummaryItem(
            kind=kind,
            liability=liability,
            credited=credited,
            paid=paid,
            refunded=refunded,
            net_paid=net_paid,
            open_amount=open_amount,
            confidence=_confidence_for(kind_liabilities),
            source_labels=sorted({item.source_label for item in kind_liabilities}),
        ))

    liability_kinds = {item.kind for item in liabilities}
    incomplete_liability_kinds = liability_kinds != set(_TOTAL_TAX_KINDS)
    if not liabilities:
        status = 'payments_only'
        notes.append(f'Keine Steuerlastquelle für {year} hinterlegt; sichtbar sind nur echte Bankzahlungen.')
    elif incomplete_liability_kinds or any(item.confidence != 'high' for item in liabilities):
        status = 'partial'
        missing = [kind.upper() for kind in _TOTAL_TAX_KINDS if kind not in liability_kinds]
        if missing:
            notes.append(f'Unvollstaendige Steuerlastquelle fuer {year}: {", ".join(missing)} fehlt.')
        if any(item.confidence != 'high' for item in liabilities):
            notes.append('Mindestens eine Steuerlastquelle ist nur mittel/niedrig sicher.')

    # Eine offene Position ist "unbekannt", wenn ihre Steuerlast > 0 ist, aber kein offener
    # Betrag bestimmbar war (Zahlung dieser Art vor dem Importfenster nicht beobachtbar).
    has_unknown_open = any(item.open_amount is None and item.liability > 0 for item in summary)
    if not payment_source_available:
        notes.append('Keine Zahlungsquelle geladen; gezahlte Beträge und offene Beträge bleiben unbekannt.')
    elif has_unknown_open:
        notes.append(
            f'Für {year} liegen Zahlungen einzelner Steuerarten vor dem Importfenster der '
            'geladenen Bankquelle; deren offene Beträge bleiben unbekannt.'
        )

    total_liability = round(sum(item.liability for item in summary), 2) if liabilities else None
    total_credited = round(sum(item.credited for item in summary), 2)
    total_paid = round(sum(item.paid for item in summary), 2)
    total_refunded = round(sum(item.refunded for item in summary), 2)
    total_net_paid = round(total_paid - total_refunded, 2)
    kind_open_values = [item.open_amount for item in summary if item.open_amount is not None]
    total_open = (
        None
        if not payment_source_available or incomplete_liability_kinds or has_unknown_open
        else round(sum(kind_open_values), 2) if kind_open_values else None
    )

    return TotalTaxSummaryResult(
        year=year,
        status=status,
        payment_source_available=payment_source_available,
        liabilities=liabilities,
        summary=summary,
        total_liability=total_liability,
        total_credited=total_credited,
        total_paid=total_paid,
        total_refunded=total_refunded,
        total_net_paid=total_net_paid,
        total_open=total_open,
        data_notes=notes,
    )
