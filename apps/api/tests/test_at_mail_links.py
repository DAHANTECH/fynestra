"""AT-Mail mit Online-Links (Auftrag 05.11.2026, docs/ai/AUFTRAG-AT-Mail-Links.md): Paketordner und
beide Tabellen als Link, nur wenn der Drive-Export die IDs liefert und dieselben Tabellen hat;
sonst ein ehrlicher Hinweis vor dem Versand, nie ein erfundener Link."""
import io
import zipfile

import openpyxl
import pytest

from app.repositories.tax_package_bundle_repo import _at_monolith_email_text, build_tax_package_bundle
from app.services import at_nachweise
from app.services.at_nachweise import OnlineLinks, lies_online_links

from tests.test_at_uva_paritaet import BELEGE, KENNZAHLEN, _quartalsordner
from tests.test_at_uva_q3_2026_golden import datenbank  # noqa: F401  (Fixture-Helfer)

EXPORT = '2026-Q3_Steuerpaket_AT_FYNESTRA'
LINKS = OnlineLinks(ordner='https://drive.google.com/drive/folders/ORDNER1234',
                    zusammenfassung='https://docs.google.com/spreadsheets/d/ZUSAMMEN12/edit',
                    rechnungsliste='https://docs.google.com/spreadsheets/d/RECHNUNG12/edit')


def _xlsx(wert) -> bytes:
    wb = openpyxl.Workbook()
    wb.active.append(['Kz 022', wert])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _export(root, tabellen):
    ordner = root / '2026' / 'Steuerpaket' / 'AT' / 'Fynestra final' / EXPORT
    ordner.mkdir(parents=True)
    for name, data in tabellen:
        (ordner / name).write_bytes(data)
    return ordner


def _ids(monkeypatch, fehlt=()):
    def _id(pfad, *, symlink_folgen=True):
        assert symlink_folgen is False
        return None if pfad.name in fehlt else f'ID_{pfad.name[:6]}_123'
    monkeypatch.setattr(at_nachweise, 'drive_datei_id', _id)


def test_mail_mit_links_und_freigabesatz():
    text = _at_monolith_email_text('Q3/2026', KENNZAHLEN, BELEGE, [], zahllast=None, prüfungen=[],
                                   period_year=2026, period_index=3, online=LINKS)
    block = ('Das Paket finden Sie auch online:\r\n'
             '- Paketordner: https://drive.google.com/drive/folders/ORDNER1234\r\n'
             '- Zusammenfassung: https://docs.google.com/spreadsheets/d/ZUSAMMEN12/edit\r\n'
             '- Rechnungsliste: https://docs.google.com/spreadsheets/d/RECHNUNG12/edit\r\n'
             'Die Links öffnen sich nur nach einer Freigabe. Haben Sie ein Google-Konto')
    assert block in text
    assert text.index('- Kz 060:') < text.index('Das Paket finden Sie auch online') < text.index('Mit besten Grüßen')
    assert 'Andernfalls finden Sie alle Dateien im ZIP-Anhang.' in text
    assert 'Online-Links' not in text


def test_mail_ohne_id_nur_hinweis_vor_dem_versand():
    text = _at_monolith_email_text('Q3/2026', KENNZAHLEN, BELEGE, [], zahllast=None, prüfungen=[],
                                   online=OnlineLinks(grund='Ordner X hat noch keine Google-ID'))
    kopf = text.split('An: ')[0]
    assert '- Online-Links (Paketordner, Zusammenfassung, Rechnungsliste) fehlen: Ordner X hat noch keine Google-ID' in kopf
    assert 'drive.google.com' not in text and 'docs.google.com' not in text
    assert 'Google-Konto' not in text
    # Ein Teil der Links reicht nicht: alle drei oder keiner.
    halb = OnlineLinks(ordner=LINKS.ordner, zusammenfassung=LINKS.zusammenfassung, grund='Rechnungsliste fehlt')
    text = _at_monolith_email_text('Q3/2026', KENNZAHLEN, BELEGE, [], zahllast=None, prüfungen=[], online=halb)
    assert 'drive.google.com' not in text and 'fehlen: Rechnungsliste fehlt' in text


