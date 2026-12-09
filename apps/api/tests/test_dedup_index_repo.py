"""Tests fuer dedup_index_repo (Migration 083): SHA vor semantischem Treffer, Idempotenz, Reprocess."""
from pathlib import Path

import aiosqlite
import pytest

from app.repositories import dedup_index_repo as repo

_MIGRATION = Path(__file__).resolve().parents[1] / 'migrations' / '084_dedup_index.sql'


async def _db() -> aiosqlite.Connection:
    db = await aiosqlite.connect(':memory:')
    await db.executescript(_MIGRATION.read_text(encoding='utf-8'))
    await db.commit()
    return db


@pytest.mark.asyncio
async def test_record_und_sha_treffer():
    db = await _db()
    try:
        created = await repo.record(db, source_sha256='aaa', semantic_key='7001|10,00EUR',
                                    dedup_source='backfill', source_ref='f.pdf')
        assert created is True
        kind, row = await repo.find_duplicate(db, source_sha256='aaa', semantic_key=None)
        assert kind == 'sha'
        assert row['source_ref'] == 'f.pdf'
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_sha_hat_vorrang_vor_semantic():
    db = await _db()
    try:
        await repo.record(db, source_sha256='aaa', semantic_key='7001|10,00EUR',
                          dedup_source='backfill', source_ref='a.pdf')
        kind, _ = await repo.find_duplicate(db, source_sha256='aaa', semantic_key='7001|10,00EUR')
        assert kind == 'sha'
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_semantic_treffer_bei_anderem_sha():
    db = await _db()
    try:
        await repo.record(db, source_sha256='aaa', semantic_key='7001|10,00EUR',
                          dedup_source='backfill', source_ref='a.pdf')
        # andere Bytes (re-gerendert), gleicher Zweitschluessel
        kind, row = await repo.find_duplicate(db, source_sha256='zzz', semantic_key='7001|10,00EUR')
        assert kind == 'semantic'
        assert row['source_ref'] == 'a.pdf'
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_kein_treffer_und_null_semkey_wird_ignoriert():
    db = await _db()
    try:
        await repo.record(db, source_sha256='aaa', semantic_key=None,
                          dedup_source='backfill', source_ref='a.pdf')
        # NULL-Key darf NICHT gegen die NULL-Zeile matchen.
        kind, row = await repo.find_duplicate(db, source_sha256='zzz', semantic_key=None)
        assert kind is None and row is None
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_record_idempotent_auf_sha():
    db = await _db()
    try:
        assert await repo.record(db, source_sha256='aaa', dedup_source='backfill', source_ref='a.pdf') is True
        # zweiter Lauf, gleicher SHA -> keine neue Zeile
        assert await repo.record(db, source_sha256='aaa', dedup_source='backfill', source_ref='a.pdf') is False
        cnt = await (await db.execute('SELECT COUNT(*) FROM dedup_index')).fetchone()
        assert cnt[0] == 1
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_remove_by_source_ref_koppelt_reprocess():
    db = await _db()
    try:
        await repo.record(db, source_sha256='aaa', dedup_source='gmail_import', source_ref='<mid>:0')
        removed = await repo.remove_by_source_ref(db, '<mid>:0')
        assert removed == 1
        kind, _ = await repo.find_duplicate(db, source_sha256='aaa')
        assert kind is None  # re-upload nicht mehr blockiert
    finally:
        await db.close()


# --- F3: Migration 089 (CHECK um 'local_receipt_import' erweitert, Tabellen-Rebuild) ---
import sqlite3 as _sqlite3  # noqa: E402

_MIGRATION_089 = Path(__file__).resolve().parents[1] / 'migrations' / '089_dedup_index_local_receipt_import.sql'


async def _db_089() -> aiosqlite.Connection:
    db = await aiosqlite.connect(':memory:')
    await db.executescript(_MIGRATION.read_text(encoding='utf-8'))         # 084 create
    await db.commit()
    return db


@pytest.mark.asyncio
async def test_089_erlaubt_local_receipt_import_und_erhaelt_daten():
    db = await _db_089()
    try:
        # Bestandszeile aus der 084-Aera (vor dem Rebuild)
        await repo.record(db, source_sha256='alt', semantic_key='7001|10,00EUR',
                          dedup_source='backfill', source_ref='alt.pdf')
        # Migration 089 (Rebuild) anwenden
        await db.executescript(_MIGRATION_089.read_text(encoding='utf-8'))
        await db.commit()
        # Bestandsdaten ueberleben den Rebuild
        kind, row = await repo.find_duplicate(db, source_sha256='alt', semantic_key=None)
        assert kind == 'sha'
        assert row['source_ref'] == 'alt.pdf'
        assert row['dedup_source'] == 'backfill'
        # neuer Wert ist jetzt erlaubt
        created = await repo.record(db, source_sha256='neu', dedup_source='local_receipt_import',
                                    source_ref='receipt-1')
        assert created is True
        kind2, _ = await repo.find_duplicate(db, source_sha256='neu', semantic_key=None)
        assert kind2 == 'sha'
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_089_lehnt_unbekannte_dedup_source_weiter_ab():
    db = await _db_089()
    try:
        await db.executescript(_MIGRATION_089.read_text(encoding='utf-8'))
        await db.commit()
        with pytest.raises(_sqlite3.IntegrityError):
            await db.execute(
                "INSERT INTO dedup_index (id, source_sha256, dedup_source) VALUES ('x', 's', 'bogus')")
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_record_commit_false_schreibt_aber_committet_nicht():
    db = await _db_089()
    try:
        await db.executescript(_MIGRATION_089.read_text(encoding='utf-8'))
        await db.commit()
        # commit=False -> Zeile ist in DERSELBEN Connection sichtbar, aber nicht committed
        created = await repo.record(db, source_sha256='tx', dedup_source='local_receipt_import',
                                    source_ref='r', commit=False)
        assert created is True
        kind, _ = await repo.find_duplicate(db, source_sha256='tx', semantic_key=None)
        assert kind == 'sha'
        await db.rollback()   # ohne commit muss ein Rollback die Zeile entfernen
        kind2, _ = await repo.find_duplicate(db, source_sha256='tx', semantic_key=None)
        assert kind2 is None
    finally:
        await db.close()
