"""EUeR-Einnahmenbasis (_period_profit_inputs) - nur realisierte Ausgangsumsaetze.

Verriegelt die Konsistenz zur UVA-Ausgangsseite: WooCommerce nur completed+bezahlt,
faelschlich als income getypte Vision-Eingangsrechnungs-Scans raus. Sonst divergiert die
EUeR-Gewinn-/ESt-Schaetzung von der Kz81-Bemessung (zwei Einnahmen-Wahrheiten).
"""
import aiosqlite
import pytest

from app.services.steuerpaket_native.rechner import _period_profit_inputs

WINDOW = ('2026-06-01', '2026-07-01')


async def _db(with_order_snapshot: bool) -> aiosqlite.Connection:
    db = await aiosqlite.connect(':memory:')
    db.row_factory = aiosqlite.Row
    await db.executescript(
        """
        CREATE TABLE vendor (id TEXT PRIMARY KEY, biz_share REAL);
        CREATE TABLE belegtransaktion (
          id TEXT PRIMARY KEY, type TEXT, vendor_id TEXT, date TEXT,
          netto REAL, source TEXT, external_id TEXT, is_cancelled INTEGER DEFAULT 0
        );
        """
    )
    if with_order_snapshot:
        await db.execute(
            """CREATE TABLE customer_order_snapshot (
                 external_order_id TEXT, source TEXT, status TEXT, paid INTEGER
               )"""
        )
        await db.executemany(
            'INSERT INTO customer_order_snapshot (external_order_id, source, status, paid) VALUES (?,?,?,?)',
            [('5001', 'woocommerce', 'completed', 1),
             ('5002', 'woocommerce', 'processing', 1)],
        )
    await db.execute("INSERT INTO vendor (id, biz_share) VALUES ('v1', 1.0)")
    await db.executemany(
        """INSERT INTO belegtransaktion
             (id, type, vendor_id, date, netto, source, external_id, is_cancelled)
           VALUES (?,?,?,?,?,?,?,?)""",
        [
            ('inc-wc-done', 'income', None, '2026-06-05', 1000.0, 'woocommerce', '5001', 0),
            ('inc-wc-proc', 'income', None, '2026-06-06', 500.0, 'woocommerce', '5002', 0),
            ('inc-manual',  'income', None, '2026-06-07', 200.0, 'manual', None, 0),
            ('inc-vision-ek', 'income', None, '2026-06-08', 300.0, 'vision', 'Eingangsrechnungen/x.pdf', 0),
            # vision-income OHNE external_id ist KEINE Eingangsrechnung -> bleibt drin (NULL-sicher,
            # sonst droppt SQLite-3-Wert-Logik die Zeile still: NOT(... AND NULL) = NULL).
            ('inc-vision-real', 'income', None, '2026-06-08', 150.0, 'vision', None, 0),
            ('inc-storno',  'income', None, '2026-06-09', 999.0, 'manual', None, 1),
            ('exp-1', 'expense', 'v1', '2026-06-10', 100.0, 'lexoffice', None, 0),
        ],
    )
    await db.commit()
    return db


@pytest.mark.asyncio
async def test_income_basis_nur_realisierte_mit_order_snapshot():
    db = await _db(with_order_snapshot=True)
    try:
        res = await _period_profit_inputs(db, WINDOW)
    finally:
        await db.close()
    # completed-WC (1000) + manual (200) + vision-ohne-external_id (150); processing-WC,
    # Vision-EK und Storno raus.
    assert res['einnahmen_netto'] == 1350.0
    assert res['betriebsausgaben'] == 100.0


@pytest.mark.asyncio
async def test_income_basis_ohne_order_snapshot_faellt_auf_alle_wc_zurueck():
    # Fixtures ohne customer_order_snapshot: WC-Filter greift nicht (wie fetch_ustva_kennzahlen),
    # Vision-EK bleibt aber ausgeschlossen.
    db = await _db(with_order_snapshot=False)
    try:
        res = await _period_profit_inputs(db, WINDOW)
    finally:
        await db.close()
    # 1000 + 500 (proc zaehlt mangels Snapshot) + 200 + 150 (vision-ohne-id); Vision-EK (300)
    # + Storno raus.
    assert res['einnahmen_netto'] == 1850.0
