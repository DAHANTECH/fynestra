"""FYRST-CSV-Validierung fuer Steuerpaket-Import-Entwuerfe.

Dieser Service parst und validiert CSV-Zeilen, schreibt aber nichts in die DB.
Persistenz, Dubletten gegen Bestand und Audit liegen im Repository.
"""
from __future__ import annotations

import csv
import hashlib
import io
import math
import re
import unicodedata
from dataclasses import dataclass
from datetime import date
from typing import Iterable, Literal, Optional


FyrstCsvFormat = Literal['fyrst_raw', 'fyrst_categorized', 'datev_kontobewegungen', 'bank_standard']
Direction = Literal['inflow', 'outflow']


class FyrstCsvValidationError(ValueError):
    pass


@dataclass
class FyrstParsedRow:
    row_no: int
    booking_date: Optional[date]
    direction: Optional[Direction]
    amount: Optional[float]
    counterparty: str
    purpose: str
    import_key: Optional[str]
    row_hash: str
    error_message: Optional[str]

    @property
    def is_valid(self) -> bool:
        return self.error_message is None


@dataclass
class FyrstParsedCsv:
    format: FyrstCsvFormat
    rows: list[FyrstParsedRow]
    file_sha256: str


def _decode_csv(data: bytes) -> str:
    for encoding in ('utf-8-sig', 'cp1252', 'latin-1'):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode('utf-8', errors='replace')


def _norm_header(value: str) -> str:
    value = unicodedata.normalize('NFKD', value)
    value = ''.join(ch for ch in value if not unicodedata.combining(ch))
    return re.sub(r'[^a-z0-9]+', '', value.lower())


def _parse_de_amount(value: str) -> tuple[Optional[float], Optional[str]]:
    raw = (value or '').strip().replace('\u00a0', ' ')
    if not raw:
        return None, None
    raw = raw.replace('EUR', '').replace('€', '').strip()
    try:
        return float(raw.replace('.', '').replace(',', '.')), None
    except ValueError:
        return None, f'Betrag nicht lesbar: {value}'


def _parse_de_date(value: str) -> tuple[Optional[date], Optional[str]]:
    raw = (value or '').strip()
    m = re.match(r'^(\d{1,2})\.(\d{1,2})\.(\d{4})$', raw)
    if not m:
        return None, f'Datum nicht lesbar: {value}'
    try:
        return date(int(m.group(3)), int(m.group(2)), int(m.group(1))), None
    except ValueError:
        return None, f'Datum ungueltig: {value}'


def _find_header(rows: list[list[str]]) -> tuple[int, FyrstCsvFormat]:
    for i, row in enumerate(rows):
        # Ganze, mit ; getrennte Spaltennamen: eine Komma- oder Tab-Datei mit denselben
        # Wörtern ist kein DATEV-Export und geht an den allgemeinen Bankparser.
        columns = {_norm_header(cell) for cell in row}
        if {'buchungsdatum', 'betragineur'} <= columns:
            return i, 'datev_kontobewegungen'
        if 'buchungstag' in columns and columns.intersection({'soll', 'haben'}):
            return i, 'fyrst_raw'
        if {'datum', 'betrag', 'kategorie'} <= columns:
            return i, 'fyrst_categorized'
    raise FyrstCsvValidationError(_BANK_HEADER_ERROR)


def _idx(headers: list[str], *names: str) -> Optional[int]:
    lookup = {_norm_header(h): i for i, h in enumerate(headers)}
    for name in names:
        hit = lookup.get(_norm_header(name))
        if hit is not None:
            return hit
    return None


def _cell(row: list[str], index: Optional[int]) -> str:
    if index is None or index >= len(row):
        return ''
    return row[index].strip()


def _build_import_key(
    booking_date: date,
    direction: Direction,
    amount: float,
    counterparty: str,
    purpose: str,
) -> str:
    stable = f'{booking_date.isoformat()}::{direction}::{amount}::{counterparty[:60]}::{purpose[:80]}'
    return 'bk::' + hashlib.sha1(stable.encode('utf-8')).hexdigest()[:16]


def _row_hash(row: list[str]) -> str:
    return hashlib.sha1('\u241f'.join(row).encode('utf-8')).hexdigest()[:16]


