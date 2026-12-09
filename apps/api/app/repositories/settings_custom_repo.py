from __future__ import annotations

import json
import uuid

import aiosqlite

from app.core.crypto import decrypt, encrypt

CUSTOM_FIELD_SCOPE = 'customer_profile'
CUSTOM_CONNECTION_CATEGORIES = {'data', 'ai'}


def _new_id(prefix: str) -> str:
    return f'{prefix}_{uuid.uuid4().hex[:16]}'


def _row_to_custom_field(row: aiosqlite.Row) -> dict:
    return {
        'id': row['id'],
        'scope': row['scope'],
        'label': row['label'],
        'value': row['value'],
        'position': row['position'],
        'created_at': row['created_at'],
        'updated_at': row['updated_at'],
    }


def _safe_connection_fields(encrypted_fields: str | None) -> tuple[bool, list[str]]:
    data = _load_connection_fields(encrypted_fields)
    keys = sorted(k for k, v in data.items() if str(v or '').strip())
    return bool(keys), keys


def _load_connection_fields(encrypted_fields: str | None) -> dict[str, str]:
    if not encrypted_fields:
        return {}
    plain = decrypt(encrypted_fields)
    if plain is None:
        return {}
    try:
        data = json.loads(plain)
    except (json.JSONDecodeError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {str(k): str(v) for k, v in data.items() if str(v or '').strip()}


def _row_to_custom_connection(row: aiosqlite.Row) -> dict:
    configured, field_keys = _safe_connection_fields(row['encrypted_fields'])
    return {
        'id': row['id'],
        'category': row['category'],
        'group_key': row['group_key'] if 'group_key' in row.keys() else None,
        'label': row['label'],
        'endpoint_url': row['endpoint_url'],
        'configured': configured,
        'field_keys': field_keys,
        'status': row['status'],
        'last_message': row['last_message'],
        'created_at': row['created_at'],
        'updated_at': row['updated_at'],
    }


async def list_custom_fields(db: aiosqlite.Connection, scope: str = CUSTOM_FIELD_SCOPE) -> list[dict]:
    db.row_factory = aiosqlite.Row
    rows = await (await db.execute(
        """
        SELECT id, scope, label, value, position, created_at, updated_at
        FROM settings_custom_field
        WHERE scope = ?
        ORDER BY position ASC, created_at ASC
        """,
        (scope,),
    )).fetchall()
    return [_row_to_custom_field(row) for row in rows]


async def create_custom_field(
    db: aiosqlite.Connection,
    *,
    label: str,
    value: str | None,
    scope: str = CUSTOM_FIELD_SCOPE,
) -> dict:
    row = await (await db.execute(
        'SELECT COALESCE(MAX(position), -1) + 1 AS next_position FROM settings_custom_field WHERE scope = ?',
        (scope,),
    )).fetchone()
    field_id = _new_id('cf')
    position = int(row['next_position'] if row else 0)
    await db.execute(
        """
        INSERT INTO settings_custom_field (id, scope, label, value, position)
        VALUES (?, ?, ?, ?, ?)
        """,
        (field_id, scope, label, value, position),
    )
    created = await (await db.execute(
        """
        SELECT id, scope, label, value, position, created_at, updated_at
        FROM settings_custom_field
        WHERE id = ?
        """,
        (field_id,),
    )).fetchone()
    return _row_to_custom_field(created)


async def update_custom_field(
    db: aiosqlite.Connection,
    field_id: str,
    *,
    label: str | None = None,
    value: str | None = None,
    value_provided: bool = False,
) -> dict | None:
    existing = await (await db.execute(
        'SELECT id FROM settings_custom_field WHERE id = ?',
        (field_id,),
    )).fetchone()
    if existing is None:
        return None
    if value_provided:
        await db.execute(
            """
            UPDATE settings_custom_field
            SET label = COALESCE(?, label),
                value = ?,
                updated_at = datetime('now')
            WHERE id = ?
            """,
            (label, value, field_id),
        )
    else:
        await db.execute(
            """
            UPDATE settings_custom_field
            SET label = COALESCE(?, label),
                updated_at = datetime('now')
            WHERE id = ?
            """,
            (label, field_id),
        )
    row = await (await db.execute(
        """
        SELECT id, scope, label, value, position, created_at, updated_at
        FROM settings_custom_field
        WHERE id = ?
        """,
        (field_id,),
    )).fetchone()
    return _row_to_custom_field(row)


async def delete_custom_field(db: aiosqlite.Connection, field_id: str) -> bool:
    cur = await db.execute('DELETE FROM settings_custom_field WHERE id = ?', (field_id,))
    return cur.rowcount > 0


async def list_custom_connections(
    db: aiosqlite.Connection,
    category: str | None = None,
) -> list[dict]:
    db.row_factory = aiosqlite.Row
    if category:
        rows = await (await db.execute(
            """
            SELECT id, category, group_key, label, endpoint_url, encrypted_fields, status,
                   last_message, created_at, updated_at
            FROM settings_custom_connection
            WHERE category = ?
            ORDER BY COALESCE(group_key, '') ASC, created_at ASC
            """,
            (category,),
        )).fetchall()
    else:
        rows = await (await db.execute(
            """
            SELECT id, category, group_key, label, endpoint_url, encrypted_fields, status,
                   last_message, created_at, updated_at
            FROM settings_custom_connection
            ORDER BY category ASC, COALESCE(group_key, '') ASC, created_at ASC
            """
        )).fetchall()
    return [_row_to_custom_connection(row) for row in rows]


async def get_custom_connection_category(db: aiosqlite.Connection, connection_id: str) -> str | None:
    row = await (await db.execute(
        'SELECT category FROM settings_custom_connection WHERE id = ?',
        (connection_id,),
    )).fetchone()
    return str(row['category']) if row is not None else None


async def create_custom_connection(
    db: aiosqlite.Connection,
    *,
    category: str,
    group_key: str | None,
    label: str,
    endpoint_url: str | None,
    fields: dict[str, str],
) -> dict:
    connection_id = _new_id('cc')
    encrypted_fields = encrypt(json.dumps(fields, ensure_ascii=False)) if fields else None
    await db.execute(
        """
        INSERT INTO settings_custom_connection (
            id, category, group_key, label, endpoint_url, encrypted_fields, status, last_message
        )
        VALUES (?, ?, ?, ?, ?, ?, 'untested', ?)
        """,
        (connection_id, category, group_key, label, endpoint_url, encrypted_fields, 'Verbindung hinterlegt.'),
    )
    row = await (await db.execute(
        """
        SELECT id, category, group_key, label, endpoint_url, encrypted_fields, status,
               last_message, created_at, updated_at
        FROM settings_custom_connection
        WHERE id = ?
        """,
        (connection_id,),
    )).fetchone()
    return _row_to_custom_connection(row)


async def update_custom_connection(
    db: aiosqlite.Connection,
    connection_id: str,
    *,
    label: str | None = None,
    group_key: str | None = None,
    group_key_provided: bool = False,
    endpoint_url: str | None = None,
    endpoint_url_provided: bool = False,
    fields: dict[str, str] | None = None,
) -> dict | None:
    existing = await (await db.execute(
        """
        SELECT encrypted_fields
        FROM settings_custom_connection
        WHERE id = ?
        """,
        (connection_id,),
    )).fetchone()
    if existing is None:
        return None

    existing_fields = _load_connection_fields(existing['encrypted_fields'])
    encrypted_fields = existing['encrypted_fields']
    if fields is not None:
        merged_fields = {**existing_fields, **fields}
        encrypted_fields = encrypt(json.dumps(merged_fields, ensure_ascii=False)) if merged_fields else None

    if endpoint_url_provided and group_key_provided:
        await db.execute(
            """
            UPDATE settings_custom_connection
            SET label = COALESCE(?, label),
                group_key = ?,
                endpoint_url = ?,
                encrypted_fields = ?,
                status = 'untested',
                last_message = 'Verbindung hinterlegt.',
                updated_at = datetime('now')
            WHERE id = ?
            """,
            (label, group_key, endpoint_url, encrypted_fields, connection_id),
        )
    elif endpoint_url_provided:
        await db.execute(
            """
            UPDATE settings_custom_connection
            SET label = COALESCE(?, label),
                endpoint_url = ?,
                encrypted_fields = ?,
                status = 'untested',
                last_message = 'Verbindung hinterlegt.',
                updated_at = datetime('now')
            WHERE id = ?
            """,
            (label, endpoint_url, encrypted_fields, connection_id),
        )
    elif group_key_provided:
        await db.execute(
            """
            UPDATE settings_custom_connection
            SET label = COALESCE(?, label),
                group_key = ?,
                encrypted_fields = ?,
                status = 'untested',
                last_message = 'Verbindung hinterlegt.',
                updated_at = datetime('now')
            WHERE id = ?
            """,
            (label, group_key, encrypted_fields, connection_id),
        )
    else:
        await db.execute(
            """
            UPDATE settings_custom_connection
            SET label = COALESCE(?, label),
                encrypted_fields = ?,
                status = 'untested',
                last_message = 'Verbindung hinterlegt.',
                updated_at = datetime('now')
            WHERE id = ?
            """,
            (label, encrypted_fields, connection_id),
        )
    row = await (await db.execute(
        """
        SELECT id, category, group_key, label, endpoint_url, encrypted_fields, status,
               last_message, created_at, updated_at
        FROM settings_custom_connection
        WHERE id = ?
        """,
        (connection_id,),
    )).fetchone()
    return _row_to_custom_connection(row)


async def delete_custom_connection(db: aiosqlite.Connection, connection_id: str) -> bool:
    cur = await db.execute('DELETE FROM settings_custom_connection WHERE id = ?', (connection_id,))
    return cur.rowcount > 0
