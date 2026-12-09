import sqlite3
from pathlib import Path

import aiosqlite
import pytest

from app.parsers.datev_backup_import import (
    parse_bwa_xls_html,
    parse_de_number,
    parse_document_export_csv,
    parse_susa_csv,
)
from app.repositories.finance_cockpit_repo import _fetch_annual_statement
from app.services.datev_backup_importer import apply_import_plan, build_import_plan


REPO_ROOT = Path(__file__).resolve().parents[3]


def _repo_path(relative_path: str) -> Path:
    return REPO_ROOT / relative_path


def _write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding='utf-8')


def _fixture_root(tmp_path: Path) -> Path:
    root = tmp_path / 'DATEV_Backup'
    _write(
        root / 'Summen-Salden' / 'SuSa_2025-12.csv',
        '\n'.join([
            'Mandant;Beispiel',
            'Wirtschaftsjahr;2025',
            'Auswertung;Summen und Salden',
            '',
            'Konto;Kontobezeichnung;EB-Wert Soll;EB-Wert Haben;Dezember Soll;Dezember Haben;Januar - Dezember Soll;Januar - Dezember Haben;Saldo per Dezember Soll;Saldo per Dezember Haben',
            '1803;FYRST Hauptkonto;;;;;12.000,00;;12.000,00;',
            '4400;Erlöse 19%;0,00;0,00;0,00;1.190,00;0,00;10.000,00;0,00;10.000,00',
            '6805;Kosten;0,00;0,00;500,00;0,00;3.000,00;0,00;3.000,00;0,00',
        ]),
    )
    _write(
        root / 'BWA' / 'BWA_2025-12_3-Jahresvergleich.xls',
        """
        <html><body><table>
          <tr><th></th><th>Jan/2025 - Dez/2025</th><th>Jan/2024 - Dez/2024</th></tr>
          <tr><td>Betriebseinnahmen</td><td>1,00</td><td>2,00</td></tr>
          <tr><td>Betriebseinnahmen</td><td>85.000,00</td><td>96.250,00</td></tr>
          <tr><td>Betriebsausgaben</td><td>1,00</td><td>2,00</td></tr>
          <tr><td>Betriebsausgaben</td><td>62.000,00</td><td>70.500,00</td></tr>
          <tr><td>Einnahmen-Ausgaben-BWA</td><td>23.000,00</td><td>25.750,00</td></tr>
          <tr><td>= Summe der Erlöse</td><td>70.000,00</td><td>80.000,00</td></tr>
          <tr><td>= Summe der Kosten</td><td>50.000,00</td><td>60.000,00</td></tr>
        </table></body></html>
        """,
    )
    _write(
        root / 'BWA' / 'BWA_2025-12_Jahresuebersicht.xls',
        """
        <html><body><table>
          <tr><th></th><th>Jan/2025</th></tr>
          <tr><td>Betriebseinnahmen</td><td>3,00</td></tr>
          <tr><td>Betriebseinnahmen</td><td>10.000,00</td></tr>
          <tr><td>Betriebsausgaben</td><td>3,00</td></tr>
          <tr><td>Betriebsausgaben</td><td>4.000,00</td></tr>
          <tr><td>Einnahmen-Ausgaben-BWA</td><td>6.000,00</td></tr>
          <tr><td>= Summe der Erlöse</td><td>9.000,00</td></tr>
          <tr><td>= Summe der Kosten</td><td>3.500,00</td></tr>
        </table></body></html>
        """,
    )
    _write(
        root / 'Belegexporte' / 'DATEV-Belegexport_2026-06.csv',
        '\n'.join([
            'Beleg-ID;Belegart;Geschäftspartner-Name;Rechnungs-Nr.;Rechnungsdatum;Rechnungsbetrag;WKZ;Konto;Konto-Bezeichnung;Steuer in %;Belegtyp;Buchungstext;Bezahlt;Fällig ohne Skonto;Ablageort',
            'beleg-1;Rechnung;Kunde GmbH;R-1;15.06.2026;1.190,00;EUR;4400;Erlöse 19%;19,00;Ausgangsrechnung;WooCommerce;Ja;30.06.2026;Drive',
        ]),
    )
    (root / 'UStVA').mkdir(parents=True)
    (root / 'Offene-Posten').mkdir(parents=True)
    (root / 'Sachkonten').mkdir(parents=True)
    return root


