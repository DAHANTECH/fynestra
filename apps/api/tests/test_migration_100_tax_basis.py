"""Die Bemessungsbasis einer steuerlichen Einordnung steht in der Datenbank.

`tax_basis_netto`/`tax_basis_ust` halten fest, für WELCHE Beträge die Einordnung eines
Belegs vergeben wurde. Erst dadurch wird "Steuerdrift" ein zählbarer Bestand statt eines
Ereigniszählers: die Drift ist die Differenz zum heutigen Betrag, und sie löst sich von
selbst auf, sobald die Einordnung erneuert wird.

Die Regel gehört unter alle Schreiber von `tax_rate_id` und `shipment_origin`, nicht in
ihre Disziplin - deshalb Trigger statt Kopierarbeit, dieselbe Begründung wie bei den
Migrationen 098 und 099.
"""
import aiosqlite
import pytest

from app.core.database import _run_migrations


async def _db(tmp_path) -> aiosqlite.Connection:
    db = await aiosqlite.connect(str(tmp_path / 'schema.db'))
    db.row_factory = aiosqlite.Row
    await _run_migrations(db)
    await db.execute("INSERT INTO customer (id, name) VALUES ('c1', 'Kunde')")
    for rid, label, satz, art in (('de19', 'DE 19 Prozent', 0.19, 'inland_regelsatz'),
                                  ('de07', 'DE 7 Prozent', 0.07, 'inland_ermaessigt')):
        await db.execute(
            "INSERT INTO tax_rate (id, label, rate, treatment, country, valid_from)"
            " VALUES (?, ?, ?, ?, 'DE', '2020-01-01')", (rid, label, satz, art))
    await db.commit()
    return db


async def _beleg(db: aiosqlite.Connection, bid: str, *, netto: float = 100.0,
                 ust: float = 19.0, rate: str | None = None,
                 origin: str | None = None) -> None:
    await db.execute(
        """
        INSERT INTO belegtransaktion
          (id, type, customer_id, date, month, year, brutto, netto, ust_amount, ust_rate,
           currency, source, tax_rate_id, shipment_origin)
        VALUES (?, 'income', 'c1', '2026-05-04', 5, 2026, ?, ?, ?, 0.19,
                'EUR', 'woocommerce', ?, ?)
        """,
        (bid, netto + ust, netto, ust, rate, origin),
    )
    await db.commit()


async def _basis(db: aiosqlite.Connection, bid: str) -> tuple[float | None, float | None]:
    row = await (await db.execute(
        'SELECT tax_basis_netto, tax_basis_ust FROM belegtransaktion WHERE id = ?',
        (bid,))).fetchone()
    return row['tax_basis_netto'], row['tax_basis_ust']


@pytest.mark.asyncio
async def test_migration_100_legt_spalten_und_trigger_an(tmp_path):
    db = await _db(tmp_path)
    spalten = [r['name'] for r in await (await db.execute(
        'PRAGMA table_info(belegtransaktion)')).fetchall()]
    assert 'tax_basis_netto' in spalten
    assert 'tax_basis_ust' in spalten
    trigger = [r['name'] for r in await (await db.execute(
        "SELECT name FROM sqlite_master WHERE type = 'trigger'"
        " AND name LIKE 'belegtransaktion_tax_basis%' ORDER BY name")).fetchall()]
    assert trigger == [
        'belegtransaktion_tax_basis_insert',
        'belegtransaktion_tax_basis_update',
        'belegtransaktion_tax_basis_verfaellt',
    ]
    await db.close()


@pytest.mark.asyncio
async def test_ein_beleg_ohne_einordnung_bekommt_keine_basis(tmp_path):
    """NULL heisst "nicht bestimmt". Ein unklassifizierter Beleg ist kein Driftfall."""
    db = await _db(tmp_path)
    await _beleg(db, 'b1')
    assert await _basis(db, 'b1') == (None, None)
    await db.close()


@pytest.mark.asyncio
async def test_eine_rate_beim_anlegen_setzt_die_basis(tmp_path):
    db = await _db(tmp_path)
    await _beleg(db, 'b1', netto=100.0, ust=19.0, rate='de19')
    assert await _basis(db, 'b1') == (100.0, 19.0)
    await db.close()


@pytest.mark.asyncio
async def test_eine_herkunft_beim_anlegen_setzt_die_basis(tmp_path):
    """Die Herkunft trägt über den AT-Ledger-Pfad ebenso eine steuerliche Aussage.

    `fetch_belegliste` erkennt AT-Ledger-Fälle gerade an `tax_rate_id IS NULL`. Hinge die
    Basis nur an der Rate, bliebe dieser Fall ohne Basis und fiele aus der Driftzählung -
    obwohl der Ereigniszähler des Syncs ihn meldet.
    """
    db = await _db(tmp_path)
    await _beleg(db, 'b1', netto=100.0, ust=19.0, origin='AT')
    assert await _basis(db, 'b1') == (100.0, 19.0)
    await db.close()


