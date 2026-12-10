from __future__ import annotations

from app.core.operator_rules import generic_private_marker, rule_list, rule_strings, rule_value
from app.repositories.company_profile_repo import fetch_company_profile

from dataclasses import dataclass
from typing import Optional

from datetime import date

import aiosqlite

from app.repositories.invoice_repo import fetch_woocommerce_revenue_summary
from app.repositories.tax_report_repo import income_realisierungs_filter, _has_order_snapshot


@dataclass
class FinanceCockpitMonthSummary:
    month: int
    bank_inflow: float
    bank_outflow: float
    private_outflow: float
    revenue_brutto: float
    revenue_netto: float
    business_expenses_netto: Optional[float]
    preliminary_result: Optional[float]


@dataclass
class FinanceAnnualStatement:
    year: int
    statement_type: str
    source_label: str
    source_file: str
    confidence: str
    income_total: float
    business_expenses_total: float
    preliminary_result: float
    notes: str


@dataclass
class FinanceAccountStatus:
    id: str
    label: str
    role: str
    account_number: str
    iban: str
    currency: str
    balance: Optional[float]
    balance_as_of: Optional[str]
    source_file: str
    status: str
    confidence: str
    note: str


@dataclass
class FinanceEffectiveStatementTotals:
    revenue_netto: Optional[float]
    business_expenses_netto: Optional[float]
    preliminary_result: Optional[float]
    status: str
    source_label: str
    source_file: str
    confidence: str
    note: str


@dataclass
class FinanceDataSource:
    id: str
    source_type: str
    source_label: str
    source_file: str
    drive_file_id: str
    period_start: Optional[str]
    period_end: Optional[str]
    data_domain: str
    confidence: str
    import_status: str
    notes: str


@dataclass
class FinanceExpenseCoverageMonth:
    month: int
    classified_expense_count: int
    classified_expenses_netto: float
    bank_outflow_count: int
    bank_outflow_total: float
    unmatched_outflow_count: int
    unmatched_outflow_total: float
    coverage_status: str
    note: str


@dataclass
class FinanceCockpitSummary:
    year: int
    current_balance_available: bool
    current_balance: Optional[float]
    current_balance_as_of: Optional[str]
    current_balance_source: Optional[str]
    current_balance_basis: Optional[str]
    account_balances: list[FinanceAccountStatus]
    total_bank_inflow: float
    total_bank_outflow: float
    bank_booking_count: int
    bank_covered_months: list[int]
    bank_missing_months: list[int]
    bank_period_start: Optional[str]
    bank_period_end: Optional[str]
    total_revenue_brutto: float
    total_revenue_netto: float
    total_business_expenses_netto: Optional[float]
    preliminary_result: Optional[float]
    effective_statement_totals: FinanceEffectiveStatementTotals
    annual_statement: Optional[FinanceAnnualStatement]
    data_sources: list[FinanceDataSource]
    expense_coverage: list[FinanceExpenseCoverageMonth]
    months: list[FinanceCockpitMonthSummary]
    data_notes: list[str]


def _money(value: float) -> float:
    return round(float(value or 0.0), 2)


async def _table_exists(db: aiosqlite.Connection, table: str) -> bool:
    row = await (await db.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table,),
    )).fetchone()
    return row is not None


async def _table_columns(db: aiosqlite.Connection, table: str) -> set[str]:
    rows = await (await db.execute(f"PRAGMA table_info({table})")).fetchall()
    return {str(row['name']) for row in rows}


async def fetch_bank_months(db: aiosqlite.Connection, year: int) -> tuple[dict[int, dict[str, float]], int, Optional[str], Optional[str]]:
    """Kontobewegungen eines Jahres je Monat und Richtung.

    Öffentlich (früher `_fetch_bank_months`), seit die Belegprüfung dieselbe
    Aggregation braucht: die Monatsbilanz dort MUSS aus dieser einen Quelle
    kommen, sonst entstünde eine zweite Wahrheit für Einnahmen und Ausgaben
    desselben Kontos.

    `anzahl` je Monat ist die ECHTE Belegung des Monats - im SQL fällt sie
    ohnehin an und wurde bisher nur verworfen. Sie ist nötig, weil ein Monat
    mit Buchungen und Summe 0 sonst nicht von einem Monat ohne jede Buchung zu
    unterscheiden wäre; genau diese Unterscheidung trägt in der Belegprüfung
    den Vermerk "ohne Kontodaten".
    """
    bank_months = {month: {'inflow': 0.0, 'outflow': 0.0, 'anzahl': 0} for month in range(1, 13)}
    if not await _table_exists(db, 'bank_transaction'):
        return bank_months, 0, None, None

    rows = await (await db.execute(
        """
        SELECT
            month,
            direction,
            COUNT(*) AS count,
            ROUND(SUM(amount), 2) AS amount
        FROM bank_transaction
        WHERE year = ?
          AND amount IS NOT NULL
          AND direction IN ('inflow', 'outflow')
        GROUP BY month, direction
        """,
        (year,),
    )).fetchall()
    for row in rows:
        month = int(row['month'])
        if month not in bank_months:
            continue
        key = 'inflow' if row['direction'] == 'inflow' else 'outflow'
        bank_months[month][key] = _money(row['amount'])
        bank_months[month]['anzahl'] += int(row['count'] or 0)

    meta = await (await db.execute(
        """
        SELECT COUNT(*) AS count, MIN(date) AS period_start, MAX(date) AS period_end
        FROM bank_transaction
        WHERE year = ?
          AND amount IS NOT NULL
          AND direction IN ('inflow', 'outflow')
        """,
        (year,),
    )).fetchone()
    return bank_months, int(meta['count'] or 0), meta['period_start'], meta['period_end']


async def fetch_bank_ohne_richtung(db: aiosqlite.Connection, year: int) -> dict[int, dict[str, float]]:
    """Die Zeilen, die `fetch_bank_months` bewusst herausfiltert: ohne `direction`.

    Sie zählen in keine Ein- oder Aus-Summe, weil ihre Richtung schlicht nicht
    bekannt ist (`direction` kam erst mit Migration 041 dazu und ist NULLABLE).
    Sie stillschweigend wegzulassen wäre aber die stille Fehlmenge, vor der die
    Projektregeln warnen: die betroffenen Monate sähen vollständig aus, obwohl
    Beträge fehlen. Diese Funktion macht die Lücke bezifferbar, damit sie
    AUSGEWIESEN statt verschwiegen wird (Fachregel D4).

    Bewusst getrennt von `fetch_bank_months` gehalten: dort geht es um die
    Summen, hier um das, was NICHT darin steckt. Der Filter wohnt trotzdem an
    einer Stelle - beide Funktionen leben nebeneinander in dieser Datei.
    """
    leer: dict[int, dict[str, float]] = {}
    if not await _table_exists(db, 'bank_transaction'):
        return leer

    rows = await (await db.execute(
        """
        SELECT month, COUNT(*) AS count, ROUND(SUM(amount), 2) AS amount
        FROM bank_transaction
        WHERE year = ?
          AND amount IS NOT NULL
          AND direction IS NULL
        GROUP BY month
        """,
        (year,),
    )).fetchall()
    for row in rows:
        leer[int(row['month'])] = {
            'anzahl': int(row['count'] or 0),
            'summe': _money(row['amount']),
        }
    return leer


