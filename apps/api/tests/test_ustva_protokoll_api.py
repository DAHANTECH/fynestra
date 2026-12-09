"""Protokoll-Upload über die echte ASGI-App gegen eine Temp-DB und einen Temp-Drive-Ordner.

Akzeptanzkriterien 1 bis 5 der Spezifikation (Teilauftrag 1). Die PDFs entstehen aus den
synthetischen Text-Fixtures im Format der Juli-Protokolle und laufen durch pdfplumber.
"""
import json
from pathlib import Path

import aiosqlite
import pytest
from httpx import ASGITransport, AsyncClient

import app.api.routes.ustva_protokoll as route
from app.core.config import settings
from app.core.database import _run_migrations, get_v2_db
from app.main import app

_FIX = Path(__file__).resolve().parent / 'fixtures' / 'elster_protokoll'
BERICHTIGUNG = (_FIX / 'juli_2026_berichtigung_14-08-2026.txt').read_text(encoding='utf-8')
ERSTMELDUNG = (_FIX / 'juli_2026_erstmeldung_14-08-2026.txt').read_text(encoding='utf-8')
TICKET_B = 'synthetisch00000000000000000002'
TICKET_E = 'synthetisch00000000000000000001'
JULI = {'period_year': 2026, 'period_kind': 'monat', 'period_index': 7}
_FRIST = "SELECT nachweis_ref FROM tax_filing WHERE idempotenz_key = 'DE:uva:2026:M7'"
_LAUF = "SELECT protocol_ref FROM tax_package_run WHERE package_type = 'de_ustva'"


def pdf_aus_text(text: str) -> bytes:
    """Minimales PDF (Helvetica, WinAnsi), das pdfplumber zeilengetreu zurückliest."""
    befehle = ['BT', '/F1 9 Tf', '11 TL', '20 820 Td']
    for zeile in text.splitlines():
        sicher = zeile.replace('\\', '\\\\').replace('(', '\\(').replace(')', '\\)')
        befehle.append(f'({sicher}) Tj T*')
    befehle.append('ET')
    stream = '\n'.join(befehle).encode('cp1252')
    objekte = [
        b'<< /Type /Catalog /Pages 2 0 R >>',
        b'<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
        b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 1200 842] /Contents 4 0 R '
        b'/Resources << /Font << /F1 5 0 R >> >> >>',
        b'<< /Length ' + str(len(stream)).encode() + b' >>\nstream\n' + stream + b'\nendstream',
        b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>',
    ]
    daten = b'%PDF-1.4\n'
    offsets = []
    for nummer, objekt in enumerate(objekte, start=1):
        offsets.append(len(daten))
        daten += f'{nummer} 0 obj\n'.encode() + objekt + b'\nendobj\n'
    xref = len(daten)
    daten += f'xref\n0 {len(objekte) + 1}\n0000000000 65535 f \n'.encode()
    daten += b''.join(f'{o:010d} 00000 n \n'.encode() for o in offsets)
    daten += f'trailer\n<< /Size {len(objekte) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n'.encode()
    return daten


PDF_BERICHTIGUNG = pdf_aus_text(BERICHTIGUNG)
PDF_ERSTMELDUNG = pdf_aus_text(ERSTMELDUNG)


async def _meldung(db, row_id, *, imported_at, kz66, kz83, kz67=None, provenance=None, kz84=None, kz85=None):
    await db.execute(
        """
        INSERT INTO ustva_authority
          (id, period_label, period_year, period_kind, period_month, period_quarter, period_start,
           period_end, source_kind, finality, source_label, source_file, source_sha256, filed_at,
           confidence, owner_verified, kz81_base, kz81_tax, kz37_summe_ust, kz43_base, kz66_vorsteuer,
           kz67, kz83_zahllast, kz84_base, kz84_tax, provenance_json, imported_at)
        VALUES (?, '2026-07', 2026, 'month', 7, 3, '2026-07-01', '2026-08-01', 'ustva_filed', 'final',
                'Test', ?, 'sha', NULL, 'high', 0, 4200, 798.00, 798.00, 1500, ?, ?, ?, ?, ?, ?, ?)
        """,
        (row_id, f'{row_id}.xml', kz66, kz67, kz83, kz84, kz85,
         json.dumps(provenance or {}), imported_at),
    )


