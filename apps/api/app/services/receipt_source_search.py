from __future__ import annotations

import asyncio
import email.utils
import imaplib
from dataclasses import dataclass
from email.header import decode_header, make_header
from email.parser import BytesParser
from email.policy import default as email_policy
from pathlib import Path
from typing import Literal, Optional
from urllib.parse import quote

import httpx

from app.services import google_drive_oauth
from app.services.receipt_storage import ALLOWED_RECEIPT_TYPES, MAX_RECEIPT_UPLOAD_BYTES

ReceiptSourceSearchService = Literal['gmail', 'google_drive']

GMAIL_IMAP_HOST = 'imap.gmail.com'
GMAIL_TIMEOUT_S = 15.0
DRIVE_FILES_URL = 'https://www.googleapis.com/drive/v3/files'
DRIVE_FIELDS = 'files(id,name,mimeType,modifiedTime,webViewLink)'
MAX_HITS_PER_SERVICE = 8


@dataclass(frozen=True)
class ReceiptSourceSearchContext:
    receipt_id: str
    vendor_name: Optional[str] = None
    invoice_number: Optional[str] = None
    document_date: Optional[str] = None
    gross_amount: Optional[float] = None
    file_path: Optional[str] = None
    original_path: Optional[str] = None
    booking_counterparty: Optional[str] = None
    booking_date: Optional[str] = None


@dataclass(frozen=True)
class ReceiptSourceSearchTerm:
    id: str
    label: str
    value: str


@dataclass
class ReceiptSourceSearchHit:
    id: str
    title: str
    subtitle: Optional[str]
    matched_on: str
    occurred_at: Optional[str]
    open_url: Optional[str]
    mime_type: Optional[str]
    import_supported: bool = False
    import_reason: Optional[str] = None


@dataclass
class ReceiptSourceSearchResult:
    service: ReceiptSourceSearchService
    scope_label: str
    scope_terms: list[str]
    warning: Optional[str]
    hits: list[ReceiptSourceSearchHit]


@dataclass
class ReceiptSourceImportPayload:
    service: ReceiptSourceSearchService
    hit_id: str
    filename: str
    original_path: str
    mime_type: str
    data: bytes


def _normalize_text(value: str | None) -> str:
    return ' '.join((value or '').strip().split())


def _normalize_stem(path_value: str | None) -> str:
    if not path_value:
        return ''
    stem = Path(path_value).name
    stem = stem.rsplit('.', 1)[0]
    stem = stem.replace('_', ' ').replace('-', ' ')
    stem = ' '.join(stem.split())
    return stem.strip()


def _format_amount(value: float | None) -> str:
    if value is None:
        return ''
    return f'{abs(value):.2f}'.replace('.', ',')


def build_search_terms(context: ReceiptSourceSearchContext) -> list[ReceiptSourceSearchTerm]:
    party = _normalize_text(context.vendor_name or context.booking_counterparty)
    file_stem = _normalize_stem(context.original_path or context.file_path)
    amount = _format_amount(context.gross_amount)
    raw_terms = [
        ReceiptSourceSearchTerm('invoice', 'Rechnungsnummer', _normalize_text(context.invoice_number)),
        ReceiptSourceSearchTerm('party', 'Lieferant', party),
        ReceiptSourceSearchTerm('file', 'Dateiname', file_stem),
        ReceiptSourceSearchTerm('amount', 'Betrag', amount),
    ]
    deduped: list[ReceiptSourceSearchTerm] = []
    seen: set[str] = set()
    for term in raw_terms:
        if len(term.value) < 2:
            continue
        key = term.value.casefold()
        if key in seen:
            continue
        seen.add(key)
        deduped.append(term)
    return deduped


def _scope_terms(context: ReceiptSourceSearchContext) -> list[str]:
    scope: list[str] = []
    if context.invoice_number:
        scope.append(f'Rechnungsnummer: {context.invoice_number}')
    party = _normalize_text(context.vendor_name or context.booking_counterparty)
    if party:
        scope.append(f'Lieferant: {party}')
    if context.gross_amount is not None:
        scope.append(f'Betrag: {_format_amount(context.gross_amount)} €')
    file_stem = _normalize_stem(context.original_path or context.file_path)
    if file_stem:
        scope.append(f'Dateiname: {file_stem}')
    return scope


