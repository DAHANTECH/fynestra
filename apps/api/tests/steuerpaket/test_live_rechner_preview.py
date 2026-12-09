import aiosqlite
import pytest
from httpx import ASGITransport, AsyncClient

from app.core.database import get_v2_db
from app.main import app
from app.repositories.ustva_authority_repo import UstvaAuthority, build_authority_output_overlay
from app.services.ustva_authority_importer import parse_ustva_kz_values


async def _setup_live_uva_db() -> aiosqlite.Connection:
    db = await aiosqlite.connect(':memory:')
    db.row_factory = aiosqlite.Row
    await db.executescript(
        """
        CREATE TABLE company_profile (company_name TEXT, inhaber TEXT, oss_kassenzeichen TEXT, ust_idnr TEXT);
        CREATE TABLE vendor (
          id TEXT PRIMARY KEY,
          category_id TEXT,
          name TEXT,
          land TEXT,
          biz_share REAL,
          status TEXT DEFAULT 'active'
        );
        CREATE TABLE category (
          id TEXT PRIMARY KEY,
          name TEXT,
          cost_type TEXT
        );
        CREATE TABLE customer (
          id TEXT PRIMARY KEY,
          name TEXT,
          land TEXT,
          ust_idnr TEXT
        );
        CREATE TABLE category_account_map (
          category_id TEXT,
          account_id TEXT,
          ustva_kz TEXT,
          is_default INTEGER
        );
        CREATE TABLE tax_rate (
          id TEXT PRIMARY KEY,
          label TEXT,
          treatment TEXT,
          rate REAL,
          valid_from TEXT,
          -- Bestimmungsland des OSS-Satzes wie in Migration 012.
          country TEXT,
          ustva_kz_base TEXT,
          ustva_kz_tax TEXT,
          ustva_kz_vorsteuer TEXT
        );
        CREATE TABLE belegtransaktion (
          id TEXT PRIMARY KEY,
          type TEXT,
          vendor_id TEXT,
          customer_id TEXT,
          date TEXT,
          month INTEGER,
          year INTEGER,
          invoice_number TEXT,
          brutto REAL,
          netto REAL,
          ust_amount REAL,
          ust_rate REAL,
          currency TEXT,
          description TEXT,
          source TEXT,
          payment_status TEXT,
          bezahlt_am TEXT,
          realisiert_am TEXT,
          tax_rate_id TEXT,
          is_cancelled INTEGER DEFAULT 0,
          beleg_path TEXT,
          external_id TEXT,
          shipment_origin TEXT,
          shipment_origin_state TEXT,
          -- Rechnungsland des Kunden wie im echten Schema; trägt das Bestimmungsland
          -- für die OSS-Sicht.
          billing_land TEXT,
          needs_review INTEGER DEFAULT 0
        );
        CREATE TABLE vat_entry (
          belegtransaktion_id TEXT,
          role TEXT,
          jurisdiction TEXT,
          kennzahl TEXT,
          bemessung REAL,
          steuer REAL,
          period_year INTEGER,
          period_quarter INTEGER
        );
        CREATE TABLE datev_account_period_balance (
          period_year INTEGER,
          period_month INTEGER,
          account_number TEXT,
          balance REAL
        );
        CREATE TABLE datev_document_export_row (
          id TEXT PRIMARY KEY,
          beleg_id TEXT NOT NULL DEFAULT '',
          invoice_date TEXT,
          amount REAL,
          source_id TEXT
        );
        CREATE TABLE expense (
          id TEXT PRIMARY KEY,
          vendor_id TEXT NOT NULL,
          category_id TEXT,
          amount_netto REAL NOT NULL,
          vat_rate REAL NOT NULL DEFAULT 0.19,
          date TEXT NOT NULL,
          month INTEGER NOT NULL,
          year INTEGER NOT NULL,
          receipt_id TEXT,
          notes TEXT,
          import_key TEXT,
          legacy_id TEXT,
          created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        CREATE TABLE receipt (
          id TEXT PRIMARY KEY,
          vendor_id TEXT,
          file_path TEXT,
          mime_type TEXT,
          invoice_number TEXT,
          document_date TEXT,
          gross_amount REAL,
          vat_amount REAL,
          status TEXT NOT NULL DEFAULT 'pending',
          notes TEXT,
          created_at TEXT NOT NULL DEFAULT (datetime('now')),
          updated_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        CREATE TABLE bank_transaction (
          id TEXT PRIMARY KEY,
          date TEXT NOT NULL,
          month INTEGER NOT NULL,
          year INTEGER NOT NULL,
          counterparty TEXT NOT NULL DEFAULT '',
          purpose TEXT NOT NULL DEFAULT '',
          amount REAL NOT NULL,
          vendor_id TEXT,
          expense_id TEXT,
          status TEXT NOT NULL DEFAULT 'unmatched',
          source_file TEXT NOT NULL DEFAULT '',
          import_key TEXT,
          direction TEXT,
          created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        CREATE TABLE receipt_task (
          id TEXT PRIMARY KEY,
          source TEXT NOT NULL,
          bank_transaction_id TEXT,
          expense_id TEXT NOT NULL,
          vendor_id TEXT,
          status TEXT NOT NULL DEFAULT 'open',
          note TEXT,
          resolved_receipt_id TEXT,
          created_at TEXT NOT NULL DEFAULT (datetime('now')),
          resolved_at TEXT,
          closed_at TEXT,
          cancel_reason TEXT
        );
        CREATE TABLE ustva_authority (
          id TEXT PRIMARY KEY,
          period_label TEXT NOT NULL,
          period_year INTEGER NOT NULL,
          period_kind TEXT NOT NULL,
          period_month INTEGER,
          period_quarter INTEGER,
          period_start TEXT NOT NULL,
          period_end TEXT NOT NULL,
          source_kind TEXT NOT NULL,
          finality TEXT NOT NULL,
          source_label TEXT NOT NULL,
          source_file TEXT NOT NULL,
          source_sha256 TEXT NOT NULL,
          filed_at TEXT,
          confidence TEXT NOT NULL,
          owner_verified INTEGER NOT NULL DEFAULT 0,
          kz81_base REAL,
          kz81_tax REAL,
          kz37_summe_ust REAL,
          kz66_vorsteuer REAL,
          kz61 REAL,
          kz67 REAL,
          kz83_zahllast REAL,
          kz43_base REAL,
          kz89_base REAL,
          kz89_tax REAL,
          kz84_base REAL,
          kz84_tax REAL,
          kz45_base REAL,
          kz60_base REAL,
          kz62_vorsteuer REAL,
          provenance_json TEXT NOT NULL DEFAULT '{}',
          imported_at TEXT NOT NULL DEFAULT (datetime('now')),
          updated_at TEXT,
          UNIQUE(period_label, source_kind, source_file)
        );
        """
    )
    await db.executemany(
        """
        INSERT INTO tax_rate
          (id, label, treatment, rate, valid_from, ustva_kz_base, ustva_kz_tax, ustva_kz_vorsteuer)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            ('tr-de-19', 'Inland 19%', 'inland_regelsatz', 0.19, '2026-01-01', '81', '81', None),
            ('tr-oss-at', 'OSS AT', 'oss', 0.20, '2026-01-01', '45', '45', None),
        ],
    )
    await db.execute(
        "INSERT INTO category (id, name, cost_type) VALUES ('cat-office', 'Office', 'BETRIEBSAUSG')"
    )
    await db.executemany(
        'INSERT INTO vendor (id, category_id, name, land, biz_share, status) VALUES (?, ?, ?, ?, ?, ?)',
        [
            ('ven-de', 'cat-office', 'Office GmbH', 'DE', 1.0, 'active'),
            ('ven-void', 'cat-office', 'Voided GmbH', 'DE', 1.0, 'active'),
        ],
    )
    await db.executemany(
        'INSERT INTO customer (id, name, land, ust_idnr) VALUES (?, ?, ?, ?)',
        [
            ('cus-de', 'Kunde DE', 'DE', None),
            ('cus-at', 'Kunde AT', 'AT', None),
        ],
    )
    await db.executemany(
        """
        INSERT INTO belegtransaktion
          (id, type, vendor_id, customer_id, date, month, year, invoice_number, brutto, netto,
           ust_amount, ust_rate, currency, description, source, tax_rate_id, is_cancelled,
           beleg_path, external_id, shipment_origin)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'EUR', ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            ('inc-de', 'income', None, 'cus-de', '2026-06-05', 6, 2026, 'R-1', 1190.0, 1000.0, 190.0, 0.19, 'DE Verkauf', 'lexoffice', 'tr-de-19', 0, None, None, 'DE'),
            ('exp-de', 'expense', 'ven-de', None, '2026-06-06', 6, 2026, 'E-1', 595.0, 500.0, 95.0, 0.19, 'DE Einkauf', 'datev_import', None, 0, None, None, None),
            ('oss-at', 'income', None, 'cus-at', '2026-06-07', 6, 2026, 'R-2', 240.0, 200.0, 40.0, 0.20, 'OSS Verkauf', 'woocommerce', 'tr-oss-at', 0, None, None, 'DE'),
            ('open-de', 'income', None, 'cus-de', '2026-06-08', 6, 2026, 'R-3', 119.0, 100.0, 19.0, 0.19, 'Offen', 'woocommerce', None, 0, None, None, 'DE'),
            ('void-exp', 'expense', 'ven-void', None, '2026-06-09', 6, 2026, 'V-1', 1190.0, 1000.0, 190.0, 0.19, 'Storniert', 'datev_import', None, 1, None, None, None),
        ],
    )
    await db.execute(
        """
        INSERT INTO datev_account_period_balance
          (period_year, period_month, account_number, balance)
        VALUES (2026, 6, '1576', 95.0)
        """
    )
    await db.execute(
        """
        INSERT INTO datev_document_export_row
          (id, invoice_date, amount, source_id)
        VALUES ('datev-row-1', '2026-06-06', 595.0, 'datev-test')
        """
    )
    await db.executemany(
        """
        INSERT INTO receipt
          (id, vendor_id, file_path, mime_type, invoice_number, document_date, gross_amount, vat_amount, status, notes)
        VALUES (?, ?, ?, 'application/pdf', ?, ?, ?, ?, ?, ?)
        """,
        [
            ('rec-ok', 'ven-de', '/tmp/office.pdf', 'OFF-1', '2026-06-06', 595.0, 95.0, 'linked', 'echter Testbeleg'),
        ],
    )
    await db.executemany(
        """
        INSERT INTO expense
          (id, vendor_id, category_id, amount_netto, vat_rate, date, month, year, receipt_id, notes, import_key, legacy_id)
        VALUES (?, ?, 'cat-office', ?, 0.19, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            ('exp-ok', 'ven-de', 500.0, '2026-06-06', 6, 2026, 'rec-ok', 'Office mit Beleg', 'imp-exp-ok', None),
            ('exp-missing', 'ven-de', 300.0, '2026-06-10', 6, 2026, None, 'Office ohne Beleg', 'imp-exp-missing', None),
        ],
    )
    await db.executemany(
        """
        INSERT INTO bank_transaction
          (id, date, month, year, counterparty, purpose, amount, vendor_id, expense_id, status, source_file, import_key, direction)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            ('bt-fyrst-ok', '2026-06-06', 6, 2026, 'Office GmbH', 'Rechnung OFF-1', 595.0, 'ven-de', 'exp-ok', 'matched', 'FYRST_2026-06.csv', 'bt-ok', 'outflow'),
            ('bt-fyrst-missing', '2026-06-10', 6, 2026, 'Office GmbH', 'Rechnung fehlt', 357.0, 'ven-de', 'exp-missing', 'matched', 'FYRST_2026-06.csv', 'bt-missing', 'outflow'),
            ('bt-fyrst-open', '2026-06-11', 6, 2026, 'Office GmbH', 'unklare Office-Zahlung', 119.0, None, None, 'unmatched', 'FYRST_2026-06.csv', 'bt-open', 'outflow'),
            ('bt-fyrst-ignored', '2026-06-12', 6, 2026, 'Bank', 'Kontogebuehr', 12.0, None, None, 'ignored', 'FYRST_2026-06.csv', 'bt-ignored', 'outflow'),
            ('bt-fyrst-may-only', '2026-05-12', 5, 2026, 'Bank', 'Kontogebuehr Mai', 7.0, None, None, 'ignored', 'FYRST_2026-05.csv', 'bt-may-only', 'outflow'),
        ],
    )
    await db.execute(
        """
        INSERT INTO receipt_task
          (id, source, bank_transaction_id, expense_id, vendor_id, status, note, created_at)
        VALUES ('task-missing', 'fyrst_matching', 'bt-fyrst-missing', 'exp-missing', 'ven-de', 'open', 'Beleg fehlt', '2026-06-12')
        """
    )
    await db.commit()
    return db


