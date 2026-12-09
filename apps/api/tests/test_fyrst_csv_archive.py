"""Tests fuer die FYRST-CSV-Ablage (Slice C1).

Kein echtes Drive / Dateisystem-Drive: gemockt werden get_credentials und der Drive-Upload
(upload_file_to_folder). Geprueft wird die Ablage-Mechanik: Drive- vs. lokale Ablage,
Idempotenz ueber file_sha256, Best-effort (Fehler blockiert den DB-Import nicht), und der
ehrliche 'skipped'-Fall ohne konfiguriertes Ziel. Die Migration 087 wird real angewendet.
"""
from pathlib import Path

import aiosqlite
import pytest

from app.services import fyrst_csv_archive as arch
from app.services.google_drive_upload import GoogleDriveFileResult, GoogleDriveUploadError

_MIGRATIONS_DIR = Path(__file__).resolve().parents[1] / 'migrations'
_MIGRATIONS = ['040_tax_package_import_draft.sql', '087_tax_package_import_draft_storage.sql']


async def _db() -> aiosqlite.Connection:
    db = await aiosqlite.connect(':memory:')
    db.row_factory = aiosqlite.Row
    for name in _MIGRATIONS:
        await db.executescript((_MIGRATIONS_DIR / name).read_text(encoding='utf-8'))
    await db.commit()
    return db


async def _seed_draft(db: aiosqlite.Connection, draft_id: str, sha: str) -> None:
    await db.execute(
        """
        INSERT INTO tax_package_import_draft
          (id, source, filename, file_sha256, target_year, format, status)
        VALUES (?, 'fyrst_csv', 'fyrst_2026-06.csv', ?, 2026, 'fyrst_raw', 'validated')
        """,
        (draft_id, sha),
    )
    await db.commit()


def _patch_creds(monkeypatch, *, fyrst=None, drive=None):
    async def fake_get_credentials(_db, service):
        if service == 'fyrst_csv':
            return fyrst
        if service == 'google_drive':
            return drive
        return None
    monkeypatch.setattr(arch, 'get_credentials', fake_get_credentials)


def _ok_upload(counter=None):
    async def fake_upload(credentials, *, folder_ref, filename, data, mime_type='application/pdf'):
        if counter is not None:
            counter.append(mime_type)
        return GoogleDriveFileResult(file_id='fid-1', file_name=filename,
                                     file_url='https://drive.google.com/file/d/fid-1/view', created=True)
    return fake_upload


async def _row(db, draft_id):
    return await (await db.execute(
        'SELECT * FROM tax_package_import_draft WHERE id = ?', (draft_id,))).fetchone()


async def test_drive_ablage_archiviert_und_persistiert(monkeypatch):
    db = await _db()
    await _seed_draft(db, 'tpi-1', 'sha-aaa')
    _patch_creds(monkeypatch,
                 fyrst={'drive_folder_url': 'https://drive.google.com/drive/folders/FOLDERID'},
                 drive={'refresh_token': 'r'})
    mime_seen: list[str] = []
    monkeypatch.setattr(arch, 'upload_file_to_folder', _ok_upload(mime_seen))

    ref = await arch.archive_fyrst_csv(db, draft_id='tpi-1', file_sha256='sha-aaa',
                                       filename='fyrst_2026-06.csv', csv_bytes=b'Datum;Betrag\n01.06.2026;10,00')

    assert ref.storage_target == 'drive'
    assert ref.storage_status == 'archived'
    assert ref.drive_file_id == 'fid-1'
    assert mime_seen == ['text/csv']  # CSV-MIME, nicht PDF
    row = await _row(db, 'tpi-1')
    assert row['storage_target'] == 'drive'
    assert row['drive_file_url'] == 'https://drive.google.com/file/d/fid-1/view'
    await db.close()


async def test_lokale_ablage_schreibt_datei(monkeypatch, tmp_path):
    db = await _db()
    await _seed_draft(db, 'tpi-2', 'sha-bbb')
    _patch_creds(monkeypatch, fyrst={'local_archive_folder_path': str(tmp_path)})

    ref = await arch.archive_fyrst_csv(db, draft_id='tpi-2', file_sha256='sha-bbb',
                                       filename='fyrst_2026-06.csv', csv_bytes=b'inhalt')

    assert ref.storage_target == 'local'
    assert ref.storage_status == 'archived'
    written = list(tmp_path.iterdir())
    assert len(written) == 1
    assert written[0].read_bytes() == b'inhalt'
    await db.close()


async def test_lokale_ablage_ueberschreibt_nicht(monkeypatch, tmp_path):
    db = await _db()
    (tmp_path / 'fyrst_2026-06.csv').write_bytes(b'alt')
    await _seed_draft(db, 'tpi-2b', 'sha-bbb2')
    _patch_creds(monkeypatch, fyrst={'local_archive_folder_path': str(tmp_path)})

    ref = await arch.archive_fyrst_csv(db, draft_id='tpi-2b', file_sha256='sha-bbb2',
                                       filename='fyrst_2026-06.csv', csv_bytes=b'neu')

    assert ref.storage_status == 'archived'
    assert Path(ref.local_path).name == 'fyrst_2026-06_2.csv'  # Suffix statt Overwrite
    assert (tmp_path / 'fyrst_2026-06.csv').read_bytes() == b'alt'  # Original unangetastet
    await db.close()


