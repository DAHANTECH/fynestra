"""Jahresendplanung mit erfundenen Daten, echten Migrationen und isolierter ASGI-API."""
import datetime
import json
import sqlite3

import yaml

import aiosqlite
from httpx import ASGITransport, AsyncClient
import pytest
import pytest_asyncio

from app.api.routes import fristen_quelle
from app.core import database
from app.core.database import get_v2_db
from app.main import app
from app.repositories import finance_cockpit_repo


@pytest.fixture(autouse=True)
def fristendatei(tmp_path, monkeypatch):
    pfad = tmp_path / 'fristen.yaml'
    monkeypatch.setattr(fristen_quelle, 'fristen_pfad', lambda: pfad)
    return pfad


@pytest_asyncio.fixture
async def connection(tmp_path, monkeypatch):
    monkeypatch.setenv('FYNESTRA_RULES_FILE', str(tmp_path / 'keine-regeln.json'))
    async with aiosqlite.connect(tmp_path / 'jahresende.sqlite') as db:
        db.row_factory = aiosqlite.Row
        await db.execute('PRAGMA foreign_keys = ON')
        await database._run_migrations(db)
        await database._run_migrations(db)
        yield db


@pytest_asyncio.fixture
async def client(connection):
    async def override():
        try:
            yield connection
            await connection.commit()
        except Exception:
            await connection.rollback()
            raise
    vorher = app.dependency_overrides.copy()
    app.dependency_overrides[get_v2_db] = override
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
            yield client
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(vorher)


def position(**patch):
    return {'id': 'ware', 'name': 'Büromaterial', 'betrag': 2000, 'art': 'ware',
            'pflicht': True, 'an': False, 'wann': 'jetzt', **patch}


def plan():
    return {
        'jahr': 2026, 'kontostand': 80000, 'gewinnOhneEntscheidungen': 100000,
        'vorauszahlungenEst': 10000, 'vorauszahlungenGewst': 8000,
        'krankenkasseJahr': 10000, 'abzugsanteilKrankenkasse': 0.96,
        'sonderausgabenPauschale': 36, 'hebesatz': 400, 'weitereOffeneSteuern': 2000,
        'familienLizenz': {'betragJahr': 6000, 'empfaengerUebrigesZvE': 20000},
        'zusatzAbschreibung': 1000, 'investitionsabzug': 2000, 'material': 1000, 'puffer': 4000,
        'positionen': [position()], 'entnahmeMonat': 2000, 'krankenkasseMonat': 800,
        'fixkostenMonat': 1000, 'lizenzMonat': 500, 'vorsorgeMonat': 100, 'etfMonat': 200,
        'ueberschussPlanMonat': 8000, 'ueberschussRuhigMonat': 4000,
        'vorauszahlungenFolgejahr': {'gewstQuartal': 2000, 'estQuartal': 3000, 'ustSondervorauszahlung': 1000},
        'gewstRuecklage': True, 'estRuecklage': True, 'vzLueckeRuecklage': True,
    }


@pytest.mark.asyncio
async def test_put_get_rundlauf_ersetzt_nur_das_jahr(client, connection):
    assert (await client.get('/api/jahresendrechner/2026')).json() is None
    daten = plan()
    response = await client.put('/api/jahresendrechner/2026', json=daten)
    assert response.status_code == 200, response.text
    daten['revision'] = 1
    assert response.json() == daten
    assert (await client.get('/api/jahresendrechner/2026')).json() == daten
    assert (await client.put('/api/jahresendrechner/2027', json={'jahr': 2027})).status_code == 200
    daten['positionen'][0]['an'] = True
    assert (await client.put('/api/jahresendrechner/2026', json=daten)).status_code == 200
    daten['revision'] = 2
    assert (await client.get('/api/jahresendrechner/2026')).json() == daten
    assert (await client.get('/api/jahresendrechner/2027')).json() == {'jahr': 2027, 'revision': 1}
    rows = await (await connection.execute('SELECT aktualisiert_am FROM jahresendrechner_plan')).fetchall()
    assert len(rows) == 2 and all(r[0] for r in rows)


