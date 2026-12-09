import pytest
import aiosqlite
from httpx import ASGITransport, AsyncClient

from app.api.routes.finance_cockpit import (
    get_finance_cockpit_summary,
    get_finance_cockpit_total_tax_summary,
    list_finance_cockpit_tax_payments,
)
from app.core.database import get_v2_db
from app.main import app
from test_tax_package_fyrst_csv_draft import _setup_db


@pytest.mark.asyncio
async def test_finance_cockpit_routes_smoke_against_asgi_app_with_missing_optional_sources():
    db = await _setup_db()
    await db.execute(
        """
        INSERT INTO bank_transaction
          (id, date, month, year, counterparty, purpose, amount, status, source_file, direction)
        VALUES ('bt-gewst-2026', '2026-02-17', 2, 2026, 'Finanzamt Musterstadt',
          'StNr 12/345/67890 GewSt Vorauszahlung', 240.00, 'unmatched', 'datev.csv', 'outflow')
        """
    )
    await db.commit()

    async def override_v2_db():
        yield db

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            summary_response = await client.get('/api/finance-cockpit/summary', params={'year': 2026})
            assert summary_response.status_code == 200
            summary = summary_response.json()
            assert summary['year'] == 2026
            assert summary['current_balance_available'] is False
            assert summary['current_balance'] is None
            assert summary['effective_statement_totals']['status'] in {'missing', 'incomplete'}
            assert len(summary['months']) == 12

            payments_response = await client.get('/api/finance-cockpit/tax-payments', params={'year': 2026})
            assert payments_response.status_code == 200
            payments = payments_response.json()
            assert payments['payment_source_available'] is True
            assert [item['id'] for item in payments['payments']] == ['bt-gewst-2026']

            total_tax_response = await client.get('/api/finance-cockpit/total-tax-summary', params={'year': 2026})
            assert total_tax_response.status_code == 200
            total_tax = total_tax_response.json()
            assert total_tax['status'] == 'payments_only'
            assert total_tax['total_liability'] is None
            assert total_tax['total_paid'] == 240.00
            assert total_tax['total_open'] is None
            assert any('Keine Steuerlastquelle' in note for note in total_tax['data_notes'])
    finally:
        app.dependency_overrides.clear()
        await db.close()


@pytest.mark.asyncio
async def test_finance_cockpit_summary_flags_bank_and_revenue_values_without_source_registry():
    db = await _setup_db()
    await db.executescript(
        """
        CREATE TABLE belegtransaktion (
          id TEXT PRIMARY KEY,
          type TEXT NOT NULL,
          date TEXT NOT NULL,
          month INTEGER NOT NULL,
          year INTEGER NOT NULL,
          brutto REAL,
          netto REAL,
          ust_amount REAL,
          source TEXT NOT NULL,
          external_id TEXT,
          is_cancelled INTEGER NOT NULL DEFAULT 0
        );
        """
    )
    await db.execute(
        """
        INSERT INTO belegtransaktion
          (id, type, date, month, year, brutto, netto, ust_amount, source)
        VALUES ('wc-jun', 'income', '2026-06-10', 6, 2026, 238.0, 200.0, 38.0, 'woocommerce')
        """
    )
    await db.execute(
        """
        INSERT INTO bank_transaction
          (id, date, month, year, counterparty, purpose, amount, status, source_file, direction)
        VALUES ('bt-shop', '2026-06-11', 6, 2026, 'WooCommerce Auszahlung',
                'Shop Auszahlung Juni', 238.0, 'unmatched', 'datev.csv', 'inflow')
        """
    )
    await db.commit()

    summary = await get_finance_cockpit_summary(year=2026, db=db)

    assert summary.bank_booking_count == 1
    assert summary.total_bank_inflow == 238.0
    assert summary.total_revenue_brutto == 238.0
    assert summary.total_revenue_netto == 200.0
    assert any('Bankbewegungen ohne Quellenregister' in note for note in summary.data_notes)
    assert any('WooCommerce-Umsaetze ohne Quellenregister' in note for note in summary.data_notes)

    await db.close()


@pytest.mark.asyncio
async def test_finance_cockpit_tax_payments_derive_paid_taxes_from_bank_transactions():
    db = await _setup_db()
    await db.executemany(
        """
        INSERT INTO bank_transaction
          (id, date, month, year, counterparty, purpose, amount, status, source_file, direction)
        VALUES (?, ?, ?, ?, ?, ?, ?, 'unmatched', 'datev.csv', ?)
        """,
        [
            (
                'bt-ust-q1',
                '2026-06-09',
                6,
                2026,
                'Finanzamt Musterstadt',
                'StNr 12/345/67890 QI 2026 Umsatzsteuer-Vorauszahlung',
                1200.00,
                'outflow',
            ),
            (
                'bt-est-2024',
                '2026-04-08',
                4,
                2026,
                'Finanzamt Musterstadt',
                'StNr 12/345/67890 ESt 2024 freiwillige Vorauszahlung',
                3300.00,
                'outflow',
            ),
            (
                'bt-gewst-2024',
                '2026-04-08',
                4,
                2026,
                'Finanzamt Musterstadt',
                'StNr 12/345/67890 GewSt 2024 freiwillige Vorauszahlung',
                3400.00,
                'outflow',
            ),
            (
                'bt-ust-refund-2025',
                '2025-12-04',
                12,
                2025,
                'ZAHLUNGSVERKEHR MUSTERSTÄDTER FINANZAEMTER',
                'ERSTATT.012/345/67890 UMS.ST 3VJ.25',
                125.00,
                'inflow',
            ),
            (
                'bt-ihk',
                '2026-02-12',
                2,
                2026,
                'Industrie- und Handelskammer Musterstadt',
                'TEST-IHK-1001',
                80.00,
                'outflow',
            ),
            (
                'bt-tax-legacy-no-direction',
                '2026-03-10',
                3,
                2026,
                'Finanzamt Musterstadt',
                'StNr 12/345/67890 GewSt 2026 Legacy-Zeile ohne gerichteten Zahlungsfluss',
                240.00,
                None,
            ),
        ],
    )
    await db.commit()

    result_2026 = await list_finance_cockpit_tax_payments(year=2026, db=db)
    payments_2026 = {item.id: item for item in result_2026.payments}
    summary_2026 = {item.kind: item for item in result_2026.summary}

    assert set(payments_2026) == {'bt-ust-q1'}
    assert 'bt-tax-legacy-no-direction' not in payments_2026
    assert payments_2026['bt-ust-q1'].kind == 'ust'
    assert payments_2026['bt-ust-q1'].period_quarter == 1
    assert payments_2026['bt-ust-q1'].direction == 'payment'
    assert summary_2026['ust'].paid == 1200.00
    assert summary_2026['ust'].refunded == 0

    result_2024 = await list_finance_cockpit_tax_payments(year=2024, db=db)
    summary_2024 = {item.kind: item for item in result_2024.summary}
    assert {item.id for item in result_2024.payments} == {'bt-est-2024', 'bt-gewst-2024'}
    assert summary_2024['est'].paid == 3300.0
    assert summary_2024['gewst'].paid == 3400.0

    result_2025 = await list_finance_cockpit_tax_payments(year=2025, db=db)
    summary_2025 = {item.kind: item for item in result_2025.summary}
    assert {item.id for item in result_2025.payments} == {'bt-ust-refund-2025'}
    assert summary_2025['ust'].paid == 0
    assert summary_2025['ust'].refunded == 125.00
    assert summary_2025['ust'].net == -125.00

    await db.close()


@pytest.mark.asyncio
async def test_finance_cockpit_tax_payments_marks_missing_payment_source_unknown():
    db = await aiosqlite.connect(':memory:')

    result = await list_finance_cockpit_tax_payments(year=2026, db=db)

    assert result.payment_source_available is False
    assert result.payments == []
    assert {item.kind: item for item in result.summary}['gewst'].paid == 0

    await db.close()


