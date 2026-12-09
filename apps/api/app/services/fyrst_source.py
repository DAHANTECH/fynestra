"""Slice C2: FYRST-Kontoauszug-CSV aus einer Quelle (Drive-Ordner oder lokaler Ordner) lesen.

Der Umschalter ist dieselbe Config wie die C1-Ablage: ist ein Drive-Ordner gesetzt, ist Drive
die Quelle (Drive-API, drive.readonly); sonst der lokale Ablage-Ordner; sonst keine Quelle.
So liegt die Quelle-Auswahl an EINER Stelle - die Routen orchestrieren nur.

Reines Lesen: die DB (bank_transaction) bleibt die Verarbeitungswahrheit. Aus einer Quelle
gelesene CSV laeuft durch denselben Draft/Commit-Flow wie ein manueller Upload.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Literal, Optional

import aiosqlite

from app.repositories.credential_repo import get_credentials
from app.services import google_drive_read
from app.services.google_drive_read import GoogleDriveReadError
from app.services.safe_local_read import SafeLocalReadNotRegular, open_nofollow_fd, regular_reader

SourceType = Literal['drive', 'local']


class FyrstSourceError(ValueError):
    pass


@dataclass
class FyrstSourceFile:
    ref: str                      # Drive: file_id; lokal: Dateiname (basename)
    name: str
    modified_time: Optional[str]
    size: Optional[int]


@dataclass
class FyrstSourceListing:
    source_type: Optional[SourceType]   # None = keine Quelle konfiguriert
    files: list[FyrstSourceFile]
    message: str


async def _resolve_source(db: aiosqlite.Connection) -> tuple[Optional[SourceType], str, dict]:
    """Leitet die aktive Quelle aus der fyrst_csv-Config ab (Drive hat Vorrang vor lokal)."""
    cfg = await get_credentials(db, 'fyrst_csv') or {}
    drive_folder_url = str(cfg.get('drive_folder_url') or '').strip()
    local_folder = str(cfg.get('local_archive_folder_path') or '').strip()
    if drive_folder_url:
        return 'drive', drive_folder_url, cfg
    if local_folder:
        return 'local', local_folder, cfg
    return None, '', cfg


def _local_listing(folder: str) -> list[FyrstSourceFile]:
    base = os.path.abspath(os.path.expanduser(folder))
    if not os.path.isdir(base):
        raise FyrstSourceError(f'Lokaler Quellordner existiert nicht: {base}')
    out: list[FyrstSourceFile] = []
    try:
        scan = os.scandir(base)
    except OSError as exc:
        raise FyrstSourceError(f'Lokaler Quellordner nicht lesbar: {exc}') from exc
    with scan as it:
        for entry in it:
            # nur regulaere CSV-Dateien, keine Symlinks/Unterordner
            if not entry.name.lower().endswith('.csv'):
                continue
            if entry.is_symlink() or not entry.is_file(follow_symlinks=False):
                continue
            try:
                st = entry.stat(follow_symlinks=False)
            except OSError:
                continue
            out.append(FyrstSourceFile(
                ref=entry.name,
                name=entry.name,
                modified_time=datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).isoformat(),
                size=int(st.st_size),
            ))
    out.sort(key=lambda f: f.modified_time or '', reverse=True)
    return out


def _safe_local_path(folder: str, ref: str) -> str:
    """Traversal-sicherer Pfad: ref muss ein einfacher Dateiname im Ordner sein."""
    base = os.path.abspath(os.path.expanduser(folder))
    name = os.path.basename(ref)
    if not name or name != ref:
        raise FyrstSourceError('Ungueltige Quelle-Referenz.')
    if not name.lower().endswith('.csv'):
        raise FyrstSourceError('Quelle-Datei ist keine CSV.')  # symmetrisch zum Listing-Filter
    target = os.path.join(base, name)
    if os.path.commonpath([base, os.path.abspath(target)]) != base:
        raise FyrstSourceError('Ungueltiger Quelle-Pfad.')
    if os.path.islink(target):
        raise FyrstSourceError('Quelle darf kein Symlink sein.')
    return target


async def list_fyrst_source(db: aiosqlite.Connection) -> FyrstSourceListing:
    source_type, ref, _cfg = await _resolve_source(db)
    if source_type is None:
        return FyrstSourceListing(None, [], 'Kein Drive-Ordner und kein lokaler Ordner als Quelle konfiguriert.')
    if source_type == 'drive':
        drive_creds = await get_credentials(db, 'google_drive') or {}
        if not drive_creds.get('refresh_token'):
            raise FyrstSourceError('Drive-Ordner gesetzt, aber Google Drive ist nicht verbunden (OAuth fehlt).')
        try:
            files = await google_drive_read.list_csv_files_in_folder(drive_creds, folder_ref=ref)
        except GoogleDriveReadError as exc:
            raise FyrstSourceError(str(exc)) from exc
        items = [FyrstSourceFile(f.file_id, f.name, f.modified_time, f.size) for f in files]
        return FyrstSourceListing('drive', items, f'{len(items)} CSV-Datei(en) im Drive-Ordner.')
    items = _local_listing(ref)
    return FyrstSourceListing('local', items, f'{len(items)} CSV-Datei(en) im lokalen Ordner.')


async def read_fyrst_source(db: aiosqlite.Connection, *, ref: str) -> tuple[bytes, str, SourceType]:
    """Liest den CSV-Inhalt der per ref bezeichneten Quelle-Datei. Gibt (bytes, dateiname, source_type)."""
    source_type, src_ref, _cfg = await _resolve_source(db)
    if source_type is None:
        raise FyrstSourceError('Keine Quelle konfiguriert.')
    if source_type == 'drive':
        drive_creds = await get_credentials(db, 'google_drive') or {}
        if not drive_creds.get('refresh_token'):
            raise FyrstSourceError('Drive-Ordner gesetzt, aber Google Drive ist nicht verbunden (OAuth fehlt).')
        # Zugriffskontrolle: die ref MUSS eine im konfigurierten Ordner gelistete CSV sein -
        # sonst koennte eine beliebige Drive-Datei-ID (drive.readonly) den Ordner umgehen.
        try:
            listed = await google_drive_read.list_csv_files_in_folder(drive_creds, folder_ref=src_ref)
            name = next((f.name for f in listed if f.file_id == ref), None)
            if name is None:
                raise FyrstSourceError('Die Datei gehoert nicht zum konfigurierten Drive-Quellordner.')
            data = await google_drive_read.download_file_bytes(drive_creds, file_id=ref)
        except GoogleDriveReadError as exc:
            raise FyrstSourceError(str(exc)) from exc
        return data, name, 'drive'
    target = _safe_local_path(src_ref, ref)
    # Lokales Lesen TOCTOU-/Symlink-/FIFO-sicher ueber den geteilten Helfer. Open-Phase wird
    # gemappt (nicht gefunden / nicht lesbar); Post-Open-Fehler (fstat/set_blocking/fdopen) und
    # der eigentliche fh.read() bleiben - byte-treu zum Original - bewusst unmaskiert.
    try:
        fd = open_nofollow_fd(target)
    except FileNotFoundError as exc:
        raise FyrstSourceError('Quelle-Datei nicht gefunden.') from exc
    except OSError as exc:
        raise FyrstSourceError('Quelle-Datei nicht lesbar (evtl. Symlink oder kein regulaeres File).') from exc
    try:
        fh, _st = regular_reader(fd)
    except SafeLocalReadNotRegular as exc:
        raise FyrstSourceError('Quelle ist keine regulaere Datei.') from exc
    with fh:
        return fh.read(), os.path.basename(target), 'local'