@pytest.mark.asyncio
async def test_eine_neue_rate_zieht_die_basis_auf_die_heutigen_betraege(tmp_path):
    db = await _db(tmp_path)
    await _beleg(db, 'b1', netto=100.0, ust=19.0, rate='de19')
    await db.execute(
        'UPDATE belegtransaktion SET netto = 250.0, ust_amount = 47.5 WHERE id = ?', ('b1',))
    await db.commit()
    # Der reine Betragswechsel lässt die Basis stehen - genau das ist die Drift.
    assert await _basis(db, 'b1') == (100.0, 19.0)
    await db.execute(
        "UPDATE belegtransaktion SET tax_rate_id = 'de07' WHERE id = ?", ('b1',))
    await db.commit()
    # Eine neue Vergabe gilt für die heutige Zahl, die Drift ist damit aufgelöst.
    assert await _basis(db, 'b1') == (250.0, 47.5)
    await db.close()


@pytest.mark.asyncio
async def test_ein_update_das_die_rate_nur_auf_sich_selbst_schreibt_laesst_die_basis_stehen(tmp_path):
    """⛔ Die tragende Invariante dieser Migration.

    `AFTER UPDATE OF tax_rate_id` feuert in SQLite, sobald die Spalte in der SET-Liste
    steht - unabhängig davon, ob sich der Wert ändert. Der WooCommerce-Sync schreibt in
    JEDEM Update `tax_rate_id = tax_rate_id` und `shipment_origin = COALESCE(...)`. Ohne
    die Wertprüfung im WHEN zöge der Trigger die Basis bei jedem Sync auf den neuen Betrag
    und löschte damit genau die Drift, die er sichtbar machen soll.
    """
    db = await _db(tmp_path)
    await _beleg(db, 'b1', netto=100.0, ust=19.0, rate='de19', origin='DE')
    await db.execute(
        """
        UPDATE belegtransaktion
           SET netto = 250.0, ust_amount = 47.5,
               tax_rate_id = tax_rate_id,
               shipment_origin = COALESCE(NULL, shipment_origin)
         WHERE id = ?
        """, ('b1',))
    await db.commit()
    assert await _basis(db, 'b1') == (100.0, 19.0)
    await db.close()


@pytest.mark.asyncio
async def test_faellt_die_einordnung_ganz_weg_faellt_die_basis_mit(tmp_path):
    """Sonst behauptete die Basis etwas über eine Vergabe, die es nicht mehr gibt."""
    db = await _db(tmp_path)
    await _beleg(db, 'b1', netto=100.0, ust=19.0, rate='de19')
    await db.execute('UPDATE belegtransaktion SET tax_rate_id = NULL WHERE id = ?', ('b1',))
    await db.commit()
    assert await _basis(db, 'b1') == (None, None)
    await db.close()


@pytest.mark.asyncio
async def test_faellt_nur_die_rate_weg_und_die_herkunft_bleibt_bleibt_die_basis(tmp_path):
    """Der Beleg ist über die Herkunft weiter eingeordnet, also weiter driftfähig.

    Die Herkunft ist hier DE, nicht AT: Migration 098 verbietet die Kombination aus
    österreichischer Herkunft und gesetzter `tax_rate_id` als doppelte Steuerwahrheit.
    """
    db = await _db(tmp_path)
    await _beleg(db, 'b1', netto=100.0, ust=19.0, rate='de19', origin='DE')
    await db.execute('UPDATE belegtransaktion SET tax_rate_id = NULL WHERE id = ?', ('b1',))
    await db.commit()
    assert await _basis(db, 'b1') == (100.0, 19.0)
    await db.close()