@pytest.mark.asyncio
@pytest.mark.parametrize('daten', [
    {'revision': -1}, {'revision': True}, {'revision': 1.5}, {'revision': '0'},
    {'vergleich': {'revision': 0}}, [], 'Text', 100, None, {'krankenkasseJahr': -1}, {'kontostand': '100'}, {'kontostand': True},
    {'jahr': 2027}, {'jahr': True}, {'jahr': 2026.0}, {'abzugsanteilKrankenkasse': 2},
    {'positionen': {}}, {'positionen': [position(id=str(i)) for i in range(201)]},
    {'positionen': [position(), position()]}, {'positionen': [position(betrag=-100)]},
    {'positionen': [position(art='falsch')]}, {'positionen': [position(wann='später')]},
    {'positionen': [position(an='ja')]}, {'positionen': [position(id=[])]},
    {'positionen': [{}]}, {'familienLizenz': {'betragJahr': -100, 'empfaengerUebrigesZvE': 0}},
    {'vorauszahlungenFolgejahr': {'gewstQuartal': 0}}, {'estRuecklage': 1},
])
async def test_validierung_422_ohne_speicherung(client, connection, daten):
    response = await client.put('/api/jahresendrechner/2026', json=daten)
    assert response.status_code == 422, response.text
    assert (await (await connection.execute('SELECT COUNT(*) FROM jahresendrechner_plan')).fetchone())[0] == 0


@pytest.mark.asyncio
async def test_abwahlschalter_in_plan_und_vergleich_sind_optionale_booleans(client):
    felder = ['materialAktiv', 'lizenzAktiv', 'investitionsabzugAktiv', 'zusatzAbschreibungAktiv']
    for revision, an in enumerate((False, True)):
        stand = {**plan(), **dict.fromkeys(felder, an)}
        daten = {**stand, 'vergleich': stand, 'revision': revision}
        antwort = await client.put('/api/jahresendrechner/2026', json=daten)
        assert antwort.status_code == 200, antwort.text
        daten['revision'] += 1
        assert (await client.get('/api/jahresendrechner/2026')).json() == daten
    for feld in felder:
        for falsch in (1, 'false', None):
            for patch in ({feld: falsch}, {'vergleich': {feld: falsch}}):
                antwort = await client.put('/api/jahresendrechner/2026', json={**plan(), **patch})
                assert antwort.status_code == 422, antwort.text
                assert (await client.get('/api/jahresendrechner/2026')).json() == daten
    # Bestandspläne ohne die neuen Felder bleiben gültig.
    assert (await client.put('/api/jahresendrechner/2026', json={**plan(), 'revision': daten['revision']})).status_code == 200


@pytest.mark.asyncio
@pytest.mark.parametrize('wert', ['NaN', 'Infinity', '-Infinity', '1e999'])
async def test_nicht_endliche_beträge_422(client, wert):
    for content in ('{"kontostand":' + wert + '}',
                    '{"familienLizenz":{"betragJahr":' + wert + ',"empfaengerUebrigesZvE":0}}'):
        response = await client.put('/api/jahresendrechner/2026', content=content,
                                    headers={'Content-Type': 'application/json'})
        assert response.status_code == 422, response.text


@pytest.mark.asyncio
@pytest.mark.parametrize('jahr', [1999, 2101])
async def test_jahresgrenzen(client, jahr):
    assert (await client.get(f'/api/jahresendrechner/{jahr}')).status_code == 422
    assert (await client.get(f'/api/jahresendrechner/{jahr}/ist')).status_code == 422
    assert (await client.put(f'/api/jahresendrechner/{jahr}', json={})).status_code == 422


@pytest.mark.asyncio
async def test_leere_datenbank_liefert_nulls(client):
    response = await client.get('/api/jahresendrechner/2026/ist')
    assert response.status_code == 200, response.text
    assert all(v['wert'] is None and v['quelle'] == 'nicht ermittelbar' and v['stand'] is None
               for k, v in response.json().items() if k != 'vorauszahlungenFolgejahr')
    assert response.json()['ueberschussRuhigMonat']['monatswerte'] == []


async def bank(db, id, monat, betrag, richtung, zweck='', partei='Testbetrieb', jahr=2026):
    await db.execute(
        'INSERT INTO bank_transaction (id, date, month, year, amount, direction, purpose, counterparty, source_file) '
        'VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
        (id, f'{jahr}-{monat:02d}-10', monat, jahr, betrag, richtung, zweck, partei, 'test.csv'),
    )


