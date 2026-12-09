"""Slice C1: Ablage der hochgeladenen FYRST-Kontoauszug-CSV ausserhalb der DB.

Die DB (bank_transaction) bleibt die Cash-Verarbeitungswahrheit. Diese Ablage legt die
ROH-CSV zusaetzlich als Archiv ab - standardmaessig in den konfigurierten Google-Drive-Ordner
(per Drive-API), alternativ in einen lokalen Ordner (App auf eigenem Server). Ist keines von
beidem konfiguriert, wird ehrlich 'skipped' gemeldet (kein geratener Zielordner).

Die Ablage ist best-effort: ein Fehler (Drive nicht verbunden, Netzwerk, Pfad) blockiert den
DB-Import NICHT - er wird als storage_status='failed' mit Hinweistext am Entwurf vermerkt.

Idempotenz: war eine inhaltsgleiche CSV (gleicher file_sha256) schon erfolgreich abgelegt,
wird die bestehende Referenz uebernommen statt erneut hochzuladen.
"""
from __future__ import annotations

import os
import re

import aiosqlite

from app.repositories.credential_repo import get_credentials
from app.repositories.tax_package_import_repo import (
    FyrstDraftStorageRef,
    find_archived_storage_by_sha256,
    set_draft_storage,
)
from app.services.google_drive_upload import upload_file_to_folder

CSV_MIME = 'text/csv'

_UNSAFE = re.compile(r'[^A-Za-z0-9._ -]+')


def _safe_filename(filename: str) -> str:
    name = os.path.basename((filename or '').strip()) or 'kontoauszug.csv'
    name = _UNSAFE.sub('_', name).strip(' .') or 'kontoauszug.csv'
    if not name.lower().endswith('.csv'):
        name = f'{name}.csv'
    return name[:255]


def _write_local_no_overwrite(folder: str, filename: str, data: bytes) -> str:
    """Schreibt EINE Datei in den lokalen Ordner, ueberschreibt nie - bei Namensgleichheit
    Suffix _2.._50 (gleiche No-Overwrite-Disziplin wie der Drive-Upload).

    Die Namenswahl + das Schreiben sind ATOMAR pro Kandidat (O_CREAT|O_EXCL): zwei
    zeitgleiche Uploads gleichen Namens koennen nicht denselben Pfad ueberschreiben, der
    Spaeter-Kommende bekommt den naechsten Suffix. O_NOFOLLOW + O_EXCL verweigern zudem
    einen an der Stelle liegenden Symlink (kein Schreiben ausserhalb des Ordners)."""
    base = os.path.abspath(os.path.expanduser(folder))
    if not os.path.isdir(base):
        raise FileNotFoundError(f'Lokaler Ablage-Ordner existiert nicht: {base}')
    safe = _safe_filename(filename)
    stem, ext = os.path.splitext(safe)
    flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, 'O_NOFOLLOW', 0)
    candidates = [safe] + [f'{stem}_{n}{ext}' for n in range(2, 51)]
    for name in candidates:
        target = os.path.join(base, name)
        # Pfad-Traversal-Schutz: das Ziel muss im Ablage-Ordner bleiben.
        if os.path.commonpath([base, os.path.abspath(target)]) != base:
            raise ValueError('Ungueltiger Ablage-Pfad.')
        try:
            fd = os.open(target, flags, 0o600)
        except FileExistsError:
            continue  # belegt (Datei ODER Symlink) -> naechster Suffix
        try:
            with os.fdopen(fd, 'wb') as fh:
                fh.write(data)
        except Exception:
            os.unlink(target)  # Teil-Datei nicht als gueltiges Archiv zuruecklassen
            raise
        return os.path.abspath(target)
    raise FileExistsError('Zu viele gleichnamige Kontoauszuege im Ordner - Name nicht eindeutig.')


async def archive_fyrst_csv(
    db: aiosqlite.Connection,
    *,
    draft_id: str,
    file_sha256: str,
    filename: str,
    csv_bytes: bytes,
) -> FyrstDraftStorageRef:
    # 1) Idempotenz: inhaltsgleiche CSV bereits abgelegt?
    existing = await find_archived_storage_by_sha256(
        db, file_sha256=file_sha256, exclude_draft_id=draft_id,
    )
    if existing is not None:
        return await set_draft_storage(
            db,
            draft_id=draft_id,
            storage_target=existing.storage_target,
            storage_status='reused',
            drive_file_id=existing.drive_file_id,
            drive_file_url=existing.drive_file_url,
            local_path=existing.local_path,
            storage_message='Inhaltsgleiche CSV war bereits abgelegt - bestehende Datei wiederverwendet.',
        )

    cfg = await get_credentials(db, 'fyrst_csv') or {}
    drive_folder_url = str(cfg.get('drive_folder_url') or '').strip()
    local_folder = str(cfg.get('local_archive_folder_path') or '').strip()

    # 2) Bevorzugt Drive-API, wenn ein Drive-Ordner konfiguriert ist.
    if drive_folder_url:
        drive_creds = await get_credentials(db, 'google_drive') or {}
        if not drive_creds.get('refresh_token'):
            return await set_draft_storage(
                db, draft_id=draft_id, storage_target=None, storage_status='failed',
                storage_message='Drive-Ordner gesetzt, aber Google Drive ist nicht verbunden (OAuth fehlt).',
            )
        try:
            result = await upload_file_to_folder(
                drive_creds,
                folder_ref=drive_folder_url,
                filename=_safe_filename(filename),
                data=csv_bytes,
                mime_type=CSV_MIME,
            )
        except Exception as exc:  # noqa: BLE001 - best-effort: DB-Import (Cash-Wahrheit) nie blockieren
            return await set_draft_storage(
                db, draft_id=draft_id, storage_target=None, storage_status='failed',
                storage_message=f'Drive-Ablage fehlgeschlagen: {exc}'[:500],
            )
        return await set_draft_storage(
            db, draft_id=draft_id, storage_target='drive', storage_status='archived',
            drive_file_id=result.file_id, drive_file_url=result.file_url,
            storage_message=f'In Google Drive abgelegt als "{result.file_name}".',
        )

    # 3) Sonst lokaler Ablage-Ordner.
    if local_folder:
        try:
            path = _write_local_no_overwrite(local_folder, filename, csv_bytes)
        except Exception as exc:  # noqa: BLE001 - best-effort
            return await set_draft_storage(
                db, draft_id=draft_id, storage_target=None, storage_status='failed',
                storage_message=f'Lokale Ablage fehlgeschlagen: {exc}'[:500],
            )
        return await set_draft_storage(
            db, draft_id=draft_id, storage_target='local', storage_status='archived',
            local_path=path, storage_message=f'Lokal abgelegt unter {path}.',
        )

    # 4) Kein Ziel konfiguriert - ehrlich, kein geratener Ordner.
    return await set_draft_storage(
        db, draft_id=draft_id, storage_target=None, storage_status='skipped',
        storage_message='Kein Drive-Ordner und kein lokaler Ablage-Ordner konfiguriert - '
                        'CSV nur in die DB importiert.',
    )
