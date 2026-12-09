from __future__ import annotations

from dataclasses import dataclass
from typing import Optional
import json
import os
import re
import uuid

import httpx

from app.services import google_drive_oauth

DRIVE_FILES_URL = 'https://www.googleapis.com/drive/v3/files'
DRIVE_UPLOAD_URL = 'https://www.googleapis.com/upload/drive/v3/files'
FOLDER_MIME = 'application/vnd.google-apps.folder'
ZIP_MIME = 'application/zip'
TIMEOUT_S = 30.0
WRITE_SCOPES = {
    'https://www.googleapis.com/auth/drive.file',
    'https://www.googleapis.com/auth/drive',
}


class GoogleDriveUploadError(ValueError):
    pass


@dataclass(frozen=True)
class GoogleDriveUploadResult:
    folder_id: str
    folder_name: str
    folder_url: str
    file_id: str
    file_name: str
    file_url: str
    created: bool


@dataclass(frozen=True)
class GoogleDriveFileResult:
    file_id: str
    file_name: str
    file_url: str
    created: bool


def _clean_text(value: object | None) -> str:
    return str(value or '').strip()


def _extract_drive_folder_id(value: str | None) -> str | None:
    raw = _clean_text(value)
    if not raw:
        return None
    if raw.lower() in {'root', 'my-drive', 'my drive'}:
        return 'root'
    match = re.search(r'/folders/([A-Za-z0-9_-]+)', raw)
    if match:
        return match.group(1)
    if re.fullmatch(r'[A-Za-z0-9_-]{10,}', raw):
        return raw
    return None


def _drive_q(value: str) -> str:
    return value.replace('\\', '\\\\').replace("'", "\\'")


def _multipart_body(metadata: dict, payload: bytes, mime_type: str) -> tuple[bytes, str]:
    boundary = f'fynestra-{uuid.uuid4().hex}'
    head = (
        f'--{boundary}\r\n'
        'Content-Type: application/json; charset=UTF-8\r\n\r\n'
        f'{json.dumps(metadata, ensure_ascii=False)}\r\n'
        f'--{boundary}\r\n'
        f'Content-Type: {mime_type}\r\n\r\n'
    ).encode('utf-8')
    tail = f'\r\n--{boundary}--\r\n'.encode('utf-8')
    return head + payload + tail, f'multipart/related; boundary={boundary}'


async def _request_json(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    access_token: str,
    *,
    expected: tuple[int, ...] = (200,),
    **kwargs,
) -> dict:
    try:
        response = await client.request(
            method,
            url,
            headers={
                'Authorization': f'Bearer {access_token}',
                **kwargs.pop('headers', {}),
            },
            **kwargs,
        )
    except httpx.HTTPError as exc:
        raise GoogleDriveUploadError(f'Google Drive nicht erreichbar: {exc.__class__.__name__}') from exc
    if response.status_code not in expected:
        if response.status_code in {401, 403}:
            raise GoogleDriveUploadError('Google Drive verweigert den Schreibzugriff. Bitte mit Drive-Schreibscope neu verbinden.')
        raise GoogleDriveUploadError(f'Google Drive Upload fehlgeschlagen (HTTP {response.status_code}).')
    try:
        body = response.json()
    except ValueError as exc:
        raise GoogleDriveUploadError('Google Drive lieferte eine unerwartete Antwort.') from exc
    if not isinstance(body, dict):
        raise GoogleDriveUploadError('Google Drive lieferte keine Objekt-Antwort.')
    return body


async def _find_file(
    client: httpx.AsyncClient,
    access_token: str,
    *,
    name: str,
    parent_id: str,
    mime_type: str,
) -> dict | None:
    query = (
        f"name = '{_drive_q(name)}' and "
        f"mimeType = '{_drive_q(mime_type)}' and "
        "trashed = false and "
        f"'{_drive_q(parent_id)}' in parents"
    )
    body = await _request_json(
        client,
        'GET',
        DRIVE_FILES_URL,
        access_token,
        params={
            'q': query,
            'spaces': 'drive',
            'fields': 'files(id,name,webViewLink)',
            'pageSize': '1',
        },
    )
    files = body.get('files')
    return files[0] if isinstance(files, list) and files else None