@pytest.mark.asyncio
async def test_ist_aus_bank_belegen_und_firmenprofil(client, connection):
    db = connection
    await db.execute("INSERT INTO company_profile (id, legal_form, ust_mode, ust_rhythm, gewst_hebesatz, updated_at) "
                     "VALUES ('default', 'EU', 'ist', 'q', 400, '2026-03-01 12:00:00')")
    await db.execute("INSERT INTO finance_account_balance "
                     "(id, account_label, period_start, period_end, balance_date, balance, source_file, import_key) "
                     "VALUES ('saldo', 'Hauptkonto', '2025-12-01', '2025-12-31', '2025-12-31', 10000, 'test.csv', 'saldo')")
    await bank(db, 'eingang1', 1, 10000, 'inflow')
    await bank(db, 'ausgang1', 1, 2000, 'outflow')
    await bank(db, 'privat', 1, 1000, 'outflow', 'Privatentnahme')
    await bank(db, 'ust', 1, 1000, 'outflow', 'Umsatzsteuer 2025', 'Finanzamt')
    await bank(db, 'eingang2', 2, 6000, 'inflow')
    await bank(db, 'ausgang2', 2, 2000, 'outflow')
    await bank(db, 'gewst', 2, 1000, 'outflow', 'GewSt Vorauszahlung Q1 2026', 'Finanzamt')
    await bank(db, 'est', 2, 2000, 'outflow', 'ESt Vorauszahlung Q1 2026', 'Finanzamt')
    await bank(db, 'nachzahlung', 2, 1000, 'outflow', 'ESt Nachzahlung 2025', 'Finanzamt')
    await bank(db, 'später', 1, 1000, 'outflow', 'ESt Vorauszahlung Q4 2026', 'Finanzamt', jahr=2027)
    await db.execute("INSERT INTO customer (id, name) VALUES ('kunde', 'Testkunde')")
    await db.execute("INSERT INTO vendor (id, name, biz_share) VALUES ('lieferant', 'Testlieferant', 0.5)")
    for id, datum, status, netto, storno in [
        ('bezahlt', '2026-02-01', 'paid', 20000, 0), ('offen', None, 'open', 10000, 0),
        ('folgejahr', '2027-01-01', 'paid', 10000, 0), ('storno', '2026-02-01', 'paid', 10000, 1),
    ]:
        await db.execute("INSERT INTO belegtransaktion "
                         "(id, type, customer_id, date, month, year, netto, payment_status, bezahlt_am, is_cancelled) "
                         "VALUES (?, 'income', 'kunde', '2026-01-01', 1, 2026, ?, ?, ?, ?)",
                         (id, netto, status, datum, storno))
    await db.execute("INSERT INTO belegtransaktion (id, type, vendor_id, date, month, year, netto) "
                     "VALUES ('ausgabe', 'expense', 'lieferant', '2026-02-01', 2, 2026, 4000)")
    await db.commit()
    vorher = db.total_changes
    response = await client.get('/api/jahresendrechner/2026/ist')
    assert response.status_code == 200, response.text
    r = response.json()
    assert db.total_changes == vorher
    assert r['kontostand']['wert'] == 16000
    assert r['kontostand']['stand'] == '2026-02-10'
    assert r['gewinnBisher']['wert'] == 10000
    assert r['gewinnBisher']['belegsicht']['wert'] == 18000
    assert r['gewinnBisher']['monate'] == [
        {'monat': 1, 'ergebnis': 6000, 'anzahl': 4, 'unklarAnzahl': 0, 'zaehlt': True},
        {'monat': 2, 'ergebnis': 4000, 'anzahl': 5, 'unklarAnzahl': 0, 'zaehlt': True},
    ]
    assert r['gewinnBisher']['unklarAnzahl'] == 0
    assert r['gewinnBisher']['quelle'] == 'Kontoauszug nach Zufluss/Abfluss (§ 11 EStG)'
    assert r['gewinnBisher']['stand'] == '2026-02-10'
    assert r['vorauszahlungenEst']['wert'] == 2000
    assert r['vorauszahlungenGewst']['wert'] == 1000
    assert r['vorauszahlungenFolgejahr']['wert'] is None
    assert r['hebesatz'] == {'wert': 400, 'quelle': 'Firmenprofil: gewst_hebesatz', 'stand': '2026-03-01'}
    assert r['ueberschussRuhigMonat']['wert'] == 8000
    assert [m['saldo'] for m in r['ueberschussRuhigMonat']['monatswerte']] == [8000, 4000]
    assert all(v['quelle'] and v['stand'] for v in r.values() if v['wert'] is not None)


