"""Eigene Rechnungen über die echte ASGI-App gegen eine migrierte Temp-DB (synthetische Daten)."""
import asyncio
import email
import json
import sqlite3
from datetime import date
from decimal import Decimal
from io import BytesIO

import aiosqlite
import pytest
from httpx import ASGITransport, AsyncClient

from app.api.routes import eigene_rechnungen as routen
from app.core.config import settings
from app.core.database import _apply_pragmas, _run_migrations, get_v2_db
from app.main import app
from app.repositories import eigene_rechnung_repo as repo
from app.repositories.company_profile_repo import update_company_profile
from app.services import eigene_rechnung_dokument as dokument

dokument.__dict__.setdefault('_rendere_pdf_original', dokument._rendere_pdf)

PROFIL = {
    'company_name': 'Muster Handel', 'inhaber': 'Max Muster', 'strasse': 'Teststr. 1', 'plz': '10115',
    'ort': 'Berlin', 'land': 'DE', 'email': 'rechnung@example.com', 'st_nr_de': '12/345/67890',
    'ust_idnr': 'DE111222333', 'iban': 'DE89370400440532013000', 'bic': 'BYLADEM1001', 'bank_name': 'Testbank',
}


async def _kunde(db, cid, *, land='DE', ust=None, name=None):
    await db.execute(
        'INSERT INTO customer (id, name, email, strasse, plz, ort, land, ust_idnr) VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
        (cid, name or f'Kunde {cid}', f'{cid}@example.com', 'Musterweg 2', '12345', 'Musterstadt', land, ust))


def _pdf_attrappe(_dok) -> bytes:
    from reportlab.pdfgen import canvas
    puffer = BytesIO()
    c = canvas.Canvas(puffer)
    c.drawString(100, 750, 'Testrechnung')
    c.save()
    return puffer.getvalue()


@pytest.fixture
async def umgebung(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, 'fynestra_data_dir', tmp_path / 'daten')
    monkeypatch.setattr(settings, 'datev_data_root', tmp_path / 'datev')
    monkeypatch.setattr(settings, 'app_env', 'dev')
    monkeypatch.setattr(settings, 'steuerpaket_generator_dir', None)
    monkeypatch.setattr(dokument, '_rendere_pdf', _pdf_attrappe)
    heute = {'wert': date(2026, 12, 19)}
    monkeypatch.setattr(routen, '_heute', lambda: heute['wert'])
    pfad = tmp_path / 'test.db'
    db = await aiosqlite.connect(str(pfad))
    db.row_factory = aiosqlite.Row
    await _apply_pragmas(db)
    await _run_migrations(db)
    await update_company_profile(db, PROFIL)
    await _kunde(db, 'de')
    await _kunde(db, 'fr', land='FR', ust='FR12345678901')
    await _kunde(db, 'fr_ohne', land='FR')
    await _kunde(db, 'ch', land='CH')
    await db.commit()

    async def override():
        yield db

    app.dependency_overrides[get_v2_db] = override
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
        yield {'db': db, 'client': client, 'heute': heute, 'pfad': pfad, 'tmp': tmp_path}
    app.dependency_overrides.pop(get_v2_db, None)
    await db.close()


def _entwurf(kunde='de', fall='inland', positionen=None, **extra):
    return {'customer_id': kunde, 'steuerfall': fall, 'leistungsdatum': '2026-12-18', 'zahlungsziel_tage': 14,
            'positionen': positionen if positionen is not None else [
                {'description': 'Gerät', 'quantity': 1, 'unit_price_netto': 100, 'ust_rate': 0.19},
                {'description': 'Buch', 'quantity': 3, 'unit_price_netto': 3.33, 'ust_rate': 0.07,
                 'einheit': 'Stk.'}], **extra}


async def _finalisiert(client, body=None):
    r = await client.post('/api/eigene-rechnungen/entwuerfe', json=body or _entwurf())
    assert r.status_code == 201, r.text
    f = await client.post(f'/api/eigene-rechnungen/entwuerfe/{r.json()["id"]}/finalisieren')
    assert f.status_code == 201, f.text
    return f.json()['rechnung']


async def _anzahl(db, sql):
    return (await (await db.execute(sql)).fetchone())[0]


async def test_entwurf_zaehlt_nirgends_und_hat_keine_nummer(umgebung):
    c, db = umgebung['client'], umgebung['db']
    r = await c.post('/api/eigene-rechnungen/entwuerfe', json=_entwurf())
    assert r.status_code == 201
    e = r.json()
    assert e['befunde'] == [] and e['netto'] == 109.99 and e['ust'] == 19.7 and e['brutto'] == 129.69
    assert await _anzahl(db, 'SELECT COUNT(*) FROM belegtransaktion') == 0
    assert (await c.get('/api/invoices', params={'state': 'all'})).json() == []
    assert await _anzahl(db, 'SELECT COUNT(*) FROM rechnung_nummernkreis') == 0
    geaendert = await c.put(f'/api/eigene-rechnungen/entwuerfe/{e["id"]}', json=_entwurf(titel='Neu'))
    assert geaendert.json()['titel'] == 'Neu'
    assert (await c.delete(f'/api/eigene-rechnungen/entwuerfe/{e["id"]}')).status_code == 204
    assert (await c.get('/api/eigene-rechnungen/entwuerfe')).json() == []


