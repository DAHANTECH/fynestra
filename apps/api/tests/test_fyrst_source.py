"""Tests fuer die FYRST-Quelle (Slice C2): Drive-/lokaler Ordner als Import-Quelle.

Kein echtes Drive/Netz: gemockt werden get_credentials und die Drive-Lese-Funktionen.
Geprueft: Umschalter Drive vs. lokal aus der Config, Listing-Filter (nur echte CSVs,
keine Symlinks/Unterordner), Traversal-/Symlink-Abwehr beim lokalen Lesen, und die
Endpoint-Verdrahtung (Quelle -> Draft, Herkunft am Entwurf vermerkt).
"""
import os

import pytest

from app.services import fyrst_source as fs
from app.services import google_drive_read as gdr


class _DummyDB:
    pass


def _patch_cfg(monkeypatch, *, fyrst=None, drive=None):
    async def fake(_db, service):
        if service == 'fyrst_csv':
            return fyrst
        if service == 'google_drive':
            return drive
        return None
    monkeypatch.setattr(fs, 'get_credentials', fake)


async def test_drive_listing_aus_config(monkeypatch):
    _patch_cfg(monkeypatch, fyrst={'drive_folder_url': 'https://drive.google.com/drive/folders/F'},
               drive={'refresh_token': 'r'})

    async def fake_list(creds, *, folder_ref):
        return [gdr.DriveCsvFile('id1', 'fyrst_2026-06.csv', '2026-06-26T10:00:00Z', 123)]
    monkeypatch.setattr(fs.google_drive_read, 'list_csv_files_in_folder', fake_list)

    listing = await fs.list_fyrst_source(_DummyDB())
    assert listing.source_type == 'drive'
    assert [f.ref for f in listing.files] == ['id1']
    assert listing.files[0].name == 'fyrst_2026-06.csv'


async def test_drive_quelle_ohne_oauth_fehler(monkeypatch):
    _patch_cfg(monkeypatch, fyrst={'drive_folder_url': 'https://drive.google.com/drive/folders/F'}, drive=None)
    with pytest.raises(fs.FyrstSourceError):
        await fs.list_fyrst_source(_DummyDB())


async def test_local_listing_filtert_nicht_csv_und_symlinks(monkeypatch, tmp_path):
    (tmp_path / 'a.csv').write_text('x')
    (tmp_path / 'b.txt').write_text('y')          # keine CSV
    (tmp_path / 'sub').mkdir()                      # Unterordner
    os.symlink(tmp_path / 'a.csv', tmp_path / 'link.csv')  # Symlink
    _patch_cfg(monkeypatch, fyrst={'local_archive_folder_path': str(tmp_path)})

    listing = await fs.list_fyrst_source(_DummyDB())
    assert listing.source_type == 'local'
    assert {f.name for f in listing.files} == {'a.csv'}  # nur die echte CSV


async def test_local_read_blockiert_traversal(monkeypatch, tmp_path):
    _patch_cfg(monkeypatch, fyrst={'local_archive_folder_path': str(tmp_path)})
    for bad in ('../secret.csv', 'sub/x.csv', '/etc/passwd'):
        with pytest.raises(fs.FyrstSourceError):
            await fs.read_fyrst_source(_DummyDB(), ref=bad)


async def test_local_read_blockiert_symlink(monkeypatch, tmp_path):
    outside = tmp_path.parent / 'outside.csv'
    outside.write_bytes(b'GEHEIM')
    os.symlink(outside, tmp_path / 'evil.csv')
    _patch_cfg(monkeypatch, fyrst={'local_archive_folder_path': str(tmp_path)})
    with pytest.raises(fs.FyrstSourceError):
        await fs.read_fyrst_source(_DummyDB(), ref='evil.csv')


