"""Kundenansicht über die echte ASGI-App gegen eine migrierte Temp-DB (synthetische Daten)."""
import csv
import io
import json

import aiosqlite
import pytest
from httpx import ASGITransport, AsyncClient

from app.core.database import _run_migrations, get_v2_db
from app.main import app
from app.repositories.kundenansicht_repo import (
    entfernung_km, ist_b2b, koordinate, normalisiere_plz, plz_schwerpunkte)


async def _kunde(db, cid, *, email=None, land='DE', plz=None, ust=None, quelle='woocommerce',
                 merged=None, name=None):
    await db.execute(
        "INSERT INTO customer (id, name, email, land, plz, ust_idnr, external_source, merged_into_customer_id)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (cid, name or f'Kunde {cid}', email, land, plz, ust, quelle, merged))


async def _bestellung(db, cid, oid, produkte, paid=1):
    await db.execute(
        "INSERT INTO customer_order_snapshot (id, customer_id, source, external_order_id, date, status, paid, products_json)"
        " VALUES (?, ?, 'woocommerce', ?, '2026-03-01', ?, ?, ?)",
        (f'wc_order_{oid}', cid, oid, 'completed' if paid else 'pending', paid, json.dumps(produkte)))


async def _nachweis(db, email, status, datum, quelle='Testquelle'):
    await db.execute(
        "INSERT INTO customer_marketing_consent (email, status, quelle, nachweis_datum) VALUES (?, ?, ?, ?)",
        (email, status, quelle, datum))


@pytest.fixture
async def umgebung(tmp_path, monkeypatch):
    monkeypatch.delenv('FYNESTRA_RULES_FILE', raising=False)
    db = await aiosqlite.connect(str(tmp_path / 'test.db'))
    db.row_factory = aiosqlite.Row
    await _run_migrations(db)
    # Berlin, Potsdam (rund 27 km), München (rund 500 km), Wien, ohne PLZ, Schweiz unbekannte PLZ
    await _kunde(db, 'k1', email='eins@example.com', plz='10115', ust='DE 123 456 789')
    await _kunde(db, 'k2', email='zwei@example.com', plz='14467')
    await _kunde(db, 'k3', email='drei@example.com', plz='80331', name='=SUMME(A1)')
    await _kunde(db, 'k4', email='vier@example.com', land='AT', plz='1010', ust='ATU12345678')
    await _kunde(db, 'k5', email=None, plz=None)
    await _kunde(db, 'k6', email='sechs@example.com', land='CH', plz='0000', ust='n/a')
    await _kunde(db, 'k7', email='sieben@example.com', plz='10117', merged='k1')
    await _kunde(db, 'k8', email='acht@example.com', quelle='vision_klassifikation')
    await _bestellung(db, 'k1', '1', ['Produkt Alpha', 'Zubehör Beta'])
    await _bestellung(db, 'k2', '2', ['Produkt Alpha'])
    await _bestellung(db, 'k3', '3', ['Zubehör Beta'])
    await _bestellung(db, 'k4', '4', ['Produkt Alpha'], paid=0)
    await _nachweis(db, 'eins@example.com', 'einwilligung', '2026-01-10')
    await _nachweis(db, 'drei@example.com', 'einwilligung', '2026-01-10')
    await _nachweis(db, 'zwei@example.com', 'widerspruch', '2026-02-01')
    await db.commit()

    async def override():
        yield db

    app.dependency_overrides[get_v2_db] = override
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
        yield {'db': db, 'client': client}
    app.dependency_overrides.pop(get_v2_db, None)
    await db.close()


def _aus_liste(daten: dict) -> dict:
    """Zähler unabhängig aus der ausgelieferten Liste."""
    kunden = daten['kunden']
    je_land: dict[str, int] = {}
    grundlagen: dict[str, int] = {}
    for k in kunden:
        je_land[k['land'] or 'UNBEKANNT'] = je_land.get(k['land'] or 'UNBEKANNT', 0) + 1
        grundlagen[k['grundlage']] = grundlagen.get(k['grundlage'], 0) + 1
    return {
        'gesamt': len(kunden),
        'je_land': je_land,
        'b2b': sum(1 for k in kunden if k['b2b']),
        'mit_koordinate': sum(1 for k in kunden if k['lat'] is not None),
        'grundlagen': grundlagen,
        'exportbereit': sum(1 for k in kunden if k['grundlage'] in ('einwilligung', 'bestandskunde_7_3')),
    }


def _pruefe_gleichheit(daten: dict) -> None:
    liste = _aus_liste(daten)
    assert daten['gesamt'] == liste['gesamt']
    assert {e['land']: e['anzahl'] for e in daten['je_land']} == liste['je_land']
    assert daten['b2b_mit_ustidnr'] == liste['b2b']
    assert daten['mit_koordinate'] == liste['mit_koordinate']
    assert daten['ohne_koordinate'] == liste['gesamt'] - liste['mit_koordinate']
    assert {g: n for g, n in daten['grundlagen'].items() if n} == liste['grundlagen']
    assert daten['exportbereit'] == liste['exportbereit']


async def test_menge_wie_kundenstamm_und_grundlagen(umgebung):
    res = await umgebung['client'].get('/api/kundenansicht')
    assert res.status_code == 200
    daten = res.json()
    ids = {k['id'] for k in daten['kunden']}
    # zusammengeführte Dublette (k7) und reine Belegerkennung (k8) gehören nicht zum Kundenstamm
    assert ids == {'k1', 'k2', 'k3', 'k4', 'k5', 'k6'}
    assert daten['gesamt'] == 6
    nach_id = {k['id']: k for k in daten['kunden']}
    assert nach_id['k1']['grundlage'] == 'einwilligung'
    assert nach_id['k2']['grundlage'] == 'widerspruch'
    assert nach_id['k5']['grundlage'] == 'ohne_email'
    assert nach_id['k4']['grundlage'] == 'grundlage_fehlt'
    assert nach_id['k6']['grundlage'] == 'grundlage_fehlt'
    assert daten['grundlagen'] == {'einwilligung': 2, 'bestandskunde_7_3': 0, 'widerspruch': 1,
                                   'grundlage_fehlt': 2, 'ohne_email': 1}
    assert daten['exportbereit'] == 2
    assert daten['einwilligungsnachweise'] == 2 and daten['widersprüche'] == 1
    _pruefe_gleichheit(daten)


async def test_paragraph_7_3_nie_angenommen(umgebung):
    """Ein Shopkäufer ohne Einwilligung bleibt "Grundlage fehlt": zwei Voraussetzungen stehen in
    keiner Kundenquelle."""
    db = umgebung['db']
    await _kunde(db, 'k9', email='neun@example.com', plz='10115')
    await _bestellung(db, 'k9', '9', ['Produkt Alpha'])
    await db.commit()
    daten = (await umgebung['client'].get('/api/kundenansicht')).json()
    k9 = next(k for k in daten['kunden'] if k['id'] == 'k9')
    assert k9['grundlage'] == 'grundlage_fehlt'
    assert k9['uwg_7_3']['verkauf']['belegt'] is True
    assert k9['uwg_7_3']['gleichartige_waren']['belegt'] is None
    assert k9['uwg_7_3']['kein_widerspruch']['belegt'] is None
    assert k9['uwg_7_3']['hinweis_bei_erhebung']['belegt'] is None
    assert 'nicht belegbar' in k9['grundlage_text']
    k2 = next(k for k in daten['kunden'] if k['id'] == 'k2')
    assert k2['uwg_7_3']['kein_widerspruch']['belegt'] is False


async def test_b2b_land_und_koordinaten(umgebung):
    daten = (await umgebung['client'].get('/api/kundenansicht')).json()
    nach_id = {k['id']: k for k in daten['kunden']}
    assert nach_id['k1']['b2b'] is True and nach_id['k4']['b2b'] is True
    assert nach_id['k6']['b2b'] is False  # "n/a" ist keine USt-IdNr
    assert daten['b2b_mit_ustidnr'] == 2
    assert {e['land']: e['anzahl'] for e in daten['je_land']} == {'DE': 4, 'AT': 1, 'CH': 1}
    assert nach_id['k5']['lat'] is None and nach_id['k6']['lat'] is None
    assert nach_id['k4']['lat'] is not None
    assert daten['mit_koordinate'] == 4 and daten['ohne_koordinate'] == 2


@pytest.mark.parametrize('params, erwartet', [
    ({'land': 'AT'}, {'k4'}),
    ({'land': 'de'}, {'k1', 'k2', 'k3', 'k5'}),
    ({'produkt': 'produkt alpha'}, {'k1', 'k2'}),  # k4: nur unbezahlte Bestellung
    ({'produkt': 'Zubehör Beta'}, {'k1', 'k3'}),
    ({'zentrum_plz': '10115', 'radius_km': 50}, {'k1', 'k2'}),
    ({'zentrum_plz': '10115', 'radius_km': 510}, {'k1', 'k2', 'k3'}),  # Wien rund 520 km
    ({'zentrum_plz': '10115', 'radius_km': 50, 'produkt': 'Zubehör Beta'}, {'k1'}),
    ({'zentrum_land': 'AT', 'zentrum_plz': '1010', 'radius_km': 10}, {'k4'}),
])
async def test_filter_und_gleichheit_beider_sichten(umgebung, params, erwartet):
    res = await umgebung['client'].get('/api/kundenansicht', params=params)
    assert res.status_code == 200, res.text
    daten = res.json()
    assert {k['id'] for k in daten['kunden']} == erwartet
    _pruefe_gleichheit(daten)
    # Produktauswahl kommt aus dem ganzen Kundenstamm, nicht aus der gefilterten Menge
    assert daten['produkte'] == ['Produkt Alpha', 'Zubehör Beta']
    assert daten['laender'] == ['AT', 'CH', 'DE']
    assert (daten['zentrum'] is None) == ('radius_km' not in params)


@pytest.mark.parametrize('params', [
    {'zentrum_plz': '10115'},
    {'radius_km': 20},
    {'zentrum_plz': '99999x', 'radius_km': 20},
    {'zentrum_plz': '10115', 'radius_km': 0},
    {'zentrum_plz': '10115', 'radius_km': 5000},
    {'zentrum_land': 'FR', 'zentrum_plz': '75001', 'radius_km': 10},
])
async def test_umkreis_ungueltig(umgebung, params):
    res = await umgebung['client'].get('/api/kundenansicht', params=params)
    assert res.status_code == 422


async def test_brevo_export_nur_mit_grundlage(umgebung):
    res = await umgebung['client'].get('/api/kundenansicht/brevo-export.csv')
    assert res.status_code == 200
    assert res.headers['x-anzahl-exportiert'] == '2'
    assert res.headers['x-anzahl-grundlage-fehlt'] == '2'
    assert 'attachment' in res.headers['content-disposition']
    zeilen = list(csv.reader(io.StringIO(res.text.lstrip('\ufeff')), delimiter=';'))
    assert zeilen[0] == ['EMAIL', 'NAME', 'LAND', 'GRUNDLAGE', 'NACHWEIS_QUELLE', 'NACHWEIS_DATUM']
    emails = {z[0] for z in zeilen[1:]}
    assert emails == {'eins@example.com', 'drei@example.com'}
    drei = next(z for z in zeilen[1:] if z[0] == 'drei@example.com')
    assert drei[1] == "'=SUMME(A1)"  # Formelschutz
    assert drei[3:] == ['einwilligung', 'Testquelle', '2026-01-10']
    # gleiche Filter wie die Ansicht
    res = await umgebung['client'].get('/api/kundenansicht/brevo-export.csv',
                                       params={'zentrum_plz': '10115', 'radius_km': 50})
    assert res.headers['x-anzahl-exportiert'] == '1'
    ansicht = (await umgebung['client'].get('/api/kundenansicht',
                                            params={'zentrum_plz': '10115', 'radius_km': 50})).json()
    assert ansicht['exportbereit'] == 1


async def test_brevo_export_eine_zeile_je_adresse(umgebung):
    db = umgebung['db']
    await _kunde(db, 'k10', email='EINS@example.com ', plz='10115', quelle='manual')
    await db.commit()
    ansicht = (await umgebung['client'].get('/api/kundenansicht')).json()
    assert ansicht['exportbereit'] == 3  # Kunden mit Grundlage
    res = await umgebung['client'].get('/api/kundenansicht/brevo-export.csv')
    assert res.headers['x-anzahl-exportiert'] == '2'  # Adressen in der Datei
    zeilen = res.text.lstrip('\ufeff').strip().split('\n')
    assert len(zeilen) == 3


def _datei(text: str):
    return {'file': ('nachweise.csv', text.encode('utf-8'), 'text/csv')}


async def test_nachweis_import_regeln(umgebung):
    client, db = umgebung['client'], umgebung['db']
    text = ('E-Mail;Status;Quelle;Datum\n'
            'VIER@example.com ;einwilligung;Formular A;2026-03-01\n'
            'sechs@example.com;einwilligung;;2026-03-01\n'
            'sechs@example.com;einwilligung;Formular A;\n'
            'keine-mail;einwilligung;Formular A;2026-03-01\n'
            'sechs@example.com;vielleicht;Formular A;2026-03-01\n'
            'eins@example.com;widerspruch;Abmeldung;10.01.2026\n'
            'zwei@example.com;einwilligung;Formular B;2026-01-15\n')
    res = await client.post('/api/kundenansicht/nachweise/import-csv', files=_datei(text))
    assert res.status_code == 200, res.text
    ergebnis = res.json()
    assert ergebnis['neu'] == 1          # vier@
    assert ergebnis['aktualisiert'] == 1  # eins@: Widerspruch am selben Tag gewinnt
    assert ergebnis['gleich_geblieben'] == 1  # zwei@: Einwilligung älter als der Widerspruch
    assert len(ergebnis['fehler']) == 4 and ergebnis['abgelehnt'] == 4
    daten = (await client.get('/api/kundenansicht')).json()
    nach_id = {k['id']: k for k in daten['kunden']}
    assert nach_id['k4']['grundlage'] == 'einwilligung'
    assert nach_id['k1']['grundlage'] == 'widerspruch'
    assert nach_id['k2']['grundlage'] == 'widerspruch'
    assert nach_id['k6']['grundlage'] == 'grundlage_fehlt'
    # neuere Einwilligung nach dem Widerspruch zählt
    res = await client.post('/api/kundenansicht/nachweise/import-csv',
                            files=_datei('email;status;quelle;datum\nzwei@example.com;einwilligung;Formular C;2026-04-01\n'))
    assert res.json()['aktualisiert'] == 1
    # derselbe Import ein zweites Mal ändert nichts
    res = await client.post('/api/kundenansicht/nachweise/import-csv',
                            files=_datei('email;status;quelle;datum\nzwei@example.com;einwilligung;Formular C;2026-04-01\n'))
    assert res.json() == {'neu': 0, 'aktualisiert': 0, 'gleich_geblieben': 1, 'abgelehnt': 0, 'fehler': []}
    row = await (await db.execute(
        "SELECT status, quelle FROM customer_marketing_consent WHERE email = 'zwei@example.com'")).fetchone()
    assert (row['status'], row['quelle']) == ('einwilligung', 'Formular C')


async def test_nachweis_zukunft_abgelehnt(umgebung):
    res = await umgebung['client'].post(
        '/api/kundenansicht/nachweise/import-csv',
        files=_datei('email;status;quelle;datum\nzwei@example.com;einwilligung;Formular;2099-01-01\n'))
    assert res.json()['fehler'] == ['Zeile 2: Datum liegt in der Zukunft.']
    daten = (await umgebung['client'].get('/api/kundenansicht')).json()
    assert next(k for k in daten['kunden'] if k['id'] == 'k2')['grundlage'] == 'widerspruch'


async def test_nachweis_import_vergleicht_in_der_datenbank(umgebung, tmp_path):
    """Zweite Verbindung schreibt den neueren Widerspruch; der ältere Import danach lässt ihn stehen,
    weil der Datumsvergleich in der UPDATE-Bedingung steckt, nicht in einem vorher gelesenen Stand."""
    from app.repositories.kundenansicht_repo import importiere_nachweise
    db = umgebung['db']
    zweite = await aiosqlite.connect(str(tmp_path / 'test.db'))
    zweite.row_factory = aiosqlite.Row
    try:
        a = await importiere_nachweise(zweite, [{'email': 'vier@example.com', 'status': 'widerspruch',
                                                 'quelle': 'Abmeldung', 'datum': '2026-03-01'}], 'a.csv')
        await zweite.commit()
        b = await importiere_nachweise(db, [{'email': 'vier@example.com', 'status': 'einwilligung',
                                             'quelle': 'Formular', 'datum': '2026-02-01'}], 'b.csv')
        await db.commit()
    finally:
        await zweite.close()
    assert (a.neu, b.gleich_geblieben) == (1, 1)
    row = await (await db.execute(
        "SELECT status FROM customer_marketing_consent WHERE email = 'vier@example.com'")).fetchone()
    assert row['status'] == 'widerspruch'


async def test_karten_plz_normalisiert(umgebung):
    db = umgebung['db']
    await _kunde(db, 'k11', email='elf@example.com', plz='D-10115')
    await db.commit()
    daten = (await umgebung['client'].get('/api/kundenansicht')).json()
    nach_id = {k['id']: k for k in daten['kunden']}
    assert nach_id['k11']['karten_plz'] == nach_id['k1']['karten_plz'] == '10115'
    assert nach_id['k5']['karten_plz'] is None


async def test_nachweis_import_zaehlt_alle_ablehnungen(umgebung):
    text = 'email;status;quelle;datum\n' + ''.join(f'x{i}@example.com;einwilligung;;2026-01-01\n' for i in range(60))
    res = await umgebung['client'].post('/api/kundenansicht/nachweise/import-csv', files=_datei(text))
    daten = res.json()
    assert daten['abgelehnt'] == 60 and len(daten['fehler']) == 50


async def test_viele_kunden_in_bloecken(umgebung, monkeypatch):
    import app.repositories.customer_repo as repo
    monkeypatch.setattr(repo, '_BLOCK', 2)
    daten = (await umgebung['client'].get('/api/kundenansicht', params={'produkt': 'Produkt Alpha'})).json()
    assert {k['id'] for k in daten['kunden']} == {'k1', 'k2'}
    assert daten['produkte'] == ['Produkt Alpha', 'Zubehör Beta']


async def test_adressen_mit_formelzeichen_nie_exportiert(umgebung):
    db = umgebung['db']
    await _kunde(db, 'k12', email='+plus@example.com', plz='10115')
    await db.commit()
    res = await umgebung['client'].post(
        '/api/kundenansicht/nachweise/import-csv',
        files=_datei('email;status;quelle;datum\n+plus@example.com;einwilligung;Formular;2026-01-01\n'))
    assert res.json()['abgelehnt'] == 1
    daten = (await umgebung['client'].get('/api/kundenansicht')).json()
    assert next(k for k in daten['kunden'] if k['id'] == 'k12')['grundlage'] == 'ohne_email'
    export = await umgebung['client'].get('/api/kundenansicht/brevo-export.csv')
    assert 'plus@example.com' not in export.text


def test_nachweisdatum_ganzer_wert():
    from app.repositories.kundenansicht_repo import _datum
    assert _datum('2026-03-01') == '2026-03-01'
    assert _datum('2026-03-01T10:15:00Z') == '2026-03-01'
    assert _datum('2026-03-01 10:15') == '2026-03-01'
    assert _datum('1.3.2026') == '2026-03-01'
    for falsch in ('2026-03-019', '2026-03-01x', '2026-02-30', '01.03.26', ''):
        assert _datum(falsch) is None, falsch


@pytest.mark.parametrize('origin, status', [
    ('http://untrusted.example', 403),
    ('null', 403),
    ('http://localhost:5174', 200),
    ('http://127.0.0.1:5180', 200),
    (None, 200),
])
async def test_nachweis_import_nur_eigene_oberfläche(umgebung, origin, status):
    headers = {'Origin': origin} if origin else {}
    res = await umgebung['client'].post(
        '/api/kundenansicht/nachweise/import-csv', headers=headers,
        files=_datei('email;status;quelle;datum\nsechs@example.com;einwilligung;Formular;2026-01-01\n'))
    assert res.status_code == status
    row = await (await umgebung['db'].execute(
        "SELECT 1 FROM customer_marketing_consent WHERE email = 'sechs@example.com'")).fetchone()
    assert (row is not None) == (status == 200)


async def test_nachweis_quelle_begrenzt(umgebung):
    res = await umgebung['client'].post(
        '/api/kundenansicht/nachweise/import-csv',
        files=_datei('email;status;quelle;datum\nsechs@example.com;einwilligung;' + 'q' * 301 + ';2026-01-01\n'))
    assert res.json()['abgelehnt'] == 1


async def test_nachweis_import_nur_csv(umgebung):
    res = await umgebung['client'].post(
        '/api/kundenansicht/nachweise/import-csv',
        files={'file': ('liste.xlsx', b'x', 'application/octet-stream')})
    assert res.status_code == 422


async def test_tabelle_erzwingt_normalisierte_nachweise(umgebung):
    db = umgebung['db']
    for werte in (('Gross@example.com', 'einwilligung', 'Q', '2026-01-01'),
                  ('a@example.com', 'vielleicht', 'Q', '2026-01-01'),
                  ('b@example.com', 'einwilligung', ' ', '2026-01-01'),
                  ('c@example.com', 'einwilligung', 'Q', '1.1.2026')):
        with pytest.raises(aiosqlite.IntegrityError):
            await db.execute(
                'INSERT INTO customer_marketing_consent (email, status, quelle, nachweis_datum)'
                ' VALUES (?, ?, ?, ?)', werte)


async def test_produkte_als_objekte(umgebung):
    db = umgebung['db']
    await db.execute(
        "INSERT INTO customer_order_snapshot (id, customer_id, source, external_order_id, paid, products_json)"
        " VALUES ('wc_order_5', 'k6', 'woocommerce', '5', 1, ?)",
        (json.dumps([{'name': 'Produkt Gamma', 'quantity': 2}, {'quantity': 1}]),))
    await db.commit()
    daten = (await umgebung['client'].get('/api/kundenansicht', params={'produkt': 'Produkt Gamma'})).json()
    assert [k['id'] for k in daten['kunden']] == ['k6']
    assert 'Produkt Gamma' in daten['produkte']


def test_geodaten_und_normalisierung():
    daten = plz_schwerpunkte()
    assert len(daten) > 16000
    assert {land for land, _ in daten} == {'DE', 'AT', 'CH'}
    assert normalisiere_plz('DE', 'D-10115') == '10115'
    assert normalisiere_plz('AT', 'A-1010') == '1010'
    assert normalisiere_plz('DE', '1011') is None
    assert normalisiere_plz('FR', '75001') is None
    berlin, potsdam = koordinate('DE', '10115'), koordinate('de', '14467')
    assert 20 < entfernung_km(berlin, potsdam) < 35
    assert ist_b2b('DE 123456789') and ist_b2b('de 123.456.789')
    assert ist_b2b('NL000000000B00') and ist_b2b('CHE-000.000.000 MWST') and ist_b2b('FRXX000000000')
    for falsch in ('', None, '123', 'TEST', 'DE12', 'AT123', 'ATU1234567', 'DE1234567890', 'XX123456789'):
        assert not ist_b2b(falsch), falsch
