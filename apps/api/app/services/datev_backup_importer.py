from __future__ import annotations

import json
import re
import shutil
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Iterable, Optional

from app.parsers.datev_backup_import import (
    BwaStatement,
    DocumentExportRow,
    ParsedSource,
    SusaAccountBalance,
    as_json,
    parse_bwa_pdf,
    parse_bwa_xls_html,
    parse_document_export_csv,
    parse_susa_csv,
    sha256_file,
    source_for_pdf,
)


REVENUE_ACCOUNTS = range(4000, 5000)
COST_ACCOUNTS = range(5000, 8000)
from app.core.config import settings



@dataclass(frozen=True)
class AnnualAuthorityStatement:
    year: int
    source_kind: str
    authority_rank: int
    finality: str
    source_label: str
    source_file: str
    period_start: str
    period_end: str
    confidence: str
    income_total: Optional[float]
    business_expenses_total: Optional[float]
    preliminary_result: float
    notes: str
    provenance: dict

    @property
    def id(self) -> str:
        key = re.sub(r'[^a-z0-9]+', '-', f'{self.source_kind}-{self.year}-{self.source_label}'.lower()).strip('-')
        return f'datev-authority-{key}'


@dataclass(frozen=True)
class ReconciliationItem:
    year: int
    check_name: str
    datev_value: Optional[float]
    comparison_value: Optional[float]
    delta: Optional[float]
    tolerance: float
    status: str
    notes: str

    @property
    def id(self) -> str:
        key = re.sub(r'[^a-z0-9]+', '-', self.check_name.lower()).strip('-')
        return f'{self.year}:{key}'


@dataclass
class DatevBackupImportPlan:
    root: Path
    sources: list[ParsedSource] = field(default_factory=list)
    annual_authorities: list[AnnualAuthorityStatement] = field(default_factory=list)
    accounts: list[SusaAccountBalance] = field(default_factory=list)
    statements: list[BwaStatement] = field(default_factory=list)
    document_rows: list[DocumentExportRow] = field(default_factory=list)
    reconciliations: list[ReconciliationItem] = field(default_factory=list)
    gaps: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def imported_years(self) -> list[int]:
        years = {item.year for item in self.statements if item.statement_kind == 'annual'}
        years.update(item.year for item in self.annual_authorities)
        years.update(item.period_year for item in self.sources if item.period_year)
        return sorted(int(year) for year in years if year)


def backup_database(db_path: Path) -> Path:
    if not db_path.exists():
        raise FileNotFoundError(f'Live-DB nicht gefunden: {db_path}')
    stamp = datetime.now().strftime('%Y%m%d-%H%M%S')
    backup = db_path.with_name(f'{db_path.name}.bak-datev-{stamp}')
    shutil.copy2(db_path, backup)
    for suffix in ('-wal', '-shm'):
        sidecar = Path(str(db_path) + suffix)
        if sidecar.exists():
            shutil.copy2(sidecar, Path(str(backup) + suffix))
    return backup


def _table_exists(db: sqlite3.Connection, table: str) -> bool:
    return db.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table,),
    ).fetchone() is not None


def _money(value: Optional[float]) -> Optional[float]:
    return None if value is None else round(float(value), 2)


def _source_upsert(db: sqlite3.Connection, source: ParsedSource) -> None:
    db.execute(
        """
        INSERT INTO datev_import_source
          (id, source_path, source_name, source_kind, file_sha256, period_year,
           period_month, period_start, period_end, confidence, import_status, notes)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'imported', ?)
        ON CONFLICT(source_path) DO UPDATE SET
          source_name = excluded.source_name,
          source_kind = excluded.source_kind,
          file_sha256 = excluded.file_sha256,
          period_year = excluded.period_year,
          period_month = excluded.period_month,
          period_start = excluded.period_start,
          period_end = excluded.period_end,
          confidence = excluded.confidence,
          import_status = excluded.import_status,
          notes = excluded.notes,
          updated_at = datetime('now')
        """,
        (
            source.id,
            source.path,
            source.name,
            source.kind,
            source.sha256,
            source.period_year,
            source.period_month,
            source.period_start,
            source.period_end,
            source.confidence,
            source.notes,
        ),
    )


