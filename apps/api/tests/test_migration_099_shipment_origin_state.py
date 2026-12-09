"""Der Wertebereich und die Stimmigkeit des Provenienz-Feldes stehen in der Datenbank.

`shipment_origin_state` hält fest, WARUM die Herkunft so aussieht, wie sie aussieht.
Zwei Dinge müssen dabei gelten, und beide gehören unter alle Schreiber statt in ihre
Disziplin: nur die sechs bekannten Werte sind erlaubt, und ein Zustand darf nichts
behaupten, das der Wert nicht hergibt - `resolved` auf einem leeren Feld wäre eine
Lüge, `unresolved` auf einem gesetzten ebenso.
"""
import aiosqlite
import pytest

from app.core.database import _run_migrations


async def _db(tmp_path) -> aiosqlite.Connection:
    db = await aiosqlite.connect(str(tmp_path / 'schema.db'))
    db.row_factory = aiosqlite.Row
    await _run_migrations(db)
    await db.execute("INSERT INTO customer (id, name) VALUES ('c1', 'Kunde')")
    await db.commit()
    return db


async def _beleg(db: aiosqlite.Connection, bid: str, origin: str | None,
                 zustand: str | None) -> None:
    await db.execute(
        """
        INSERT INTO belegtransaktion
          (id, type, customer_id, date, month, year, brutto, netto, ust_amount, ust_rate,
           currency, source, shipment_origin, shipment_origin_state)
        VALUES (?, 'income', 'c1', '2026-05-04', 5, 2026, 144.00, 120.00, 24.00, 0.20,
                'EUR', 'woocommerce', ?, ?)
        """,
        (bid, origin, zustand),
    )


@pytest.mark.asyncio
async def test_migration_099_legt_spalte_und_trigger_an(tmp_path):
    db = await _db(tmp_path)
    spalten = [r['name'] for r in await (await db.execute(
        'PRAGMA table_info(belegtransaktion)')).fetchall()]
    assert 'shipment_origin_state' in spalten
    trigger = [r['name'] for r in await (await db.execute(
        "SELECT name FROM sqlite_master WHERE type = 'trigger'"
        " AND name LIKE 'belegtransaktion_shipment_origin_state%' ORDER BY name")).fetchall()]
    assert trigger == [
        'belegtransaktion_shipment_origin_state_insert',
        'belegtransaktion_shipment_origin_state_stimmig_insert',
        'belegtransaktion_shipment_origin_state_stimmig_update',
        'belegtransaktion_shipment_origin_state_update',
        'belegtransaktion_shipment_origin_state_verfaellt',
    ]
    await db.close()


@pytest.mark.asyncio
async def test_die_sechs_zustaende_sind_erlaubt(tmp_path):
    db = await _db(tmp_path)
    # Jeder Zustand mit einem Wert, der zu ihm passt.
    for i, (zustand, origin) in enumerate([
        ('resolved', 'DE'), ('verified', 'AT'), ('verified_none', None),
        ('no_goods', None), ('fibu_protected', None), ('unresolved', None),
    ]):
        await _beleg(db, f'b{i}', origin, zustand)
    await db.commit()
    anzahl = await (await db.execute('SELECT COUNT(*) AS n FROM belegtransaktion')).fetchone()
    assert anzahl['n'] == 6
    await db.close()


@pytest.mark.asyncio
async def test_unbekannter_zustand_wird_abgelehnt(tmp_path):
    db = await _db(tmp_path)
    with pytest.raises(aiosqlite.IntegrityError, match='kennt diesen Wert nicht'):
        await _beleg(db, 'b-falsch', None, 'vielleicht')
    await db.close()


@pytest.mark.asyncio
async def test_zustand_ohne_passenden_wert_wird_abgelehnt(tmp_path):
    # ⛔ `resolved` behauptet, die Herkunft stehe - auf einem leeren Feld ist das falsch.
    db = await _db(tmp_path)
    with pytest.raises(aiosqlite.IntegrityError, match='passt nicht zu shipment_origin'):
        await _beleg(db, 'b-leer', None, 'resolved')
    await db.close()


@pytest.mark.asyncio
async def test_leerer_zustand_auf_gesetztem_wert_wird_abgelehnt(tmp_path):
    # Die andere Richtung: `unresolved` neben einer gesetzten Herkunft wäre ebenso
    # widersprüchlich - dann ist sie ja aufgelöst.
    db = await _db(tmp_path)
    with pytest.raises(aiosqlite.IntegrityError, match='passt nicht zu shipment_origin'):
        await _beleg(db, 'b-voll', 'DE', 'unresolved')
    await db.close()


@pytest.mark.asyncio
async def test_update_auf_eine_widerspruechliche_kombination_wird_abgelehnt(tmp_path):
    # Die Prüfung greift, wenn der Zustand IN DIESEM Statement auf einen Wert wechselt,
    # der zur Herkunft nicht passt - hier: `resolved` auf einem leeren Feld.
    db = await _db(tmp_path)
    await _beleg(db, 'b-offen', None, 'unresolved')
    await db.commit()
    with pytest.raises(aiosqlite.IntegrityError, match='passt nicht zu shipment_origin'):
        await db.execute(
            "UPDATE belegtransaktion SET shipment_origin_state = 'resolved'"
            " WHERE id = 'b-offen'")
    await db.close()