async def test_finalisieren_vergibt_nummer_und_rechnet_je_satz(umgebung):
    c, db = umgebung['client'], umgebung['db']
    rechnung = await _finalisiert(c)
    assert rechnung['nummer'] == 'FYR-2026-0001'
    assert (rechnung['netto'], rechnung['ust'], rechnung['brutto']) == (109.99, 19.7, 129.69)
    dok = rechnung['dokument']
    assert dok['gruppen'] == [{'ust_satz': '0.19', 'netto': '100.00', 'ust': '19.00'},
                              {'ust_satz': '0.07', 'netto': '9.99', 'ust': '0.70'}]
    assert dok['verkaeufer']['ust_idnr'] == 'DE111222333' and dok['verkaeufer']['st_nr'] == '12/345/67890'
    assert dok['rechnungsdatum'] == '2026-12-19' and dok['faellig_am'] == '2027-01-02'
    bt = await (await db.execute('SELECT * FROM belegtransaktion WHERE id = ?', (rechnung['id'],))).fetchone()
    assert (bt['type'], bt['source'], bt['invoice_number'], bt['payment_status']) == (
        'income', 'manual', 'FYR-2026-0001', 'open')
    assert (bt['netto'], bt['ust_amount'], bt['brutto']) == (109.99, 19.7, 129.69)
    assert await _anzahl(db, 'SELECT COUNT(*) FROM rechnung_entwurf') == 0
    liste = (await c.get('/api/invoices')).json()
    assert [r['invoice_number'] for r in liste] == ['FYR-2026-0001']


@pytest.mark.parametrize('kunde,fall,positionen,meldung', [
    ('fr', 'inland', None, 'Inland nur für Kunden in Deutschland'),
    ('de', 'inland', [{'description': 'X', 'quantity': 1, 'unit_price_netto': 10, 'ust_rate': 0}], '19 % oder 7 %'),
    ('fr_ohne', 'igl', [{'description': 'X', 'quantity': 1, 'unit_price_netto': 10, 'ust_rate': 0}], 'USt-IdNr des Kunden'),
    ('de', 'igl', [{'description': 'X', 'quantity': 1, 'unit_price_netto': 10, 'ust_rate': 0}], 'anderen EU-Staat'),
    ('fr', 'igl', [{'description': 'X', 'quantity': 1, 'unit_price_netto': 10, 'ust_rate': 0.19}], 'jede Position mit 0 %'),
    ('fr', 'ausfuhr', [{'description': 'X', 'quantity': 1, 'unit_price_netto': 10, 'ust_rate': 0}], 'außerhalb der EU'),
    ('ch', 'inland', None, 'Inland nur für Kunden in Deutschland'),
    ('de', 'inland', [], 'Mindestens eine Position'),
])
async def test_steuerfall_wird_vom_formular_erzwungen(umgebung, kunde, fall, positionen, meldung):
    c, db = umgebung['client'], umgebung['db']
    e = (await c.post('/api/eigene-rechnungen/entwuerfe', json=_entwurf(kunde, fall, positionen))).json()
    assert any(meldung in b for b in e['befunde'])
    r = await c.post(f'/api/eigene-rechnungen/entwuerfe/{e["id"]}/finalisieren')
    assert r.status_code == 422 and any(meldung in b for b in r.json()['detail'])
    assert await _anzahl(db, 'SELECT COUNT(*) FROM eigene_rechnung') == 0
    assert await _anzahl(db, 'SELECT COUNT(*) FROM rechnung_nummernkreis') == 0


async def test_pflichtangaben_des_profils(umgebung):
    c, db = umgebung['client'], umgebung['db']
    await db.execute("UPDATE company_profile SET st_nr_de = NULL, ust_idnr = NULL, strasse = ''")
    await db.commit()
    e = (await c.post('/api/eigene-rechnungen/entwuerfe', json=_entwurf())).json()
    assert 'Unternehmensprofil: Steuernummer oder USt-IdNr fehlt (§ 14 Abs. 4 Nr. 2 UStG).' in e['befunde']
    assert any('Straße fehlt' in b for b in e['befunde'])


async def test_igl_ausfuhr_und_hinweistexte(umgebung):
    c = umgebung['client']
    null = [{'description': 'Gerät', 'quantity': 2, 'unit_price_netto': 100.5, 'ust_rate': 0}]
    igl = await _finalisiert(c, _entwurf('fr', 'igl', null))
    ausfuhr = await _finalisiert(c, _entwurf('ch', 'ausfuhr', null))
    assert igl['dokument']['hinweis'].startswith('Steuerfreie innergemeinschaftliche Lieferung')
    assert ausfuhr['dokument']['hinweis'].startswith('Steuerfreie Ausfuhrlieferung')
    assert (igl['netto'], igl['ust'], igl['brutto']) == (201.0, 0.0, 201.0)
    assert [igl['nummer'], ausfuhr['nummer']] == ['FYR-2026-0001', 'FYR-2026-0002']


async def test_reverse_charge_im_echtbetrieb_mit_generator_gesperrt(umgebung, monkeypatch, tmp_path):
    c = umgebung['client']
    rc = _entwurf('fr', 'reverse_charge', [{'description': 'Beratung', 'quantity': 4, 'unit_price_netto': 90,
                                             'ust_rate': 0, 'einheit': 'Std.'}])
    frei = await _finalisiert(c, rc)
    assert frei['dokument']['hinweis'] == 'Steuerschuldnerschaft des Leistungsempfängers (Reverse Charge).'
    monkeypatch.setattr(settings, 'app_env', 'live')
    monkeypatch.setattr(settings, 'steuerpaket_generator_dir', tmp_path)
    faelle = {f['id']: f for f in (await c.get('/api/eigene-rechnungen/steuerfaelle')).json()}
    assert faelle['reverse_charge']['gesperrt'] is True and faelle['igl']['gesperrt'] is False
    e = (await c.post('/api/eigene-rechnungen/entwuerfe', json=rc)).json()
    r = await c.post(f'/api/eigene-rechnungen/entwuerfe/{e["id"]}/finalisieren')
    assert r.status_code == 422 and any('Kz 21/60' in b for b in r.json()['detail'])