async def _fetch_business_expense_months(db: aiosqlite.Connection, year: int) -> dict[int, float]:
    months = {month: 0.0 for month in range(1, 13)}
    if await _table_exists(db, 'belegtransaktion'):
        beleg_columns = await _table_columns(db, 'belegtransaktion')
        vendor_columns = await _table_columns(db, 'vendor') if await _table_exists(db, 'vendor') else set()
        can_join_vendor = 'vendor_id' in beleg_columns and 'id' in vendor_columns
        has_biz_share = can_join_vendor and 'biz_share' in vendor_columns
        has_category = can_join_vendor and 'category_id' in vendor_columns and await _table_exists(db, 'category')
        joins = []
        if can_join_vendor:
            joins.append('LEFT JOIN vendor v ON v.id = b.vendor_id')
        if has_category:
            joins.append('LEFT JOIN category c ON c.id = v.category_id')
        share_expr = 'COALESCE(v.biz_share, 1)' if has_biz_share else '1'
        category_filter = "AND COALESCE(c.cost_type, 'BETRIEBSAUSG') = 'BETRIEBSAUSG'" if has_category else ''
        amount_expr = f"""
            COALESCE(
                b.netto,
                CASE
                  WHEN b.brutto IS NOT NULL AND b.ust_amount IS NOT NULL
                  THEN b.brutto - b.ust_amount
                  ELSE 0
                END
            ) * {share_expr}
        """
        rows = await (await db.execute(
            f"""
            SELECT
                b.month,
                ROUND(SUM({amount_expr}), 2) AS amount,
                COUNT(*) AS count
            FROM belegtransaktion b
            {' '.join(joins)}
            WHERE b.year = ?
              AND b.type = 'expense'
              AND COALESCE(b.is_cancelled, 0) = 0
              {category_filter}
            GROUP BY b.month
            """,
            (year,),
        )).fetchall()
        has_beleg_expenses = False
        for row in rows:
            month = int(row['month'])
            if month in months and int(row['count'] or 0) > 0:
                months[month] = _money(row['amount'])
                has_beleg_expenses = True
        if has_beleg_expenses:
            return months

    if not await _table_exists(db, 'expense'):
        return months
    expense_columns = await _table_columns(db, 'expense')
    vendor_columns = await _table_columns(db, 'vendor') if await _table_exists(db, 'vendor') else set()
    can_join_vendor = 'vendor_id' in expense_columns and 'id' in vendor_columns
    has_biz_share = can_join_vendor and 'biz_share' in vendor_columns
    has_category = can_join_vendor and 'category_id' in vendor_columns and await _table_exists(db, 'category')
    joins = []
    if can_join_vendor:
        joins.append('LEFT JOIN vendor v ON v.id = e.vendor_id')
    if has_category:
        joins.append('LEFT JOIN category c ON c.id = v.category_id')
    share_expr = 'COALESCE(v.biz_share, 1)' if has_biz_share else '1'
    category_filter = "AND COALESCE(c.cost_type, 'BETRIEBSAUSG') = 'BETRIEBSAUSG'" if has_category else ''
    rows = await (await db.execute(
        f"""
        SELECT
            e.month,
            ROUND(SUM(e.amount_netto * {share_expr}), 2) AS amount
        FROM expense e
        {' '.join(joins)}
        WHERE e.year = ?
          {category_filter}
        GROUP BY e.month
        """,
        (year,),
    )).fetchall()
    for row in rows:
        month = int(row['month'])
        if month in months:
            months[month] = _money(row['amount'])
    return months


async def _fetch_business_expense_counts(db: aiosqlite.Connection, year: int) -> dict[int, int]:
    counts = {month: 0 for month in range(1, 13)}
    if await _table_exists(db, 'belegtransaktion'):
        beleg_columns = await _table_columns(db, 'belegtransaktion')
        vendor_columns = await _table_columns(db, 'vendor') if await _table_exists(db, 'vendor') else set()
        can_join_vendor = 'vendor_id' in beleg_columns and 'id' in vendor_columns
        has_category = can_join_vendor and 'category_id' in vendor_columns and await _table_exists(db, 'category')
        joins = []
        if can_join_vendor:
            joins.append('LEFT JOIN vendor v ON v.id = b.vendor_id')
        if has_category:
            joins.append('LEFT JOIN category c ON c.id = v.category_id')
        category_filter = "AND COALESCE(c.cost_type, 'BETRIEBSAUSG') = 'BETRIEBSAUSG'" if has_category else ''
        rows = await (await db.execute(
            f"""
            SELECT b.month, COUNT(*) AS count
            FROM belegtransaktion b
            {' '.join(joins)}
            WHERE b.year = ?
              AND b.type = 'expense'
              AND COALESCE(b.is_cancelled, 0) = 0
              {category_filter}
            GROUP BY b.month
            """,
            (year,),
        )).fetchall()
        has_beleg_expenses = False
        for row in rows:
            month = int(row['month'])
            if month in counts:
                counts[month] = int(row['count'] or 0)
                has_beleg_expenses = has_beleg_expenses or counts[month] > 0
        if has_beleg_expenses:
            return counts

    if not await _table_exists(db, 'expense'):
        return counts
    expense_columns = await _table_columns(db, 'expense')
    vendor_columns = await _table_columns(db, 'vendor') if await _table_exists(db, 'vendor') else set()
    can_join_vendor = 'vendor_id' in expense_columns and 'id' in vendor_columns
    has_biz_share = can_join_vendor and 'biz_share' in vendor_columns
    has_category = can_join_vendor and 'category_id' in vendor_columns and await _table_exists(db, 'category')
    joins = []
    if can_join_vendor:
        joins.append('LEFT JOIN vendor v ON v.id = e.vendor_id')
    if has_category:
        joins.append('LEFT JOIN category c ON c.id = v.category_id')
    share_filter = 'AND COALESCE(v.biz_share, 0) > 0' if has_biz_share else ''
    category_filter = "AND COALESCE(c.cost_type, 'BETRIEBSAUSG') = 'BETRIEBSAUSG'" if has_category else ''
    rows = await (await db.execute(
        f"""
        SELECT e.month, COUNT(*) AS count
        FROM expense e
        {' '.join(joins)}
        WHERE e.year = ?
          {category_filter}
          {share_filter}
        GROUP BY e.month
        """,
        (year,),
    )).fetchall()
    for row in rows:
        month = int(row['month'])
        if month in counts:
            counts[month] = int(row['count'] or 0)
    return counts


