import json
import aiosqlite
import pytest

from app.repositories.customer_repo import fetch_customer_by_id, fetch_customers, update_customer


@pytest.fixture(autouse=True)
def produktregeln(monkeypatch, tmp_path):
    path = tmp_path / 'produktregeln.json'
    path.write_text(json.dumps({
        'customer_versioned_product_terms': ['Beispielprodukt A'],
        'customer_unversioned_product_terms': ['Beispielprodukt B'],
        'customer_accessory_product_terms': ['Upgrade', 'Update', 'Beispielzubehör'],
        'customer_product_version_ranges': [
            ['V1', None, '2022-12'], ['V2', '2023-01', '2023-12'],
            ['V3', '2024-01', '2024-12'], ['V4', '2025-01', '2025-12'],
            ['V5', '2026-01', None],
        ],
    }), encoding='utf-8')
    monkeypatch.setenv('FYNESTRA_RULES_FILE', str(path))


async def _db():
    db = await aiosqlite.connect(':memory:')
    db.row_factory = aiosqlite.Row
    await db.executescript(
        """
        CREATE TABLE customer (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            display_name TEXT,
            email TEXT,
            contact_person TEXT,
            phone TEXT,
            ust_idnr TEXT,
            strasse TEXT,
            plz TEXT,
            ort TEXT,
            land TEXT DEFAULT 'DE',
            status TEXT NOT NULL DEFAULT 'active',
            external_source TEXT,
            external_id TEXT,
            first_order_date TEXT,
            last_order_date TEXT,
            total_orders INTEGER NOT NULL DEFAULT 0,
            total_revenue_netto REAL NOT NULL DEFAULT 0,
            total_revenue_brutto REAL NOT NULL DEFAULT 0,
            testimonial_status TEXT NOT NULL DEFAULT 'unknown',
            notes TEXT,
            url TEXT,
            sha_version_override TEXT,
            merged_into_customer_id TEXT,
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            updated_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        CREATE TABLE vendor (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL
        );
        CREATE TABLE customer_order_snapshot (
            id TEXT PRIMARY KEY,
            customer_id TEXT NOT NULL REFERENCES customer(id) ON DELETE CASCADE,
            source TEXT NOT NULL DEFAULT 'woocommerce',
            external_order_id TEXT,
            order_number TEXT,
            date TEXT,
            status TEXT,
            paid INTEGER NOT NULL DEFAULT 0,
            products_json TEXT NOT NULL DEFAULT '[]',
            total_brutto REAL NOT NULL DEFAULT 0,
            currency TEXT NOT NULL DEFAULT 'EUR',
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            updated_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        CREATE TABLE customer_testimonial_snapshot (
            id TEXT PRIMARY KEY,
            customer_id TEXT NOT NULL REFERENCES customer(id) ON DELETE CASCADE,
            source TEXT NOT NULL DEFAULT 'typeform',
            external_response_id TEXT NOT NULL,
            form_id TEXT NOT NULL,
            form_title TEXT,
            submitted_at TEXT,
            email TEXT,
            respondent_name TEXT,
            rating REAL,
            summary_text TEXT,
            answers_json TEXT NOT NULL DEFAULT '[]',
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            updated_at TEXT NOT NULL DEFAULT (datetime('now')),
            UNIQUE(source, external_response_id, customer_id)
        );
        CREATE TABLE audit_log (
            id TEXT PRIMARY KEY,
            entity_type TEXT NOT NULL,
            entity_id TEXT NOT NULL,
            action TEXT NOT NULL,
            changed_at TEXT NOT NULL DEFAULT (datetime('now')),
            actor TEXT,
            before_json TEXT,
            after_json TEXT,
            reason TEXT,
            reversal_of TEXT
        );
        -- Stornopaare eigener Rechnungen (Migration 116) fließen in die Kundenaggregate ein.
        CREATE TABLE eigene_rechnung (belegtransaktion_id TEXT PRIMARY KEY, art TEXT NOT NULL, storno_von TEXT);
        CREATE TABLE belegtransaktion (
            id TEXT PRIMARY KEY,
            type TEXT NOT NULL,
            customer_id TEXT REFERENCES customer(id),
            netto REAL,
            brutto REAL,
            date TEXT,
            year INTEGER NOT NULL DEFAULT 2026,
            month INTEGER NOT NULL DEFAULT 1,
            is_cancelled INTEGER NOT NULL DEFAULT 0,
            source TEXT NOT NULL DEFAULT 'manual',
            external_id TEXT
        );
        """
    )
    return db


