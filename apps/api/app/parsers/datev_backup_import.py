from __future__ import annotations

import csv
import hashlib
import html.parser
import io
import json
import re
import subprocess
import shutil
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path
from typing import Optional


MONTHS = {
    'jan': 1, 'januar': 1, 'feb': 2, 'februar': 2, 'mar': 3, 'maerz': 3, 'märz': 3, 'mrz': 3, 'apr': 4, 'april': 4,
    'mai': 5, 'jun': 6, 'juni': 6, 'jul': 7, 'juli': 7, 'aug': 8, 'august': 8,
    'sep': 9, 'sept': 9, 'september': 9, 'okt': 10, 'oktober': 10,
    'nov': 11, 'november': 11, 'dez': 12, 'dezember': 12,
}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def parse_de_number(value: object) -> Optional[float]:
    if value is None:
        return None
    raw = str(value).strip().replace('\xa0', ' ')
    if not raw or raw.lower() == 'nan':
        return None
    raw = raw.replace('EUR', '').replace('€', '').replace('%', '').strip()
    if raw in {'-', '–'}:
        return None
    if re.fullmatch(r'0+', raw):
        return 0.0
    if ',' in raw:
        raw = raw.replace('.', '').replace(',', '.')
    try:
        return round(float(raw), 2)
    except ValueError:
        return None


def parse_de_date(value: object) -> Optional[str]:
    raw = str(value or '').strip()
    match = re.match(r'^(\d{1,2})\.(\d{1,2})\.(\d{4})$', raw)
    if not match:
        return None
    day, month, year = match.groups()
    try:
        return date(int(year), int(month), int(day)).isoformat()
    except ValueError:
        return None


def month_end(year: int, month: int) -> str:
    import calendar

    return f'{year:04d}-{month:02d}-{calendar.monthrange(year, month)[1]:02d}'


def _norm(value: str) -> str:
    return re.sub(r'[^a-z0-9]+', '', value.lower().replace('ä', 'ae').replace('ö', 'oe').replace('ü', 'ue'))


@dataclass(frozen=True)
class ParsedSource:
    path: str
    name: str
    kind: str
    sha256: str
    period_year: Optional[int]
    period_month: Optional[int]
    confidence: str
    notes: str = ''

    @property
    def id(self) -> str:
        stem = re.sub(r'[^a-z0-9]+', '-', self.name.lower()).strip('-')
        return f'datev-src-{stem}-{self.sha256[:12]}'

    @property
    def period_start(self) -> Optional[str]:
        if self.period_year is None:
            return None
        if self.period_month is None:
            return f'{self.period_year}-01-01'
        return f'{self.period_year}-01-01'

    @property
    def period_end(self) -> Optional[str]:
        if self.period_year is None:
            return None
        if self.period_month is None:
            return f'{self.period_year}-12-31'
        return month_end(self.period_year, self.period_month)


@dataclass(frozen=True)
class SusaAccountBalance:
    source_id: str
    account_number: str
    account_name: str
    period_year: int
    period_month: int
    eb_soll: Optional[float]
    eb_haben: Optional[float]
    period_soll: Optional[float]
    period_haben: Optional[float]
    ytd_soll: Optional[float]
    ytd_haben: Optional[float]
    saldo_soll: Optional[float]
    saldo_haben: Optional[float]
    provenance: dict

    @property
    def id(self) -> str:
        return f'{self.source_id}:acct:{self.account_number}'

    @property
    def signed_saldo(self) -> Optional[float]:
        if self.saldo_soll is None and self.saldo_haben is None:
            return None
        return round((self.saldo_soll or 0.0) - (self.saldo_haben or 0.0), 2)

    @property
    def ytd_revenue_value(self) -> float:
        return round((self.ytd_haben or 0.0) - (self.ytd_soll or 0.0), 2)

    @property
    def ytd_cost_value(self) -> float:
        return round((self.ytd_soll or 0.0) - (self.ytd_haben or 0.0), 2)


