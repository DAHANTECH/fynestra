"""service_credential - Mehrfeld-Zugangsdaten verschluesselt speichern/lesen + Status.

Ein Dienst kann mehrere Felder haben (z.B. PayPal: client_id+client_secret,
WordPress: base_url+username+app_password). Alle Felder eines Dienstes werden als
EIN verschluesseltes JSON (Fernet) gespeichert.

Sicherheitsvertrag: Klartext-Werte werden NUR ueber get_credentials (intern, fuer
Verbindungstest/Import) zurueckgegeben - NIE ueber list-/GET-API. list_status liefert
ausschliesslich Metadaten (Schema, Status, ob konfiguriert), nie einen Feldwert.
"""
from __future__ import annotations

import json

import aiosqlite

from app.core.crypto import encrypt, decrypt
from app.services import google_drive_oauth

DEFAULT_RECEIPT_UPLOAD_TARGET_URL = ''
DEFAULT_RECEIPT_DATABASE_URL = ''


def _f(key: str, label: str, secret: bool = True, internal: bool = False) -> dict:
    # internal=True: vom System verwaltetes Feld (z.B. OAuth refresh_token) - NICHT im UI,
    # nicht per PUT setzbar, wird aber beim Speichern erhalten (Merge).
    return {'key': key, 'label': label, 'secret': secret, 'internal': internal}


