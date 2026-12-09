from pathlib import Path

import aiosqlite
import pytest

from app.core.database import _execute_migration_statement, _parse_sql_statements
from app.repositories.datev_assignment_repo import (
    DatevAssignmentRunInput,
    DatevAssignmentSourceFileInput,
    create_datev_assignment_run,
    fetch_datev_assignment_run,
    list_datev_assignment_runs,
)

_MIGRATION = Path(__file__).resolve().parents[1] / 'migrations' / '083_document_datev_assignment.sql'
_SUGGESTED_STATUS_MIGRATION = Path(__file__).resolve().parents[1] / 'migrations' / '085_document_datev_assignment_suggested_status.sql'
_FEEDBACK_INTEGRITY_MIGRATION = Path(__file__).resolve().parents[1] / 'migrations' / '086_document_datev_assignment_feedback_integrity.sql'


async def _setup_db() -> aiosqlite.Connection:
    db = await aiosqlite.connect(':memory:')
    db.row_factory = aiosqlite.Row
    await db.execute('PRAGMA foreign_keys = ON')
    await db.executescript(_MIGRATION.read_text(encoding='utf-8'))
    await db.executescript(_SUGGESTED_STATUS_MIGRATION.read_text(encoding='utf-8'))
    await db.executescript(_FEEDBACK_INTEGRITY_MIGRATION.read_text(encoding='utf-8'))
    await db.commit()
    return db


@pytest.mark.asyncio
async def test_datev_assignment_migration_is_idempotent():
    db = await aiosqlite.connect(':memory:')
    db.row_factory = aiosqlite.Row
    await db.execute('PRAGMA foreign_keys = ON')

    statements = (
        _parse_sql_statements(_MIGRATION.read_text(encoding='utf-8'))
        + _parse_sql_statements(_SUGGESTED_STATUS_MIGRATION.read_text(encoding='utf-8'))
        + _parse_sql_statements(_FEEDBACK_INTEGRITY_MIGRATION.read_text(encoding='utf-8'))
    )
    for _ in range(2):
        for statement in statements:
            await _execute_migration_statement(db, statement)

    tables = await (await db.execute(
        """
        SELECT name
        FROM sqlite_master
        WHERE type = 'table' AND name LIKE 'document_datev_assignment_%'
        ORDER BY name
        """
    )).fetchall()
    assert [row['name'] for row in tables] == [
        'document_datev_assignment_bank_row',
        'document_datev_assignment_feedback',
        'document_datev_assignment_receipt_row',
        'document_datev_assignment_run',
        'document_datev_assignment_source_file',
        'document_datev_assignment_work_item',
    ]
    await db.close()


@pytest.mark.asyncio
async def test_datev_assignment_feedback_integrity_migration_keeps_latest_insert_on_timestamp_tie():
    db = await aiosqlite.connect(':memory:')
    db.row_factory = aiosqlite.Row
    await db.execute('PRAGMA foreign_keys = ON')
    await db.executescript(_MIGRATION.read_text(encoding='utf-8'))
    await db.executescript(_SUGGESTED_STATUS_MIGRATION.read_text(encoding='utf-8'))
    await db.execute("INSERT INTO document_datev_assignment_run (id) VALUES ('run-1')")
    await db.execute(
        """
        INSERT INTO document_datev_assignment_work_item (
            id, run_id, status, confidence
        ) VALUES ('item-1', 'run-1', 'pruefen', 0)
        """
    )
    await db.execute(
        """
        INSERT INTO document_datev_assignment_feedback (
            id, run_id, work_item_id, feedback_status, note, created_at, updated_at
        ) VALUES ('fb-old', 'run-1', 'item-1', 'offen', 'Alt', '2026-06-26 10:00:00', '2026-06-26 10:00:00')
        """
    )
    await db.execute(
        """
        INSERT INTO document_datev_assignment_feedback (
            id, run_id, work_item_id, feedback_status, note, created_at, updated_at
        ) VALUES ('fb-new', 'run-1', 'item-1', 'erledigt', 'Neu', '2026-06-26 10:00:00', '2026-06-26 10:00:00')
        """
    )

    for statement in _parse_sql_statements(_FEEDBACK_INTEGRITY_MIGRATION.read_text(encoding='utf-8')):
        await _execute_migration_statement(db, statement)

    rows = await (await db.execute(
        """
        SELECT id, feedback_status, note
        FROM document_datev_assignment_feedback
        WHERE work_item_id = 'item-1'
        """
    )).fetchall()

    assert [(row['id'], row['feedback_status'], row['note']) for row in rows] == [('fb-new', 'erledigt', 'Neu')]
    await db.close()


@pytest.mark.asyncio
async def test_create_and_fetch_datev_assignment_run_with_source_files():
    db = await _setup_db()

    detail = await create_datev_assignment_run(
        db,
        DatevAssignmentRunInput(
            title='DATEV Juni 2026',
            period_start='2026-06-01',
            period_end='2026-06-30',
            note='Arbeitsliste, keine Buchung.',
            source_files=(
                DatevAssignmentSourceFileInput(
                    role='bank',
                    filename='kontobewegungen.csv',
                    file_sha256='a' * 64,
                    size_bytes=1200,
                ),
                DatevAssignmentSourceFileInput(
                    role='receipts',
                    filename='belege.csv',
                    file_sha256='b' * 64,
                    size_bytes=2400,
                ),
            ),
        ),
    )
    await db.commit()

    fetched = await fetch_datev_assignment_run(db, detail.run.id)
    runs = await list_datev_assignment_runs(db)

    assert fetched is not None
    assert fetched.run.title == 'DATEV Juni 2026'
    assert fetched.run.status == 'draft'
    assert fetched.run.source_file_count == 2
    assert fetched.run.bank_row_count == 0
    assert fetched.run.receipt_row_count == 0
    assert fetched.run.work_item_count == 0
    assert [item.role for item in fetched.source_files] == ['bank', 'receipts']
    assert runs[0].id == detail.run.id
    await db.close()


@pytest.mark.asyncio
async def test_create_datev_assignment_run_rejects_duplicate_file_roles():
    db = await _setup_db()

    with pytest.raises(ValueError, match='Rolle nur einmal'):
        await create_datev_assignment_run(
            db,
            DatevAssignmentRunInput(
                source_files=(
                    DatevAssignmentSourceFileInput(role='bank', filename='a.csv'),
                    DatevAssignmentSourceFileInput(role='bank', filename='b.csv'),
                ),
            ),
        )

    await db.close()


@pytest.mark.asyncio
async def test_datev_assignment_cascade_stays_inside_assignment_tables():
    db = await _setup_db()
    detail = await create_datev_assignment_run(
        db,
        DatevAssignmentRunInput(
            source_files=(DatevAssignmentSourceFileInput(role='bank', filename='bank.csv'),),
        ),
    )
    await db.commit()

    await db.execute('DELETE FROM document_datev_assignment_run WHERE id = ?', (detail.run.id,))
    await db.commit()

    source_count = await (await db.execute('SELECT COUNT(*) AS n FROM document_datev_assignment_source_file')).fetchone()
    assert source_count['n'] == 0
    await db.close()