@pytest.mark.asyncio
async def test_steuerpaket_live_preview_matches_tax_report_and_excludes_voided():
    db = await _setup_live_uva_db()

    async def override_v2_db():
        yield db

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            steuerpaket_response = await client.get('/api/steuerpaket/preview?zeitraum=2026-06')
            tax_report_response = await client.get('/api/tax-report/classification?year=2026&month=6')
    finally:
        app.dependency_overrides.clear()
        await db.close()

    assert steuerpaket_response.status_code == 200
    assert tax_report_response.status_code == 200
    steuerpaket = steuerpaket_response.json()
    tax_report = tax_report_response.json()

    output = steuerpaket['rechner_cases'][0]['output']
    tax_summen = tax_report['ustva']['summen']

    assert steuerpaket['fixture_mode'] is False
    assert steuerpaket['coverage']['source'] == 'tax_report_repo'
    assert output['ausgangs_ust'] == tax_summen['ausgangs_ust'] == 190.0
    assert output['vorsteuer'] == tax_summen['vorsteuer_total'] == 95.0
    assert output['ust_zahllast'] == tax_summen['zahllast'] == 95.0
    assert output['oss']['gesamt_ust'] == tax_report['ustva']['oss']['ust_bestimmungsland'] == 40.0

    voided = steuerpaket['coverage']['voided_excluded']
    assert voided['count'] == 1
    assert voided['ust_amount'] == 190.0
    assert output['vorsteuer'] != 285.0
    assert any(period['id'] == '2026-06' and period['available'] for period in steuerpaket['available_periods'])
    assert not any(period['id'] == '2026-05' for period in steuerpaket['available_periods'])
    assert any(
        period['id'] == '2026-Q2'
        and period['available']
        and period['matcher_record_count'] == 5
        for period in steuerpaket['available_periods']
    )