# Dienste-Registry (Single Source fuer Backend + Frontend):
#   category: 'ai' (KI-Modelle) | 'data' (Daten-Anbindungen)
#   fields:   welche Eingabefelder der Dienst hat (key/label/secret)
#   note:     optionaler Hinweis (z.B. wenn Anbindung noch folgt)
SERVICES: tuple[dict, ...] = (
    # --- KI-Modelle (Agents-Tests folgen spaeter) ---
    {'id': 'anthropic', 'category': 'ai', 'label': 'Claude (Anthropic)', 'fields': [_f('api_key', 'API-Schlüssel')]},
    {'id': 'openai',    'category': 'ai', 'label': 'ChatGPT (OpenAI)',    'fields': [_f('api_key', 'API-Schlüssel')]},
    {'id': 'hermes',    'category': 'ai', 'label': 'Hermes Agent',  'fields': [_f('api_key', 'API-Schlüssel')], 'note': 'Verbindungstest folgt (API noch zu klären)'},
    {'id': 'openclaw',  'category': 'ai', 'label': 'OpenClaw',      'fields': [_f('api_key', 'API-Schlüssel')], 'note': 'Verbindungstest folgt (API noch zu klären)'},
    # --- Daten-Anbindungen ---
    {'id': 'lexoffice', 'category': 'data', 'label': 'LexOffice', 'fields': [_f('api_key', 'API-Schlüssel')]},
    {'id': 'breakeven_costs', 'category': 'data', 'label': 'Fixkosten-Quellen', 'fields': [
        _f('drive_folder_url', 'Google-Drive-Ordner mit Fixkosten-Dateien (CSV/Excel)', secret=False),
        _f('local_archive_folder_path', 'Lokaler Ordner mit Fixkosten-Dateien (CSV/Excel)', secret=False),
    ], 'note': 'Quelle fuer den Break-Even-Fixkosten-Import (Drive hat Vorrang vor lokal).'},
    {'id': 'fyrst_csv', 'category': 'data', 'label': 'Kontoauszüge', 'fields': [
        _f('import_folder_path', 'Lokaler CSV-Importordner', secret=False),
        _f('drive_folder_url', 'Google-Drive-Ordner für Kontoauszug-Ablage', secret=False),
        _f('local_archive_folder_path', 'Lokaler Ordner für Kontoauszug-Ablage', secret=False),
    ], 'note': 'Manueller CSV-Upload bleibt die Cash-Wahrheit. Die hochgeladene CSV wird zusätzlich abgelegt: '
               'ist ein Drive-Ordner gesetzt, geht sie per Drive-API dorthin; sonst in den lokalen Ablage-Ordner; '
               'ist keiner gesetzt, wird nur in die DB importiert.'},
    {'id': 'receipt_upload', 'category': 'data', 'label': 'Beleg-Upload Defaults', 'fields': [
        _f('default_document_type', 'Standard-Belegart (leer=automatisch)', secret=False),
        _f('upload_target_folder_url', 'Google-Drive-Zielordner für neue Uploads', secret=False),
        _f('local_upload_folder_path', 'Lokaler Zielordner für neue Uploads', secret=False),
        _f('receipt_database_folder_url', 'Google-Drive-Belegdatenbank', secret=False),
        _f('local_receipt_database_path', 'Lokaler Belegdatenbank-Ordner', secret=False),
    ], 'note': 'Optionaler Default für neue Beleg-Uploads: Belegart, Zielordner und Belegdatenbank.'},
    {'id': 'hubspot',   'category': 'data', 'label': 'HubSpot',   'fields': [_f('access_token', 'Access Token')]},
    {'id': 'typeform',  'category': 'data', 'label': 'Typeform',  'fields': [_f('api_key', 'API-Schlüssel (Personal Access Token)')]},
    {'id': 'stripe',    'category': 'data', 'label': 'Stripe',    'fields': [_f('api_key', 'Secret Key (sk_...)')]},
    {'id': 'paypal',    'category': 'data', 'label': 'PayPal',    'fields': [_f('client_id', 'Client-ID', secret=False), _f('client_secret', 'Client-Secret')]},
    {'id': 'wordpress', 'category': 'data', 'label': 'WordPress', 'fields': [_f('base_url', 'Site-URL (https://...)', secret=False), _f('username', 'Benutzername', secret=False), _f('app_password', 'Anwendungs-Passwort')]},
    {'id': 'woocommerce', 'category': 'data', 'label': 'WooCommerce', 'fields': [_f('base_url', 'Shop-URL (https://...)', secret=False), _f('consumer_key', 'Consumer Key (ck_...)'), _f('consumer_secret', 'Consumer Secret (cs_...)'), _f('username', 'Benutzername (alternativ)', secret=False), _f('app_password', 'Anwendungs-Passwort (alternativ)')]},
    {'id': 'gmail',        'category': 'data', 'label': 'Gmail',        'fields': [_f('email', 'E-Mail-Adresse', secret=False), _f('app_password', 'App-Passwort')], 'note': 'Lesen via IMAP + App-Passwort'},
    {'id': 'google_drive', 'category': 'data', 'label': 'Google Drive', 'fields': [
        _f('local_receipt_inbox_path', 'Lokaler Beleg-Inbox-Ordner', secret=False),
        _f('client_id', 'OAuth Client-ID', secret=False),
        _f('client_secret', 'OAuth Client-Secret'),
        _f('refresh_token', 'Refresh-Token (automatisch nach Verbinden)', internal=True),
        _f('oauth_scopes', 'OAuth Scopes (automatisch nach Verbinden)', internal=True),
    ], 'note': 'Lokaler Sync-Ordner für Belege; OAuth zusätzlich für direkte Drive-Suche und bestätigte Steuerpaket-Ablage.'},
)
SERVICE_BY_ID = {s['id']: s for s in SERVICES}
SUPPORTED_SERVICES = tuple(s['id'] for s in SERVICES)


SERVICE_DEFAULT_FIELDS = {
    'receipt_upload': {
        'upload_target_folder_url': DEFAULT_RECEIPT_UPLOAD_TARGET_URL,
        'receipt_database_folder_url': DEFAULT_RECEIPT_DATABASE_URL,
    },
}


def field_keys(service: str) -> list[str]:
    """UI-Felder (vom Nutzer per PUT setzbar) - ohne interne Systemfelder."""
    return [f['key'] for f in SERVICE_BY_ID.get(service, {}).get('fields', []) if not f.get('internal')]


def _storage_keys(service: str) -> list[str]:
    """Alle speicherbaren Felder inkl. interner (z.B. refresh_token) - fuer Merge-Erhalt."""
    return [f['key'] for f in SERVICE_BY_ID.get(service, {}).get('fields', [])]


