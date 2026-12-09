"""Pure matching core for DATEV-Zuordnung worklist previews.

The functions in this module only build suggested work-list rows from parsed
DATEV CSV rows. They never create bookings, receipts, tax values or DATEV data.
"""
from __future__ import annotations

import re
import unicodedata
from bisect import bisect_left, bisect_right
from dataclasses import dataclass
from datetime import date
from typing import Literal, Optional

from app.core.operator_rules import matcher_stopwords, matching_context
from app.services.datev_assignment_parser import (
    DatevAssignmentBankCsvRow,
    DatevAssignmentParsedCsv,
    DatevAssignmentReceiptCsvRow,
)


DatevAssignmentWorkStatus = Literal[
    'zuordnen',
    'beleg_da',
    'pruefen',
    'fehlt',
    'erledigt',
    'gebucht',
    'privat',
    'einnahme',
    'intern',
]

_STOPWORDS = set("""
the und der die das von fuer fur mit per eine einer einem invoice rechnung receipt beleg payment zahlung
paypal stripe woo woocommerce shopify kartenzahlung kartentransaktion lastschrift sepa ueberweisung
gmbh mbh co kg ag ltd inc llc eur usd gbp chf nummer nr bestellung order kunde lieferant
""".split())

_PRIVATE_WORDS = {'privat', 'private', 'lebenshaltung', 'entnahme'}
_INTERNAL_WORDS = {
    'umbuchung',
    'umbuchen',
    'transfer',
    'eigenuebertrag',
    'eigenübertrag',
    'storno',
    'storniert',
    'rueckbuchung',
    'rückbuchung',
}

_MAX_BANK_ROWS_FOR_MATCH_PREVIEW = 500
_MAX_RECEIPT_ROWS_FOR_MATCH_PREVIEW = 1500
_MAX_RECEIPT_CANDIDATES_PER_BANK_ROW = 200


@dataclass(frozen=True)
class DatevAssignmentMatchCandidate:
    receipt_row_key: str
    receipt_row_no: int
    vendor_name: str
    invoice_number: str
    datev_document_id: str
    document_date: Optional[str]
    gross_amount: Optional[float]
    amount_delta: Optional[float]
    score: int
    reasons: list[str]
    direction_mismatch: bool = False


@dataclass(frozen=True)
class DatevAssignmentWorkItemDraft:
    bank_row_key: str
    bank_row_no: int
    booking_date: Optional[str]
    bank_amount: Optional[float]
    counterparty: str
    purpose: str
    status: DatevAssignmentWorkStatus
    confidence: int
    provider_name: str
    datev_search_term: str
    receipt_row_key: Optional[str]
    receipt_row_no: Optional[int]
    receipt_amount: Optional[float]
    amount_delta: Optional[float]
    reasons: list[str]
    note: str
    candidates: list[DatevAssignmentMatchCandidate]


@dataclass(frozen=True)
class DatevAssignmentMatchSummary:
    total_bank_rows: int
    work_item_count: int
    matched_count: int
    review_count: int
    missing_count: int
    no_receipt_needed_count: int
    invalid_bank_row_count: int
    invalid_receipt_row_count: int


@dataclass(frozen=True)
class DatevAssignmentMatchPreview:
    items: list[DatevAssignmentWorkItemDraft]
    summary: DatevAssignmentMatchSummary
    note: str


@dataclass(frozen=True)
class _ReceiptSearchIndex:
    receipts_by_key: dict[str, DatevAssignmentReceiptCsvRow]
    receipts_by_amount: dict[int, list[DatevAssignmentReceiptCsvRow]]
    amount_keys: list[int]
    receipts_by_number: dict[str, list[DatevAssignmentReceiptCsvRow]]
    receipts_by_token: dict[str, list[DatevAssignmentReceiptCsvRow]]


def _norm(value: str | None) -> str:
    text = unicodedata.normalize('NFKD', value or '')
    text = ''.join(char for char in text if not unicodedata.combining(char))
    text = text.replace('ß', 'ss')
    return re.sub(r'[^a-z0-9]+', ' ', text.lower()).strip()


def _tokens(*values: str | None) -> set[str]:
    result: set[str] = set()
    stopwords = _STOPWORDS | matcher_stopwords(_norm)
    for value in values:
        for token in _norm(value).split():
            if len(token) >= 4 and not token.isdigit() and token not in stopwords:
                result.add(token)
    return result


def _compact(value: str | None) -> str:
    return re.sub(r'[^a-z0-9]+', '', _norm(value))