def test_links_nur_bei_gleichen_tabellen_mit_id(tmp_path, monkeypatch):
    tabellen = [('AT_00_Z.xlsx', _xlsx(1)), ('AT_01_R.xlsx', _xlsx(2))]
    assert 'liegt nicht in Drive' in lies_online_links(2026, EXPORT, tabellen, tmp_path).grund
    ordner = _export(tmp_path, tabellen)
    _ids(monkeypatch)
    links = lies_online_links(2026, EXPORT, tabellen, tmp_path)
    assert links.vollständig
    assert links.ordner == f'https://drive.google.com/drive/folders/ID_{EXPORT[:6]}_123'
    assert links.zusammenfassung == 'https://docs.google.com/spreadsheets/d/ID_AT_00__123/edit'
    assert links.rechnungsliste == 'https://docs.google.com/spreadsheets/d/ID_AT_01__123/edit'
    # Gleiche Werte, andere Bytes (neu gespeichert): gilt als gleich.
    (ordner / 'AT_00_Z.xlsx').write_bytes(_xlsx(1))
    assert lies_online_links(2026, EXPORT, tabellen, tmp_path).vollständig
    # Ältere Fassung in Drive: kein Link.
    (ordner / 'AT_01_R.xlsx').write_bytes(_xlsx(3))
    links = lies_online_links(2026, EXPORT, tabellen, tmp_path)
    assert not links.vollständig and 'AT_01_R.xlsx in Drive ist eine ältere Fassung' in links.grund
    (ordner / 'AT_01_R.xlsx').write_bytes(b'kaputt')
    assert 'nicht lesbar' in lies_online_links(2026, EXPORT, tabellen, tmp_path).grund
    (ordner / 'AT_01_R.xlsx').unlink()
    assert 'AT_01_R.xlsx fehlt im Drive-Export' in lies_online_links(2026, EXPORT, tabellen, tmp_path).grund
    (ordner / 'AT_01_R.xlsx').write_bytes(_xlsx(2))
    # Noch nicht synchronisiert: Ordner oder Tabelle ohne Google-ID.
    _ids(monkeypatch, fehlt={EXPORT})
    assert 'noch keine Google-ID' in lies_online_links(2026, EXPORT, tabellen, tmp_path).grund
    _ids(monkeypatch, fehlt={'AT_00_Z.xlsx'})
    assert 'AT_00_Z.xlsx hat noch keine Google-ID' in lies_online_links(2026, EXPORT, tabellen, tmp_path).grund


def test_ohne_drive_root_kein_link(monkeypatch):
    monkeypatch.setattr(at_nachweise, '_drive_root', lambda: None)
    links = lies_online_links(2026, EXPORT, [])
    assert not links.vollständig and 'Live-Betrieb' in links.grund


def test_symlink_im_exportpfad_wird_nicht_gelesen(tmp_path, monkeypatch):
    echt = tmp_path / 'echt'
    _export(echt, [('AT_00_Z.xlsx', _xlsx(1)), ('AT_01_R.xlsx', _xlsx(2))])
    final = tmp_path / 'drive' / '2026' / 'Steuerpaket' / 'AT'
    final.mkdir(parents=True)
    (final / 'Fynestra final').symlink_to(echt / '2026' / 'Steuerpaket' / 'AT' / 'Fynestra final')
    _ids(monkeypatch)
    links = lies_online_links(2026, EXPORT, [('AT_00_Z.xlsx', _xlsx(1)), ('AT_01_R.xlsx', _xlsx(2))], tmp_path / 'drive')
    assert not links.vollständig and 'Symlink' in links.grund


