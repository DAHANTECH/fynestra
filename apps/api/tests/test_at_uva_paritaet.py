"""AT-UVA-Paket gleichwertig zum händisch geprüften Paket Q3/2026 (Auftrag 04.11.2026,
docs/ai/AUFTRAG-AT-UVA-Paritaet.md): Zahllast mit § 27 Abs. 4-Aufteilung und Variante (b),
Nachweise aus dem Drive-Quartalsordner mit Pflichtprüfung je Rechnung, UID-Prüfung,
Mailentwurf ohne deutsche Steuerberatung."""
import io
import os
import zipfile
import zlib

import openpyxl
import pytest

from app.repositories.tax_package_bundle_repo import (
    _at_monolith_email_text,
    _at_zahllast,
    build_tax_package_bundle,
)
from app.services import at_nachweise
from app.repositories.company_profile_repo import update_company_profile
from app.services.at_nachweise import lies_belegordner, pdf_text, prüfe_rechnungen
from app.services.vat_ledger import AT_BERICHTIGUNGSHINWEIS

from tests.test_at_uva_q3_2026_golden import Q3, cent, datenbank  # noqa: F401  (Fixture-Helfer)


# Die bislang implizite UID ist jetzt explizite Konfiguration dieses Testfalls.
AT_UID = 'ATU87654321'
TEST_PROFILE = {
    'ust_idnr_at': AT_UID,
    'steuerberater_at_email': 'beratung@example.com',
    'steuerberater_at_cc': 'assistenz@example.com',
}


def _pdf(text: str) -> bytes:
    """Minimales PDF wie StoreaBill: Flate-Stream mit UTF-16BE-Strings."""
    roh = text.encode('utf-16-be').replace(b'\\', b'\\\\').replace(b'(', b'\\(').replace(b')', b'\\)')
    inhalt = zlib.compress(b'BT (' + roh + b') Tj ET')
    return b'%PDF-1.4\n1 0 obj << /Filter /FlateDecode >>\nstream\n' + inhalt + b'\nendstream\nendobj\n%%EOF'


def _quartalsordner(root, name='2026-Q3_Jul-Sep_Steuerpaket_AT'):
    ordner = root / '2026' / 'Steuerpaket' / 'AT' / name
    ein = ordner / '01_AT-Einnahmen'
    (ein / 'Ausfuhrnachweis_Musterkunde').mkdir(parents=True)
    (ein / '910000036_Berichtigung_ENTWURF').mkdir()
    (ordner / '02_Steuerberater-Honorar').mkdir()
    (ein / '20260708_AR_910000025_Mustermann_624,00-EUR.pdf').write_bytes(
        _pdf('Umsatzsteuer-ID: DE111222333 Rechnung 910000025'))
    (ein / '20260814_AR_910000028_Musterkunde_1210,00-EUR.pdf').write_bytes(_pdf(f'UID: {AT_UID}'))
    (ein / '20260916_AR_910000036_Beispiel-GmbH_1155,00-EUR.pdf').write_bytes(_pdf('Umsatzsteuer-ID: DE111222333'))
    (ein / 'Ausfuhrnachweis_Musterkunde' / '20260917_Austrittsbestaetigung_Musterkunde_MRN-26AT000000TEST0001.pdf').write_bytes(b'%PDF')
    (ein / 'Ausfuhrnachweis_Musterkunde' / '20260917_Mail_Dachser_Austrittsbestaetigung_MRN-26AT000000TEST0001.pdf').write_bytes(b'%PDF')
    (ein / '910000036_Berichtigung_ENTWURF' / 'ENTWURF_1_Stornorechnung_zu_910000036.pdf').write_bytes(b'%PDF')
    (ein / '910000036_Berichtigung_ENTWURF' / 'ENTWURF_2_Rechnung_A_zu_910000036.pdf').write_bytes(b'%PDF')
    (ein / '910000036_Berichtigung_ENTWURF' / '20260916_Rechnung_910000036_falsch_0-Prozent.pdf').write_bytes(b'%PDF')
    (ordner / '02_Steuerberater-Honorar' / 'Honorarnote_TEST-1001.pdf').write_bytes(b'%PDF')
    # Nicht ins Paket: Wurzel (Mails, eigene Tabellen), MAIL_/ERSETZT_, versteckte Dateien, Symlinks.
    (ordner / '00_AT-ZUSAMMENFASSUNG.xlsx').write_bytes(b'x')
    (ordner / 'MAIL_musterfrau.txt').write_text('alt')
    (ein / 'ERSETZT_alt.pdf').write_bytes(b'%PDF')
    (ein / '.DS_Store').write_bytes(b'x')
    (ordner / '_intern_FYNESTRA-Gegenprobe').mkdir()
    (ordner / '_intern_FYNESTRA-Gegenprobe' / 'VERGLEICH.txt').write_text('intern')
    return ordner