def test_parse_de_number_handles_german_money_values():
    assert parse_de_number('1.234,56 EUR') == 1234.56
    assert parse_de_number('-') is None
    assert parse_de_number('0,00') == 0.0


def test_parse_susa_csv_extracts_period_account_and_signed_saldo(tmp_path):
    root = _fixture_root(tmp_path)

    parsed = parse_susa_csv(root / 'Summen-Salden' / 'SuSa_2025-12.csv')
    accounts = {item.account_number: item for item in parsed.accounts}

    assert parsed.source.period_year == 2025
    assert parsed.source.period_month == 12
    assert accounts['1803'].signed_saldo == 12000.00
    assert accounts['4400'].ytd_revenue_value == 10000.0
    assert accounts['6805'].ytd_cost_value == 3000.0


def test_parse_bwa_xls_html_extracts_annual_and_monthly_values(tmp_path):
    root = _fixture_root(tmp_path)

    parsed = parse_bwa_xls_html(root / 'BWA' / 'BWA_2025-12_3-Jahresvergleich.xls')
    monthly = parse_bwa_xls_html(root / 'BWA' / 'BWA_2025-12_Jahresuebersicht.xls')
    annual_2025 = next(item for item in parsed.statements if item.statement_kind == 'annual' and item.year == 2025)
    monthly_jan = next(item for item in monthly.statements if item.statement_kind == 'monthly' and item.month == 1)

    assert annual_2025.income_total == 85000.00
    assert annual_2025.business_expenses_total == 62000.00
    assert annual_2025.preliminary_result == 23000.00
    assert monthly_jan.income_total == 10000.0
    assert monthly_jan.preliminary_result == 6000.0


def test_parse_bwa_three_year_comparison_does_not_create_smeared_months(tmp_path):
    root = _fixture_root(tmp_path)

    parsed = parse_bwa_xls_html(root / 'BWA' / 'BWA_2025-12_3-Jahresvergleich.xls')

    assert [item.statement_kind for item in parsed.statements] == ['annual', 'annual']
    assert not any(item.statement_kind == 'monthly' for item in parsed.statements)


def test_parse_document_export_csv_extracts_document_rows(tmp_path):
    root = _fixture_root(tmp_path)

    parsed = parse_document_export_csv(root / 'Belegexporte' / 'DATEV-Belegexport_2026-06.csv')

    assert parsed.source.period_year == 2026
    assert parsed.source.period_month == 6
    assert parsed.rows[0].beleg_id == 'beleg-1'
    assert parsed.rows[0].amount == 1190.0
    assert parsed.rows[0].tax_percent == 19.0