async def test_nummernkreis_lueckenlos_ueber_fehler_storno_und_jahreswechsel(umgebung):
    c, db, heute = umgebung['client'], umgebung['db'], umgebung['heute']
    erste = await _finalisiert(c)
    kaputt = (await c.post('/api/eigene-rechnungen/entwuerfe', json=_entwurf('fr'))).json()
    assert (await c.post(f'/api/eigene-rechnungen/entwuerfe/{kaputt["id"]}/finalisieren')).status_code == 422
    zweite = await _finalisiert(c)
    storno = (await c.post(f'/api/eigene-rechnungen/{erste["id"]}/storno')).json()['rechnung']
    heute['wert'] = date(2027, 1, 2)
    neu = await _finalisiert(c)
    assert [erste['nummer'], zweite['nummer'], storno['nummer'], neu['nummer']] == [
        'FYR-2026-0001', 'FYR-2026-0002', 'FYR-2026-0003', 'FYR-2027-0001']
    rows = await (await db.execute('SELECT jahr, laufnummer FROM eigene_rechnung ORDER BY jahr, laufnummer')).fetchall()
    assert [tuple(r) for r in rows] == [(2026, 1), (2026, 2), (2026, 3), (2027, 1)]


async def test_paralleles_finalisieren_vergibt_verschiedene_nummern(umgebung):
    c, pfad = umgebung['client'], umgebung['pfad']
    ids = [(await c.post('/api/eigene-rechnungen/entwuerfe', json=_entwurf())).json()['id'] for _ in range(4)]

    async def eins(entwurf_id):
        async with aiosqlite.connect(str(pfad)) as db:
            db.row_factory = aiosqlite.Row
            await _apply_pragmas(db)
            return await repo.finalisiere(db, entwurf_id, heute=date(2026, 12, 19), reverse_charge_gesperrt=False)

    await asyncio.gather(*(eins(i) for i in ids))
    nummern = [r['nummer'] for r in (await c.get('/api/eigene-rechnungen')).json()]
    assert sorted(nummern) == [f'FYR-2026-000{i}' for i in range(1, 5)]


async def test_storno_ist_gegenbeleg_und_original_bleibt(umgebung):
    c, db = umgebung['client'], umgebung['db']
    original = await _finalisiert(c)
    vorher = dict(await (await db.execute('SELECT * FROM belegtransaktion WHERE id = ?', (original['id'],))).fetchone())
    r = await c.post(f'/api/eigene-rechnungen/{original["id"]}/storno')
    assert r.status_code == 201
    storno = r.json()['rechnung']
    assert storno['art'] == 'storno' and storno['storno_zu_nummer'] == 'FYR-2026-0001'
    assert (storno['netto'], storno['ust'], storno['brutto']) == (-109.99, -19.7, -129.69)
    assert storno['dokument']['gruppen'] == [{'ust_satz': '0.19', 'netto': '-100.00', 'ust': '-19.00'},
                                             {'ust_satz': '0.07', 'netto': '-9.99', 'ust': '-0.70'}]
    nachher = dict(await (await db.execute('SELECT * FROM belegtransaktion WHERE id = ?', (original['id'],))).fetchone())
    assert nachher == vorher
    assert (await c.get(f'/api/eigene-rechnungen/{original["id"]}')).json()['storniert_durch'] == storno['nummer']
    assert (await c.post(f'/api/eigene-rechnungen/{original["id"]}/storno')).status_code == 409
    assert (await c.post(f'/api/eigene-rechnungen/{storno["id"]}/storno')).status_code == 409
    summe = await (await db.execute("SELECT ROUND(SUM(brutto), 2) FROM belegtransaktion")).fetchone()
    assert summe[0] == 0


async def test_finalisierte_rechnung_ist_unveraenderlich(umgebung):
    c, db = umgebung['client'], umgebung['db']
    rechnung = await _finalisiert(c)
    rid = rechnung['id']
    body = {'customer_id': 'de', 'date': '2026-12-19', 'positions': [
        {'description': 'X', 'quantity': 1, 'unit_price_netto': 1, 'ust_rate': 0.19}]}
    assert (await c.put(f'/api/invoices/{rid}', json=body)).status_code == 409
    assert (await c.delete(f'/api/invoices/{rid}')).status_code == 409
    assert (await c.post(f'/api/invoices/{rid}/cancel', json={})).status_code == 409
    assert (await c.get(f'/api/invoices/{rid}/pdf')).status_code == 409
    assert (await c.get(f'/api/invoices/{rid}/zugferd.xml')).status_code == 409
    fremd = dict(body, invoice_number='FYR-2026-0009')
    assert (await c.post('/api/invoices', json=fremd)).status_code == 422
    for sql in ('UPDATE belegtransaktion SET brutto = 1 WHERE id = ?',
                'DELETE FROM belegtransaktion WHERE id = ?',
                'UPDATE belegtransaktion_position SET total_netto = 1 WHERE belegtransaktion_id = ?',
                "UPDATE eigene_rechnung SET steuerfall = 'igl' WHERE belegtransaktion_id = ?"):
        with pytest.raises(sqlite3.IntegrityError):
            await db.execute(sql, (rid,))
    await db.rollback()
    bezahlt = await c.patch(f'/api/invoices/{rid}/payment-status', json={'status': 'paid', 'paid_on': '2026-12-19'})
    assert bezahlt.status_code == 200 and bezahlt.json()['bezahlt_am'] == '2026-12-19'


async def test_kundenaenderung_aendert_ausgestellte_rechnung_nicht(umgebung):
    c, db = umgebung['client'], umgebung['db']
    rechnung = await _finalisiert(c)
    await db.execute("UPDATE customer SET name = 'Anders', strasse = 'Neu 9' WHERE id = 'de'")
    await db.commit()
    dok = (await c.get(f'/api/eigene-rechnungen/{rechnung["id"]}')).json()['dokument']
    assert dok['kunde']['name'] == 'Kunde de' and dok['kunde']['strasse'] == 'Musterweg 2'


