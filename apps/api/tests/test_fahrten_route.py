"""ASGI mit isolierter Datenbank, ohne Server, Lebenszyklus oder Produktivzugriff."""
from pathlib import Path

import aiosqlite
import httpx
import pytest
import pytest_asyncio

from app.core import modules
from app.core.database import get_v2_db
from app.main import create_app

FIXTURES = Path(__file__).parent / 'fixtures' / 'fahrten'
MIGRATIONS = Path(__file__).parents[1] / 'migrations'


@pytest_asyncio.fixture
async def umgebung(tmp_path, monkeypatch):
    monkeypatch.setattr(modules, 'zustand_datei', lambda: tmp_path / 'module-state.json')
    modules._cache_verwerfen()
    async with aiosqlite.connect(':memory:') as db:
        db.row_factory = aiosqlite.Row
        await db.execute('PRAGMA foreign_keys = ON')
        # Nur Schema und synthetische Zeilen. Keine historischen Datenseeds.
        await db.execute('CREATE TABLE bank_transaction (id TEXT PRIMARY KEY, date TEXT, amount REAL, direction TEXT, counterparty TEXT, purpose TEXT)')
        await db.executescript((MIGRATIONS / '017_audit_log.sql').read_text())
        await db.executescript((MIGRATIONS / '109_fahrten_tankbuchungen.sql').read_text())
        await db.commit()
        app = create_app()

        async def test_db():
            try:
                yield db
                await db.commit()
            except Exception:
                await db.rollback()
                raise

        app.dependency_overrides[get_v2_db] = test_db
        try:
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
                yield client, db
        finally:
            modules._cache_verwerfen()


async def upload(client, art='fahrten', vorschau=False, inhalt=None, name='test.csv'):
    if inhalt is None:
        inhalt = (FIXTURES / f'{art}_beispiel.csv').read_bytes()
    return await client.post(f'/api/fahrten/import/{art}' + ('/vorschau' if vorschau else ''), files={'file': (name, inhalt, 'text/csv')})


async def anzahl(db, tabelle):
    async with db.execute(f'SELECT count(*) FROM {tabelle}') as cur:
        return (await cur.fetchone())[0]


@pytest.mark.asyncio
async def test_vorschau_schreibt_nichts_import_idempotent(umgebung):
    c, db = umgebung
    r = await upload(c, vorschau=True)
    assert r.status_code == 200 and r.json()['zaehler']['neu'] == 3
    assert await anzahl(db, 'fahrt') == await anzahl(db, 'audit_log') == 0
    assert (await upload(c)).json()['zaehler']['neu'] == 3
    assert (await upload(c)).json()['zaehler']['dublette'] == 3
    assert await anzahl(db, 'fahrt') == await anzahl(db, 'audit_log') == 3
    assert (await upload(c, vorschau=True)).json()['zaehler']['dublette'] == 3


@pytest.mark.asyncio
async def test_identische_zeilen_bleiben_zwei_und_nicht_vier(umgebung):
    c, db = umgebung
    inhalt = b'datum;betrag\n2026-02-03;12,34\n2026-02-03;12,34'
    assert (await upload(c, 'tankbuchungen', inhalt=inhalt)).json()['zaehler']['neu'] == 2
    assert (await upload(c, 'tankbuchungen', inhalt=inhalt)).json()['zaehler']['dublette'] == 2
    assert await anzahl(db, 'tankbuchung') == 2


@pytest.mark.asyncio
async def test_patch_checks_bestaetigung_loeschen_und_audit(umgebung):
    c, db = umgebung
    await upload(c)
    await upload(c, 'tankbuchungen')
    fahrten = (await c.get('/api/fahrten/fahrten?monat=2026-02')).json()['fahrten']
    tanks = (await c.get('/api/fahrten/tankbuchungen?monat=2026-02')).json()
    t = next(t for t in tanks if t['datum'] == '2026-02-03')
    f = next(f for f in fahrten if f['abfahrt'] == '08:15')
    pfad = f"/api/fahrten/tankbuchungen/{t['id']}"
    assert t['klassifikation'] == 'privat'
    assert (await c.patch(pfad, json={'klassifikation': 'betrieblich', 'erledigt': True})).status_code == 422
    falsch = next(f for f in fahrten if f['datum'] == '2026-02-08')
    assert (await c.patch(pfad, json={'bestaetigte_fahrt_id': falsch['id']})).status_code == 422
    assert (await c.patch(pfad, json={'bestaetigte_fahrt_id': 'fehlt'})).status_code == 422
    r = await c.patch(pfad, json={'klassifikation': 'betrieblich', 'erledigt': True, 'bestaetigte_fahrt_id': f['id']})
    assert r.status_code == 200 and r.json()['bestaetigte_fahrt_updated_at']
    assert (await c.delete(f"/api/fahrten/fahrten/{f['id']}")).status_code == 204
    t = next(t for t in (await c.get('/api/fahrten/tankbuchungen?monat=2026-02')).json() if t['datum'] == '2026-02-03')
    assert t['bestaetigte_fahrt_id'] is None and t['erledigt'] == 0
    assert await anzahl(db, 'audit_log') == 8
    assert (await c.delete(pfad)).status_code == 204
    assert (await c.delete(pfad)).status_code == 404