@pytest.mark.asyncio
async def test_finance_cockpit_total_tax_summary_separates_liability_payment_and_open_amount():
    db = await _setup_db()
    await db.execute(
        """
        CREATE TABLE finance_tax_liability (
          id TEXT PRIMARY KEY,
          tax_year INTEGER NOT NULL,
          kind TEXT NOT NULL,
          period_label TEXT NOT NULL,
          period_month INTEGER,
          period_quarter INTEGER,
          due_date TEXT,
          amount REAL NOT NULL,
          credited_amount REAL NOT NULL DEFAULT 0,
          source_label TEXT NOT NULL,
          source_file TEXT NOT NULL DEFAULT '',
          confidence TEXT NOT NULL,
          notes TEXT NOT NULL DEFAULT ''
        )
        """
    )
    await db.executemany(
        """
        INSERT INTO finance_tax_liability
          (id, tax_year, kind, period_label, amount, credited_amount, source_label, source_file, confidence, notes)
        VALUES (?, 2024, ?, 'Jahr 2024', ?, ?, ?, ?, 'high', '')
        """,
        [
            ('liability-est-2024', 'est', 8000.0, 5000.0, 'Einkommensteuerbescheid 2024', '/tmp/est-2024.pdf'),
            ('liability-soli-2024', 'soli', 400.0, 100.0, 'Einkommensteuerbescheid 2024', '/tmp/est-2024.pdf'),
            ('liability-gewst-2024', 'gewst', 3400.0, 0.0, 'Gewerbesteuer 2024', '/tmp/gewst-2024.pdf'),
        ],
    )
    await db.executemany(
        """
        INSERT INTO bank_transaction
          (id, date, month, year, counterparty, purpose, amount, status, source_file, direction)
        VALUES (?, ?, ?, 2026, 'Finanzamt Musterstadt', ?, ?, 'unmatched', 'datev.csv', 'outflow')
        """,
        [
            ('bt-est-2024', '2026-04-08', 4, 'StNr 12/345/67890 ESt 2024 freiwillige Vorauszahlung', 3300.00),
            ('bt-gewst-2024', '2026-04-08', 4, 'StNr 12/345/67890 GewSt 2024 freiwillige Vorauszahlung', 3400.00),
        ],
    )
    await db.commit()

    result = await get_finance_cockpit_total_tax_summary(year=2024, db=db)
    by_kind = {item.kind: item for item in result.summary}

    assert result.status == 'final'
    assert result.total_liability == 11800.0
    assert result.total_credited == 5100.0
    assert result.total_paid == 6700.0
    assert result.total_open == 0.0
    assert any('ESt-Bankzahlung rechnerisch auf ESt und Soli verteilt' in note for note in result.data_notes)
    assert by_kind['est'].liability == 8000.0
    assert by_kind['est'].credited == 5000.0
    assert by_kind['est'].paid == 3000.0
    assert by_kind['est'].open_amount == 0.0
    assert by_kind['gewst'].liability == 3400.0
    assert by_kind['gewst'].paid == 3400.0
    assert by_kind['gewst'].open_amount == 0.0
    assert by_kind['soli'].liability == 400.0
    assert by_kind['soli'].credited == 100.0
    assert by_kind['soli'].paid == 300.0
    assert by_kind['soli'].open_amount == 0.0

    await db.close()


@pytest.mark.asyncio
async def test_finance_cockpit_total_tax_summary_does_not_infer_open_amount_without_payment_source():
    db = await aiosqlite.connect(':memory:')
    await db.execute(
        """
        CREATE TABLE finance_tax_liability (
          id TEXT PRIMARY KEY,
          tax_year INTEGER NOT NULL,
          kind TEXT NOT NULL,
          period_label TEXT NOT NULL,
          period_month INTEGER,
          period_quarter INTEGER,
          due_date TEXT,
          amount REAL NOT NULL,
          credited_amount REAL NOT NULL DEFAULT 0,
          source_label TEXT NOT NULL,
          source_file TEXT NOT NULL DEFAULT '',
          confidence TEXT NOT NULL,
          notes TEXT NOT NULL DEFAULT ''
        )
        """
    )
    await db.executemany(
        """
        INSERT INTO finance_tax_liability
          (id, tax_year, kind, period_label, amount, credited_amount, source_label, source_file, confidence, notes)
        VALUES (?, 2024, ?, 'Jahr 2024', ?, ?, ?, ?, 'high', '')
        """,
        [
            ('liability-est-2024', 'est', 8000.0, 5000.0, 'Einkommensteuerbescheid 2024', '/tmp/est-2024.pdf'),
            ('liability-soli-2024', 'soli', 400.0, 100.0, 'Einkommensteuerbescheid 2024', '/tmp/est-2024.pdf'),
            ('liability-gewst-2024', 'gewst', 3400.0, 0.0, 'Gewerbesteuer 2024', '/tmp/gewst-2024.pdf'),
        ],
    )
    await db.commit()

    result = await get_finance_cockpit_total_tax_summary(year=2024, db=db)
    by_kind = {item.kind: item for item in result.summary}

    assert result.payment_source_available is False
    assert result.status == 'final'
    assert result.total_liability == 11800.0
    assert result.total_paid == 0
    assert result.total_open is None
    assert by_kind['est'].open_amount is None
    assert by_kind['gewst'].open_amount is None
    assert by_kind['soli'].open_amount is None
    assert any('Keine Zahlungsquelle geladen' in note for note in result.data_notes)

    await db.close()


@pytest.mark.asyncio
async def test_finance_cockpit_total_tax_summary_marks_partial_year_without_est_and_soli():
    db = await _setup_db()
    await db.execute(
        """
        CREATE TABLE finance_tax_liability (
          id TEXT PRIMARY KEY,
          tax_year INTEGER NOT NULL,
          kind TEXT NOT NULL,
          period_label TEXT NOT NULL,
          period_month INTEGER,
          period_quarter INTEGER,
          due_date TEXT,
          amount REAL NOT NULL,
          credited_amount REAL NOT NULL DEFAULT 0,
          source_label TEXT NOT NULL,
          source_file TEXT NOT NULL DEFAULT '',
          confidence TEXT NOT NULL,
          notes TEXT NOT NULL DEFAULT ''
        )
        """
    )
    await db.executemany(
        """
        INSERT INTO finance_tax_liability
          (id, tax_year, kind, period_label, amount, credited_amount, source_label, source_file, confidence, notes)
        VALUES (?, 2025, 'gewst', ?, ?, 0, 'Musterbescheid Gewerbesteuer', '/tmp/gewst-2025.pdf', 'medium', 'Finaler ESt/Soli/GewSt-Bescheid fehlt.')
        """,
        [
            ('liability-gewst-2025-aug', 'Vorauszahlung 15.08.2025', 750.0),
            ('liability-gewst-2025-nov', 'Vorauszahlung 15.11.2025', 750.0),
        ],
    )
    await db.commit()

    result = await get_finance_cockpit_total_tax_summary(year=2025, db=db)

    assert result.status == 'partial'
    assert result.total_liability == 1500.0
    assert result.total_open is None
    assert {item.kind: item for item in result.summary}['gewst'].open_amount == 1500.0
    assert any('EST' in note.upper() and 'SOLI' in note.upper() for note in result.data_notes)
    assert any('Unvollstaendige Steuerlastquelle' in note for note in result.data_notes)

    await db.close()


@pytest.mark.asyncio
async def test_finance_cockpit_total_tax_summary_uses_2023_gewst_without_guessing_est_soli():
    db = await _setup_db()
    await db.execute(
        """
        CREATE TABLE finance_tax_liability (
          id TEXT PRIMARY KEY,
          tax_year INTEGER NOT NULL,
          kind TEXT NOT NULL,
          period_label TEXT NOT NULL,
          period_month INTEGER,
          period_quarter INTEGER,
          due_date TEXT,
          amount REAL NOT NULL,
          credited_amount REAL NOT NULL DEFAULT 0,
          source_label TEXT NOT NULL,
          source_file TEXT NOT NULL DEFAULT '',
          confidence TEXT NOT NULL,
          notes TEXT NOT NULL DEFAULT ''
        )
        """
    )
    await db.execute(
        """
        INSERT INTO finance_tax_liability
          (id, tax_year, kind, period_label, amount, credited_amount, source_label, source_file, confidence, notes)
        VALUES (
          'liability-gewst-2023',
          2023,
          'gewst',
          'Jahr 2023',
          1500.50,
          0,
          'Gewerbesteuerfestsetzung 2023',
          '/tmp/gewst-2023.pdf',
          'high',
          'ESt/Soli 2023 werden nicht aus Forderungsdaten geraten.'
        )
        """
    )
    await db.commit()

    result = await get_finance_cockpit_total_tax_summary(year=2023, db=db)
    by_kind = {item.kind: item for item in result.summary}

    assert result.status == 'partial'
    assert result.total_liability == 1500.50
    assert result.total_open is None
    assert by_kind['gewst'].liability == 1500.50
    assert by_kind['gewst'].confidence == 'high'
    assert by_kind['est'].liability == 0
    assert by_kind['est'].open_amount is None
    assert by_kind['soli'].liability == 0
    assert by_kind['soli'].open_amount is None
    assert any('EST' in note.upper() and 'SOLI' in note.upper() for note in result.data_notes)

    await db.close()


