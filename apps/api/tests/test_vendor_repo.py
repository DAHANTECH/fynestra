import aiosqlite
import pytest

from app.repositories.vendor_repo import update_vendor


async def _setup_db() -> aiosqlite.Connection:
    db = await aiosqlite.connect(':memory:')
    db.row_factory = aiosqlite.Row
    await db.executescript(
        """
        CREATE TABLE category (
          id TEXT PRIMARY KEY,
          name TEXT NOT NULL,
          cost_type TEXT NOT NULL
        );
        CREATE TABLE vendor (
          id TEXT PRIMARY KEY,
          name TEXT NOT NULL,
          category_id TEXT REFERENCES category(id),
          status TEXT NOT NULL DEFAULT 'active',
          rhythm TEXT NOT NULL DEFAULT 'monthly',
          price_netto REAL NOT NULL DEFAULT 0,
          biz_share REAL NOT NULL DEFAULT 1.0,
          is_manual INTEGER NOT NULL DEFAULT 0,
          legacy_id TEXT UNIQUE,
          created_at TEXT NOT NULL DEFAULT (datetime('now')),
          updated_at TEXT NOT NULL DEFAULT (datetime('now')),
          price_is_manual INTEGER NOT NULL DEFAULT 0,
          rhythm_is_manual INTEGER NOT NULL DEFAULT 0,
          email TEXT,
          ust_idnr TEXT,
          iban TEXT,
          strasse TEXT,
          plz TEXT,
          ort TEXT,
          land TEXT DEFAULT 'DE',
          notes TEXT,
          url TEXT,
          ausgaben_typ TEXT NOT NULL DEFAULT 'abo'
        );
        CREATE TABLE expense (
          id TEXT PRIMARY KEY,
          vendor_id TEXT NOT NULL REFERENCES vendor(id),
          amount_netto REAL NOT NULL,
          date TEXT NOT NULL,
          year INTEGER NOT NULL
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
        """
    )
    await db.execute(
        "INSERT INTO category (id, name, cost_type) VALUES ('software', 'Software', 'BETRIEBSAUSG')"
    )
    await db.execute(
        """
        INSERT INTO vendor
          (id, name, category_id, status, rhythm, price_netto, biz_share, ausgaben_typ)
        VALUES
          ('vendor-1', 'Test Vendor', 'software', 'active', 'monthly', 10, 1.0, 'abo')
        """
    )
    await db.execute(
        """
        INSERT INTO expense (id, vendor_id, amount_netto, date, year)
        VALUES ('expense-1', 'vendor-1', 10, '2026-01-10', 2026)
        """
    )
    await db.commit()
    return db


@pytest.mark.asyncio
async def test_update_vendor_status_reads_updated_row_without_template_sql_error():
    db = await _setup_db()

    result = await update_vendor(
        db,
        'vendor-1',
        {
            'name': 'Test Vendor',
            'category_id': 'software',
            'status': 'cancelled',
            'rhythm': 'monthly',
            'price_netto': 10.0,
            'biz_share': 1.0,
            'email': None,
            'ust_idnr': None,
            'iban': None,
            'strasse': None,
            'plz': None,
            'ort': None,
            'land': 'DE',
            'notes': None,
            'url': None,
            'ausgaben_typ': 'abo',
        },
        year=2026,
    )

    assert result is not None
    assert result.status == 'cancelled'
    assert result.ist_jahr == 10.0

    await db.close()
