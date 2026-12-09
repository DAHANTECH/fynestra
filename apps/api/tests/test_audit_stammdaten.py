"""Stammdaten mit Steuerwirkung schreiben ins audit_log (ADR-015).

Lieferantenland, § 13b-Satz, Prüfvorbehalt, biz_share sowie Land und USt-IdNr eines Kunden
bestimmen Vorsteuer, § 13b-Kennzahlen, Einnahmen-Klärung und Paketsperre. Jede Änderung über die
App muss nachvollziehbar bleiben; protokolliert wird genau, was sich geändert hat. Nur
synthetische Werte.
"""
import json

import aiosqlite
import httpx
import pytest

from app.core.database import _run_migrations, get_v2_db
from app.main import app
from app.repositories.customer_duplicate_repo import merge_customers
from app.repositories.customer_repo import update_customer
from app.repositories.invoice_repo import PositionInput, update_invoice
from app.repositories.vendor_repo import create_vendor, delete_vendor, update_vendor
from app.services.tax_13b import TR_13B_SONST

from tests.test_customer_duplicate_repo import _db as _dubletten_db
from tests.test_customer_sha_repo import _db as _kunden_db
from tests.test_vendor_repo import _setup_db as _lieferanten_db

_AUDIT_LOG = """
    CREATE TABLE audit_log (
        id TEXT PRIMARY KEY, entity_type TEXT NOT NULL, entity_id TEXT NOT NULL,
        action TEXT NOT NULL, changed_at TEXT NOT NULL DEFAULT (datetime('now')), actor TEXT,
        before_json TEXT, after_json TEXT, reason TEXT, reversal_of TEXT);
"""


async def _protokoll(db: aiosqlite.Connection, entity_type: str) -> list[tuple]:
    rows = await (await db.execute(
        'SELECT entity_id, action, before_json, after_json, reason FROM audit_log '
        'WHERE entity_type = ? ORDER BY entity_id, rowid', (entity_type,))).fetchall()
    return [(r[0], r[1], json.loads(r[2]) if r[2] else None, json.loads(r[3]) if r[3] else None,
             r[4]) for r in rows]


async def _klaerung_db() -> aiosqlite.Connection:
    db = await aiosqlite.connect(':memory:')
    await db.executescript(
        """
        CREATE TABLE vendor (id TEXT PRIMARY KEY, name TEXT, land TEXT);
        CREATE TABLE belegtransaktion (
            id TEXT PRIMARY KEY, vendor_id TEXT, source TEXT, type TEXT,
            is_cancelled INTEGER DEFAULT 0, ust_rate REAL, ust_amount REAL, tax_rate_id TEXT,
            needs_review INTEGER DEFAULT 0);
        """ + _AUDIT_LOG + """
        INSERT INTO vendor VALUES ('v-cloud', 'Cloud Inc.', '');
        INSERT INTO belegtransaktion (id, vendor_id, source, type, ust_rate, ust_amount, tax_rate_id)
        VALUES ('b-offen-1', 'v-cloud', 'lexoffice', 'expense', 0.19, 0, NULL),
               ('b-offen-2', 'v-cloud', 'lexoffice', 'expense', 0.19, 0, NULL),
               ('b-schon-eingeordnet', 'v-cloud', 'lexoffice', 'expense', 0.19, 0, 'tr-alt'),
               ('b-mit-ust', 'v-cloud', 'lexoffice', 'expense', 0.19, 19.0, NULL);
        """
    )
    await db.commit()
    return db


async def _entscheide(db: aiosqlite.Connection, body: dict) -> httpx.Response:
    app.dependency_overrides[get_v2_db] = lambda: db
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url='http://test') as client:
            return await client.post('/api/classification/vendor', json=body)
    finally:
        app.dependency_overrides.pop(get_v2_db, None)


@pytest.mark.asyncio
async def test_belegklaerung_protokolliert_lieferantenland_und_genau_die_eingeordneten_belege():
    db = await _klaerung_db()
    antwort = await _entscheide(db, {'vendor_id': 'v-cloud', 'action': 'classify', 'land': 'US'})
    assert antwort.status_code == 200, antwort.text[:300]
    assert antwort.json()['belege_updated'] == 2
    assert await _protokoll(db, 'vendor') == [
        ('v-cloud', 'update', {'land': ''}, {'land': 'US'}, 'belegklaerung')]
    # Nur die zwei eben eingeordneten Belege; der schon eingeordnete und der mit gebuchter USt
    # bleiben unberührt und ohne Eintrag.
    assert await _protokoll(db, 'belegtransaktion') == [
        (bid, 'update', {'tax_rate_id': None}, {'tax_rate_id': TR_13B_SONST}, 'belegklaerung')
        for bid in ('b-offen-1', 'b-offen-2')]
    await db.close()