async def _fetch_expense_coverage_months(
    db: aiosqlite.Connection,
    year: int,
    business_expense_months: dict[int, float],
) -> list[FinanceExpenseCoverageMonth]:
    classified_counts = {month: 0 for month in range(1, 13)}
    bank_outflows = {
        month: {
            'count': 0,
            'amount': 0.0,
            'unmatched_count': 0,
            'unmatched_amount': 0.0,
        }
        for month in range(1, 13)
    }

    classified_counts = await _fetch_business_expense_counts(db, year)

    if await _table_exists(db, 'bank_transaction'):
        rows = await (await db.execute(
            """
            SELECT
                month,
                COUNT(*) AS count,
                ROUND(SUM(amount), 2) AS amount,
                SUM(CASE WHEN status = 'unmatched' AND expense_id IS NULL THEN 1 ELSE 0 END) AS unmatched_count,
                ROUND(SUM(CASE WHEN status = 'unmatched' AND expense_id IS NULL THEN amount ELSE 0 END), 2) AS unmatched_amount
            FROM bank_transaction
            WHERE year = ?
              AND direction = 'outflow'
              AND amount IS NOT NULL
            GROUP BY month
            """,
            (year,),
        )).fetchall()
        for row in rows:
            month = int(row['month'])
            if month not in bank_outflows:
                continue
            bank_outflows[month] = {
                'count': int(row['count'] or 0),
                'amount': _money(row['amount']),
                'unmatched_count': int(row['unmatched_count'] or 0),
                'unmatched_amount': _money(row['unmatched_amount']),
            }

    coverage: list[FinanceExpenseCoverageMonth] = []
    for month in range(1, 13):
        bank = bank_outflows[month]
        classified_count = classified_counts[month]
        classified_amount = _money(business_expense_months[month])

        if bank['count'] == 0 and classified_count == 0:
            status = 'no_bank_data'
            note = 'Keine Bank-Outflows und keine klassifizierten Betriebsausgaben.'
        elif bank['unmatched_count'] > 0 and classified_count == 0:
            status = 'missing_classification'
            note = 'Bank-Outflows vorhanden, aber keine klassifizierten Betriebsausgaben.'
        elif bank['unmatched_count'] > 0:
            status = 'partial_classification'
            note = 'Ein Teil der Bank-Outflows ist noch nicht klassifiziert.'
        else:
            status = 'covered'
            note = 'Bank-Outflows sind klassifiziert oder abgeglichen.'

        coverage.append(FinanceExpenseCoverageMonth(
            month=month,
            classified_expense_count=classified_count,
            classified_expenses_netto=classified_amount,
            bank_outflow_count=bank['count'],
            bank_outflow_total=_money(bank['amount']),
            unmatched_outflow_count=bank['unmatched_count'],
            unmatched_outflow_total=_money(bank['unmatched_amount']),
            coverage_status=status,
            note=note,
        ))
    return coverage


def ist_privater_abfluss(counterparty: str | None, purpose: str | None, owners=()) -> bool:
    """Bestehende Privatmarker um feldbezogene Betreiberregeln ergänzen."""
    text = f"{counterparty or ''} {purpose or ''}".lower()
    if rule_value('privatabfluss_heuristik', True) is not False and generic_private_marker(text):
        return True
    regeln = rule_list('privatabfluss_regeln')
    # Feldbezogene Regeln ersetzen die allgemeinen Marker; ohne sie gilt die bisherige Prüfung.
    if not regeln:
        if any(marker.lower() in text for marker in rule_strings('private_bank_markers')):
            return True
        return 'gehalt' in text and any(
            owner.lower() in text for owner in (*rule_strings('owner_names'), *owners) if owner)

    ascii_klein = str.maketrans('ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz')
    def normalisieren(value):
        return (value or '').split('\x00', 1)[0].translate(ascii_klein)

    fields = {'gegenpartei': normalisieren(counterparty), 'zweck': normalisieren(purpose)}
    for rule in regeln:
        if not isinstance(rule, dict) or not any(field in rule for field in fields):
            continue
        matches = []
        for field, value in fields.items():
            if field not in rule:
                continue
            patterns = rule[field]
            matches.append(isinstance(patterns, list) and any(
                isinstance(pattern, str) and normalisieren(pattern).strip()
                and normalisieren(pattern) in value for pattern in patterns
            ))
        if all(matches):
            return True
    return False


async def _fetch_private_outflow_months(db: aiosqlite.Connection, year: int) -> dict[int, float]:
    months = {month: 0.0 for month in range(1, 13)}
    if not await _table_exists(db, 'bank_transaction'):
        return months

    profile = (await fetch_company_profile(db) or {}) if await _table_exists(db, 'company_profile') else {}
    owners = (str(profile.get('inhaber') or '').strip().lower(),)
    rows = await (await db.execute(
        "SELECT month, amount, counterparty, purpose FROM bank_transaction "
        "WHERE year = ? AND amount IS NOT NULL AND direction = 'outflow'", (year,),
    )).fetchall()
    for row in rows:
        private = ist_privater_abfluss(row['counterparty'], row['purpose'], owners)
        if private and row['month'] in months:
            months[row['month']] = _money(months[row['month']] + float(row['amount']))
    return months


async def _primary_iban(db: aiosqlite.Connection) -> str:
    if not await _table_exists(db, 'company_profile'):
        return ''
    profile = await fetch_company_profile(db) or {}
    return str(profile.get('iban') or '').replace(' ', '').upper()



async def _fetch_latest_account_balance(db: aiosqlite.Connection, year: int) -> Optional[aiosqlite.Row]:
    if not await _table_exists(db, 'finance_account_balance'):
        return None
    primary_iban = await _primary_iban(db)
    return await (await db.execute(
        """
        SELECT *
        FROM finance_account_balance
        WHERE period_end <= ?
          AND (
            (? <> '' AND UPPER(REPLACE(COALESCE(iban, ''), ' ', '')) = ?)
            OR (NOT EXISTS (SELECT 1 FROM finance_account_balance
                WHERE period_end <= ? AND ? <> ''
                  AND UPPER(REPLACE(COALESCE(iban, ''), ' ', '')) = ?)
                AND LOWER(account_label) LIKE '%hauptkonto%')
          )
        ORDER BY period_end DESC, balance_date DESC, created_at DESC
        LIMIT 1
        """,
        (f'{year}-12-31', primary_iban, primary_iban, f'{year}-12-31', primary_iban, primary_iban),
    )).fetchone()


