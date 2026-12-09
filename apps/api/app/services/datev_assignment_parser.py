"""DATEV-Zuordnung CSV parser.

Reads DATEV bank-movement and receipt-export CSV files into normalized rows.
This module is intentionally pure: it does not write bookings, receipts,
tax values or DATEV data.
"""
from __future__ import annotations

import csv
import hashlib
import io
import re
import unicodedata
from dataclasses import dataclass
from datetime import date
from typing import Literal, Optional


DatevAssignmentCsvKind = Literal['bank', 'receipts']


class DatevAssignmentCsvValidationError(ValueError):
    pass


@dataclass(frozen=True)
class DatevAssignmentBankCsvRow:
    row_no: int
    booking_date: Optional[str]
    amount: Optional[float]
    currency: str
    counterparty: str
    purpose: str
    datev_document_count: Optional[int]
    datev_checked: Optional[bool]
    row_key: str
    raw: dict[str, str]
    error_message: Optional[str]

    @property
    def is_valid(self) -> bool:
        return self.error_message is None


@dataclass(frozen=True)
class DatevAssignmentReceiptCsvRow:
    row_no: int
    document_date: Optional[str]
    gross_amount: Optional[float]
    currency: str
    document_type: str
    vendor_name: str
    invoice_number: str
    datev_document_id: str
    row_key: str
    raw: dict[str, str]
    error_message: Optional[str]

    @property
    def is_valid(self) -> bool:
        return self.error_message is None


@dataclass(frozen=True)
class DatevAssignmentParsedCsv:
    kind: DatevAssignmentCsvKind
    file_sha256: str
    header: list[str]
    bank_rows: list[DatevAssignmentBankCsvRow]
    receipt_rows: list[DatevAssignmentReceiptCsvRow]

    @property
    def row_count(self) -> int:
        return len(self.bank_rows) + len(self.receipt_rows)

    @property
    def valid_count(self) -> int:
        return sum(row.is_valid for row in self.bank_rows) + sum(row.is_valid for row in self.receipt_rows)

    @property
    def error_count(self) -> int:
        return self.row_count - self.valid_count


def _decode_csv(data: bytes) -> str:
    if data.startswith((b'\xff\xfe', b'\xfe\xff')):
        return data.decode('utf-16')
    for encoding in ('utf-8-sig', 'cp1252', 'latin-1'):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode('utf-8', errors='replace')


def _norm_header(value: str) -> str:
    value = unicodedata.normalize('NFKD', value)
    value = ''.join(char for char in value if not unicodedata.combining(char))
    value = value.replace('ß', 'ss')
    return re.sub(r'[^a-z0-9]+', '', value.lower())


def _detect_delimiter(sample: str) -> str:
    try:
        dialect = csv.Sniffer().sniff(sample[:4096], delimiters=';,\t')
    except csv.Error:
        return ';'
    return dialect.delimiter


def _read_rows(text: str) -> list[list[str]]:
    delimiter = _detect_delimiter(text)
    rows = [
        [cell.strip() for cell in row]
        for row in csv.reader(io.StringIO(text), delimiter=delimiter)
        if any(cell.strip() for cell in row)
    ]
    if rows and len(rows[0]) <= 1 and delimiter != ';':
        rows = [
            [cell.strip() for cell in row]
            for row in csv.reader(io.StringIO(text), delimiter=';')
            if any(cell.strip() for cell in row)
        ]
    return rows


def _idx(headers: list[str], *names: str) -> Optional[int]:
    lookup = {_norm_header(header): index for index, header in enumerate(headers)}
    for name in names:
        hit = lookup.get(_norm_header(name))
        if hit is not None:
            return hit
    return None


def _cell(row: list[str], index: Optional[int]) -> str:
    if index is None or index >= len(row):
        return ''
    return row[index].strip()


def _raw_map(headers: list[str], row: list[str]) -> dict[str, str]:
    return {header: _cell(row, index) for index, header in enumerate(headers) if header}


def _parse_de_amount(value: str) -> tuple[Optional[float], Optional[str]]:
    raw = (value or '').strip().replace('\xa0', ' ')
    if not raw:
        return None, None
    negative = raw.startswith('(') and raw.endswith(')')
    raw = raw.strip('()')
    raw = raw.replace('EUR', '').replace('€', '').strip()
    raw = raw.replace(' ', '')
    if raw.endswith('-'):
        negative = True
        raw = raw[:-1]
    if not raw:
        return None, None
    try:
        amount = float(raw.replace('.', '').replace(',', '.'))
    except ValueError:
        return None, 'Betrag nicht lesbar: {}'.format(value)
    return round(-amount if negative else amount, 2), None


def _parse_int(value: str) -> tuple[Optional[int], Optional[str]]:
    raw = (value or '').strip()
    if not raw:
        return None, None
    try:
        return int(raw), None
    except ValueError:
        return None, 'Ganzzahl nicht lesbar: {}'.format(value)


