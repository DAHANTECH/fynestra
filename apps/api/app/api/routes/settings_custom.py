from __future__ import annotations

import re
from typing import Literal, Optional

import aiosqlite
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from app.core.database import get_v2_db
from app.repositories.settings_custom_repo import (
    CUSTOM_CONNECTION_CATEGORIES,
    CUSTOM_FIELD_SCOPE,
    create_custom_connection,
    create_custom_field,
    delete_custom_connection,
    delete_custom_field,
    get_custom_connection_category,
    list_custom_connections,
    list_custom_fields,
    update_custom_connection,
    update_custom_field,
)

router = APIRouter(tags=['settings-custom'])

MAX_LABEL_LEN = 120
MAX_VALUE_LEN = 4000
MAX_ENDPOINT_LEN = 1000
FIELD_KEY_RE = re.compile(r'^[A-Za-z0-9_.-]{1,80}$')
CUSTOM_CONNECTION_GROUPS = {'accounting', 'receipts', 'other', 'ai'}


class CustomField(BaseModel):
    id: str
    scope: str
    label: str
    value: Optional[str] = None
    position: int
    created_at: str
    updated_at: Optional[str] = None


class CustomConnection(BaseModel):
    id: str
    category: Literal['data', 'ai']
    group_key: Optional[str] = None
    label: str
    endpoint_url: Optional[str] = None
    configured: bool
    field_keys: list[str]
    status: Literal['untested', 'ok', 'error']
    last_message: Optional[str] = None
    created_at: str
    updated_at: Optional[str] = None


def _clean_label(value: object) -> str:
    if not isinstance(value, str):
        raise HTTPException(status_code=422, detail='Bezeichnung muss ein Text sein.')
    label = value.strip()
    if not label:
        raise HTTPException(status_code=422, detail='Bezeichnung darf nicht leer sein.')
    if len(label) > MAX_LABEL_LEN:
        raise HTTPException(status_code=422, detail='Bezeichnung ist zu lang.')
    return label


def _clean_text(value: object, *, max_len: int = MAX_VALUE_LEN, required: bool = False) -> str | None:
    if value is None:
        if required:
            raise HTTPException(status_code=422, detail='Textwert fehlt.')
        return None
    if not isinstance(value, str):
        raise HTTPException(status_code=422, detail='Textwert muss ein Text sein.')
    text = value.strip()
    if required and not text:
        raise HTTPException(status_code=422, detail='Textwert darf nicht leer sein.')
    if len(text) > max_len:
        raise HTTPException(status_code=422, detail='Textwert ist zu lang.')
    return text or None


def _clean_fields(value: object) -> dict[str, str]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise HTTPException(status_code=422, detail='fields muss ein Objekt sein.')
    clean: dict[str, str] = {}
    for key, raw in value.items():
        if not isinstance(key, str) or not FIELD_KEY_RE.match(key):
            raise HTTPException(status_code=422, detail='Feldname ist ungueltig.')
        if raw is None:
            continue
        if not isinstance(raw, str):
            raise HTTPException(status_code=422, detail='Feldwert muss ein Text sein.')
        text = raw.strip()
        if len(text) > MAX_VALUE_LEN:
            raise HTTPException(status_code=422, detail='Feldwert ist zu lang.')
        if text:
            clean[key] = text
    return clean


def _clean_group_key(value: object, category: str) -> str:
    if value is None:
        return 'ai' if category == 'ai' else 'other'
    if not isinstance(value, str):
        raise HTTPException(status_code=422, detail='group_key muss ein Text sein.')
    group_key = value.strip() or ('ai' if category == 'ai' else 'other')
    if group_key not in CUSTOM_CONNECTION_GROUPS:
        raise HTTPException(status_code=422, detail='group_key ist unbekannt.')
    if category == 'ai' and group_key != 'ai':
        raise HTTPException(status_code=422, detail='KI-Verbindungen muessen group_key ai verwenden.')
    if category == 'data' and group_key == 'ai':
        raise HTTPException(status_code=422, detail='Datenanbindungen duerfen group_key ai nicht verwenden.')
    return group_key


async def _json_body(request: Request) -> dict:
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=422, detail='Ungueltiger JSON-Body.')
    if not isinstance(body, dict):
        raise HTTPException(status_code=422, detail='JSON-Body muss ein Objekt sein.')
    return body