def _account_upsert(db: sqlite3.Connection, item: SusaAccountBalance) -> None:
    db.execute(
        """
        INSERT INTO datev_account_period_balance
          (id, source_id, account_number, account_name, period_year, period_month,
           eb_soll, eb_haben, period_soll, period_haben, ytd_soll, ytd_haben,
           saldo_soll, saldo_haben, signed_saldo, provenance_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(source_id, account_number) DO UPDATE SET
          account_name = excluded.account_name,
          eb_soll = excluded.eb_soll,
          eb_haben = excluded.eb_haben,
          period_soll = excluded.period_soll,
          period_haben = excluded.period_haben,
          ytd_soll = excluded.ytd_soll,
          ytd_haben = excluded.ytd_haben,
          saldo_soll = excluded.saldo_soll,
          saldo_haben = excluded.saldo_haben,
          signed_saldo = excluded.signed_saldo,
          provenance_json = excluded.provenance_json,
          updated_at = datetime('now')
        """,
        (
            item.id,
            item.source_id,
            item.account_number,
            item.account_name,
            item.period_year,
            item.period_month,
            item.eb_soll,
            item.eb_haben,
            item.period_soll,
            item.period_haben,
            item.ytd_soll,
            item.ytd_haben,
            item.saldo_soll,
            item.saldo_haben,
            item.signed_saldo,
            as_json(item.provenance),
        ),
    )


def _statement_upsert(db: sqlite3.Connection, item: BwaStatement) -> None:
    db.execute(
        """
        INSERT INTO datev_bwa_period_statement
          (id, source_id, statement_kind, year, month, income_total,
           business_expenses_total, preliminary_result, sum_revenue, sum_costs,
           confidence, provenance_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
          source_id = excluded.source_id,
          statement_kind = excluded.statement_kind,
          year = excluded.year,
          month = excluded.month,
          income_total = excluded.income_total,
          business_expenses_total = excluded.business_expenses_total,
          preliminary_result = excluded.preliminary_result,
          sum_revenue = excluded.sum_revenue,
          sum_costs = excluded.sum_costs,
          confidence = excluded.confidence,
          provenance_json = excluded.provenance_json,
          updated_at = datetime('now')
        """,
        (
            item.id,
            item.source_id,
            item.statement_kind,
            item.year,
            item.month,
            item.income_total,
            item.business_expenses_total,
            item.preliminary_result,
            item.sum_revenue,
            item.sum_costs,
            item.confidence,
            as_json(item.provenance),
        ),
    )


def _annual_authority_upsert(db: sqlite3.Connection, item: AnnualAuthorityStatement) -> None:
    if not _table_exists(db, 'datev_annual_authority_statement'):
        return
    db.execute(
        """
        INSERT INTO datev_annual_authority_statement
          (id, year, source_kind, authority_rank, finality, source_label, source_file,
           period_start, period_end, confidence, income_total, business_expenses_total,
           preliminary_result, notes, provenance_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
          year = excluded.year,
          source_kind = excluded.source_kind,
          authority_rank = excluded.authority_rank,
          finality = excluded.finality,
          source_label = excluded.source_label,
          source_file = excluded.source_file,
          period_start = excluded.period_start,
          period_end = excluded.period_end,
          confidence = excluded.confidence,
          income_total = excluded.income_total,
          business_expenses_total = excluded.business_expenses_total,
          preliminary_result = excluded.preliminary_result,
          notes = excluded.notes,
          provenance_json = excluded.provenance_json,
          updated_at = datetime('now')
        """,
        (
            item.id,
            item.year,
            item.source_kind,
            item.authority_rank,
            item.finality,
            item.source_label,
            item.source_file,
            item.period_start,
            item.period_end,
            item.confidence,
            item.income_total,
            item.business_expenses_total,
            item.preliminary_result,
            item.notes,
            as_json(item.provenance),
        ),
    )