@pytest.mark.asyncio
async def test_steuerpaket_live_preview_zieht_ust_finanzamt_zahlung_von_gewinn_ab():
    # Regression (Fehler B, DATEV-Ledger-Abgleich 13.08.2026): /steuerpaket/preview zeigte für
    # denselben Zeitraum einen anderen EUeR-Gewinn als der Bundle-Export, weil die USt-FA-Korrektur
    # nur dort, nicht in der Preview-Route lief. Vergleich gegen eine Baseline OHNE die
    # USt-Zahlung - die Differenz muss exakt dem gezahlten Betrag entsprechen (Golden-Master-Gate).
    baseline_db = await _setup_live_uva_db()
    corrected_db = await _setup_live_uva_db()
    await corrected_db.execute(
        """
        INSERT INTO bank_transaction
          (id, date, month, year, counterparty, purpose, amount, vendor_id, expense_id, status, source_file, import_key, direction)
        VALUES ('bt-ust-vz', '2026-06-15', 6, 2026, 'Finanzamt Musterstadt',
                'StNr 12/345/67890 UStVA 06/2026', 1234.56, NULL, NULL, 'unmatched',
                'FYRST_2026-06.csv', 'bt-ust-vz', 'outflow')
        """
    )
    await corrected_db.commit()

    async def call_preview(db):
        async def override_v2_db():
            yield db
        app.dependency_overrides[get_v2_db] = override_v2_db
        try:
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url='http://test') as client:
                response = await client.get('/api/steuerpaket/preview?zeitraum=2026-06')
        finally:
            app.dependency_overrides.clear()
        assert response.status_code == 200
        return response.json()['rechner_cases'][0]['output']

    try:
        baseline_output = await call_preview(baseline_db)
        corrected_output = await call_preview(corrected_db)
    finally:
        await baseline_db.close()
        await corrected_db.close()

    assert round(corrected_output['betriebsausgaben'] - baseline_output['betriebsausgaben'], 2) == 1234.56
    assert round(baseline_output['gewinn_euer'] - corrected_output['gewinn_euer'], 2) == 1234.56
    est_satz = baseline_output['est_satz']
    assert corrected_output['est_schaetzung'] == max(0.0, round(corrected_output['gewinn_euer'] * est_satz, 2))


