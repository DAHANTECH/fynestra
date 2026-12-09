import json

import aiosqlite
import pytest
from fastapi import HTTPException

from app.api.routes.tax_package import (
    VorsteuerKontierungsentscheidungApplyRequest,
    apply_vorsteuer_kontierungsentscheidung_route,
    list_vorsteuer_kontierungsziele,
)
from app.repositories.tax_package_repo import apply_vorsteuer_kontierungsentscheidung, fetch_vorsteuer_kontierungsziele


async def _setup_db() -> aiosqlite.Connection:
    db = await aiosqlite.connect(':memory:')
    db.row_factory = aiosqlite.Row
    await db.executescript(
        """
        CREATE TABLE category (
          id TEXT PRIMARY KEY,
          name TEXT NOT NULL,
          cost_type TEXT NOT NULL,
          sort_order INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE account (
          id TEXT PRIMARY KEY,
          account_number TEXT NOT NULL,
          name TEXT NOT NULL,
          type TEXT NOT NULL,
          skr_variant TEXT NOT NULL,
          is_active INTEGER NOT NULL DEFAULT 1
        );
        CREATE TABLE category_account_map (
          id TEXT PRIMARY KEY,
          category_id TEXT NOT NULL,
          account_id TEXT NOT NULL,
          ustva_kz TEXT,
          is_default INTEGER NOT NULL DEFAULT 1
        );
        CREATE TABLE vendor (
          id TEXT PRIMARY KEY,
          name TEXT NOT NULL,
          category_id TEXT,
          updated_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        CREATE TABLE audit_log (
          id TEXT PRIMARY KEY,
          entity_type TEXT NOT NULL,
          entity_id TEXT NOT NULL,
          action TEXT NOT NULL,
          changed_at TEXT NOT NULL DEFAULT (datetime('now')),
          actor TEXT,
          before_json TEXT,
          after_json TEXT,
          reason TEXT
        );
        """
    )
    await db.executemany(
        "INSERT INTO category (id, name, cost_type, sort_order) VALUES (?, ?, ?, ?)",
        [
            ('cat-open', 'Unklar', 'BETRIEBSAUSG', 1),
            ('cat-cloud', 'Cloud Tools', 'BETRIEBSAUSG', 2),
            ('cat-mixed', 'Gemischte Ausgabe', 'GEMISCHT', 3),
            ('cat-private', 'Privat', 'PRIVATAUSG', 4),
            ('cat-no-map', 'Noch ohne Mapping', 'BETRIEBSAUSG', 5),
            ('cat-no-kz', 'Ohne Vorsteuer-KZ', 'BETRIEBSAUSG', 6),
            ('cat-inactive', 'Inaktiv', 'BETRIEBSAUSG', 7),
            ('cat-skr03', 'SKR03', 'BETRIEBSAUSG', 8),
        ],
    )
    await db.executemany(
        """
        INSERT INTO account (id, account_number, name, type, skr_variant, is_active)
        VALUES (?, ?, ?, 'aufwand', ?, ?)
        """,
        [
            ('acc-6815', '6815', 'Software', 'SKR04', 1),
            ('acc-6300', '6300', 'Gemischt', 'SKR04', 1),
            ('acc-9999', '9999', 'Falsch', 'SKR04', 1),
            ('acc-1111', '1111', 'Privat', 'SKR04', 1),
            ('acc-2222', '2222', 'Ohne KZ', 'SKR04', 1),
            ('acc-3333', '3333', 'Inaktiv', 'SKR04', 0),
            ('acc-4444', '4444', 'SKR03 Konto', 'SKR03', 1),
        ],
    )
    await db.executemany(
        """
        INSERT INTO category_account_map (id, category_id, account_id, ustva_kz, is_default)
        VALUES (?, ?, ?, ?, 1)
        """,
        [
            ('cam-cloud', 'cat-cloud', 'acc-6815', '66'),
            ('cam-mixed', 'cat-mixed', 'acc-6300', '66'),
            ('cam-private', 'cat-private', 'acc-1111', None),
            ('cam-no-kz', 'cat-no-kz', 'acc-2222', None),
            ('cam-inactive', 'cat-inactive', 'acc-3333', '66'),
            ('cam-skr03', 'cat-skr03', 'acc-4444', '66'),
        ],
    )
    await db.executemany(
        "INSERT INTO vendor (id, name, category_id) VALUES (?, ?, ?)",
        [
            ('ven-cloud', 'Cloud GmbH', 'cat-open'),
            ('ven-empty', 'Ohne Kategorie GmbH', None),
        ],
    )
    await db.commit()
    return db


@pytest.mark.asyncio
async def test_vorsteuer_kontierungsziele_lists_only_existing_active_skr04_vorsteuer_targets():
    db = await _setup_db()

    repo_items = await fetch_vorsteuer_kontierungsziele(db)
    route_result = await list_vorsteuer_kontierungsziele(v2_db=db)

    assert [item.category_id for item in repo_items] == ['cat-cloud', 'cat-mixed']
    assert [(item.category_id, item.datev_konto) for item in route_result.items] == [
        ('cat-cloud', '6815'),
        ('cat-mixed', '6300'),
    ]
    assert 'keine Konten, BU-Schluessel oder Steuer-KZ erzeugt' in route_result.note
    await db.close()


