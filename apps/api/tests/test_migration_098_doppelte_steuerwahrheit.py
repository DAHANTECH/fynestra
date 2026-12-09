"""Die Doppelwahrheit-Invariante steht in der Datenbank, nicht in den Schreibern.

Ein Beleg darf nicht zugleich als österreichischer Ledger-Fall (`shipment_origin = 'AT'`)
und als deutscher Umsatz (gesetzte `tax_rate_id`) zählen. Die Fehlerklasse trat im
Codex-Review viermal auf, verteilt über das Live-UVA-Modul und sieben ausführbare
Klassifikations-Skripte. Migration 098 setzt die Regel deshalb unterhalb aller Schreiber
durch - dieser Test prüft sie dort, wo sie steht, gegen das echte Schema.
"""
import aiosqlite
import pytest

from app.core.database import _run_migrations


async def _db_mit_migrationen(tmp_path) -> aiosqlite.Connection:
    db = await aiosqlite.connect(str(tmp_path / 'schema.db'))
    db.row_factory = aiosqlite.Row
    await _run_migrations(db)
    await db.execute("INSERT INTO customer (id, name) VALUES ('c1', 'Kunde')")
    await db.execute(
        "INSERT INTO tax_rate (id, country, rate, treatment, valid_from, label)"
        " VALUES ('tr-de-19-test', 'DE', 0.19, 'inland_regelsatz', '2020-01-01', 'Test 19%')")
    await db.commit()
    return db


async def _beleg(db: aiosqlite.Connection, bid: str, origin: str | None,
                 tax_rate_id: str | None) -> None:
    await db.execute(
        """
        INSERT INTO belegtransaktion
          (id, type, customer_id, date, month, year, brutto, netto, ust_amount, ust_rate,
           currency, source, shipment_origin, tax_rate_id)
        VALUES (?, 'income', 'c1', '2026-05-04', 5, 2026, 144.00, 120.00, 24.00, 0.20,
                'EUR', 'woocommerce', ?, ?)
        """,
        (bid, origin, tax_rate_id),
    )


@pytest.mark.asyncio
async def test_migration_098_legt_beide_trigger_an(tmp_path):
    db = await _db_mit_migrationen(tmp_path)
    zeilen = await (await db.execute(
        "SELECT name FROM sqlite_master WHERE type = 'trigger'"
        " AND name LIKE 'belegtransaktion_keine_doppelte_steuerwahrheit%' ORDER BY name"
    )).fetchall()
    assert [z['name'] for z in zeilen] == [
        'belegtransaktion_keine_doppelte_steuerwahrheit_insert',
        'belegtransaktion_keine_doppelte_steuerwahrheit_update',
    ]
    await db.close()


@pytest.mark.asyncio
async def test_insert_mit_at_herkunft_und_tax_rate_id_wird_abgelehnt(tmp_path):
    db = await _db_mit_migrationen(tmp_path)
    with pytest.raises(aiosqlite.IntegrityError, match='doppelte Steuerwahrheit'):
        await _beleg(db, 'b-konflikt', 'AT', 'tr-de-19-test')
    await db.close()


@pytest.mark.asyncio
async def test_update_auf_die_verbotene_kombination_wird_abgelehnt(tmp_path):
    # Der wahrscheinlichere Weg: ein Klassifikations-Skript setzt nachträglich eine
    # deutsche tax_rate_id auf einen Beleg, der bereits als AT-Fall gilt.
    db = await _db_mit_migrationen(tmp_path)
    await _beleg(db, 'b-at', 'AT', None)
    await db.commit()
    with pytest.raises(aiosqlite.IntegrityError, match='doppelte Steuerwahrheit'):
        await db.execute(
            "UPDATE belegtransaktion SET tax_rate_id = 'tr-de-19-test' WHERE id = 'b-at'")
    await db.close()


@pytest.mark.asyncio
async def test_die_erlaubten_kombinationen_bleiben_erlaubt(tmp_path):
    # Kein Kollateralschaden: AT ohne Steuersatz, DE mit Steuersatz und der leere
    # Ausgangszustand sind alle zulässig.
    db = await _db_mit_migrationen(tmp_path)
    await _beleg(db, 'b-at-ohne', 'AT', None)
    await _beleg(db, 'b-de-mit', 'DE', 'tr-de-19-test')
    await _beleg(db, 'b-leer-mit', None, 'tr-de-19-test')
    await db.commit()
    anzahl = await (await db.execute('SELECT COUNT(*) AS n FROM belegtransaktion')).fetchone()
    assert anzahl['n'] == 3
    await db.close()