def test_ustva_authority_parser_reads_synthetic_q4_values():
    text = """
   13     Steuerpflichtige Umsätze 19 v.H.                                     81               12.000              2.280,00
   22     Weitere steuerfreie Umsätze mit Vorsteuerabzug                       43                3.000
   25     St.pfl. i.g. Erwerb - Lief. m. USt-Id 19 v.H.                        89                1.000                 190,00
   32     Steuerschuld § 13b Abs. 2 S.1 Nr. 1,2,4 bis 12                       84                2.000                 380,00
   34     Umsätze nach § 13b Abs. 5                                            60                1.000
   36     Nicht steuerbare Umsätze                                             45               6.000
   37     Summe Umsatzsteuer                                                                                        2.850,00
   38     Abziehbare Vorsteuer                                                 66                                    800,00
   39     Abziehbare Vorsteuer aus i.g. Erwerb                                 61                                      190,00
   41     Vorsteuer aus Leistungen nach § 13b UStG                             67                                      380,00
   50     Umsatzsteuer-Vorauszahlung                                           83                                    1.480,00
    """

    values = parse_ustva_kz_values(text)

    assert values['kz81_base'] == 12000.0
    assert values['kz81_tax'] == 2280.00
    assert values['kz37_summe_ust'] == 2850.00
    assert values['kz66_vorsteuer'] == 800.00
    assert values['kz61'] == 190.00
    assert values['kz67'] == 380.00
    assert values['kz83_zahllast'] == 1480.00
    assert values['kz89_tax'] == 190.00
    assert values['kz84_tax'] == 380.00