def _gmail_query(term: str) -> str:
    return f'has:attachment "{term}"'


def _decode_header(value: str | None) -> str:
    if not value:
        return ''
    try:
        return str(make_header(decode_header(value)))
    except Exception:
        return value


def _mailbox_candidates() -> tuple[str, ...]:
    return (
        '[Gmail]/All Mail',
        '[Googlemail]/All Mail',
        '[Gmail]/Alle Nachrichten',
        '[Googlemail]/Alle Nachrichten',
        'INBOX',
    )


def _select_mailbox(conn: imaplib.IMAP4_SSL) -> None:
    for mailbox in _mailbox_candidates():
        status, _data = conn.select(mailbox, readonly=True)
        if status == 'OK':
            return
    raise ValueError('Kein lesbares Gmail-Postfach gefunden.')


def _search_mail_ids(conn: imaplib.IMAP4_SSL, term: str) -> list[str]:
    query = f'"{term.replace(chr(34), "").strip()}"'
    for charset in ('UTF-8', None):
        try:
            status, data = conn.search(charset, 'TEXT', query)
        except imaplib.IMAP4.error:
            continue
        if status != 'OK' or not data:
            continue
        raw_ids = data[0].decode(errors='ignore').strip()
        if not raw_ids:
            return []
        return raw_ids.split()
    return []


def _fetch_header_bytes(conn: imaplib.IMAP4_SSL, message_id: str) -> bytes | None:
    status, data = conn.fetch(message_id, '(BODY.PEEK[HEADER.FIELDS (SUBJECT FROM DATE MESSAGE-ID)])')
    if status != 'OK' or not data:
        return None
    for chunk in data:
        if isinstance(chunk, tuple) and isinstance(chunk[1], (bytes, bytearray)):
            return bytes(chunk[1])
    return None


def _parse_message_date(value: str | None) -> str | None:
    if not value:
        return None
    try:
        parsed = email.utils.parsedate_to_datetime(value)
    except (TypeError, ValueError, IndexError):
        return None
    return parsed.date().isoformat()


def _search_gmail_sync(
    email_address: str,
    password: str,
    terms: list[ReceiptSourceSearchTerm],
) -> list[ReceiptSourceSearchHit]:
    conn = imaplib.IMAP4_SSL(GMAIL_IMAP_HOST, 993, timeout=GMAIL_TIMEOUT_S)
    try:
        conn.login(email_address, password)
        _select_mailbox(conn)
        merged: dict[str, ReceiptSourceSearchHit] = {}
        matches: dict[str, set[str]] = {}

        for term in terms:
            ids = _search_mail_ids(conn, term.value)
            for message_id in reversed(ids[-MAX_HITS_PER_SERVICE:]):
                header_bytes = _fetch_header_bytes(conn, message_id)
                if not header_bytes:
                    continue
                message = BytesParser(policy=email_policy).parsebytes(header_bytes)
                mail_id = (message.get('Message-ID') or '').strip() or f'msg-{message_id}'
                if mail_id not in merged:
                    subject = _decode_header(message.get('Subject'))
                    sender = _decode_header(message.get('From'))
                    parsed_date = _parse_message_date(message.get('Date'))
                    merged[mail_id] = ReceiptSourceSearchHit(
                        id=mail_id,
                        title=subject or '(ohne Betreff)',
                        subtitle=sender or None,
                        matched_on=term.label,
                        occurred_at=parsed_date,
                        open_url=f'https://mail.google.com/mail/u/0/#search/{quote(_gmail_query(term.value))}',
                        mime_type=None,
                        import_supported=False,
                        import_reason='E-Mail-Treffer koennen in diesem Slice nicht direkt importiert werden, weil eine Nachricht mehrere Anhänge enthalten kann.',
                    )
                    matches[mail_id] = {term.label}
                else:
                    matches[mail_id].add(term.label)
                if len(merged) >= MAX_HITS_PER_SERVICE:
                    break
            if len(merged) >= MAX_HITS_PER_SERVICE:
                break

        hits = list(merged.values())
        for hit in hits:
            hit.matched_on = ', '.join(sorted(matches[hit.id]))
        hits.sort(key=lambda item: (item.occurred_at or '', item.title.lower()), reverse=True)
        return hits
    finally:
        try:
            conn.logout()
        except Exception:
            pass