@pytest.mark.asyncio
async def test_mehrdeutige_zahlungen_und_richtung_bleiben_null(client, connection):
    await bank(connection, 'mehrdeutig', 1, 1000, 'outflow', 'ESt 2026', 'Finanzamt')
    await bank(connection, 'richtung', 1, 1000, None)
    await connection.commit()
    r = (await client.get('/api/jahresendrechner/2026/ist')).json()
    assert r['vorauszahlungenEst']['wert'] is None
    assert r['kontostand']['wert'] is None
    assert r['ueberschussRuhigMonat']['wert'] is None
    assert r['ueberschussRuhigMonat']['monatswerte'][0]['saldo'] is None


@pytest.mark.asyncio
async def test_ist_sperrt_schreiben_auch_im_repository(client, connection, monkeypatch):
    async def schreibversuch(db, jahr):
        with pytest.raises(sqlite3.OperationalError, match='readonly'):
            await db.execute("INSERT INTO jahresendrechner_plan (jahr, daten) VALUES (2026, '{}')")
        return {}, 0, None, None
    monkeypatch.setattr(finance_cockpit_repo, 'fetch_bank_months', schreibversuch)
    assert (await client.get('/api/jahresendrechner/2026/ist')).status_code == 200
    assert (await client.put('/api/jahresendrechner/2026', json={})).status_code == 200


@pytest.mark.asyncio
async def test_vergleich_mit_materialschalter_wird_gespeichert(tmp_path):
    async with aiosqlite.connect(tmp_path / 'vergleich.sqlite') as db:
        db.row_factory = aiosqlite.Row
        await database._run_migrations(db)

        async def override_db():
            yield db
            await db.commit()

        app.dependency_overrides[get_v2_db] = override_db
        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
                stand = {'jahr': 2026, 'kontostand': 1000, 'materialAktiv': False, 'positionen': []}
                antwort = await client.put('/api/jahresendrechner/2026', json={**stand, 'vergleich': stand})
                assert antwort.status_code == 200, antwort.text
                verschachtelt = {**stand, 'vergleich': {**stand, 'vergleich': stand}}
                assert (await client.put('/api/jahresendrechner/2026', json=verschachtelt)).status_code == 422
        finally:
            app.dependency_overrides.clear()


def schreibe_fristen(pfad, titel='1.500,00 EUR', art='est', quartale=4):
    fristen = [{'id': f'{art}-vz-2027-q{q}', 'titel': f'Vorauszahlung {titel}',
                'faellig': f'2027-{q * 3:02d}-10'} for q in range(1, quartale + 1)]
    pfad.write_text(yaml.safe_dump({'fristen': fristen}, allow_unicode=True), encoding='utf-8')
    return fristen


@pytest.mark.asyncio
async def test_fristen_vier_gleiche_quartale_und_sondervorauszahlung(client, fristendatei):
    fristen = schreibe_fristen(fristendatei)
    fristen += [{'id': f'gewst-vz-2027-q{q}', 'titel': 'GewSt 2.000,00 EUR',
                 'faellig': f'2027-{q * 3:02d}-15'} for q in range(1, 5)]
    fristen += [{'id': 'ust-svz-2027', 'titel': 'USt 2.349,00 EUR (Bescheid vom 01.12.2026)',
                 'faellig': '2027-02-10'},
                {'id': 'est-vz-2028-q1', 'titel': 'ESt 9.000,00 EUR', 'faellig': '2028-03-10'},
                {'id': 'est-vz-2027-q1-zusatz', 'titel': 'ESt 8.000,00 EUR', 'faellig': '2027-03-10'}]
    fristendatei.write_text(yaml.safe_dump({'fristen': fristen}), encoding='utf-8')
    vorher = fristendatei.read_bytes()
    r = (await client.get('/api/jahresendrechner/2026/ist')).json()['vorauszahlungenFolgejahr']
    assert r['wert'] == {'estQuartal': 1500, 'gewstQuartal': 2000, 'ustSondervorauszahlung': 2349}
    assert r['quelle'] == 'Steuerkalender: fristen.yaml'
    assert r['stand'] == datetime.datetime.fromtimestamp(fristendatei.stat().st_mtime).isoformat(timespec='seconds')
    assert len(r['eintraege']) == 9
    assert r['eintraege'][0] == {'id': 'ust-svz-2027', 'titel': fristen[8]['titel'],
                                 'faellig': '2027-02-10', 'betrag': 2349}
    assert r['hinweise'] == []
    assert fristendatei.read_bytes() == vorher