def _parsed_row(
    *,
    row_no: int,
    raw_row: list[str],
    booking_date_raw: str,
    amount_raw: str,
    direction: Optional[Direction],
    counterparty: str,
    purpose: str,
    extra_errors: list[str],
    bank_standard: bool = False,
) -> FyrstParsedRow:
    errors = list(extra_errors)
    booking_date, date_error = (_parse_bank_date if bank_standard else _parse_de_date)(booking_date_raw)
    if date_error:
        errors.append(date_error)
    amount, amount_error = (_parse_bank_amount if bank_standard else _parse_de_amount)(amount_raw)
    if amount_error:
        errors.append(amount_error)
    if amount is None:
        errors.append('Kein Betrag gefunden.')
    elif amount == 0:
        errors.append('Betrag ist 0.')
    if direction is None:
        errors.append('Keine Richtung erkannt.')

    import_key: Optional[str] = None
    amount_abs = abs(amount) if amount is not None else None
    if not errors and booking_date is not None and amount_abs is not None and direction is not None:
        import_key = _build_import_key(booking_date, direction, amount_abs, counterparty, purpose)

    return FyrstParsedRow(
        row_no=row_no,
        booking_date=booking_date,
        direction=direction,
        amount=amount_abs,
        counterparty=counterparty[:300],
        purpose=purpose[:1000],
        import_key=import_key,
        row_hash=_row_hash(raw_row),
        error_message='; '.join(errors) if errors else None,
    )


def parse_fyrst_csv_bytes(data: bytes) -> FyrstParsedCsv:
    if not data:
        raise FyrstCsvValidationError('CSV-Datei ist leer.')
    if len(data) > 5 * 1024 * 1024:
        raise FyrstCsvValidationError('CSV-Datei ist groesser als 5 MB.')

    text = _decode_csv(data)
    rows = [
        row for row in csv.reader(io.StringIO(text), delimiter=';')
        if any(cell.strip() for cell in row)
    ]
    if not rows:
        raise FyrstCsvValidationError('CSV-Datei enthaelt keine lesbaren Zeilen.')
    try:
        header_idx, fmt = _find_header(rows)
    except FyrstCsvValidationError:
        rows, header_idx = _find_bank_header(text)
        fmt = 'bank_standard'
        columns = {_norm_header(cell) for cell in rows[header_idx]}
        if {'datum', 'betrag', 'kategorie'} <= columns:
            # Kategorisierte Arbeitsdatei mit Komma oder Tab: Beträge ohne Vorzeichen, als
            # Bankformat gelesen würden Ausgaben zu Eingängen. Nicht raten, ablehnen.
            raise FyrstCsvValidationError(
                'Kategorisierte Kontoauszug-Datei bitte mit Semikolon als Trennzeichen speichern.'
            )
    headers = [h.strip() for h in rows[header_idx]]
    data_rows = iter(rows[header_idx + 1:])

    if fmt == 'fyrst_raw':
        parsed_rows = _parse_raw_rows(headers, data_rows, header_idx)
    elif fmt == 'fyrst_categorized':
        parsed_rows = _parse_categorized_rows(headers, data_rows, header_idx)
    elif fmt == 'bank_standard':
        parsed_rows = _parse_bank_rows(headers, data_rows, header_idx)
    else:
        parsed_rows = _parse_datev_rows(headers, data_rows, header_idx)
    if not parsed_rows:
        raise FyrstCsvValidationError('CSV enthaelt keine Buchungszeilen mit Betrag.')
    return FyrstParsedCsv(
        format=fmt,
        rows=parsed_rows,
        file_sha256=hashlib.sha256(data).hexdigest(),
    )