def _amount_cents(value: Optional[float]) -> Optional[int]:
    if value is None:
        return None
    return int(round(abs(float(value)) * 100))


def _currency(value: str | None) -> str:
    return (value or '').strip().upper()


def _bank_direction(value: Optional[float]) -> int:
    if value is None or value == 0:
        return 0
    return 1 if value > 0 else -1


def _receipt_direction(receipt: DatevAssignmentReceiptCsvRow) -> int:
    document_type = _norm(receipt.document_type)
    if (
        'eingangsrechnung' in document_type
        or 'rechnungseingang' in document_type
        or 'kreditor' in document_type
    ):
        return -1
    if (
        'ausgangsrechnung' in document_type
        or 'rechnungsausgang' in document_type
        or 'debitor' in document_type
    ):
        return 1
    return 0


def _date_value(value: Optional[str]) -> Optional[date]:
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _date_distance_days(bank: Optional[str], receipt: Optional[str]) -> Optional[int]:
    bank_date = _date_value(bank)
    receipt_date = _date_value(receipt)
    if bank_date is None or receipt_date is None:
        return None
    return abs((bank_date - receipt_date).days)


def _number_terms(value: str | None) -> set[str]:
    terms: set[str] = set()
    compact = _compact(value)
    if len(compact) >= 5:
        terms.add(compact)
    terms.update(re.findall(r'\d{5,}', compact))
    return terms


def _overlaps(left: set[str], right: set[str]) -> bool:
    for left_token in left:
        for right_token in right:
            if left_token == right_token:
                return True
            if len(left_token) >= 5 and len(right_token) >= 5:
                if left_token.startswith(right_token) or right_token.startswith(left_token):
                    return True
    return False


def _status_from_keywords(row: DatevAssignmentBankCsvRow) -> Optional[DatevAssignmentWorkStatus]:
    haystack = _tokens(row.counterparty, row.purpose)
    normalized = _norm('{} {}'.format(row.counterparty, row.purpose))
    private_markers = {'privat', 'private', 'lebenshaltung', 'entnahme'}
    internal_markers = {
        'umbuchung',
        'umbuchen',
        'transfer',
        'eigenuebertrag',
        'eigenubertrag',
        'storno',
        'storniert',
        'rueckbuchung',
        'ruckbuchung',
    }
    if haystack & _PRIVATE_WORDS or any(word in normalized for word in private_markers):
        return 'privat'
    if haystack & _INTERNAL_WORDS or any(word in normalized for word in internal_markers):
        return 'intern'
    return None


def _search_term(receipt: DatevAssignmentReceiptCsvRow) -> str:
    return receipt.invoice_number or receipt.datev_document_id or receipt.vendor_name


def _candidate_for(
    bank: DatevAssignmentBankCsvRow,
    receipt: DatevAssignmentReceiptCsvRow,
) -> Optional[DatevAssignmentMatchCandidate]:
    if bank.error_message or receipt.error_message:
        return None

    bank_cents = _amount_cents(bank.amount)
    receipt_cents = _amount_cents(receipt.gross_amount)
    if bank_cents is None or receipt_cents is None:
        return None
    if _currency(bank.currency) and _currency(receipt.currency) and _currency(bank.currency) != _currency(receipt.currency):
        return None

    score = 0
    reasons: list[str] = []
    amount_delta_cents = abs(bank_cents - receipt_cents)
    amount_delta = round(amount_delta_cents / 100, 2)
    fee_tolerance = max(500, int(round(receipt_cents * 0.08)))

    if amount_delta_cents <= 1:
        score += 45
        reasons.append('Betrag exakt')
    elif bank_cents < receipt_cents and amount_delta_cents <= fee_tolerance:
        score += 25
        reasons.append('Betrag mit moeglicher Zahlungsgebuehr')
    elif amount_delta_cents <= max(100, int(round(receipt_cents * 0.02))):
        score += 18
        reasons.append('Betrag nah')

    bank_numbers = _number_terms(bank.purpose) | _number_terms(bank.counterparty)
    receipt_numbers = _number_terms(receipt.invoice_number) | _number_terms(receipt.datev_document_id)
    if bank_numbers and receipt_numbers and bank_numbers & receipt_numbers:
        score += 40
        reasons.append('Belegnummer im Buchungstext')

    bank_tokens = _tokens(bank.counterparty, bank.purpose)
    receipt_tokens = _tokens(receipt.vendor_name, receipt.document_type, receipt.invoice_number)
    if _overlaps(bank_tokens, receipt_tokens):
        score += 25
        reasons.append('Name/Anbieter passt')

    distance_days = _date_distance_days(bank.booking_date, receipt.document_date)
    if distance_days is not None:
        if distance_days <= 14:
            score += 15
            reasons.append('Datum nah')
        elif distance_days <= 90:
            score += 6
            reasons.append('Datum im Prueffenster')

    if score < 35:
        return None
    direction_mismatch = False
    bank_direction = _bank_direction(bank.amount)
    receipt_direction = _receipt_direction(receipt)
    if bank_direction != 0 and receipt_direction != 0 and bank_direction != receipt_direction:
        direction_mismatch = True
        score = min(score, 59)
        reasons.append('Bankrichtung passt nicht zum Belegtyp')

    return DatevAssignmentMatchCandidate(
        receipt_row_key=receipt.row_key,
        receipt_row_no=receipt.row_no,
        vendor_name=receipt.vendor_name,
        invoice_number=receipt.invoice_number,
        datev_document_id=receipt.datev_document_id,
        document_date=receipt.document_date,
        gross_amount=receipt.gross_amount,
        amount_delta=amount_delta,
        score=min(score, 100),
        reasons=reasons,
        direction_mismatch=direction_mismatch,
    )