@pytest.mark.asyncio
async def test_fristen_abweichendes_quartal_bleibt_null_mit_einzelbeträgen(client, fristendatei):
    fristen = schreibe_fristen(fristendatei)
    fristen[-1]['titel'] = 'ESt 2.000,00 EUR'
    fristen.append({'id': 'ust-svz-2027', 'titel': 'USt 1.500,00 EUR', 'faellig': '2027-02-10'})
    fristendatei.write_text(yaml.safe_dump({'fristen': fristen}), encoding='utf-8')
    r = (await client.get('/api/jahresendrechner/2026/ist')).json()['vorauszahlungenFolgejahr']
    assert r['wert'] == {'estQuartal': None, 'gewstQuartal': None, 'ustSondervorauszahlung': 1500}
    hinweis = next(h for h in r['hinweise'] if h.startswith('estQuartal:'))
    assert 'est-vz-2027-q4: 2.000,00 EUR' in hinweis
    assert 'est-vz-2027-q1: 1.500,00 EUR' in hinweis


@pytest.mark.asyncio
@pytest.mark.parametrize('titel,erwartet', [
    ('1.500,00 EUR und 2.000,00 EUR', None), ('2.349,00 EUR (Bescheid vom 01.12.2026)', 2349),
    ('1500,00 EUR', None), ('1.50,00 EUR', None), ('1.500,0 EUR', None),
    ('-1.500,00 EUR', None), ('1,500.00 EUR', None), ('ohne Betrag', None), ('0,00 EUR', 0),
])
async def test_fristen_betrag_nur_bei_eindeutigem_deutschem_format(client, fristendatei, titel, erwartet):
    fristen = schreibe_fristen(fristendatei, titel)
    fristen.append({'id': 'ust-svz-2027', 'titel': titel, 'faellig': '2027-02-10'})
    fristendatei.write_text(yaml.safe_dump({'fristen': fristen}), encoding='utf-8')
    r = (await client.get('/api/jahresendrechner/2026/ist')).json()['vorauszahlungenFolgejahr']
    if erwartet is None:
        assert r['wert'] is None
    else:
        assert r['wert'] == {'estQuartal': erwartet, 'gewstQuartal': None, 'ustSondervorauszahlung': erwartet}
    assert all(e['betrag'] == erwartet for e in r['eintraege'])


@pytest.mark.asyncio
async def test_fristen_fehlendes_quartal_bleibt_null(client, fristendatei):
    schreibe_fristen(fristendatei, quartale=3)
    r = (await client.get('/api/jahresendrechner/2026/ist')).json()['vorauszahlungenFolgejahr']
    assert r['wert'] is None
    assert any('est-vz-2027-q4: fehlt' in h for h in r['hinweise'])
    assert len(r['eintraege']) == 3


@pytest.mark.asyncio
@pytest.mark.parametrize('inhalt', [None, b'fristen: [', b'[]', b'fristen: falsch',
                                   b'fristen: [{id: fehlt}]', b'\xff'])
async def test_fristen_fehlend_oder_ungültig_ohne_fehler(client, fristendatei, inhalt):
    if inhalt is not None:
        fristendatei.write_bytes(inhalt)
    response = await client.get('/api/jahresendrechner/2026/ist')
    assert response.status_code == 200
    assert response.json()['vorauszahlungenFolgejahr'] == {
        'wert': None, 'quelle': 'Steuerkalender: nicht verfügbar', 'stand': None, 'eintraege': [], 'hinweise': [],
    }


@pytest.mark.asyncio
@pytest.mark.parametrize('feld', ['kontostand', 'gewinnOhneEntscheidungen', 'ueberschussPlanMonat', 'ueberschussRuhigMonat'])
async def test_negative_salden_und_überschüsse_erlaubt(client, feld):
    response = await client.put('/api/jahresendrechner/2026', json={feld: -100})
    assert response.status_code == 200
    assert response.json()[feld] == -100