async def _ensure_folder(
    client: httpx.AsyncClient,
    access_token: str,
    *,
    parent_id: str,
    folder_name: str,
) -> dict:
    existing = await _find_file(client, access_token, name=folder_name, parent_id=parent_id, mime_type=FOLDER_MIME)
    if existing:
        return existing
    metadata = {'name': folder_name, 'mimeType': FOLDER_MIME}
    if parent_id != 'root':
        metadata['parents'] = [parent_id]
    return await _request_json(
        client,
        'POST',
        DRIVE_FILES_URL,
        access_token,
        expected=(200, 201),
        json=metadata,
        params={'fields': 'id,name,webViewLink'},
    )


async def _resolve_access_token(credentials: dict) -> str:
    """Validiert die Drive-Credentials, frischt das Access-Token und prueft den Schreibscope.
    Eine Wahrheit fuer beide Upload-Pfade (ZIP-Bundle + Einzeldatei) - keine Doppellogik."""
    client_id = _clean_text(credentials.get('client_id'))
    client_secret = _clean_text(credentials.get('client_secret'))
    refresh_token = _clean_text(credentials.get('refresh_token'))
    if not client_id or not client_secret:
        raise GoogleDriveUploadError('Google Drive ist nicht konfiguriert: Client-ID und Client-Secret fehlen.')
    if not refresh_token:
        raise GoogleDriveUploadError('Google Drive ist noch nicht autorisiert. Bitte in den Integrationen mit Schreibscope verbinden.')
    if 'oauth_scopes' in credentials and not google_drive_oauth.credentials_have_drive_file_scope(credentials):
        raise GoogleDriveUploadError('Google Drive Token hat keinen Schreibscope. Bitte Drive neu verbinden.')

    access_token, message, scopes = await google_drive_oauth.refresh_access_token_details(client_id, client_secret, refresh_token)
    if not access_token:
        raise GoogleDriveUploadError(message)
    if scopes and not scopes.intersection(WRITE_SCOPES):
        raise GoogleDriveUploadError('Google Drive Token hat keinen Schreibscope. Bitte Google Drive neu verbinden.')
    return access_token


async def upload_zip_bundle(
    credentials: dict,
    *,
    folder_name: str,
    filename: str,
    zip_bytes: bytes,
    parent_folder_ref: Optional[str] = None,
) -> GoogleDriveUploadResult:
    access_token = await _resolve_access_token(credentials)

    parent_ref = _clean_text(parent_folder_ref)
    parent_id = _extract_drive_folder_id(parent_ref) if parent_ref else 'root'
    if not parent_id:
        raise GoogleDriveUploadError('Drive-Ziel muss leer, "root", eine Ordner-ID oder eine Google-Drive-Ordner-URL sein.')
    async with httpx.AsyncClient(timeout=TIMEOUT_S, follow_redirects=False, trust_env=False) as client:
        folder = await _ensure_folder(client, access_token, parent_id=parent_id, folder_name=folder_name)
        folder_id = str(folder.get('id') or '').strip()
        if not folder_id:
            raise GoogleDriveUploadError('Google Drive Zielordner konnte nicht ermittelt werden.')
        existing = await _find_file(client, access_token, name=filename, parent_id=folder_id, mime_type=ZIP_MIME)
        metadata = {'name': filename, 'mimeType': ZIP_MIME}
        if existing:
            payload, content_type = _multipart_body(metadata, zip_bytes, ZIP_MIME)
            uploaded = await _request_json(
                client,
                'PATCH',
                f'{DRIVE_UPLOAD_URL}/{existing["id"]}',
                access_token,
                data=payload,
                headers={'Content-Type': content_type},
                params={'uploadType': 'multipart', 'fields': 'id,name,webViewLink'},
            )
            created = False
        else:
            metadata['parents'] = [folder_id]
            payload, content_type = _multipart_body(metadata, zip_bytes, ZIP_MIME)
            uploaded = await _request_json(
                client,
                'POST',
                DRIVE_UPLOAD_URL,
                access_token,
                expected=(200, 201),
                data=payload,
                headers={'Content-Type': content_type},
                params={'uploadType': 'multipart', 'fields': 'id,name,webViewLink'},
            )
            created = True

    file_id = str(uploaded.get('id') or '').strip()
    if not file_id:
        raise GoogleDriveUploadError('Google Drive Datei-ID fehlt nach dem Upload.')
    # Bewusst NICHT der Drive-API-`webViewLink`: der traegt `?usp=drivesdk`, und genau
    # dieser Parameter laesst macOS den Link in die Google-Drive-Desktop-App umleiten
    # statt in den Browser. Das deterministische /drive/folders/{id}-Format oeffnet im
    # Browser-Default. (OS-seitiges Deep-Linking kann der Nutzer zusaetzlich in den
    # Drive-Desktop-Einstellungen abschalten - per URL nicht 100% erzwingbar.)
    folder_url = f'https://drive.google.com/drive/folders/{folder_id}'
    file_url = f'https://drive.google.com/file/d/{file_id}/view'
    return GoogleDriveUploadResult(
        folder_id=folder_id,
        folder_name=str(folder.get('name') or folder_name),
        folder_url=folder_url,
        file_id=file_id,
        file_name=str(uploaded.get('name') or filename),
        file_url=file_url,
        created=created,
    )


