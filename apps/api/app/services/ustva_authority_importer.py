from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import sqlite3

from app.core.operator_rules import rule_strings


_SOURCE_KIND = 'ustva_filed'
_SOURCE_LABEL = 'DATEV UStVA PDF (eingereicht)'
_FILENAME_RE = re.compile(r'UStVA_(?P<year>\d{4})-Q(?P<quarter>[1-4])\.pdf$', re.IGNORECASE)
_TEXT_PERIOD_RE = re.compile(r'Voranmeldungszeitraum\s+(?P<quarter>[1-4])\.\s+Quartal\s+(?P<year>\d{4})')
_TEXT_FILED_RE = re.compile(r'übermittelt am:\s*(?P<date>\d{2}\.\d{2}\.\d{4})', re.IGNORECASE)
_NUMBER_RE = re.compile(r'-?(?:\d{1,3}(?:\.\d{3})+|\d+)(?:,\d+)?-?')
# Monats-UVA als Klartext-Extrakt des DATEV-UO-UVA-Formulars (Auswertungen Rechnungswesen).
_MONTH_TEXT_RE = re.compile(r'uva_(?P<year>\d{4})-(?P<month>0[1-9]|1[0-2])\.txt$', re.IGNORECASE)
_MONATE = ('Januar', 'Februar', 'März', 'April', 'Mai', 'Juni', 'Juli', 'August',
           'September', 'Oktober', 'November', 'Dezember')


@dataclass
class UstvaAuthorityImportRow:
    period_label: str
    period_year: int
    period_kind: str
    period_month: int | None
    period_quarter: int | None
    period_start: str
    period_end: str
    source_kind: str
    finality: str
    source_label: str
    source_file: str
    source_sha256: str
    filed_at: str | None
    confidence: str
    owner_verified: int
    kz81_base: float | None = None
    kz81_tax: float | None = None
    kz37_summe_ust: float | None = None
    kz66_vorsteuer: float | None = None
    kz61: float | None = None
    kz67: float | None = None
    kz83_zahllast: float | None = None
    kz43_base: float | None = None
    kz89_base: float | None = None
    kz89_tax: float | None = None
    kz84_base: float | None = None
    kz84_tax: float | None = None
    kz45_base: float | None = None
    kz60_base: float | None = None
    kz62_vorsteuer: float | None = None
    provenance_json: str = '{}'


@dataclass
class UstvaAuthorityImportPlan:
    source_dir: str
    rows: list[UstvaAuthorityImportRow]
    warnings: list[str]