@pytest.mark.asyncio
@pytest.mark.parametrize('heute, letztes_datum, flags, mittel', [
    ('2026-03-15', '2026-03-31', [True, True, False], 150),
    ('2026-04-15', '2026-03-15', [True, True, False], 150),
    ('2026-04-15', '2026-03-31', [True, True, True], 200),
    ('2026-01-15', '2026-03-31', [False, False, False], None),
])
async def test_mittel_nur_abgeschlossene_monate(client, connection, monkeypatch, heute, letztes_datum, flags, mittel):
    class Testdatum(datetime.date):
        @classmethod
        def today(cls):
            return cls.fromisoformat(heute)
    monkeypatch.setattr(datetime, 'date', Testdatum)
    for monat in (1, 2, 3):
        await bank(connection, str(monat), monat, monat * 100, 'inflow')
    await connection.execute("UPDATE bank_transaction SET date = ? WHERE id = '3'", (letztes_datum,))
    await connection.commit()
    r = (await client.get('/api/jahresendrechner/2026/ist')).json()['ueberschussRuhigMonat']
    assert r['wert'] == mittel
    assert [m['abgeschlossen'] for m in r['monatswerte']] == flags
    assert len(r['monatswerte']) == 3


@pytest.mark.asyncio
@pytest.mark.parametrize('zahlungsdatum', ['2027-01-05', '2027-01-05 12:30:00'])
async def test_ausgabe_zählt_im_zahlungsjahr(client, connection, zahlungsdatum):
    await connection.execute("INSERT INTO vendor (id, name) VALUES ('lieferant', 'Testlieferant')")
    await connection.execute(
        "INSERT INTO belegtransaktion (id, type, vendor_id, date, month, year, netto, payment_date, bezahlt_am) "
        "VALUES ('ausgabe', 'expense', 'lieferant', '2026-12-20', 12, 2026, 250, ?, '2026-12-21')",
        (zahlungsdatum,),
    )
    await connection.commit()
    vorher = connection.total_changes
    for jahr, wert, anzahl in [(2026, None, 0), (2027, -250, 1)]:
        response = await client.get(f'/api/jahresendrechner/{jahr}/ist')
        assert response.status_code == 200, response.text
        gewinn = response.json()['gewinnBisher']
        assert gewinn['wert'] is None
        assert gewinn['belegsicht']['wert'] == wert
        assert gewinn['stand'] is None
        assert gewinn['belegeMitZahlungsdatum'] == anzahl
        assert gewinn['belegeNachRechnungsdatum'] == 0
        assert gewinn['quelle'] == 'nicht ermittelbar'
    assert connection.total_changes == vorher


@pytest.mark.asyncio
async def test_ausgabe_ohne_zahlungsdatum_zählt_nach_rechnungsdatum(client, connection):
    await connection.execute("INSERT INTO vendor (id, name, biz_share) VALUES ('lieferant', 'Testlieferant', 0.5)")
    await connection.execute(
        "INSERT INTO belegtransaktion (id, type, vendor_id, date, month, year, netto) "
        "VALUES ('ausgabe', 'expense', 'lieferant', '2026-12-20', 12, 2026, 400)"
    )
    await connection.commit()
    gewinn = (await client.get('/api/jahresendrechner/2026/ist')).json()['gewinnBisher']
    assert gewinn['wert'] is None
    assert gewinn['belegsicht']['wert'] == -200
    assert gewinn['stand'] is None
    assert gewinn['belegeMitZahlungsdatum'] == 0
    assert gewinn['belegeNachRechnungsdatum'] == 1