async def test_idempotenz_inhaltsgleich_wird_wiederverwendet(monkeypatch):
    db = await _db()
    await _seed_draft(db, 'tpi-3a', 'sha-ccc')
    await _seed_draft(db, 'tpi-3b', 'sha-ccc')  # gleicher Inhalt
    _patch_creds(monkeypatch,
                 fyrst={'drive_folder_url': 'https://drive.google.com/drive/folders/F'},
                 drive={'refresh_token': 'r'})
    counter: list[str] = []
    monkeypatch.setattr(arch, 'upload_file_to_folder', _ok_upload(counter))

    await arch.archive_fyrst_csv(db, draft_id='tpi-3a', file_sha256='sha-ccc',
                                 filename='a.csv', csv_bytes=b'x')
    ref2 = await arch.archive_fyrst_csv(db, draft_id='tpi-3b', file_sha256='sha-ccc',
                                        filename='a.csv', csv_bytes=b'x')

    assert ref2.storage_status == 'reused'
    assert ref2.drive_file_id == 'fid-1'
    assert len(counter) == 1  # nur EIN echter Upload trotz zweier Drafts
    await db.close()


async def test_drive_fehler_setzt_failed_ohne_zu_werfen(monkeypatch):
    db = await _db()
    await _seed_draft(db, 'tpi-4', 'sha-ddd')
    _patch_creds(monkeypatch,
                 fyrst={'drive_folder_url': 'https://drive.google.com/drive/folders/F'},
                 drive={'refresh_token': 'r'})

    async def boom(*a, **k):
        raise GoogleDriveUploadError('Netzwerk weg')
    monkeypatch.setattr(arch, 'upload_file_to_folder', boom)

    ref = await arch.archive_fyrst_csv(db, draft_id='tpi-4', file_sha256='sha-ddd',
                                       filename='a.csv', csv_bytes=b'x')

    assert ref.storage_status == 'failed'
    assert ref.storage_target is None
    assert 'Netzwerk weg' in (ref.storage_message or '')
    # Draft existiert weiter (DB-Import nicht blockiert)
    assert (await _row(db, 'tpi-4')) is not None
    await db.close()


async def test_drive_ordner_ohne_oauth_ist_failed(monkeypatch):
    db = await _db()
    await _seed_draft(db, 'tpi-5', 'sha-eee')
    _patch_creds(monkeypatch,
                 fyrst={'drive_folder_url': 'https://drive.google.com/drive/folders/F'},
                 drive=None)  # nicht verbunden

    ref = await arch.archive_fyrst_csv(db, draft_id='tpi-5', file_sha256='sha-eee',
                                       filename='a.csv', csv_bytes=b'x')

    assert ref.storage_status == 'failed'
    assert 'nicht verbunden' in (ref.storage_message or '')
    await db.close()


async def test_lokale_ablage_folgt_keinem_symlink(monkeypatch, tmp_path):
    """O_EXCL|O_NOFOLLOW: ein an der Zielstelle liegender Symlink wird nicht gefolgt
    (kein Schreiben ausserhalb des Ordners), sondern der naechste Suffix genommen."""
    db = await _db()
    outside = tmp_path.parent / 'outside_secret.csv'
    outside.write_bytes(b'GEHEIM')
    (tmp_path / 'fyrst_2026-06.csv').symlink_to(outside)  # Falle
    await _seed_draft(db, 'tpi-sym', 'sha-sym')
    _patch_creds(monkeypatch, fyrst={'local_archive_folder_path': str(tmp_path)})

    ref = await arch.archive_fyrst_csv(db, draft_id='tpi-sym', file_sha256='sha-sym',
                                       filename='fyrst_2026-06.csv', csv_bytes=b'neu')

    assert ref.storage_status == 'archived'
    assert outside.read_bytes() == b'GEHEIM'  # Symlink NICHT gefolgt
    written = Path(ref.local_path)
    assert written.name == 'fyrst_2026-06_2.csv'  # Suffix statt Overwrite
    assert not written.is_symlink()
    assert written.read_bytes() == b'neu'
    await db.close()


async def test_kein_ziel_konfiguriert_ist_skipped(monkeypatch):
    db = await _db()
    await _seed_draft(db, 'tpi-6', 'sha-fff')
    _patch_creds(monkeypatch, fyrst=None, drive=None)

    ref = await arch.archive_fyrst_csv(db, draft_id='tpi-6', file_sha256='sha-fff',
                                       filename='a.csv', csv_bytes=b'x')

    assert ref.storage_status == 'skipped'
    assert ref.storage_target is None
    await db.close()