def _build_receipt_search_index(valid_receipts: list[DatevAssignmentReceiptCsvRow]) -> _ReceiptSearchIndex:
    receipts_by_key = {row.row_key: row for row in valid_receipts}
    receipts_by_amount: dict[int, list[DatevAssignmentReceiptCsvRow]] = {}
    receipts_by_number: dict[str, list[DatevAssignmentReceiptCsvRow]] = {}
    receipts_by_token: dict[str, list[DatevAssignmentReceiptCsvRow]] = {}

    for receipt in valid_receipts:
        receipt_cents = _amount_cents(receipt.gross_amount)
        if receipt_cents is not None:
            receipts_by_amount.setdefault(receipt_cents, []).append(receipt)
        for term in _number_terms(receipt.invoice_number) | _number_terms(receipt.datev_document_id):
            receipts_by_number.setdefault(term, []).append(receipt)
        for token in _tokens(receipt.vendor_name, receipt.document_type, receipt.invoice_number):
            receipts_by_token.setdefault(token, []).append(receipt)

    return _ReceiptSearchIndex(
        receipts_by_key=receipts_by_key,
        receipts_by_amount=receipts_by_amount,
        amount_keys=sorted(receipts_by_amount),
        receipts_by_number=receipts_by_number,
        receipts_by_token=receipts_by_token,
    )


def _amount_window_receipts(
    bank: DatevAssignmentBankCsvRow,
    index: _ReceiptSearchIndex,
) -> list[DatevAssignmentReceiptCsvRow]:
    bank_cents = _amount_cents(bank.amount)
    if bank_cents is None:
        return []
    lower = max(0, min(bank_cents - max(100, int(bank_cents * 0.03)), int(bank_cents / 1.03)))
    upper = max(bank_cents + 500, int(bank_cents / 0.92) + 1)
    start = bisect_left(index.amount_keys, lower)
    end = bisect_right(index.amount_keys, upper)
    result: list[DatevAssignmentReceiptCsvRow] = []
    for amount_key in index.amount_keys[start:end]:
        result.extend(index.receipts_by_amount[amount_key])
    return result


def _candidate_receipts_for_bank(
    bank: DatevAssignmentBankCsvRow,
    index: _ReceiptSearchIndex,
) -> list[DatevAssignmentReceiptCsvRow]:
    selected: dict[str, DatevAssignmentReceiptCsvRow] = {}

    def add(receipts: list[DatevAssignmentReceiptCsvRow]) -> None:
        remaining = _MAX_RECEIPT_CANDIDATES_PER_BANK_ROW - len(selected)
        if remaining <= 0:
            return
        for receipt in receipts[:remaining]:
            selected.setdefault(receipt.row_key, receipt)

    bank_numbers = _number_terms(bank.purpose) | _number_terms(bank.counterparty)
    for term in bank_numbers:
        add(index.receipts_by_number.get(term, []))

    bank_tokens = _tokens(bank.counterparty, bank.purpose)
    for token in bank_tokens:
        token_receipts = index.receipts_by_token.get(token, [])
        if len(token_receipts) <= _MAX_RECEIPT_CANDIDATES_PER_BANK_ROW:
            add(token_receipts)

    add(_amount_window_receipts(bank, index))

    return list(selected.values())