async def _fetch_latest_reserve_account_balance(db: aiosqlite.Connection, year: int) -> Optional[aiosqlite.Row]:
    if not await _table_exists(db, 'finance_account_balance'):
        return None
    primary_iban = await _primary_iban(db)
    return await (await db.execute(
        """
        SELECT *
        FROM finance_account_balance
        WHERE period_end <= ?
          AND NOT (
            (? <> '' AND UPPER(REPLACE(COALESCE(iban, ''), ' ', '')) = ?)
            OR (NOT EXISTS (SELECT 1 FROM finance_account_balance
                WHERE period_end <= ? AND ? <> ''
                  AND UPPER(REPLACE(COALESCE(iban, ''), ' ', '')) = ?)
                AND LOWER(account_label) LIKE '%hauptkonto%')
          )
          AND (
            LOWER(account_label) LIKE '%rück%'
            OR LOWER(account_label) LIKE '%rueck%'
            OR LOWER(account_label) LIKE '%steuer%'
            OR LOWER(account_label) LIKE '%unterkonto%'
          )
        ORDER BY period_end DESC, balance_date DESC, created_at DESC
        LIMIT 1
        """,
        (f'{year}-12-31', primary_iban, primary_iban, f'{year}-12-31', primary_iban, primary_iban),
    )).fetchone()


async def _fetch_annual_statement(db: aiosqlite.Connection, year: int) -> Optional[FinanceAnnualStatement]:
    if await _table_exists(db, 'datev_annual_authority_statement'):
        row = await (await db.execute(
            """
            SELECT *
            FROM datev_annual_authority_statement
            WHERE year = ?
              AND income_total IS NOT NULL
              AND business_expenses_total IS NOT NULL
              AND preliminary_result IS NOT NULL
            ORDER BY
              authority_rank ASC,
              CASE confidence WHEN 'high' THEN 0 WHEN 'medium' THEN 1 ELSE 2 END,
              imported_at DESC
            LIMIT 1
            """,
            (year,),
        )).fetchone()
        if row is not None:
            return FinanceAnnualStatement(
                year=int(row['year']),
                statement_type='euer' if str(row['source_kind']) == 'stb_euer' else 'bwa',
                source_label=str(row['source_label']),
                source_file=str(row['source_file']),
                confidence=str(row['confidence']),
                income_total=_money(row['income_total']),
                business_expenses_total=_money(row['business_expenses_total']),
                preliminary_result=_money(row['preliminary_result']),
                notes=str(row['notes'] or ''),
            )

    if year <= 2025 and await _table_exists(db, 'datev_bwa_period_statement'):
        row = await (await db.execute(
            """
            SELECT
                b.year,
                b.confidence,
                b.income_total,
                b.business_expenses_total,
                b.preliminary_result,
                s.source_name,
                s.source_path
            FROM datev_bwa_period_statement b
            LEFT JOIN datev_import_source s ON s.id = b.source_id
            WHERE b.year = ?
              AND b.month IS NULL
              AND b.statement_kind = 'annual'
              AND b.income_total IS NOT NULL
              AND b.business_expenses_total IS NOT NULL
              AND b.preliminary_result IS NOT NULL
            ORDER BY
              CASE b.confidence WHEN 'high' THEN 0 WHEN 'medium' THEN 1 ELSE 2 END,
              b.imported_at DESC
            LIMIT 1
            """,
            (year,),
        )).fetchone()
        if row is not None:
            return FinanceAnnualStatement(
                year=int(row['year']),
                statement_type='bwa',
                source_label=f"DATEV Backup: {row['source_name'] or 'BWA'}",
                source_file=str(row['source_path'] or ''),
                confidence=str(row['confidence']),
                income_total=_money(row['income_total']),
                business_expenses_total=_money(row['business_expenses_total']),
                preliminary_result=_money(row['preliminary_result']),
                notes='Vorlaeufige DATEV-BWA-Controllingquelle; keine finale StB-Gewinnermittlung im Autoritaetslayer vorhanden.',
            )

    if not await _table_exists(db, 'finance_annual_statement'):
        return None
    row = await (await db.execute(
        """
        SELECT *
        FROM finance_annual_statement
        WHERE year = ?
        """,
        (year,),
    )).fetchone()
    if row is None:
        return None
    return FinanceAnnualStatement(
        year=int(row['year']),
        statement_type=str(row['statement_type']),
        source_label=str(row['source_label']),
        source_file=str(row['source_file']),
        confidence=str(row['confidence']),
        income_total=_money(row['income_total']),
        business_expenses_total=_money(row['business_expenses_total']),
        preliminary_result=_money(row['preliminary_result']),
        notes=str(row['notes'] or ''),
    )


async def _fetch_data_sources(db: aiosqlite.Connection, year: int) -> list[FinanceDataSource]:
    if not await _table_exists(db, 'finance_data_source'):
        return []
    rows = await (await db.execute(
        """
        SELECT *
        FROM finance_data_source
        WHERE
          (
            period_start IS NULL
            OR CAST(substr(period_start, 1, 4) AS INTEGER) <= ?
          )
          AND (
            period_end IS NULL
            OR CAST(substr(period_end, 1, 4) AS INTEGER) >= ?
          )
        ORDER BY
          CASE import_status
            WHEN 'imported' THEN 0
            WHEN 'ready' THEN 1
            WHEN 'needs_review' THEN 2
            WHEN 'needs_ocr' THEN 3
            ELSE 4
          END,
          data_domain,
          source_label
        """,
        (year, year),
    )).fetchall()
    private_fixed_cost_status: Optional[tuple[str, str, str]] = None
    sources: list[FinanceDataSource] = []
    for row in rows:
        confidence = str(row['confidence'])
        import_status = str(row['import_status'])
        notes = str(row['notes'] or '')
        if str(row['data_domain']) == 'private_fixed_costs':
            if private_fixed_cost_status is None:
                private_fixed_cost_status = await _private_fixed_cost_source_status(db)
            confidence, import_status, notes = private_fixed_cost_status
        sources.append(FinanceDataSource(
            id=str(row['id']),
            source_type=str(row['source_type']),
            source_label=str(row['source_label']),
            source_file=str(row['source_file'] or ''),
            drive_file_id=str(row['drive_file_id'] or ''),
            period_start=str(row['period_start']) if row['period_start'] else None,
            period_end=str(row['period_end']) if row['period_end'] else None,
            data_domain=str(row['data_domain']),
            confidence=confidence,
            import_status=import_status,
            notes=notes,
        ))
    return sources