def test_datev_backup_import_plan_is_idempotent(tmp_path, monkeypatch):
    import json
    from app.core.config import settings

    authority_file = tmp_path / 'authorities.json'
    authority_file.write_text(json.dumps([
        dict(year=2023, file=str(tmp_path / '2023.pdf'), label='StB 2023',
             income=72000.00, expenses=53000.00, result=19000.00, notes=''),
        dict(year=2024, file=str(tmp_path / '2024.pdf'), label='StB 2024',
             income=96000.00, expenses=71000.00, result=25000.00, notes=''),
    ]))
    monkeypatch.setattr(settings, 'datev_authority_file', authority_file)
    root = _fixture_root(tmp_path)
    db = sqlite3.connect(':memory:')
    db.row_factory = sqlite3.Row
    for migration in [
        'apps/api/migrations/078_datev_backup_truth_layer.sql',
        'apps/api/migrations/079_datev_annual_authority_statement.sql',
    ]:
        db.executescript(_repo_path(migration).read_text(encoding='utf-8'))

    plan = build_import_plan(root, db)
    stale_source_id = parse_bwa_xls_html(root / 'BWA' / 'BWA_2025-12_3-Jahresvergleich.xls').source.id
    db.execute(
        """
        INSERT INTO datev_bwa_period_statement
          (id, source_id, statement_kind, year, month, income_total,
           business_expenses_total, preliminary_result, confidence, provenance_json)
        VALUES ('stale-smeared-month', ?, 'monthly', 2024, 1, 96250.00,
          70500.00, 25750.00, 'high', '{}')
        """,
        (stale_source_id,),
    )
    run_id = 'datev-test-run'
    apply_import_plan(db, plan, run_id=run_id)
    apply_import_plan(db, plan, run_id=run_id)

    counts = {
        table: db.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0]
        for table in [
            'datev_import_source',
            'datev_account_period_balance',
            'datev_bwa_period_statement',
            'datev_annual_authority_statement',
            'datev_document_export_row',
            'datev_reconciliation_log',
        ]
    }
    assert counts['datev_import_source'] == 4
    assert counts['datev_annual_authority_statement'] == 2
    assert counts['datev_account_period_balance'] == 3
    assert counts['datev_document_export_row'] == 1
    assert counts['datev_reconciliation_log'] > 0
    assert db.execute(
        """
        SELECT COUNT(*)
        FROM datev_bwa_period_statement
        WHERE source_id = ? AND statement_kind = 'monthly'
        """,
        (stale_source_id,),
    ).fetchone()[0] == 0

    selected = db.execute(
        """
        SELECT income_total, preliminary_result
        FROM datev_bwa_period_statement
        WHERE statement_kind = 'annual' AND year = 2025
        """
    ).fetchone()
    assert selected['income_total'] == 85000.00
    assert selected['preliminary_result'] == 23000.00

    authority_2024 = db.execute(
        """
        SELECT income_total, business_expenses_total, preliminary_result
        FROM datev_annual_authority_statement
        WHERE year = 2024 AND source_kind = 'stb_euer'
        """
    ).fetchone()
    assert authority_2024['income_total'] == 96000.0
    assert authority_2024['business_expenses_total'] == 71000.00
    assert authority_2024['preliminary_result'] == 25000.00

    reconciliation = {
        row['check_name']: row
        for row in db.execute(
            """
            SELECT check_name, datev_value, comparison_value, delta, status, notes
            FROM datev_reconciliation_log
            WHERE run_id = ? AND year = 2024
            """,
            (run_id,),
        ).fetchall()
    }
    assert reconciliation['bwa_vs_authority_income_total']['status'] == 'delta'
    assert reconciliation['bwa_vs_authority_income_total']['delta'] == 250.00
    assert 'unabhaengige' in reconciliation['bwa_vs_authority_income_total']['notes']

    provisional_2025 = db.execute(
        """
        SELECT status, notes
        FROM datev_reconciliation_log
        WHERE run_id = ? AND year = 2025 AND check_name = 'bwa_provisional_preliminary_result'
        """,
        (run_id,),
    ).fetchone()
    assert provisional_2025['status'] == 'needs_review'
    assert 'vorlaeufige Controlling-Quelle' in provisional_2025['notes']


@pytest.mark.asyncio
async def test_finance_cockpit_prefers_tax_advisor_authority_over_datev_bwa(tmp_path):
    db_path = tmp_path / 'authority.db'
    db = await aiosqlite.connect(db_path)
    db.row_factory = aiosqlite.Row
    for migration in [
        'apps/api/migrations/078_datev_backup_truth_layer.sql',
        'apps/api/migrations/079_datev_annual_authority_statement.sql',
    ]:
        await db.executescript(_repo_path(migration).read_text(encoding='utf-8'))
    await db.execute(
        """
        INSERT INTO datev_import_source
          (id, source_path, source_name, source_kind, file_sha256, period_year,
           period_month, period_start, period_end, confidence, import_status, notes)
        VALUES ('src-bwa', '/tmp/bwa.xls', 'BWA_2025-12_3-Jahresvergleich.xls',
          'bwa_xls_html', 'sha', 2024, 12, '2024-01-01', '2024-12-31',
          'high', 'imported', '')
        """
    )
    await db.execute(
        """
        INSERT INTO datev_bwa_period_statement
          (id, source_id, statement_kind, year, month, income_total,
           business_expenses_total, preliminary_result, confidence, provenance_json)
        VALUES ('bwa-2024', 'src-bwa', 'annual', 2024, NULL, 96250.00,
          70500.00, 25750.00, 'high', '{}')
        """
    )
    await db.execute(
        """
        INSERT INTO datev_annual_authority_statement
          (id, year, source_kind, authority_rank, finality, source_label,
           source_file, period_start, period_end, confidence, income_total,
           business_expenses_total, preliminary_result, notes, provenance_json)
        VALUES ('authority-2024', 2024, 'stb_euer', 10, 'final',
          'StB-Gewinnermittlung §4(3) EStG 2024',
          '/tmp/Gewinnermittlung 2024 (1).pdf', '2024-01-01', '2024-12-31',
          'high', 96000.00, 71000.00, 25000.00,
          'Finale StB-Gewinnermittlung', '{}')
        """
    )
    await db.commit()

    statement = await _fetch_annual_statement(db, 2024)

    assert statement is not None
    assert statement.statement_type == 'euer'
    assert statement.source_label == 'StB-Gewinnermittlung §4(3) EStG 2024'
    assert statement.income_total == 96000.0
    assert statement.business_expenses_total == 71000.00
    assert statement.preliminary_result == 25000.00

    await db.close()