async def search_gmail(
    credentials: dict,
    context: ReceiptSourceSearchContext,
) -> ReceiptSourceSearchResult:
    email_address = _normalize_text(credentials.get('email'))
    password = ''.join(str(credentials.get('app_password') or '').split())
    if not email_address or not password:
        raise ValueError('Gmail ist nicht vollstaendig konfiguriert.')
    terms = build_search_terms(context)
    if not terms:
        raise ValueError('Fuer diesen Beleg gibt es keine belastbaren Suchbegriffe.')
    try:
        hits = await asyncio.to_thread(_search_gmail_sync, email_address, password, terms)
    except imaplib.IMAP4.error as exc:
        raise ValueError('Gmail-Suche fehlgeschlagen. Bitte E-Mail/App-Passwort und IMAP pruefen.') from exc
    except (OSError, TimeoutError, ValueError) as exc:
        raise ValueError(str(exc)) from exc

    return ReceiptSourceSearchResult(
        service='gmail',
        scope_label='Trefferkandidaten aus Gmail',
        scope_terms=_scope_terms(context),
        warning='Gmail wird in diesem Slice per IMAP gelesen. Gesucht wird in Betreff, Absender und Nachrichtentext, nicht in Anhangsvorschauen.',
        hits=hits,
    )


def _escape_drive_term(value: str) -> str:
    return value.replace("\\", "\\\\").replace("'", "\\'")


def _drive_query(term: str) -> str:
    escaped = _escape_drive_term(term)
    return f"name contains '{escaped}' or fullText contains '{escaped}'"


async def search_google_drive(
    credentials: dict,
    context: ReceiptSourceSearchContext,
) -> ReceiptSourceSearchResult:
    client_id = _normalize_text(credentials.get('client_id'))
    client_secret = _normalize_text(credentials.get('client_secret'))
    refresh_token = _normalize_text(credentials.get('refresh_token'))
    if not client_id or not client_secret:
        raise ValueError('Google Drive ist nicht vollstaendig konfiguriert.')
    if not refresh_token:
        raise ValueError('Google Drive ist noch nicht per OAuth verbunden.')

    access_token, message = await google_drive_oauth.refresh_access_token(client_id, client_secret, refresh_token)
    if not access_token:
        raise ValueError(message)

    terms = build_search_terms(context)
    if not terms:
        raise ValueError('Fuer diesen Beleg gibt es keine belastbaren Suchbegriffe.')

    merged: dict[str, ReceiptSourceSearchHit] = {}
    matches: dict[str, set[str]] = {}
    try:
        async with httpx.AsyncClient(timeout=15.0, follow_redirects=False, trust_env=False) as client:
            for term in terms:
                response = await client.get(
                    DRIVE_FILES_URL,
                    params={
                        'q': _drive_query(term.value),
                        'fields': DRIVE_FIELDS,
                        'pageSize': 5,
                        'supportsAllDrives': 'true',
                        'includeItemsFromAllDrives': 'true',
                    },
                    headers={'Authorization': f'Bearer {access_token}'},
                )
                if response.status_code != 200:
                    raise ValueError(f'Drive-Suche fehlgeschlagen (HTTP {response.status_code}).')
                payload = response.json()
                for item in payload.get('files', []):
                    item_id = str(item.get('id') or '')
                    if not item_id:
                        continue
                    mime_type = str(item.get('mimeType') or '') or None
                    import_supported = mime_type in ALLOWED_RECEIPT_TYPES
                    import_reason = None if import_supported else 'Direkt importierbar sind in diesem Slice nur PDF-, PNG-, JPG- und WebP-Dateien aus Google Drive.'
                    if item_id not in merged:
                        merged[item_id] = ReceiptSourceSearchHit(
                            id=item_id,
                            title=str(item.get('name') or '(ohne Dateiname)'),
                            subtitle=mime_type,
                            matched_on=term.label,
                            occurred_at=str(item.get('modifiedTime') or '')[:10] or None,
                            open_url=item.get('webViewLink') or f'https://drive.google.com/file/d/{item_id}/view',
                            mime_type=mime_type,
                            import_supported=import_supported,
                            import_reason=import_reason,
                        )
                        matches[item_id] = {term.label}
                    else:
                        matches[item_id].add(term.label)
                    if len(merged) >= MAX_HITS_PER_SERVICE:
                        break
                if len(merged) >= MAX_HITS_PER_SERVICE:
                    break
    except httpx.HTTPError as exc:
        raise ValueError(f'Google Drive ist nicht erreichbar: {exc.__class__.__name__}') from exc

    hits = list(merged.values())
    for hit in hits:
        hit.matched_on = ', '.join(sorted(matches[hit.id]))
    hits.sort(key=lambda item: (item.occurred_at or '', item.title.lower()), reverse=True)

    return ReceiptSourceSearchResult(
        service='google_drive',
        scope_label='Trefferkandidaten aus Google Drive',
        scope_terms=_scope_terms(context),
        warning='Google Drive wird read-only ueber die verbundene OAuth-Integration durchsucht. Treffer basieren auf Dateiname und Drive-Volltextindex.',
        hits=hits,
    )