async def _private_fixed_cost_source_status(db: aiosqlite.Connection) -> tuple[str, str, str]:
    if not await _table_exists(db, 'budget_item'):
        return (
            'low',
            'needs_review',
            'Private Fixkostenquelle registriert, aber budget_item fehlt in dieser DB.',
        )

    rows = await (await db.execute(
        """
        SELECT label, amount
        FROM budget_item
        ORDER BY position, created_at, id
        """
    )).fetchall()
    item_total = _money(sum(float(row['amount'] or 0) for row in rows))
    positive_count = sum(1 for row in rows if float(row['amount'] or 0) > 0)
    has_kv_pv_line = any(
        any(token in str(row['label'] or '').lower() for token in ('kv', 'pv', 'kranken', 'pflege', 'barmer'))
        for row in rows
    )

    if positive_count == 0:
        return (
            'low',
            'needs_review',
            'Private Fixkostenquelle registriert, aber Budgetplaner enthaelt keine positiven Planposten.',
        )

    if has_kv_pv_line:
        return (
            'medium',
            'needs_review',
            (
                f'Budgetplaner enthaelt {positive_count} positive Planposten / {item_total:.2f} EUR monatlich, '
                'aber eine KV/PV-Zeile ist gespeichert. KV/PV sollte als Formelwert statt als editierbarer Posten gefuehrt werden.'
            ),
        )

    if not await _table_exists(db, 'budget_setting'):
        return (
            'low',
            'needs_review',
            (
                f'Budgetplaner enthaelt {positive_count} positive Planposten / {item_total:.2f} EUR monatlich, '
                'aber budget_setting fuer die automatische KV/PV-Basis fehlt.'
            ),
        )

    row = await (await db.execute(
        "SELECT manual_income FROM budget_setting WHERE id = 'default'"
    )).fetchone()
    manual_income = row['manual_income'] if row else None
    if manual_income is None or float(manual_income or 0) <= 0:
        return (
            'low',
            'needs_review',
            (
                f'Budgetplaner enthaelt {positive_count} positive Planposten / {item_total:.2f} EUR monatlich, '
                'aber die Einkommensbasis fuer automatische KV/PV fehlt.'
            ),
        )

    return (
        'high',
        'imported',
        (
            f'Budgetplaner enthaelt {positive_count} positive private Planposten / {item_total:.2f} EUR monatlich; '
            f'KV/PV wird aus manual_income {float(manual_income):.2f} EUR automatisch berechnet und nicht gespeichert.'
        ),
    )


def _review_source_note(sources: list[FinanceDataSource]) -> str:
    review_sources = [
        source for source in sources
        if source.import_status in {'needs_ocr', 'needs_review', 'blocked'}
    ]
    if not review_sources:
        return ''
    details = [
        f"{source.source_label} ({source.data_domain}/{source.import_status})"
        for source in review_sources[:4]
    ]
    suffix = ''
    if len(review_sources) > len(details):
        suffix = f" + {len(review_sources) - len(details)} weitere"
    return f"Prüfquellen im Register: {', '.join(details)}{suffix}."


def _ready_source_note(sources: list[FinanceDataSource]) -> str:
    ready_sources = [
        source for source in sources
        if source.import_status == 'ready'
    ]
    if not ready_sources:
        return ''
    details = [
        f"{source.source_label} ({source.data_domain}/ready)"
        for source in ready_sources[:4]
    ]
    suffix = ''
    if len(ready_sources) > len(details):
        suffix = f" + {len(ready_sources) - len(details)} weitere"
    return f"Bereite Abgleichsquellen im Register: {', '.join(details)}{suffix}."


def _has_imported_source(sources: list[FinanceDataSource], domain: str) -> bool:
    return any(
        source.data_domain == domain and source.import_status == 'imported'
        for source in sources
    )


def _main_account_rollforward_source_filter() -> tuple[str, tuple[str, ...]]:
    markers = ['paypal', 'stripe', *rule_strings('other_account_markers')]
    clauses = ["INSTR(LOWER(COALESCE(source_file, '')), ?) = 0" for _ in markers]
    return ' AND ' + ' AND '.join(clauses), tuple(marker.lower() for marker in markers)



async def _derive_current_balance(
    db: aiosqlite.Connection,
    base_balance: aiosqlite.Row | None,
    bank_period_end: Optional[str],
) -> tuple[bool, Optional[float], Optional[str], Optional[str], Optional[str]]:
    if base_balance is None:
        return False, None, None, None, None

    balance = _money(base_balance['balance'])
    balance_as_of = str(base_balance['balance_date'])
    source = str(base_balance['source_file'])
    basis = f"Kontoauszug zum {balance_as_of}"

    if not bank_period_end or bank_period_end <= balance_as_of:
        return True, balance, balance_as_of, source, basis

    rollforward_filter, source_params = _main_account_rollforward_source_filter()
    filtered_period_end = await (await db.execute(
        f"""
        SELECT MAX(date) AS period_end
        FROM bank_transaction
        WHERE date > ?
          AND date <= ?
          AND direction IN ('inflow', 'outflow')
          {rollforward_filter}
        """,
        (balance_as_of, bank_period_end, *source_params),
    )).fetchone()
    effective_bank_period_end = (
        str(filtered_period_end['period_end'])
        if filtered_period_end and filtered_period_end['period_end']
        else None
    )
    if effective_bank_period_end is None:
        return True, balance, balance_as_of, source, basis

    delta = await (await db.execute(
        f"""
        SELECT
            ROUND(SUM(CASE WHEN direction = 'inflow' THEN amount ELSE 0 END), 2) AS inflow,
            ROUND(SUM(CASE WHEN direction = 'outflow' THEN amount ELSE 0 END), 2) AS outflow
        FROM bank_transaction
        WHERE date > ?
          AND date <= ?
          AND direction IN ('inflow', 'outflow')
          {rollforward_filter}
        """,
        (balance_as_of, effective_bank_period_end, *source_params),
    )).fetchone()
    inflow = _money(delta['inflow'] if delta else 0)
    outflow = _money(delta['outflow'] if delta else 0)
    derived = _money(balance + inflow - outflow)
    basis = f"Kontoauszug {balance_as_of} plus Bankbewegungen bis {effective_bank_period_end}"
    return True, derived, effective_bank_period_end, source, basis


