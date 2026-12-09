import aiosqlite
import pytest

from app.repositories.invoice_repo import fetch_invoice_product_options


@pytest.mark.asyncio
async def test_fetch_invoice_product_options_sortiert_sichtbare_datenbankprodukte_nach_name():
    db = await aiosqlite.connect(':memory:')
    db.row_factory = aiosqlite.Row
    await db.executescript(
        """
        CREATE TABLE product (
          id TEXT PRIMARY KEY,
          name TEXT NOT NULL,
          sku TEXT,
          unit TEXT,
          default_price_netto REAL,
          ust_rate REAL,
          product_source TEXT
        );
        INSERT INTO product (id, name, sku, unit, default_price_netto, ust_rate, product_source)
        VALUES
          ('prod_hidden', 'Interner Artikel', 'INT', 'Stk', 10.0, 0.19, 'internal'),
          ('prod-z', 'Zubehör', 'TEST-Z', 'Stk', 25.0, 0.19, 'shop_visible'),
          ('prod-a', 'Beispielprodukt B', 'TEST-A', 'Stk', 10.0, 0.19, 'shop_visible');
        """
    )

    options = await fetch_invoice_product_options(db)

    assert [option.id for option in options] == [
        'prod-a',
        'prod-z',
    ]
    assert options[0].name == 'Beispielprodukt B'
    assert options[0].default_price_netto == 10.0

    await db.close()


@pytest.mark.asyncio
async def test_fetch_invoice_product_options_returns_empty_when_product_table_missing():
    db = await aiosqlite.connect(':memory:')
    db.row_factory = aiosqlite.Row

    assert await fetch_invoice_product_options(db) == []

    await db.close()
