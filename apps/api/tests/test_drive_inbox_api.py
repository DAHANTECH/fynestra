"""Tests fuer den Drive-API-Belege-Inbox-Scan (Candidates-Aufbau).

Kein echtes Drive/Netz: gemockt werden list_files_in_folder + download_file_bytes.
Geprueft: Candidates korrekt gebaut, zu grosse Dateien + Download-Fehler werden ohne
Abbruch als 'rejected' gefuehrt (kein blinder Download zu grosser Dateien).
"""
import pytest

from app.api.routes import documents as docs
from app.services import google_drive_read as gdr


async def test_candidates_aus_drive_dateien(monkeypatch):
    files = [
        gdr.DriveFile('id1', 'rechnung.pdf', 'application/pdf', None, 1000),
        gdr.DriveFile('id2', 'beleg.jpg', 'image/jpeg', None, 2000),
    ]

    async def fake_list(creds, *, folder_ref, recursive=False):
        return files

    async def fake_dl(creds, *, file_id):
        return b'data-' + file_id.encode()

    monkeypatch.setattr(docs.google_drive_read, 'list_files_in_folder', fake_list)
    monkeypatch.setattr(docs.google_drive_read, 'download_file_bytes', fake_dl)

    cands, rej, total = await docs._drive_inbox_candidates_via_api(
        {'refresh_token': 'r'}, folder_ref='https://drive.google.com/drive/folders/F')

    assert total == 2
    assert len(cands) == 2 and rej == []
    assert cands[0].original_filename == 'rechnung.pdf'
    assert cands[0].source_external_id == 'id1'       # Drive-file-id fuer Dedup
    assert cands[0].content_type_hint == 'application/pdf'
    assert cands[0].data == b'data-id1'
    assert cands[0].original_path == 'Google Drive Inbox/rechnung.pdf'


async def test_zu_grosse_datei_wird_nicht_geladen(monkeypatch):
    big = docs.MAX_RECEIPT_UPLOAD_BYTES + 1
    files = [gdr.DriveFile('id1', 'huge.pdf', 'application/pdf', None, big)]
    dl_calls: list[str] = []

    async def fake_list(creds, *, folder_ref, recursive=False):
        return files

    async def fake_dl(creds, *, file_id):
        dl_calls.append(file_id)
        return b'x'

    monkeypatch.setattr(docs.google_drive_read, 'list_files_in_folder', fake_list)
    monkeypatch.setattr(docs.google_drive_read, 'download_file_bytes', fake_dl)

    cands, rej, total = await docs._drive_inbox_candidates_via_api({'refresh_token': 'r'}, folder_ref='F')

    assert total == 1 and cands == [] and len(rej) == 1
    assert dl_calls == []  # zu gross -> gar nicht erst heruntergeladen


async def test_download_fehler_wird_als_rejected_gefuehrt(monkeypatch):
    files = [
        gdr.DriveFile('id1', 'kaputt.pdf', 'application/pdf', None, 100),
        gdr.DriveFile('id2', 'ok.pdf', 'application/pdf', None, 100),
    ]

    async def fake_list(creds, *, folder_ref, recursive=False):
        return files

    async def maybe_boom(creds, *, file_id):
        if file_id == 'id1':
            raise gdr.GoogleDriveReadError('HTTP 404')
        return b'ok'

    monkeypatch.setattr(docs.google_drive_read, 'list_files_in_folder', fake_list)
    monkeypatch.setattr(docs.google_drive_read, 'download_file_bytes', maybe_boom)

    cands, rej, total = await docs._drive_inbox_candidates_via_api({'refresh_token': 'r'}, folder_ref='F')

    assert total == 2
    assert len(cands) == 1 and cands[0].source_external_id == 'id2'  # der heile Beleg
    assert len(rej) == 1 and rej[0].original_filename == 'kaputt.pdf'


async def test_list_files_recursive_descends_in_subfolders(monkeypatch):
    """recursive=True steigt in Unterordner ab (Parität zum frueheren lokalen rglob-Scan)."""
    async def fake_token(creds):
        return 'tok'

    async def fake_entries(client, token, folder_id, *, include_folders):
        assert include_folders is True  # bei recursive muessen Ordner mitgelistet werden
        if folder_id == 'ROOT':
            return [
                {'id': 'f1', 'name': 'a.pdf', 'mimeType': 'application/pdf', 'size': '10'},
                {'id': 'SUB', 'name': '2026-06', 'mimeType': gdr.FOLDER_MIME},
            ]
        if folder_id == 'SUB':
            return [{'id': 'f2', 'name': 'b.pdf', 'mimeType': 'application/pdf', 'size': '20'}]
        return []

    monkeypatch.setattr(gdr, '_resolve_read_access_token', fake_token)
    monkeypatch.setattr(gdr, '_list_folder_entries', fake_entries)

    files = await gdr.list_files_in_folder(
        {'refresh_token': 'r'}, folder_ref='https://drive.google.com/drive/folders/ROOT', recursive=True)
    assert {f.name for f in files} == {'a.pdf', 'b.pdf'}  # auch der Unterordner-Beleg
    by_name = {f.name: f for f in files}
    assert by_name['a.pdf'].relative_path == 'a.pdf'         # Wurzel
    assert by_name['b.pdf'].relative_path == '2026-06/b.pdf'  # Unterordner-Pfad erhalten


async def test_list_files_flat_skips_subfolders(monkeypatch):
    async def fake_token(creds):
        return 'tok'

    async def fake_entries(client, token, folder_id, *, include_folders):
        assert include_folders is False  # flach: Ordner gar nicht erst anfragen
        return [{'id': 'f1', 'name': 'a.pdf', 'mimeType': 'application/pdf', 'size': '10'}]

    monkeypatch.setattr(gdr, '_resolve_read_access_token', fake_token)
    monkeypatch.setattr(gdr, '_list_folder_entries', fake_entries)

    files = await gdr.list_files_in_folder(
        {'refresh_token': 'r'}, folder_ref='https://drive.google.com/drive/folders/ROOT', recursive=False)
    assert {f.name for f in files} == {'a.pdf'}


async def test_csv_listing_filtert_weiter_korrekt(monkeypatch):
    """Der DRY-Refactor (list_csv ueber list_files) filtert weiter nur CSVs."""
    files = [
        gdr.DriveFile('idc', 'kontoauszug.csv', 'text/csv', None, 50),
        gdr.DriveFile('idp', 'beleg.pdf', 'application/pdf', None, 50),
    ]

    async def fake_list(creds, *, folder_ref, recursive=False):
        return files

    monkeypatch.setattr(gdr, 'list_files_in_folder', fake_list)
    csvs = await gdr.list_csv_files_in_folder({'refresh_token': 'r'}, folder_ref='F')
    assert [c.name for c in csvs] == ['kontoauszug.csv']