@pytest.mark.asyncio
async def test_belegklaerung_protokolliert_den_pruefvorbehalt_je_beleg():
    db = await _klaerung_db()
    antwort = await _entscheide(db, {'vendor_id': 'v-cloud', 'action': 'review'})
    assert antwort.status_code == 200, antwort.text[:300]
    assert antwort.json()['belege_updated'] == 2
    assert await _protokoll(db, 'belegtransaktion') == [
        (bid, 'update', {'needs_review': 0}, {'needs_review': 1}, 'belegklaerung')
        for bid in ('b-offen-1', 'b-offen-2')]
    assert await _protokoll(db, 'vendor') == []
    # Ein zweiter Klick ändert nichts mehr und schreibt deshalb auch nichts.
    await _entscheide(db, {'vendor_id': 'v-cloud', 'action': 'review'})
    assert len(await _protokoll(db, 'belegtransaktion')) == 2
    await db.close()


_STAMM = {'name': 'Test Vendor', 'category_id': 'software', 'status': 'active', 'rhythm': 'monthly',
          'price_netto': 10.0, 'biz_share': 1.0, 'ausgaben_typ': 'abo', 'land': 'DE'}


@pytest.mark.asyncio
async def test_lieferantenstamm_protokolliert_nur_geaenderte_felder():
    db = await _lieferanten_db()
    await update_vendor(db, 'vendor-1', {**_STAMM, 'land': 'AT', 'biz_share': 0.5})
    assert await _protokoll(db, 'vendor') == [
        ('vendor-1', 'update', {'biz_share': 1.0, 'land': 'DE'}, {'biz_share': 0.5, 'land': 'AT'},
         None)]
    # Unverändert noch einmal gespeichert: kein weiterer Eintrag.
    await update_vendor(db, 'vendor-1', {**_STAMM, 'land': 'AT', 'biz_share': 0.5})
    assert len(await _protokoll(db, 'vendor')) == 1
    await db.close()


@pytest.mark.asyncio
async def test_lieferant_anlegen_und_loeschen_steht_im_protokoll():
    db = await _lieferanten_db()
    neu = await create_vendor(db, {**_STAMM, 'name': 'Neu GmbH'})
    assert await delete_vendor(db, neu.id) == 1
    eintraege = await _protokoll(db, 'vendor')
    assert [e[1] for e in eintraege] == ['create', 'tombstone']
    assert eintraege[0][3]['land'] == 'DE' and eintraege[0][3]['name'] == 'Neu GmbH'
    assert eintraege[1][2]['land'] == 'DE' and eintraege[1][2]['name'] == 'Neu GmbH'
    await db.close()


@pytest.mark.asyncio
async def test_kundenstamm_protokolliert_land_und_ust_idnr():
    db = await _kunden_db()
    await db.execute(
        "INSERT INTO customer (id, name, email, land, status, external_source, external_id) "
        "VALUES ('cust_1', 'Muster Handel', 'k@example.com', 'DE', 'active', 'woocommerce', 'wc_1')")
    await db.commit()
    await update_customer(db, 'cust_1', {'name': 'Muster Handel', 'land': 'BG',
                                         'ust_idnr': 'BG999999999'}, review_reason='igl_pruefung')
    assert await _protokoll(db, 'customer') == [
        ('cust_1', 'update', {'land': 'DE', 'ust_idnr': None},
         {'land': 'BG', 'ust_idnr': 'BG999999999'}, 'igl_pruefung')]
    await db.close()


@pytest.mark.asyncio
async def test_kundenstamm_vergleicht_gespeicherte_werte_nicht_die_anzeige():
    """Die Kundenanzeige führt als Namen den Anzeigenamen, sobald einer gesetzt ist. Das Protokoll
    muss am gespeicherten Namen messen, sonst bliebe eine echte Namensänderung ohne Eintrag."""
    db = await _kunden_db()
    await db.execute(
        "INSERT INTO customer (id, name, display_name, land, status, external_source, external_id) "
        "VALUES ('cust_2', 'Alt GmbH', 'Anzeige', 'DE', 'active', 'woocommerce', 'wc_2')")
    await db.commit()
    await update_customer(db, 'cust_2', {'name': 'Neu GmbH', 'display_name': 'Anzeige'})
    assert await _protokoll(db, 'customer') == [
        ('cust_2', 'update', {'name': 'Alt GmbH'}, {'name': 'Neu GmbH'}, None)]
    await db.close()