async def test_export_fuer_den_generator(umgebung, monkeypatch, tmp_path):
    c = umgebung['client']
    monkeypatch.setattr(settings, 'app_env', 'live')
    monkeypatch.setattr(settings, 'steuerpaket_generator_dir', tmp_path)
    ziel = settings.datev_data_root / 'fynestra' / 'eigene_rechnungen.json'
    rechnung = await _finalisiert(c)
    daten = json.loads(ziel.read_text(encoding='utf-8'))
    assert daten['format'] == 'fynestra-eigene-rechnungen' and daten['app_env'] == 'live'
    eintrag = daten['rechnungen'][0]
    assert eintrag['nummer'] == 'FYR-2026-0001' and eintrag['bezahlt_am'] is None
    assert eintrag['steuerfall'] == 'inland' and eintrag['land'] == 'DE'
    assert eintrag['gruppen'][0] == {'ust_satz': '0.19', 'netto': '100.00', 'ust': '19.00'}
    await c.patch(f'/api/invoices/{rechnung["id"]}/payment-status', json={'status': 'paid', 'paid_on': '2026-12-19'})
    assert json.loads(ziel.read_text())['rechnungen'][0]['bezahlt_am'] == '2026-12-19'
    await c.patch(f'/api/invoices/{rechnung["id"]}/payment-status', json={'status': 'open'})
    assert json.loads(ziel.read_text())['rechnungen'][0]['bezahlt_am'] is None
    storno = (await c.post(f'/api/eigene-rechnungen/{rechnung["id"]}/storno')).json()['rechnung']
    zeilen = json.loads(ziel.read_text())['rechnungen']
    assert [z['nummer'] for z in zeilen] == ['FYR-2026-0001', storno['nummer']]
    assert zeilen[1]['storno_von'] == 'FYR-2026-0001' and zeilen[1]['brutto'] == '-129.69'


async def test_export_nur_im_echtbetrieb(umgebung):
    await _finalisiert(umgebung['client'])
    assert not (settings.datev_data_root / 'fynestra' / 'eigene_rechnungen.json').exists()


async def test_pdf_archiv_xml_und_versand_entwurf(umgebung):
    c, db = umgebung['client'], umgebung['db']
    rechnung = await _finalisiert(c)
    rid = rechnung['id']
    erste = await c.get(f'/api/eigene-rechnungen/{rid}/pdf')
    zweite = await c.get(f'/api/eigene-rechnungen/{rid}/pdf')
    assert erste.status_code == 200 and erste.content == zweite.content
    hash_pdf = erste.headers['x-pdf-sha256']
    assert hash_pdf == dokument.sha256(erste.content)
    assert b'factur-x.xml' in erste.content
    xml = await c.get(f'/api/eigene-rechnungen/{rid}/zugferd.xml')
    assert xml.status_code == 200 and b'<ram:GrandTotalAmount>129.69</ram:GrandTotalAmount>' in xml.content
    assert b'<ram:TaxTotalAmount currencyID="EUR">19.70</ram:TaxTotalAmount>' in xml.content
    vorgaben = (await c.get(f'/api/eigene-rechnungen/{rid}/versand-vorgaben')).json()
    assert vorgaben['an'] == 'de@example.com'
    eml = await c.post(f'/api/eigene-rechnungen/{rid}/versand-entwurf.eml',
                       json={'an': vorgaben['an'], 'betreff': vorgaben['betreff'], 'text': vorgaben['text']})
    assert eml.status_code == 200 and eml.headers['x-pdf-sha256'] == hash_pdf
    nachricht = email.message_from_bytes(eml.content)
    assert nachricht['X-Unsent'] == '1'
    anhang = [t for t in nachricht.walk() if t.get_content_type() == 'application/pdf'][0]
    assert dokument.sha256(anhang.get_payload(decode=True)) == hash_pdf
    protokoll = (await c.get(f'/api/eigene-rechnungen/{rid}/versand')).json()
    assert len(protokoll) == 1 and protokoll[0]['pdf_sha256'] == hash_pdf
    with pytest.raises(sqlite3.IntegrityError):
        await db.execute('DELETE FROM eigene_rechnung_versand')
    await db.rollback()
    kopfzeile = await c.post(f'/api/eigene-rechnungen/{rid}/versand-entwurf.eml',
                             json={'an': 'a@example.com\r\nBcc: x@example.com', 'betreff': 'x', 'text': 'y'})
    assert kopfzeile.status_code == 422


async def test_vorlagen_daten_summen_wie_dokument(umgebung):
    rechnung = await _finalisiert(umgebung['client'])
    daten = dokument.vorlagen_daten(rechnung['dokument'])
    assert daten['summen_soll'] == {'netto': '109.99', 'steuer': '19.70', 'brutto': '129.69'}
    assert daten['absender']['fuss'].endswith('USt-IdNr. DE111222333 · St-Nr. 12/345/67890')
    assert [p['ust_satz'] for p in daten['positionen']] == [19, 7]


def test_berechne_rundet_je_satz_kaufmaennisch():
    s = repo.berechne([{'quantity': 1, 'unit_price_netto': '0.05', 'ust_rate': '0.19'},
                       {'quantity': 1, 'unit_price_netto': '0.05', 'ust_rate': '0.19'},
                       {'quantity': 1, 'unit_price_netto': '0.025', 'ust_rate': '0.07'}])
    # 0,10 x 19 % = 0,019 -> 0,02; 0,03 (aus 0,025 kaufmännisch) x 7 % = 0,0021 -> 0,00
    assert s['zeilen'] == [Decimal('0.05'), Decimal('0.05'), Decimal('0.03')]
    assert [(g['netto'], g['ust']) for g in s['gruppen']] == [(Decimal('0.10'), Decimal('0.02')),
                                                             (Decimal('0.03'), Decimal('0.00'))]
    assert s['brutto'] == Decimal('0.15')


async def test_dublettenzusammenfuehrung_haengt_rechnung_um_inhalt_bleibt(umgebung):
    c, db = umgebung['client'], umgebung['db']
    rechnung = await _finalisiert(c)
    await _kunde(db, 'ziel')
    await db.execute("UPDATE belegtransaktion SET customer_id = 'ziel' WHERE customer_id = 'de'")
    await db.commit()
    neu = (await c.get(f'/api/eigene-rechnungen/{rechnung["id"]}')).json()
    assert neu['customer_id'] == 'ziel' and neu['dokument']['kunde']['name'] == 'Kunde de'