async def test_local_read_ok(monkeypatch, tmp_path):
    (tmp_path / 'a.csv').write_bytes(b'inhalt')
    _patch_cfg(monkeypatch, fyrst={'local_archive_folder_path': str(tmp_path)})
    data, name, st = await fs.read_fyrst_source(_DummyDB(), ref='a.csv')
    assert (data, name, st) == (b'inhalt', 'a.csv', 'local')


async def test_drive_read_loest_namen_auf(monkeypatch):
    _patch_cfg(monkeypatch, fyrst={'drive_folder_url': 'https://drive.google.com/drive/folders/F'},
               drive={'refresh_token': 'r'})

    async def fake_list(creds, *, folder_ref):
        return [gdr.DriveCsvFile('id1', 'fyrst_2026-06.csv', None, None)]

    async def fake_dl(creds, *, file_id):
        assert file_id == 'id1'
        return b'csvdata'
    monkeypatch.setattr(fs.google_drive_read, 'list_csv_files_in_folder', fake_list)
    monkeypatch.setattr(fs.google_drive_read, 'download_file_bytes', fake_dl)

    data, name, st = await fs.read_fyrst_source(_DummyDB(), ref='id1')
    assert (data, name, st) == (b'csvdata', 'fyrst_2026-06.csv', 'drive')


async def test_drive_read_fremde_id_wird_abgelehnt(monkeypatch):
    """[P1] Eine nicht im Ordner gelistete file_id darf NICHT heruntergeladen werden
    (sonst Zugriff auf beliebige Drive-Dateien per drive.readonly)."""
    _patch_cfg(monkeypatch, fyrst={'drive_folder_url': 'https://drive.google.com/drive/folders/F'},
               drive={'refresh_token': 'r'})

    async def fake_list(creds, *, folder_ref):
        return [gdr.DriveCsvFile('id1', 'x.csv', None, None)]

    dl_calls: list[str] = []

    async def fake_dl(creds, *, file_id):
        dl_calls.append(file_id)
        return b'x'
    monkeypatch.setattr(fs.google_drive_read, 'list_csv_files_in_folder', fake_list)
    monkeypatch.setattr(fs.google_drive_read, 'download_file_bytes', fake_dl)

    with pytest.raises(fs.FyrstSourceError):
        await fs.read_fyrst_source(_DummyDB(), ref='FREMDE_ID')
    assert dl_calls == []  # kein Download der fremden ID


async def test_drive_fehler_wird_zu_source_error(monkeypatch):
    """[P2] GoogleDriveReadError (401/403/Netz) wird als FyrstSourceError gemeldet -> 422 statt 500."""
    _patch_cfg(monkeypatch, fyrst={'drive_folder_url': 'https://drive.google.com/drive/folders/F'},
               drive={'refresh_token': 'r'})

    async def boom(creds, *, folder_ref):
        raise gdr.GoogleDriveReadError('HTTP 403')
    monkeypatch.setattr(fs.google_drive_read, 'list_csv_files_in_folder', boom)

    with pytest.raises(fs.FyrstSourceError):
        await fs.list_fyrst_source(_DummyDB())
    with pytest.raises(fs.FyrstSourceError):
        await fs.read_fyrst_source(_DummyDB(), ref='id1')


async def test_local_read_fifo_blockiert_nicht(monkeypatch, tmp_path):
    """[P2] Ein FIFO/Device als Quelle-Datei darf den async-Worker nicht blockieren."""
    os.mkfifo(tmp_path / 'fifo.csv')
    _patch_cfg(monkeypatch, fyrst={'local_archive_folder_path': str(tmp_path)})
    with pytest.raises(fs.FyrstSourceError):
        await fs.read_fyrst_source(_DummyDB(), ref='fifo.csv')


async def test_voller_drive_scope_gilt_als_lesescope(monkeypatch):
    """[P2] Der volle 'drive'-Scope (Superset) muss fuer Lesen akzeptiert werden."""
    async def fake_refresh(cid, cs, rt):
        return ('token', 'ok', {'https://www.googleapis.com/auth/drive'})
    monkeypatch.setattr(gdr.google_drive_oauth, 'refresh_access_token_details', fake_refresh)
    tok = await gdr._resolve_read_access_token(
        {'client_id': 'c', 'client_secret': 's', 'refresh_token': 'r'})
    assert tok == 'token'