def test_ustva_authority_parser_handles_ungrouped_amounts_and_trailing_minus():
    text = """
   13     Steuerpflichtige Umsätze 19 v.H.                                     81                12000                2280,00
   37     Summe Umsatzsteuer                                                                                         2850,00
   38     Abziehbare Vorsteuer                                                 66                                      800,00
   50     Umsatzsteuer-Überschuss                                              83                                        18,69-
    """

    values = parse_ustva_kz_values(text)

    assert values['kz81_base'] == 12000.0
    assert values['kz81_tax'] == 2280.00
    assert values['kz37_summe_ust'] == 2850.00
    assert values['kz66_vorsteuer'] == 800.00
    assert values['kz83_zahllast'] == -18.69


def test_ustva_authority_overlay_preserves_missing_optional_kz_as_null():
    authority = UstvaAuthority(
        period_label='2025-Q2',
        period_year=2025,
        period_kind='quarter',
        period_month=None,
        period_quarter=2,
        period_start='2025-04-01',
        period_end='2025-07-01',
        source_kind='ustva_filed',
        finality='final',
        source_label='DATEV UStVA PDF (eingereicht)',
        source_file='UStVA_2025-Q2.pdf',
        source_sha256='sha-test',
        filed_at='2025-07-10',
        confidence='high',
        owner_verified=False,
        kz81_base=10000.0,
        kz81_tax=1900.00,
        kz37_summe_ust=2090.00,
        kz66_vorsteuer=300.00,
        kz61=None,
        kz67=190.00,
        kz83_zahllast=1600.00,
        kz43_base=2000.0,
        kz89_base=None,
        kz89_tax=None,
        kz84_base=1000.0,
        kz84_tax=190.00,
        kz45_base=3000.0,
        kz60_base=None,
        kz62_vorsteuer=None,
        provenance={},
    )

    output, comparison = build_authority_output_overlay(
        {'ausgangs_ust': 1.0, 'vorsteuer': 2.0, 'ust_zahllast': -1.0, 'ust_bereits_bezahlt': 0.0,
         'ustva_kennzahlen': {'bemessung': {'81': 1.0}, 'steuer': {}}},
        authority,
    )

    # Die Live-Aufschlüsselung für den ELSTER-Export gehört nicht zur eingereichten Meldung.
    assert 'ustva_kennzahlen' not in output
    assert output['vorsteuer'] == 490.00
    assert output['vorsteuer_kz61'] is None
    assert output['vorsteuer_kz62'] is None
    assert output['vorsteuer_kz67'] == 190.00
    assert 'kz61' not in output['authority_kz']
    assert comparison['authority']['vorsteuer'] == 490.00