def _parse_bool(value: str) -> Optional[bool]:
    raw = _norm_header(value)
    if raw in {'ja', 'j', 'yes', 'true', '1', 'geprueft', 'gepruft'}:
        return True
    if raw in {'nein', 'n', 'no', 'false', '0', 'ungeprueft', 'ungepruft'}:
        return False
    return None


def _parse_date(value: str) -> tuple[Optional[str], Optional[str]]:
    raw = (value or '').strip()
    if not raw:
        return None, None
    iso_match = re.fullmatch(r'\d{4}-\d{2}-\d{2}', raw)
    if iso_match:
        try:
            return date.fromisoformat(raw).isoformat(), None
        except ValueError:
            return None, 'Datum ungueltig: {}'.format(value)
    match = re.fullmatch(r'(\d{1,2})\.(\d{1,2})\.(\d{2}|\d{4})', raw)
    if not match:
        return None, 'Datum nicht lesbar: {}'.format(value)
    day, month, year = match.groups()
    year_int = int(year)
    if year_int < 100:
        year_int += 2000
    try:
        return date(year_int, int(month), int(day)).isoformat(), None
    except ValueError:
        return None, 'Datum ungueltig: {}'.format(value)


def _row_key(kind: DatevAssignmentCsvKind, row_no: int, row: list[str]) -> str:
    stable = '{}:{}:{}'.format(kind, row_no, '\u241f'.join(row))
    return hashlib.sha1(stable.encode('utf-8')).hexdigest()[:24]


def _find_header(rows: list[list[str]], filename: str) -> tuple[int, DatevAssignmentCsvKind]:
    fallback: Optional[DatevAssignmentCsvKind] = None
    normalized_filename = _norm_header(filename)
    if 'kontobeweg' in normalized_filename or 'kontoumsa' in normalized_filename:
        fallback = 'bank'
    elif 'beleg' in normalized_filename:
        fallback = 'receipts'

    for index, row in enumerate(rows[:20]):
        normalized_cells = {_norm_header(cell) for cell in row}
        normalized_joined = _norm_header(';'.join(row))
        bank_score = 0
        receipt_score = 0
        if 'buchungsdatum' in normalized_cells:
            bank_score += 3
        if 'betragineur' in normalized_cells or 'betrag' in normalized_cells:
            bank_score += 1
        if 'verwendungszweck' in normalized_cells or 'anzahlbelege' in normalized_cells or 'geprueft' in normalized_joined:
            bank_score += 1
        if 'belegdatum' in normalized_cells or 'rechnungsdatum' in normalized_cells:
            receipt_score += 3
        if 'rechnungsbetrag' in normalized_cells or 'belegtyp' in normalized_cells or 'belegart' in normalized_cells:
            receipt_score += 2
        if 'belegnummer' in normalized_cells or 'rechnungsnummer' in normalized_cells:
            receipt_score += 1
        if bank_score >= 4 and bank_score > receipt_score:
            return index, 'bank'
        if receipt_score >= 3 and receipt_score >= bank_score:
            return index, 'receipts'

    if fallback is not None:
        return 0, fallback
    raise DatevAssignmentCsvValidationError(
        'DATEV-CSV nicht erkannt. Erwartet werden Kontobewegungen oder Belege mit DATEV-Headern.'
    )


def parse_datev_assignment_csv_bytes(data: bytes, *, filename: str = '') -> DatevAssignmentParsedCsv:
    if not data:
        raise DatevAssignmentCsvValidationError('CSV-Datei ist leer.')
    if len(data) > 10 * 1024 * 1024:
        raise DatevAssignmentCsvValidationError('CSV-Datei ist groesser als 10 MB.')

    text = _decode_csv(data)
    rows = _read_rows(text)
    if not rows:
        raise DatevAssignmentCsvValidationError('CSV-Datei enthaelt keine lesbaren Zeilen.')
    header_idx, kind = _find_header(rows, filename)
    headers = rows[header_idx]
    data_rows = rows[header_idx + 1:]
    if kind == 'bank':
        bank_rows = _parse_bank_rows(headers, data_rows, header_idx)
        if not bank_rows:
            raise DatevAssignmentCsvValidationError('DATEV-Kontobewegungen enthalten keine Buchungszeilen.')
        return DatevAssignmentParsedCsv(
            kind='bank',
            file_sha256=hashlib.sha256(data).hexdigest(),
            header=headers,
            bank_rows=bank_rows,
            receipt_rows=[],
        )

    receipt_rows = _parse_receipt_rows(headers, data_rows, header_idx)
    if not receipt_rows:
        raise DatevAssignmentCsvValidationError('DATEV-Belegexport enthaelt keine Belegzeilen.')
    return DatevAssignmentParsedCsv(
        kind='receipts',
        file_sha256=hashlib.sha256(data).hexdigest(),
        header=headers,
        bank_rows=[],
        receipt_rows=receipt_rows,
    )


