"""Google Drive OAuth 2.0 (Authorization Code Flow) - ohne Google-SDK, nur httpx.

Ablauf:
  1. /oauth/start  -> baut die Google-Consent-URL (mit state, access_type=offline)
  2. Nutzer stimmt zu -> Google leitet auf REDIRECT_URI (Backend) mit ?code=&state=
  3. /oauth/callback -> tauscht code gegen refresh_token (verschluesselt gespeichert),
     redirectet zurueck ins Frontend
  4. Test/Nutzung -> refresh_token gegen access_token tauschen, GET drive/v3/about

Scopes drive.readonly + drive.file (Lesen/Durchsuchen + explizit bestaetigter Upload
von FYNESTRA-Dateien). Client-ID/Secret stammen aus dem
Google-Cloud-Projekt des Nutzers; die REDIRECT_URI muss dort eingetragen sein.
"""
from __future__ import annotations

import secrets
import time
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import httpx

AUTH_URL = 'https://accounts.google.com/o/oauth2/v2/auth'
TOKEN_URL = 'https://oauth2.googleapis.com/token'
ABOUT_URL = 'https://www.googleapis.com/drive/v3/about'
SCOPE_READONLY = 'https://www.googleapis.com/auth/drive.readonly'
SCOPE_FILE = 'https://www.googleapis.com/auth/drive.file'
SCOPE = f'{SCOPE_READONLY} {SCOPE_FILE}'
REDIRECT_URI = 'http://localhost:8001/api/integrations/google_drive/oauth/callback'
TIMEOUT_S = 15.0
DEFAULT_RETURN_TO = '/settings'

# In-memory CSRF-state-Store (Single-User, lokal). state -> Ablaufzeit.
_STATE_TTL_S = 600
_states: dict[str, dict[str, object]] = {}


def _safe_return_to(value: str | None) -> str:
    raw = str(value or '').strip()
    if not raw or not raw.startswith('/') or raw.startswith('//') or '\\' in raw:
        return DEFAULT_RETURN_TO
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in raw):
        return DEFAULT_RETURN_TO
    parts = urlsplit(raw)
    if parts.scheme or parts.netloc:
        return DEFAULT_RETURN_TO
    path = parts.path or '/'
    if not path.startswith('/') or path.startswith('/api/'):
        return DEFAULT_RETURN_TO
    query = urlencode([
        (key, val)
        for key, val in parse_qsl(parts.query, keep_blank_values=True)
        if key != 'drive'
    ])
    return urlunsplit(('', '', path, query, ''))[:500]


def normalize_scopes(value: object | None) -> set[str]:
    if value is None:
        return set()
    if isinstance(value, str):
        return {part.strip() for part in value.split() if part.strip()}
    if isinstance(value, (list, tuple, set)):
        return {str(part).strip() for part in value if str(part).strip()}
    return set()


def has_drive_file_scope(scopes: object | None) -> bool:
    normalized = normalize_scopes(scopes)
    return SCOPE_FILE in normalized or 'https://www.googleapis.com/auth/drive' in normalized


def credentials_have_drive_file_scope(credentials: dict) -> bool:
    return has_drive_file_scope(credentials.get('oauth_scopes'))


def issue_state(return_to: str | None = None) -> str:
    now = time.time()
    # abgelaufene aufraeumen
    for s, data in list(_states.items()):
        if float(data.get('expires_at') or 0) < now:
            _states.pop(s, None)
    token = secrets.token_urlsafe(24)
    _states[token] = {'expires_at': now + _STATE_TTL_S, 'return_to': _safe_return_to(return_to)}
    return token


def consume_state_data(state: str) -> dict | None:
    data = _states.pop(state, None)
    if not data or float(data.get('expires_at') or 0) < time.time():
        return None
    return data


def consume_state(state: str) -> bool:
    return consume_state_data(state) is not None


def build_consent_url(client_id: str, state: str) -> str:
    params = {
        'client_id': client_id,
        'redirect_uri': REDIRECT_URI,
        'response_type': 'code',
        'scope': SCOPE,
        'access_type': 'offline',   # liefert refresh_token
        'prompt': 'consent',        # erzwingt refresh_token auch bei erneuter Autorisierung
        'state': state,
    }
    return f'{AUTH_URL}?{urlencode(params)}'