def _document_row_upsert(db: sqlite3.Connection, row: DocumentExportRow) -> None:
    db.execute(
        """
        INSERT INTO datev_document_export_row
          (id, source_id, row_no, beleg_id, belegart, partner_name, invoice_number,
           invoice_date, amount, currency, account_number, account_name, tax_percent,
           document_type, booking_text, paid_status, due_date, storage_location, raw_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(source_id, row_no) DO UPDATE SET
          beleg_id = excluded.beleg_id,
          belegart = excluded.belegart,
          partner_name = excluded.partner_name,
          invoice_number = excluded.invoice_number,
          invoice_date = excluded.invoice_date,
          amount = excluded.amount,
          currency = excluded.currency,
          account_number = excluded.account_number,
          account_name = excluded.account_name,
          tax_percent = excluded.tax_percent,
          document_type = excluded.document_type,
          booking_text = excluded.booking_text,
          paid_status = excluded.paid_status,
          due_date = excluded.due_date,
          storage_location = excluded.storage_location,
          raw_json = excluded.raw_json,
          updated_at = datetime('now')
        """,
        (
            row.id,
            row.source_id,
            row.row_no,
            row.beleg_id,
            row.belegart,
            row.partner_name,
            row.invoice_number,
            row.invoice_date,
            row.amount,
            row.currency,
            row.account_number,
            row.account_name,
            row.tax_percent,
            row.document_type,
            row.booking_text,
            row.paid_status,
            row.due_date,
            row.storage_location,
            as_json(row.raw),
        ),
    )


def _finance_source_type(source: ParsedSource) -> str:
    if source.kind.endswith('_csv'):
        return 'drive_csv'
    if source.kind == 'bwa_xls_html':
        return 'drive_xls'
    return 'drive_pdf'


def _finance_domain(source: ParsedSource) -> str:
    if source.kind == 'susa_csv':
        return 'ledger_accounts'
    if source.kind.startswith('bwa'):
        return 'annual_statement'
    if source.kind == 'belegexport_csv':
        return 'receipts'
    if source.kind == 'ustva_pdf':
        return 'vat'
    if source.kind == 'opos_pdf':
        return 'open_items'
    return 'ledger_accounts'


def _finance_source_upsert(db: sqlite3.Connection, source: ParsedSource) -> None:
    if not _table_exists(db, 'finance_data_source'):
        return
    db.execute(
        """
        INSERT INTO finance_data_source
          (id, source_type, source_label, source_file, drive_file_id,
           period_start, period_end, data_domain, confidence, import_status, notes)
        VALUES (?, ?, ?, ?, '', ?, ?, ?, ?, 'imported', ?)
        ON CONFLICT(id) DO UPDATE SET
          source_type = excluded.source_type,
          source_label = excluded.source_label,
          source_file = excluded.source_file,
          period_start = excluded.period_start,
          period_end = excluded.period_end,
          data_domain = excluded.data_domain,
          confidence = excluded.confidence,
          import_status = excluded.import_status,
          notes = excluded.notes,
          updated_at = datetime('now')
        """,
        (
            f'src-{source.id}',
            _finance_source_type(source),
            f'DATEV Backup: {source.name}',
            source.path,
            source.period_start,
            source.period_end,
            _finance_domain(source),
            source.confidence,
            source.notes,
        ),
    )


