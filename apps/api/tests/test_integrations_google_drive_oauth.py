import json
from urllib.parse import parse_qs, urlparse

import aiosqlite
import pytest
from httpx import ASGITransport, AsyncClient

from app.core.database import get_v2_db
from app.main import app
from app.repositories.credential_repo import get_credentials, set_credentials, store_oauth_token
from app.services import google_drive_oauth


FRONTEND_ORIGIN = 'http://localhost:5200'


async def _setup_db() -> aiosqlite.Connection:
    db = await aiosqlite.connect(':memory:')
    db.row_factory = aiosqlite.Row
    await db.executescript(
        """
        CREATE TABLE service_credential (
          service TEXT PRIMARY KEY,
          encrypted_key TEXT NOT NULL,
          status TEXT NOT NULL DEFAULT 'untested',
          last_tested_at TEXT,
          last_message TEXT,
          updated_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        """
    )
    await set_credentials(db, 'google_drive', {'client_id': 'client-1', 'client_secret': 'secret-1'})
    await db.commit()
    return db


@pytest.mark.asyncio
async def test_google_drive_oauth_callback_stores_drive_file_scope_and_returns_to_tax_package(monkeypatch: pytest.MonkeyPatch):
    db = await _setup_db()

    async def override_v2_db():
        yield db

    async def fake_exchange_code_details(client_id: str, client_secret: str, code: str):
        assert (client_id, client_secret, code) == ('client-1', 'secret-1', 'oauth-code')
        return 'refresh-1', 'Autorisiert.', {
            google_drive_oauth.SCOPE_READONLY,
            google_drive_oauth.SCOPE_FILE,
        }

    monkeypatch.setattr(google_drive_oauth, 'exchange_code_details', fake_exchange_code_details)
    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test', follow_redirects=False) as client:
            start = await client.get('/api/integrations/google_drive/oauth/start?return_to=/tax-package')
            assert start.status_code == 200
            consent_url = start.json()['url']
            query = parse_qs(urlparse(consent_url).query)
            assert google_drive_oauth.SCOPE_FILE in query['scope'][0]
            response = await client.get(
                '/api/integrations/google_drive/oauth/callback',
                params={'code': 'oauth-code', 'state': query['state'][0]},
            )
            integrations = await client.get('/api/integrations')
    finally:
        app.dependency_overrides.clear()

    assert response.status_code in {302, 307}
    assert response.headers['location'] == f'{FRONTEND_ORIGIN}/tax-package?drive=connected'
    credentials = await get_credentials(db, 'google_drive')
    assert credentials is not None
    assert credentials['refresh_token'] == 'refresh-1'
    assert sorted(credentials['oauth_scopes']) == sorted([google_drive_oauth.SCOPE_FILE, google_drive_oauth.SCOPE_READONLY])

    drive = next(item for item in integrations.json() if item['service'] == 'google_drive')
    assert drive['oauth_authorized'] is True
    assert drive['oauth_has_drive_file'] is True
    assert drive['oauth_reauth_required'] is False
    assert drive['oauth_scopes'] == sorted([google_drive_oauth.SCOPE_FILE, google_drive_oauth.SCOPE_READONLY])
    assert 'refresh-1' not in json.dumps(drive)
    await db.close()


@pytest.mark.asyncio
async def test_google_drive_oauth_callback_marks_reauth_required_when_drive_file_scope_missing(monkeypatch: pytest.MonkeyPatch):
    db = await _setup_db()

    async def override_v2_db():
        yield db

    async def fake_exchange_code_details(_client_id: str, _client_secret: str, _code: str):
        return 'refresh-readonly', 'Autorisiert.', {google_drive_oauth.SCOPE_READONLY}

    monkeypatch.setattr(google_drive_oauth, 'exchange_code_details', fake_exchange_code_details)
    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test', follow_redirects=False) as client:
            start = await client.get('/api/integrations/google_drive/oauth/start?return_to=/tax-package')
            state = parse_qs(urlparse(start.json()['url']).query)['state'][0]
            response = await client.get(
                '/api/integrations/google_drive/oauth/callback',
                params={'code': 'oauth-code', 'state': state},
            )
            integrations = await client.get('/api/integrations')
    finally:
        app.dependency_overrides.clear()

    assert response.headers['location'] == f'{FRONTEND_ORIGIN}/tax-package?drive=scope_missing'
    drive = next(item for item in integrations.json() if item['service'] == 'google_drive')
    assert drive['oauth_authorized'] is True
    assert drive['oauth_has_drive_file'] is False
    assert drive['oauth_reauth_required'] is True
    assert drive['oauth_scopes'] == [google_drive_oauth.SCOPE_READONLY]
    await db.close()