async def test_eingebaute_pdf_ohne_vorlage(umgebung, monkeypatch):
    monkeypatch.setattr(dokument, '_rendere_pdf', dokument.__dict__['_rendere_pdf_original'])
    monkeypatch.setattr(settings, 'rechnung_pdf_skript', None)
    rechnung = await _finalisiert(umgebung['client'])
    r = await umgebung['client'].get(f'/api/eigene-rechnungen/{rechnung["id"]}/pdf')
    assert r.status_code == 200 and r.content.startswith(b'%PDF') and b'factur-x.xml' in r.content


async def test_eingebaute_pdf_zeigt_alle_positionen_vollstaendig(umgebung, monkeypatch):
    """50 Positionen mit 500 Zeichen: Seitenumbruch, voller Text, Einzelpreis mit 4 Stellen, Summen sichtbar."""
    from pypdf import PdfReader
    monkeypatch.setattr(dokument, '_rendere_pdf', dokument.__dict__['_rendere_pdf_original'])
    monkeypatch.setattr(settings, 'rechnung_pdf_skript', None)
    text = ' '.join(['Leistungsumfang'] * 30) + ' ENDE'
    positionen = [{'description': f'P{i:02d} {text}'[:500], 'quantity': 100, 'unit_price_netto': 8.395,
                   'ust_rate': 0.19} for i in range(1, 51)]
    rechnung = await _finalisiert(umgebung['client'], _entwurf(positionen=positionen, notiz='Hinweis ' * 200))
    r = await umgebung['client'].get(f'/api/eigene-rechnungen/{rechnung["id"]}/pdf')
    assert r.status_code == 200
    seiten = PdfReader(BytesIO(r.content)).pages
    assert len(seiten) > 1
    inhalt = ' '.join(s.extract_text() for s in seiten)
    flach = ' '.join(inhalt.split())
    assert flach.count('ENDE') == 50 and 'P50' in flach
    assert '100 Stk. x 8,395' in flach and '839,50 EUR' in flach
    assert 'Gesamtbetrag' in flach and '49.950,25 EUR' in flach
    assert flach.count('Hinweis') == 200
    for seite in seiten:  # nichts unterhalb der Fußzeile oder ausserhalb der Seite
        ys = []
        seite.extract_text(visitor_text=lambda t, cm, tm, *_: ys.append(tm[5]) if t.strip() else None)
        assert min(ys) >= 14 * 72 / 25.4


async def test_liste_zeigt_stornopaar_unter_storniert(umgebung):
    c = umgebung['client']
    original = await _finalisiert(c)
    aktiv = await _finalisiert(c)
    await c.post(f'/api/eigene-rechnungen/{original["id"]}/storno')
    aktive = [r['invoice_number'] for r in (await c.get('/api/invoices', params={'state': 'active'})).json()]
    storniert = (await c.get('/api/invoices', params={'state': 'cancelled'})).json()
    assert aktive == [aktiv['nummer']]
    assert sorted(r['invoice_number'] for r in storniert) == ['FYR-2026-0001', 'FYR-2026-0003']
    assert all(r['storno_paar'] and not r['is_cancelled'] for r in storniert)


async def test_zahlstatus_meldet_fehlende_uebergabe(umgebung, monkeypatch, tmp_path):
    c = umgebung['client']
    rechnung = await _finalisiert(c)
    monkeypatch.setattr(settings, 'app_env', 'live')
    monkeypatch.setattr(settings, 'steuerpaket_generator_dir', tmp_path)
    monkeypatch.setattr(settings, 'datev_data_root', tmp_path / 'datei_statt_ordner.txt')
    (tmp_path / 'datei_statt_ordner.txt').write_text('x')
    r = await c.patch(f'/api/invoices/{rechnung["id"]}/payment-status', json={'status': 'paid', 'paid_on': '2026-12-19'})
    assert r.status_code == 200 and r.json()['export_hinweis'].startswith('Übergabe an den Steuerpaket-Generator')


async def test_versand_vorgaben_nutzen_profilvorlagen(umgebung):
    """Betreff, Text und Signatur aus dem Unternehmensprofil wie beim bisherigen Rechnungsversand."""
    c, db = umgebung['client'], umgebung['db']
    await update_company_profile(db, {
        'invoice_mail_subject_template': 'Ihre Rechnung {invoice_number} ({amount})',
        'invoice_mail_body_template': 'Hallo,\n\nRechnung {invoice_number} vom {invoice_date} von {company_name}.',
        'invoice_mail_signature': 'Team Muster'})
    await db.commit()
    rechnung = await _finalisiert(c)
    v = (await c.get(f'/api/eigene-rechnungen/{rechnung["id"]}/versand-vorgaben')).json()
    assert v['betreff'] == f'Ihre Rechnung {rechnung["nummer"]} (129,69 EUR)'
    assert v['text'] == f'Hallo,\n\nRechnung {rechnung["nummer"]} vom 19.12.2026 von Muster Handel.\n\nTeam Muster'
    storno = (await c.post(f'/api/eigene-rechnungen/{rechnung["id"]}/storno')).json()
    sid = storno.get('id') or storno['rechnung']['id']
    s = (await c.get(f'/api/eigene-rechnungen/{sid}/versand-vorgaben')).json()
    assert s['betreff'].startswith('Stornorechnung ') and s['text'].endswith('Team Muster')