BELEGE = [
    dict(id='a', invoice_number='910000025', customer_name='Max Mustermann', kennzahl='022',
         netto=520.0, ust_amount=104.0, steuer_soll=104.0, pruefhinweis=''),
    dict(id='b', invoice_number='910000028', customer_name='Max Musterkunde', kennzahl='011',
         netto=1100.00, ust_amount=0.0, steuer_soll=0.0, pruefhinweis=''),
    dict(id='c', invoice_number='910000036', customer_name='Erika Musterfrau', kennzahl='022', customer_uid='ATU12345678',
         netto=990.00, ust_amount=0.0, steuer_soll=198.00, pruefhinweis=AT_BERICHTIGUNGSHINWEIS),
]
KENNZAHLEN = [
    dict(kennzahl='000', label='Gesamtumsatz', count=3, bemessung=2610.00, steuer=104.0, steuer_soll=302.00),
    dict(kennzahl='022', label='Ausgangs-USt 20%', count=2, bemessung=1510.00, steuer=104.0, steuer_soll=302.00),
    dict(kennzahl='017', label='ig. Lieferungen', count=0, bemessung=0.0, steuer=0.0, steuer_soll=0.0),
    dict(kennzahl='011', label='Ausfuhrlieferungen', count=1, bemessung=1100.00, steuer=0.0, steuer_soll=0.0),
    dict(kennzahl='060', label='Vorsteuer (erfasster Bestand)', count=0, bemessung=0.0, steuer=0.0, steuer_soll=0.0),
]


def test_pdf_text_liest_utf16_und_escapes():
    assert 'DE111222333' in pdf_text(_pdf('Umsatzsteuer-ID: DE111222333 (Kopie)'))
    assert pdf_text(b'%PDF ohne Stream') == ''


def test_belegordner_nimmt_nur_unterordner_ohne_mail_ersetzt_versteckt_symlink(tmp_path):
    os.symlink('/etc/hosts', _quartalsordner(tmp_path) / '01_AT-Einnahmen' / 'link.pdf')
    ordner = lies_belegordner(2026, 3, tmp_path)
    assert ordner.status == 'gefunden'
    pfade = [d.pfad for d in ordner.dateien]
    assert len(pfade) == 9
    assert not any(p.startswith(('00_', 'MAIL_')) or 'ERSETZT_' in p or 'DS_Store' in p for p in pfade)
    assert [p for p, _ in ordner.übersprungen] == ['01_AT-Einnahmen/link.pdf']


def test_belegordner_fehlt_und_mehrdeutig(tmp_path):
    assert lies_belegordner(2026, 3, tmp_path).status == 'fehlt'
    assert lies_belegordner(2026, 3, None).status == 'nicht_pruefbar'   # conftest: kein Drive
    _quartalsordner(tmp_path)
    _quartalsordner(tmp_path, '2026-Q3_Kopie')
    assert lies_belegordner(2026, 3, tmp_path).status == 'nicht_pruefbar'


def test_pruefung_je_rechnung(tmp_path):
    _quartalsordner(tmp_path)
    p = {x.invoice_number: x for x in prüfe_rechnungen(BELEGE, lies_belegordner(2026, 3, tmp_path), ust_idnr_at=AT_UID)}
    assert p['910000025'].uid_frage == f'Die Rechnung trägt DE111222333 statt meiner österreichischen UID {AT_UID}.'
    assert p['910000025'].fehlt == []
    assert p['910000028'].mrn == '26AT000000TEST0001' and p['910000028'].uid_frage is None
    assert p['910000036'].berichtigung_ordner == '910000036_Berichtigung_ENTWURF'
    assert p['910000036'].uid_frage is None   # wird ohnehin neu ausgestellt
    # Ohne Ordner fehlt alles, was Pflicht ist - nichts wird als vorhanden geraten.
    leer = {x.invoice_number: x for x in prüfe_rechnungen(BELEGE, lies_belegordner(2026, 3, tmp_path / 'x'), ust_idnr_at=AT_UID)}
    assert leer['910000028'].fehlt == ['Rechnungs-PDF (Dateiname mit AR_910000028)',
                                       'Austrittsbestätigung (Ausfuhrnachweis)']
    assert any('Berichtigung' in f for f in leer['910000036'].fehlt)


def test_zahllast_wie_handpaket_q3():
    z = _at_zahllast(KENNZAHLEN, BELEGE)
    a, b = z['a'], z['b']
    assert [cent(a[k]) for k in ('kz000', 'kz022', 'ust', 'zahllast', 'kunde', 'eigen')] == [
        261000, 151000, 30200, 30200, 19800, 10400]
    assert [cent(b[k]) for k in ('kz000', 'kz022', 'ust', 'zahllast', 'kunde', 'eigen')] == [
        244500, 134500, 26900, 26900, 16500, 10400]
    ohne_fall = _at_zahllast(KENNZAHLEN, BELEGE[:2])
    assert ohne_fall['b'] is None
    # Altweg ohne Soll-USt / ohne Kz 060: Zahllast bleibt offen.
    assert _at_zahllast([dict(k, steuer_soll=None) for k in KENNZAHLEN if k['kennzahl'] != '060'], BELEGE) is None