@pytest.mark.asyncio
@pytest.mark.parametrize('art,quelle,status,bezahlt,realisiert,wert,mit_zahlung,ohne_zahlung', [
    ('expense', 'manual', 'paid', '2027-01-05 12:00:00', None, -100, 1, 0),
    ('income', 'manual', 'paid', None, '2027-01-05 12:00:00', None, 0, 0),
    ('income', 'manual', 'paid', None, None, None, 0, 0),
    ('income', 'manual', 'open', '2027-01-05', None, None, 0, 0),
    ('income', 'lexoffice', 'paid', '2027-01-05', None, 100, 1, 0),
])
async def test_zahlungsmodus_behält_rückfälle_und_ausschlüsse(
    client, connection, art, quelle, status, bezahlt, realisiert, wert, mit_zahlung, ohne_zahlung,
):
    await connection.execute("INSERT INTO vendor (id, name) VALUES ('lieferant', 'Testlieferant')")
    await connection.execute("INSERT INTO customer (id, name) VALUES ('kunde', 'Testkunde')")
    await connection.execute(
        "INSERT INTO belegtransaktion "
        "(id, type, vendor_id, customer_id, date, month, year, netto, source, payment_status, bezahlt_am, realisiert_am) "
        "VALUES ('beleg', ?, ?, ?, '2026-12-20', 12, 2026, 100, ?, ?, ?, ?)",
        (art, 'lieferant' if art == 'expense' else None, 'kunde' if art == 'income' else None,
         quelle, status, bezahlt, realisiert),
    )
    await connection.commit()
    gewinn = (await client.get('/api/jahresendrechner/2027/ist')).json()['gewinnBisher']
    assert gewinn['wert'] is None
    assert gewinn['belegsicht']['wert'] == wert
    assert gewinn['belegeMitZahlungsdatum'] == mit_zahlung
    assert gewinn['belegeNachRechnungsdatum'] == ohne_zahlung


@pytest.mark.asyncio
async def test_bankgewinn_centgenau_ohne_belege_mit_unklaren_zahlungen(client, connection):
    await bank(connection, 'kunde', 1, 119.19, 'inflow')
    await bank(connection, 'uva', 1, 19.19, 'outflow', 'UVA', 'Finanzamt')
    await bank(connection, 'erstattung', 2, 10.05, 'inflow', 'Umsatzsteuer Erstattung', 'Finanzamt')
    await bank(connection, 'unklar', 2, 30, 'outflow', 'ESt und USt', 'Finanzamt')
    await connection.commit()
    vorher = connection.total_changes
    gewinn = (await client.get('/api/jahresendrechner/2026/ist')).json()['gewinnBisher']
    assert gewinn['kanzlei'] is None
    assert gewinn['wert'] == 110.05
    assert gewinn['stand'] == '2026-02-10'
    assert gewinn['unklarAnzahl'] == 1
    assert gewinn['monate'] == [
        {'monat': 1, 'ergebnis': 100.0, 'anzahl': 2, 'unklarAnzahl': 0, 'zaehlt': True},
        {'monat': 2, 'ergebnis': 10.05, 'anzahl': 2, 'unklarAnzahl': 1, 'zaehlt': True},
    ]
    assert gewinn['belegsicht'] == {
        'wert': None, 'belegeMitZahlungsdatum': 0, 'belegeNachRechnungsdatum': 0,
    }
    assert connection.total_changes == vorher


@pytest.mark.asyncio
async def test_veraltete_revision_schreibt_nichts(client):
    erster = await client.put('/api/jahresendrechner/2026', json=plan())
    assert erster.status_code == 200
    gespeichert = erster.json()
    assert gespeichert['revision'] == 1
    for revision in (None, 0):
        alt = {**plan(), 'kontostand': 1}
        if revision is not None:
            alt['revision'] = revision
        konflikt = await client.put('/api/jahresendrechner/2026', json=alt)
        assert konflikt.status_code == 409
        assert konflikt.json() == {'detail': 'Plan wurde zwischenzeitlich geändert', 'revision': 1}
        assert (await client.get('/api/jahresendrechner/2026')).json() == gespeichert
    neu = await client.put('/api/jahresendrechner/2026', json={**gespeichert, 'kontostand': 2})
    assert neu.status_code == 200
    assert neu.json() == {**gespeichert, 'kontostand': 2, 'revision': 2}


@pytest.mark.asyncio
async def test_bestandsplan_ohne_revision_beginnt_mit_null(client, connection):
    import json
    await connection.execute('INSERT INTO jahresendrechner_plan (jahr, daten) VALUES (?, ?)',
                             (2026, json.dumps(plan())))
    await connection.commit()
    assert (await client.get('/api/jahresendrechner/2026')).json()['revision'] == 0
    assert (await client.put('/api/jahresendrechner/2026', json=plan())).json()['revision'] == 1