def _parse_raw_rows(headers: list[str], reader: Iterable[list[str]], header_idx: int) -> list[FyrstParsedRow]:
    date_idx = _idx(headers, 'Buchungstag')
    cp_idx = _idx(headers, 'Beguenstigter / Auftraggeber', 'Begünstigter / Auftraggeber')
    purpose_idx = _idx(headers, 'Verwendungszweck')
    debit_idx = _idx(headers, 'Soll')
    credit_idx = _idx(headers, 'Haben')
    if date_idx is None or (debit_idx is None and credit_idx is None):
        raise FyrstCsvValidationError('FYRST-Rohformat braucht mindestens Buchungstag und Soll/Haben.')

    parsed: list[FyrstParsedRow] = []
    for offset, row in enumerate(reader, start=1):
        if not any(cell.strip() for cell in row):
            continue
        debit_raw = _cell(row, debit_idx)
        credit_raw = _cell(row, credit_idx)
        if not debit_raw and not credit_raw:
            continue
        errors: list[str] = []
        direction: Optional[Direction] = None
        amount_raw = ''
        if debit_raw and credit_raw:
            errors.append('Soll und Haben sind gleichzeitig belegt.')
            amount_raw = debit_raw
        elif debit_raw:
            direction = 'outflow'
            amount_raw = debit_raw
        else:
            direction = 'inflow'
            amount_raw = credit_raw
        parsed.append(_parsed_row(
            row_no=header_idx + offset + 1,
            raw_row=row,
            booking_date_raw=_cell(row, date_idx),
            amount_raw=amount_raw,
            direction=direction,
            counterparty=_cell(row, cp_idx),
            purpose=_cell(row, purpose_idx),
            extra_errors=errors,
        ))
    return parsed


# Kategorisierte Arbeitsdateien führen Beträge OHNE Vorzeichen; die Richtung steckt allein in der
# Kategorie (Kategorien wie beleg_matcher.KAT_BETRIEB_AUS/KAT_KEIN_BELEG). Früher galt bei einer
# Kategorie ohne AUSGABE/EINNAHME im Namen "positiv = Eingang": in fyrst_2026_Q1.csv wären so 172
# Ausgaben (SOFTWAREABO, VERSAND_LOGISTIK ...) als Eingang gelesen worden. Kategorien, die beide
# Richtungen kennen (INTERN, FINANZIERUNG, STEUER_ZAHLUNG mit Erstattungen), und unbekannte
# Kategorien bekommen keine Richtung: die Zeile wird als "Keine Richtung erkannt" gemeldet statt geraten.
_KATEGORIE_EINGANG = frozenset({'BETRIEBSEINNAHME'})
_KATEGORIE_AUSGANG = frozenset({
    'BETRIEBSAUSGABE', 'SOFTWAREABO', 'EINKAUF_LIEFERANT', 'VERSAND_LOGISTIK', 'BUCHHALTUNG_STEUER',
    'MARKETING', 'BANKGEBUEHREN', 'KRAFTSTOFF', 'PRIVATAUSGABE', 'PRIVATENTNAHME',
})


def _richtung_aus_kategorie(category: str, amount: Optional[float]) -> Optional[Direction]:
    eingang = category in _KATEGORIE_EINGANG or 'EINNAHME' in category
    ausgang = category in _KATEGORIE_AUSGANG or 'AUSGABE' in category
    if eingang == ausgang:
        # Weder noch (unbekannt/zweiseitig) oder beides: nur ein ausdrückliches Minus ist sicher.
        return 'outflow' if amount is not None and amount < 0 else None
    if amount is not None and amount < 0:
        # Minus widerspricht einer Eingangskategorie: nicht raten.
        return 'outflow' if ausgang else None
    return 'inflow' if eingang else 'outflow'


def _parse_categorized_rows(headers: list[str], reader: Iterable[list[str]], header_idx: int) -> list[FyrstParsedRow]:
    date_idx = _idx(headers, 'Datum')
    amount_idx = _idx(headers, 'Betrag')
    cp_idx = _idx(headers, 'Empfaenger_Auftraggeber', 'Empfänger_Auftraggeber')
    purpose_idx = _idx(headers, 'Verwendungszweck', 'Anmerkung')
    category_idx = _idx(headers, 'Kategorie')
    if date_idx is None or amount_idx is None:
        raise FyrstCsvValidationError('Kategorisiertes FYRST-Format braucht mindestens Datum und Betrag.')

    parsed: list[FyrstParsedRow] = []
    for offset, row in enumerate(reader, start=1):
        if not any(cell.strip() for cell in row):
            continue
        amount_raw = _cell(row, amount_idx)
        if not amount_raw:
            continue
        category = _cell(row, category_idx).upper()
        amount, amount_error = _parse_de_amount(amount_raw)
        direction = _richtung_aus_kategorie(category, amount)
        errors = [amount_error] if amount_error else []
        parsed.append(_parsed_row(
            row_no=header_idx + offset + 1,
            raw_row=row,
            booking_date_raw=_cell(row, date_idx),
            amount_raw=amount_raw,
            direction=direction,
            counterparty=_cell(row, cp_idx),
            purpose=_cell(row, purpose_idx),
            extra_errors=errors,
        ))
    return parsed