def test_mail_ohne_deutsche_steuerberatung_mit_fragen(tmp_path):
    _quartalsordner(tmp_path)
    ordner = lies_belegordner(2026, 3, tmp_path)
    text = _at_monolith_email_text('Q3/2026', KENNZAHLEN, BELEGE, [],
                                   zahllast=_at_zahllast(KENNZAHLEN, BELEGE),
                                   prüfungen=prüfe_rechnungen(BELEGE, ordner, ust_idnr_at=AT_UID), ordner=ordner,
                                   zip_name='p.zip', period_year=2026, period_index=3, profile=TEST_PROFILE)
    assert '\r\n\r\nAn: beratung@example.com\r\nCC: assistenz@example.com\r\n' in text
    assert 'musterkanzlei' not in text.lower() and 'musterkanzlei-zwei' not in text.lower()
    assert ' wir ' not in text and 'musterfrau' not in text
    assert 'UVA 07-09/2026' in text and 'Kz 022: 1.510,00 EUR, USt 302,00 EUR' in text
    assert 'meinen Anteil von 104,00 EUR' in text and 'vollen Betrag von 302,00 EUR' in text
    assert 'Kz 022 1.345,00 EUR, USt 269,00 EUR' in text
    assert 'DE111222333 statt meiner österreichischen UID' in text
    assert text.startswith('VOR DEM VERSAND ERGÄNZEN (Zeilen danach löschen):\r\n- Kz 017 (innergemeinschaftliche')
    fehlt = _at_monolith_email_text('Q3/2026', KENNZAHLEN, BELEGE, [],
                                    zahllast=None, prüfungen=prüfe_rechnungen(BELEGE, lies_belegordner(2026, 3, tmp_path / 'x'), ust_idnr_at=AT_UID),
                                    ordner=lies_belegordner(2026, 3, tmp_path / 'x'), profile=TEST_PROFILE)
    assert fehlt.startswith('VOR DEM VERSAND ERGÄNZEN')
    assert 'Austrittsbestätigung (Ausfuhrnachweis) fehlt' in fehlt


@pytest.mark.asyncio
async def test_bundle_q3_bettet_nachweise_ein_und_prueft(tmp_path, monkeypatch):
    db, *_ = await datenbank(tmp_path)
    await update_company_profile(db, TEST_PROFILE)
    try:
        _quartalsordner(tmp_path / 'drive')
        monkeypatch.setattr(at_nachweise, '_drive_root', lambda: tmp_path / 'drive')
        paket = await build_tax_package_bundle(db, package_type='at_uva', period_year=2026,
                                               period_kind='quartal', period_index=3, confirmed=True)
        with zipfile.ZipFile(io.BytesIO(paket.zip_bytes)) as z:
            root = z.namelist()[0].split('/')[0]
            namen = set(z.namelist())
            assert f'{root}/01_AT-Einnahmen/Ausfuhrnachweis_Musterkunde/20260917_Austrittsbestaetigung_Musterkunde_MRN-26AT000000TEST0001.pdf' in namen
            assert f'{root}/02_Steuerberater-Honorar/Honorarnote_TEST-1001.pdf' in namen
            assert not any(n.rsplit('/', 1)[-1].startswith(('MAIL_', 'ERSETZT_', '00_AT-')) for n in namen)
            mail = z.read(f'{root}/00_EMAIL_AN_STEUERBERATERIN.txt').decode('utf-8-sig')
            summary = openpyxl.load_workbook(io.BytesIO(z.read(f'{root}/AT_00_STEUER_ZUSAMMENFASSUNG_2026-Q3.xlsx'))).active
            zeilen = {r[0]: r for r in summary.iter_rows(values_only=True) if r[0]}
            liste = openpyxl.load_workbook(io.BytesIO(z.read(f'{root}/AT_01_RECHNUNGSLISTE_2026-Q3.xlsx'))).active
            belegarten = [r[1] for r in liste.iter_rows(values_only=True)]
        assert cent(zeilen['Variante (a) Zahllast'][3]) == 30200
        assert cent(zeilen['Variante (a) davon eigen'][3]) == 10400
        assert cent(zeilen['Variante (b) Kz.022'][2]) == 134500
        assert 'Berichtigung erforderlich (§ 27 Abs. 4)' in belegarten
        assert 'Berichtigungen: keine im Zeitraum' not in belegarten
        assert 'musterkanzlei' not in mail.lower()
        assert 'meinen Anteil von 104,00 EUR' in mail
        assert paket.receipt_coverage_status == 'vollstaendig'
    finally:
        await db.close()