async def test_archiv_pdf_erfuellt_pdfa3_grundlagen(umgebung, monkeypatch):
    """PDF/A-3 (ZUGFeRD): OutputIntent, Dokument-ID im Trailer, alle Schriften eingebettet.
    Mustang/veraPDF bestätigt das lokal; dieser Test hält die drei Bedingungen ohne Java fest."""
    from pypdf import PdfReader
    monkeypatch.setattr(dokument, '_rendere_pdf', dokument.__dict__['_rendere_pdf_original'])
    monkeypatch.setattr(settings, 'rechnung_pdf_skript', None)
    rechnung = await _finalisiert(umgebung['client'])
    pdf = PdfReader(BytesIO((await umgebung['client'].get(f'/api/eigene-rechnungen/{rechnung["id"]}/pdf')).content))
    assert pdf.trailer.get('/ID')
    intent = pdf.trailer['/Root']['/OutputIntents'][0].get_object()
    assert intent['/S'] == '/GTS_PDFA1' and intent['/DestOutputProfile'].get_object()['/N'] == 3
    for seite in pdf.pages:
        for schrift in (f.get_object() for f in seite['/Resources']['/Font'].values()):
            beschreibung = (schrift.get('/FontDescriptor')
                            or schrift['/DescendantFonts'][0].get_object()['/FontDescriptor']).get_object()
            assert {'/FontFile', '/FontFile2', '/FontFile3'} & set(beschreibung), schrift['/BaseFont']
    assert 'factur-x.xml' in pdf.attachments


@pytest.mark.parametrize('utc, erwartet', [
    ('2026-12-31T23:30:00', '2027-01-01'),   # Neujahr in Berlin, UTC noch Vorjahr
    ('2027-03-28T00:59:00', '2027-03-28'),   # vor der Umstellung (+1)
    ('2027-06-30T22:30:00', '2027-07-01'),   # Sommerzeit (+2)
    ('2027-10-30T22:30:00', '2027-10-31'),   # noch Sommerzeit
    ('2027-10-31T23:30:00', '2027-11-01'),   # Winterzeit (+1)
])
@pytest.mark.parametrize('ohne_zeitzonendaten', [False, True])
def test_rechnungsdatum_nach_berliner_geschaeftszeit(monkeypatch, utc, erwartet, ohne_zeitzonendaten):
    from datetime import datetime, timezone
    from zoneinfo import ZoneInfoNotFoundError
    if ohne_zeitzonendaten:
        def fehlt(_name):
            raise ZoneInfoNotFoundError('Europe/Berlin')
        monkeypatch.setattr(routen, 'ZoneInfo', fehlt)
    jetzt = datetime.fromisoformat(utc).replace(tzinfo=timezone.utc)
    assert routen._berlin_jetzt(jetzt).date().isoformat() == erwartet


async def test_eingebaute_pdf_kopf_ueberlappt_nicht(umgebung, monkeypatch):
    """Langer Firmenname wird links umbrochen und endet vor der Rechnungsnummer (Codex Runde 4)."""
    from pypdf import PdfReader
    from reportlab.pdfbase import pdfmetrics
    monkeypatch.setattr(dokument, '_rendere_pdf', dokument.__dict__['_rendere_pdf_original'])
    monkeypatch.setattr(settings, 'rechnung_pdf_skript', None)
    name = 'Muster Dienstleistungen und Beratung für Handel und Handwerk GmbH'
    await update_company_profile(umgebung['db'], {'company_name': name})
    await umgebung['db'].commit()
    rechnung = await _finalisiert(umgebung['client'])
    seite = PdfReader(BytesIO((await umgebung['client'].get(
        f'/api/eigene-rechnungen/{rechnung["id"]}/pdf')).content)).pages[0]
    stuecke = []
    seite.extract_text(visitor_text=lambda t, cm, tm, *_: stuecke.append((t.strip(), tm[4], tm[5])) if t.strip() else None)
    titel = next(s for s in stuecke if s[0] == f'Rechnung {rechnung["nummer"]}')
    nachbarn = [s for s in stuecke if abs(s[2] - titel[2]) < 1 and s is not titel]
    assert nachbarn and all(x + pdfmetrics.stringWidth(t, 'FyVeraBd', 12) < titel[1] for t, x, _ in nachbarn)
    assert name in ' '.join(seite.extract_text().split())


async def test_stornopaar_zaehlt_nicht_als_kauf(umgebung):
    """Kundenstatistik: Original und Gegenbeleg verrechnen sich im Umsatz, zählen aber nicht als Kauf
    und verschieben das letzte Kaufdatum nicht (Codex Runde 5); gilt auch für die Dublettenansicht."""
    from app.repositories.customer_duplicate_repo import _fetch_customer_rows
    from app.repositories.customer_repo import fetch_customer_by_id
    c, db = umgebung['client'], umgebung['db']
    await _finalisiert(c)
    umgebung['heute']['wert'] = date(2026, 12, 20)
    storniert = await _finalisiert(c)
    umgebung['heute']['wert'] = date(2026, 12, 21)
    assert (await c.post(f'/api/eigene-rechnungen/{storniert["id"]}/storno')).status_code == 201
    kunde = await fetch_customer_by_id(db, 'de')
    assert kunde.order_count == 1 and kunde.last_order_date == '2026-12-19'
    assert round(kunde.revenue_brutto, 2) == 129.69  # nur die bleibende Rechnung
    zeile = next(r for r in await _fetch_customer_rows(db) if r.id == 'de')
    assert zeile.order_count == 1 and zeile.last_order_date == '2026-12-19'


async def test_belegtitel_und_kundenname_in_der_rechnung(umgebung, monkeypatch):
    """Belegtitel als Projektreferenz in eingebauter PDF und Vorlagendaten (Codex Runde 6); Empfänger mit
    korrigiertem Anzeigenamen wie in Kunden-API und Entwurf (Codex Runde 7)."""
    from pypdf import PdfReader
    monkeypatch.setattr(dokument, '_rendere_pdf', dokument.__dict__['_rendere_pdf_original'])
    monkeypatch.setattr(settings, 'rechnung_pdf_skript', None)
    await umgebung['db'].execute("UPDATE customer SET name = 'Alter Importname', display_name = 'Korrigierte Firma' WHERE id = 'de'")
    await umgebung['db'].commit()
    rechnung = await _finalisiert(umgebung['client'], _entwurf(titel='Projekt Wartung Dezember'))
    pdf = PdfReader(BytesIO((await umgebung['client'].get(f'/api/eigene-rechnungen/{rechnung["id"]}/pdf')).content))
    text = ' '.join(' '.join(s.extract_text() for s in pdf.pages).split())
    assert 'Projekt Wartung Dezember' in text and 'Korrigierte Firma' in text and 'Alter Importname' not in text
    dok = (await umgebung['client'].get(f'/api/eigene-rechnungen/{rechnung["id"]}')).json()['dokument']
    daten = dokument.vorlagen_daten(dok)
    assert ['Projektreferenz', 'Projekt Wartung Dezember'] in daten['meta']
    assert daten['empfaenger']['firma'] == 'Korrigierte Firma'