def _row_without_receipt(bank: DatevAssignmentBankCsvRow) -> DatevAssignmentWorkItemDraft:
    keyword_status = _status_from_keywords(bank)
    if keyword_status is not None:
        status = keyword_status
        note = 'Kein Belegvorschlag: Vorgang wirkt {}.'.format('privat' if status == 'privat' else 'intern')
    elif bank.amount is not None and bank.amount > 0:
        status = 'einnahme'
        note = 'Kein Belegvorschlag: Zahlungseingang ohne passenden Beleg im DATEV-Belegexport.'
    else:
        status = 'fehlt'
        note = 'Kein passender Beleg im DATEV-Belegexport gefunden.'
    return DatevAssignmentWorkItemDraft(
        bank_row_key=bank.row_key,
        bank_row_no=bank.row_no,
        booking_date=bank.booking_date,
        bank_amount=bank.amount,
        counterparty=bank.counterparty,
        purpose=bank.purpose,
        status=status,
        confidence=100 if status in {'privat', 'intern', 'einnahme'} else 0,
        provider_name=bank.counterparty,
        datev_search_term='',
        receipt_row_key=None,
        receipt_row_no=None,
        receipt_amount=None,
        amount_delta=None,
        reasons=[],
        note=note,
        candidates=[],
    )


def build_datev_assignment_match_preview(
    bank_rows: list[DatevAssignmentBankCsvRow],
    receipt_rows: list[DatevAssignmentReceiptCsvRow],
    profile: dict | None = None,
) -> DatevAssignmentMatchPreview:
    with matching_context(_norm, profile):
        return _build_datev_assignment_match_preview(bank_rows, receipt_rows)


