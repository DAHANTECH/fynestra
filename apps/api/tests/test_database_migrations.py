import sqlite3

import aiosqlite
import pytest

from app.core.database import _execute_migration_statement


@pytest.mark.asyncio
async def test_add_column_duplicate_is_idempotent_when_column_exists(tmp_path):
    db_path = tmp_path / 'migration.db'
    async with aiosqlite.connect(db_path) as db:
        await db.execute('CREATE TABLE customer (id TEXT PRIMARY KEY, phone TEXT)')
        await db.commit()

        await _execute_migration_statement(
            db,
            """-- Kontaktfelder können bereits vor der Migration existieren.
ALTER TABLE customer ADD COLUMN phone TEXT;""",
        )

        async with db.execute('PRAGMA table_info(customer)') as cur:
            columns = [row[1] for row in await cur.fetchall()]
        assert columns == ['id', 'phone']


@pytest.mark.asyncio
async def test_non_idempotent_migration_error_still_raises(tmp_path):
    db_path = tmp_path / 'migration.db'
    async with aiosqlite.connect(db_path) as db:
        with pytest.raises(sqlite3.OperationalError):
            await _execute_migration_statement(db, 'ALTER TABLE missing ADD COLUMN phone TEXT;')


@pytest.mark.asyncio
@pytest.mark.parametrize('alter_name', [None, '015_account_muster_full.sql', '015_account_muster_other.sql'])
async def test_migration_015_erkennt_nur_passende_altnamen(tmp_path, monkeypatch, alter_name):
    from pathlib import Path
    from app.core import database
    migration = Path(__file__).parents[1] / 'migrations' / '015_account_full.sql'
    (tmp_path / migration.name).write_bytes(migration.read_bytes())
    monkeypatch.setattr(database, '_MIGRATIONS_DIR', tmp_path)
    async with aiosqlite.connect(':memory:') as db:
        await db.executescript("""
            CREATE TABLE account (id TEXT PRIMARY KEY, account_number TEXT, name TEXT,
                                  type TEXT, skr_variant TEXT, is_active INTEGER);
            CREATE TABLE _migrations (name TEXT PRIMARY KEY, applied_at TEXT);
        """)
        if alter_name:
            await db.execute('INSERT INTO _migrations VALUES (?, NULL)', (alter_name,))
        await db.commit()
        await database._run_migrations(db)
        rows = await (await db.execute('SELECT id FROM account')).fetchall()
        assert bool(rows) == (alter_name != '015_account_muster_full.sql')
        await database._run_migrations(db)
        assert await (await db.execute('SELECT id FROM account')).fetchall() == rows


@pytest.mark.parametrize('name, erwartet', [
    ('015_account_full.sql', '015_account_*_full.sql'),
    ('057_entfernt.sql', '057_*'),
    ('058_beliebig.sql', '058_beliebig.sql'),
])
def test_migration_alias_glob(name, erwartet):
    from app.core.database import _migration_alias_glob
    assert _migration_alias_glob(name) == erwartet


@pytest.mark.asyncio
@pytest.mark.parametrize('alter_name', [None, '057_alter_name.sql'])
async def test_umbenannte_noop_migration_läuft_nur_ohne_altnamen(tmp_path, monkeypatch, alter_name):
    from app.core import database
    (tmp_path / '057_entfernt.sql').write_text('SELECT 1;', encoding='utf-8')
    monkeypatch.setattr(database, '_MIGRATIONS_DIR', tmp_path)
    async with aiosqlite.connect(':memory:') as db:
        await db.execute('CREATE TABLE _migrations (name TEXT PRIMARY KEY, applied_at TEXT)')
        if alter_name:
            await db.execute('INSERT INTO _migrations VALUES (?, NULL)', (alter_name,))
        await db.commit()
        await database._run_migrations(db)
        namen = {r[0] for r in await (await db.execute('SELECT name FROM _migrations')).fetchall()}
        assert ('057_entfernt.sql' in namen) == (alter_name is None)