async def test_steuerzeichen_sperren_finalisieren_solange_entwurf_korrigierbar(umgebung, monkeypatch):
    """XML-unzulässige Zeichen: Befund im Entwurf, Finalisieren 422 ohne Nummer, Entwurf bleibt (Codex Runde 8).
    Zusätzlich sperrt jede nicht erzeugbare E-Rechnung das Anlegen (letzte Sperre vor dem Commit)."""
    c, db = umgebung['client'], umgebung['db']
    r = await c.post('/api/eigene-rechnungen/entwuerfe', json=_entwurf(positionen=[
        {'description': 'Gerät\x0bModell', 'quantity': 1, 'unit_price_netto': 10, 'ust_rate': 0.19}],
        notiz='Danke\x01'))
    assert r.status_code == 201
    befunde = r.json()['befunde']
    assert any(b.startswith('Positionen: enthält ein unzulässiges Steuerzeichen') for b in befunde)
    assert any(b.startswith('Titel oder Nachbemerkung') for b in befunde)
    f = await c.post(f'/api/eigene-rechnungen/entwuerfe/{r.json()["id"]}/finalisieren')
    assert f.status_code == 422
    assert await _anzahl(db, 'SELECT COUNT(*) FROM eigene_rechnung') == 0
    assert await _anzahl(db, 'SELECT COUNT(*) FROM rechnung_entwurf') == 1

    def kaputt(_dok):
        raise ValueError('Schema verletzt')
    monkeypatch.setattr(dokument, 'baue_xml', kaputt)
    r2 = await c.post('/api/eigene-rechnungen/entwuerfe', json=_entwurf())
    f2 = await c.post(f'/api/eigene-rechnungen/entwuerfe/{r2.json()["id"]}/finalisieren')
    assert f2.status_code == 422 and 'E-Rechnung nicht erzeugbar' in f2.text
    assert await _anzahl(db, 'SELECT COUNT(*) FROM eigene_rechnung') == 0
    assert await _anzahl(db, 'SELECT COUNT(*) FROM rechnung_entwurf') == 2


async def test_eingebaute_pdf_ohne_ueberlappung_bei_grenzwerten(umgebung, monkeypatch):
    """Kein Text überdeckt einen anderen auf derselben Zeile: lange Einheit, Höchstpreise, lange Texte
    (Codex Runde 9). Breiten aus den eingebetteten Schriftmetriken."""
    from pypdf import PdfReader
    from reportlab.pdfbase import pdfmetrics
    monkeypatch.setattr(dokument, '_rendere_pdf', dokument.__dict__['_rendere_pdf_original'])
    monkeypatch.setattr(settings, 'rechnung_pdf_skript', None)
    positionen = [
        {'description': 'Beratung und technische Projektunterstützung ABC', 'quantity': 100,
         'einheit': 'Personentage', 'unit_price_netto': 100, 'ust_rate': 0.19},
        {'description': 'Großauftrag ' * 20, 'quantity': 999999, 'einheit': 'Lizenz-Pakete-Gold',
         'unit_price_netto': 999999.9999, 'ust_rate': 0.07},
        {'description': 'Kurz', 'quantity': 1, 'unit_price_netto': 0.0125, 'ust_rate': 0.19}]
    rechnung = await _finalisiert(umgebung['client'], _entwurf(positionen=positionen, titel='Projekt ' * 24))
    pdf = PdfReader(BytesIO((await umgebung['client'].get(f'/api/eigene-rechnungen/{rechnung["id"]}/pdf')).content))
    for seite in pdf.pages:
        stuecke = []

        def sammle(text, cm, tm, schrift, groesse):
            if text.strip():
                name = 'FyVeraBd' if 'Bold' in str((schrift or {}).get('/BaseFont', '')) else 'FyVera'
                stuecke.append((round(tm[5], 1), tm[4], tm[4] + pdfmetrics.stringWidth(text.strip(), name, groesse), text))
        seite.extract_text(visitor_text=sammle)
        assert stuecke
        for i, (y1, a1, b1, t1) in enumerate(stuecke):
            assert b1 <= 595.3 - 19 * 72 / 25.4, t1  # rechter Rand
            for y2, a2, b2, t2 in stuecke[i + 1:]:
                if y1 == y2:
                    assert b1 <= a2 + 0.5 or b2 <= a1 + 0.5, (t1, t2)


async def test_igl_storno_verlangt_eigene_ustidnr(umgebung):
    """Storno prüft die Verkäuferangaben nach dem Steuerfall des Originals (Codex Runde 10)."""
    c, db = umgebung['client'], umgebung['db']
    rechnung = await _finalisiert(c, _entwurf(kunde='fr', fall='igl', positionen=[
        {'description': 'Gerät', 'quantity': 1, 'unit_price_netto': 100, 'ust_rate': 0}]))
    await update_company_profile(db, {'ust_idnr': None})
    await db.commit()
    r = await c.post(f'/api/eigene-rechnungen/{rechnung["id"]}/storno')
    assert r.status_code == 422 and 'eigene USt-IdNr fehlt' in r.text
    assert await _anzahl(db, "SELECT COUNT(*) FROM eigene_rechnung WHERE art = 'storno'") == 0