def _parse_datev_rows(headers: list[str], reader: Iterable[list[str]], header_idx: int) -> list[FyrstParsedRow]:
    date_idx = _idx(headers, 'Buchungsdatum')
    amount_idx = _idx(headers, 'Betrag in EUR')
    cp_idx = _idx(headers, 'Empfaengername/Auftraggeber', 'Empfängername/Auftraggeber')
    purpose_idx = _idx(headers, 'Verwendungszweck')
    if date_idx is None or amount_idx is None:
        raise FyrstCsvValidationError('DATEV-Kontobewegungen brauchen mindestens Buchungsdatum und Betrag in EUR.')

    parsed: list[FyrstParsedRow] = []
    for offset, row in enumerate(reader, start=1):
        if not any(cell.strip() for cell in row):
            continue
        amount_raw = _cell(row, amount_idx)
        if not amount_raw:
            continue
        amount, amount_error = _parse_de_amount(amount_raw)
        direction: Optional[Direction] = None
        if amount is not None:
            direction = 'outflow' if amount < 0 else 'inflow'
        errors = [amount_error] if amount_error else []
        parsed.append(_parsed_row(
            row_no=header_idx + offset + 1,
            raw_row=row,
            booking_date_raw=_cell(row, date_idx),
            amount_raw=amount_raw,
            direction=direction,
            counterparty=_cell(row, cp_idx),
            purpose=_cell(row, purpose_idx),
            extra_errors=errors,
        ))
    return parsed


_BANK_HEADER_ERROR = (
    'Kein unterstützter Kontoauszug-CSV-Header gefunden. Erwartete Spalten: '
    'Datum;Betrag;Gegenpartei;Verwendungszweck. Pflicht sind Datum und Betrag '
    'oder ein Eingang/Ausgang-Spaltenpaar.'
)
_BANK_DATE_NAMES = (
    'Datum', 'Buchungsdatum', 'Buchungstag', 'Buchung', 'Date', 'Booking Date',
    'Wertstellung', 'Valutadatum',
)
_BANK_AMOUNT_NAMES = ('Betrag', 'Betrag (€)', 'Betrag (EUR)', 'Betrag in EUR', 'Umsatz', 'Amount', 'Amount (EUR)')
_BANK_PAIRS = (('Eingang', 'Ausgang'), ('Haben', 'Soll'), ('Gutschrift', 'Lastschrift'), ('Credit', 'Debit'))


def _bank_pair(headers: list[str]) -> tuple[Optional[int], Optional[int]]:
    for incoming, outgoing in _BANK_PAIRS:
        credit, debit = _idx(headers, incoming), _idx(headers, outgoing)
        if credit is not None and debit is not None:
            return credit, debit
    return None, None


def _find_bank_header(text: str) -> tuple[list[list[str]], int]:
    candidates = []
    for delimiter in (';', ',', '\t'):
        rows = [row for row in csv.reader(io.StringIO(text), delimiter=delimiter)
                if any(cell.strip() for cell in row)]
        for i, row in enumerate(rows):
            if _idx(row, *_BANK_DATE_NAMES) is not None and (
                _idx(row, *_BANK_AMOUNT_NAMES) is not None or _bank_pair(row)[0] is not None
            ):
                candidates.append((len(row), rows, i))
                break
    if not candidates:
        raise FyrstCsvValidationError(_BANK_HEADER_ERROR)
    _, rows, index = max(candidates, key=lambda candidate: candidate[0])
    return rows, index


def _parse_bank_date(value: str) -> tuple[Optional[date], Optional[str]]:
    # Uhrzeit-Anteil (2026-03-01 12:00, 2026-03-01T10:00:00) gehört nicht zum Buchungstag.
    raw = re.split(r'[ T]', value.strip(), maxsplit=1)[0]
    match = re.fullmatch(r'(\d{1,2})\.(\d{1,2})\.(\d{4}|\d{2})', raw)
    try:
        if match:
            day, month, year = (int(part) for part in match.groups())
            if len(match.group(3)) == 2:
                year += 2000
            parsed = date(year, month, day)
        elif re.fullmatch(r'\d{4}-\d{2}-\d{2}', raw):
            parsed = date.fromisoformat(raw)
        else:
            return None, f'Datum nicht lesbar: {value}'
        if not 2000 <= parsed.year <= 2100:
            # Grenzen wie bank_transaction.year (Migration 010).
            return None, f'Datum außerhalb 2000 bis 2100: {value}'
        return parsed, None
    except ValueError:
        return None, f'Datum ungültig: {value}'
    return None, f'Datum nicht lesbar: {value}'