async def test_keine_quelle_konfiguriert(monkeypatch):
    _patch_cfg(monkeypatch, fyrst=None, drive=None)
    listing = await fs.list_fyrst_source(_DummyDB())
    assert listing.source_type is None
    assert listing.files == []


# --- Endpoint-Verdrahtung ---
from test_tax_package_fyrst_csv_draft import _setup_db  # noqa: E402
from app.api.routes.documents import (  # noqa: E402
    create_document_fyrst_source_draft,
    list_document_fyrst_source,
    DocumentFyrstSourceImportRequest,
)


async def test_endpoint_source_import_erstellt_draft_mit_herkunft(monkeypatch):
    db = await _setup_db()
    csv = ('Export\nBuchungstag;Begünstigter / Auftraggeber;Verwendungszweck;Soll;Haben\n'
           '10.01.2026;ACME GmbH;Hosting Januar;12,34;\n').encode('utf-8')

    async def fake_read(_db, *, ref):
        assert ref == 'id1'
        return csv, 'fyrst_2026-01.csv', 'drive'
    monkeypatch.setattr('app.api.routes.documents.read_fyrst_source', fake_read)

    res = await create_document_fyrst_source_draft(
        body=DocumentFyrstSourceImportRequest(ref='id1', year=2026), year=2026, v2_db=db,
    )
    assert res.draft.importable_count == 1
    assert res.storage is not None
    assert res.storage.storage_target == 'drive'
    assert res.storage.storage_status == 'source'
    assert res.storage.drive_file_id == 'id1'
    # Herkunft am Entwurf persistiert
    row = await (await db.execute(
        'SELECT storage_target, drive_file_id FROM tax_package_import_draft WHERE id = ?',
        (res.draft.id,))).fetchone()
    assert row['storage_target'] == 'drive' and row['drive_file_id'] == 'id1'
    await db.close()


async def test_source_import_zaehlt_nicht_als_c1_ablage(monkeypatch):
    """Ein aus der Quelle gelesener Entwurf (status='source') darf von der C1-Idempotenz
    NICHT als wiederverwendbare Ablage genommen werden (sonst vererbt sich ein relativer Pfad)."""
    from app.repositories.tax_package_import_repo import find_archived_storage_by_sha256
    db = await _setup_db()
    csv = ('Export\nBuchungstag;Begünstigter / Auftraggeber;Verwendungszweck;Soll;Haben\n'
           '10.01.2026;ACME GmbH;Hosting;12,34;\n').encode('utf-8')

    async def fake_read(_db, *, ref):
        return csv, 'statement.csv', 'local'
    monkeypatch.setattr('app.api.routes.documents.read_fyrst_source', fake_read)

    res = await create_document_fyrst_source_draft(
        body=DocumentFyrstSourceImportRequest(ref='statement.csv', year=2026), year=2026, v2_db=db,
    )
    assert res.storage.storage_status == 'source'
    found = await find_archived_storage_by_sha256(db, file_sha256=res.draft.file_sha256)
    assert found is None  # NICHT als C1-Ablage sichtbar
    await db.close()


async def test_local_read_nicht_csv_abgelehnt(monkeypatch, tmp_path):
    (tmp_path / 'data.txt').write_bytes(b'x')
    _patch_cfg(monkeypatch, fyrst={'local_archive_folder_path': str(tmp_path)})
    with pytest.raises(fs.FyrstSourceError):
        await fs.read_fyrst_source(_DummyDB(), ref='data.txt')


async def test_endpoint_list_source_leer_ohne_config(monkeypatch):
    db = await _setup_db()
    res = await list_document_fyrst_source(v2_db=db)
    assert res.source_type is None
    assert res.files == []
    await db.close()