def _derive_account_balances(
    base_balance: Optional[aiosqlite.Row],
    reserve_balance: Optional[aiosqlite.Row],
    year: int,
    current_balance_available: bool,
    current_balance: Optional[float],
    current_balance_as_of: Optional[str],
    current_balance_source: Optional[str],
    current_balance_basis: Optional[str],
    current_balance_confirmation: Optional[FinanceDataSource],
    bank_transactions_source_imported: bool,
) -> list[FinanceAccountStatus]:
    if base_balance is not None and current_balance_available:
        is_derived = bool(current_balance_basis and 'plus Bankbewegungen' in current_balance_basis)
        is_user_confirmed = is_derived and current_balance_confirmation is not None
        has_source_gap = is_derived and not is_user_confirmed and not bank_transactions_source_imported
        status = 'user_confirmed' if is_user_confirmed else 'source_gap' if has_source_gap else 'derived' if is_derived else 'confirmed'
        confidence = 'high' if is_user_confirmed or not is_derived else 'low' if has_source_gap else 'medium'
        note = current_balance_basis or 'Belegter Kontostand aus importiertem Kontoauszug.'
        if is_user_confirmed and current_balance_confirmation is not None:
            note = (
                f"{note}; nutzerbestätigt durch "
                f"{current_balance_confirmation.source_label}. {current_balance_confirmation.notes}"
            )
        elif has_source_gap:
            note = (
                f"{note}; Bankbewegungsquelle fehlt im Quellenregister. "
                'Fortgeschriebener Saldo ist prüfpflichtig.'
            )
        main = FinanceAccountStatus(
            id=str(base_balance['id']),
            label='Hauptkonto',
            role='main',
            account_number=str(base_balance['account_number'] or ''),
            iban=str(base_balance['iban'] or ''),
            currency=str(base_balance['currency'] or 'EUR'),
            balance=current_balance,
            balance_as_of=current_balance_as_of,
            source_file=current_balance_source or str(base_balance['source_file'] or ''),
            status=status,
            confidence=confidence,
            note=note,
        )
    else:
        main = FinanceAccountStatus(
            id='account-main-missing',
            label='Hauptkonto',
            role='main',
            account_number='',
            iban='',
            currency='EUR',
            balance=None,
            balance_as_of=None,
            source_file='',
            status='missing',
            confidence='low',
            note='Kein importierter Kontoauszug mit Endsaldo gefunden.',
        )

    if reserve_balance is not None:
        reserve_label = str(reserve_balance['account_label'] or 'Steuer-Rücklagenkonto')
        reserve_label_lower = reserve_label.lower()
        reserve_balance_date = str(reserve_balance['balance_date'])
        reserve_closed = (
            'geschlossen' in reserve_label_lower
            or 'aufgelöst' in reserve_label_lower
            or 'aufgeloest' in reserve_label_lower
        )
        reserve_stale = not reserve_closed and str(reserve_balance['period_end']) < f'{year}-01-01'
        if reserve_closed:
            reserve_status = 'closed'
            reserve_confidence = 'high'
            reserve_note = (
                f'Historisches Unterkonto belegt, aber laut Kontoauszug per {reserve_balance_date} '
                'auf 0,00 EUR geschlossen. Kein aktuelles Steuer-Rücklagenkonto verknüpft.'
            )
        elif reserve_stale:
            reserve_status = 'stale'
            reserve_confidence = 'medium'
            reserve_note = (
                f'Alter belegter Stand vom {reserve_balance_date}. '
                f'Für {year} fehlt ein aktueller Kontoauszug des Rücklagenkontos.'
            )
        else:
            reserve_status = 'confirmed'
            reserve_confidence = 'high'
            reserve_note = 'Belegter Saldo aus importiertem Kontoauszug.'
        reserve_display_balance = None if reserve_status in {'closed', 'stale'} else _money(reserve_balance['balance'])
        reserve = FinanceAccountStatus(
            id=str(reserve_balance['id']),
            label=reserve_label,
            role='tax_reserve',
            account_number=str(reserve_balance['account_number'] or ''),
            iban=str(reserve_balance['iban'] or ''),
            currency=str(reserve_balance['currency'] or 'EUR'),
            balance=reserve_display_balance,
            balance_as_of=reserve_balance_date,
            source_file=str(reserve_balance['source_file'] or ''),
            status=reserve_status,
            confidence=reserve_confidence,
            note=reserve_note,
        )
    else:
        reserve = FinanceAccountStatus(
            id='account-tax-reserve-missing',
            label='Steuer-Rücklagenkonto',
            role='tax_reserve',
            account_number='',
            iban='',
            currency='EUR',
            balance=None,
            balance_as_of=None,
            source_file='',
            status='missing',
            confidence='low',
            note='Quelle fehlt: kein echtes Rücklagen-/Unterkonto mit aktuellem Saldo verknüpft.',
        )

    return [main, reserve]


def _find_current_balance_confirmation(
    data_sources: list[FinanceDataSource],
    balance_as_of: Optional[str],
) -> Optional[FinanceDataSource]:
    if balance_as_of is None:
        return None
    for source in data_sources:
        if (
            source.data_domain == 'account_balance'
            and source.source_type == 'manual'
            and source.import_status == 'imported'
            and source.confidence == 'high'
            and source.period_start is not None
            and source.period_end is not None
            and source.period_start <= balance_as_of <= source.period_end
        ):
            return source
    return None