def backup_database(db_path: Path) -> Path:
    timestamp = datetime.now().strftime('%Y%m%d-%H%M%S')
    backup = db_path.with_name(f'{db_path.name}.bak-ustva-authority-{timestamp}')
    shutil.copy2(db_path, backup)
    return backup


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def _extract_text(path: Path) -> str:
    result = subprocess.run(
        ['pdftotext', '-layout', str(path), '-'],
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout


def parse_german_number(value: str) -> float:
    cleaned = value.strip().replace('\u00a0', ' ')
    negative = cleaned.startswith('-') or cleaned.endswith('-')
    cleaned = cleaned.strip('-').replace('.', '').replace(',', '.').replace(' ', '')
    number = float(cleaned)
    return round(-number if negative else number, 2)


def _numbers_after_code(line: str, code: str) -> list[float]:
    match = re.search(rf'(?<![\d.,]){re.escape(code)}(?![\d.,])(?P<tail>.*)$', line)
    if not match:
        return []
    return [parse_german_number(token) for token in _NUMBER_RE.findall(match.group('tail'))]


def _last_number(line: str) -> float | None:
    numbers = [parse_german_number(token) for token in _NUMBER_RE.findall(line)]
    return numbers[-1] if numbers else None


def _period_window(year: int, quarter: int) -> tuple[str, str]:
    start_month = (quarter - 1) * 3 + 1
    end_month = start_month + 3
    start = f'{year:04d}-{start_month:02d}-01'
    if end_month > 12:
        end = f'{year + 1:04d}-{end_month - 12:02d}-01'
    else:
        end = f'{year:04d}-{end_month:02d}-01'
    return start, end


def parse_ustva_kz_values(text: str) -> dict[str, float | None]:
    values: dict[str, float | None] = {
        'kz81_base': None,
        'kz81_tax': None,
        'kz37_summe_ust': None,
        'kz66_vorsteuer': None,
        'kz61': None,
        'kz67': None,
        'kz83_zahllast': None,
        'kz43_base': None,
        'kz89_base': None,
        'kz89_tax': None,
        'kz84_base': None,
        'kz84_tax': None,
        'kz45_base': None,
        'kz60_base': None,
        'kz62_vorsteuer': None,
    }
    for line in text.splitlines():
        if 'Summe Umsatzsteuer' in line:
            values['kz37_summe_ust'] = _last_number(line)
            continue
        if '81' in line:
            numbers = _numbers_after_code(line, '81')
            if len(numbers) >= 2:
                values['kz81_base'], values['kz81_tax'] = numbers[0], numbers[1]
        if '43' in line:
            numbers = _numbers_after_code(line, '43')
            if numbers:
                values['kz43_base'] = numbers[0]
        if '89' in line:
            numbers = _numbers_after_code(line, '89')
            if len(numbers) >= 2:
                values['kz89_base'], values['kz89_tax'] = numbers[0], numbers[1]
        if '84' in line:
            numbers = _numbers_after_code(line, '84')
            if len(numbers) >= 2:
                values['kz84_base'], values['kz84_tax'] = numbers[0], numbers[1]
        if '45' in line and 'Nicht steuerbare Umsätze' in line:
            numbers = _numbers_after_code(line, '45')
            if numbers:
                values['kz45_base'] = numbers[0]
        if '60' in line:
            numbers = _numbers_after_code(line, '60')
            if numbers:
                values['kz60_base'] = numbers[0]
        if '66' in line:
            numbers = _numbers_after_code(line, '66')
            if numbers:
                values['kz66_vorsteuer'] = numbers[0]
        if '61' in line:
            numbers = _numbers_after_code(line, '61')
            if numbers:
                values['kz61'] = numbers[0]
        if '62' in line and 'Einfuhrumsatzsteuer' in line:
            numbers = _numbers_after_code(line, '62')
            if numbers:
                values['kz62_vorsteuer'] = numbers[0]
        if '67' in line:
            numbers = _numbers_after_code(line, '67')
            if numbers:
                values['kz67'] = numbers[0]
        if '83' in line:
            numbers = _numbers_after_code(line, '83')
            if numbers:
                values['kz83_zahllast'] = numbers[0]
    return values


def parse_ustva_pdf(path: Path) -> UstvaAuthorityImportRow:
    filename_match = _FILENAME_RE.match(path.name)
    if not filename_match:
        raise ValueError(f'Ungueltiger UStVA-Dateiname: {path.name}')

    text = _extract_text(path)
    period_match = _TEXT_PERIOD_RE.search(text)
    year = int(period_match.group('year')) if period_match else int(filename_match.group('year'))
    quarter = int(period_match.group('quarter')) if period_match else int(filename_match.group('quarter'))
    period_label = f'{year:04d}-Q{quarter}'
    period_start, period_end = _period_window(year, quarter)

    filed_match = _TEXT_FILED_RE.search(text)
    filed_at = None
    if filed_match:
        filed_at = datetime.strptime(filed_match.group('date'), '%d.%m.%Y').date().isoformat()

    values = parse_ustva_kz_values(text)
    missing_required = [
        field
        for field in ('kz81_base', 'kz81_tax', 'kz37_summe_ust', 'kz66_vorsteuer', 'kz83_zahllast')
        if values[field] is None
    ]
    if missing_required:
        raise ValueError(f'{path.name}: erforderliche KZ fehlen: {", ".join(missing_required)}')

    owner_verified = int(period_label in rule_strings('verified_ustva_periods'))
    provenance = {
        'pdf_filename': path.name,
        'sha256': _sha256(path),
        'submitted_label': f'eingereicht am {filed_at}' if filed_at else None,
        'owner_verified': bool(owner_verified),
        'parser': 'pdftotext -layout + KZ table parser',
    }
    return UstvaAuthorityImportRow(
        period_label=period_label,
        period_year=year,
        period_kind='quarter',
        period_month=None,
        period_quarter=quarter,
        period_start=period_start,
        period_end=period_end,
        source_kind=_SOURCE_KIND,
        finality='final',
        source_label=_SOURCE_LABEL,
        source_file=path.name,
        source_sha256=provenance['sha256'],
        filed_at=filed_at,
        confidence='high',
        owner_verified=owner_verified,
        provenance_json=json.dumps(provenance, ensure_ascii=False, sort_keys=True),
        **values,
    )


def parse_ustva_month_text(path: Path) -> UstvaAuthorityImportRow:
    match = _MONTH_TEXT_RE.match(path.name)
    if not match:
        raise ValueError(f'Ungültiger UVA-Textdateiname: {path.name}')
    year, month = int(match.group('year')), int(match.group('month'))

    text = path.read_text(encoding='utf-8')
    # Kopfzeile "UStVA Mai 2026" muss zum Dateinamen passen, sonst landet eine Meldung im falschen Monat.
    # DATEV trennt mit geschütztem Leerzeichen; split() normalisiert jeden Whitespace.
    if f'UStVA {_MONATE[month - 1]} {year}' not in ' '.join(text.split()):
        raise ValueError(f'{path.name}: Kopfzeile passt nicht zu {month:02d}/{year}')

    filed_match = _TEXT_FILED_RE.search(text)
    filed_at = None
    if filed_match:
        filed_at = datetime.strptime(filed_match.group('date'), '%d.%m.%Y').date().isoformat()

    values = parse_ustva_kz_values(text)
    missing_required = [
        field
        for field in ('kz81_base', 'kz81_tax', 'kz37_summe_ust', 'kz66_vorsteuer', 'kz83_zahllast')
        if values[field] is None
    ]
    if missing_required:
        raise ValueError(f'{path.name}: erforderliche KZ fehlen: {", ".join(missing_required)}')

    period_label = f'{year:04d}-{month:02d}'
    period_end = f'{year + 1:04d}-01-01' if month == 12 else f'{year:04d}-{month + 1:02d}-01'
    provenance: dict[str, Any] = {
        'source_filename': path.name,
        'sha256': _sha256(path),
        'submitted_label': f'eingereicht am {filed_at}' if filed_at else None,
        'owner_verified': False,
        'parser': 'DATEV UO UVA-Formular (Klartext) + KZ table parser',
    }
    # Kz41 (i.g. Lieferungen) hat keine Spalte in ustva_authority; nicht still verwerfen.
    for line in text.splitlines():
        if 'Innergemeinschaftl' in line and _numbers_after_code(line, '41'):
            provenance['kz41_base_ohne_spalte'] = _numbers_after_code(line, '41')[0]
    return UstvaAuthorityImportRow(
        period_label=period_label,
        period_year=year,
        period_kind='month',
        period_month=month,
        period_quarter=(month - 1) // 3 + 1,
        period_start=f'{year:04d}-{month:02d}-01',
        period_end=period_end,
        source_kind=_SOURCE_KIND,
        finality='final',
        source_label='DATEV UStVA-Formular (eingereicht)',
        source_file=path.name,
        source_sha256=provenance['sha256'],
        filed_at=filed_at,
        confidence='high',
        owner_verified=0,
        provenance_json=json.dumps(provenance, ensure_ascii=False, sort_keys=True),
        **values,
    )


def build_import_plan(source_dir: Path) -> UstvaAuthorityImportPlan:
    warnings: list[str] = []
    rows: list[UstvaAuthorityImportRow] = []
    for path in sorted(source_dir.glob('UStVA_*.pdf')):
        try:
            rows.append(parse_ustva_pdf(path))
        except (subprocess.CalledProcessError, ValueError) as exc:
            warnings.append(f'{path.name}: {exc}')
    for path in sorted(p for p in source_dir.glob('*.txt') if _MONTH_TEXT_RE.match(p.name)):
        try:
            rows.append(parse_ustva_month_text(path))
        except ValueError as exc:
            warnings.append(f'{path.name}: {exc}')
    if not rows:
        warnings.append(f'Keine UStVA-PDFs oder Monats-UVA-Texte gefunden in {source_dir}')
    return UstvaAuthorityImportPlan(str(source_dir), rows, warnings)


def apply_import_plan(db: sqlite3.Connection, plan: UstvaAuthorityImportPlan) -> int:
    columns = [
        'id',
        'period_label',
        'period_year',
        'period_kind',
        'period_month',
        'period_quarter',
        'period_start',
        'period_end',
        'source_kind',
        'finality',
        'source_label',
        'source_file',
        'source_sha256',
        'filed_at',
        'confidence',
        'owner_verified',
        'kz81_base',
        'kz81_tax',
        'kz37_summe_ust',
        'kz66_vorsteuer',
        'kz61',
        'kz67',
        'kz83_zahllast',
        'kz43_base',
        'kz89_base',
        'kz89_tax',
        'kz84_base',
        'kz84_tax',
        'kz45_base',
        'kz60_base',
        'kz62_vorsteuer',
        'provenance_json',
    ]
    update_columns = [column for column in columns if column != 'id']
    placeholders = ', '.join('?' for _ in columns)
    assignment = ', '.join(f'{column}=excluded.{column}' for column in update_columns)
    sql = f"""
        INSERT INTO ustva_authority ({', '.join(columns)})
        VALUES ({placeholders})
        ON CONFLICT(period_label, source_kind, source_file) DO UPDATE SET
          {assignment},
          updated_at = datetime('now')
    """
    count = 0
    for row in plan.rows:
        data = asdict(row)
        data['id'] = f"ustva-authority-{row.period_label}-{row.source_kind}"
        db.execute(sql, tuple(data[column] for column in columns))
        count += 1
    db.commit()
    return count


def report_markdown(plan: UstvaAuthorityImportPlan) -> str:
    def fmt(value: float | None) -> str:
        return '-' if value is None else f'{value:.2f}'

    lines = [
        '# UStVA Authority Import',
        '',
        f'Quelle: `{plan.source_dir}`',
        f'PDFs gelesen: {len(plan.rows)}',
    ]
    if plan.warnings:
        lines.append('')
        lines.append('## Warnungen')
        lines.extend(f'- {warning}' for warning in plan.warnings)
    if plan.rows:
        lines.append('')
        lines.append('## Perioden')
        for row in plan.rows:
            lines.append(
                '- {period}: KZ81 {base}/{tax}, KZ37 {summe}, '
                'KZ66 {kz66}, KZ61 {kz61}, KZ67 {kz67}, KZ83 {kz83}, '
                'uebermittelt {filed_at}, sha256 {sha}'.format(
                    period=row.period_label,
                    base=fmt(row.kz81_base),
                    tax=fmt(row.kz81_tax),
                    summe=fmt(row.kz37_summe_ust),
                    kz66=fmt(row.kz66_vorsteuer),
                    kz61=fmt(row.kz61),
                    kz67=fmt(row.kz67),
                    kz83=fmt(row.kz83_zahllast),
                    filed_at=row.filed_at or 'unbekannt',
                    sha=row.source_sha256[:12],
                )
            )
    return '\n'.join(lines)


def report_json(plan: UstvaAuthorityImportPlan) -> str:
    return json.dumps(asdict(plan), ensure_ascii=False, indent=2, sort_keys=True)