def test_austritt_nur_eindeutig_und_berichtigung_je_beleg(tmp_path):
    ordner = _quartalsordner(tmp_path)
    ein = ordner / '01_AT-Einnahmen'
    for alt in (ein / 'Ausfuhrnachweis_Musterkunde').iterdir():
        alt.unlink()
    (ein / 'Ausfuhrnachweis_Beispiel').mkdir()
    (ein / 'Ausfuhrnachweis_Beispiel' / 'Austrittsbestaetigung_Max_Beispiel_9999.pdf').write_bytes(b'%PDF')
    (ein / '910000036_Berichtigung_ENTWURF' / 'ENTWURF_2_Rechnung_A_zu_910000036.pdf').unlink()
    p = {x.invoice_number: x for x in prüfe_rechnungen(BELEGE, lies_belegordner(2026, 3, tmp_path), ust_idnr_at=AT_UID)}
    assert p['910000028'].austritt is None   # nur der Vorname passt: kein Nachweis
    assert 'Austrittsbestätigung (Ausfuhrnachweis)' in p['910000028'].fehlt
    # Fixture hat nur die Stornorechnung: die neue Rechnung fehlt und wird nicht behauptet.
    assert p['910000036'].berichtigung_storno and p['910000036'].berichtigung_neu is None
    assert 'neue Rechnung zu 910000036' in p['910000036'].fehlt
    text = _at_monolith_email_text('Q3/2026', KENNZAHLEN, BELEGE, [], zahllast=_at_zahllast(KENNZAHLEN, BELEGE),
                                   prüfungen=list(p.values()), ordner=lies_belegordner(2026, 3, tmp_path), profile=TEST_PROFILE)
    assert 'Storno liegt als Entwurf im Ordner 910000036_Berichtigung_ENTWURF bei, ausgestellt ist sie noch nicht.' in text
    assert 'neue Rechnung liegen' not in text


@pytest.mark.asyncio
async def test_bundle_kollision_uebersprungen_und_eingebettete_rechnung(tmp_path, monkeypatch):
    db, *_ = await datenbank(tmp_path)
    await update_company_profile(db, TEST_PROFILE)
    try:
        ordner = _quartalsordner(tmp_path / 'drive')
        honorar = ordner / '02_Steuerberater-Honorar'
        (honorar / 'Honorarnote (1).pdf').write_bytes(b'eins')
        (honorar / 'Honorarnote [1].pdf').write_bytes(b'zwei')
        (honorar / 'notiz.docx').write_bytes(b'x')
        # Rechnung 910000025 liegt nicht im Drive-Ordner, aber über beleg_path in FYNESTRA.
        (ordner / '01_AT-Einnahmen' / '20260708_AR_910000025_Mustermann_624,00-EUR.pdf').unlink()
        pdf = tmp_path / 'RE_910000025.pdf'
        pdf.write_bytes(_pdf('Umsatzsteuer-ID: DE111222333'))
        await db.execute("UPDATE belegtransaktion SET beleg_path=?, beleg_classification='rechnungsausgang'"
                         " WHERE invoice_number='910000025'", (str(pdf),))
        await db.execute("UPDATE customer_order_snapshot SET status='completed'")   # realisiert
        await db.commit()
        monkeypatch.setattr(at_nachweise, '_drive_root', lambda: tmp_path / 'drive')
        paket = await build_tax_package_bundle(db, package_type='at_uva', period_year=2026,
                                               period_kind='quartal', period_index=3, confirmed=True)
        with zipfile.ZipFile(io.BytesIO(paket.zip_bytes)) as z:
            root = z.namelist()[0].split('/')[0]
            inhalte = {z.read(n) for n in z.namelist() if 'Honorarnote' in n and '_1_' in n}
            mail = z.read(f'{root}/00_EMAIL_AN_STEUERBERATERIN.txt').decode('utf-8-sig')
            manifest = z.read(f'{root}/Sonstige/2026-Q3_FYNESTRA_Belegablage_Manifest.csv').decode('utf-8-sig')
        assert inhalte == {b'eins', b'zwei'}
        assert '02_Steuerberater-Honorar/notiz.docx: nicht ins Paket übernommen' in mail
        assert paket.receipt_coverage_status == 'unvollstaendig'
        assert 'Rechnungs-PDF (Dateiname mit AR_910000025) fehlt' not in mail
        assert 'DE111222333 statt meiner österreichischen UID' in mail
        zeilen = [z for z in manifest.splitlines() if '910000025' in z]
        assert len(zeilen) == 1 and 'enthalten' in zeilen[0]
    finally:
        await db.close()


def test_zwei_verschiedene_ausgaenge_bleiben_offen(tmp_path):
    ein = _quartalsordner(tmp_path) / '01_AT-Einnahmen' / 'Ausfuhrnachweis_Musterkunde'
    (ein / 'Austrittsbestaetigung_Musterkunde_MRN-26AT000000TEST0002.pdf').write_bytes(b'%PDF')
    p = {x.invoice_number: x for x in prüfe_rechnungen(BELEGE, lies_belegordner(2026, 3, tmp_path), ust_idnr_at=AT_UID)}
    assert p['910000028'].austritt is None
    assert p['910000028'].fehlt[0].startswith('Austrittsbestätigung (Ausfuhrnachweis): mehrere Kandidaten')
    einer = {x.invoice_number: x for x in prüfe_rechnungen(
        BELEGE, lies_belegordner(2026, 3, tmp_path / 'leer'), ust_idnr_at=AT_UID)}
    assert einer['910000028'].fehlt[-1] == 'Austrittsbestätigung (Ausfuhrnachweis)'