def _finance_authority_source_upsert(db: sqlite3.Connection, authority: AnnualAuthorityStatement) -> None:
    if not _table_exists(db, 'finance_data_source'):
        return
    db.execute(
        """
        INSERT INTO finance_data_source
          (id, source_type, source_label, source_file, drive_file_id,
           period_start, period_end, data_domain, confidence, import_status, notes)
        VALUES (?, 'drive_pdf', ?, ?, '', ?, ?, 'annual_statement', ?, 'imported', ?)
        ON CONFLICT(id) DO UPDATE SET
          source_type = excluded.source_type,
          source_label = excluded.source_label,
          source_file = excluded.source_file,
          period_start = excluded.period_start,
          period_end = excluded.period_end,
          data_domain = excluded.data_domain,
          confidence = excluded.confidence,
          import_status = excluded.import_status,
          notes = excluded.notes,
          updated_at = datetime('now')
        """,
        (
            f'src-{authority.id}',
            authority.source_label,
            authority.source_file,
            authority.period_start,
            authority.period_end,
            authority.confidence,
            authority.notes,
        ),
    )


def _reconciliation_upsert(db: sqlite3.Connection, run_id: str, item: ReconciliationItem) -> None:
    db.execute(
        """
        INSERT INTO datev_reconciliation_log
          (id, run_id, year, check_name, datev_value, comparison_value, delta, tolerance, status, notes)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(run_id, year, check_name) DO UPDATE SET
          datev_value = excluded.datev_value,
          comparison_value = excluded.comparison_value,
          delta = excluded.delta,
          tolerance = excluded.tolerance,
          status = excluded.status,
          notes = excluded.notes
        """,
        (
            f'{run_id}:{item.id}',
            run_id,
            item.year,
            item.check_name,
            item.datev_value,
            item.comparison_value,
            item.delta,
            item.tolerance,
            item.status,
            item.notes,
        ),
    )


def _latest_annual_by_year(statements: Iterable[BwaStatement]) -> dict[int, BwaStatement]:
    result: dict[int, BwaStatement] = {}

    def score(item: BwaStatement) -> tuple[int, int, int]:
        complete = int(
            item.income_total is not None
            and item.business_expenses_total is not None
            and item.preliminary_result is not None
        )
        confidence = {'high': 3, 'medium': 2, 'low': 1}.get(item.confidence, 0)
        source_rank = 2 if item.provenance.get('source_file', '').endswith('.xls') else 1
        return complete, confidence, source_rank

    raw_years = settings.datev_annual_years.strip()
    try:
        years = {int(year.strip()) for year in raw_years.split(',')} if raw_years else set()
        if any(year < 1000 or year > 9999 for year in years):
            raise ValueError
    except ValueError as exc:
        raise ValueError('DATEV_ANNUAL_YEARS muss eine kommagetrennte Liste vierstelliger Jahre sein; leer bedeutet alle Jahre.') from exc
    for item in statements:
        if item.statement_kind != 'annual' or (years and item.year not in years):
            continue
        if item.income_total is None and item.business_expenses_total is None:
            continue
        current = result.get(item.year)
        if current is None or score(item) > score(current):
            result[item.year] = item
    return result


def _authority_by_year(authorities: Iterable[AnnualAuthorityStatement]) -> dict[int, AnnualAuthorityStatement]:
    result: dict[int, AnnualAuthorityStatement] = {}

    def score(item: AnnualAuthorityStatement) -> tuple[int, int]:
        return item.authority_rank, {'high': 0, 'medium': 1, 'low': 2}.get(item.confidence, 3)

    for item in authorities:
        current = result.get(item.year)
        if current is None or score(item) < score(current):
            result[item.year] = item
    return result


def _susa_rollup(accounts: Iterable[SusaAccountBalance]) -> dict[int, dict[str, float]]:
    result: dict[int, dict[str, float]] = {}
    for item in accounts:
        if item.period_month != 12:
            continue
        try:
            account = int(item.account_number)
        except ValueError:
            continue
        bucket = result.setdefault(item.period_year, {'sum_revenue': 0.0, 'sum_costs': 0.0})
        if account in REVENUE_ACCOUNTS:
            bucket['sum_revenue'] = round(bucket['sum_revenue'] + item.ytd_revenue_value, 2)
        elif account in COST_ACCOUNTS:
            bucket['sum_costs'] = round(bucket['sum_costs'] + item.ytd_cost_value, 2)
    return result