@pytest.fixture
async def umgebung(tmp_path, monkeypatch):
    db = await aiosqlite.connect(str(tmp_path / 'test.db'))
    db.row_factory = aiosqlite.Row
    await _run_migrations(db)
    cur = await db.execute("UPDATE company_profile SET st_nr_de = '12/345/67890'")
    if cur.rowcount == 0:
        await db.execute("INSERT INTO company_profile (id, legal_form, ust_mode, ust_rhythm, st_nr_de)"
                         " VALUES ('default', 'EU', 'ist', 'm', '12/345/67890')")
    await db.commit()

    root = tmp_path / 'drive'
    de = root / '2026' / 'Steuerpaket' / 'DE'
    de.mkdir(parents=True)
    monkeypatch.setattr(settings, 'steuerpaket_drive_root', root)
    monkeypatch.setattr(route, 'DRIVE_ID_WARTEZEIT_S', 0.0)
    ids: dict[str, str | None] = {'wert': 'DRIVEID-berichtigung'}
    monkeypatch.setattr(route, 'drive_datei_id', lambda pfad: ids['wert'] and f"{ids['wert']}-{pfad.name[-12:-4]}")

    async def override():
        yield db

    app.dependency_overrides[get_v2_db] = override
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
        yield {'db': db, 'client': client, 'sonstige': de / '2026-07_Juli_Steuerpaket_DE' / 'Sonstige', 'ids': ids}
    app.dependency_overrides.pop(get_v2_db, None)
    await db.close()


async def _hochladen(client, pdf, params=JULI):
    return await client.post('/api/ustva/protokoll', params=params,
                             files={'datei': ('protokoll.pdf', pdf, 'application/pdf')})


async def _eine(db, sql, *args):
    return await (await db.execute(sql, args)).fetchone()


async def test_juli_protokoll_wird_gegen_meldung_übernommen_und_ist_idempotent(umgebung):
    db, client = umgebung['db'], umgebung['client']
    await _meldung(db, 'erste-berichtigung', imported_at='2026-09-10 16:00:00', kz66=400.50, kz83=397.50,
                   provenance={'berichtigung': 1})
    await db.execute(
        "INSERT INTO tax_filing (id, idempotenz_key, country, kind, period_year, period_kind, period_index,"
        " status, erledigt_am, eingereicht_am, note, nachweis_ref)"
        " VALUES ('tf1', 'DE:uva:2026:M7', 'DE', 'uva', 2026, 'monat', 7, 'eingereicht', '2026-08-18',"
        " '2026-08-18', 'Notiz vom Owner', 'ELSTER-Transferticket von Hand')")
    await db.commit()

    antwort = await _hochladen(client, PDF_BERICHTIGUNG)
    assert antwort.status_code == 200, antwort.text
    daten = antwort.json()
    link = f'https://drive.google.com/file/d/DRIVEID-berichtigung-{TICKET_B[-8:]}/view'
    assert daten == {'transferticket': TICKET_B, 'eingang_server_at': '2026-08-18T11:30:00',
                     'drive_link': link, 'datei': f'UStVA_2026-07_Uebertragungsprotokoll_{TICKET_B}.pdf',
                     'status': 'übernommen'}

    meldung = await _eine(db, 'SELECT * FROM ustva_authority WHERE id = ?', 'erste-berichtigung')
    assert (meldung['transferticket'], meldung['eingang_server_at'], meldung['protokoll_link'],
            meldung['filed_at']) == (TICKET_B, '2026-08-18T11:30:00', link, '2026-08-18')
    frist = await _eine(db, "SELECT * FROM tax_filing WHERE idempotenz_key = 'DE:uva:2026:M7'")
    assert (frist['eingereicht_am'], frist['nachweis_ref'], frist['note']) == ('2026-08-18', link, 'Notiz vom Owner')
    lauf = await _eine(db, "SELECT * FROM tax_package_run WHERE package_type = 'de_ustva'")
    assert (lauf['status'], lauf['protocol_ref'], lauf['submitted_at']) == ('submitted', link, '2026-08-18T11:30:00')
    audit = await _eine(db, "SELECT COUNT(*) FROM audit_log WHERE entity_type = 'ustva_authority'")
    assert audit[0] == 1

    dateien = sorted(p.name for p in umgebung['sonstige'].iterdir())
    assert dateien == [f'UStVA_2026-07_Uebertragungsprotokoll_{TICKET_B}.pdf']
    assert (umgebung['sonstige'] / dateien[0]).read_bytes() == PDF_BERICHTIGUNG

    # Zweiter Upload desselben PDFs: nichts ändert sich.
    zweit = await _hochladen(client, PDF_BERICHTIGUNG)
    assert zweit.status_code == 200
    assert zweit.json()['status'] == 'bereits übernommen'
    assert sorted(p.name for p in umgebung['sonstige'].iterdir()) == dateien
    audit = await _eine(db, 'SELECT COUNT(*) FROM audit_log')
    assert audit[0] == 3  # ustva_authority, tax_filing, tax_package_run - kein weiterer Eintrag


