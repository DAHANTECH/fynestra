import aiosqlite
import pytest

from app.repositories.tax_report_repo import (
    fetch_ausgang_luecke,
    fetch_belegliste,
    fetch_period_beleg_files,
    fetch_vorsteuer_belegliste,
)


async def _setup_db() -> aiosqlite.Connection:
    db = await aiosqlite.connect(':memory:')
    await db.executescript(
        """
        CREATE TABLE tax_rate (
          id TEXT PRIMARY KEY,
          valid_from TEXT NOT NULL,
          treatment TEXT,
          rate REAL,
          ustva_kz_base TEXT,
          ustva_kz_vorsteuer TEXT
        );
        CREATE TABLE category (
          id TEXT PRIMARY KEY,
          name TEXT NOT NULL,
          cost_type TEXT NOT NULL
        );
        CREATE TABLE account (
          id TEXT PRIMARY KEY,
          account_number TEXT NOT NULL,
          name TEXT NOT NULL,
          type TEXT NOT NULL,
          skr_variant TEXT NOT NULL,
          is_active INTEGER NOT NULL DEFAULT 1
        );
        CREATE TABLE category_account_map (
          id TEXT PRIMARY KEY,
          category_id TEXT NOT NULL,
          account_id TEXT NOT NULL,
          ustva_kz TEXT,
          is_default INTEGER NOT NULL DEFAULT 1
        );
        CREATE TABLE vendor (
          id TEXT PRIMARY KEY,
          name TEXT,
          land TEXT,
          biz_share REAL,
          category_id TEXT
        );
        CREATE TABLE customer (
          id TEXT PRIMARY KEY,
          name TEXT,
          land TEXT,
          ust_idnr TEXT
        );
        CREATE TABLE belegtransaktion (
          id TEXT PRIMARY KEY,
          date TEXT NOT NULL,
          type TEXT NOT NULL,
          is_cancelled INTEGER NOT NULL DEFAULT 0,
          tax_rate_id TEXT,
          vendor_id TEXT,
          customer_id TEXT,
          invoice_number TEXT,
          netto REAL,
          brutto REAL,
          ust_amount REAL,
          ust_rate REAL,
          beleg_path TEXT,
          external_id TEXT,
          source TEXT,
          shipment_origin TEXT,
          shipment_origin_state TEXT,
          billing_land TEXT,
          description TEXT
        );
        CREATE TABLE vat_entry (
          id TEXT PRIMARY KEY,
          belegtransaktion_id TEXT NOT NULL,
          role TEXT NOT NULL,
          jurisdiction TEXT NOT NULL
        );
        """
    )
    await db.execute("INSERT INTO tax_rate (id, valid_from) VALUES ('tr-de-19', '2021-01-01')")
    await db.executemany(
        "INSERT INTO customer (id, name, land, ust_idnr) VALUES (?, ?, ?, ?)",
        [
            ('cust-at', 'AT Customer', 'AT', None),
            ('cust-dk', 'DK Customer', 'DK', None),
            ('cust-dk-b2b', 'DK B2B Customer', 'DK', 'DK12345678'),
            ('cust-de', 'DE Customer', 'DE', None),
            ('cust-ch', 'CH Customer', 'CH', None),
        ],
    )
    await db.commit()
    return db


