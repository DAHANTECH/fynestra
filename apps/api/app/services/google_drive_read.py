"""Slice C2: Lesezugriff auf einen Google-Drive-Ordner (Kontoauszug-Quelle).

Listet CSV-Dateien in einem konfigurierten Drive-Ordner und laedt eine ausgewaehlte CSV
herunter, damit sie durch den bestehenden FYRST-Draft/Commit-Flow importiert werden kann -
Drive wird so zur Import-Quelle statt manuellem Upload.

Reine Lese-Operationen: verlangt drive.readonly ODER drive.file (kein Schreibscope-Zwang).
Token-Refresh teilt denselben OAuth-Helper wie der Upload-Pfad (keine Doppellogik).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import httpx

from app.services import google_drive_oauth
from app.services.google_drive_upload import (
    DRIVE_FILES_URL,
    TIMEOUT_S,
    _clean_text,
    _drive_q,
    _extract_drive_folder_id,
)

# Lesezugriff geben: drive.readonly, drive.file und der volle drive-Scope (Superset) -
# konsistent damit, wie der Upload-Pfad/Scope-Check den vollen Scope behandelt.
FULL_DRIVE_SCOPE = 'https://www.googleapis.com/auth/drive'
READ_SCOPES = {google_drive_oauth.SCOPE_READONLY, google_drive_oauth.SCOPE_FILE, FULL_DRIVE_SCOPE}


class GoogleDriveReadError(ValueError):
    pass


@dataclass
class DriveCsvFile:
    file_id: str
    name: str
    modified_time: Optional[str]
    size: Optional[int]


async def _resolve_read_access_token(credentials: dict) -> str:
    """Frischt das Access-Token und verlangt Lese- ODER Schreibscope (drive.readonly/drive.file)."""
    client_id = _clean_text(credentials.get('client_id'))
    client_secret = _clean_text(credentials.get('client_secret'))
    refresh_token = _clean_text(credentials.get('refresh_token'))
    if not client_id or not client_secret:
        raise GoogleDriveReadError('Google Drive ist nicht konfiguriert: Client-ID und Client-Secret fehlen.')
    if not refresh_token:
        raise GoogleDriveReadError('Google Drive ist noch nicht autorisiert. Bitte in den Integrationen verbinden.')
    access_token, message, scopes = await google_drive_oauth.refresh_access_token_details(
        client_id, client_secret, refresh_token,
    )
    if not access_token:
        raise GoogleDriveReadError(message)
    if scopes and not scopes.intersection(READ_SCOPES):
        raise GoogleDriveReadError('Google Drive Token hat keinen Lesescope. Bitte Google Drive neu verbinden.')
    return access_token


def _is_csv(name: str, mime_type: str) -> bool:
    return name.lower().endswith('.csv') or mime_type in {'text/csv', 'application/csv'}


FOLDER_MIME = 'application/vnd.google-apps.folder'


@dataclass
class DriveFile:
    file_id: str
    name: str
    mime_type: str
    modified_time: Optional[str]
    size: Optional[int]
    relative_path: Optional[str] = None  # Pfad ab Scan-Wurzel (z.B. 'Juni/rechnung.pdf') bei recursive


_MAX_RECURSION_DEPTH = 10


async def _list_folder_entries(
    client: httpx.AsyncClient, access_token: str, folder_id: str, *, include_folders: bool,
) -> list[dict]:
    """Eine Ordner-Ebene paginiert auslesen (rohe Drive-Eintraege)."""
    query = f"'{_drive_q(folder_id)}' in parents and trashed = false"
    if not include_folders:
        query += f" and mimeType != '{FOLDER_MIME}'"
    entries: list[dict] = []
    page_token: Optional[str] = None
    for _ in range(50):  # harte Obergrenze gegen Endlos-Pagination (50*200 = 10000 pro Ebene)
        params = {
            'q': query,
            'spaces': 'drive',
            'fields': 'nextPageToken, files(id,name,mimeType,modifiedTime,size)',
            'orderBy': 'modifiedTime desc',
            'pageSize': '200',
        }
        if page_token:
            params['pageToken'] = page_token
        try:
            resp = await client.get(
                DRIVE_FILES_URL,
                headers={'Authorization': f'Bearer {access_token}'},
                params=params,
            )
        except httpx.HTTPError as exc:
            raise GoogleDriveReadError(f'Google Drive nicht erreichbar: {exc.__class__.__name__}') from exc
        if resp.status_code in {401, 403}:
            raise GoogleDriveReadError('Google Drive verweigert den Lesezugriff. Bitte Drive neu verbinden.')
        if resp.status_code != 200:
            raise GoogleDriveReadError(f'Google Drive Auflistung fehlgeschlagen (HTTP {resp.status_code}).')
        body = resp.json()
        entries.extend(body.get('files', []) or [])
        page_token = body.get('nextPageToken')
        if not page_token:
            break
    return entries


def _to_drive_file(f: dict) -> DriveFile:
    size_raw = f.get('size')
    return DriveFile(
        file_id=str(f.get('id') or ''),
        name=str(f.get('name') or ''),
        mime_type=str(f.get('mimeType') or ''),
        modified_time=f.get('modifiedTime'),
        size=int(size_raw) if size_raw is not None and str(size_raw).isdigit() else None,
    )


async def list_files_in_folder(credentials: dict, *, folder_ref: str, recursive: bool = False) -> list[DriveFile]:
    """Listet die NICHT-Ordner-Dateien im Drive-Ordner (nicht im Papierkorb). Mit recursive=True
    werden auch Unterordner durchsucht (Tiefen-Limit), analog zum frueheren lokalen rglob-Scan."""
    folder_id = _extract_drive_folder_id(folder_ref)
    if not folder_id or folder_id == 'root':
        raise GoogleDriveReadError('Drive-Ordner-ID fehlt oder ist ungueltig.')
    access_token = await _resolve_read_access_token(credentials)
    out: list[DriveFile] = []
    async with httpx.AsyncClient(timeout=TIMEOUT_S, follow_redirects=False, trust_env=False) as client:
        pending = [(folder_id, 0, '')]  # (id, tiefe, pfad-prefix ab Wurzel)
        while pending:
            current, depth, prefix = pending.pop()
            entries = await _list_folder_entries(client, access_token, current, include_folders=recursive)
            for f in entries:
                name = str(f.get('name') or '')
                if str(f.get('mimeType') or '') == FOLDER_MIME:
                    if recursive and depth < _MAX_RECURSION_DEPTH:
                        pending.append((str(f.get('id') or ''), depth + 1, f'{prefix}{name}/'))
                    continue  # Ordner selbst ist keine Datei
                df = _to_drive_file(f)
                df.relative_path = f'{prefix}{name}'  # Unterordner-Pfad erhalten
                out.append(df)
    return out


async def list_csv_files_in_folder(credentials: dict, *, folder_ref: str) -> list[DriveCsvFile]:
    """Listet die CSV-Dateien im Drive-Ordner (nicht im Papierkorb), neueste zuerst."""
    files = await list_files_in_folder(credentials, folder_ref=folder_ref)
    return [
        DriveCsvFile(file_id=f.file_id, name=f.name, modified_time=f.modified_time, size=f.size)
        for f in files if _is_csv(f.name, f.mime_type)
    ]


async def download_file_bytes(credentials: dict, *, file_id: str) -> bytes:
    """Laedt den Roh-Inhalt EINER Drive-Datei (alt=media)."""
    clean_id = _clean_text(file_id)
    if not clean_id:
        raise GoogleDriveReadError('Drive-Datei-ID fehlt.')
    access_token = await _resolve_read_access_token(credentials)
    async with httpx.AsyncClient(timeout=TIMEOUT_S, follow_redirects=False, trust_env=False) as client:
        try:
            resp = await client.get(
                f'{DRIVE_FILES_URL}/{clean_id}',
                headers={'Authorization': f'Bearer {access_token}'},
                params={'alt': 'media'},
            )
        except httpx.HTTPError as exc:
            raise GoogleDriveReadError(f'Google Drive nicht erreichbar: {exc.__class__.__name__}') from exc
    if resp.status_code in {401, 403}:
        raise GoogleDriveReadError('Google Drive verweigert den Lesezugriff. Bitte Drive neu verbinden.')
    if resp.status_code == 404:
        raise GoogleDriveReadError('Die Drive-Datei wurde nicht gefunden (evtl. verschoben oder geloescht).')
    if resp.status_code != 200:
        raise GoogleDriveReadError(f'Google Drive Download fehlgeschlagen (HTTP {resp.status_code}).')
    return resp.content