async def test_gegen_zweite_berichtigung_abgelehnt_ohne_änderung(umgebung):
    db, client = umgebung['db'], umgebung['client']
    await _meldung(db, 'zweite-berichtigung', imported_at='2026-09-11 09:00:00', kz66=1100.00, kz83=-302.00,
                   kz67=171.00, kz84=600, kz85=114.00,
                   provenance={'berichtigung': 2, 'kz46_base_ohne_spalte': 300, 'kz47_tax_ohne_spalte': 57.00})
    await db.commit()

    antwort = await _hochladen(client, PDF_BERICHTIGUNG)
    assert antwort.status_code == 422
    abw = {a['feld']: a for a in antwort.json()['abweichungen']}
    assert abw['Kz 66'] == {'feld': 'Kz 66', 'soll': '1.100,00 €', 'ist': '400,50 €'}
    assert abw['Kz 83'] == {'feld': 'Kz 83', 'soll': '-302,00 €', 'ist': '397,50 €'}

    meldung = await _eine(db, "SELECT transferticket, protokoll_sha256 FROM ustva_authority")
    assert tuple(meldung) == (None, None)
    assert (await _eine(db, "SELECT COUNT(*) FROM tax_filing WHERE idempotenz_key = 'DE:uva:2026:M7'"))[0] == 0
    assert (await _eine(db, "SELECT COUNT(*) FROM tax_package_run WHERE package_type = 'de_ustva'"))[0] == 0
    assert (await _eine(db, 'SELECT COUNT(*) FROM audit_log'))[0] == 0
    assert not umgebung['sonstige'].exists()


async def test_pdf_ohne_transferticket_wird_abgelehnt(umgebung):
    ohne = '\n'.join(z for z in BERICHTIGUNG.splitlines() if 'Transferticket' not in z)
    antwort = await _hochladen(umgebung['client'], pdf_aus_text(ohne))
    assert antwort.status_code == 422
    assert antwort.json() == {'detail': 'Kein ELSTER-Übertragungsprotokoll', 'abweichungen': []}


async def test_keine_pdf_datei_und_keine_sollfassung(umgebung):
    client = umgebung['client']
    antwort = await client.post('/api/ustva/protokoll', params=JULI,
                                files={'datei': ('a.txt', b'kein pdf', 'text/plain')})
    assert antwort.status_code == 415
    antwort = await _hochladen(client, PDF_BERICHTIGUNG)
    assert antwort.status_code == 422
    assert 'keine Sollfassung' in antwort.json()['detail']