def test_namensfallback_nicht_bei_mehreren_ausfuhrrechnungen_oder_fremder_nummer(tmp_path):
    ein = _quartalsordner(tmp_path) / '01_AT-Einnahmen' / 'Ausfuhrnachweis_Musterkunde'
    for alt in ein.iterdir():
        alt.unlink()
    (ein / 'Austrittsbestaetigung_Musterkunde_910000028_MRN-26AT000000TEST0001.pdf').write_bytes(b'%PDF')
    zweite = dict(BELEGE[1], id='d', invoice_number='910000030')
    p = {x.invoice_number: x for x in prüfe_rechnungen([*BELEGE, zweite], lies_belegordner(2026, 3, tmp_path), ust_idnr_at=AT_UID)}
    assert p['910000028'].austritt is not None
    assert p['910000030'].austritt is None


def test_unlesbarer_unterordner_wird_gemeldet(tmp_path):
    honorar = _quartalsordner(tmp_path) / '02_Steuerberater-Honorar'
    honorar.chmod(0)
    try:
        ordner = lies_belegordner(2026, 3, tmp_path)
    finally:
        honorar.chmod(0o755)
    assert ('02_Steuerberater-Honorar/', 'Ordner nicht lesbar (PermissionError)') in ordner.übersprungen


@pytest.mark.asyncio
async def test_offene_sendung_haelt_zahllast_offen_und_erzeugte_pfade_bleiben(tmp_path, monkeypatch):
    db, *_ = await datenbank(tmp_path)
    await update_company_profile(db, TEST_PROFILE)
    try:
        ordner = _quartalsordner(tmp_path / 'drive')
        (ordner / 'Sonstige').mkdir()
        (ordner / 'Sonstige' / '2026-Q3_FYNESTRA_Belegablage_Manifest.csv').write_text('alt')
        await db.execute("DELETE FROM woocommerce_warenbewegung WHERE belegtransaktion_id IN"
                         " (SELECT id FROM belegtransaktion WHERE invoice_number='910000036')")
        await db.commit()
        monkeypatch.setattr(at_nachweise, '_drive_root', lambda: tmp_path / 'drive')
        paket = await build_tax_package_bundle(db, package_type='at_uva', period_year=2026,
                                               period_kind='quartal', period_index=3, confirmed=True)
        with zipfile.ZipFile(io.BytesIO(paket.zip_bytes)) as z:
            root = z.namelist()[0].split('/')[0]
            namen = z.namelist()
            mail = z.read(f'{root}/00_EMAIL_AN_STEUERBERATERIN.txt').decode('utf-8-sig')
            manifest = z.read(f'{root}/Sonstige/2026-Q3_FYNESTRA_Belegablage_Manifest.csv').decode('utf-8-sig')
        assert len(namen) == len(set(namen))
        assert manifest != 'alt' and 'Sonstige/2026-Q3_FYNESTRA_Belegablage_Manifest_2.csv' in manifest
        assert 'Sendung offen, nicht in den Kennzahlen, Zahllast deshalb offen: 910000036' in mail
        assert 'Die Zahllast beträgt' not in mail and 'Soll ich nur meinen Anteil' not in mail
        # Die Berichtigungspflicht bleibt trotz offener Zahllast sichtbar.
        assert 'Die Rechnung 910000028' not in mail
    finally:
        await db.close()


def test_fremde_rechnungsnummer_ausserhalb_des_quartals_sperrt_namensfallback(tmp_path):
    ein = _quartalsordner(tmp_path) / '01_AT-Einnahmen' / 'Ausfuhrnachweis_Musterkunde'
    for alt in ein.iterdir():
        alt.unlink()
    (ein / 'Austrittsbestaetigung_Musterkunde_AR_910000027_MRN-26AT000000TEST0001.pdf').write_bytes(b'%PDF')
    p = {x.invoice_number: x for x in prüfe_rechnungen(BELEGE, lies_belegordner(2026, 3, tmp_path), ust_idnr_at=AT_UID)}
    assert p['910000028'].austritt is None


def test_berichtigung_bleibt_bei_offener_zahllast_sichtbar(tmp_path):
    text = _at_monolith_email_text('Q3/2026', KENNZAHLEN, BELEGE, [], zahllast=None,
                                   prüfungen=[], prueffaelle=[dict(invoice_number='1', pruefhinweis='x')], profile=TEST_PROFILE)
    assert 'Die Rechnung 910000036 (Erika Musterfrau) ist ohne USt ausgestellt' in text
    assert 'Sendung offen, nicht in den Kennzahlen, Zahllast deshalb offen: 1 (x)' in text


def test_rechtsform_ist_kein_namensschluessel_und_kurztext_nennt_luecken(tmp_path):
    from app.repositories.tax_package_bundle_repo import _at_nachweis_text
    from app.services.at_nachweise import _kunden_nachname
    assert _kunden_nachname('Alpha GmbH') == 'alpha'
    assert _kunden_nachname('Musterkunde Solution (Max Musterkunde)') == 'musterkunde'
    ein = _quartalsordner(tmp_path) / '01_AT-Einnahmen'
    (ein / '910000036_Berichtigung_ENTWURF' / 'ENTWURF_2_Rechnung_A_zu_910000036.pdf').unlink()
    p = {x.invoice_number: x for x in prüfe_rechnungen(BELEGE, lies_belegordner(2026, 3, tmp_path), ust_idnr_at=AT_UID)}
    text = _at_nachweis_text(p['910000036'])
    assert 'Berichtigung: Storno im Ordner' in text and 'fehlt: neue Rechnung zu 910000036' in text