async def upload_file_to_folder(
    credentials: dict,
    *,
    folder_ref: str,
    filename: str,
    data: bytes,
    mime_type: str = 'application/pdf',
) -> GoogleDriveFileResult:
    """Laedt EINE Datei in einen EXISTIERENDEN Drive-Ordner (per ID/URL, kein Ordner-Anlegen) -
    fuer die Gmail-Beleg-Uebernahme in die feste Belege-Inbox.

    NIE ueberschreiben: liegt schon eine gleichnamige Datei im Ordner, wird ein eindeutiger Name
    (`_2`, `_3`, ...) gewaehlt und neu angelegt. Begruendung: ein Namens-Klash stammt von einem
    ANDEREN Beleg (zwei gleiche Abos am selben Tag ohne Rechnungsnr -> identischer Schema-Name) -
    ihn per PATCH zu ersetzen waere Datenverlust. Die Doppelverarbeitung DERSELBEN Mail verhindert
    bereits der processed_message-Claim, nicht dieser Upload."""
    folder_id = _extract_drive_folder_id(folder_ref)
    if not folder_id or folder_id == 'root':
        raise GoogleDriveUploadError('Drive-Zielordner-ID fehlt oder ist ungueltig.')
    safe_name = _clean_text(filename)
    if not safe_name:
        raise GoogleDriveUploadError('Drive-Dateiname fehlt.')
    access_token = await _resolve_access_token(credentials)

    async with httpx.AsyncClient(timeout=TIMEOUT_S, follow_redirects=False, trust_env=False) as client:
        final_name = safe_name
        if await _find_file(client, access_token, name=final_name, parent_id=folder_id, mime_type=mime_type):
            stem, ext = os.path.splitext(safe_name)
            for n in range(2, 51):
                kandidat = f'{stem}_{n}{ext}'
                if not await _find_file(client, access_token, name=kandidat, parent_id=folder_id, mime_type=mime_type):
                    final_name = kandidat
                    break
            else:
                raise GoogleDriveUploadError('Zu viele gleichnamige Belege im Zielordner - Name nicht eindeutig.')
        metadata = {'name': final_name, 'mimeType': mime_type, 'parents': [folder_id]}
        payload, content_type = _multipart_body(metadata, data, mime_type)
        uploaded = await _request_json(
            client,
            'POST',
            DRIVE_UPLOAD_URL,
            access_token,
            expected=(200, 201),
            data=payload,
            headers={'Content-Type': content_type},
            params={'uploadType': 'multipart', 'fields': 'id,name,webViewLink'},
        )

    file_id = str(uploaded.get('id') or '').strip()
    if not file_id:
        raise GoogleDriveUploadError('Google Drive Datei-ID fehlt nach dem Upload.')
    return GoogleDriveFileResult(
        file_id=file_id,
        file_name=str(uploaded.get('name') or final_name),
        file_url=f'https://drive.google.com/file/d/{file_id}/view',
        created=True,
    )