async def test_momentaufnahme_ergibt_neue_meldung_und_archiviert_gleichen_namen(umgebung):
    db, client = umgebung['db'], umgebung['client']
    snapshot = await client.post('/api/ustva/export-snapshot', json={
        **JULI, 'berichtigt': False, 'xml': '<Anmeldungssteuern/>',
        'kennzahlen': {'81': 4200, '43': 1500, '66': 410.25, '83': 387.75},
    })
    assert snapshot.status_code == 200, snapshot.text
    umgebung['sonstige'].mkdir(parents=True)
    alt = umgebung['sonstige'] / f'UStVA_2026-07_Uebertragungsprotokoll_{TICKET_E}.pdf'
    alt.write_bytes(b'%PDF-alte Fassung')

    antwort = await _hochladen(client, PDF_ERSTMELDUNG)
    assert antwort.status_code == 200, antwort.text
    assert alt.read_bytes() == PDF_ERSTMELDUNG
    archiv = list((umgebung['sonstige'] / '_Archiv').iterdir())
    assert len(archiv) == 1 and archiv[0].read_bytes() == b'%PDF-alte Fassung'

    meldung = await _eine(db, 'SELECT * FROM ustva_authority')
    assert meldung['source_kind'] == 'ustva_filed'
    assert meldung['transferticket'] == TICKET_E
    assert (meldung['kz66_vorsteuer'], meldung['kz83_zahllast'], meldung['kz81_tax'],
            meldung['kz37_summe_ust']) == (410.25, 387.75, 798.00, 798.00)
    provenance = json.loads(meldung['provenance_json'])
    assert provenance['quelle'] == 'elster_protokoll'
    assert provenance['momentaufnahme_id'] == snapshot.json()['id']
    assert provenance['berichtigt'] is False


async def test_momentaufnahme_ohne_kz83_wird_abgelehnt(umgebung):
    antwort = await umgebung['client'].post('/api/ustva/export-snapshot', json={
        **JULI, 'xml': '<x/>', 'kennzahlen': {'81': 4200}})
    assert antwort.status_code == 422


async def test_link_folgt_und_wird_beim_nächsten_aufruf_nachgeholt(umgebung):
    db, client, ids = umgebung['db'], umgebung['client'], umgebung['ids']
    await _meldung(db, 'erste-berichtigung', imported_at='2026-09-10 16:00:00', kz66=400.50, kz83=397.50)
    await db.commit()
    ids['wert'] = None

    antwort = await _hochladen(client, PDF_BERICHTIGUNG)
    assert antwort.json()['status'] == 'link folgt'
    assert antwort.json()['drive_link'] is None
    vorläufig = f'ELSTER-Transferticket {TICKET_B}'
    assert (await _eine(db, _FRIST))[0] == vorläufig
    assert (await _eine(db, _LAUF))[0] == vorläufig

    ids['wert'] = 'DRIVEID-spaet'
    stand = await client.get('/api/ustva/protokoll', params=JULI)
    link = f'https://drive.google.com/file/d/DRIVEID-spaet-{TICKET_B[-8:]}/view'
    assert stand.json()['status'] == 'übernommen'
    assert stand.json()['drive_link'] == link
    assert (await _eine(db, 'SELECT protokoll_link FROM ustva_authority'))[0] == link
    assert (await _eine(db, _FRIST))[0] == link
    assert (await _eine(db, _LAUF))[0] == link


async def test_älteres_protokoll_setzt_frist_nicht_zurück(umgebung):
    db, client = umgebung['db'], umgebung['client']
    await _meldung(db, 'erstmeldung', imported_at='2026-09-01 10:00:00', kz66=410.25, kz83=387.75,
                   provenance={'berichtigung': 0})
    await _meldung(db, 'berichtigung', imported_at='2026-09-02 10:00:00', kz66=400.50, kz83=397.50,
                   provenance={'berichtigung': 1})
    await db.commit()

    assert (await _hochladen(client, PDF_BERICHTIGUNG)).status_code == 200
    link_b = (await _eine(db, _FRIST))[0]
    # Danach ist die Erstmeldung die jüngste Meldung ohne Ticket; ihr Protokoll wird übernommen,
    # Frist und Paketlauf behalten aber den Nachweis der Berichtigung.
    antwort = await _hochladen(client, PDF_ERSTMELDUNG)
    assert antwort.status_code == 200, antwort.text
    assert (await _eine(db, "SELECT transferticket FROM ustva_authority WHERE id = 'erstmeldung'"))[0] == TICKET_E
    assert (await _eine(db, _FRIST))[0] == link_b
    assert (await _eine(db, _LAUF))[0] == link_b
    stand = await client.get('/api/ustva/protokoll', params=JULI)
    assert stand.json()['transferticket'] == TICKET_B


