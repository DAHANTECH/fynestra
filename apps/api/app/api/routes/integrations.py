import os
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from typing import List, Optional
import aiosqlite
from urllib.parse import urlencode

from app.core.database import get_v2_db
from app.repositories.credential_repo import (
    SUPPORTED_SERVICES, SERVICE_BY_ID, field_keys,
    set_credentials, get_credentials, update_status, list_status,
    delete_credentials, delete_all_credentials, store_oauth_token,
)
from app.services import lexoffice_client, connection_tests, google_drive_oauth

# Ziel des OAuth-Rueckredirects nach dem Google-Consent. Default ist die kanonische
# main-Vorschau (Port 5200, siehe CLAUDE.md) - NICHT 5174, denn dort laeuft kein Server,
# was nach dem Consent zu ERR_CONNECTION_REFUSED fuehrte. Per FYNESTRA_FRONTEND_ORIGIN
# ueberschreibbar (z.B. anderer Dev-Port oder Deployment).
_FRONTEND_ORIGIN = os.environ.get('FYNESTRA_FRONTEND_ORIGIN', 'http://localhost:5200')

router = APIRouter(tags=['integrations'])

# Dienste mit echtem Verbindungstest. Dienste OHNE Eintrag sind speicherbar, aber
# (noch) nicht testbar (testable=False) - z.B. Hermes/OpenClaw (API offen),
# Gmail (IMAP folgt), Google Drive (OAuth folgt).
TESTERS = {
    'lexoffice':   lexoffice_client.test_connection,
    'stripe':      connection_tests.test_stripe,
    'anthropic':   connection_tests.test_anthropic,
    'openai':      connection_tests.test_openai,
    'hubspot':     connection_tests.test_hubspot,
    'typeform':    connection_tests.test_typeform,
    'paypal':      connection_tests.test_paypal,
    'wordpress':   connection_tests.test_wordpress,
    'woocommerce': connection_tests.test_woocommerce,
    'gmail':       connection_tests.test_gmail,
    'google_drive': google_drive_oauth.test_connection,
}

# Pro Feldwert: grosszuegig, aber begrenzt (kein unbegrenzter verschluesselter Payload).
MAX_FIELD_LEN = 4000
_VALID_RECEIPT_UPLOAD_DEFAULTS = {'rechnungseingang', 'rechnungsausgang', 'sonstige', 'kasse'}


class FieldSpec(BaseModel):
    key: str
    label: str
    secret: bool
    filled: bool = False
    value: Optional[str] = None   # nur fuer nicht-geheime, gefuellte Felder gesetzt


class IntegrationStatus(BaseModel):
    service: str
    category: str               # 'ai' | 'data'
    label: str
    fields: List[FieldSpec]
    note: Optional[str] = None
    oauth_authorized: bool = False   # OAuth-Dienste: Autorisierung (refresh_token) erfolgt?
    oauth_scopes: List[str] = Field(default_factory=list)
    oauth_has_drive_file: bool = False
    oauth_reauth_required: bool = False
    configured: bool
    status: str
    testable: bool
    last_tested_at: Optional[str] = None
    last_message: Optional[str] = None


class TestResult(BaseModel):
    ok: bool
    message: str


def _require_service(service: str) -> None:
    if service not in SUPPORTED_SERVICES:
        raise HTTPException(status_code=404, detail=f'Unbekannter Dienst: {service}')


@router.get('/integrations', response_model=List[IntegrationStatus])
async def get_integrations(v2_db: aiosqlite.Connection = Depends(get_v2_db)) -> List[IntegrationStatus]:
    rows = await list_status(v2_db)
    return [IntegrationStatus(**r, testable=(r['service'] in TESTERS)) for r in rows]


@router.put('/integrations/{service}')
async def put_credentials(
    service: str,
    request: Request,
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> dict:
    # Bewusst rohes JSON statt Pydantic-Body: so kann KEIN Validierungsfehler den
    # (geheimen) Eingabewert zurueckspiegeln. Alle 422 sind fixe Meldungen ohne Wert.
    _require_service(service)
    schema_keys = field_keys(service)
    if not schema_keys:
        raise HTTPException(status_code=400, detail=f'{service} hat keine konfigurierbaren Felder.')
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=422, detail='Ungueltiger JSON-Body.')
    raw = body.get('fields') if isinstance(body, dict) else None
    if not isinstance(raw, dict):
        raise HTTPException(status_code=422, detail='Erwarte {"fields": {feld: wert}}.')
    clean = {}
    for k in schema_keys:
        v = raw.get(k)
        if v is None:
            continue
        if not isinstance(v, str):
            raise HTTPException(status_code=422, detail=f'Feld {k} muss ein Text sein.')
        v = v.strip()
        if len(v) > MAX_FIELD_LEN:
            raise HTTPException(status_code=422, detail=f'Feld {k} ist zu lang.')
        if service == 'receipt_upload' and k == 'default_document_type' and v and v not in _VALID_RECEIPT_UPLOAD_DEFAULTS:
            raise HTTPException(
                status_code=422,
                detail='default_document_type muss rechnungseingang, rechnungsausgang, sonstige oder kasse sein.',
            )
        if service == 'receipt_upload' and k == 'default_document_type':
            clean[k] = v
            continue
        if v:
            clean[k] = v
    if not clean:
        raise HTTPException(status_code=422, detail='Mindestens ein Feld muss ausgefuellt sein.')
    await set_credentials(v2_db, service, clean)
    return {'service': service, 'saved': True}