async def test_archivierung_parallel_aus_zwei_prozessen_bleibt_konsistent(umgebung, monkeypatch):
    """Zwei Worker (eigene Verbindung, kein gemeinsamer asyncio-Lock) archivieren dieselbe Rechnung
    gleichzeitig: eine PDF gewinnt, beide liefern sie, Datei und Hash stimmen (Codex Runde 11)."""
    import time
    rechnung = await _finalisiert(umgebung['client'])
    dok = (await umgebung['client'].get(f'/api/eigene-rechnungen/{rechnung["id"]}')).json()['dokument']
    zaehler = {'n': 0}

    def langsame_pdf(_dok):
        zaehler['n'] += 1
        time.sleep(0.2)
        return _pdf_attrappe(_dok).replace(b'Testrechnung', f'Testrechnung {zaehler["n"]}'.encode())
    monkeypatch.setattr(dokument, '_rendere_pdf', langsame_pdf)

    class OhneSperre:
        async def __aenter__(self):
            return None

        async def __aexit__(self, *_):
            return False
    monkeypatch.setattr(dokument, '_LOCK', OhneSperre())
    zweite = await aiosqlite.connect(str(umgebung['pfad']))
    zweite.row_factory = aiosqlite.Row
    await _apply_pragmas(zweite)
    try:
        (pdf1, h1), (pdf2, h2) = await asyncio.gather(
            dokument.archiv_pdf(umgebung['db'], rechnung['id'], dok),
            dokument.archiv_pdf(zweite, rechnung['id'], dok))
    finally:
        await zweite.close()
    assert zaehler['n'] == 2 and h1 == h2 and pdf1 == pdf2
    row = await dokument._gespeichert(umgebung['db'], rechnung['id'])
    assert dokument._lies_archiv(row) == pdf1
    assert not list(dokument.archiv_ordner().glob('*.tmp'))


async def test_export_liest_und_schreibt_unter_der_schreibsperre(umgebung, monkeypatch, tmp_path):
    """Kein anderer Worker kann zwischen Lesen und Veröffentlichen des Exports schreiben (Codex Runde 12)."""
    from app.services import eigene_rechnung_export as export
    c = umgebung['client']
    await _finalisiert(c)
    monkeypatch.setattr(settings, 'app_env', 'live')
    monkeypatch.setattr(settings, 'steuerpaket_generator_dir', tmp_path)
    original = export.export_inhalt
    beobachtet = {}

    async def mit_probe(db):
        inhalt = await original(db)
        zweite = await aiosqlite.connect(str(umgebung['pfad']), timeout=0)
        try:
            await zweite.execute('BEGIN IMMEDIATE')
            beobachtet['gesperrt'] = False
            await zweite.rollback()
        except sqlite3.OperationalError as exc:
            beobachtet['gesperrt'] = 'locked' in str(exc)
        finally:
            await zweite.close()
        return inhalt
    monkeypatch.setattr(export, 'export_inhalt', mit_probe)
    ziel = await export.schreibe_export(umgebung['db'])
    assert beobachtet == {'gesperrt': True}
    assert len(json.loads(ziel.read_text(encoding='utf-8'))['rechnungen']) == 1
    assert not umgebung['db'].in_transaction and not list(ziel.parent.glob('*.tmp'))


def test_zeilen_ust_summiert_sich_zur_gruppensteuer():
    D = Decimal
    fuenf = [(D('10.03'), D('0.19'))] * 5
    assert repo.zeilen_ust(fuenf) == [D('1.90'), D('1.90'), D('1.91'), D('1.91'), D('1.91')]
    storno = [(-n, s) for n, s in fuenf]
    assert repo.zeilen_ust(storno) == [-x for x in repo.zeilen_ust(fuenf)]
    gemischt = [(D('0.02'), D('0.19'))] * 5 + [(D('3.33'), D('0.07'))] * 3
    ust = repo.zeilen_ust(gemischt)
    assert sum(ust[:5]) == D('0.02') and sum(ust[5:]) == D('0.70')
    staffel = [D(x) for x in ('4.03', '5.03', '6.03', '7.03', '8.03')]  # gleiche Reste: Index entscheidet
    assert [str(n + u) for n, u in zip(staffel, repo.zeilen_ust([(n, D('0.19')) for n in staffel]))] == \
        ['4.79', '5.98', '7.18', '8.37', '9.56']  # gleiche Werte prüft der Frontend-Test zeilenBrutto


async def test_bruttozeilen_passen_zum_rechnungskopf(umgebung):
    """Gespeicherte Bruttozeilen summieren sich zum Kopf, auch beim Storno (Codex Runde 13)."""
    c, db = umgebung['client'], umgebung['db']
    pos = [{'description': f'Teil {i}', 'quantity': 1, 'unit_price_netto': 10.03, 'ust_rate': 0.19} for i in range(5)]
    rechnung = await _finalisiert(c, _entwurf(positionen=pos))
    storno = (await c.post(f'/api/eigene-rechnungen/{rechnung["id"]}/storno')).json()
    for bt_id in (rechnung['id'], storno.get('id') or storno['rechnung']['id']):
        kopf, zeilen = await (await db.execute(
            'SELECT bt.brutto, (SELECT ROUND(SUM(total_brutto), 2) FROM belegtransaktion_position p'
            ' WHERE p.belegtransaktion_id = bt.id) FROM belegtransaktion bt WHERE bt.id = ?', (bt_id,))).fetchone()
        assert abs(kopf) == 59.68 and round(kopf, 2) == zeilen


async def test_cockpit_zaehlt_stornopaar_nicht_als_verkauf(umgebung):
    """Cockpit-Verkaufszähler mit allen Quellen: Stornopaar zählt nicht, Umsatz verrechnet sich (Codex Runde 15)."""
    from app.repositories.invoice_repo import fetch_woocommerce_revenue_summary
    c, db = umgebung['client'], umgebung['db']
    await _finalisiert(c)
    storniert = await _finalisiert(c)
    await c.post(f'/api/eigene-rechnungen/{storniert["id"]}/storno')
    summe = await fetch_woocommerce_revenue_summary(db, 2026, alle_quellen=True)
    assert sum(m.orders for m in summe.months) == 1
    assert round(sum(m.netto for m in summe.months), 2) == 109.99