def _compare_values(
    year: int,
    check_name: str,
    datev_value: Optional[float],
    comparison_value: Optional[float],
    tolerance: float,
    notes: str,
) -> ReconciliationItem:
    if datev_value is None:
        return ReconciliationItem(year, check_name, None, comparison_value, None, tolerance, 'blocked', 'DATEV-BWA-Wert fehlt in der Quelle.')
    if comparison_value is None:
        return ReconciliationItem(year, check_name, datev_value, None, None, tolerance, 'needs_review', notes)
    delta = round(float(datev_value) - float(comparison_value), 2)
    status = 'pass' if abs(delta) <= tolerance else 'delta'
    return ReconciliationItem(year, check_name, datev_value, comparison_value, delta, tolerance, status, notes)


def build_reconciliation(plan: DatevBackupImportPlan, db: Optional[sqlite3.Connection] = None) -> None:
    annual = _latest_annual_by_year(plan.statements)
    authorities = _authority_by_year(plan.annual_authorities)
    susa = _susa_rollup(plan.accounts)
    items: list[ReconciliationItem] = []
    for year, statement in sorted(annual.items()):
        authority = authorities.get(year)
        if authority:
            notes = f"DATEV BWA vs. unabhaengige {authority.source_label}; Delta ueberschreibt keine Autoritaetswerte."
            comparisons = [
                ('bwa_vs_authority_income_total', statement.income_total, authority.income_total, 1.0),
                ('bwa_vs_authority_business_expenses_total', statement.business_expenses_total, authority.business_expenses_total, 1.0),
                ('bwa_vs_authority_preliminary_result', statement.preliminary_result, authority.preliminary_result, 1.0),
            ]
            for name, datev_value, comparison_value, tolerance in comparisons:
                items.append(_compare_values(year, name, datev_value, comparison_value, tolerance, notes))
        else:
            notes = 'Keine unabhaengige StB-Gewinnermittlung vorhanden; DATEV-BWA bleibt vorlaeufige Controlling-Quelle.'
            for name, datev_value in [
                ('bwa_provisional_income_total', statement.income_total),
                ('bwa_provisional_business_expenses_total', statement.business_expenses_total),
                ('bwa_provisional_preliminary_result', statement.preliminary_result),
            ]:
                items.append(ReconciliationItem(year, name, datev_value, None, None, 1.0, 'needs_review', notes))

        susa_year = susa.get(year)
        if susa_year:
            for name, datev_value, comparison_value in [
                ('susa_sum_revenue_vs_bwa_sum_revenue', susa_year['sum_revenue'], statement.sum_revenue),
                ('susa_sum_costs_vs_bwa_sum_costs', susa_year['sum_costs'], statement.sum_costs),
            ]:
                delta = None if comparison_value is None else round(float(datev_value) - float(comparison_value), 2)
                status = 'pass' if delta is not None and abs(delta) <= 100.0 else 'needs_review'
                items.append(ReconciliationItem(
                    year,
                    name,
                    datev_value,
                    comparison_value,
                    delta,
                    100.0,
                    status,
                    'SuSa-Rollup nutzt Kontenklassen; BWA enthaelt zusaetzliche DATEV-Umbuchungs-/Korrekturlogik.',
                ))
    plan.reconciliations = items