@dataclass(frozen=True)
class BwaStatement:
    source_id: str
    statement_kind: str
    year: int
    month: Optional[int]
    income_total: Optional[float]
    business_expenses_total: Optional[float]
    preliminary_result: Optional[float]
    sum_revenue: Optional[float]
    sum_costs: Optional[float]
    confidence: str
    provenance: dict

    @property
    def id(self) -> str:
        period = f'{self.year}-{self.month:02d}' if self.month else str(self.year)
        return f'{self.source_id}:bwa:{self.statement_kind}:{period}'


@dataclass(frozen=True)
class DocumentExportRow:
    source_id: str
    row_no: int
    beleg_id: str
    belegart: str
    partner_name: str
    invoice_number: str
    invoice_date: Optional[str]
    amount: Optional[float]
    currency: str
    account_number: str
    account_name: str
    tax_percent: Optional[float]
    document_type: str
    booking_text: str
    paid_status: str
    due_date: Optional[str]
    storage_location: str
    raw: dict

    @property
    def id(self) -> str:
        key = self.beleg_id or f'row-{self.row_no}'
        key = hashlib.sha1(key.encode('utf-8')).hexdigest()[:16]
        return f'{self.source_id}:doc:{key}'


@dataclass(frozen=True)
class ParsedSusaCsv:
    source: ParsedSource
    accounts: list[SusaAccountBalance]


@dataclass(frozen=True)
class ParsedBwaFile:
    source: ParsedSource
    statements: list[BwaStatement]


@dataclass(frozen=True)
class ParsedDocumentExport:
    source: ParsedSource
    rows: list[DocumentExportRow]