@pytest.mark.asyncio
async def test_finance_cockpit_total_tax_summary_keeps_missing_liability_unknown_for_payments_only_year():
    db = await _setup_db()
    await db.execute(
        """
        CREATE TABLE finance_tax_liability (
          id TEXT PRIMARY KEY,
          tax_year INTEGER NOT NULL,
          kind TEXT NOT NULL,
          period_label TEXT NOT NULL,
          period_month INTEGER,
          period_quarter INTEGER,
          due_date TEXT,
          amount REAL NOT NULL,
          credited_amount REAL NOT NULL DEFAULT 0,
          source_label TEXT NOT NULL,
          source_file TEXT NOT NULL DEFAULT '',
          confidence TEXT NOT NULL,
          notes TEXT NOT NULL DEFAULT ''
        )
        """
    )
    await db.execute(
        """
        INSERT INTO bank_transaction
          (id, date, month, year, counterparty, purpose, amount, status, source_file, direction)
        VALUES ('bt-gewst-2026', '2026-02-17', 2, 2026, 'Finanzamt Musterstadt',
          'StNr 12/345/67890 GewSt Vorauszahlung', 240.00, 'unmatched', 'datev.csv', 'outflow')
        """
    )
    await db.commit()

    result = await get_finance_cockpit_total_tax_summary(year=2026, db=db)

    assert result.status == 'payments_only'
    assert result.total_liability is None
    assert result.total_paid == 240.00
    assert result.total_open is None
    assert any('Keine Steuerlastquelle' in note for note in result.data_notes)

    await db.close()


@pytest.mark.asyncio
async def test_finance_cockpit_summary_combines_bank_wc_and_business_expenses_without_fake_balance():
    db = await _setup_db()
    await db.executescript(
        """
        ALTER TABLE vendor ADD COLUMN biz_share REAL NOT NULL DEFAULT 1.0;
        CREATE TABLE product (
          id TEXT PRIMARY KEY,
          name TEXT NOT NULL,
          sku TEXT
        );
        CREATE TABLE belegtransaktion (
          id TEXT PRIMARY KEY,
          type TEXT NOT NULL,
          date TEXT NOT NULL,
          month INTEGER NOT NULL,
          year INTEGER NOT NULL,
          brutto REAL,
          netto REAL,
          ust_amount REAL,
          source TEXT NOT NULL,
          external_id TEXT,
          is_cancelled INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE belegtransaktion_position (
          id TEXT PRIMARY KEY,
          belegtransaktion_id TEXT NOT NULL,
          product_id TEXT,
          position_nr INTEGER NOT NULL DEFAULT 1,
          description TEXT NOT NULL,
          quantity REAL NOT NULL DEFAULT 1,
          total_netto REAL,
          total_brutto REAL
        );
        """
    )
    await db.executemany(
        "INSERT INTO category (id, name, cost_type) VALUES (?, ?, ?)",
        [
            ('cat-biz', 'Software', 'BETRIEBSAUSG'),
            ('cat-private', 'Privat', 'PRIVATAUSG'),
        ],
    )
    await db.executemany(
        "INSERT INTO vendor (id, name, category_id, status, biz_share) VALUES (?, ?, ?, 'active', ?)",
        [
            ('vendor-biz', 'Biz Vendor', 'cat-biz', 1.0),
            ('vendor-mixed', 'Mixed Vendor', 'cat-biz', 0.5),
            ('vendor-private', 'Private Vendor', 'cat-private', 1.0),
        ],
    )
    await db.executemany(
        """
        INSERT INTO expense
          (id, vendor_id, category_id, amount_netto, vat_rate, date, month, year)
        VALUES (?, ?, ?, ?, 0.19, ?, ?, ?)
        """,
        [
            ('exp-biz', 'vendor-biz', 'cat-biz', 100.0, '2026-06-03', 6, 2026),
            ('exp-mixed', 'vendor-mixed', 'cat-biz', 200.0, '2026-06-04', 6, 2026),
            ('exp-private', 'vendor-private', 'cat-private', 999.0, '2026-06-05', 6, 2026),
        ],
    )
    await db.execute("INSERT INTO product (id, name, sku) VALUES ('prod-course', 'Kurs', 'COURSE')")
    await db.executemany(
        """
        INSERT INTO belegtransaktion
          (id, type, date, month, year, brutto, netto, ust_amount, source, is_cancelled)
        VALUES (?, 'income', ?, ?, 2026, ?, ?, ?, 'woocommerce', 0)
        """,
        [
            ('wc-jan', '2026-01-10', 1, 119.0, 100.0, 19.0),
            ('wc-jun', '2026-06-10', 6, 238.0, 200.0, 38.0),
        ],
    )
    await db.executemany(
        """
        INSERT INTO belegtransaktion_position
          (id, belegtransaktion_id, product_id, description, quantity, total_netto, total_brutto)
        VALUES (?, ?, 'prod-course', 'Kurs', 1, ?, ?)
        """,
        [
            ('pos-jan', 'wc-jan', 100.0, 119.0),
            ('pos-jun', 'wc-jun', 200.0, 238.0),
        ],
    )
    await db.executemany(
        """
        INSERT INTO bank_transaction
          (id, date, month, year, counterparty, purpose, amount, status, source_file, direction)
        VALUES (?, ?, ?, 2026, ?, ?, ?, 'unmatched', 'datev.csv', ?)
        """,
        [
            ('bt-in', '2026-06-11', 6, 'Kunde', 'Shop Auszahlung', 300.0, 'inflow'),
            ('bt-out', '2026-06-12', 6, 'Vendor', 'Ausgabe', 90.0, 'outflow'),
            ('bt-private', '2026-06-10', 6, 'MUSTERKRANKENKASSE', 'KV Beitrag Max Mustermann', 500.00, 'outflow'),
        ],
    )
    await db.execute(
        """
        INSERT INTO bank_transaction
          (id, date, month, year, counterparty, purpose, amount, status, source_file, direction)
        VALUES ('bt-legacy-matched', '2026-06-16', 6, 2026, 'Legacy Bankabgleich',
                'Bereits abgeglichene Detailzeile ohne Richtung', 25.0, 'matched', 'legacy.csv', NULL)
        """
    )
    await db.commit()

    summary = await get_finance_cockpit_summary(year=2026, db=db)
    june = next(month for month in summary.months if month.month == 6)

    assert summary.current_balance_available is False
    assert summary.current_balance is None
    assert summary.total_bank_inflow == 300.0
    assert summary.total_bank_outflow == 590.00
    assert summary.bank_booking_count == 3
    assert summary.bank_covered_months == [6]
    assert summary.total_revenue_netto == 300.0
    assert summary.effective_statement_totals.status == 'incomplete'
    assert summary.total_business_expenses_netto is None
    assert summary.preliminary_result is None
    assert summary.effective_statement_totals.business_expenses_netto is None
    assert summary.effective_statement_totals.preliminary_result is None
    assert june.revenue_netto == 200.0
    assert june.private_outflow == 500.00
    assert june.business_expenses_netto == 200.0
    assert june.preliminary_result is None
    assert any('Saldo nicht verfügbar' in note for note in summary.data_notes)

    await db.close()


@pytest.mark.asyncio
async def test_finance_cockpit_summary_marks_unclassified_bank_outflows_as_expense_gap():
    db = await _setup_db()
    await db.execute("ALTER TABLE vendor ADD COLUMN biz_share REAL NOT NULL DEFAULT 1.0")
    await db.executescript(
        """
        CREATE TABLE product (
          id TEXT PRIMARY KEY,
          name TEXT NOT NULL,
          sku TEXT
        );
        CREATE TABLE belegtransaktion (
          id TEXT PRIMARY KEY,
          type TEXT NOT NULL,
          date TEXT NOT NULL,
          month INTEGER NOT NULL,
          year INTEGER NOT NULL,
          brutto REAL,
          netto REAL,
          ust_amount REAL,
          source TEXT NOT NULL,
          external_id TEXT,
          is_cancelled INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE belegtransaktion_position (
          id TEXT PRIMARY KEY,
          belegtransaktion_id TEXT NOT NULL,
          product_id TEXT,
          position_nr INTEGER NOT NULL DEFAULT 1,
          description TEXT NOT NULL,
          quantity REAL NOT NULL DEFAULT 1,
          total_netto REAL,
          total_brutto REAL
        );
        """
    )
    await db.execute("INSERT INTO category (id, name, cost_type) VALUES ('cat-biz', 'Software', 'BETRIEBSAUSG')")
    await db.execute("INSERT INTO vendor (id, name, category_id, status, biz_share) VALUES ('vendor-biz', 'Biz Vendor', 'cat-biz', 'active', 1.0)")
    await db.execute(
        """
        INSERT INTO expense
          (id, vendor_id, category_id, amount_netto, vat_rate, date, month, year)
        VALUES ('exp-may', 'vendor-biz', 'cat-biz', 100.0, 0.19, '2026-05-03', 5, 2026)
        """
    )
    await db.executemany(
        """
        INSERT INTO bank_transaction
          (id, date, month, year, counterparty, purpose, amount, status, source_file, direction, expense_id)
        VALUES (?, ?, ?, 2026, ?, ?, ?, ?, 'datev.csv', 'outflow', ?)
        """,
        [
            ('bt-may-matched', '2026-05-03', 5, 'Biz Vendor', 'Software', 119.0, 'matched', 'exp-may'),
            ('bt-may-open', '2026-05-06', 5, 'Beispiel GmbH', 'Buchhaltung', 90.0, 'unmatched', None),
            ('bt-jun-open', '2026-06-08', 6, 'Anthropic', 'Claude', 60.00, 'unmatched', None),
        ],
    )
    await db.commit()

    summary = await get_finance_cockpit_summary(year=2026, db=db)
    coverage = {item.month: item for item in summary.expense_coverage}

    assert coverage[5].coverage_status == 'partial_classification'
    assert coverage[5].classified_expense_count == 1
    assert coverage[5].classified_expenses_netto == 100.0
    assert coverage[5].unmatched_outflow_count == 1
    assert coverage[5].unmatched_outflow_total == 90.0
    assert coverage[6].coverage_status == 'missing_classification'
    assert coverage[6].classified_expense_count == 0
    assert coverage[6].unmatched_outflow_count == 1
    assert coverage[6].unmatched_outflow_total == 60.00
    assert summary.effective_statement_totals.status == 'incomplete'
    assert summary.effective_statement_totals.business_expenses_netto is None
    assert summary.effective_statement_totals.preliminary_result is None
    assert 'Bank-Outflows' in summary.effective_statement_totals.note
    assert any('Betriebsausgaben-Klassifizierung prüfen für Monate 5, 6' in note for note in summary.data_notes)

    await db.close()