def _parse_bank_amount(value: str) -> tuple[Optional[float], Optional[str]]:
    # Nur Euro: ein anderes Währungszeichen würde sonst still als Euro gezählt.
    if any(unicodedata.category(ch) == 'Sc' and ch != '€' for ch in value):
        return None, f'Nur Euro-Beträge werden übernommen: {value}'
    raw = ''.join(ch for ch in value.replace('EUR', '')
                  if not ch.isspace() and ch != '€')
    if not raw:
        return None, None
    if raw.startswith('+'):
        raw = raw[1:]
        if raw.startswith('-'):
            return None, f'Betrag nicht lesbar: {value}'
    if re.fullmatch(r'-?\d{1,3}(,\d{3})+', raw) or re.fullmatch(r'-?\d{1,3}\.\d{3}', raw):
        # "1,234" und "1.234" können Tausendergruppen oder Dezimalbeträge sein: nicht raten.
        return None, f'Betrag mehrdeutig (Tausender- oder Dezimaltrennzeichen?): {value}'
    # Nur eindeutige Schreibweisen, Tausendergruppen positionsgenau; "12.34,56" wird nicht geraten.
    if re.fullmatch(r'-?\d{1,3}(\.\d{3})+(,\d+)?', raw):          # deutsch gruppiert
        raw = raw.replace('.', '').replace(',', '.')
    elif re.fullmatch(r'-?\d{1,3}(,\d{3})+\.\d+', raw):            # englisch gruppiert
        raw = raw.replace(',', '')
    elif re.fullmatch(r'-?\d+,\d+', raw):                          # deutsches Dezimalkomma
        raw = raw.replace(',', '.')
    elif not re.fullmatch(r'-?\d+(\.\d+)?', raw):                  # ganze Zahl oder Dezimalpunkt
        return None, f'Betrag nicht lesbar: {value}'
    amount = float(raw)
    if math.isfinite(amount):
        return amount, None
    return None, f'Betrag nicht lesbar: {value}'