async def test_demo_betrieb_ohne_testordner_schreibt_nicht_nach_drive(umgebung, monkeypatch):
    db, client = umgebung['db'], umgebung['client']
    await _meldung(db, 'erste-berichtigung', imported_at='2026-09-10 16:00:00', kz66=400.50, kz83=397.50)
    await db.commit()
    monkeypatch.setattr(settings, 'steuerpaket_drive_root', None)
    monkeypatch.setattr(settings, 'app_env', 'demo')
    antwort = await _hochladen(client, PDF_BERICHTIGUNG)
    assert antwort.status_code == 409
    assert (await _eine(db, 'SELECT transferticket FROM ustva_authority'))[0] is None


@pytest.mark.parametrize('quelle', ['momentaufnahme', 'meldung'])
async def test_doppelklick_zweiter_gleichzeitiger_upload_antwortet_bereits_übernommen(umgebung, monkeypatch, quelle):
    """Beide Uploads passieren die Idempotenzprüfung, bevor einer geschrieben hat: der zweite
    darf weder 500 liefern noch die Meldung ein zweites Mal beschreiben."""
    db, client = umgebung['db'], umgebung['client']
    if quelle == 'momentaufnahme':
        antwort = await client.post('/api/ustva/export-snapshot', json={
            **JULI, 'xml': '<x/>', 'kennzahlen': {'81': 4200, '43': 1500, '66': 410.25, '83': 387.75}})
        assert antwort.status_code == 200
        pdf, ticket = PDF_ERSTMELDUNG, TICKET_E
    else:
        await _meldung(db, 'erste-berichtigung', imported_at='2026-09-10 16:00:00', kz66=400.50, kz83=397.50)
        await db.commit()
        pdf, ticket = PDF_BERICHTIGUNG, TICKET_B
    assert (await _hochladen(client, pdf)).json()['status'] == 'übernommen'
    audit_vorher = (await _eine(db, 'SELECT COUNT(*) FROM audit_log'))[0]

    # Race nachstellen: die beiden Idempotenzprüfungen sehen den ersten Upload noch nicht, und
    # die Sollfassung ist noch die Meldung ohne Ticket.
    echt = route.fetch_meldung_mit_protokoll
    aufrufe = {'n': 0}

    async def noch_nicht_sichtbar(db_, **kwargs):
        aufrufe['n'] += 1
        return None if aufrufe['n'] <= 2 else await echt(db_, **kwargs)

    monkeypatch.setattr(route, 'fetch_meldung_mit_protokoll', noch_nicht_sichtbar)
    if quelle == 'meldung':
        async def alte_sollfassung(db_, label):
            return dict(await _eine(db_, "SELECT * FROM ustva_authority WHERE id = 'erste-berichtigung'"))
        monkeypatch.setattr(route, 'fetch_sollfassung_meldung', alte_sollfassung)

    zweit = await _hochladen(client, pdf)
    assert zweit.status_code == 200, zweit.text
    assert zweit.json()['status'] == 'bereits übernommen'
    assert zweit.json()['transferticket'] == ticket
    dateien = sorted(p.name for p in umgebung['sonstige'].iterdir())
    assert dateien == [f'UStVA_2026-07_Uebertragungsprotokoll_{ticket}.pdf']
    assert (umgebung['sonstige'] / dateien[0]).read_bytes() == pdf
    assert (await _eine(db, 'SELECT COUNT(*) FROM ustva_authority WHERE transferticket IS NOT NULL'))[0] == 1
    assert (await _eine(db, 'SELECT COUNT(*) FROM audit_log'))[0] == audit_vorher