@pytest.mark.asyncio
async def test_finance_cockpit_summary_uses_belegtransaktion_expenses_before_legacy_expense_table():
    db = await _setup_db()
    await db.execute("ALTER TABLE vendor ADD COLUMN biz_share REAL NOT NULL DEFAULT 1.0")
    await db.executescript(
        """
        CREATE TABLE belegtransaktion (
          id TEXT PRIMARY KEY,
          type TEXT NOT NULL,
          vendor_id TEXT,
          date TEXT NOT NULL,
          month INTEGER NOT NULL,
          year INTEGER NOT NULL,
          brutto REAL,
          netto REAL,
          ust_amount REAL,
          source TEXT NOT NULL,
          external_id TEXT,
          is_cancelled INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE product (
          id TEXT PRIMARY KEY,
          name TEXT NOT NULL,
          sku TEXT
        );
        CREATE TABLE belegtransaktion_position (
          id TEXT PRIMARY KEY,
          belegtransaktion_id TEXT NOT NULL,
          product_id TEXT,
          position_nr INTEGER NOT NULL DEFAULT 1,
          description TEXT NOT NULL,
          quantity REAL NOT NULL DEFAULT 1,
          total_netto REAL,
          total_brutto REAL
        );
        """
    )
    await db.execute("INSERT INTO category (id, name, cost_type) VALUES ('cat-biz', 'Software', 'BETRIEBSAUSG')")
    await db.execute("INSERT INTO vendor (id, name, category_id, status, biz_share) VALUES ('vendor-biz', 'Lexoffice Vendor', 'cat-biz', 'active', 1.0)")
    await db.execute(
        """
        INSERT INTO belegtransaktion
          (id, type, vendor_id, date, month, year, brutto, netto, ust_amount, source, is_cancelled)
        VALUES
          ('lex-may', 'expense', 'vendor-biz', '2026-05-12', 5, 2026, 119.0, 100.0, 19.0, 'lexoffice', 0)
        """
    )
    await db.execute(
        """
        INSERT INTO bank_transaction
          (id, date, month, year, counterparty, purpose, amount, status, source_file, direction)
        VALUES ('bt-may-open', '2026-05-12', 5, 2026, 'Lexoffice Vendor', 'Rechnung', 119.0, 'unmatched', 'datev.csv', 'outflow')
        """
    )
    await db.commit()

    summary = await get_finance_cockpit_summary(year=2026, db=db)
    may = next(month for month in summary.months if month.month == 5)
    coverage = {item.month: item for item in summary.expense_coverage}

    assert may.business_expenses_netto == 100.0
    assert may.preliminary_result is None
    assert coverage[5].classified_expense_count == 1
    assert coverage[5].classified_expenses_netto == 100.0
    assert coverage[5].coverage_status == 'partial_classification'
    assert summary.effective_statement_totals.status == 'incomplete'
    assert summary.total_business_expenses_netto is None

    await db.close()