def _mail_und_tabellen(paket):
    with zipfile.ZipFile(io.BytesIO(paket.zip_bytes)) as z:
        root = z.namelist()[0].split('/')[0]
        mail = z.read(f'{root}/00_EMAIL_AN_STEUERBERATERIN.txt').decode('utf-8-sig')
        tabellen = [(n.rsplit('/', 1)[-1], z.read(n)) for n in z.namelist()
                    if n.rsplit('/', 1)[-1].startswith(('AT_00_', 'AT_01_')) and n.endswith('.xlsx')]
    return mail, tabellen


@pytest.mark.asyncio
async def test_bundle_mail_verlinkt_den_drive_export(tmp_path, monkeypatch):
    db, *_ = await datenbank(tmp_path)
    try:
        drive = tmp_path / 'drive'
        _quartalsordner(drive)
        monkeypatch.setattr(at_nachweise, '_drive_root', lambda: drive)
        bau = dict(package_type='at_uva', period_year=2026, period_kind='quartal', period_index=3, confirmed=True)
        mail, tabellen = _mail_und_tabellen(await build_tax_package_bundle(db, **bau))
        assert len(tabellen) == 2
        assert 'Online-Links (Paketordner, Zusammenfassung, Rechnungsliste) fehlen: Paket liegt nicht in Drive' in mail
        assert 'docs.google.com' not in mail
        # Wie nach dem Drive-Export: dieselben Tabellen liegen unter 'Fynestra final', synchronisiert.
        _export(drive, tabellen)
        _ids(monkeypatch)
        mail, _ = _mail_und_tabellen(await build_tax_package_bundle(db, **bau, folder_suffix='FYNESTRA_20261106'))
        assert f'- Paketordner: https://drive.google.com/drive/folders/ID_{EXPORT[:6]}_123' in mail
        assert '- Zusammenfassung: https://docs.google.com/spreadsheets/d/ID_AT_00__123/edit' in mail
        assert '- Rechnungsliste: https://docs.google.com/spreadsheets/d/ID_AT_01__123/edit' in mail
        assert 'Online-Links' not in mail
        # Der Export selbst baut ohne Links (sein Entwurf entsteht vor dem Schreiben).
        mail, _ = _mail_und_tabellen(await build_tax_package_bundle(db, **bau, online_links=False))
        assert 'docs.google.com' not in mail and 'Entwurf aus dem Drive-Export' in mail
    finally:
        await db.close()


def test_austausch_zwischen_pruefung_und_id_gibt_keinen_link(tmp_path, monkeypatch):
    tabellen = [('AT_00_Z.xlsx', _xlsx(1)), ('AT_01_R.xlsx', _xlsx(2))]
    ordner = _export(tmp_path, tabellen)
    (tmp_path / 'fremd.xlsx').write_bytes(_xlsx(99))

    def _id_mit_austausch(pfad, *, symlink_folgen=True):
        if pfad.name == 'AT_01_R.xlsx':   # nach dem Wertevergleich gegen einen Symlink getauscht
            pfad.unlink()
            pfad.symlink_to(tmp_path / 'fremd.xlsx')
        return 'ID_X_123456789'
    monkeypatch.setattr(at_nachweise, 'drive_datei_id', _id_mit_austausch)
    links = lies_online_links(2026, EXPORT, tabellen, tmp_path)
    assert not links.vollständig and 'während der Prüfung geändert' in links.grund
    assert (ordner / 'AT_01_R.xlsx').is_symlink()


def test_drive_datei_id_folgt_keinem_symlink(tmp_path, monkeypatch):
    from app.services import tax_package_drive_sync_export as export
    aufrufe = []

    class _Ergebnis:
        returncode, stdout = 0, 'ABCDEFGHIJKL'
    monkeypatch.setattr(export.subprocess, 'run', lambda args, **kw: aufrufe.append(args) or _Ergebnis())
    assert export.drive_datei_id(tmp_path, symlink_folgen=False) == 'ABCDEFGHIJKL'
    assert export.drive_datei_id(tmp_path) == 'ABCDEFGHIJKL'
    assert aufrufe[0][:2] == ['xattr', '-s'] and '-s' not in aufrufe[1]