@pytest.mark.asyncio
async def test_finance_cockpit_uses_datev_bwa_fallback_when_no_authority_exists(tmp_path):
    db_path = tmp_path / 'bwa-fallback.db'
    db = await aiosqlite.connect(db_path)
    db.row_factory = aiosqlite.Row
    for migration in [
        'apps/api/migrations/078_datev_backup_truth_layer.sql',
        'apps/api/migrations/079_datev_annual_authority_statement.sql',
    ]:
        await db.executescript(_repo_path(migration).read_text(encoding='utf-8'))
    await db.execute(
        """
        INSERT INTO datev_import_source
          (id, source_path, source_name, source_kind, file_sha256, period_year,
           period_month, period_start, period_end, confidence, import_status, notes)
        VALUES ('src-bwa-2025', '/tmp/BWA_2025-12_3-Jahresvergleich.xls',
          'BWA_2025-12_3-Jahresvergleich.xls', 'bwa_xls_html', 'sha', 2025,
          12, '2025-01-01', '2025-12-31', 'high', 'imported', '')
        """
    )
    await db.execute(
        """
        INSERT INTO datev_bwa_period_statement
          (id, source_id, statement_kind, year, month, income_total,
           business_expenses_total, preliminary_result, confidence, provenance_json)
        VALUES ('bwa-2025', 'src-bwa-2025', 'annual', 2025, NULL, 85000.00,
          62000.00, 23000.00, 'high', '{}')
        """
    )
    await db.commit()

    statement = await _fetch_annual_statement(db, 2025)

    assert statement is not None
    assert statement.statement_type == 'bwa'
    assert statement.source_label == 'DATEV Backup: BWA_2025-12_3-Jahresvergleich.xls'
    assert statement.source_file == '/tmp/BWA_2025-12_3-Jahresvergleich.xls'
    assert statement.income_total == 85000.00
    assert statement.preliminary_result == 23000.00
    assert 'Vorlaeufige DATEV-BWA' in statement.notes

    await db.close()


def test_ohne_abschlussdatei_keine_betreiberwerte(tmp_path, monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, 'datev_authority_file', None)
    db = sqlite3.connect(':memory:')
    try:
        plan = build_import_plan(_fixture_root(tmp_path), db)
        assert plan.annual_authorities == []
    finally:
        db.close()


def test_jahresfilter_aus_umgebung_und_leer_fuer_alle(monkeypatch, tmp_path):
    from app.core.config import Settings
    from app.services import datev_backup_importer as importer
    root = _fixture_root(tmp_path)
    statements = parse_bwa_xls_html(root / 'BWA' / 'BWA_2025-12_3-Jahresvergleich.xls').statements
    for configured, expected in [('2024', {2024}), ('2024, 2025', {2024, 2025}), ('', {2024, 2025}), ('2030', set())]:
        monkeypatch.setenv('DATEV_ANNUAL_YEARS', configured)
        monkeypatch.setattr(importer, 'settings', Settings(_env_file=None))
        assert set(importer._latest_annual_by_year(statements)) == expected
    monkeypatch.setattr(importer.settings, 'datev_annual_years', 'falsch')
    with pytest.raises(ValueError, match='DATEV_ANNUAL_YEARS'):
        importer._latest_annual_by_year(statements)


def test_fehlende_authority_datei_meldet_konfigurationsfehler(monkeypatch, tmp_path):
    from app.services import datev_backup_importer as importer
    monkeypatch.setattr(importer.settings, 'datev_authority_file', tmp_path / 'fehlt.json')
    with pytest.raises(ValueError, match='DATEV_AUTHORITY_FILE.*nicht lesbar'):
        importer._verified_stb_authorities()