@pytest.mark.asyncio
async def test_finance_cockpit_summary_exposes_annual_statement_without_overwriting_months():
    db = await _setup_db()
    await db.execute("ALTER TABLE vendor ADD COLUMN biz_share REAL NOT NULL DEFAULT 1.0")
    await db.executescript(
        """
        CREATE TABLE product (
          id TEXT PRIMARY KEY,
          name TEXT NOT NULL,
          sku TEXT
        );
        CREATE TABLE belegtransaktion (
          id TEXT PRIMARY KEY,
          type TEXT NOT NULL,
          date TEXT NOT NULL,
          month INTEGER NOT NULL,
          year INTEGER NOT NULL,
          brutto REAL,
          netto REAL,
          ust_amount REAL,
          source TEXT NOT NULL,
          external_id TEXT,
          is_cancelled INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE belegtransaktion_position (
          id TEXT PRIMARY KEY,
          belegtransaktion_id TEXT NOT NULL,
          product_id TEXT,
          position_nr INTEGER NOT NULL DEFAULT 1,
          description TEXT NOT NULL,
          quantity REAL NOT NULL DEFAULT 1,
          total_netto REAL,
          total_brutto REAL
        );
        CREATE TABLE finance_annual_statement (
          year INTEGER PRIMARY KEY,
          statement_type TEXT NOT NULL,
          source_label TEXT NOT NULL,
          source_file TEXT NOT NULL,
          confidence TEXT NOT NULL,
          income_total REAL NOT NULL,
          business_expenses_total REAL NOT NULL,
          preliminary_result REAL NOT NULL,
          notes TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE finance_data_source (
          id TEXT PRIMARY KEY,
          source_type TEXT NOT NULL,
          source_label TEXT NOT NULL,
          source_file TEXT NOT NULL DEFAULT '',
          drive_file_id TEXT NOT NULL DEFAULT '',
          period_start TEXT,
          period_end TEXT,
          data_domain TEXT NOT NULL,
          confidence TEXT NOT NULL,
          import_status TEXT NOT NULL,
          notes TEXT NOT NULL DEFAULT ''
        );
        """
    )
    await db.execute(
        """
        INSERT INTO finance_annual_statement
          (year, statement_type, source_label, source_file, confidence,
           income_total, business_expenses_total, preliminary_result, notes)
        VALUES
          (2025, 'bwa', 'BWA Jahresübersicht Dezember 2025',
           '/tmp/bwa-2025.pdf', 'medium', 85000.00, 62000.00, 23000.00,
           'BWA, kein finaler Steuerbescheid')
        """
    )
    await db.executemany(
        """
        INSERT INTO finance_data_source
          (id, source_type, source_label, source_file, drive_file_id,
           period_start, period_end, data_domain, confidence, import_status, notes)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                'src-drive-bwa-2025',
                'drive_pdf',
                'BWA Jahresübersicht Dezember 2025',
                'BWA-Nr.- 01 Einnahmen-Ausgaben-BWA Jahresübersicht Dezember 2025.pdf',
                'muster-datei-005',
                '2025-01-01',
                '2025-12-31',
                'annual_statement',
                'medium',
                'imported',
                'Vorläufige BWA: Betriebseinnahmen 85.000,00 EUR; Betriebsausgaben 62.000,00 EUR.',
            ),
            (
                'src-drive-ust-bescheid-2024',
                'drive_pdf',
                'Umsatzsteuerbescheid 2024',
                'Demo_Umsatzsteuerbescheid.pdf',
                'muster-datei-002',
                '2024-01-01',
                '2024-12-31',
                'vat',
                'medium',
                'needs_ocr',
                'OCR/Raw-PDF-Extraktion erforderlich.',
            ),
        ],
    )
    await db.execute("INSERT INTO product (id, name, sku) VALUES ('prod-course', 'Kurs', 'COURSE')")
    await db.execute(
        """
        INSERT INTO belegtransaktion
          (id, type, date, month, year, brutto, netto, ust_amount, source, is_cancelled)
        VALUES ('wc-dec', 'income', '2025-12-10', 12, 2025, 119.0, 100.0, 19.0, 'woocommerce', 0)
        """
    )
    await db.execute(
        """
        INSERT INTO belegtransaktion_position
          (id, belegtransaktion_id, product_id, description, quantity, total_netto, total_brutto)
        VALUES ('pos-dec', 'wc-dec', 'prod-course', 'Kurs', 1, 100.0, 119.0)
        """
    )
    await db.commit()

    summary = await get_finance_cockpit_summary(year=2025, db=db)
    december = next(month for month in summary.months if month.month == 12)

    assert summary.annual_statement is not None
    assert summary.annual_statement.statement_type == 'bwa'
    assert summary.annual_statement.income_total == 85000.00
    assert summary.annual_statement.business_expenses_total == 62000.00
    assert summary.annual_statement.preliminary_result == 23000.00
    assert summary.effective_statement_totals.status == 'provisional'
    assert summary.effective_statement_totals.source_label == 'BWA Jahresübersicht Dezember 2025'
    assert summary.effective_statement_totals.business_expenses_netto == 62000.00
    assert summary.effective_statement_totals.preliminary_result == 23000.00
    assert [source.id for source in summary.data_sources] == ['src-drive-bwa-2025']
    assert summary.data_sources[0].import_status == 'imported'
    assert december.revenue_netto == 100.0
    assert december.business_expenses_netto is None
    assert december.preliminary_result is None
    assert any('BWA vorläufig: BWA Jahresübersicht Dezember 2025 (medium).' in note for note in summary.data_notes)
    assert not any('WooCommerce-Netto minus klassifizierte Betriebsausgaben' in note for note in summary.data_notes)
    assert any('Jahresquelle vorhanden' in note for note in summary.data_notes)
    assert any('Quellenregister: 1 importiert, 0 bereit, 0 brauchen Prüfung/OCR' in note for note in summary.data_notes)

    await db.close()


@pytest.mark.asyncio
async def test_finance_cockpit_summary_exposes_correct_2024_drive_statement_and_review_sources():
    db = await _setup_db()
    await db.executescript(
        """
        ALTER TABLE vendor ADD COLUMN biz_share REAL NOT NULL DEFAULT 1.0;
        CREATE TABLE product (
          id TEXT PRIMARY KEY,
          name TEXT NOT NULL,
          sku TEXT
        );
        CREATE TABLE belegtransaktion (
          id TEXT PRIMARY KEY,
          type TEXT NOT NULL,
          date TEXT NOT NULL,
          month INTEGER NOT NULL,
          year INTEGER NOT NULL,
          brutto REAL,
          netto REAL,
          ust_amount REAL,
          source TEXT NOT NULL,
          external_id TEXT,
          is_cancelled INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE belegtransaktion_position (
          id TEXT PRIMARY KEY,
          belegtransaktion_id TEXT NOT NULL,
          product_id TEXT,
          position_nr INTEGER NOT NULL DEFAULT 1,
          description TEXT NOT NULL,
          quantity REAL NOT NULL DEFAULT 1,
          total_netto REAL,
          total_brutto REAL
        );
        CREATE TABLE finance_annual_statement (
          year INTEGER PRIMARY KEY,
          statement_type TEXT NOT NULL,
          source_label TEXT NOT NULL,
          source_file TEXT NOT NULL,
          confidence TEXT NOT NULL,
          income_total REAL NOT NULL,
          business_expenses_total REAL NOT NULL,
          preliminary_result REAL NOT NULL,
          notes TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE finance_data_source (
          id TEXT PRIMARY KEY,
          source_type TEXT NOT NULL,
          source_label TEXT NOT NULL,
          source_file TEXT NOT NULL DEFAULT '',
          drive_file_id TEXT NOT NULL DEFAULT '',
          period_start TEXT,
          period_end TEXT,
          data_domain TEXT NOT NULL,
          confidence TEXT NOT NULL,
          import_status TEXT NOT NULL,
          notes TEXT NOT NULL DEFAULT ''
        );
        """
    )
    await db.execute(
        """
        INSERT INTO finance_annual_statement
          (year, statement_type, source_label, source_file, confidence,
           income_total, business_expenses_total, preliminary_result, notes)
        VALUES
          (2024, 'euer', 'Gewinnermittlung 2024 Steuerberaterin',
           'Google Drive: Gewinnermittlung_2024_Steuerberaterin.pdf', 'high',
           96000.00, 71000.00, 25000.00,
           'Finale Gewinnermittlung 2024')
        """
    )
    await db.executemany(
        """
        INSERT INTO finance_data_source
          (id, source_type, source_label, source_file, drive_file_id,
           period_start, period_end, data_domain, confidence, import_status, notes)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                'src-drive-gewin-2024',
                'drive_pdf',
                'Gewinnermittlung 2024 Steuerberaterin',
                'Gewinnermittlung_2024_Steuerberaterin.pdf',
                'muster-datei-003',
                '2024-01-01',
                '2024-12-31',
                'annual_statement',
                'high',
                'imported',
                'Steuerlicher Gewinn 25.000,00 EUR.',
            ),
            (
                'src-drive-gewst-2024',
                'drive_pdf',
                'Gewerbesteuer 2024',
                'Gewerbesteuer 2024.pdf',
                'muster-datei-001',
                '2024-01-01',
                '2024-12-31',
                'total_tax',
                'high',
                'imported',
                'Gewerbesteuerschuld 3.400 EUR.',
            ),
            (
                'src-drive-ust-bescheid-2024',
                'drive_pdf',
                'Umsatzsteuerbescheid 2024',
                'Demo_Umsatzsteuerbescheid.pdf',
                'muster-datei-002',
                '2024-01-01',
                '2024-12-31',
                'vat',
                'medium',
                'needs_ocr',
                'OCR/Raw-PDF-Extraktion erforderlich.',
            ),
            (
                'src-drive-susa-2024-12-vat',
                'drive_csv',
                'SuSa 12/2024 USt-Konten',
                'Summen- und Saldenliste 12:24.csv',
                '',
                '2024-12-01',
                '2024-12-31',
                'vat',
                'medium',
                'ready',
                'Abgleichsquelle fuer USt-Konten.',
            ),
            (
                'src-drive-lexoffice-all-2026-06',
                'drive_csv',
                'Lexoffice Export alle Belege',
                'Exporte/export (Alle).csv',
                'muster-datei-004',
                '2025-01-01',
                '2026-06-12',
                'receipts',
                'medium',
                'ready',
                'Nicht fuer 2024 relevant.',
            ),
        ],
    )
    await db.commit()

    summary = await get_finance_cockpit_summary(year=2024, db=db)
    source_ids = {source.id for source in summary.data_sources}

    assert summary.annual_statement is not None
    assert summary.annual_statement.income_total == 96000.0
    assert summary.annual_statement.business_expenses_total == 71000.00
    assert summary.annual_statement.preliminary_result == 25000.00
    assert 'src-drive-gewin-2024' in source_ids
    assert 'src-drive-gewst-2024' in source_ids
    assert 'src-drive-ust-bescheid-2024' in source_ids
    assert 'src-drive-susa-2024-12-vat' in source_ids
    assert 'src-drive-lexoffice-all-2026-06' not in source_ids
    assert any('EÜR bestätigt: Gewinnermittlung 2024 Steuerberaterin (high).' in note for note in summary.data_notes)
    assert not any('EÜR vorläufig' in note for note in summary.data_notes)
    assert any('Quellenregister: 2 importiert, 1 bereit, 1 brauchen Prüfung/OCR' in note for note in summary.data_notes)
    assert any(
        'Prüfquellen im Register: Umsatzsteuerbescheid 2024 (vat/needs_ocr)' in note
        for note in summary.data_notes
    )
    assert any(
        'Bereite Abgleichsquellen im Register: SuSa 12/2024 USt-Konten (vat/ready)' in note
        for note in summary.data_notes
    )

    await db.close()