@pytest.mark.asyncio
async def test_fahrt_aenderung_entzieht_bestaetigung(umgebung):
    c, db = umgebung
    await upload(c)
    await upload(c, 'tankbuchungen')
    z = (await c.get('/api/fahrten/abgleich?monat=2026-02')).json()['zeilen'][0]
    fid, tid = z['fahrt']['id'], z['tankbuchung']['id']
    assert (await c.patch(f'/api/fahrten/tankbuchungen/{tid}', json={'bestaetigte_fahrt_id': fid, 'klassifikation': 'betrieblich', 'erledigt': True})).status_code == 200
    await db.execute('UPDATE fahrt SET ziel = ? WHERE id = ?', ('Zimtwiese', fid))
    await db.commit()
    z = (await c.get('/api/fahrten/abgleich?monat=2026-02')).json()['zeilen'][0]
    assert not z['bestaetigt'] and z['tankbuchung']['erledigt'] == 0 and z['status'] == 'OFFEN'


@pytest.mark.asyncio
async def test_bankimport_kartendatum_idempotenz_keine_bankmutation(umgebung):
    c, db = umgebung
    await db.execute("INSERT INTO bank_transaction VALUES ('b','2026-03-03',42.50,'outflow','Tankstelle','Tankstelle//Wolkensteg/DE 28-02-2026T09:30')")
    await db.execute("INSERT INTO bank_transaction VALUES ('zufluss','2026-02-28',42.50,'inflow','Tankstelle','Erstattung')")
    await db.commit()
    kandidaten = (await c.get('/api/fahrten/bank-kandidaten?monat=2026-02')).json()
    assert len(kandidaten) == 1 and kandidaten[0]['bank_transaction_id'] == 'b'
    assert (await c.post('/api/fahrten/bank-import', json={'bank_transaction_ids': ['b']})).json()['neu'] == 1
    assert (await c.post('/api/fahrten/bank-import', json={'bank_transaction_ids': ['b']})).json()['dublette'] == 1
    assert (await c.post('/api/fahrten/bank-import', json={'bank_transaction_ids': ['zufluss']})).status_code == 422
    assert (await c.get('/api/fahrten/bank-kandidaten?monat=2026-02')).json() == []
    assert await anzahl(db, 'tankbuchung') == await anzahl(db, 'audit_log') == 1
    assert await anzahl(db, 'bank_transaction') == 2
    async with db.execute("SELECT amount, direction FROM bank_transaction WHERE id='b'") as cur:
        assert tuple(await cur.fetchone()) == (42.5, 'outflow')


@pytest.mark.asyncio
async def test_bankimport_bei_fehler_atomar(umgebung):
    c, db = umgebung
    await db.execute("INSERT INTO bank_transaction VALUES ('b','2026-02-03',42.50,NULL,'Tankstelle','Kauf')")
    await db.commit()
    r = await c.post('/api/fahrten/bank-import', json={'bank_transaction_ids': ['b', 'fehlt']})
    assert r.status_code == 422
    assert await anzahl(db, 'tankbuchung') == await anzahl(db, 'audit_log') == 0
    assert (await c.post('/api/fahrten/bank-import', json={'bank_transaction_ids': ['b'] * 501})).status_code == 422


@pytest.mark.asyncio
async def test_fehler_spiegeln_keinen_inhalt_und_limits(umgebung):
    c, _ = umgebung
    geheim = 'GEHEIMER_TESTINHALT'
    for r in [await upload(c, inhalt=geheim.encode()), await upload(c, name=geheim + '.pdf'),
              await c.patch('/api/fahrten/tankbuchungen/x', json={'klassifikation': geheim}),
              await c.get('/api/fahrten/fahrten', params={'monat': geheim})]:
        assert r.status_code == 422 and geheim not in r.text
    r = await upload(c, inhalt=b'x' * (5 * 1024 * 1024 + 1))
    assert r.status_code == 413
    r = await upload(c, inhalt=f'datum;km;betrieblich\n{geheim};1;ja'.encode())
    assert r.json()['zaehler']['fehler'] == 1 and geheim not in r.text
    assert (await c.patch('/api/fahrten/tankbuchungen/x', json={'erledigt': 'false'})).status_code == 422
    assert (await c.patch('/api/fahrten/tankbuchungen/x', json={'vorsteuer': 1})).status_code == 422


@pytest.mark.asyncio
async def test_abgeschaltetes_modul_sperrt_lesen_und_schreiben(umgebung):
    c, db = umgebung
    modules.setze_aktiv('fahrten', False)
    assert (await upload(c)).status_code == 404
    assert (await c.get('/api/fahrten/abgleich?monat=2026-02')).status_code == 404
    assert (await c.post('/api/fahrten/bank-import', json={'bank_transaction_ids': ['x']})).status_code == 404
    assert await anzahl(db, 'fahrt') == 0


@pytest.mark.asyncio
async def test_monatssummen_und_jahrespauschale(umgebung):
    c, _ = umgebung
    await upload(c)
    m = (await c.get('/api/fahrten/fahrten?monat=2026-02')).json()
    assert m['km_gesamt'] == '308.0' and m['pauschale']['pauschale'] == '85.50'
    p = (await c.get('/api/fahrten/pauschale?jahr=2026')).json()
    assert len(p) == 12 and p[0]['pauschale'] is None and p[1]['pauschale'] == '85.50'