def _derive_effective_statement_totals(
    annual_statement: Optional[FinanceAnnualStatement],
    total_revenue_netto: float,
    total_business_expenses: float,
    expense_coverage: list[FinanceExpenseCoverageMonth],
) -> FinanceEffectiveStatementTotals:
    if annual_statement is not None:
        provisional = annual_statement.statement_type == 'bwa' or annual_statement.confidence != 'high'
        return FinanceEffectiveStatementTotals(
            revenue_netto=annual_statement.income_total,
            business_expenses_netto=annual_statement.business_expenses_total,
            preliminary_result=annual_statement.preliminary_result,
            status='provisional' if provisional else 'confirmed',
            source_label=annual_statement.source_label,
            source_file=annual_statement.source_file,
            confidence=annual_statement.confidence,
            note=annual_statement.notes,
        )

    open_months = [
        item for item in expense_coverage
        if item.coverage_status in {'missing_classification', 'partial_classification'}
    ]
    if open_months:
        return FinanceEffectiveStatementTotals(
            revenue_netto=total_revenue_netto,
            business_expenses_netto=None,
            preliminary_result=None,
            status='incomplete',
            source_label='WooCommerce + unvollstaendige Bank-/Belegklassifizierung',
            source_file='Live-DB',
            confidence='low',
            note=(
                'Betriebsausgaben sind nicht vollstaendig klassifiziert: '
                '{} Bank-Outflows / {} EUR offen.'.format(
                    sum(item.unmatched_outflow_count for item in open_months),
                    _money(sum(item.unmatched_outflow_total for item in open_months)),
                )
            ),
        )

    any_data = total_revenue_netto > 0 or total_business_expenses > 0 or any(
        item.coverage_status == 'covered' for item in expense_coverage
    )
    return FinanceEffectiveStatementTotals(
        revenue_netto=total_revenue_netto if any_data else None,
        business_expenses_netto=total_business_expenses if any_data else None,
        preliminary_result=_money(total_revenue_netto - total_business_expenses) if any_data else None,
        status='confirmed' if any_data else 'missing',
        source_label='WooCommerce + klassifizierte Betriebsausgaben' if any_data else 'Keine EÜR-Quelle',
        source_file='Live-DB' if any_data else '',
        confidence='medium' if any_data else 'low',
        note=(
            'EÜR-Wert aus WooCommerce-Netto und klassifizierten Betriebsausgaben.'
            if any_data else
            'Keine Jahresabschluss- oder klassifizierte Live-Datenquelle vorhanden.'
        ),
    )


async def _manual_revenue_source(db: aiosqlite.Connection, year: int) -> Optional[FinanceDataSource]:
    """Rechnungen, die in FYNESTRA selbst geschrieben wurden, sind eine Umsatzquelle ohne Import.
    Ohne diesen Eintrag blendet die Oberfläche ihre Umsätze aus (sie verlangt eine Quelle)."""
    if not await _table_exists(db, 'belegtransaktion'):
        return None
    row = await (await db.execute(
        "SELECT COUNT(*) FROM belegtransaktion WHERE type = 'income' AND source = 'manual' "
        "AND year = ? AND COALESCE(is_cancelled, 0) = 0",
        (year,),
    )).fetchone()
    if not row or not row[0]:
        return None
    return FinanceDataSource(
        id=f'manual-invoices-{year}',
        source_type='db',
        source_label='Rechnungen in FYNESTRA',
        source_file='',
        drive_file_id='',
        period_start=f'{year}-01-01',
        # Rechnungen entstehen live in der App: Stand ist heute, im laufenden Jahr also kein
        # ganzes Jahr (sonst verlöre der Geschäftsverlauf seinen Teiljahrhinweis).
        period_end=min(date.today(), date(year, 12, 31)).isoformat(),
        data_domain='revenue',
        confidence='high',
        import_status='imported',
        notes=f'{row[0]} selbst geschriebene Ausgangsrechnungen.',
    )


async def _has_woocommerce_income(db: aiosqlite.Connection, year: int) -> bool:
    """Nur importierte Shop-Umsaetze brauchen eine registrierte Quelle; manuelle Rechnungen
    entstehen in der App selbst."""
    if not await _table_exists(db, 'belegtransaktion'):
        return False
    row = await (await db.execute(
        "SELECT 1 FROM belegtransaktion WHERE type = 'income' AND source = 'woocommerce' "
        "AND year = ? AND COALESCE(is_cancelled, 0) = 0 LIMIT 1",
        (year,),
    )).fetchone()
    return row is not None


async def _fetch_cockpit_revenue(db: aiosqlite.Connection, year: int):
    sources = rule_value('cockpit_umsatz_quellen')
    if not isinstance(sources, list):
        return await fetch_woocommerce_revenue_summary(db, year, alle_quellen=True)
    sources = rule_strings('cockpit_umsatz_quellen')
    # Dieser bestehende Pfad entspricht der früheren Umsatzberechnung vollständig.
    if sources == ('woocommerce',):
        return await fetch_woocommerce_revenue_summary(db, year)

    revenue = await fetch_woocommerce_revenue_summary(db, year, alle_quellen=True)
    rows = []
    if sources and await _table_exists(db, 'belegtransaktion'):
        realis_filter = income_realisierungs_filter(
            await _has_order_snapshot(db), alias='bt',
            has_positions=await _table_exists(db, 'belegtransaktion_position'),
        )
        rows = await (await db.execute(
            f"""SELECT bt.month, COALESCE(SUM(bt.brutto), 0) AS brutto,
                       COALESCE(SUM(bt.netto), 0) AS netto
                FROM belegtransaktion bt
                WHERE bt.type = 'income' AND bt.year = ?
                  AND COALESCE(bt.is_cancelled, 0) = 0
                  AND bt.source IN ({','.join('?' for _ in sources)})
                  {realis_filter}
                GROUP BY bt.month""",
            (year, *sources),
        )).fetchall()
    by_month = {row['month']: row for row in rows}
    for month in revenue.months:
        row = by_month.get(month.month)
        month.brutto = _money(row['brutto']) if row else 0.0
        month.netto = _money(row['netto']) if row else 0.0
    revenue.total_brutto = _money(sum(month.brutto for month in revenue.months))
    revenue.total_netto = _money(sum(month.netto for month in revenue.months))
    return revenue


