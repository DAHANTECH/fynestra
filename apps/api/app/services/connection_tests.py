"""Verbindungstests fuer die konfigurierbaren Dienste.

Jeder Test bekommt das entschluesselte Credential-DICT des Dienstes und macht einen
leichtgewichtigen, read-only Aufruf gegen den Anbieter: liefert (ok, lesbare Meldung).
Aendert nie Daten. Es werden nur Statuscodes/Exception-Klassen ausgewertet, nie
Antwort-Body oder Secret geloggt. LexOffice hat sein eigenes Modul (lexoffice_client).
"""
from __future__ import annotations

import asyncio
import imaplib
import ipaddress
from urllib.parse import urlparse

import httpx

TIMEOUT_S = 12.0
GMAIL_IMAP_HOST = 'imap.gmail.com'


def _empty(*vals: str | None) -> bool:
    return any(v is None or not str(v).strip() for v in vals)


def _host_is_private(host: str) -> bool:
    """Blockt interne Ziele (SSRF-/Credential-Leak-Vermeidung).
    - localhost + interne TLD-Suffixe
    - IP-Literale, die nicht oeffentlich routbar sind (is_global == False deckt
      private/loopback/link-local/reserved/unspecified/shared 100.64.0.0/10 ab)
    - numerische/hex-only Hostnamen (alternative IPv4-Kodierung wie 2130706433/0x7f000001),
      die zu internen Adressen aufloesen koennten

    Bewusste Grenze: DNS-Namen werden NICHT aufgeloest. Ein DNS-Name mit privatem
    A-Record (oder DNS-Rebinding) wird nicht erkannt. In einem lokal-first Single-User-
    System gibt der Nutzer seine EIGENE URL ein - es gibt keinen fremden Angreifer, der
    die URL kontrolliert; DNS-Pinning waere hier unverhaeltnismaessig."""
    h = (host or '').strip('[]').lower()
    if h in ('localhost', '') or h.endswith('.localhost') or h.endswith('.local') or h.endswith('.internal'):
        return True
    # Alternative IPv4-Kodierungen (reine Zahl / hex) - kein echter Domain-Name.
    if h.isdigit() or h.startswith('0x'):
        return True
    try:
        ip = ipaddress.ip_address(h)
        return not ip.is_global
    except ValueError:
        return False  # gewoehnlicher DNS-Name -> erlauben (s. bewusste Grenze oben)


def _normalize_base(url: str) -> str | None:
    """Nur HTTPS (sonst wuerden Basic-Auth-Credentials im Klartext gesendet) und kein
    interner/privater Host."""
    u = (url or '').strip().rstrip('/')
    if not u.lower().startswith('https://'):
        return None
    host = urlparse(u).hostname or ''
    if _host_is_private(host):
        return None
    return u


def _map_status(code: int) -> tuple[bool, str]:
    if code == 200:
        return True, 'Verbindung erfolgreich.'
    if code in (301, 302, 307, 308):
        return False, 'Weiterleitung erkannt - bitte die finale URL angeben (z.B. mit/ohne www).'
    if code == 401:
        return False, 'Zugangsdaten ungueltig oder abgelaufen (401).'
    if code == 403:
        return False, 'Zugangsdaten ohne ausreichende Berechtigung (403).'
    if code == 404:
        return False, 'Endpunkt nicht gefunden (404) - URL pruefen.'
    if code == 429:
        return False, 'Rate-Limit erreicht (429) - kurz warten.'
    return False, f'Unerwartete Antwort: HTTP {code}.'


async def _request(method: str, url: str, **kw) -> tuple[bool, str]:
    # KEINE Redirects: bei authentifizierten Tests wuerde ein Redirect die Auth-Header
    # an einen fremden Host weitergeben (Credential-Leak). trust_env=False ignoriert
    # System-Proxies. Tests laufen direkt gegen den Ziel-Endpunkt.
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT_S, follow_redirects=False, trust_env=False) as client:
            resp = await client.request(method, url, **kw)
    except httpx.TimeoutException:
        return False, 'Zeitueberschreitung - Dienst nicht erreichbar.'
    except httpx.HTTPError as e:
        return False, f'Netzwerkfehler: {e.__class__.__name__}'
    return _map_status(resp.status_code)


# --- KI / einfache Bearer-Dienste ---
async def test_stripe(c: dict) -> tuple[bool, str]:
    if _empty(c.get('api_key')):
        return False, 'Kein Schluessel hinterlegt.'
    return await _request('GET', 'https://api.stripe.com/v1/balance',
                          headers={'Authorization': f"Bearer {c['api_key'].strip()}"})