def build_import_plan(root: Path, db: Optional[sqlite3.Connection] = None) -> DatevBackupImportPlan:
    plan = DatevBackupImportPlan(root=root)
    plan.annual_authorities.extend(_verified_stb_authorities())
    if not root.exists():
        plan.gaps.append(f'DATEV_Backup-Ordner fehlt: {root}')
        return plan

    for path in sorted((root / 'Summen-Salden').glob('SuSa_*.csv')):
        parsed = parse_susa_csv(path)
        plan.sources.append(parsed.source)
        plan.accounts.extend(parsed.accounts)

    for path in sorted((root / 'BWA').glob('*.xls')):
        try:
            parsed = parse_bwa_xls_html(path)
        except Exception as exc:
            plan.warnings.append(f'BWA-XLS nicht geparst {path.name}: {exc}')
            continue
        plan.sources.append(parsed.source)
        plan.statements.extend(parsed.statements)

    for path in sorted((root / 'BWA').glob('*.pdf')):
        if any(existing.name == path.name.replace('.pdf', '.xls') for existing in (root / 'BWA').glob('*.xls')):
            continue
        if 'Erfolgsrechnung' not in path.name:
            plan.sources.append(source_for_pdf(path, 'bwa_pdf'))
            continue
        try:
            parsed = parse_bwa_pdf(path)
        except Exception as exc:
            plan.warnings.append(f'BWA-PDF nicht geparst {path.name}: {exc}')
            continue
        plan.sources.append(parsed.source)
        plan.statements.extend(parsed.statements)

    for path in sorted((root / 'Belegexporte').glob('DATEV-Belegexport_*.csv')):
        parsed = parse_document_export_csv(path)
        plan.sources.append(parsed.source)
        plan.document_rows.extend(parsed.rows)

    for folder, kind in [('UStVA', 'ustva_pdf'), ('Offene-Posten', 'opos_pdf'), ('Sachkonten', 'sachkonto_pdf')]:
        for path in sorted((root / folder).glob('*.pdf')):
            plan.sources.append(source_for_pdf(path, kind))

    _add_expected_gaps(plan)
    build_reconciliation(plan, db)
    return plan


def _verified_stb_authorities() -> list[AnnualAuthorityStatement]:
    # Verifizierte Werte kommen ausschließlich aus einer lokalen Betreiberdatei.
    if settings.datev_authority_file is None:
        return []
    try:
        specs = json.loads(settings.datev_authority_file.read_text(encoding='utf-8'))
    except OSError as exc:
        raise ValueError('DATEV_AUTHORITY_FILE ist nicht lesbar. Bitte den konfigurierten Dateipfad prüfen.') from exc
    if not isinstance(specs, list):
        raise ValueError('DATEV_AUTHORITY_FILE muss eine JSON-Liste enthalten')
    authorities: list[AnnualAuthorityStatement] = []
    for spec in specs:
        path = Path(spec['file'])
        provenance = {
            'source_file': path.name,
            'source_path': str(path),
            'verification': 'owner_verified_from_tax_advisor_statement',
        }
        if path.exists():
            provenance['sha256'] = sha256_file(path)
        else:
            provenance['warning'] = 'source_file_not_found_at_import_time'
        year = int(spec['year'])
        authorities.append(AnnualAuthorityStatement(
            year=year,
            source_kind='stb_euer',
            authority_rank=10,
            finality='final',
            source_label=str(spec['label']),
            source_file=str(path),
            period_start=f'{year}-01-01',
            period_end=f'{year}-12-31',
            confidence='high',
            income_total=float(spec['income']),
            business_expenses_total=float(spec['expenses']),
            preliminary_result=float(spec['result']),
            notes=str(spec['notes']),
            provenance=provenance,
        ))
    return authorities


def _add_expected_gaps(plan: DatevBackupImportPlan) -> None:
    plan.gaps.append('Fehlende Monate werden nicht interpoliert. Bankbewegungen benötigen einen separaten Import.')
    plan.gaps.append('PDF-Quellen für UStVA/OPOS/Sachkonten werden registriert; Detailwerte außer BWA-PDF werden nicht geraten.')