async def fetch_finance_cockpit_summary(db: aiosqlite.Connection, year: int) -> FinanceCockpitSummary:
    db.row_factory = aiosqlite.Row
    bank_months, bank_booking_count, bank_period_start, bank_period_end = await fetch_bank_months(db, year)
    business_expense_months = await _fetch_business_expense_months(db, year)
    expense_coverage = await _fetch_expense_coverage_months(db, year, business_expense_months)
    private_outflow_months = await _fetch_private_outflow_months(db, year)
    revenue = await _fetch_cockpit_revenue(db, year)
    base_balance = await _fetch_latest_account_balance(db, year)
    reserve_balance = await _fetch_latest_reserve_account_balance(db, year)
    annual_statement = await _fetch_annual_statement(db, year)
    data_sources = await _fetch_data_sources(db, year)
    revenue_source_registered = _has_imported_source(data_sources, 'revenue')
    manual_revenue = await _manual_revenue_source(db, year)
    if manual_revenue is not None and not revenue_source_registered:
        data_sources.append(manual_revenue)
    (
        current_balance_available,
        current_balance,
        current_balance_as_of,
        current_balance_source,
        current_balance_basis,
    ) = await _derive_current_balance(db, base_balance, bank_period_end)
    current_balance_confirmation = _find_current_balance_confirmation(
        data_sources,
        current_balance_as_of,
    )
    account_balances = _derive_account_balances(
        base_balance,
        reserve_balance,
        year,
        current_balance_available,
        current_balance,
        current_balance_as_of,
        current_balance_source,
        current_balance_basis,
        current_balance_confirmation,
        _has_imported_source(data_sources, 'bank_transactions'),
    )

    revenue_by_month = {row.month: row for row in revenue.months}
    expense_coverage_by_month = {item.month: item for item in expense_coverage}
    months: list[FinanceCockpitMonthSummary] = []
    for month in range(1, 13):
        revenue_month = revenue_by_month[month]
        coverage = expense_coverage_by_month[month]
        classified_expenses = business_expense_months[month]
        business_expenses = (
            classified_expenses
            if coverage.coverage_status == 'covered' or coverage.classified_expense_count > 0
            else None
        )
        month_result = (
            _money(revenue_month.netto - classified_expenses)
            if coverage.coverage_status == 'covered'
            else None
        )
        months.append(FinanceCockpitMonthSummary(
            month=month,
            bank_inflow=_money(bank_months[month]['inflow']),
            bank_outflow=_money(bank_months[month]['outflow']),
            private_outflow=_money(private_outflow_months[month]),
            revenue_brutto=_money(revenue_month.brutto),
            revenue_netto=_money(revenue_month.netto),
            business_expenses_netto=business_expenses,
            preliminary_result=month_result,
        ))

    bank_covered_months = [
        month for month, values in bank_months.items()
        if values['inflow'] > 0 or values['outflow'] > 0
    ]
    total_revenue_netto = _money(revenue.total_netto)
    total_business_expenses = _money(sum(item.business_expenses_netto or 0 for item in months))
    effective_statement_totals = _derive_effective_statement_totals(
        annual_statement,
        total_revenue_netto,
        total_business_expenses,
        expense_coverage,
    )
    notes: list[str] = []
    if annual_statement is not None:
        if effective_statement_totals.status == 'provisional':
            notes.append(
                f"BWA vorläufig: {annual_statement.source_label} "
                f"({annual_statement.confidence})."
            )
        else:
            notes.append(
                f"EÜR bestätigt: {annual_statement.source_label} "
                f"({annual_statement.confidence})."
            )
        notes.append(
            f"Jahresquelle vorhanden: {annual_statement.source_label} "
            f"({annual_statement.confidence})."
        )
    elif effective_statement_totals.status == 'incomplete':
        notes.append('EÜR unvollständig: WooCommerce-Netto plus offene Bank-/Belegklassifizierung.')
    elif effective_statement_totals.status == 'missing':
        notes.append('EÜR fehlt: keine Jahresabschluss- oder klassifizierte Live-Datenquelle vorhanden.')
    else:
        notes.append('EÜR aus WooCommerce-Netto minus klassifizierte Betriebsausgaben.')
    if data_sources:
        imported_sources = [item for item in data_sources if item.import_status == 'imported']
        ready_sources = [item for item in data_sources if item.import_status == 'ready']
        review_sources = [item for item in data_sources if item.import_status in {'needs_ocr', 'needs_review'}]
        blocked_sources = [item for item in data_sources if item.import_status == 'blocked']
        review_label = f"{len(review_sources)} brauchen Prüfung/OCR"
        if blocked_sources:
            review_label = f"{review_label}, {len(blocked_sources)} blockiert"
        notes.append(
            f"Quellenregister: {len(imported_sources)} importiert, "
            f"{len(ready_sources)} bereit, "
            f"{review_label}."
        )
        review_note = _review_source_note(data_sources)
        if review_note:
            notes.append(review_note)
        ready_note = _ready_source_note(data_sources)
        if ready_note:
            notes.append(ready_note)
    if bank_booking_count > 0 and not _has_imported_source(data_sources, 'bank_transactions'):
        notes.append(
            'Bankbewegungen ohne Quellenregister: Buchungen sind vorhanden, '
            'aber keine importierte Bank-Transaktionsquelle ist fuer dieses Jahr registriert.'
        )
    if await _has_woocommerce_income(db, year) and not revenue_source_registered:
        notes.append(
            'WooCommerce-Umsaetze ohne Quellenregister: Umsaetze sind vorhanden, '
            'aber keine importierte Revenue-Quelle ist fuer dieses Jahr registriert.'
        )
    if current_balance_available and current_balance_basis:
        notes.append(f'Saldo aus {current_balance_basis}.')
        if current_balance_confirmation is not None:
            notes.append(f'Aktueller Saldo ist nutzerbestätigt: {current_balance_confirmation.source_label}.')
    else:
        notes.append('Saldo nicht verfügbar: Es wurde noch kein Kontoauszug mit Endsaldo importiert.')
    for account in account_balances:
        if account.role == 'tax_reserve' and account.status in {'closed', 'stale', 'missing'}:
            notes.append(f'{account.label}: {account.note}')
    if bank_covered_months:
        notes.append('Bankbewegungen importiert für Monate {}.'.format(', '.join(str(month) for month in bank_covered_months)))
    else:
        notes.append('Keine Bankbewegungen für dieses Jahr importiert.')
    missing_expense_months = [
        item for item in expense_coverage
        if item.coverage_status in {'missing_classification', 'partial_classification'}
    ]
    if missing_expense_months:
        notes.append(
            'Betriebsausgaben-Klassifizierung prüfen für Monate {}: {} Bank-Outflows / {} EUR noch offen.'.format(
                ', '.join(str(item.month) for item in missing_expense_months),
                sum(item.unmatched_outflow_count for item in missing_expense_months),
                _money(sum(item.unmatched_outflow_total for item in missing_expense_months)),
            )
        )

    return FinanceCockpitSummary(
        year=year,
        current_balance_available=current_balance_available,
        current_balance=current_balance,
        current_balance_as_of=current_balance_as_of,
        current_balance_source=current_balance_source,
        current_balance_basis=current_balance_basis,
        account_balances=account_balances,
        total_bank_inflow=_money(sum(values['inflow'] for values in bank_months.values())),
        total_bank_outflow=_money(sum(values['outflow'] for values in bank_months.values())),
        bank_booking_count=bank_booking_count,
        bank_covered_months=bank_covered_months,
        bank_missing_months=[month for month in range(1, 13) if month not in bank_covered_months],
        bank_period_start=bank_period_start,
        bank_period_end=bank_period_end,
        total_revenue_brutto=_money(revenue.total_brutto),
        total_revenue_netto=total_revenue_netto,
        total_business_expenses_netto=effective_statement_totals.business_expenses_netto,
        preliminary_result=effective_statement_totals.preliminary_result,
        effective_statement_totals=effective_statement_totals,
        annual_statement=annual_statement,
        data_sources=data_sources,
        expense_coverage=expense_coverage,
        months=months,
        data_notes=notes,
    )