@pytest.mark.asyncio
async def test_fetch_customer_by_id_keeps_manual_sha_version_without_produkt_b_auto_derivation():
    db = await _db()
    await db.execute(
        """
        INSERT INTO customer
            (id, name, email, land, status, external_source, external_id, sha_version_override)
        VALUES
            ('cust_1', 'Erika Musterfrau', 'erika@example.com', 'DE', 'active', 'woocommerce', 'wc_1', 'V3')
        """
    )
    await db.execute(
        """
        INSERT INTO customer_order_snapshot
            (id, customer_id, source, external_order_id, order_number, date, status, paid, products_json, total_brutto)
        VALUES
            ('ord_1', 'cust_1', 'woocommerce', '1001', '1001', '2025-10-01', 'completed', 1, '["Beispielprodukt B - Silber"]', 300.0)
        """
    )
    await db.commit()

    row = await fetch_customer_by_id(db, 'cust_1')

    assert row is not None
    assert row.sha_version_auto is None
    assert row.sha_version_override == 'V3'
    assert row.sha_version == 'V3'
    await db.close()


@pytest.mark.asyncio
async def test_fetch_customer_by_id_derives_produkt_a_generation_from_purchase_date_ranges():
    db = await _db()
    await db.executemany(
        """
        INSERT INTO customer
            (id, name, email, land, status, external_source, external_id)
        VALUES (?, ?, ?, 'DE', 'active', 'woocommerce', ?)
        """,
        [
            ('cust_v1', 'Musterkunde V1', 'v1@example.com', 'wc_v1'),
            ('cust_v2', 'Musterkunde V2', 'v2@example.com', 'wc_v2'),
            ('cust_v3', 'Musterkunde V3', 'v3@example.com', 'wc_v3'),
            ('cust_v4', 'Musterkunde V4', 'v4@example.com', 'wc_v4'),
            ('cust_v5', 'Musterkunde V5', 'v5@example.com', 'wc_v5'),
        ],
    )
    await db.executemany(
        """
        INSERT INTO customer_order_snapshot
            (id, customer_id, source, external_order_id, order_number, date, status, paid, products_json, total_brutto)
        VALUES (?, ?, 'woocommerce', ?, ?, ?, 'completed', 1, '["Beispielprodukt A"]', 1000.0)
        """,
        [
            ('ord_v1', 'cust_v1', '1001', '1001', '2022-12-31'),
            ('ord_v2', 'cust_v2', '1002', '1002', '2023-01-01'),
            ('ord_v3', 'cust_v3', '1003', '1003', '2024-01-01'),
            ('ord_v4', 'cust_v4', '1004', '1004', '2025-01-01'),
            ('ord_v5', 'cust_v5', '1005', '1005', '2026-01-01'),
        ],
    )
    await db.commit()

    rows = {customer_id: await fetch_customer_by_id(db, customer_id) for customer_id in ('cust_v1', 'cust_v2', 'cust_v3', 'cust_v4', 'cust_v5')}

    assert rows['cust_v1'] is not None and rows['cust_v1'].sha_version_auto == 'V1'
    assert rows['cust_v2'] is not None and rows['cust_v2'].sha_version_auto == 'V2'
    assert rows['cust_v3'] is not None and rows['cust_v3'].sha_version_auto == 'V3'
    assert rows['cust_v4'] is not None and rows['cust_v4'].sha_version_auto == 'V4'
    assert rows['cust_v5'] is not None and rows['cust_v5'].sha_version_auto == 'V5'
    from app.api.routes.customers import _to_row
    api_row = _to_row(rows['cust_v5'])
    assert api_row.product_types == {'Beispielprodukt A': 'versioned'}
    assert api_row.order_history[0].product_version == 'V5'
    await db.close()


@pytest.mark.asyncio
async def test_fetch_customer_by_id_does_not_derive_generation_from_produkt_b_only():
    db = await _db()
    await db.execute(
        """
        INSERT INTO customer
            (id, name, email, land, status, external_source, external_id)
        VALUES
            ('cust_produkt_b_1', 'Erika Musterfrau', 'produkt_b@example.com', 'DE', 'active', 'woocommerce', 'wc_produkt_b_1')
        """
    )
    await db.execute(
        """
        INSERT INTO customer_order_snapshot
            (id, customer_id, source, external_order_id, order_number, date, status, paid, products_json, total_brutto)
        VALUES
            ('ord_produkt_b_1', 'cust_produkt_b_1', 'woocommerce', '1901', '1901', '2025-10-01', 'completed', 1, '["Beispielprodukt B - Silber"]', 300.0)
        """
    )
    await db.commit()

    row = await fetch_customer_by_id(db, 'cust_produkt_b_1')

    assert row is not None
    assert row.sha_version_auto is None
    assert row.sha_version is None
    await db.close()