async def set_credentials(db: aiosqlite.Connection, service: str, fields: dict) -> None:
    """Speichert Felder eines Dienstes als ein verschluesseltes JSON. Nur Schema-Felder
    werden uebernommen. MERGE: bereits gespeicherte Felder bleiben erhalten, wenn sie
    nicht erneut gesendet werden - so loescht das Rotieren EINES Feldes (z.B. nur
    app_password) nicht die anderen (base_url/username). Status -> 'untested'."""
    # PUT darf nur UI-Felder setzen; interne Felder (refresh_token) bleiben beim Merge erhalten.
    ui_allowed = set(field_keys(service))
    storage_allowed = set(_storage_keys(service))
    incoming = {k: v for k, v in fields.items() if k in ui_allowed}
    existing = await get_credentials(db, service) or {}
    merged = {k: v for k, v in {**existing, **incoming}.items() if k in storage_allowed}
    # OAuth: aendern sich die App-Credentials (client_id/client_secret), ist ein vorhandener
    # refresh_token ungueltig -> entfernen, damit Reauth erzwungen wird (kein irrefuehrendes
    # 'verbunden'). Nur wenn der Wert sich tatsaechlich aendert.
    if merged.get('refresh_token') and any(
        k in incoming and existing.get(k) != incoming[k] for k in ('client_id', 'client_secret')
    ):
        merged.pop('refresh_token', None)
        merged.pop('oauth_scopes', None)
    enc = encrypt(json.dumps(merged, ensure_ascii=False))
    await db.execute(
        """
        INSERT INTO service_credential (service, encrypted_key, status, last_tested_at, last_message, updated_at)
        VALUES (?, ?, 'untested', NULL, NULL, datetime('now'))
        ON CONFLICT(service) DO UPDATE SET
            encrypted_key = excluded.encrypted_key,
            status = 'untested', last_tested_at = NULL, last_message = NULL,
            updated_at = datetime('now')
        """,
        (service, enc),
    )


async def get_credentials(db: aiosqlite.Connection, service: str) -> dict | None:
    """Interner Klartext-Zugriff (Verbindungstest/Import). Nie ueber eine API ausgeben.
    Abwaertskompatibel: ein alter Single-String-Key wird als {'api_key': <wert>} gelesen."""
    db.row_factory = aiosqlite.Row
    row = await (await db.execute(
        'SELECT encrypted_key FROM service_credential WHERE service = ?', (service,)
    )).fetchone()
    defaults = SERVICE_DEFAULT_FIELDS.get(service, {})
    if row is None:
        return dict(defaults) if defaults else None
    plain = decrypt(row['encrypted_key'])
    if plain is None:
        return dict(defaults) if defaults else None  # Master-Key passt nicht mehr -> neu eingeben
    try:
        data = json.loads(plain)
        if isinstance(data, dict):
            return {**defaults, **data}
    except (json.JSONDecodeError, ValueError):
        pass
    return {**defaults, 'api_key': plain}  # Altformat (roher String)


async def delete_credentials(db: aiosqlite.Connection, service: str) -> None:
    """Entfernt die Zugangsdaten eines Dienstes komplett (Reset/Revoke). Loest auch den
    Merge-Tradeoff: nach dem Zuruecksetzen kann man frisch mit anderer Auth-Methode
    konfigurieren oder Felder leeren."""
    await db.execute('DELETE FROM service_credential WHERE service = ?', (service,))


