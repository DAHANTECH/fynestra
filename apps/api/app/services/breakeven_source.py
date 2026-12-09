"""G3 Slice 3: Fixkosten-Quelldateien (CSV/Excel) aus einem Drive- oder lokalen Ordner lesen.

Mustergleich zu fyrst_source.py (Kontoauszug-Quelle), aber mit eigenem Credential-Service
``breakeven_costs`` (Fachregel A: getrennt von 'fyrst_csv'=Kontoauszuege) und akzeptiert CSV
UND Excel (.xlsx). Drive hat Vorrang vor lokal. Reines Lesen: die DB (breakeven_*_cost) bleibt
Verarbeitungswahrheit; eine aus der Quelle gelesene Datei laeuft durch denselben Vorschau-/Commit-
Flow wie ein manueller Upload.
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

# Akzeptierte Endungen (symmetrisch in Listing UND Lesen). PDF/MD folgen in Slice 5.
_ALLOWED_EXT = ('.csv', '.xlsx')


def _allowed(name: str) -> bool:
    return name.lower().endswith(_ALLOWED_EXT)


class BreakevenSourceError(ValueError):
    pass


class BreakevenSourceTooLarge(BreakevenSourceError):
    """Quelle-Datei ueberschreitet das Groessen-Limit (vor dem Lesen erkannt -> Route mappt auf 413)."""


@dataclass
class BreakevenSourceFile:
    ref: str                      # Drive: file_id; lokal: Dateiname (basename)
    name: str
    modified_time: Optional[str]
    size: Optional[int]


@dataclass
class BreakevenSourceListing:
    source_type: Optional[SourceType]   # None = keine Quelle konfiguriert
    files: list[BreakevenSourceFile]
    message: str


async def _resolve_source(db: aiosqlite.Connection) -> tuple[Optional[SourceType], str]:
    """Aktive Quelle aus der breakeven_costs-Config (Drive hat Vorrang vor lokal)."""
    cfg = await get_credentials(db, 'breakeven_costs') or {}
    drive_folder_url = str(cfg.get('drive_folder_url') or '').strip()
    local_folder = str(cfg.get('local_archive_folder_path') or '').strip()
    if drive_folder_url:
        return 'drive', drive_folder_url
    if local_folder:
        return 'local', local_folder
    return None, ''


def _local_listing(folder: str) -> list[BreakevenSourceFile]:
    base = os.path.abspath(os.path.expanduser(folder))
    if not os.path.isdir(base):
        raise BreakevenSourceError(f'Lokaler Quellordner existiert nicht: {base}')
    out: list[BreakevenSourceFile] = []
    try:
        scan = os.scandir(base)
    except OSError as exc:
        raise BreakevenSourceError(f'Lokaler Quellordner nicht lesbar: {exc}') from exc
    with scan as it:
        for entry in it:
            if not _allowed(entry.name):
                continue
            if entry.is_symlink() or not entry.is_file(follow_symlinks=False):
                continue
            try:
                st = entry.stat(follow_symlinks=False)
            except OSError:
                continue
            out.append(BreakevenSourceFile(
                ref=entry.name, name=entry.name,
                modified_time=datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).isoformat(),
                size=int(st.st_size),
            ))
    out.sort(key=lambda f: f.modified_time or '', reverse=True)
    return out


def _safe_local_path(folder: str, ref: str) -> str:
    """Traversal-sicher: ref muss ein einfacher Dateiname (CSV/Excel) im Ordner sein."""
    base = os.path.abspath(os.path.expanduser(folder))
    name = os.path.basename(ref)
    if not name or name != ref:
        raise BreakevenSourceError('Ungueltige Quelle-Referenz.')
    if not _allowed(name):
        raise BreakevenSourceError('Quelle-Datei ist keine CSV/Excel-Datei.')
    target = os.path.join(base, name)
    if os.path.commonpath([base, os.path.abspath(target)]) != base:
        raise BreakevenSourceError('Ungueltiger Quelle-Pfad.')
    if os.path.islink(target):
        raise BreakevenSourceError('Quelle darf kein Symlink sein.')
    return target


async def _drive_listing(db: aiosqlite.Connection, folder_ref: str) -> list[BreakevenSourceFile]:
    drive_creds = await get_credentials(db, 'google_drive') or {}
    if not drive_creds.get('refresh_token'):
        raise BreakevenSourceError('Drive-Ordner gesetzt, aber Google Drive ist nicht verbunden (OAuth fehlt).')
    try:
        files = await google_drive_read.list_files_in_folder(drive_creds, folder_ref=folder_ref)
    except GoogleDriveReadError as exc:
        raise BreakevenSourceError(str(exc)) from exc
    return [
        BreakevenSourceFile(f.file_id, f.name, f.modified_time, f.size)
        for f in files if _allowed(f.name)
    ]


async def list_breakeven_source(db: aiosqlite.Connection) -> BreakevenSourceListing:
    source_type, ref = await _resolve_source(db)
    if source_type is None:
        return BreakevenSourceListing(None, [], 'Kein Drive-Ordner und kein lokaler Ordner als Fixkosten-Quelle konfiguriert.')
    if source_type == 'drive':
        items = await _drive_listing(db, ref)
        return BreakevenSourceListing('drive', items, f'{len(items)} Datei(en) im Drive-Ordner.')
    items = _local_listing(ref)
    return BreakevenSourceListing('local', items, f'{len(items)} Datei(en) im lokalen Ordner.')


async def read_breakeven_source(
    db: aiosqlite.Connection, *, ref: str, max_bytes: Optional[int] = None,
) -> tuple[bytes, str, SourceType]:
    """Liest den Inhalt der per ref bezeichneten Quelle-Datei. Gibt (bytes, dateiname, source_type).
    max_bytes (falls gesetzt) wird VOR dem Materialisieren geprueft (lokal per fstat, Drive per
    gelisteter Groesse) -> BreakevenSourceTooLarge, damit eine riesige Quelle nicht erst komplett
    gelesen/heruntergeladen wird (Ressourcenschutz)."""
    source_type, src_ref = await _resolve_source(db)
    if source_type is None:
        raise BreakevenSourceError('Keine Quelle konfiguriert.')
    if source_type == 'drive':
        drive_creds = await get_credentials(db, 'google_drive') or {}
        if not drive_creds.get('refresh_token'):
            raise BreakevenSourceError('Drive-Ordner gesetzt, aber Google Drive ist nicht verbunden (OAuth fehlt).')
        # Zugriffskontrolle: die ref MUSS eine im konfigurierten Ordner gelistete Datei sein - sonst
        # koennte eine beliebige Drive-Datei-ID (drive.readonly) den Ordner umgehen.
        try:
            listed = await google_drive_read.list_files_in_folder(drive_creds, folder_ref=src_ref)
            match = next((f for f in listed if f.file_id == ref and _allowed(f.name)), None)
            if match is None:
                raise BreakevenSourceError('Die Datei gehoert nicht zum konfigurierten Drive-Quellordner.')
            # Groesse VOR dem Download pruefen (Drive liefert size im Listing). Unbekannte Groesse ->
            # der Aufrufer faengt es nach dem Download per Belt-and-suspenders-Check ab.
            if max_bytes is not None and match.size is not None and int(match.size) > max_bytes:
                raise BreakevenSourceTooLarge('Quelle-Datei zu gross.')
            # Bewusste Grenze (Drive): die gelistete Groesse ist der Pre-Check; den geteilten C2-Downloader
            # (download_file_bytes, auch vom Kontoauszug-Flow genutzt) hier zu streamen waere Scope-Creep
            # mit Regressionsrisiko. Wird die Datei NACH dem Listing groesser revidiert (single-user, eigener
            # Drive-Ordner = unrealistisch), faengt der Post-Read-Belt im Endpunkt (len(data) > max) sie ab.
            data = await google_drive_read.download_file_bytes(drive_creds, file_id=ref)
        except GoogleDriveReadError as exc:
            raise BreakevenSourceError(str(exc)) from exc
        return data, match.name, 'drive'
    target = _safe_local_path(src_ref, ref)
    # Lokales Lesen TOCTOU-/Symlink-/FIFO-sicher ueber den geteilten Helfer (byte-treu fyrst_source).
    # Open-Phase gemappt, Post-Open-Fehler bleiben roh; die Groessen-Cap-Politik (max_bytes) ist
    # fachlich breakeven-spezifisch und bleibt hier.
    try:
        fd = open_nofollow_fd(target)
    except FileNotFoundError as exc:
        raise BreakevenSourceError('Quelle-Datei nicht gefunden.') from exc
    except OSError as exc:
        raise BreakevenSourceError('Quelle-Datei nicht lesbar (evtl. Symlink oder kein regulaeres File).') from exc
    try:
        fh, st = regular_reader(fd)
    except SafeLocalReadNotRegular as exc:
        raise BreakevenSourceError('Quelle ist keine regulaere Datei.') from exc
    with fh:
        if max_bytes is not None and st.st_size > max_bytes:
            raise BreakevenSourceTooLarge('Quelle-Datei zu gross.')
        if max_bytes is not None:
            # BOUNDED read (Codex P2 TOCTOU): die fstat-Pruefung allein reicht nicht, wenn ein anderer
            # Prozess die Datei zwischen fstat und read vergroessert. read(max_bytes+1) materialisiert
            # NIE mehr als max_bytes+1 Bytes; ist es mehr -> zu gross, kein Voll-Einlesen.
            data = fh.read(max_bytes + 1)
            if len(data) > max_bytes:
                raise BreakevenSourceTooLarge('Quelle-Datei zu gross.')
            return data, os.path.basename(target), 'local'
        return fh.read(), os.path.basename(target), 'local'