async def exchange_code_details(client_id: str, client_secret: str, code: str) -> tuple[str | None, str, set[str]]:
    """Tauscht den Authorization-Code gegen Tokens. Gibt (refresh_token, meldung, scopes)."""
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT_S, follow_redirects=False, trust_env=False) as client:
            resp = await client.post(TOKEN_URL, data={
                'code': code,
                'client_id': client_id,
                'client_secret': client_secret,
                'redirect_uri': REDIRECT_URI,
                'grant_type': 'authorization_code',
            })
    except httpx.HTTPError as e:
        return None, f'Netzwerkfehler beim Token-Tausch: {e.__class__.__name__}', set()
    if resp.status_code != 200:
        return None, f'Token-Tausch fehlgeschlagen (HTTP {resp.status_code}).', set()
    try:
        body = resp.json()
        rt = body.get('refresh_token')
        scopes = normalize_scopes(body.get('scope'))
    except ValueError:
        return None, 'Unerwartete Antwort beim Token-Tausch.', set()
    if not rt:
        return None, 'Kein Refresh-Token erhalten (ggf. Zugriff zuvor schon erteilt - in Google-Konto entziehen und erneut verbinden).', scopes
    return rt, 'Autorisiert.', scopes


async def exchange_code(client_id: str, client_secret: str, code: str) -> tuple[str | None, str]:
    refresh_token, message, _scopes = await exchange_code_details(client_id, client_secret, code)
    return refresh_token, message


async def refresh_access_token_details(client_id: str, client_secret: str, refresh_token: str) -> tuple[str | None, str, set[str]]:
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT_S, follow_redirects=False, trust_env=False) as client:
            tok = await client.post(TOKEN_URL, data={
                'client_id': client_id,
                'client_secret': client_secret,
                'refresh_token': refresh_token,
                'grant_type': 'refresh_token',
            })
    except httpx.HTTPError as e:
        return None, f'Google nicht erreichbar: {e.__class__.__name__}', set()
    if tok.status_code != 200:
        return None, 'Token-Erneuerung fehlgeschlagen - bitte neu verbinden.', set()
    try:
        body = tok.json()
        access = body.get('access_token')
        scopes = normalize_scopes(body.get('scope'))
    except ValueError:
        return None, 'Unerwartete Antwort bei der Token-Erneuerung.', set()
    if not access:
        return None, 'Kein Access-Token erhalten.', set()
    return access, 'Access-Token erneuert.', scopes


async def refresh_access_token(client_id: str, client_secret: str, refresh_token: str) -> tuple[str | None, str]:
    access, message, _scopes = await refresh_access_token_details(client_id, client_secret, refresh_token)
    return access, message


async def test_connection(c: dict) -> tuple[bool, str]:
    """Refresh-Token -> Access-Token -> GET drive/v3/about. Fuer die TESTERS-Map."""
    client_id = (c.get('client_id') or '').strip()
    client_secret = (c.get('client_secret') or '').strip()
    refresh_token = (c.get('refresh_token') or '').strip()
    if not client_id or not client_secret:
        return False, 'Client-ID und Client-Secret noetig.'
    if not refresh_token:
        return False, 'Noch nicht verbunden - bitte "Mit Google verbinden".'
    if not credentials_have_drive_file_scope(c):
        return False, 'Google Drive ist verbunden, aber der Schreibscope drive.file fehlt. Bitte Drive neu verbinden.'
    access, message = await refresh_access_token(client_id, client_secret, refresh_token)
    if not access:
        return False, message
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT_S, follow_redirects=False, trust_env=False) as client:
            about = await client.get(f'{ABOUT_URL}?fields=user', headers={'Authorization': f'Bearer {access}'})
    except httpx.HTTPError as e:
        return False, f'Google nicht erreichbar: {e.__class__.__name__}'
    if about.status_code == 200:
        return True, 'Verbindung erfolgreich (Drive).'
    return False, f'Drive-Zugriff fehlgeschlagen (HTTP {about.status_code}).'