class _TableParser(html.parser.HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.tables: list[list[list[str]]] = []
        self._table: Optional[list[list[str]]] = None
        self._row: Optional[list[str]] = None
        self._cell: Optional[list[str]] = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        if tag == 'table':
            self._table = []
        elif tag == 'tr' and self._table is not None:
            self._row = []
        elif tag in {'td', 'th'} and self._row is not None:
            self._cell = []

    def handle_data(self, data: str) -> None:
        if self._cell is not None:
            self._cell.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag in {'td', 'th'} and self._cell is not None and self._row is not None:
            self._row.append(' '.join(''.join(self._cell).split()))
            self._cell = None
        elif tag == 'tr' and self._row is not None and self._table is not None:
            if any(cell.strip() for cell in self._row):
                self._table.append(self._row)
            self._row = None
        elif tag == 'table' and self._table is not None:
            if self._table:
                self.tables.append(self._table)
            self._table = None


def _html_tables(path: Path) -> list[list[list[str]]]:
    parser = _TableParser()
    raw = path.read_bytes()
    try:
        text = raw.decode('utf-8')
    except UnicodeDecodeError:
        text = raw.decode('cp1252', errors='replace')
    parser.feed(text)
    return parser.tables


def _period_from_filename(path: Path) -> tuple[Optional[int], Optional[int]]:
    match = re.search(r'(20\d{2})[-_](\d{2}|Q[1-4])', path.name, re.IGNORECASE)
    if not match:
        match_year = re.search(r'(20\d{2})', path.name)
        return (int(match_year.group(1)), None) if match_year else (None, None)
    year = int(match.group(1))
    token = match.group(2).upper()
    if token.startswith('Q'):
        return year, int(token[1]) * 3
    return year, int(token)


def parse_susa_csv(path: Path) -> ParsedSusaCsv:
    text = path.read_text(encoding='utf-8-sig', errors='replace')
    raw_rows = list(csv.reader(io.StringIO(text), delimiter=';'))
    header_idx = next(
        (i for i, row in enumerate(raw_rows) if row and row[0].strip() == 'Konto' and 'Kontobezeichnung' in row),
        None,
    )
    if header_idx is None:
        raise ValueError(f'Kein SuSa-Header gefunden: {path}')
    headers = [cell.strip() for cell in raw_rows[header_idx]]
    period_year, period_month = _period_from_filename(path)
    if period_year is None or period_month is None:
        title = '\n'.join(';'.join(row) for row in raw_rows[:8]).lower()
        year_match = re.search(r'(20\d{2})', title)
        month_match = next((m for name, m in MONTHS.items() if name in title), None)
        if year_match and month_match:
            period_year, period_month = int(year_match.group(1)), month_match
    if period_year is None or period_month is None:
        raise ValueError(f'Periode nicht aus SuSa-Datei ableitbar: {path.name}')

    source = ParsedSource(
        path=str(path),
        name=path.name,
        kind='susa_csv',
        sha256=sha256_file(path),
        period_year=period_year,
        period_month=period_month,
        confidence='high',
        notes='DATEV Summen- und Saldenliste CSV; Werte je Konto mit YTD und Saldo.',
    )

    def idx(label: str) -> int:
        return headers.index(label)

    month_name = next(k.capitalize() for k, v in MONTHS.items() if v == period_month and len(k) > 3)
    period_soll_col = next((h for h in headers if h.endswith(' Soll') and not h.startswith('Januar -') and not h.startswith('Saldo per') and h != 'EB-Wert Soll'), f'{month_name} Soll')
    period_haben_col = period_soll_col.replace(' Soll', ' Haben')
    ytd_soll_col = next(h for h in headers if h.startswith('Januar -') and h.endswith(' Soll'))
    ytd_haben_col = ytd_soll_col.replace(' Soll', ' Haben')
    saldo_soll_col = next(h for h in headers if h.startswith('Saldo per') and h.endswith(' Soll'))
    saldo_haben_col = saldo_soll_col.replace(' Soll', ' Haben')

    accounts: list[SusaAccountBalance] = []
    for raw in raw_rows[header_idx + 1:]:
        if not raw or not (raw[0].strip() if len(raw) > 0 else ''):
            continue
        row = {headers[i]: raw[i].strip() if i < len(raw) else '' for i in range(len(headers))}
        account = row.get('Konto', '').strip().strip('"')
        if not account:
            continue
        accounts.append(SusaAccountBalance(
            source_id=source.id,
            account_number=account,
            account_name=row.get('Kontobezeichnung', '').strip(),
            period_year=period_year,
            period_month=period_month,
            eb_soll=parse_de_number(row.get('EB-Wert Soll')),
            eb_haben=parse_de_number(row.get('EB-Wert Haben')),
            period_soll=parse_de_number(row.get(period_soll_col)),
            period_haben=parse_de_number(row.get(period_haben_col)),
            ytd_soll=parse_de_number(row.get(ytd_soll_col)),
            ytd_haben=parse_de_number(row.get(ytd_haben_col)),
            saldo_soll=parse_de_number(row.get(saldo_soll_col)),
            saldo_haben=parse_de_number(row.get(saldo_haben_col)),
            provenance={'source_file': path.name, 'row_header': header_idx + 1, 'columns': headers},
        ))
    return ParsedSusaCsv(source=source, accounts=accounts)


def _row_value(rows: list[list[str]], label: str, col: int, occurrence: int = 1) -> Optional[float]:
    seen = 0
    target = _norm(label)
    for row in rows:
        if not row:
            continue
        if _norm(row[0]) == target:
            seen += 1
            if seen == occurrence:
                return parse_de_number(row[col] if col < len(row) else None)
    return None


def parse_bwa_xls_html(path: Path) -> ParsedBwaFile:
    tables = _html_tables(path)
    main = max(tables, key=len)
    if not main:
        raise ValueError(f'Keine BWA-Tabelle gefunden: {path}')
    header = main[0]
    source_year, source_month = _period_from_filename(path)
    source = ParsedSource(
        path=str(path),
        name=path.name,
        kind='bwa_xls_html',
        sha256=sha256_file(path),
        period_year=source_year,
        period_month=source_month,
        confidence='high',
        notes='DATEV BWA als HTML-XLS exportiert.',
    )
    statements: list[BwaStatement] = []

    is_monthly_overview = 'jahresuebersicht' in path.name.lower()

    # 3-Jahresvergleich: Spalten "Jan/2025 - Dez/2025".
    annual_cols: list[tuple[int, int]] = []
    for idx, cell in enumerate(header):
        match = re.fullmatch(r'(Jan|Aug)/(\d{4})\s*-\s*Dez/\2', str(cell).strip())
        if match:
            annual_cols.append((idx, int(match.group(2))))
    for col, year in annual_cols:
        full_year_column = str(header[col]).strip().startswith('Jan/')
        statements.append(BwaStatement(
            source_id=source.id,
            statement_kind='annual',
            year=year,
            month=None,
            income_total=_row_value(main, 'Betriebseinnahmen', col, occurrence=2),
            business_expenses_total=_row_value(main, 'Betriebsausgaben', col, occurrence=2),
            preliminary_result=_row_value(main, 'Einnahmen-Ausgaben-BWA', col, occurrence=1),
            sum_revenue=_row_value(main, '= Summe der Erlöse', col, occurrence=1) if full_year_column else None,
            sum_costs=_row_value(main, '= Summe der Kosten', col, occurrence=1) if full_year_column else None,
            confidence='high',
            provenance={
                'source_file': path.name,
                'column': col,
                'header': header[col],
                'sum_fields': 'parsed' if full_year_column else 'suppressed_partial_period_header',
            },
        ))

    # Jahresuebersicht: Monatsspalten Jan/2025 ... Dez/2025 plus letzte Jahressumme.
    if not is_monthly_overview:
        return ParsedBwaFile(source=source, statements=statements)

    for idx, cell in enumerate(header):
        match = re.fullmatch(r'([A-Za-zÄÖÜäöü]{3,9})/(\d{4})', str(cell).strip())
        if not match:
            continue
        month = MONTHS.get(match.group(1).lower())
        if month is None:
            continue
        year = int(match.group(2))
        statements.append(BwaStatement(
            source_id=source.id,
            statement_kind='monthly',
            year=year,
            month=month,
            income_total=_row_value(main, 'Betriebseinnahmen', idx, occurrence=2),
            business_expenses_total=_row_value(main, 'Betriebsausgaben', idx, occurrence=2),
            preliminary_result=_row_value(main, 'Einnahmen-Ausgaben-BWA', idx, occurrence=1),
            sum_revenue=_row_value(main, '= Summe der Erlöse', idx, occurrence=1),
            sum_costs=_row_value(main, '= Summe der Kosten', idx, occurrence=1),
            confidence='high',
            provenance={'source_file': path.name, 'column': idx, 'header': header[idx]},
        ))
    return ParsedBwaFile(source=source, statements=statements)


def _extract_pdf_text(path: Path) -> str:
    try:
        import pdfplumber  # type: ignore
    except Exception:
        pdfplumber = None
    if pdfplumber is not None:
        try:
            with pdfplumber.open(path) as pdf:
                return '\n'.join(page.extract_text() or '' for page in pdf.pages)
        except Exception:
            pass
    pdftotext = shutil.which('pdftotext')
    if pdftotext:
        try:
            result = subprocess.run(
                [pdftotext, '-layout', str(path), '-'],
                check=False,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                timeout=30,
            )
            return result.stdout or ''
        except Exception:
            return ''
    return ''


def _line_money_value(line: str) -> Optional[float]:
    tokens = re.findall(r'[+-]?\d[\d.]*,\d{2}', line)
    values = [parse_de_number(token) for token in tokens]
    numbers = [value for value in values if value is not None]
    if not numbers:
        return None
    for value in reversed(numbers):
        if abs(value) > 100.0:
            return value
    return numbers[0]


def parse_bwa_pdf(path: Path) -> ParsedBwaFile:
    text = _extract_pdf_text(path)
    year, month = _period_from_filename(path)
    source = ParsedSource(
        path=str(path),
        name=path.name,
        kind='bwa_pdf',
        sha256=sha256_file(path),
        period_year=year,
        period_month=month,
        confidence='medium',
        notes='PDF-Fallback; Werte per Text-Extraktion aus DATEV-BWA.',
    )
    values: dict[str, float] = {}
    prefixes = {
        'Betriebseinnahmen': 'income_total',
        'Betriebsausgaben': 'business_expenses_total',
        '= Summe der Erlöse': 'sum_revenue',
        '= Summe der Kosten': 'sum_costs',
        'Einnahmen-Ausgaben-BWA': 'preliminary_result',
    }
    for line in text.splitlines():
        line = ' '.join(line.split())
        for prefix, key in prefixes.items():
            if line.startswith(prefix):
                parsed = _line_money_value(line)
                if parsed is not None:
                    values[key] = parsed
    meaningful_values = [value for value in values.values() if value is not None and abs(value) > 0.01]
    if not meaningful_values:
        return ParsedBwaFile(source=source, statements=[])
    statement = BwaStatement(
        source_id=source.id,
        statement_kind='ytd' if month else 'annual',
        year=year or 0,
        month=month,
        income_total=values.get('income_total'),
        business_expenses_total=values.get('business_expenses_total'),
        preliminary_result=values.get('preliminary_result'),
        sum_revenue=values.get('sum_revenue'),
        sum_costs=values.get('sum_costs'),
        confidence='medium',
        provenance={'source_file': path.name, 'parser': 'pdf_text'},
    )
    return ParsedBwaFile(source=source, statements=[statement] if year else [])


def _decode_belegexport(data: bytes) -> str:
    """DATEV UO exportiert heute UTF-8 mit BOM, ältere Exporte kamen als cp1252. Ein
    `errors='replace'` auf UTF-8 machte aus jedem cp1252-Umlaut ein Ersatzzeichen - und damit
    auch aus den Spaltennamen "Geschäftspartner-Name"/"Fällig ohne Skonto" leere Felder."""
    try:
        return data.decode('utf-8-sig')
    except UnicodeDecodeError:
        return data.decode('cp1252', errors='replace')


def parse_document_export_csv(path: Path) -> ParsedDocumentExport:
    return parse_document_export_bytes(path.read_bytes(), path)


def parse_document_export_bytes(data: bytes, path: Path) -> ParsedDocumentExport:
    """Wie parse_document_export_csv, für bereits (abgesichert) gelesene Bytes. Inhalt und
    Prüfsumme stammen so sicher aus demselben Dateistand."""
    text = _decode_belegexport(data)
    reader = csv.DictReader(io.StringIO(text), delimiter=';', quotechar='"')
    year, month = _period_from_filename(path)
    source = ParsedSource(
        path=str(path),
        name=path.name,
        kind='belegexport_csv',
        sha256=hashlib.sha256(data).hexdigest(),
        period_year=year,
        period_month=month,
        confidence='high',
        notes='DATEV Belegexport CSV; Detaildaten nur fuer enthaltene Exportperiode.',
    )
    rows: list[DocumentExportRow] = []
    for row_no, row in enumerate(reader, start=2):
        if not any((value or '').strip() for value in row.values()):
            continue
        raw = {str(k or ''): v for k, v in row.items()}
        rows.append(DocumentExportRow(
            source_id=source.id,
            row_no=row_no,
            beleg_id=(raw.get('Beleg-ID') or '').strip(),
            belegart=(raw.get('Belegart') or '').strip(),
            partner_name=(raw.get('Geschäftspartner-Name') or '').strip(),
            invoice_number=(raw.get('Rechnungs-Nr.') or '').strip(),
            invoice_date=parse_de_date(raw.get('Rechnungsdatum')),
            amount=parse_de_number(raw.get('Rechnungsbetrag')),
            currency=(raw.get('WKZ') or '').strip(),
            account_number=(raw.get('Konto') or '').strip(),
            account_name=(raw.get('Konto-Bezeichnung') or '').strip(),
            tax_percent=parse_de_number(raw.get('Steuer in %')),
            document_type=(raw.get('Belegtyp') or '').strip(),
            booking_text=(raw.get('Buchungstext') or '').strip(),
            paid_status=(raw.get('Bezahlt') or '').strip(),
            due_date=parse_de_date(raw.get('Fällig ohne Skonto')),
            storage_location=(raw.get('Ablageort') or '').strip(),
            raw=raw,
        ))
    return ParsedDocumentExport(source=source, rows=rows)


def source_for_pdf(path: Path, kind: str) -> ParsedSource:
    year, month = _period_from_filename(path)
    return ParsedSource(
        path=str(path),
        name=path.name,
        kind=kind,
        sha256=sha256_file(path),
        period_year=year,
        period_month=month,
        confidence='low',
        notes='PDF-Quelle registriert; Detailwerte werden nur konservativ extrahiert.',
    )


def as_json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)
