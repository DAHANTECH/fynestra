import json
import sqlite3

from app.services.steuerpaket_native.live_uva_classification import (
    collect_classification_actions,
)


def _setup_db() -> sqlite3.Connection:
    con = sqlite3.connect(':memory:')
    con.row_factory = sqlite3.Row
    con.executescript(
        """
        CREATE TABLE tax_rate (
          id TEXT PRIMARY KEY,
          treatment TEXT,
          country TEXT,
          rate REAL,
          valid_from TEXT NOT NULL,
          valid_to TEXT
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
          type TEXT NOT NULL,
          vendor_id TEXT,
          customer_id TEXT,
          date TEXT NOT NULL,
          month INTEGER,
          year INTEGER,
          invoice_number TEXT,
          brutto REAL,
          netto REAL,
          ust_amount REAL,
          ust_rate REAL,
          source TEXT,
          external_id TEXT,
          beleg_path TEXT,
          tax_rate_id TEXT,
          is_cancelled INTEGER NOT NULL DEFAULT 0,
          needs_review INTEGER NOT NULL DEFAULT 0,
          notes TEXT,
          shipment_origin TEXT,
          shipment_origin_state TEXT,
          billing_land TEXT
        );
        """
    )
    con.executemany(
        """
        INSERT INTO tax_rate (id, treatment, country, rate, valid_from, valid_to)
        VALUES (?, ?, ?, ?, '2021-01-01', NULL)
        """,
        [
            ('tr-de-19', 'inland_regelsatz', 'DE', 0.19),
            ('tr-de-13b-sonst', 'reverse_charge_13b', 'US', 0.19),
            ('tr-de-13b-eu', 'reverse_charge_13b', 'IE', 0.19),
            ('tr-oss-fr', 'oss', 'FR', 0.20),
        ],
    )
    con.executemany(
        'INSERT INTO vendor (id, name, land, biz_share, category_id) VALUES (?, ?, ?, 1, NULL)',
        [
            ('v-anthropic', 'Anthropic, PBC', 'US'),
            ('v-musterlieferant', 'Max Musterlieferant', 'DE'),
            ('v-office', 'Office GmbH', 'DE'),
            ('v-unknown', 'ABRECHNUNG KARTE 123', 'US'),
        ],
    )
    con.executemany(
        'INSERT INTO customer (id, name, land, ust_idnr) VALUES (?, ?, ?, ?)',
        [
            ('c-de', 'Kunde DE', 'DE', None),
            ('c-fr', 'Kunde FR', 'FR', None),
        ],
    )
    con.executemany(
        """
        INSERT INTO belegtransaktion
          (id, type, vendor_id, customer_id, date, month, year, invoice_number,
           brutto, netto, ust_amount, ust_rate, source, tax_rate_id, is_cancelled, needs_review, shipment_origin)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, 0, 0, ?)
        """,
        [
            ('expense-anthropic', 'expense', 'v-anthropic', None, '2026-02-10', 2, 2026, 'A-1',
             100.0, 100.0, 0.0, 0.0, 'vision', None),
            ('expense-musterlieferant', 'expense', 'v-musterlieferant', None, '2025-11-12', 11, 2025, 'TEST-1002',
             1190.0, 1000.00, 190.00, 0.19, 'lexoffice', None),
            ('expense-office', 'expense', 'v-office', None, '2025-11-10', 11, 2025, 'O-1',
             119.0, 100.0, 19.0, 0.19, 'lexoffice', None),
            ('expense-junk', 'expense', 'v-unknown', None, '2026-02-11', 2, 2026, 'J-1',
             100.0, 100.0, 0.0, 0.0, 'vision', None),
            ('income-de', 'income', None, 'c-de', '2025-11-20', 11, 2025, 'AR-1',
             119.0, 100.0, 19.0, 0.19, 'woocommerce', None),
            ('income-fr', 'income', None, 'c-fr', '2026-02-20', 2, 2026, 'AR-2',
             120.0, 100.0, 20.0, 0.20, 'woocommerce', 'DE'),
        ],
    )
    con.commit()
    return con


def test_live_uva_classification_only_sets_deterministic_actions(monkeypatch, tmp_path):
    rules = tmp_path / 'rules.json'
    rules.write_text(json.dumps({'vendor_countries': [
        ['Max Musterlieferant', 'AT', 'Betreiberbestätigter Lieferantensitz'],
    ]}))
    monkeypatch.setenv('FYNESTRA_RULES_FILE', str(rules))
    con = _setup_db()
    try:
        actions = collect_classification_actions(con, ('2025-Q4', '2026-Q1'))
    finally:
        con.close()

    by_target = {action.target_id: action for action in actions}

    assert by_target['v-musterlieferant'].action == 'set_vendor_land'
    assert by_target['v-musterlieferant'].new_value == 'AT'

    assert by_target['expense-musterlieferant'].action == 'mark_review'
    assert by_target['expense-musterlieferant'].rule == 'foreign_supplier_with_vat_amount'

    assert by_target['expense-anthropic'].action == 'set_tax_rate'
    assert by_target['expense-anthropic'].new_value == 'tr-de-13b-sonst'

    assert by_target['income-de'].new_value == 'tr-de-19'
    assert by_target['income-fr'].new_value == 'tr-oss-fr'

    assert 'expense-office' not in by_target
    assert 'expense-junk' not in by_target


def test_klassifikation_ohne_expliziten_zeitraum_bleibt_neutral():
    con = _setup_db()
    try:
        assert collect_classification_actions(con) == []
    finally:
        con.close()