@pytest.mark.asyncio
async def test_steuerpaket_prefers_filed_ustva_authority_over_live_rollup():
    db = await _setup_live_uva_db()
    await db.execute(
        """
        INSERT INTO ustva_authority
          (id, period_label, period_year, period_kind, period_month, period_quarter,
           period_start, period_end, source_kind, finality, source_label, source_file,
           source_sha256, filed_at, confidence, owner_verified, kz81_base, kz81_tax,
           kz37_summe_ust, kz66_vorsteuer, kz61, kz67, kz83_zahllast, kz43_base,
           kz89_base, kz89_tax, kz84_base, kz84_tax, kz45_base, kz60_base,
           provenance_json)
        VALUES
          ('ustva-authority-2025-Q4-ustva_filed', '2025-Q4', 2025, 'quarter', NULL, 4,
           '2025-10-01', '2026-01-01', 'ustva_filed', 'final', 'DATEV UStVA PDF (eingereicht)',
           'UStVA_2025-Q4.pdf', 'sha-test', '2026-03-04', 'high', 1,
           12000.0, 2280.00, 2850.00, 800.00, 190.00, 380.00, 1480.00,
           3000.0, 1000.0, 190.00, 2000.0, 380.00, 6000.0, 1000.0,
           '{"owner_verified": true}')
        """
    )
    await db.commit()

    async def override_v2_db():
        yield db

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            response = await client.get('/api/steuerpaket/preview?zeitraum=2025-Q4')
    finally:
        app.dependency_overrides.clear()
        await db.close()

    assert response.status_code == 200
    payload = response.json()
    output = payload['rechner_cases'][0]['output']

    assert payload['truth_source'] == 'ustva_authority'
    assert payload['truth_status'] == 'final'
    assert payload['truth_label'] == 'eingereicht/final'
    assert payload['authority']['kz83_zahllast'] == 1480.00
    assert output['ausgangs_ust'] == 2850.00
    assert output['vorsteuer'] == 1370.00
    assert output['ust_zahllast'] == 1480.00
    assert payload['live_comparison']['live']['ust_zahllast'] == 0.0
    assert payload['live_comparison']['delta_authority_minus_live']['ust_zahllast'] == 1480.00
    assert any(
        period['id'] == '2025-Q4'
        and period['available']
        and period['authority_final']
        for period in payload['available_periods']
    )