def test_altweg_mail_nennt_offene_kennzahlen():
    alt = [dict(kennzahl='022', label='x', count=1, bemessung=100.0, steuer=20.0),
           dict(kennzahl='011', label='y', count=0, bemessung=0.0, steuer=0.0)]
    text = _at_monolith_email_text('Q2/2026', alt, [], [], zahllast=None, prüfungen=[], profile=TEST_PROFILE)
    assert '- Kz 011: offen' in text and '- Kz 060: offen' in text
    assert '- Zahllast offen: Kz 060 oder Soll-USt' in text


def test_originalrechnung_ist_keine_neue_und_bestaetigungen_ohne_mrn_mehrdeutig(tmp_path):
    ein = _quartalsordner(tmp_path) / '01_AT-Einnahmen'
    ber = ein / '910000036_Berichtigung_ENTWURF'
    for alt in ber.iterdir():
        alt.unlink()
    (ber / 'Originalrechnung_910000036.pdf').write_bytes(b'%PDF')
    (ber / 'Stornorechnung_910000036.pdf').write_bytes(b'%PDF')
    musterkunde = ein / 'Ausfuhrnachweis_Musterkunde'
    for alt in musterkunde.iterdir():
        alt.unlink()
    (musterkunde / '20260917_Austrittsbestaetigung_Musterkunde.pdf').write_bytes(b'%PDF')
    (musterkunde / '20260920_Austrittsbestaetigung_Musterkunde.pdf').write_bytes(b'%PDF')
    p = {x.invoice_number: x for x in prüfe_rechnungen(BELEGE, lies_belegordner(2026, 3, tmp_path), ust_idnr_at=AT_UID)}
    assert p['910000036'].berichtigung_neu is None
    assert p['910000028'].austritt is None


def test_neutralbeispiel_ist_keine_neue_rechnung_und_berichtigungszeile_spaltentreu(tmp_path):
    from app.repositories.tax_package_bundle_repo import _at_monolith_invoice_list_xlsx_bytes
    ber = _quartalsordner(tmp_path) / '01_AT-Einnahmen' / '910000036_Berichtigung_ENTWURF'
    (ber / 'ENTWURF_2_Rechnung_A_zu_910000036.pdf').unlink()
    (ber / 'Rechnung_Neutralbeispiel_910000036.pdf').write_bytes(b'%PDF')
    p = {x.invoice_number: x for x in prüfe_rechnungen(BELEGE, lies_belegordner(2026, 3, tmp_path), ust_idnr_at=AT_UID)}
    assert p['910000036'].berichtigung_neu is None
    belege = [dict(b, date='2026-09-16', date_sent='2026-09-29', sendung_id=1, item_ids='[]') for b in BELEGE]
    ws = openpyxl.load_workbook(io.BytesIO(_at_monolith_invoice_list_xlsx_bytes(
        '2026-Q3', belege, [], [], list(p.values())))).active
    zeilen = list(ws.iter_rows(values_only=True))
    kopf = next(z for z in zeilen if z[0] == 'Datum')
    ber_zeile = next(z for z in zeilen if z[1] == 'Berichtigung erforderlich (§ 27 Abs. 4)')
    spalte = dict(zip(kopf, ber_zeile))
    assert spalte['USt_EUR'] == 0 and spalte['USt_Soll_EUR'] == 198.00
    assert 'fehlt: neue Rechnung' in spalte['Nachweise']


def test_symlink_oberhalb_des_quartalsordners_wird_nicht_gelesen(tmp_path):
    fremd = tmp_path / 'fremd'
    _quartalsordner(fremd)
    (tmp_path / 'root').mkdir()
    os.symlink(fremd / '2026', tmp_path / 'root' / '2026')
    ordner = lies_belegordner(2026, 3, tmp_path / 'root')
    assert ordner.status == 'nicht_pruefbar' and ordner.dateien == []


def test_nicht_pruefbare_uid_steht_vor_dem_versand():
    from app.services.at_nachweise import Rechnungsprüfung
    p = Rechnungsprüfung('910000025', 'Max Mustermann', ('022',), rechnung_pdf='x.pdf',
                         hinweise=['UID auf der Rechnung nicht prüfbar (PDF ohne lesbaren Text)'])
    text = _at_monolith_email_text('Q3/2026', KENNZAHLEN, BELEGE[:1], [], zahllast=None, prüfungen=[p], profile=TEST_PROFILE)
    assert '- 910000025 Max Mustermann: UID auf der Rechnung nicht prüfbar' in text