@router.get('/settings/custom-fields', response_model=list[CustomField])
async def get_custom_fields(
    scope: str = CUSTOM_FIELD_SCOPE,
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> list[CustomField]:
    if scope != CUSTOM_FIELD_SCOPE:
        raise HTTPException(status_code=422, detail='Unbekannter Feldbereich.')
    return [CustomField(**row) for row in await list_custom_fields(v2_db, scope)]


@router.post('/settings/custom-fields', response_model=CustomField)
async def post_custom_field(
    request: Request,
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> CustomField:
    body = await _json_body(request)
    scope = body.get('scope') or CUSTOM_FIELD_SCOPE
    if scope != CUSTOM_FIELD_SCOPE:
        raise HTTPException(status_code=422, detail='Unbekannter Feldbereich.')
    row = await create_custom_field(
        v2_db,
        scope=scope,
        label=_clean_label(body.get('label')),
        value=_clean_text(body.get('value')),
    )
    return CustomField(**row)


@router.patch('/settings/custom-fields/{field_id}', response_model=CustomField)
async def patch_custom_field(
    field_id: str,
    request: Request,
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> CustomField:
    body = await _json_body(request)
    label = _clean_label(body['label']) if 'label' in body else None
    value_provided = 'value' in body
    value = _clean_text(body.get('value')) if value_provided else None
    row = await update_custom_field(v2_db, field_id, label=label, value=value, value_provided=value_provided)
    if row is None:
        raise HTTPException(status_code=404, detail='Eigenes Feld nicht gefunden.')
    return CustomField(**row)


@router.delete('/settings/custom-fields/{field_id}')
async def delete_custom_field_route(
    field_id: str,
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> dict:
    removed = await delete_custom_field(v2_db, field_id)
    if not removed:
        raise HTTPException(status_code=404, detail='Eigenes Feld nicht gefunden.')
    return {'id': field_id, 'removed': True}


@router.get('/settings/custom-connections', response_model=list[CustomConnection])
async def get_custom_connections(
    category: Optional[Literal['data', 'ai']] = None,
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> list[CustomConnection]:
    return [CustomConnection(**row) for row in await list_custom_connections(v2_db, category)]


@router.post('/settings/custom-connections', response_model=CustomConnection)
async def post_custom_connection(
    request: Request,
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> CustomConnection:
    body = await _json_body(request)
    category = body.get('category')
    if category not in CUSTOM_CONNECTION_CATEGORIES:
        raise HTTPException(status_code=422, detail='category muss data oder ai sein.')
    row = await create_custom_connection(
        v2_db,
        category=category,
        group_key=_clean_group_key(body.get('group_key'), category),
        label=_clean_label(body.get('label')),
        endpoint_url=_clean_text(body.get('endpoint_url'), max_len=MAX_ENDPOINT_LEN),
        fields=_clean_fields(body.get('fields')),
    )
    return CustomConnection(**row)


@router.patch('/settings/custom-connections/{connection_id}', response_model=CustomConnection)
async def patch_custom_connection(
    connection_id: str,
    request: Request,
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> CustomConnection:
    body = await _json_body(request)
    existing_category = None
    if 'group_key' in body or 'category' in body:
        existing_category = await get_custom_connection_category(v2_db, connection_id)
        if existing_category is None:
            raise HTTPException(status_code=404, detail='Eigene Verbindung nicht gefunden.')
        if 'category' in body and body.get('category') != existing_category:
            raise HTTPException(status_code=422, detail='category darf beim Aktualisieren nicht geändert werden.')
    row = await update_custom_connection(
        v2_db,
        connection_id,
        label=_clean_label(body['label']) if 'label' in body else None,
        group_key=_clean_group_key(body.get('group_key'), str(existing_category)) if 'group_key' in body else None,
        group_key_provided='group_key' in body,
        endpoint_url=_clean_text(body.get('endpoint_url'), max_len=MAX_ENDPOINT_LEN) if 'endpoint_url' in body else None,
        endpoint_url_provided='endpoint_url' in body,
        fields=_clean_fields(body.get('fields')) if 'fields' in body else None,
    )
    if row is None:
        raise HTTPException(status_code=404, detail='Eigene Verbindung nicht gefunden.')
    return CustomConnection(**row)


@router.delete('/settings/custom-connections/{connection_id}')
async def delete_custom_connection_route(
    connection_id: str,
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> dict:
    removed = await delete_custom_connection(v2_db, connection_id)
    if not removed:
        raise HTTPException(status_code=404, detail='Eigene Verbindung nicht gefunden.')
    return {'id': connection_id, 'removed': True}