def apply_import_plan(db: sqlite3.Connection, plan: DatevBackupImportPlan, run_id: Optional[str] = None) -> str:
    run_id = run_id or datetime.now().strftime('datev-%Y%m%d-%H%M%S')
    db.row_factory = sqlite3.Row
    with db:
        for source in plan.sources:
            _source_upsert(db, source)
            _finance_source_upsert(db, source)
        for authority in plan.annual_authorities:
            _annual_authority_upsert(db, authority)
            _finance_authority_source_upsert(db, authority)
        bwa_source_ids = [source.id for source in plan.sources if source.kind.startswith('bwa')]
        for source_id in bwa_source_ids:
            db.execute('DELETE FROM datev_bwa_period_statement WHERE source_id = ?', (source_id,))
        for account in plan.accounts:
            _account_upsert(db, account)
        for statement in plan.statements:
            if statement.year > 0:
                _statement_upsert(db, statement)
        for row in plan.document_rows:
            _document_row_upsert(db, row)
        for rec in plan.reconciliations:
            _reconciliation_upsert(db, run_id, rec)
    return run_id


def report_json(plan: DatevBackupImportPlan) -> dict:
    return {
        'root': str(plan.root),
        'sources': len(plan.sources),
        'annual_authorities': [
            {
                'year': item.year,
                'source_kind': item.source_kind,
                'source_label': item.source_label,
                'source_file': item.source_file,
                'income_total': item.income_total,
                'business_expenses_total': item.business_expenses_total,
                'preliminary_result': item.preliminary_result,
                'finality': item.finality,
                'confidence': item.confidence,
            }
            for item in sorted(plan.annual_authorities, key=lambda value: (value.year, value.authority_rank))
        ],
        'accounts': len(plan.accounts),
        'bwa_statements': len(plan.statements),
        'document_rows': len(plan.document_rows),
        'years': plan.imported_years,
        'reconciliation': [
            {
                'year': item.year,
                'check': item.check_name,
                'datev': item.datev_value,
                'comparison': item.comparison_value,
                'delta': item.delta,
                'tolerance': item.tolerance,
                'status': item.status,
                'notes': item.notes,
            }
            for item in plan.reconciliations
        ],
        'gaps': plan.gaps,
        'warnings': plan.warnings,
    }


def report_markdown(plan: DatevBackupImportPlan) -> str:
    data = report_json(plan)
    lines = [
        '# DATEV Backup Import Report',
        '',
        f"- Quellen: {data['sources']}",
        f"- Jahres-Autoritaeten: {len(data['annual_authorities'])}",
        f"- SuSa-Kontosalden: {data['accounts']}",
        f"- BWA-Statements: {data['bwa_statements']}",
        f"- Belegexport-Zeilen: {data['document_rows']}",
        f"- Jahre: {', '.join(map(str, data['years'])) or '-'}",
        '',
        '## Reconciliation',
        '',
        '| Jahr | Check | DATEV | Vergleich | Delta | Status |',
        '|---|---|---:|---:|---:|---|',
    ]
    for item in plan.reconciliations:
        lines.append(
            f"| {item.year} | {item.check_name} | {_fmt(item.datev_value)} | "
            f"{_fmt(item.comparison_value)} | {_fmt(item.delta)} | {item.status} |"
        )
    lines.extend(['', '## Lücken', ''])
    lines.extend(f'- {gap}' for gap in plan.gaps)
    if plan.warnings:
        lines.extend(['', '## Warnungen', ''])
        lines.extend(f'- {warning}' for warning in plan.warnings)
    return '\n'.join(lines) + '\n'


def _fmt(value: Optional[float]) -> str:
    return '-' if value is None else f'{value:,.2f}'.replace(',', 'X').replace('.', ',').replace('X', '.')


def report_pretty_json(plan: DatevBackupImportPlan) -> str:
    return json.dumps(report_json(plan), ensure_ascii=False, indent=2)