@pytest.mark.asyncio
async def test_eine_herkunftsaenderung_hinterlaesst_nie_einen_unstimmigen_zustand(tmp_path):
    # Der Fall, in dem beide Trigger zusammenspielen: der Wert wird geleert, der Zustand
    # bleibt formal derselbe. Die Stimmigkeitsprüfung greift hier nicht (der Zustand
    # wechselt ja nicht), aber der Verfall räumt auf - unstimmig bleibt es nie.
    db = await _db(tmp_path)
    await _beleg(db, 'b-leerung', 'DE', 'resolved')
    await db.commit()

    await db.execute(
        "UPDATE belegtransaktion SET shipment_origin = NULL,"
        " shipment_origin_state = 'resolved' WHERE id = 'b-leerung'")
    await db.commit()

    zeile = await (await db.execute(
        "SELECT shipment_origin, shipment_origin_state FROM belegtransaktion"
        " WHERE id = 'b-leerung'")).fetchone()
    assert (zeile['shipment_origin'], zeile['shipment_origin_state']) == (None, None)
    await db.close()


@pytest.mark.asyncio
async def test_herkunftsaenderung_ohne_zustand_laesst_den_zustand_verfallen(tmp_path):
    # ⛔ Fünf Skripte ändern die Herkunft, ohne den Zustand zu kennen
    # (korrigiere_shipment_origin_2026, reconcile_at_ledger_fibu und drei weitere).
    # Sie abbrechen zu lassen wäre falsch, den alten Zustand stehen zu lassen ebenso -
    # er behauptete dann etwas über einen Wert, den es so nicht mehr gibt. Er verfällt
    # deshalb auf NULL: "nicht bestimmt", und daraus darf kein Leser etwas ableiten.
    db = await _db(tmp_path)
    await _beleg(db, 'b-korr', 'AT', 'resolved')
    await db.commit()

    await db.execute(
        "UPDATE belegtransaktion SET shipment_origin = 'DE' WHERE id = 'b-korr'")
    await db.commit()

    zeile = await (await db.execute(
        "SELECT shipment_origin, shipment_origin_state FROM belegtransaktion"
        " WHERE id = 'b-korr'")).fetchone()
    assert zeile['shipment_origin'] == 'DE'
    assert zeile['shipment_origin_state'] is None
    await db.close()


@pytest.mark.asyncio
async def test_gemeinsames_setzen_von_wert_und_zustand_verfaellt_nicht(tmp_path):
    # Die Gegenprobe: wer beides in einem Statement setzt (Sync-Heilung, Backfill),
    # weiss, was er tut - dort darf der Zustand nicht wegfallen.
    db = await _db(tmp_path)
    await _beleg(db, 'b-heil', None, 'unresolved')
    await db.commit()

    await db.execute(
        "UPDATE belegtransaktion SET shipment_origin = 'AT',"
        " shipment_origin_state = 'resolved' WHERE id = 'b-heil'")
    await db.commit()

    zeile = await (await db.execute(
        "SELECT shipment_origin, shipment_origin_state FROM belegtransaktion"
        " WHERE id = 'b-heil'")).fetchone()
    assert (zeile['shipment_origin'], zeile['shipment_origin_state']) == ('AT', 'resolved')
    await db.close()


@pytest.mark.asyncio
async def test_ein_update_ohne_herkunftsaenderung_laesst_den_zustand_stehen(tmp_path):
    # Ein Routine-Resync schreibt Beträge und Adressen neu, ohne die Herkunft zu ändern.
    # Der Zustand muss das überleben, sonst verfiele er bei jedem Lauf.
    db = await _db(tmp_path)
    await _beleg(db, 'b-ruhig', 'DE', 'resolved')
    await db.commit()

    await db.execute("UPDATE belegtransaktion SET netto = 200.00 WHERE id = 'b-ruhig'")
    await db.commit()

    zeile = await (await db.execute(
        "SELECT shipment_origin_state FROM belegtransaktion WHERE id = 'b-ruhig'")).fetchone()
    assert zeile['shipment_origin_state'] == 'resolved'
    await db.close()


@pytest.mark.asyncio
async def test_kein_zustand_bleibt_zulaessig(tmp_path):
    # NULL heisst "nicht bestimmt" und muss erlaubt bleiben: Belege ausserhalb von
    # WooCommerce und Altbestand, den der Backfill nicht sicher einordnen kann. Kein
    # Leser darf daraus etwas ableiten - genau das schafft dieses Feld ab.
    db = await _db(tmp_path)
    await _beleg(db, 'b-ohne', None, None)
    await _beleg(db, 'b-ohne-mit-wert', 'AT', None)
    await db.commit()
    anzahl = await (await db.execute('SELECT COUNT(*) AS n FROM belegtransaktion')).fetchone()
    assert anzahl['n'] == 2
    await db.close()