async def store_oauth_token(
    db: aiosqlite.Connection,
    service: str,
    refresh_token: str,
    scopes: set[str] | list[str] | tuple[str, ...] | None = None,
) -> None:
    """Speichert den OAuth-Refresh-Token (internes Feld) nach erfolgreicher Autorisierung
    und merged ihn in die bestehenden Credentials. Umgeht den UI-Filter bewusst (internes Feld).
    Status -> 'ok', da der erfolgreiche Token-Tausch die Verbindung bereits bestaetigt."""
    existing = await get_credentials(db, service) or {}
    storage_allowed = set(_storage_keys(service))
    oauth_scopes = sorted(google_drive_oauth.normalize_scopes(scopes))
    merged_values = {**existing, 'refresh_token': refresh_token}
    if service == 'google_drive':
        merged_values['oauth_scopes'] = oauth_scopes
    merged = {k: v for k, v in merged_values.items() if k in storage_allowed}
    enc = encrypt(json.dumps(merged, ensure_ascii=False))
    last_message = 'Autorisiert.'
    if service == 'google_drive' and not google_drive_oauth.has_drive_file_scope(oauth_scopes):
        last_message = 'Autorisiert, aber Drive-Schreibscope fehlt - bitte neu verbinden.'
    await db.execute(
        """
        INSERT INTO service_credential (service, encrypted_key, status, last_tested_at, last_message, updated_at)
        VALUES (?, ?, 'ok', datetime('now'), ?, datetime('now'))
        ON CONFLICT(service) DO UPDATE SET
            encrypted_key = excluded.encrypted_key, status = 'ok',
            last_message = excluded.last_message, updated_at = datetime('now')
        """,
        (service, enc, last_message),
    )


async def delete_all_credentials(db: aiosqlite.Connection) -> int:
    """Entfernt die Zugangsdaten ALLER Dienste (destruktiv). Gibt die Anzahl der
    entfernten Eintraege zurueck. Beruehrt NUR service_credential (nicht company_profile)."""
    cur = await db.execute('DELETE FROM service_credential')
    return cur.rowcount


async def update_status(db: aiosqlite.Connection, service: str, status: str, message: str | None) -> None:
    await db.execute(
        "UPDATE service_credential SET status = ?, last_message = ?, "
        "last_tested_at = datetime('now'), updated_at = datetime('now') WHERE service = ?",
        (status, message, service),
    )


async def list_status(db: aiosqlite.Connection) -> list[dict]:
    """Metadaten je Dienst inkl. pro Feld: ob es gefuellt ist und - NUR fuer nicht-geheime
    Felder (secret=False) - der Wert. Geheime Werte (api_key/secret/passwort) werden NIE
    ausgegeben, nur ein 'filled'-Flag. So sieht der Nutzer, dass etwas hinterlegt ist,
    ohne dass ein Secret leakt."""
    db.row_factory = aiosqlite.Row
    rows = await (await db.execute(
        'SELECT service, status, last_tested_at, last_message FROM service_credential'
    )).fetchall()
    by_service = {r['service']: r for r in rows}
    out = []
    for s in SERVICES:
        r = by_service.get(s['id'])
        creds = await get_credentials(db, s['id']) or {}
        creds = creds or {}
        fields = []
        for f in s['fields']:
            if f.get('internal'):
                continue  # interne Felder (refresh_token) nie ueber die API ausgeben/anzeigen
            filled = bool(str(creds.get(f['key']) or '').strip())
            fields.append({
                'key': f['key'],
                'label': f['label'],
                'secret': f['secret'],
                'filled': filled,
                # Wert nur fuer nicht-geheime, gefuellte Felder zurueckgeben.
                'value': (creds.get(f['key']) if (filled and not f['secret']) else None),
            })
        oauth_scopes = sorted(google_drive_oauth.normalize_scopes(creds.get('oauth_scopes'))) if s['id'] == 'google_drive' else []
        oauth_authorized = bool(str(creds.get('refresh_token') or '').strip())
        oauth_has_drive_file = google_drive_oauth.has_drive_file_scope(oauth_scopes) if s['id'] == 'google_drive' else False
        out.append({
            'service': s['id'],
            'category': s['category'],
            'label': s['label'],
            'fields': fields,
            'note': s.get('note'),
            # OAuth-Dienste: ist die Autorisierung (refresh_token) schon erfolgt?
            'oauth_authorized': oauth_authorized,
            'oauth_scopes': oauth_scopes,
            'oauth_has_drive_file': oauth_has_drive_file,
            'oauth_reauth_required': s['id'] == 'google_drive' and oauth_authorized and not oauth_has_drive_file,
            'configured': r is not None,
            'status': r['status'] if r else 'untested',
            'last_tested_at': r['last_tested_at'] if r else None,
            'last_message': r['last_message'] if r else None,
        })
    return out