def test_variante_b_rechnet_nur_den_unbesteuerten_teil_um():
    gemischt = dict(BELEGE[2], netto=900.03, ust_amount=160.00, steuer_soll=180.01,
                    fehlende_ust_netto_cent=10003)
    kz = [dict(k) for k in KENNZAHLEN]
    z = _at_zahllast(kz, [gemischt])
    # 100,03 brutto -> 83,36 netto + 16,67 USt; die fakturierten 160,00 bleiben.
    assert cent(z['b']['kunde']) == 1667
    assert cent(z['a']['kunde']) == 2001


def test_mehrere_berichtigungsordner_bleiben_offen(tmp_path):
    ein = _quartalsordner(tmp_path) / '01_AT-Einnahmen'
    (ein / '910000036_Berichtigung').mkdir()
    (ein / '910000036_Berichtigung' / 'Stornorechnung.pdf').write_bytes(b'%PDF')
    p = {x.invoice_number: x for x in prüfe_rechnungen(BELEGE, lies_belegordner(2026, 3, tmp_path), ust_idnr_at=AT_UID)}
    assert p['910000036'].berichtigung_ordner is None
    assert p['910000036'].fehlt[-1].startswith('Berichtigungsordner 910000036_Berichtigung: mehrere Kandidaten')


def test_offene_sendung_ohne_betrag_haelt_zahllast_nicht_offen():
    text = _at_monolith_email_text('Q3/2026', KENNZAHLEN, BELEGE, [], zahllast=_at_zahllast(KENNZAHLEN, BELEGE),
                                   prüfungen=[], prueffaelle=[dict(invoice_number='910000026', ohne_betrag=True,
                                                                   pruefhinweis='Versandherkunft fehlt')], profile=TEST_PROFILE)
    assert '- Sendung offen, ohne Betrag (keine Wirkung auf die Zahllast): 910000026' in text
    assert 'meinen Anteil von 104,00 EUR' in text


def test_ordnername_ist_keine_dokumentart_und_gleichnamige_fassungen_offen(tmp_path):
    ein = _quartalsordner(tmp_path) / '01_AT-Einnahmen'
    for alt in (ein / 'Ausfuhrnachweis_Musterkunde').iterdir():
        alt.unlink()
    (ein / 'Austrittsbestaetigung_Musterkunde').mkdir()
    (ein / 'Austrittsbestaetigung_Musterkunde' / 'AR_910000028_Musterkunde.pdf').write_bytes(b'%PDF')
    (ein / 'Archiv' / '910000036_Berichtigung_ENTWURF').mkdir(parents=True)
    (ein / 'Archiv' / '910000036_Berichtigung_ENTWURF' / 'ENTWURF_1_Stornorechnung.pdf').write_bytes(b'%PDF')
    p = {x.invoice_number: x for x in prüfe_rechnungen(BELEGE, lies_belegordner(2026, 3, tmp_path), ust_idnr_at=AT_UID)}
    assert p['910000028'].austritt is None
    assert p['910000036'].berichtigung_ordner is None


def test_hex_uid_wird_gelesen_und_ohne_uid_nur_hinweis(tmp_path):
    hexuid = AT_UID.encode('utf-16-be').hex().encode()
    pdf = b'%PDF\nstream\n' + zlib.compress(b'BT (Rechnung) Tj <' + hexuid + b'> Tj ET') + b'\nendstream\n'
    assert AT_UID in pdf_text(pdf)
    ein = _quartalsordner(tmp_path) / '01_AT-Einnahmen'
    (ein / '20260708_AR_910000025_Mustermann_624,00-EUR.pdf').write_bytes(_pdf('Rechnung ohne Kennung'))
    p = {x.invoice_number: x for x in prüfe_rechnungen(BELEGE, lies_belegordner(2026, 3, tmp_path), ust_idnr_at=AT_UID)}
    assert p['910000025'].uid_frage is None
    assert p['910000025'].hinweise == ['UID auf der Rechnung nicht prüfbar (keine UID im lesbaren Text)']


def test_nfd_dateiname_und_teilweise_ohne_ust():
    import unicodedata
    from app.services.at_nachweise import _ascii
    assert _ascii(unicodedata.normalize('NFD', 'Müsterfrau')) == _ascii('Müsterfrau') == 'muesterfrau'
    gemischt = dict(BELEGE[2], ust_amount=160.00, steuer_soll=180.01, fehlende_ust_netto_cent=10003)
    text = _at_monolith_email_text('Q3/2026', KENNZAHLEN, [gemischt], [], zahllast=None, prüfungen=[], profile=TEST_PROFILE)
    assert 'ist teilweise ohne USt ausgestellt' in text


def test_entwurf_ist_kein_original_und_unzugaenglicher_elternordner(tmp_path):
    ordner = _quartalsordner(tmp_path)
    (ordner / '00_Entwuerfe').mkdir()
    (ordner / '00_Entwuerfe' / 'ENTWURF_AR_910000025.pdf').write_bytes(_pdf(f'UID: {AT_UID}'))
    p = {x.invoice_number: x for x in prüfe_rechnungen(BELEGE, lies_belegordner(2026, 3, tmp_path), ust_idnr_at=AT_UID)}
    assert p['910000025'].rechnung_pdf.startswith('01_AT-Einnahmen/') and p['910000025'].uid_frage
    jahr = tmp_path / '2026'
    jahr.chmod(0)
    try:
        assert lies_belegordner(2026, 3, tmp_path).status == 'nicht_pruefbar'
    finally:
        jahr.chmod(0o755)