@router.delete('/integrations')
async def delete_all_integrations(
    confirm: bool = False,
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> dict:
    # Destruktiv: erfordert ?confirm=true, damit ein versehentlicher Aufruf nicht
    # alle Zugangsdaten loescht.
    if not confirm:
        raise HTTPException(status_code=400, detail='Bestaetigung noetig: ?confirm=true')
    removed = await delete_all_credentials(v2_db)
    return {'removed_count': removed}


@router.delete('/integrations/{service}')
async def delete_integration(
    service: str,
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> dict:
    _require_service(service)
    await delete_credentials(v2_db, service)
    return {'service': service, 'removed': True}


@router.get('/integrations/google_drive/oauth/start')
async def google_drive_oauth_start(
    return_to: Optional[str] = Query(default=None),
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> dict:
    """Liefert die Google-Consent-URL. Erfordert vorher gespeicherte Client-ID/Secret."""
    creds = await get_credentials(v2_db, 'google_drive') or {}
    client_id = (creds.get('client_id') or '').strip()
    if not client_id or not (creds.get('client_secret') or '').strip():
        raise HTTPException(status_code=400, detail='Bitte zuerst Client-ID und Client-Secret speichern.')
    state = google_drive_oauth.issue_state(return_to=return_to)
    return {'url': google_drive_oauth.build_consent_url(client_id, state)}


@router.get('/integrations/google_drive/oauth/callback')
async def google_drive_oauth_callback(
    request: Request,
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> RedirectResponse:
    """Google-Redirect-Ziel: tauscht code gegen refresh_token, speichert ihn, und leitet
    zurueck ins Frontend. Fehler werden als ?drive=error=<grund> zurueckgegeben (keine Secrets)."""
    # no-referrer, damit der (kurzlebige, einmalige) code nicht via Referrer ans Frontend gelangt.
    def _back(status: str, return_to: str = google_drive_oauth.DEFAULT_RETURN_TO) -> RedirectResponse:
        sep = '&' if '?' in return_to else '?'
        url = f'{_FRONTEND_ORIGIN}{return_to}{sep}{urlencode({"drive": status})}'
        return RedirectResponse(url, headers={'Referrer-Policy': 'no-referrer'})

    params = request.query_params
    # state IMMER zuerst konsumieren (strikt einmalig - auch bei error/fehlendem code).
    state_data = google_drive_oauth.consume_state_data(params.get('state') or '')
    return_to = str((state_data or {}).get('return_to') or google_drive_oauth.DEFAULT_RETURN_TO)
    if params.get('error'):
        return _back('denied', return_to)
    code = params.get('code')
    if not code or not state_data:
        return _back('invalid', return_to)
    creds = await get_credentials(v2_db, 'google_drive') or {}
    refresh_token, _msg, scopes = await google_drive_oauth.exchange_code_details(
        (creds.get('client_id') or '').strip(),
        (creds.get('client_secret') or '').strip(),
        code,
    )
    if not refresh_token:
        return _back('tokenfail', return_to)
    if not google_drive_oauth.has_drive_file_scope(scopes) and google_drive_oauth.credentials_have_drive_file_scope(creds):
        return _back('connected', return_to)
    await store_oauth_token(v2_db, 'google_drive', refresh_token, scopes)
    return _back('connected' if google_drive_oauth.has_drive_file_scope(scopes) else 'scope_missing', return_to)


@router.post('/integrations/{service}/test', response_model=TestResult)
async def test_integration(
    service: str,
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> TestResult:
    _require_service(service)
    tester = TESTERS.get(service)
    if tester is None:
        raise HTTPException(status_code=501, detail=f'Verbindungstest fuer {service} noch nicht verfuegbar.')
    creds = await get_credentials(v2_db, service)
    if not creds:
        await update_status(v2_db, service, 'error', 'Keine gueltigen Zugangsdaten hinterlegt.')
        return TestResult(ok=False, message='Keine gueltigen Zugangsdaten hinterlegt.')
    ok, message = await tester(creds)
    await update_status(v2_db, service, 'ok' if ok else 'error', message)
    return TestResult(ok=ok, message=message)