@pytest.mark.asyncio
async def test_gleichzeitige_puts_nur_einer_gewinnt(connection):
    import asyncio
    from app.api.routes.jahresendrechner import put_plan
    from fastapi.responses import JSONResponse

    pfad = (await (await connection.execute('PRAGMA database_list')).fetchone())[2]

    async def speichern(betrag):
        async with aiosqlite.connect(pfad) as db:
            antwort = await put_plan(2026, {'kontostand': betrag}, db)
            await db.commit()
            return antwort

    antworten = await asyncio.gather(speichern(1), speichern(2))
    erfolgreich = [a for a in antworten if isinstance(a, dict)]
    konflikte = [a for a in antworten if isinstance(a, JSONResponse)]
    assert len(erfolgreich) == len(konflikte) == 1
    assert erfolgreich[0]['revision'] == 1
    assert konflikte[0].status_code == 409


@pytest.mark.asyncio
@pytest.mark.parametrize('gewst', [0, 23.45])
async def test_kanzlei_ersetzt_bankmonate_bis_abschluss(client, connection, tmp_path, monkeypatch, gewst):
    pfad = tmp_path / 'regeln.json'
    pfad.write_text(json.dumps({'euer_kanzleiwerte': [
        {'jahr': 2026, 'bis_monat': 3, 'ergebnis': 234.56,
         'nicht_abziehbare_gewst': gewst, 'quelle': 'Testauswertung'},
        {'jahr': 2026, 'bis_monat': 1, 'ergebnis': 999, 'quelle': 'Älterer Teststand'},
        {'jahr': 2026, 'bis_monat': 12, 'ergebnis': True, 'quelle': 'Ungültiger Teststand'},
    ]}), encoding='utf-8')
    monkeypatch.setenv('FYNESTRA_RULES_FILE', str(pfad))
    await bank(connection, 'vorher', 1, 100, 'inflow')
    await bank(connection, 'grenze', 3, 50, 'outflow')
    await bank(connection, 'danach', 4, 10.05, 'inflow')
    await bank(connection, 'später', 5, 2.03, 'outflow')
    await bank(connection, 'unklar-vorher', 3, 30, 'outflow', 'ESt und USt')
    await bank(connection, 'unklar-danach', 4, 30, 'outflow', 'ESt und USt')
    await connection.commit()
    vorher = connection.total_changes
    response = await client.get('/api/jahresendrechner/2026/ist')
    assert response.status_code == 200, response.text
    gewinn = response.json()['gewinnBisher']
    assert gewinn['wert'] == (242.58 if gewst == 0 else 266.03)
    assert gewinn['kanzlei'] == {
        'bisMonat': 3, 'ergebnis': 234.56, 'nichtAbziehbareGewst': gewst,
        'quelle': 'Testauswertung', 'bankVergleich': 50,
    }
    assert gewinn['quelle'] == ('Kanzlei-Auswertung Januar bis März (Testauswertung), '
                                'danach Kontoauszug nach Zufluss/Abfluss (§ 11 EStG)')
    assert gewinn['stand'] == '2026-05-10'
    assert gewinn['unklarAnzahl'] == 1
    assert [(m['monat'], m['zaehlt']) for m in gewinn['monate']] == [
        (1, False), (3, False), (4, True), (5, True),
    ]
    assert connection.total_changes == vorher


@pytest.mark.asyncio
@pytest.mark.parametrize('bank_vorhanden', [False, True])
async def test_kanzleiwert_ohne_spätere_bankzeilen(client, connection, tmp_path, monkeypatch, bank_vorhanden):
    pfad = tmp_path / 'regeln.json'
    pfad.write_text(json.dumps({'euer_kanzleiwerte': [
        {'jahr': 2026, 'bis_monat': 12, 'ergebnis': -123.45, 'quelle': 'Testabschluss'},
    ]}), encoding='utf-8')
    monkeypatch.setenv('FYNESTRA_RULES_FILE', str(pfad))
    if bank_vorhanden:
        await bank(connection, 'vorher', 1, 80, 'inflow')
        await connection.commit()
    response = await client.get('/api/jahresendrechner/2026/ist')
    assert response.status_code == 200, response.text
    gewinn = response.json()['gewinnBisher']
    assert gewinn['wert'] == -123.45
    assert gewinn['stand'] == ('2026-01-10' if bank_vorhanden else None)
    assert gewinn['kanzlei']['bankVergleich'] == (80 if bank_vorhanden else 0)
    assert gewinn['kanzlei']['nichtAbziehbareGewst'] == 0
    assert gewinn['unklarAnzahl'] == 0
    assert all(not m['zaehlt'] for m in gewinn['monate'])