@pytest.mark.asyncio
async def test_eine_nachgetragene_herkunft_ueberschreibt_eine_bestehende_basis_nicht(tmp_path):
    """⛔ Herkunft heilen ist keine Neuvergabe der Steuerkennzeichnung.

    Der Sync trägt eine fehlende `shipment_origin` nach, lässt die vorhandene
    `tax_rate_id` dabei aber ausdrücklich unangetastet. Zöge die Basis mit, verschwände die
    Drift eines Belegs, dessen Kennzeichnung niemand neu geprüft hat - und derselbe Lauf
    meldete ihn im selben Moment als Driftfall, während der Bestand ihn als geklärt zählte.
    Zwei Sichten, zwei Antworten. Genau das verhindert `NEW.tax_basis_netto IS NULL`.
    """
    db = await _db(tmp_path)
    await _beleg(db, 'b1', netto=100.0, ust=19.0, rate='de19')
    assert await _basis(db, 'b1') == (100.0, 19.0)
    await db.execute(
        'UPDATE belegtransaktion SET netto = 250.0, ust_amount = 47.5 WHERE id = ?', ('b1',))
    await db.commit()
    # Die Heilung: Herkunft wird nachgetragen, die Rate bleibt wie sie ist.
    await db.execute(
        "UPDATE belegtransaktion SET shipment_origin = 'DE' WHERE id = ?", ('b1',))
    await db.commit()
    assert await _basis(db, 'b1') == (100.0, 19.0)
    await db.close()


@pytest.mark.asyncio
async def test_eine_erstmalige_herkunft_setzt_die_basis_wenn_noch_keine_steht(tmp_path):
    """Vorher gab es keine Einordnung, zu der eine Basis gehören könnte."""
    db = await _db(tmp_path)
    await _beleg(db, 'b1', netto=100.0, ust=19.0)
    assert await _basis(db, 'b1') == (None, None)
    await db.execute(
        "UPDATE belegtransaktion SET shipment_origin = 'AT' WHERE id = ?", ('b1',))
    await db.commit()
    assert await _basis(db, 'b1') == (100.0, 19.0)
    await db.close()


@pytest.mark.asyncio
async def test_ein_altbeleg_mit_rate_aber_ohne_basis_bekommt_durch_die_herkunft_keine(tmp_path):
    """⛔ "Keine Basis" ist nicht dasselbe wie "keine Einordnung".

    Ein Altbeleg trägt eine `tax_rate_id` aus der Zeit vor Migration 100 und hat trotzdem
    keine Basis. Prüfte der Trigger nur auf die leere Basis, stempelte eine gewöhnliche
    Herkunftsheilung den heutigen Betrag als bekannte Vergabebasis - der Beleg fiele aus
    `steuerdrift_unbestimmt` heraus und gälte als geklärt, obwohl niemand die Kennzeichnung
    je betragsbezogen geprüft hat (Codex-Review 26.08.2026, P2).
    """
    db = await _db(tmp_path)
    await _beleg(db, 'b1', netto=100.0, ust=19.0, rate='de19')
    # Altbestand nachstellen: Basis in einem eigenen Statement leeren, damit der Trigger
    # nicht erneut greift. Die Rate bleibt stehen und ist damit die tragende Einordnung.
    await db.execute(
        'UPDATE belegtransaktion SET tax_basis_netto = NULL, tax_basis_ust = NULL'
        ' WHERE id = ?', ('b1',))
    await db.commit()
    assert await _basis(db, 'b1') == (None, None)

    await db.execute(
        "UPDATE belegtransaktion SET shipment_origin = 'DE' WHERE id = ?", ('b1',))
    await db.commit()
    assert await _basis(db, 'b1') == (None, None)
    await db.close()


@pytest.mark.asyncio
async def test_ein_atomarer_wechsel_von_der_rate_auf_die_herkunft_setzt_die_basis_neu(tmp_path):
    """⛔ Der Pfad, den `OLD.tax_rate_id IS NULL` übersehen hätte.

    `SET tax_rate_id = NULL, shipment_origin = 'AT'` bildet den Wechsel eines Umsatzes
    aus der deutschen Kz.81 in den AT-Ledger ab. Dort IST die neue Herkunft die frisch vergebene Einordnung. Ohne
    diesen Fall bliebe die Basis auf dem alten Wert stehen - der Verfalls-Trigger greift
    auch nicht, weil eine Herkunft ja vorhanden ist -, und ein geprüfter Korrekturlauf
    hinterliesse einen dauerhaft falsch gemeldeten Driftfall (Codex-Review 26.08.2026,
    Runde 2, P2).
    """
    db = await _db(tmp_path)
    await _beleg(db, 'b1', netto=100.0, ust=19.0, rate='de19')
    assert await _basis(db, 'b1') == (100.0, 19.0)
    await db.execute(
        'UPDATE belegtransaktion SET netto = 250.0, ust_amount = 50.0 WHERE id = ?', ('b1',))
    await db.commit()
    assert await _basis(db, 'b1') == (100.0, 19.0)

    await db.execute(
        "UPDATE belegtransaktion SET tax_rate_id = NULL, shipment_origin = 'AT'"
        " WHERE id = ?", ('b1',))
    await db.commit()
    assert await _basis(db, 'b1') == (250.0, 50.0)
    await db.close()