def _build_datev_assignment_match_preview(
    bank_rows: list[DatevAssignmentBankCsvRow],
    receipt_rows: list[DatevAssignmentReceiptCsvRow],
) -> DatevAssignmentMatchPreview:
    preview_bank_rows = bank_rows[:_MAX_BANK_ROWS_FOR_MATCH_PREVIEW]
    valid_receipts = [row for row in receipt_rows if row.is_valid][:_MAX_RECEIPT_ROWS_FOR_MATCH_PREVIEW]
    receipt_index = _build_receipt_search_index(valid_receipts)
    items: list[DatevAssignmentWorkItemDraft] = []
    candidates_by_bank: dict[str, list[DatevAssignmentMatchCandidate]] = {}
    top_receipt_claims: dict[str, int] = {}

    for bank in preview_bank_rows:
        if bank.error_message or bank.datev_checked is True or _status_from_keywords(bank) is not None:
            continue
        candidates = [
            candidate
            for receipt in _candidate_receipts_for_bank(bank, receipt_index)
            if (candidate := _candidate_for(bank, receipt)) is not None
        ]
        candidates.sort(key=lambda item: (-item.score, item.amount_delta or 0, item.receipt_row_no))
        candidates_by_bank[bank.row_key] = candidates[:5]
        if candidates and not candidates[0].direction_mismatch:
            top_receipt_claims[candidates[0].receipt_row_key] = top_receipt_claims.get(candidates[0].receipt_row_key, 0) + 1

    for bank in preview_bank_rows:
        if bank.error_message:
            items.append(DatevAssignmentWorkItemDraft(
                bank_row_key=bank.row_key,
                bank_row_no=bank.row_no,
                booking_date=bank.booking_date,
                bank_amount=bank.amount,
                counterparty=bank.counterparty,
                purpose=bank.purpose,
                status='pruefen',
                confidence=0,
                provider_name=bank.counterparty,
                datev_search_term='',
                receipt_row_key=None,
                receipt_row_no=None,
                receipt_amount=None,
                amount_delta=None,
                reasons=[],
                note='Kontobewegung konnte nicht belastbar gelesen werden: {}'.format(bank.error_message),
                candidates=[],
            ))
            continue

        if bank.datev_checked is True:
            items.append(DatevAssignmentWorkItemDraft(
                bank_row_key=bank.row_key,
                bank_row_no=bank.row_no,
                booking_date=bank.booking_date,
                bank_amount=bank.amount,
                counterparty=bank.counterparty,
                purpose=bank.purpose,
                status='erledigt',
                confidence=100,
                provider_name=bank.counterparty,
                datev_search_term='',
                receipt_row_key=None,
                receipt_row_no=None,
                receipt_amount=None,
                amount_delta=None,
                reasons=['DATEV-Geprueft ist Ja'],
                note='Kontobewegung ist im DATEV-Export bereits als geprueft markiert.',
                candidates=[],
            ))
            continue

        if _status_from_keywords(bank) is not None:
            items.append(_row_without_receipt(bank))
            continue

        candidates = candidates_by_bank.get(bank.row_key, [])
        if not candidates:
            items.append(_row_without_receipt(bank))
            continue

        best = candidates[0]
        competing_candidates = [candidate for candidate in candidates[1:] if not candidate.direction_mismatch]
        second = competing_candidates[0] if competing_candidates else None
        ambiguous = second is not None and best.score - second.score < 12
        duplicate_claim = top_receipt_claims.get(best.receipt_row_key, 0) > 1

        if best.direction_mismatch:
            status: DatevAssignmentWorkStatus = 'pruefen'
            note = 'Belegkandidat passt in Betrag/Name, aber die Bankrichtung passt nicht zum Belegtyp.'
        elif ambiguous or duplicate_claim:
            status: DatevAssignmentWorkStatus = 'pruefen'
            note = 'Mehrere Belegkandidaten oder derselbe Beleg wird von mehreren Kontobewegungen beansprucht. Bitte manuell pruefen.'
        elif best.score >= 80:
            status = 'zuordnen'
            note = 'Eindeutiger Vorschlag fuer manuelle DATEV-Zuordnung.'
        elif best.score >= 60:
            status = 'beleg_da'
            note = 'Belegkandidat vorhanden, aber fachlich pruefen.'
        else:
            status = 'pruefen'
            note = 'Schwacher Belegkandidat. Bitte manuell pruefen.'

        items.append(DatevAssignmentWorkItemDraft(
            bank_row_key=bank.row_key,
            bank_row_no=bank.row_no,
            booking_date=bank.booking_date,
            bank_amount=bank.amount,
            counterparty=bank.counterparty,
            purpose=bank.purpose,
            status=status,
            confidence=best.score,
            provider_name=best.vendor_name or bank.counterparty,
            datev_search_term=_search_term(receipt_index.receipts_by_key[best.receipt_row_key]),
            receipt_row_key=best.receipt_row_key,
            receipt_row_no=best.receipt_row_no,
            receipt_amount=best.gross_amount,
            amount_delta=best.amount_delta,
            reasons=best.reasons,
            note=note,
            candidates=candidates,
        ))

    summary = DatevAssignmentMatchSummary(
        total_bank_rows=len(bank_rows),
        work_item_count=len(items),
        matched_count=sum(1 for item in items if item.status in {'zuordnen', 'beleg_da'}),
        review_count=sum(1 for item in items if item.status == 'pruefen'),
        missing_count=sum(1 for item in items if item.status == 'fehlt'),
        no_receipt_needed_count=sum(1 for item in items if item.status in {'privat', 'einnahme', 'intern'}),
        invalid_bank_row_count=sum(1 for row in bank_rows if not row.is_valid),
        invalid_receipt_row_count=sum(1 for row in receipt_rows if not row.is_valid),
    )
    preview_notes: list[str] = []
    if len(bank_rows) > len(preview_bank_rows):
        preview_notes.append(
            'Kontobewegungen-Preview auf die ersten {} von {} Zeilen begrenzt.'.format(
                len(preview_bank_rows),
                len(bank_rows),
            )
        )
    valid_receipt_count = sum(1 for row in receipt_rows if row.is_valid)
    if valid_receipt_count > len(valid_receipts):
        preview_notes.append(
            'Belegkandidaten-Preview auf die ersten {} von {} gueltigen Belegzeilen begrenzt.'.format(
                len(valid_receipts),
                valid_receipt_count,
            )
        )
    preview_notes.append(
        'Pro Kontobewegung werden maximal {} fachlich vorgefilterte Belegkandidaten bewertet.'.format(
            _MAX_RECEIPT_CANDIDATES_PER_BANK_ROW,
        )
    )
    preview_notes.append(
        'Matching-Preview erzeugt nur Arbeitslisten-Vorschlaege, keine Buchungen, Belege, Steuer-Kennziffern oder DATEV-Uploads.'
    )
    return DatevAssignmentMatchPreview(
        items=items,
        summary=summary,
        note=' '.join(preview_notes),
    )


def build_datev_assignment_match_preview_from_parsed(
    bank_csv: DatevAssignmentParsedCsv,
    receipt_csv: DatevAssignmentParsedCsv,
    profile: dict | None = None,
) -> DatevAssignmentMatchPreview:
    if bank_csv.kind != 'bank':
        raise ValueError('Erste DATEV-Datei muss Kontobewegungen enthalten.')
    if receipt_csv.kind != 'receipts':
        raise ValueError('Zweite DATEV-Datei muss Belege enthalten.')
    return build_datev_assignment_match_preview(bank_csv.bank_rows, receipt_csv.receipt_rows, profile=profile)