@pytest.mark.asyncio
async def test_beleglisten_emit_datev_fields_without_guessing_and_only_skr04_accounts():
    db = await _setup_db()
    await db.execute(
        """
        UPDATE tax_rate
        SET treatment = 'inland_regelsatz',
            rate = 0.19,
            ustva_kz_base = '81'
        WHERE id = 'tr-de-19'
        """
    )
    await db.executemany(
        "INSERT INTO category (id, name, cost_type) VALUES (?, ?, 'BETRIEBSAUSG')",
        [
            ('cat-skr04', 'Bürobedarf',),
            ('cat-skr03', 'SKR03 Test',),
        ],
    )
    await db.executemany(
        """
        INSERT INTO account (id, account_number, name, type, skr_variant, is_active)
        VALUES (?, ?, ?, 'aufwand', ?, 1)
        """,
        [
            ('acc-skr04', '6815', 'Bürobedarf', 'SKR04'),
            ('acc-skr03', '4980', 'SKR03 Testkonto', 'SKR03'),
        ],
    )
    await db.executemany(
        """
        INSERT INTO category_account_map (id, category_id, account_id, ustva_kz, is_default)
        VALUES (?, ?, ?, '66', 1)
        """,
        [
            ('cam-skr04', 'cat-skr04', 'acc-skr04'),
            ('cam-skr03', 'cat-skr03', 'acc-skr03'),
        ],
    )
    await db.executemany(
        """
        INSERT INTO vendor (id, name, land, biz_share, category_id)
        VALUES (?, ?, 'DE', 1.0, ?)
        """,
        [
            ('v-skr04', 'SKR04 Lieferant', 'cat-skr04'),
            ('v-skr03', 'SKR03 Lieferant', 'cat-skr03'),
        ],
    )
    await db.executemany(
        """
        INSERT INTO belegtransaktion
          (id, date, type, is_cancelled, tax_rate_id, vendor_id, customer_id, invoice_number,
           netto, brutto, ust_amount, ust_rate, source, shipment_origin, description)
        VALUES (?, ?, ?, 0, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            ('income-1', '2026-01-05', 'income', 'tr-de-19', None, 'cust-de', 'AR-1',
             100.0, 119.0, 19.0, 0.19, 'woocommerce', 'DE', 'Ausgangsrechnung'),
            ('expense-skr04', '2026-01-06', 'expense', None, 'v-skr04', None, 'ER-1',
             100.0, 119.0, 19.0, 0.19, 'datev_import', None, 'Eingangsrechnung SKR04'),
            ('expense-skr03', '2026-01-07', 'expense', None, 'v-skr03', None, 'ER-2',
             100.0, 119.0, 19.0, 0.19, 'datev_import', None, 'Eingangsrechnung SKR03'),
        ],
    )
    await db.commit()

    ausgang = await fetch_belegliste(db, ('2026-01-01', '2026-02-01'))
    vorsteuer = await fetch_vorsteuer_belegliste(db, ('2026-01-01', '2026-02-01'))

    assert ausgang['belege'][0]['datev_konto'] is None
    assert ausgang['belege'][0]['datev_konto_name'] is None
    assert ausgang['belege'][0]['datev_gegenkonto'] is None
    assert ausgang['belege'][0]['datev_bu_schluessel'] is None
    assert ausgang['belege'][0]['datev_kontierungsstatus'] == (
        'Erlöskonto/Gegenkonto nicht aus Steuerpaket ableitbar'
    )

    by_id = {b['id']: b for b in vorsteuer['belege']}
    assert by_id['expense-skr04']['datev_konto'] == '6815'
    assert by_id['expense-skr04']['datev_konto_name'] == 'Bürobedarf'
    assert by_id['expense-skr04']['datev_kontierungsstatus'] == (
        'Sachkonto aus SKR04-Kategorie-Mapping'
    )
    assert by_id['expense-skr03']['datev_konto'] is None
    assert by_id['expense-skr03']['datev_konto_name'] is None
    assert by_id['expense-skr03']['datev_kontierungsstatus'] == (
        'Kein SKR04-Kategorie-Konto-Mapping'
    )

    await db.close()


@pytest.mark.asyncio
async def test_ausgang_luecke_ignores_foreign_ledger_and_zero_amount_but_keeps_material_eu_rows():
    db = await _setup_db()
    await db.executemany(
        """
        INSERT INTO belegtransaktion
          (id, date, type, is_cancelled, tax_rate_id, customer_id, netto, brutto, ust_amount, ust_rate)
        VALUES (?, ?, 'income', 0, NULL, ?, ?, ?, ?, ?)
        """,
        [
            ('at-ledger', '2026-01-10', 'cust-at', 1000.0, 1200.0, 200.0, 0.20),
            ('zero-manual', '2026-06-08', 'cust-dk', 0.0, 0.0, 0.0, 0.19),
            ('real-open-eu', '2026-06-09', 'cust-dk', 100.0, 119.0, 19.0, 0.19),
            ('unknown-eu', '2026-06-09', 'cust-dk', None, 119.0, 19.0, 0.19),
            ('unknown-eu-zero', '2026-06-09', 'cust-dk', None, 119.0, 0.0, 0.0),
            ('real-open-eu-b2b', '2026-06-09', 'cust-dk-b2b', 200.0, 200.0, 0.0, 0.0),
            ('real-open-de', '2026-06-10', 'cust-de', 100.0, 119.0, 19.0, 0.19),
            ('unknown-de', '2026-06-10', 'cust-de', None, 119.0, 19.0, 0.19),
            ('unknown-land-zero', '2026-06-10', None, None, 119.0, 0.0, 0.0),
            ('export-open-ch', '2026-06-10', 'cust-ch', 250.0, 250.0, 0.0, 0.0),
        ],
    )
    await db.execute(
        """
        INSERT INTO vat_entry (id, belegtransaktion_id, role, jurisdiction)
        VALUES ('ve-at-ledger', 'at-ledger', 'output', 'AT')
        """
    )
    await db.commit()

    result = await fetch_ausgang_luecke(db, ('2026-01-01', '2026-07-01'))

    assert result['aktuell']['count'] == 7
    assert result['aktuell']['netto'] == 650.0
    assert result['aktuell']['ust'] == 38.0
    assert result['aktuell']['betrag_unbekannt'] == {'count': 3, 'brutto': 357.0}
    assert result['aktuell']['by_muster'] == [
        {
            'key': 'eu',
            'label': 'EU-Umsaetze (Klaerung: B2B vs. B2C, OSS-Satz pruefen)',
            'count': 2,
            'netto': 300.0,
            'ust': 19.0,
        },
        {
            'key': 'drittland',
            'label': 'Drittland-Umsaetze (Klaerung: Ausfuhr vs. steuerpflichtig)',
            'count': 1,
            'netto': 250.0,
            'ust': 0.0,
        },
        {
            'key': 'de_regelsatz',
            'label': 'Inland 19 %/7 % - sollte klassifizierbar sein (Daten/Datum pruefen)',
            'count': 1,
            'netto': 100.0,
            'ust': 19.0,
        }
    ]

    await db.close()


@pytest.mark.asyncio
async def test_beleglisten_and_package_files_use_completed_paid_woocommerce_revenue_only():
    db = await _setup_db()
    await db.executescript(
        """
        ALTER TABLE belegtransaktion ADD COLUMN beleg_classification TEXT;
        CREATE TABLE customer_order_snapshot (
          external_order_id TEXT NOT NULL,
          source TEXT NOT NULL,
          status TEXT,
          paid INTEGER
        );
        """
    )
    await db.execute(
        """
        UPDATE tax_rate
        SET treatment = 'inland_regelsatz',
            rate = 0.19,
            ustva_kz_base = '81'
        WHERE id = 'tr-de-19'
        """
    )
    await db.executemany(
        """
        INSERT INTO customer_order_snapshot (external_order_id, source, status, paid)
        VALUES (?, 'woocommerce', ?, ?)
        """,
        [
            ('54625', 'completed', 1),
            ('54630', 'processing', 1),
        ],
    )
    await db.executemany(
        """
        INSERT INTO belegtransaktion
          (id, date, type, is_cancelled, tax_rate_id, customer_id, invoice_number,
           netto, brutto, ust_amount, source, external_id, beleg_classification, beleg_path)
        VALUES (?, ?, ?, 0, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            ('wc-completed', '2026-06-02', 'income', 'tr-de-19', 'cust-de', '910000022',
             250.00, 297.50, 47.50, 'woocommerce', '54625', 'rechnungsausgang', '/tmp/910000022.pdf'),
            ('wc-processing-zero', '2026-06-08', 'income', 'tr-de-19', 'cust-de', '910000023',
             0.0, 0.0, 0.0, 'woocommerce', '54630', 'rechnungsausgang', None),
            ('expense', '2026-06-03', 'expense', None, None, 'ER-1',
             100.0, 119.0, 19.0, 'lexoffice', 'expense-1', 'rechnungseingang', '/tmp/er-1.pdf'),
        ],
    )
    await db.commit()

    ausgang = await fetch_belegliste(db, ('2026-06-01', '2026-07-01'))
    package_files = await fetch_period_beleg_files(db, ('2026-06-01', '2026-07-01'))

    assert [b['invoice_number'] for b in ausgang['belege']] == ['910000022']
    assert {f['invoice_number'] for f in package_files} == {'910000022', 'ER-1'}
    assert '910000023' not in {f['invoice_number'] for f in package_files}

    await db.close()