@pytest.mark.asyncio
async def test_private_fixed_cost_source_status_is_validated_against_budget_plan():
    db = await _setup_db()
    await db.execute("ALTER TABLE vendor ADD COLUMN biz_share REAL NOT NULL DEFAULT 1.0")
    await db.executescript(
        """
        CREATE TABLE product (
          id TEXT PRIMARY KEY,
          name TEXT NOT NULL,
          sku TEXT
        );
        CREATE TABLE belegtransaktion (
          id TEXT PRIMARY KEY,
          type TEXT NOT NULL,
          date TEXT NOT NULL,
          month INTEGER NOT NULL,
          year INTEGER NOT NULL,
          brutto REAL,
          netto REAL,
          ust_amount REAL,
          source TEXT NOT NULL,
          external_id TEXT,
          is_cancelled INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE belegtransaktion_position (
          id TEXT PRIMARY KEY,
          belegtransaktion_id TEXT NOT NULL,
          product_id TEXT,
          position_nr INTEGER NOT NULL DEFAULT 1,
          description TEXT NOT NULL,
          quantity REAL NOT NULL DEFAULT 1,
          total_netto REAL,
          total_brutto REAL
        );
        CREATE TABLE finance_data_source (
          id TEXT PRIMARY KEY,
          source_type TEXT NOT NULL,
          source_label TEXT NOT NULL,
          source_file TEXT NOT NULL DEFAULT '',
          drive_file_id TEXT NOT NULL DEFAULT '',
          period_start TEXT,
          period_end TEXT,
          data_domain TEXT NOT NULL,
          confidence TEXT NOT NULL,
          import_status TEXT NOT NULL,
          notes TEXT NOT NULL DEFAULT ''
        );
        INSERT INTO finance_data_source
          (id, source_type, source_label, source_file, drive_file_id,
           period_start, period_end, data_domain, confidence, import_status, notes)
        VALUES
          ('src-manual-private-fixed-costs', 'manual', 'Private Fixkosten Budgetplaner',
           'Live-DB: budget_item + budget_setting + KV/PV-Formel', '',
           '2023-01-01', '2026-12-31', 'private_fixed_costs', 'high', 'imported',
           'Nutzer-Planbasis fuer private Fixkosten.');
        """
    )
    await db.commit()

    missing_budget_summary = await get_finance_cockpit_summary(year=2026, db=db)
    missing_private_source = next(
        source for source in missing_budget_summary.data_sources
        if source.id == 'src-manual-private-fixed-costs'
    )

    assert missing_private_source.import_status == 'needs_review'
    assert missing_private_source.confidence == 'low'
    assert 'budget_item fehlt' in missing_private_source.notes
    assert any('Private Fixkosten Budgetplaner (private_fixed_costs/needs_review)' in note for note in missing_budget_summary.data_notes)

    await db.executescript(
        """
        CREATE TABLE budget_item (
          id TEXT PRIMARY KEY,
          label TEXT NOT NULL,
          amount INTEGER NOT NULL DEFAULT 0,
          position INTEGER NOT NULL DEFAULT 0,
          created_at TEXT NOT NULL DEFAULT (datetime('now')),
          updated_at TEXT
        );
        CREATE TABLE budget_setting (
          id TEXT PRIMARY KEY NOT NULL CHECK (id = 'default'),
          manual_income INTEGER,
          created_at TEXT NOT NULL DEFAULT (datetime('now')),
          updated_at TEXT
        );
        INSERT INTO budget_item (id, label, amount, position) VALUES
          ('bi-plan-miete', 'Miete / Wohnen', 1100, 0),
          ('bi-plan-lebensmittel', 'Lebensmittel', 500, 1);
        INSERT INTO budget_setting (id, manual_income) VALUES ('default', 5200);
        """
    )
    await db.commit()

    confirmed_budget_summary = await get_finance_cockpit_summary(year=2026, db=db)
    confirmed_private_source = next(
        source for source in confirmed_budget_summary.data_sources
        if source.id == 'src-manual-private-fixed-costs'
    )

    assert confirmed_private_source.import_status == 'imported'
    assert confirmed_private_source.confidence == 'high'
    assert '2 positive private Planposten' in confirmed_private_source.notes
    assert 'manual_income 5200.00 EUR' in confirmed_private_source.notes
    assert any('Quellenregister: 1 importiert, 0 bereit, 0 brauchen Prüfung/OCR' in note for note in confirmed_budget_summary.data_notes)

    await db.close()


@pytest.mark.asyncio
async def test_finance_cockpit_summary_uses_imported_account_balance_and_rolls_forward(monkeypatch, tmp_path):
    import json
    rules = tmp_path / 'operator-rules.json'
    rules.write_text(json.dumps({'other_account_markers': ['000_0000000_01']}))
    monkeypatch.setenv('FYNESTRA_RULES_FILE', str(rules))
    db = await _setup_db()
    await db.executescript("""
        CREATE TABLE company_profile (iban TEXT, inhaber TEXT);
        INSERT INTO company_profile (iban) VALUES ('DE89370400440532013000');
    """)
    await db.execute("ALTER TABLE vendor ADD COLUMN biz_share REAL NOT NULL DEFAULT 1.0")
    await db.executescript(
        """
        CREATE TABLE product (
          id TEXT PRIMARY KEY,
          name TEXT NOT NULL,
          sku TEXT
        );
        CREATE TABLE belegtransaktion (
          id TEXT PRIMARY KEY,
          type TEXT NOT NULL,
          date TEXT NOT NULL,
          month INTEGER NOT NULL,
          year INTEGER NOT NULL,
          brutto REAL,
          netto REAL,
          ust_amount REAL,
          source TEXT NOT NULL,
          external_id TEXT,
          is_cancelled INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE belegtransaktion_position (
          id TEXT PRIMARY KEY,
          belegtransaktion_id TEXT NOT NULL,
          product_id TEXT,
          position_nr INTEGER NOT NULL DEFAULT 1,
          description TEXT NOT NULL,
          quantity REAL NOT NULL DEFAULT 1,
          total_netto REAL,
          total_brutto REAL
        );
        """
    )
    await db.execute(
        """
        CREATE TABLE finance_account_balance (
          id TEXT PRIMARY KEY,
          account_label TEXT NOT NULL,
          account_number TEXT NOT NULL DEFAULT '',
          iban TEXT NOT NULL DEFAULT '',
          currency TEXT NOT NULL DEFAULT 'EUR',
          period_start TEXT NOT NULL,
          period_end TEXT NOT NULL,
          balance_date TEXT NOT NULL,
          balance REAL NOT NULL,
          source_file TEXT NOT NULL,
          import_key TEXT NOT NULL UNIQUE,
          created_at TEXT NOT NULL DEFAULT (datetime('now'))
        )
        """
    )
    await db.execute(
        """
        CREATE TABLE finance_data_source (
          id TEXT PRIMARY KEY,
          source_type TEXT NOT NULL,
          source_label TEXT NOT NULL,
          source_file TEXT NOT NULL DEFAULT '',
          drive_file_id TEXT NOT NULL DEFAULT '',
          period_start TEXT,
          period_end TEXT,
          data_domain TEXT NOT NULL,
          confidence TEXT NOT NULL,
          import_status TEXT NOT NULL,
          notes TEXT NOT NULL DEFAULT ''
        )
        """
    )
    await db.execute(
        """
        INSERT INTO finance_account_balance
          (id, account_label, account_number, iban, currency, period_start, period_end,
           balance_date, balance, source_file, import_key)
        VALUES
          ('bal-2025', 'FYRST BASE', '000 0000000 00', 'DE89370400440532013000', 'EUR',
           '2025-01-01', '2025-12-31', '2025-12-31', 12000.00, 'konto-2025.csv',
           'balance:DE89370400440532013000:2025')
        """
    )
    await db.executemany(
        """
        INSERT INTO bank_transaction
          (id, date, month, year, counterparty, purpose, amount, status, source_file, direction)
        VALUES (?, ?, ?, 2026, ?, ?, ?, 'unmatched', 'datev.csv', ?)
        """,
        [
            ('bt-in-2026', '2026-01-02', 1, 'Kunde', 'Shop Auszahlung', 1000.0, 'inflow'),
            ('bt-out-2026', '2026-01-03', 1, 'Vendor', 'Ausgabe', 250.0, 'outflow'),
            (
                'bt-old-subaccount',
                '2026-01-04',
                1,
                'FYRST Unterkonto',
                'Historische Unterkonto-Bewegung',
                9999.0,
                'outflow',
            ),
        ],
    )
    await db.execute(
        """
        UPDATE bank_transaction
        SET source_file = 'Kontoumsaetze_000_0000000_01_20260104.csv'
        WHERE id = 'bt-old-subaccount'
        """
    )
    await db.execute(
        """
        INSERT INTO finance_data_source
          (id, source_type, source_label, source_file, drive_file_id,
           period_start, period_end, data_domain, confidence, import_status, notes)
        VALUES
          ('src-missing-tax-reserve-account', 'manual',
           'Aktuelles Steuer-Ruecklagenkonto fehlt',
           'finance-cockpit-data-audit-2026-06-21.md', '',
           '2025-01-15', '2026-12-31', 'account_balance', 'low', 'blocked',
           'Kein aktuelles Steuer-Ruecklagenkonto verknuepft.'),
          ('src-bank-2026', 'bank_csv',
           'DATEV Bankbewegungen 2026',
           'datev.csv', '', '2026-01-01', '2026-12-31',
           'bank_transactions', 'high', 'imported',
           'Bankbewegungen 2026 als Rollforward-Quelle registriert.')
        """
    )
    await db.commit()

    summary = await get_finance_cockpit_summary(year=2026, db=db)

    assert summary.current_balance_available is True
    assert summary.current_balance == 12750.00
    assert summary.current_balance_as_of == '2026-01-03'
    assert summary.current_balance_source == 'konto-2025.csv'
    assert summary.current_balance_basis == 'Kontoauszug 2025-12-31 plus Bankbewegungen bis 2026-01-03'
    accounts = {account.role: account for account in summary.account_balances}
    assert accounts['main'].label == 'Hauptkonto'
    assert accounts['main'].balance == 12750.00
    assert accounts['main'].status == 'derived'
    assert accounts['main'].confidence == 'medium'
    assert accounts['tax_reserve'].label == 'Steuer-Rücklagenkonto'
    assert accounts['tax_reserve'].balance is None
    assert accounts['tax_reserve'].status == 'missing'
    assert 'Quelle fehlt' in accounts['tax_reserve'].note
    assert any('Saldo aus Kontoauszug 2025-12-31 plus Bankbewegungen bis 2026-01-03' in note for note in summary.data_notes)
    assert any('Quellenregister: 1 importiert, 0 bereit, 0 brauchen Prüfung/OCR, 1 blockiert.' in note for note in summary.data_notes)
    assert any('Aktuelles Steuer-Ruecklagenkonto fehlt (account_balance/blocked)' in note for note in summary.data_notes)

    await db.close()