async def test_anthropic(c: dict) -> tuple[bool, str]:
    if _empty(c.get('api_key')):
        return False, 'Kein Schluessel hinterlegt.'
    return await _request('GET', 'https://api.anthropic.com/v1/models',
                          headers={'x-api-key': c['api_key'].strip(), 'anthropic-version': '2023-06-01'})


async def test_openai(c: dict) -> tuple[bool, str]:
    if _empty(c.get('api_key')):
        return False, 'Kein Schluessel hinterlegt.'
    return await _request('GET', 'https://api.openai.com/v1/models',
                          headers={'Authorization': f"Bearer {c['api_key'].strip()}"})


async def test_hubspot(c: dict) -> tuple[bool, str]:
    if _empty(c.get('access_token')):
        return False, 'Kein Access Token hinterlegt.'
    # Leichtgewichtiger, geschuetzter Endpoint - bestaetigt den Token.
    return await _request('GET', 'https://api.hubapi.com/account-info/v3/details',
                          headers={'Authorization': f"Bearer {c['access_token'].strip()}"})


async def test_typeform(c: dict) -> tuple[bool, str]:
    if _empty(c.get('api_key')):
        return False, 'Kein API-Schluessel hinterlegt.'
    return await _request('GET', 'https://api.typeform.com/me',
                          headers={'Authorization': f"Bearer {c['api_key'].strip()}"})


async def test_paypal(c: dict) -> tuple[bool, str]:
    if _empty(c.get('client_id'), c.get('client_secret')):
        return False, 'Client-ID und Client-Secret noetig.'
    # OAuth2 Client-Credentials gegen die Live-API; 200 = gueltiges Paar.
    return await _request(
        'POST', 'https://api-m.paypal.com/v1/oauth2/token',
        auth=(c['client_id'].strip(), c['client_secret'].strip()),
        headers={'Accept': 'application/json'},
        data={'grant_type': 'client_credentials'},
    )


async def test_wordpress(c: dict) -> tuple[bool, str]:
    base = _normalize_base(c.get('base_url', ''))
    if base is None or _empty(c.get('username'), c.get('app_password')):
        return False, 'Site-URL (https), Benutzer und Anwendungs-Passwort noetig.'
    # WP REST: eigener Benutzer - bestaetigt Application-Password-Auth.
    return await _request('GET', f'{base}/wp-json/wp/v2/users/me',
                          auth=(c['username'].strip(), c['app_password'].strip()))


async def test_gmail(c: dict) -> tuple[bool, str]:
    """IMAP-Login gegen imap.gmail.com mit E-Mail + App-Passwort. Kein OAuth.
    imaplib ist blockierend -> in einen Thread auslagern, damit der Event-Loop frei bleibt."""
    email = (c.get('email') or '').strip()
    # App-Passwoerter werden mit Leerzeichen angezeigt, intern ohne -> Whitespace entfernen.
    pw = ''.join((c.get('app_password') or '').split())
    if _empty(email, pw):
        return False, 'E-Mail-Adresse und App-Passwort noetig.'

    def _login() -> None:
        conn = imaplib.IMAP4_SSL(GMAIL_IMAP_HOST, 993, timeout=TIMEOUT_S)
        try:
            conn.login(email, pw)
        finally:
            try:
                conn.logout()
            except Exception:
                pass

    try:
        await asyncio.to_thread(_login)
        return True, 'Verbindung erfolgreich (IMAP).'
    except imaplib.IMAP4.error:
        return False, 'Anmeldung fehlgeschlagen - E-Mail/App-Passwort pruefen (und IMAP in Gmail aktivieren).'
    except (TimeoutError, OSError) as e:
        return False, f'Gmail nicht erreichbar: {e.__class__.__name__}'


async def test_woocommerce(c: dict) -> tuple[bool, str]:
    base = _normalize_base(c.get('base_url', ''))
    if base is None:
        return False, 'Shop-URL (https) noetig (kein interner/HTTP-Host).'
    # Zwei Auth-Wege: Consumer Key/Secret (WC-API) ODER Benutzer + App-Passwort (WP Basic Auth).
    if not _empty(c.get('consumer_key'), c.get('consumer_secret')):
        auth = (c['consumer_key'].strip(), c['consumer_secret'].strip())
    elif not _empty(c.get('username'), c.get('app_password')):
        auth = (c['username'].strip(), c['app_password'].strip())
    else:
        return False, 'Entweder Consumer Key + Secret ODER Benutzername + App-Passwort noetig.'
    # WC REST: system_status ist geschuetzt - bestaetigt die Zugangsdaten.
    return await _request('GET', f'{base}/wp-json/wc/v3/system_status', auth=auth)
