import aiosqlite
import pytest

from app.repositories.invoice_repo import fetch_woocommerce_revenue_summary


async def _setup_db() -> aiosqlite.Connection:
    db = await aiosqlite.connect(':memory:')
    db.row_factory = aiosqlite.Row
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
    await db.executemany(
        "INSERT INTO product (id, name, sku) VALUES (?, ?, ?)",
        [
            ('prod-course', 'Beispiel Kurs', 'COURSE'),
            ('prod-call', 'Strategie-Call', 'CALL'),
        ],
    )
    await db.executemany(
        """
        INSERT INTO belegtransaktion
          (id, type, date, month, year, brutto, netto, ust_amount, source, is_cancelled)
        VALUES (?, 'income', ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            ('wc-jan', '2026-01-10', 1, 2026, 119.0, 100.0, 19.0, 'woocommerce', 0),
            ('wc-jun', '2026-06-10', 6, 2026, 238.0, 200.0, 38.0, 'woocommerce', 0),
            ('wc-cancelled', '2026-06-11', 6, 2026, 119.0, 100.0, 19.0, 'woocommerce', 1),
            ('manual', '2026-06-12', 6, 2026, 999.0, 999.0, 0.0, 'manual', 0),
        ],
    )
    await db.executemany(
        """
        INSERT INTO belegtransaktion_position
          (id, belegtransaktion_id, product_id, description, quantity, total_netto, total_brutto)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        [
            ('pos-jan-1', 'wc-jan', 'prod-course', 'Kurs Importname', 1, 100.0, 119.0),
            ('pos-jun-1', 'wc-jun', 'prod-course', 'Kurs Importname', 1, 100.0, 119.0),
            ('pos-jun-2', 'wc-jun', 'prod-call', 'Call Importname', 2, 100.0, 119.0),
            ('pos-cancelled', 'wc-cancelled', 'prod-call', 'Storniert', 5, 100.0, 119.0),
            ('pos-manual', 'manual', 'prod-call', 'Manual', 9, 999.0, 999.0),
        ],
    )
    await db.commit()
    return db


@pytest.mark.asyncio
async def test_fetch_woocommerce_revenue_summary_uses_wc_headers_and_product_positions_only():
    db = await _setup_db()

    summary = await fetch_woocommerce_revenue_summary(db, 2026)

    assert summary.source == 'woocommerce'
    assert summary.total_brutto == 357.0
    assert summary.total_netto == 300.0
    assert summary.total_ust_amount == 57.0
    assert summary.total_orders == 2
    assert summary.total_quantity == 4.0
    assert summary.months[0].orders == 1
    assert summary.months[0].brutto == 119.0
    assert summary.months[5].orders == 1
    assert summary.months[5].quantity == 3.0

    by_label = {product.label: product for product in summary.products}
    assert by_label['Beispiel Kurs'].quantity == 2.0
    assert by_label['Beispiel Kurs'].brutto == 238.0
    assert by_label['Strategie-Call'].quantity == 2.0
    assert by_label['Strategie-Call'].orders == 1
    jan_products = {product.label: product for product in summary.monthly_products[1]}
    jun_products = {product.label: product for product in summary.monthly_products[6]}
    assert set(jan_products) == {'Beispiel Kurs'}
    assert jan_products['Beispiel Kurs'].quantity == 1.0
    assert set(jun_products) == {'Beispiel Kurs', 'Strategie-Call'}
    assert jun_products['Beispiel Kurs'].quantity == 1.0
    assert jun_products['Strategie-Call'].quantity == 2.0

    await db.close()