@pytest.mark.asyncio
async def test_finance_cockpit_rollforward_balance_is_review_when_bank_source_is_missing():
    db = await _setup_db()
    await db.executescript("""
        CREATE TABLE company_profile (iban TEXT, inhaber TEXT);
        INSERT INTO company_profile (iban) VALUES ('DE89370400440532013000');
    """)
    await db.executescript(
        """
        CREATE TABLE finance_account_balance (
          id TEXT PRIMARY KEY,
          account_label TEXT NOT NULL,
          account_number TEXT NOT NULL DEFAULT '',
          iban TEXT NOT NULL DEFAULT '',
          currency TEXT NOT NULL DEFAULT 'EUR',
          period_start TEXT NOT NULL,
          period_end TEXT NOT NULL,
          balance_date TEXT NOT NULL,
          balance REAL NOT NULL,
          source_file TEXT NOT NULL,
          import_key TEXT NOT NULL UNIQUE,
          created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        CREATE TABLE finance_data_source (
          id TEXT PRIMARY KEY,
          source_type TEXT NOT NULL,
          source_label TEXT NOT NULL,
          source_file TEXT NOT NULL DEFAULT '',
          drive_file_id TEXT NOT NULL DEFAULT '',
          period_start TEXT,
          period_end TEXT,
          data_domain TEXT NOT NULL,
          confidence TEXT NOT NULL,
          import_status TEXT NOT NULL,
          notes TEXT NOT NULL DEFAULT ''
        );
        """
    )
    await db.execute(
        """
        INSERT INTO finance_account_balance
          (id, account_label, account_number, iban, currency, period_start, period_end,
           balance_date, balance, source_file, import_key)
        VALUES
          ('bal-2025', 'FYRST BASE', '000 0000000 00', 'DE89370400440532013000', 'EUR',
           '2025-01-01', '2025-12-31', '2025-12-31', 12000.00, 'konto-2025.csv',
           'balance:DE89370400440532013000:2025')
        """
    )
    await db.executemany(
        """
        INSERT INTO bank_transaction
          (id, date, month, year, counterparty, purpose, amount, status, source_file, direction)
        VALUES (?, ?, ?, 2026, ?, ?, ?, 'unmatched', 'datev.csv', ?)
        """,
        [
            ('bt-in-2026', '2026-01-02', 1, 'Kunde', 'Shop Auszahlung', 1000.0, 'inflow'),
            ('bt-out-2026', '2026-01-03', 1, 'Vendor', 'Ausgabe', 250.0, 'outflow'),
        ],
    )
    await db.commit()

    summary = await get_finance_cockpit_summary(year=2026, db=db)
    main = next(account for account in summary.account_balances if account.role == 'main')

    assert summary.current_balance == 12750.00
    assert main.status == 'source_gap'
    assert main.confidence == 'low'
    assert 'Bankbewegungsquelle fehlt im Quellenregister' in main.note
    assert any('Bankbewegungen ohne Quellenregister' in note for note in summary.data_notes)

    await db.close()


@pytest.mark.asyncio
async def test_finance_cockpit_summary_marks_user_confirmed_rollforward_balance():
    db = await _setup_db()
    await db.executescript("""
        CREATE TABLE company_profile (iban TEXT, inhaber TEXT);
        INSERT INTO company_profile (iban) VALUES ('DE89370400440532013000');
    """)
    await db.execute("ALTER TABLE vendor ADD COLUMN biz_share REAL NOT NULL DEFAULT 1.0")
    await db.executescript(
        """
        CREATE TABLE product (
          id TEXT PRIMARY KEY,
          name TEXT NOT NULL,
          sku TEXT
        );
        CREATE TABLE belegtransaktion (
          id TEXT PRIMARY KEY,
          type TEXT NOT NULL,
          date TEXT NOT NULL,
          month INTEGER NOT NULL,
          year INTEGER NOT NULL,
          brutto REAL,
          netto REAL,
          ust_amount REAL,
          source TEXT NOT NULL,
          external_id TEXT,
          is_cancelled INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE belegtransaktion_position (
          id TEXT PRIMARY KEY,
          belegtransaktion_id TEXT NOT NULL,
          product_id TEXT,
          position_nr INTEGER NOT NULL DEFAULT 1,
          description TEXT NOT NULL,
          quantity REAL NOT NULL DEFAULT 1,
          total_netto REAL,
          total_brutto REAL
        );
        CREATE TABLE finance_account_balance (
          id TEXT PRIMARY KEY,
          account_label TEXT NOT NULL,
          account_number TEXT NOT NULL DEFAULT '',
          iban TEXT NOT NULL DEFAULT '',
          currency TEXT NOT NULL DEFAULT 'EUR',
          period_start TEXT NOT NULL,
          period_end TEXT NOT NULL,
          balance_date TEXT NOT NULL,
          balance REAL NOT NULL,
          source_file TEXT NOT NULL,
          import_key TEXT NOT NULL UNIQUE,
          created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        CREATE TABLE finance_data_source (
          id TEXT PRIMARY KEY,
          source_type TEXT NOT NULL,
          source_label TEXT NOT NULL,
          source_file TEXT NOT NULL DEFAULT '',
          drive_file_id TEXT NOT NULL DEFAULT '',
          period_start TEXT,
          period_end TEXT,
          data_domain TEXT NOT NULL,
          confidence TEXT NOT NULL,
          import_status TEXT NOT NULL,
          notes TEXT NOT NULL DEFAULT ''
        );
        """
    )
    await db.execute(
        """
        INSERT INTO finance_account_balance
          (id, account_label, account_number, iban, currency, period_start, period_end,
           balance_date, balance, source_file, import_key)
        VALUES
          ('bal-2026-04', 'FYRST BASE', '000 0000000 00', 'DE89370400440532013000', 'EUR',
           '2026-04-01', '2026-04-30', '2026-04-30', 18000.00, 'konto-2026-04.pdf',
           'balance:DE89370400440532013000:2026-04')
        """
    )
    await db.executemany(
        """
        INSERT INTO bank_transaction
          (id, date, month, year, counterparty, purpose, amount, status, source_file, direction)
        VALUES (?, ?, ?, 2026, ?, ?, ?, 'unmatched', 'datev.csv', ?)
        """,
        [
            ('bt-in-2026', '2026-06-09', 6, 'Kunde', 'Shop Auszahlung', 1000.0, 'inflow'),
            ('bt-out-2026', '2026-06-09', 6, 'Finanzamt', 'USt Q1', 4200.00, 'outflow'),
        ],
    )
    await db.execute(
        """
        INSERT INTO finance_data_source
          (id, source_type, source_label, source_file, drive_file_id,
           period_start, period_end, data_domain, confidence, import_status, notes)
        VALUES
          ('src-user-confirmed-fyrst-2026-06-09', 'manual',
           'Nutzerbestätigung FYRST Saldo 19.06.2026',
           'Chat-Bestaetigung', '', '2026-06-09', '2026-06-09',
           'account_balance', 'high', 'imported',
           'Saldo 14.800,00 EUR nutzerbestaetigt.')
        """
    )
    await db.commit()

    summary = await get_finance_cockpit_summary(year=2026, db=db)
    accounts = {account.role: account for account in summary.account_balances}

    assert summary.current_balance == 14800.00
    assert summary.current_balance_as_of == '2026-06-09'
    assert accounts['main'].status == 'user_confirmed'
    assert accounts['main'].confidence == 'high'
    assert 'nutzerbestätigt' in accounts['main'].note
    assert any('Aktueller Saldo ist nutzerbestätigt' in note for note in summary.data_notes)

    await db.close()