@pytest.mark.asyncio
async def test_steuerpaket_live_matcher_uses_tax_package_review_without_changing_uva():
    db = await _setup_live_uva_db()

    async def override_v2_db():
        yield db

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            response = await client.get('/api/steuerpaket/preview?zeitraum=2026-06')
            tax_report_response = await client.get('/api/tax-report/classification?year=2026&month=6')
    finally:
        app.dependency_overrides.clear()
        await db.close()

    assert response.status_code == 200
    payload = response.json()
    rows = payload['matcher_rows']
    statuses = {row['booking_id']: row['status'] for row in rows}

    assert payload['matcher_summary']['source'] == 'tax_package_matching_repo.fetch_fyrst_match_review'
    assert payload['matcher_summary']['data_available'] is True
    assert payload['matcher_summary']['total'] == 4
    assert payload['matcher_summary']['auto_matched_count'] == 1
    assert payload['matcher_summary']['clarification_count'] == 2
    assert payload['matcher_summary']['no_receipt_needed_count'] == 1
    assert payload['matcher_summary']['missing_receipt_count'] == 1
    assert statuses['bt-fyrst-ok'] == 'Beleg in DATEV vorhanden und zugeordnet'
    assert statuses['bt-fyrst-missing'] == 'Beleg fehlt - nachzureichen'
    assert statuses['bt-fyrst-open'] == 'noch zu klären'
    assert statuses['bt-fyrst-ignored'] == 'kein Beleg nötig'
    assert next(row for row in rows if row['booking_id'] == 'bt-fyrst-open')['suggestion_count'] == 0
    assert next(row for row in rows if row['booking_id'] == 'bt-fyrst-ok')['beleg_id'] == 'rec-ok'
    assert next(row for row in rows if row['booking_id'] == 'bt-fyrst-missing')['beleg_id'] == ''
    assert next(row for row in rows if row['booking_id'] == 'bt-fyrst-missing')['receipt_task_id'] == 'task-missing'

    output = payload['rechner_cases'][0]['output']
    tax_summen = tax_report_response.json()['ustva']['summen']
    assert output['ausgangs_ust'] == tax_summen['ausgangs_ust'] == 190.0
    assert output['vorsteuer'] == tax_summen['vorsteuer_total'] == 95.0
    assert output['ust_zahllast'] == tax_summen['zahllast'] == 95.0


@pytest.mark.asyncio
async def test_gewinn_standard_bleibt_trotz_zahlungsdatum_im_rechnungsmonat():
    from app.services.steuerpaket_native.rechner import _period_profit_inputs

    db = await _setup_live_uva_db()
    try:
        await db.execute('ALTER TABLE belegtransaktion ADD COLUMN payment_date TEXT')
        fenster = ('2026-06-01', '2026-07-01')
        vorher = await _period_profit_inputs(db, fenster)
        assert vorher == {'einnahmen_netto': 1300, 'betriebsausgaben': 500}
        await db.execute("UPDATE belegtransaktion SET payment_date = '2027-01-05' WHERE id = 'exp-de'")
        assert await _period_profit_inputs(db, fenster) == vorher
        assert await _period_profit_inputs(db, fenster, nach_zahlung=False) == vorher
        assert await _period_profit_inputs(db, fenster, nach_zahlung=True) == {
            'einnahmen_netto': 1300, 'betriebsausgaben': 0,
        }
        assert await _period_profit_inputs(db, ('2027-01-01', '2027-02-01'), nach_zahlung=True) == {
            'einnahmen_netto': 0, 'betriebsausgaben': 500,
        }
    finally:
        await db.close()