@pytest.mark.asyncio
async def test_zusammenfuehren_protokolliert_uebernommene_stammdaten_und_umgehaengte_belege():
    """Der Hauptkunde übernimmt fehlende Angaben (hier die USt-IdNr), die Belege des Nebenkunden
    wandern zu ihm - beides verändert Einnahmen-Klärung und igL und gehört ins Protokoll."""
    db = await _dubletten_db()
    await db.executemany(
        "INSERT INTO customer (id, name, land, ust_idnr, status, external_source, external_id) "
        "VALUES (?, ?, ?, ?, 'active', ?, ?)",
        [('k-haupt', 'Muster Handel', 'DE', None, 'woocommerce', 'wc_1'),
         ('k-neben', 'Muster Handel GmbH', 'DE', 'DE000000000', 'partner_seed', 'seed_1')])
    await db.execute("INSERT INTO belegtransaktion (id, type, customer_id, date, netto, brutto) "
                     "VALUES ('b-1', 'income', 'k-neben', '2026-08-01', 100, 119)")
    await db.commit()
    await merge_customers(db, 'k-haupt', 'k-neben', reason='gleiche Firma')

    kunden = {e[0]: e for e in await _protokoll(db, 'customer')}
    assert kunden['k-haupt'][2]['ust_idnr'] is None
    assert kunden['k-haupt'][3]['ust_idnr'] == 'DE000000000'
    assert kunden['k-haupt'][4] == 'customer_merge: gleiche Firma'
    assert kunden['k-neben'][3] == {'merged_into_customer_id': 'k-haupt', 'status': 'inactive'}
    assert await _protokoll(db, 'belegtransaktion') == [
        ('b-1', 'update', {'customer_id': 'k-neben'}, {'customer_id': 'k-haupt'},
         'customer_merge: gleiche Firma')]
    await db.close()


@pytest.mark.asyncio
async def test_rechnung_bearbeiten_protokolliert_den_kundenwechsel():
    """Der Kunde einer Ausgangsrechnung bestimmt ihre Einordnung (Land, USt-IdNr). Ein Wechsel
    beim Bearbeiten steht im Protokoll; unveränderte Beträge erzeugen keinen Eintrag."""
    db = await aiosqlite.connect(':memory:')
    db.row_factory = aiosqlite.Row
    await _run_migrations(db)
    await db.executemany('INSERT INTO customer (id, name, land) VALUES (?, ?, ?)',
                         [('k-alt', 'Alt Kunde', 'DE'), ('k-neu', 'Neu Kunde', 'AT')])
    await db.execute(
        "INSERT INTO belegtransaktion (id, type, customer_id, date, year, month, source, netto, "
        "brutto, ust_amount, ust_rate, is_cancelled) "
        "VALUES ('r-1', 'income', 'k-alt', '2026-08-03', 2026, 8, 'manual', 100, 119, 19, 0.19, 0)")
    await db.commit()
    positionen = [PositionInput(description='Beratung', quantity=1, unit_price_netto=100.0,
                                ust_rate=0.19)]
    await update_invoice(db, 'r-1', 'k-neu', '2026-08-03', 2026, 8, None, None, None, positionen)
    assert await _protokoll(db, 'belegtransaktion') == [
        ('r-1', 'update', {'customer_id': 'k-alt'}, {'customer_id': 'k-neu'},
         'rechnung_bearbeitet')]

    # Eine WooCommerce-Rechnung ist geschützt: nichts geändert, nichts protokolliert.
    await db.execute(
        "INSERT INTO belegtransaktion (id, type, customer_id, date, year, month, source, netto, "
        "brutto, ust_amount, ust_rate, is_cancelled) "
        "VALUES ('wc-1', 'income', 'k-alt', '2026-08-04', 2026, 8, 'woocommerce', 50, 59.5, 9.5, "
        "0.19, 0)")
    await db.commit()
    assert await update_invoice(db, 'wc-1', 'k-neu', '2026-08-04', 2026, 8, None, None, None,
                                positionen) is None
    kunde = await (await db.execute(
        "SELECT customer_id FROM belegtransaktion WHERE id = 'wc-1'")).fetchone()
    assert kunde[0] == 'k-alt'
    assert [e[0] for e in await _protokoll(db, 'belegtransaktion')] == ['r-1']
    await db.close()