@pytest.mark.asyncio
async def test_finance_cockpit_summary_marks_closed_subaccount_not_active_reserve():
    db = await _setup_db()
    await db.executescript("""
        CREATE TABLE company_profile (iban TEXT, inhaber TEXT);
        INSERT INTO company_profile (iban) VALUES ('DE89370400440532013000');
    """)
    await db.execute("ALTER TABLE vendor ADD COLUMN biz_share REAL NOT NULL DEFAULT 1.0")
    await db.executescript(
        """
        CREATE TABLE product (
          id TEXT PRIMARY KEY,
          name TEXT NOT NULL,
          sku TEXT
        );
        CREATE TABLE belegtransaktion (
          id TEXT PRIMARY KEY,
          type TEXT NOT NULL,
          date TEXT NOT NULL,
          month INTEGER NOT NULL,
          year INTEGER NOT NULL,
          brutto REAL,
          netto REAL,
          ust_amount REAL,
          source TEXT NOT NULL,
          external_id TEXT,
          is_cancelled INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE belegtransaktion_position (
          id TEXT PRIMARY KEY,
          belegtransaktion_id TEXT NOT NULL,
          product_id TEXT,
          position_nr INTEGER NOT NULL DEFAULT 1,
          description TEXT NOT NULL,
          quantity REAL NOT NULL DEFAULT 1,
          total_netto REAL,
          total_brutto REAL
        );
        CREATE TABLE finance_account_balance (
          id TEXT PRIMARY KEY,
          account_label TEXT NOT NULL,
          account_number TEXT NOT NULL DEFAULT '',
          iban TEXT NOT NULL DEFAULT '',
          currency TEXT NOT NULL DEFAULT 'EUR',
          period_start TEXT NOT NULL,
          period_end TEXT NOT NULL,
          balance_date TEXT NOT NULL,
          balance REAL NOT NULL,
          source_file TEXT NOT NULL,
          import_key TEXT NOT NULL UNIQUE,
          created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        """
    )
    await db.executemany(
        """
        INSERT INTO finance_account_balance
          (id, account_label, account_number, iban, currency, period_start, period_end,
           balance_date, balance, source_file, import_key)
        VALUES (?, ?, ?, ?, 'EUR', ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                'bal-main-2026',
                'FYRST BASE',
                '000 0000000 00',
                'DE89370400440532013000',
                '2026-04-01',
                '2026-04-30',
                '2026-04-30',
                18000.00,
                'konto-2026-04.pdf',
                'balance:main:2026-04',
            ),
            (
                'bal-sub-closed',
                'FYRST Unterkonto (geschlossen)',
                '000 0000000 01',
                'DE79000000000000000002',
                '2025-01-01',
                '2025-01-14',
                '2025-01-14',
                0.0,
                'konto-unterkonto-closed.pdf',
                'balance:sub:closed',
            ),
        ],
    )
    await db.commit()

    summary = await get_finance_cockpit_summary(year=2026, db=db)
    accounts = {account.role: account for account in summary.account_balances}

    assert accounts['tax_reserve'].label == 'FYRST Unterkonto (geschlossen)'
    assert accounts['tax_reserve'].balance is None
    assert accounts['tax_reserve'].status == 'closed'
    assert accounts['tax_reserve'].confidence == 'high'
    assert 'Kein aktuelles Steuer-Rücklagenkonto' in accounts['tax_reserve'].note
    assert any('FYRST Unterkonto (geschlossen)' in note for note in summary.data_notes)

    await db.close()


@pytest.mark.asyncio
async def test_finance_cockpit_summary_marks_stale_reserve_balance_unknown():
    db = await _setup_db()
    await db.executescript("""
        CREATE TABLE company_profile (iban TEXT, inhaber TEXT);
        INSERT INTO company_profile (iban) VALUES ('DE89370400440532013000');
    """)
    await db.execute("ALTER TABLE vendor ADD COLUMN biz_share REAL NOT NULL DEFAULT 1.0")
    await db.executescript(
        """
        CREATE TABLE product (
          id TEXT PRIMARY KEY,
          name TEXT NOT NULL,
          sku TEXT
        );
        CREATE TABLE belegtransaktion (
          id TEXT PRIMARY KEY,
          type TEXT NOT NULL,
          date TEXT NOT NULL,
          month INTEGER NOT NULL,
          year INTEGER NOT NULL,
          brutto REAL,
          netto REAL,
          ust_amount REAL,
          source TEXT NOT NULL,
          external_id TEXT,
          is_cancelled INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE belegtransaktion_position (
          id TEXT PRIMARY KEY,
          belegtransaktion_id TEXT NOT NULL,
          product_id TEXT,
          position_nr INTEGER NOT NULL DEFAULT 1,
          description TEXT NOT NULL,
          quantity REAL NOT NULL DEFAULT 1,
          total_netto REAL,
          total_brutto REAL
        );
        CREATE TABLE finance_account_balance (
          id TEXT PRIMARY KEY,
          account_label TEXT NOT NULL,
          account_number TEXT NOT NULL DEFAULT '',
          iban TEXT NOT NULL DEFAULT '',
          currency TEXT NOT NULL DEFAULT 'EUR',
          period_start TEXT NOT NULL,
          period_end TEXT NOT NULL,
          balance_date TEXT NOT NULL,
          balance REAL NOT NULL,
          source_file TEXT NOT NULL,
          import_key TEXT NOT NULL UNIQUE,
          created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        """
    )
    await db.executemany(
        """
        INSERT INTO finance_account_balance
          (id, account_label, account_number, iban, currency, period_start, period_end,
           balance_date, balance, source_file, import_key)
        VALUES (?, ?, ?, ?, 'EUR', ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                'bal-main-2026',
                'FYRST BASE',
                '000 0000000 00',
                'DE89370400440532013000',
                '2026-04-01',
                '2026-04-30',
                '2026-04-30',
                18000.00,
                'konto-2026-04.pdf',
                'balance:main:2026-04-stale-reserve',
            ),
            (
                'bal-tax-reserve-2025',
                'Steuer-Rücklagenkonto',
                '000 0000000 02',
                'DE52000000000000000003',
                '2025-01-01',
                '2025-12-31',
                '2025-12-31',
                18000.0,
                'steuer-ruecklage-2025.csv',
                'balance:tax-reserve:2025',
            ),
        ],
    )
    await db.commit()

    summary = await get_finance_cockpit_summary(year=2026, db=db)
    accounts = {account.role: account for account in summary.account_balances}

    assert accounts['tax_reserve'].label == 'Steuer-Rücklagenkonto'
    assert accounts['tax_reserve'].balance is None
    assert accounts['tax_reserve'].status == 'stale'
    assert accounts['tax_reserve'].confidence == 'medium'
    assert 'fehlt ein aktueller Kontoauszug' in accounts['tax_reserve'].note
    assert any('Steuer-Rücklagenkonto' in note and 'aktueller Kontoauszug' in note for note in summary.data_notes)

    await db.close()


@pytest.mark.asyncio
@pytest.mark.parametrize('profil_iban, erwartete_id', [('', 'haupt'), ('DE00000000000000000001', 'haupt'), ('DE00000000000000000002', 'profil')])
async def test_hauptkonto_fallback_bei_fehlender_iban_zeile(profil_iban, erwartete_id):
    from app.repositories.finance_cockpit_repo import _fetch_latest_account_balance, _fetch_latest_reserve_account_balance
    async with aiosqlite.connect(':memory:') as db:
        db.row_factory = aiosqlite.Row
        await db.executescript('''
            CREATE TABLE company_profile (iban TEXT);
            CREATE TABLE finance_account_balance (id TEXT, iban TEXT, account_label TEXT,
                period_end TEXT, balance_date TEXT, created_at TEXT);
            INSERT INTO finance_account_balance VALUES
                ('haupt', '', 'Hauptkonto Steuern', '2028-12-31', '2028-12-31', '2028-12-31'),
                ('profil', 'DE00000000000000000002', 'Geschäftskonto', '2028-10-31', '2028-10-31', '2028-10-31'),
                ('reserve', '', 'Rücklagen', '2028-11-30', '2028-11-30', '2028-11-30');
        ''')
        await db.execute('INSERT INTO company_profile VALUES (?)', (profil_iban,))
        assert (await _fetch_latest_account_balance(db, 2028))['id'] == erwartete_id
        reserve = await _fetch_latest_reserve_account_balance(db, 2028)
        assert reserve['id'] != erwartete_id