async def search_receipt_source(
    service: ReceiptSourceSearchService,
    credentials: dict,
    context: ReceiptSourceSearchContext,
) -> ReceiptSourceSearchResult:
    if service == 'gmail':
        return await search_gmail(credentials, context)
    if service == 'google_drive':
        return await search_google_drive(credentials, context)
    raise ValueError('Diese Quelle unterstuetzt noch keine In-App-Trefferliste.')


async def import_google_drive_hit(credentials: dict, hit_id: str) -> ReceiptSourceImportPayload:
    client_id = _normalize_text(credentials.get('client_id'))
    client_secret = _normalize_text(credentials.get('client_secret'))
    refresh_token = _normalize_text(credentials.get('refresh_token'))
    if not client_id or not client_secret:
        raise ValueError('Google Drive ist nicht vollstaendig konfiguriert.')
    if not refresh_token:
        raise ValueError('Google Drive ist noch nicht per OAuth verbunden.')

    access_token, message = await google_drive_oauth.refresh_access_token(client_id, client_secret, refresh_token)
    if not access_token:
        raise ValueError(message)

    try:
        async with httpx.AsyncClient(timeout=30.0, follow_redirects=False, trust_env=False) as client:
            meta_response = await client.get(
                f'{DRIVE_FILES_URL}/{hit_id}',
                params={'fields': 'id,name,mimeType'},
                headers={'Authorization': f'Bearer {access_token}'},
            )
            if meta_response.status_code != 200:
                raise ValueError(f'Drive-Datei konnte nicht geladen werden (HTTP {meta_response.status_code}).')
            meta = meta_response.json()
            mime_type = str(meta.get('mimeType') or '')
            filename = str(meta.get('name') or 'beleg')
            if mime_type not in ALLOWED_RECEIPT_TYPES:
                raise ValueError('Direkt importierbar sind in diesem Slice nur PDF-, PNG-, JPG- und WebP-Dateien aus Google Drive.')

            file_response = await client.get(
                f'{DRIVE_FILES_URL}/{hit_id}',
                params={'alt': 'media'},
                headers={'Authorization': f'Bearer {access_token}'},
            )
            if file_response.status_code != 200:
                raise ValueError(f'Drive-Dateiinhalt konnte nicht geladen werden (HTTP {file_response.status_code}).')
            data = file_response.content
    except httpx.HTTPError as exc:
        raise ValueError(f'Google Drive ist nicht erreichbar: {exc.__class__.__name__}') from exc

    if not data:
        raise ValueError('Google Drive hat eine leere Datei geliefert.')
    if len(data) > MAX_RECEIPT_UPLOAD_BYTES:
        raise ValueError('Datei zu gross fuer die Bulk-Inbox (max 20 MB).')

    return ReceiptSourceImportPayload(
        service='google_drive',
        hit_id=hit_id,
        filename=filename,
        original_path='Google Drive/{}'.format(filename),
        mime_type=mime_type,
        data=data,
    )