@pytest.mark.asyncio
async def test_google_drive_oauth_callback_strips_existing_drive_param_from_return_to(monkeypatch: pytest.MonkeyPatch):
    db = await _setup_db()

    async def override_v2_db():
        yield db

    async def fake_exchange_code_details(_client_id: str, _client_secret: str, _code: str):
        return 'refresh-readonly', 'Autorisiert.', {google_drive_oauth.SCOPE_READONLY}

    monkeypatch.setattr(google_drive_oauth, 'exchange_code_details', fake_exchange_code_details)
    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test', follow_redirects=False) as client:
            start = await client.get('/api/integrations/google_drive/oauth/start?return_to=/tax-package%3Fdrive%3Dconnected%26q%3D1%23ignored')
            state = parse_qs(urlparse(start.json()['url']).query)['state'][0]
            response = await client.get(
                '/api/integrations/google_drive/oauth/callback',
                params={'code': 'oauth-code', 'state': state},
            )
    finally:
        app.dependency_overrides.clear()

    assert response.headers['location'] == f'{FRONTEND_ORIGIN}/tax-package?q=1&drive=scope_missing'
    await db.close()


@pytest.mark.asyncio
async def test_google_drive_oauth_callback_preserves_existing_full_scope_on_partial_reauth(monkeypatch: pytest.MonkeyPatch):
    db = await _setup_db()
    await store_oauth_token(db, 'google_drive', 'refresh-full', {google_drive_oauth.SCOPE_READONLY, google_drive_oauth.SCOPE_FILE})
    await db.commit()

    async def override_v2_db():
        yield db

    async def fake_exchange_code_details(_client_id: str, _client_secret: str, _code: str):
        return 'refresh-readonly', 'Autorisiert.', {google_drive_oauth.SCOPE_READONLY}

    monkeypatch.setattr(google_drive_oauth, 'exchange_code_details', fake_exchange_code_details)
    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test', follow_redirects=False) as client:
            start = await client.get('/api/integrations/google_drive/oauth/start?return_to=/tax-package')
            state = parse_qs(urlparse(start.json()['url']).query)['state'][0]
            response = await client.get(
                '/api/integrations/google_drive/oauth/callback',
                params={'code': 'oauth-code', 'state': state},
            )
            integrations = await client.get('/api/integrations')
    finally:
        app.dependency_overrides.clear()

    credentials = await get_credentials(db, 'google_drive')
    assert credentials is not None
    assert credentials['refresh_token'] == 'refresh-full'
    assert google_drive_oauth.SCOPE_FILE in credentials['oauth_scopes']
    assert response.headers['location'] == f'{FRONTEND_ORIGIN}/tax-package?drive=connected'
    drive = next(item for item in integrations.json() if item['service'] == 'google_drive')
    assert drive['oauth_has_drive_file'] is True
    assert drive['oauth_reauth_required'] is False
    await db.close()


@pytest.mark.asyncio
async def test_google_drive_connection_test_reports_missing_drive_file_scope():
    ok, message = await google_drive_oauth.test_connection({
        'client_id': 'client',
        'client_secret': 'secret',
        'refresh_token': 'refresh',
        'oauth_scopes': [google_drive_oauth.SCOPE_READONLY],
    })

    assert ok is False
    assert 'drive.file fehlt' in message
