import pytest
from httpx import ASGITransport, AsyncClient

from app.core.database import get_v2_db
from app.main import app
from test_receipt_booking_link import _setup_db


async def _setup_custom_settings_db():
    db = await _setup_db()
    await db.executescript(
        """
        CREATE TABLE settings_custom_field (
            id TEXT PRIMARY KEY,
            scope TEXT NOT NULL CHECK (scope IN ('customer_profile')),
            label TEXT NOT NULL,
            value TEXT,
            position INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            updated_at TEXT
        );
        CREATE INDEX idx_settings_custom_field_scope_position
            ON settings_custom_field(scope, position);

        CREATE TABLE settings_custom_connection (
            id TEXT PRIMARY KEY,
            category TEXT NOT NULL CHECK (category IN ('data', 'ai')),
            group_key TEXT,
            label TEXT NOT NULL,
            endpoint_url TEXT,
            encrypted_fields TEXT,
            status TEXT NOT NULL DEFAULT 'untested' CHECK (status IN ('untested', 'ok', 'error')),
            last_message TEXT,
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            updated_at TEXT
        );
        CREATE INDEX idx_settings_custom_connection_category
            ON settings_custom_connection(category);
        """
    )
    await db.commit()
    return db


@pytest.mark.asyncio
async def test_custom_settings_fields_and_connections_do_not_echo_secrets():
    db = await _setup_custom_settings_db()

    async def override_v2_db():
        yield db

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            field_response = await client.post('/api/settings/custom-fields', json={
                'label': 'Branche',
                'value': 'Beratung',
            })
            connection_response = await client.post('/api/settings/custom-connections', json={
                'category': 'ai',
                'group_key': 'ai',
                'label': 'Lokales Modell',
                'endpoint_url': 'http://localhost:11434',
                'fields': {'api_key': 'secret-test', 'notes': 'nur smoke'},
            })
            connection_id = connection_response.json()['id']
            notes_patch_response = await client.patch(
                f'/api/settings/custom-connections/{connection_id}',
                json={'fields': {'notes': 'aktualisierte notiz'}},
            )
            patch_response = await client.patch(
                f'/api/settings/custom-connections/{connection_id}',
                json={'label': 'Lokales Modell 2', 'endpoint_url': 'http://localhost:11435'},
            )
            list_response = await client.get('/api/settings/custom-connections?category=ai')
            data_connection_response = await client.post('/api/settings/custom-connections', json={
                'category': 'data',
                'group_key': 'receipts',
                'label': 'Eigene Belegdatenbank',
                'endpoint_url': 'https://drive.google.com/drive/folders/custom',
                'fields': {'api_key': 'drive-token'},
            })
            data_connection_id = data_connection_response.json()['id']
            data_patch_response = await client.patch(
                f'/api/settings/custom-connections/{data_connection_id}',
                json={'category': 'data', 'group_key': 'accounting', 'label': 'Eigene DATEV-Quelle'},
            )
            invalid_group_response = await client.patch(
                f'/api/settings/custom-connections/{data_connection_id}',
                json={'category': 'ai', 'group_key': 'ai'},
            )
            invalid_category_response = await client.patch(
                f'/api/settings/custom-connections/{data_connection_id}',
                json={'category': 'ai', 'label': 'Falsch einsortiert'},
            )
            invalid_null_category_response = await client.patch(
                f'/api/settings/custom-connections/{data_connection_id}',
                json={'category': None, 'label': 'Falsch leer'},
            )
    finally:
        app.dependency_overrides.clear()

    assert field_response.status_code == 200
    assert field_response.json()['label'] == 'Branche'
    assert field_response.json()['value'] == 'Beratung'

    assert connection_response.status_code == 200
    created = connection_response.json()
    assert created['group_key'] == 'ai'
    assert created['configured'] is True
    assert created['field_keys'] == ['api_key', 'notes']
    assert 'secret-test' not in connection_response.text

    assert notes_patch_response.status_code == 200
    notes_patched = notes_patch_response.json()
    assert notes_patched['field_keys'] == ['api_key', 'notes']
    assert 'secret-test' not in notes_patch_response.text
    assert 'aktualisierte notiz' not in notes_patch_response.text

    assert patch_response.status_code == 200
    patched = patch_response.json()
    assert patched['label'] == 'Lokales Modell 2'
    assert patched['endpoint_url'] == 'http://localhost:11435'
    assert patched['configured'] is True
    assert patched['field_keys'] == ['api_key', 'notes']
    assert 'secret-test' not in patch_response.text

    assert list_response.status_code == 200
    assert 'secret-test' not in list_response.text
    assert list_response.json()[0]['label'] == 'Lokales Modell 2'

    assert data_connection_response.status_code == 200
    assert data_connection_response.json()['group_key'] == 'receipts'
    assert 'drive-token' not in data_connection_response.text

    assert data_patch_response.status_code == 200
    assert data_patch_response.json()['group_key'] == 'accounting'
    assert data_patch_response.json()['label'] == 'Eigene DATEV-Quelle'

    assert invalid_group_response.status_code == 422
    assert invalid_category_response.status_code == 422
    assert invalid_null_category_response.status_code == 422

    await db.close()