def _parse_bank_rows(headers: list[str], reader: Iterable[list[str]], header_idx: int) -> list[FyrstParsedRow]:
    date_idx = _idx(headers, *_BANK_DATE_NAMES)
    amount_idx = _idx(headers, *_BANK_AMOUNT_NAMES)
    # Kennzeichenspalte (Volksbanken u.a.): Betrag ohne Vorzeichen, Richtung als S/H.
    marker_idx = _idx(headers, 'Soll/Haben', 'S/H', 'Soll-Haben', 'Soll/Haben-Kennzeichen',
                      'Kennzeichen', 'Debit/Credit', 'Credit/Debit', 'Credit/Debit Indicator')
    credit_idx, debit_idx = _bank_pair(headers)
    for idx in (amount_idx, credit_idx, debit_idx):
        kopf = headers[idx] if idx is not None else ''
        fremd = [c for c in re.findall(r'\b[A-Z]{3}\b', kopf) if c != 'EUR']
        if fremd or any(unicodedata.category(ch) == 'Sc' and ch != '€' for ch in kopf):
            # _norm_header entfernt Währungszeichen; "Amount ($)" wäre sonst eine Euro-Spalte.
            raise FyrstCsvValidationError(f'Nur Euro-Konten werden übernommen (Spalte "{kopf}").')
    # Gegenpartei je Zeile aus der gefüllten Spalte, getrennte Spalten nach Richtung: bei
    # Eingängen zuerst der Zahlende, bei Ausgängen zuerst der Empfänger. Sonst landet der
    # eigene Kontoinhaber in der Gegenpartei und echte Zahlungen werden zu Dubletten.
    def spalten(*names: str) -> list[int]:
        return [i for name in names if (i := _idx(headers, name)) is not None]
    zahler = spalten('Auftraggeber', 'Zahlungspflichtige*r')
    empfaenger = spalten('Empfänger', 'Zahlungsempfänger*in', 'Payee')
    neutral = spalten('Gegenpartei', 'Auftraggeber/Empfänger', 'Begünstigter/Zahlungspflichtiger',
                      'Beguenstigter/Zahlungspflichtiger', 'Begünstigter / Auftraggeber',
                      'Empfängername/Auftraggeber', 'Empfänger_Auftraggeber', 'Partner Name',
                      'Counterparty', 'Name')
    cp_order = {
        'inflow': list(dict.fromkeys(neutral + zahler + empfaenger)),
        'outflow': list(dict.fromkeys(neutral + empfaenger + zahler)),
    }
    purpose_idx = _idx(headers, 'Verwendungszweck', 'Buchungstext', 'Beschreibung',
                       'Payment Reference', 'Reference', 'Description', 'Purpose')
    currency_idx = _idx(headers, 'Währung', 'Waehrung', 'Currency')
    parsed = []
    for offset, row in enumerate(reader, start=1):
        errors = []
        if any(cell.strip() for cell in row[len(headers):]):
            # Unquotiertes Dezimalkomma in einer Komma-Datei verschiebt die Spalten.
            errors.append('Mehr Spalten als im Kopf; Beträge mit Komma bitte in Anführungszeichen.')
        currency = _cell(row, currency_idx).upper()
        if currency and currency not in {'EUR', '€'}:
            errors.append(f'Nur Euro-Beträge werden übernommen: {currency}')
        direction: Optional[Direction] = None
        if amount_idx is not None:
            amount_raw = _cell(row, amount_idx)
            if not amount_raw:
                # Saldo-, Summen- und Leerzeilen ohne Betrag sind keine Buchungen.
                continue
            amount, _ = _parse_bank_amount(amount_raw)
            if marker_idx is not None:
                marker = _norm_header(_cell(row, marker_idx))
                if marker in {'s', 'soll', 'd', 'debit', 'dbit'}:
                    direction = 'outflow'
                elif marker in {'h', 'haben', 'c', 'credit', 'crdt'}:
                    direction = 'inflow'
                else:
                    errors.append(f'Soll/Haben-Kennzeichen nicht lesbar: {_cell(row, marker_idx)}')
                if direction == 'inflow' and amount is not None and amount < 0:
                    # Minus und Soll meinen beide Ausgang; nur Minus mit Haben widerspricht sich.
                    errors.append('Betrag mit Minus und Haben-Kennzeichen widersprechen sich.')
            elif amount is not None:
                direction = 'outflow' if amount < 0 else 'inflow'
        else:
            credit, debit = _cell(row, credit_idx), _cell(row, debit_idx)
            # Manche Banken füllen die unbenutzte Spalte mit 0,00 statt leer.
            credit = '' if _parse_bank_amount(credit)[0] == 0 else credit
            debit = '' if _parse_bank_amount(debit)[0] == 0 else debit
            if not credit and not debit:
                continue
            amount_raw = credit or debit
            if credit and debit:
                errors.append('Eingang und Ausgang sind gleichzeitig belegt.')
            elif credit and (_parse_bank_amount(credit)[0] or 0) < 0:
                # Negativer Wert in der Eingangsspalte (Storno?): Richtung nicht raten.
                errors.append('Negativer Betrag in der Eingangsspalte.')
            elif credit or debit:
                direction = 'inflow' if credit else 'outflow'
        parsed.append(_parsed_row(
            row_no=header_idx + offset + 1, raw_row=row,
            booking_date_raw=_cell(row, date_idx), amount_raw=amount_raw,
            direction=direction,
            counterparty=next((c for c in (_cell(row, i) for i in cp_order[direction or 'inflow']) if c), ''),
            purpose=_cell(row, purpose_idx), extra_errors=errors, bank_standard=True,
        ))
    kategorie = {_norm_header(h) for h in headers} & {'kategorie', 'category', 'kat'}
    if amount_idx is not None and kategorie and parsed and all(
        row.direction != 'outflow' for row in parsed
    ):
        # Kategorie-Spalte und kein einziger Ausgang: typisch für Arbeitsdateien mit Beträgen
        # ohne Vorzeichen. Als Bankformat würden alle Ausgaben zu Eingängen.
        raise FyrstCsvValidationError(
            'Die Datei hat eine Kategorie-Spalte, aber keinen Betrag mit Minus. Ausgänge brauchen '
            'ein Minuszeichen oder getrennte Spalten Eingang und Ausgang.'
        )
    return parsed