def _parse_bank_rows(
    headers: list[str],
    rows: list[list[str]],
    header_idx: int,
) -> list[DatevAssignmentBankCsvRow]:
    date_idx = _idx(headers, 'Buchungsdatum', 'Buchungstag', 'Datum')
    amount_idx = _idx(headers, 'Betrag in EUR', 'Umsatz', 'Betrag')
    currency_idx = _idx(headers, 'Waehrung', 'Währung', 'Currency')
    counterparty_idx = _idx(
        headers,
        'Empfaengername/Auftraggeber',
        'Empfängername/Auftraggeber',
        'Auftraggeber/Empfaenger',
        'Auftraggeber/Empfänger',
        'Geschaeftspartner',
        'Geschäftspartner',
    )
    purpose_idx = _idx(headers, 'Verwendungszweck', 'Buchungstext', 'Text')
    document_count_idx = _idx(headers, 'Anzahl Belege', 'Belege')
    checked_idx = _idx(headers, 'Geprueft', 'Geprüft')
    if date_idx is None or amount_idx is None:
        raise DatevAssignmentCsvValidationError(
            'DATEV-Kontobewegungen brauchen mindestens Buchungsdatum und Betrag in EUR.'
        )

    parsed: list[DatevAssignmentBankCsvRow] = []
    for offset, row in enumerate(rows, start=1):
        if not any(cell.strip() for cell in row):
            continue
        errors: list[str] = []
        booking_date, date_error = _parse_date(_cell(row, date_idx))
        if date_error:
            errors.append(date_error)
        amount, amount_error = _parse_de_amount(_cell(row, amount_idx))
        if amount_error:
            errors.append(amount_error)
        if amount is None:
            errors.append('Kein Betrag gefunden.')
        document_count, document_count_error = _parse_int(_cell(row, document_count_idx))
        if document_count_error:
            errors.append(document_count_error)
        parsed.append(DatevAssignmentBankCsvRow(
            row_no=header_idx + offset + 1,
            booking_date=booking_date,
            amount=amount,
            currency=_cell(row, currency_idx) or 'EUR',
            counterparty=_cell(row, counterparty_idx)[:300],
            purpose=_cell(row, purpose_idx)[:1000],
            datev_document_count=document_count,
            datev_checked=_parse_bool(_cell(row, checked_idx)),
            row_key=_row_key('bank', header_idx + offset + 1, row),
            raw=_raw_map(headers, row),
            error_message='; '.join(errors) if errors else None,
        ))
    return parsed


def _parse_receipt_rows(
    headers: list[str],
    rows: list[list[str]],
    header_idx: int,
) -> list[DatevAssignmentReceiptCsvRow]:
    date_idx = _idx(headers, 'Belegdatum', 'Rechnungsdatum', 'Datum')
    amount_idx = _idx(headers, 'Rechnungsbetrag', 'Bruttobetrag', 'Betrag')
    currency_idx = _idx(headers, 'Waehrung', 'Währung', 'Currency')
    document_type_idx = _idx(headers, 'Belegtyp', 'Belegart', 'Dokumenttyp')
    vendor_idx = _idx(
        headers,
        'Geschaeftspartner',
        'Geschäftspartner',
        'Anbieter',
        'Lieferant',
        'Kreditor/Debitor',
        'Partner',
    )
    invoice_idx = _idx(headers, 'Belegnummer', 'Rechnungsnummer', 'Beleg-Nr.', 'Rechnung-Nr.', 'Nummer')
    datev_id_idx = _idx(headers, 'Beleg-ID', 'Dokument-ID', 'Dokumentnummer', 'DATEV-ID')
    if date_idx is None or amount_idx is None:
        raise DatevAssignmentCsvValidationError(
            'DATEV-Belege brauchen mindestens Belegdatum/Rechnungsdatum und Rechnungsbetrag.'
        )

    parsed: list[DatevAssignmentReceiptCsvRow] = []
    for offset, row in enumerate(rows, start=1):
        if not any(cell.strip() for cell in row):
            continue
        errors: list[str] = []
        document_date, date_error = _parse_date(_cell(row, date_idx))
        if date_error:
            errors.append(date_error)
        gross_amount, amount_error = _parse_de_amount(_cell(row, amount_idx))
        if amount_error:
            errors.append(amount_error)
        if gross_amount is None:
            errors.append('Kein Rechnungsbetrag gefunden.')
        parsed.append(DatevAssignmentReceiptCsvRow(
            row_no=header_idx + offset + 1,
            document_date=document_date,
            gross_amount=gross_amount,
            currency=_cell(row, currency_idx) or 'EUR',
            document_type=_cell(row, document_type_idx)[:120],
            vendor_name=_cell(row, vendor_idx)[:300],
            invoice_number=_cell(row, invoice_idx)[:180],
            datev_document_id=_cell(row, datev_id_idx)[:180],
            row_key=_row_key('receipts', header_idx + offset + 1, row),
            raw=_raw_map(headers, row),
            error_message='; '.join(errors) if errors else None,
        ))
    return parsed