@pytest.mark.asyncio
async def test_kontierungsentscheidung_requires_explicit_confirmation_without_mutation():
    db = await _setup_db()

    with pytest.raises(ValueError, match='explizit bestaetigt'):
        await apply_vorsteuer_kontierungsentscheidung(
            db,
            vendor_id='ven-cloud',
            category_id='cat-cloud',
            expected_previous_category_id='cat-open',
            expected_datev_konto='6815',
            confirmed=False,
        )

    row = await (await db.execute('SELECT category_id FROM vendor WHERE id = ?', ('ven-cloud',))).fetchone()
    audits = await (await db.execute('SELECT COUNT(*) AS n FROM audit_log')).fetchone()
    assert row['category_id'] == 'cat-open'
    assert audits['n'] == 0
    await db.close()


@pytest.mark.asyncio
async def test_kontierungsentscheidung_updates_vendor_category_and_audits():
    db = await _setup_db()

    result = await apply_vorsteuer_kontierungsentscheidung_route(
        body=VorsteuerKontierungsentscheidungApplyRequest(
            confirmed=True,
            vendor_id='ven-cloud',
            category_id='cat-cloud',
            expected_previous_category_id='cat-open',
            expected_datev_konto='6815',
            reason='Vom Steuerpaket bestaetigt',
        ),
        v2_db=db,
    )

    row = await (await db.execute('SELECT category_id FROM vendor WHERE id = ?', ('ven-cloud',))).fetchone()
    audit = await (await db.execute(
        "SELECT before_json, after_json, reason FROM audit_log WHERE entity_type = 'vendor' AND entity_id = ?",
        ('ven-cloud',),
    )).fetchone()
    assert row['category_id'] == 'cat-cloud'
    assert result.updated is True
    assert result.category_id == 'cat-cloud'
    assert result.datev_konto == '6815'
    assert json.loads(audit['before_json'])['category_id'] == 'cat-open'
    after_json = json.loads(audit['after_json'])
    assert after_json['category_id'] == 'cat-cloud'
    assert 'datev_konto' not in after_json
    assert 'datev_konto_name' not in after_json
    assert 'ustva_kz' not in after_json
    assert 'keine Konto-, BU-Schluessel- oder Steuer-KZ-Erzeugung' in audit['reason']
    await db.close()


@pytest.mark.asyncio
async def test_kontierungsentscheidung_blocks_stale_preview_and_missing_mapping():
    db = await _setup_db()

    with pytest.raises(ValueError, match='seit der Vorschau geaendert'):
        await apply_vorsteuer_kontierungsentscheidung(
            db,
            vendor_id='ven-cloud',
            category_id='cat-cloud',
            expected_previous_category_id=None,
            expected_datev_konto='6815',
            confirmed=True,
        )
    await db.rollback()

    with pytest.raises(ValueError, match='kein aktives Default-SKR04-Mapping'):
        await apply_vorsteuer_kontierungsentscheidung(
            db,
            vendor_id='ven-empty',
            category_id='cat-no-map',
            expected_previous_category_id=None,
            expected_datev_konto='6815',
            confirmed=True,
        )

    row = await (await db.execute('SELECT category_id FROM vendor WHERE id = ?', ('ven-cloud',))).fetchone()
    audits = await (await db.execute('SELECT COUNT(*) AS n FROM audit_log')).fetchone()
    assert row['category_id'] == 'cat-open'
    assert audits['n'] == 0
    await db.close()


@pytest.mark.asyncio
async def test_kontierungsentscheidung_blocks_account_mismatch():
    db = await _setup_db()

    with pytest.raises(ValueError, match='passt nicht mehr'):
        await apply_vorsteuer_kontierungsentscheidung(
            db,
            vendor_id='ven-cloud',
            category_id='cat-cloud',
            expected_previous_category_id='cat-open',
            expected_datev_konto='9999',
            confirmed=True,
        )

    row = await (await db.execute('SELECT category_id FROM vendor WHERE id = ?', ('ven-cloud',))).fetchone()
    assert row['category_id'] == 'cat-open'
    await db.close()


@pytest.mark.asyncio
async def test_kontierungsentscheidung_route_rolls_back_when_audit_fails():
    db = await _setup_db()
    await db.execute('DROP TABLE audit_log')
    await db.commit()

    with pytest.raises(HTTPException) as exc:
        await apply_vorsteuer_kontierungsentscheidung_route(
            body=VorsteuerKontierungsentscheidungApplyRequest(
                confirmed=True,
                vendor_id='ven-cloud',
                category_id='cat-cloud',
                expected_previous_category_id='cat-open',
                expected_datev_konto='6815',
            ),
            v2_db=db,
        )

    row = await (await db.execute('SELECT category_id FROM vendor WHERE id = ?', ('ven-cloud',))).fetchone()
    assert exc.value.status_code == 500
    assert row['category_id'] == 'cat-open'
    await db.close()