@pytest.mark.asyncio
async def test_fetch_customer_ignores_cancelled_produkt_a_for_product_aggregate_and_sha_review():
    db = await _db()
    await db.execute(
        """
        INSERT INTO customer
            (id, name, email, land, status, external_source, external_id)
        VALUES
            ('cust_cancelled_produkt_a', 'Max Mustermann', 'max@example.com', 'DE', 'active', 'woocommerce', 'wc_cancelled_produkt_a')
        """
    )
    await db.executemany(
        """
        INSERT INTO customer_order_snapshot
            (id, customer_id, source, external_order_id, order_number, date, status, paid, products_json, total_brutto)
        VALUES (?, 'cust_cancelled_produkt_a', 'woocommerce', ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            ('ord_paid_produkt_c', '2001', '2001', '2022-12-07', 'completed', 1, '["Beispielprodukt C"]', 240.00),
            ('ord_cancelled_produkt_a', '2002', '2002', '2022-12-07', 'cancelled-2', 0, '["Beispielprodukt A"]', 600.00),
        ],
    )
    await db.commit()

    row = await fetch_customer_by_id(db, 'cust_cancelled_produkt_a')

    assert row is not None
    assert row.sha_version_auto is None
    assert row.sha_version is None
    assert row.products == ['Beispielprodukt C']
    assert [order.order_number for order in row.order_history] == ['2002', '2001']
    await db.close()


@pytest.mark.asyncio
async def test_fetch_customers_sorts_sha_version_by_effective_value():
    db = await _db()
    await db.executemany(
        """
        INSERT INTO customer
            (id, name, land, status, external_source, external_id, sha_version_override)
        VALUES (?, ?, 'DE', 'active', 'woocommerce', ?, ?)
        """,
        [
            ('cust_v4', 'Auto V4', 'wc_1', None),
            ('cust_v2', 'Manual V2', 'wc_2', 'V2'),
        ],
    )
    await db.executemany(
        """
        INSERT INTO customer_order_snapshot
            (id, customer_id, source, external_order_id, order_number, date, status, paid, products_json, total_brutto)
        VALUES (?, ?, 'woocommerce', ?, ?, ?, 'completed', 1, ?, 1000.0)
        """,
        [
            ('ord_v4', 'cust_v4', '2001', '2001', '2025-01-15', '["Beispielprodukt A"]'),
            ('ord_v2', 'cust_v2', '2002', '2002', '2025-10-01', '["Beispielprodukt B - Silber"]'),
        ],
    )
    await db.commit()

    rows = await fetch_customers(db, sort='sha_version', direction='asc', limit=10)

    assert [row.name for row in rows] == ['Manual V2', 'Auto V4']
    assert rows[0].sha_version == 'V2'
    assert rows[0].sha_version_auto is None
    assert rows[1].sha_version == 'V4'
    assert rows[1].sha_version_auto == 'V4'
    await db.close()


@pytest.mark.asyncio
async def test_update_customer_records_sha_history_entry():
    db = await _db()
    await db.execute(
        """
        INSERT INTO customer
            (id, name, email, land, status, external_source, external_id)
        VALUES
            ('cust_hist_1', 'Erika Musterfrau', 'erika@example.com', 'DE', 'active', 'woocommerce', 'wc_hist_1')
        """
    )
    await db.commit()

    updated = await update_customer(
        db,
        'cust_hist_1',
        {'sha_version_override': 'V3'},
        review_reason='queue_batch_sha',
    )
    await db.commit()

    assert updated is not None
    assert len(updated.review_history) == 1
    entry = updated.review_history[0]
    assert entry.kind == 'sha'
    assert entry.action == 'Produktversion gesetzt'
    assert entry.detail == 'Auf V3 gesetzt'
    assert entry.source == 'Sammelmodus'
    await db.close()


def test_ohne_produktregeln_keine_zuordnung(monkeypatch):
    from app.repositories.customer_repo import _product_type, _sha_gen_from_date
    monkeypatch.setenv('FYNESTRA_RULES_FILE', '')
    assert _product_type('Beispielprodukt A') is None
    assert _sha_gen_from_date('2026-04-08') is None


def test_konfigurierte_produkte_und_zubehoer_haben_getrennte_rollen():
    from app.repositories.customer_repo import _product_type, _sha_gen_from_date
    assert _product_type('BEISPIELPRODUKT A') == 'versioned'
    assert _product_type('Beispielprodukt B') == 'unversioned'
    assert _product_type('Beispielprodukt A Upgrade') == 'accessory'
    assert _product_type('Fremdes Produkt') is None
    assert _sha_gen_from_date('2022-12-31') == 'V1'
    assert _sha_gen_from_date('2023-01-01') == 'V2'


def test_unbrauchbare_versionsregeln_bleiben_neutral(monkeypatch, tmp_path):
    from app.repositories.customer_repo import _sha_gen_from_date
    path = tmp_path / 'ungueltige-produktregeln.json'
    path.write_text(json.dumps({'customer_product_version_ranges': [
        None, ['V1'], [[], None, None], ['V9', None, None],
        ['V1', 'kein Monat', None], ['V2', '2020-13', None],
    ]}), encoding='utf-8')
    monkeypatch.setenv('FYNESTRA_RULES_FILE', str(path))
    assert _sha_gen_from_date('2026-04-08') is None