def test_berechnung_ist_keine_rechnung(tmp_path):
    ber = _quartalsordner(tmp_path) / '01_AT-Einnahmen' / '910000036_Berichtigung_ENTWURF'
    (ber / 'ENTWURF_2_Rechnung_A_zu_910000036.pdf').unlink()
    (ber / 'Neue_Berechnung.xlsx').write_bytes(b'x')
    p = {x.invoice_number: x for x in prüfe_rechnungen(BELEGE, lies_belegordner(2026, 3, tmp_path), ust_idnr_at=AT_UID)}
    assert p['910000036'].berichtigung_neu is None


def test_genau_ein_dokument_je_pflichtnachweis(tmp_path):
    ber = _quartalsordner(tmp_path) / '01_AT-Einnahmen' / '910000036_Berichtigung_ENTWURF'
    (ber / 'ENTWURF_2_Rechnung_A_zu_910000036.pdf').rename(ber / 'ENTWURF_2_Rechnung_A_v1_zu_910000036.pdf')
    (ber / 'ENTWURF_4_Rechnung_A_v2_zu_910000036.pdf').write_bytes(b'%PDF')
    (ber / 'Storno_Berechnung.xlsx').write_bytes(b'x')
    p = {x.invoice_number: x for x in prüfe_rechnungen(BELEGE, lies_belegordner(2026, 3, tmp_path), ust_idnr_at=AT_UID)}
    assert p['910000036'].berichtigung_neu is None
    assert p['910000036'].berichtigung_storno.endswith('ENTWURF_1_Stornorechnung_zu_910000036.pdf')
    assert any(f.startswith('neue Rechnung zu 910000036: mehrere Kandidaten') for f in p['910000036'].fehlt)
    # Manifest und Mail ziehen aus derselben Liste
    assert [a for a, pfad, l in p['910000036'].pflicht if pfad is None] == ['neue Rechnung']


def test_rechnung_a_und_b_sind_zwei_neue_rechnungen(tmp_path):
    ber = _quartalsordner(tmp_path) / '01_AT-Einnahmen' / '910000036_Berichtigung_ENTWURF'
    (ber / 'ENTWURF_3_Rechnung_B_Deutschland_igL_zu_910000036.pdf').write_bytes(b'%PDF')
    p = {x.invoice_number: x for x in prüfe_rechnungen(BELEGE, lies_belegordner(2026, 3, tmp_path), ust_idnr_at=AT_UID)}
    assert p['910000036'].fehlt == []
    assert len([a for a, pfad, _ in p['910000036'].pflicht if a == 'neue Rechnung' and pfad]) == 2


def test_kopie_ist_keine_zweite_rechnung_und_teilsendungen_je_rechnung_summiert(tmp_path):
    ber = _quartalsordner(tmp_path) / '01_AT-Einnahmen' / '910000036_Berichtigung_ENTWURF'
    (ber / 'ENTWURF_2_Rechnung_A_Kopie_zu_910000036.pdf').write_bytes(b'%PDF')
    p = {x.invoice_number: x for x in prüfe_rechnungen(BELEGE, lies_belegordner(2026, 3, tmp_path), ust_idnr_at=AT_UID)}
    assert p['910000036'].berichtigung_neu is None
    teil1 = dict(BELEGE[2], netto=100.0, steuer_soll=20.0)
    teil2 = dict(BELEGE[2], netto=200.0, steuer_soll=40.0)
    text = _at_monolith_email_text('Q3/2026', KENNZAHLEN, [teil1, teil2], [], zahllast=None, prüfungen=[], profile=TEST_PROFILE)
    assert text.count('Die Rechnung 910000036') == 1 and 'USt von 60,00 EUR' in text


def test_ohne_kunden_uid_bleibt_aufteilung_bedingt_und_entwuerfe_plural():
    ohne = [dict(b, customer_uid=None) for b in BELEGE]
    z = _at_zahllast(KENNZAHLEN, ohne)
    assert z['kunde_bestaetigt'] is False and _at_zahllast(KENNZAHLEN, BELEGE)['kunde_bestaetigt'] is True
    text = _at_monolith_email_text('Q3/2026', KENNZAHLEN, ohne, [], zahllast=z, prüfungen=[], profile=TEST_PROFILE)
    assert '- § 27 Abs. 4: beim Kunden ist keine AT-UID hinterlegt' in text
    assert 'Die UID des Kunden liegt mir nicht bestätigt vor' in text


def test_uid_pruefung_ohne_eigene_uid_bleibt_offen(tmp_path):
    _quartalsordner(tmp_path)
    pruefungen = at_nachweise.prüfe_rechnungen(BELEGE, lies_belegordner(2026, 3, tmp_path))
    rechnung = next(p for p in pruefungen if p.invoice_number == '910000025')
    assert rechnung.uid_frage is None
    assert 'UID auf der Rechnung nicht prüfbar (eigene AT-UID nicht hinterlegt)' in rechnung.hinweise
