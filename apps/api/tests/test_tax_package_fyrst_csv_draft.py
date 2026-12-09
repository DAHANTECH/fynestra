import hashlib
import io
import json
from typing import Optional

import aiosqlite
import pytest
from starlette.datastructures import UploadFile

from app.api.routes.tax_package import (
    FyrstImportDraftCommitRequest,
    FyrstReceiptTaskBulkCancelRequest,
    FyrstIgnoreRequest,
    FyrstMatchRequest,
    FyrstReceiptTaskCancelRequest,
    FyrstReceiptLinkRequest,
    FyrstReceiptTaskReopenRequest,
    FyrstReceiptTaskRequest,
    FyrstUndoRequest,
    bulk_cancel_fyrst_receipt_tasks_route,
    cancel_fyrst_receipt_task_route,
    commit_fyrst_csv_draft,
    create_fyrst_csv_draft,
    create_fyrst_receipt_task_route,
    ignore_fyrst_booking_route,
    list_fyrst_matching_review,
    list_fyrst_receipt_tasks_route,
    link_fyrst_receipt_route,
    match_fyrst_booking,
    reopen_fyrst_receipt_task_route,
    undo_fyrst_booking_route,
)
from app.repositories.tax_package_import_repo import commit_fyrst_import_draft
from app.repositories.tax_package_matching_repo import match_fyrst_booking_to_expense
from app.services.steuerpaket_native.beleg_matcher import ST_BELEG_VERKNUEPFT, build_live_matcher_preview


async def _setup_db() -> aiosqlite.Connection:
    db = await aiosqlite.connect(':memory:')
    db.row_factory = aiosqlite.Row
    await db.executescript(
        """
        CREATE TABLE bank_transaction (
          id TEXT PRIMARY KEY,
          date TEXT,
          month INTEGER,
          year INTEGER,
          counterparty TEXT NOT NULL DEFAULT '',
          purpose TEXT NOT NULL DEFAULT '',
          amount REAL,
          vendor_id TEXT,
          expense_id TEXT,
          status TEXT NOT NULL DEFAULT 'unmatched',
          source_file TEXT NOT NULL DEFAULT '',
          import_key TEXT UNIQUE,
          direction TEXT CHECK (direction IS NULL OR direction IN ('inflow', 'outflow')),
          created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        CREATE TABLE category (
          id TEXT PRIMARY KEY,
          name TEXT NOT NULL,
          cost_type TEXT NOT NULL
        );
        CREATE TABLE vendor (
          id TEXT PRIMARY KEY,
          name TEXT NOT NULL,
          category_id TEXT,
          status TEXT NOT NULL DEFAULT 'active'
        );
        CREATE TABLE expense (
          id TEXT PRIMARY KEY,
          vendor_id TEXT,
          category_id TEXT,
          amount_netto REAL NOT NULL DEFAULT 0,
          vat_rate REAL NOT NULL DEFAULT 0.19,
          date TEXT,
          month INTEGER,
          year INTEGER,
          receipt_id TEXT,
          notes TEXT,
          import_key TEXT UNIQUE
        );
        CREATE TABLE receipt (
          id TEXT PRIMARY KEY,
          vendor_id TEXT,
          document_type TEXT,
          file_path TEXT,
          mime_type TEXT,
          invoice_number TEXT,
          document_date TEXT,
          gross_amount REAL,
          vat_amount REAL,
          file_sha256 TEXT,
          source_external_id TEXT,
          status TEXT NOT NULL DEFAULT 'pending',
          notes TEXT,
          created_at TEXT NOT NULL DEFAULT (datetime('now')),
          updated_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        CREATE UNIQUE INDEX idx_receipt_file_sha256_unique
          ON receipt(file_sha256)
          WHERE file_sha256 IS NOT NULL;
        CREATE UNIQUE INDEX idx_receipt_source_external_id_unique
          ON receipt(source_external_id)
          WHERE source_external_id IS NOT NULL;
        CREATE TABLE document_upload_event (
          id TEXT PRIMARY KEY,
          kind TEXT NOT NULL CHECK (kind IN ('fyrst_csv_upload', 'receipt_inbox_upload')),
          source TEXT NOT NULL CHECK (source IN ('fyrst_csv', 'receipt_inbox', 'google_drive_import')),
          filename TEXT,
          file_sha256 TEXT,
          document_type TEXT,
          period_start TEXT,
          period_end TEXT,
          scan_path TEXT,
          item_count INTEGER NOT NULL DEFAULT 0,
          created_count INTEGER NOT NULL DEFAULT 0,
          duplicate_count INTEGER NOT NULL DEFAULT 0,
          rejected_count INTEGER NOT NULL DEFAULT 0,
          occurred_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        CREATE TABLE receipt_task (
          id TEXT PRIMARY KEY,
          source TEXT NOT NULL,
          bank_transaction_id TEXT,
          expense_id TEXT NOT NULL,
          vendor_id TEXT,
          status TEXT NOT NULL DEFAULT 'open',
          note TEXT,
          resolved_receipt_id TEXT,
          created_at TEXT NOT NULL DEFAULT (datetime('now')),
          resolved_at TEXT,
          closed_at TEXT,
          cancel_reason TEXT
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
        CREATE TABLE tax_package_import_draft (
          id TEXT PRIMARY KEY,
          source TEXT NOT NULL CHECK (source IN ('fyrst_csv')),
          filename TEXT NOT NULL,
          file_sha256 TEXT NOT NULL,
          target_year INTEGER,
          format TEXT NOT NULL CHECK (format IN ('fyrst_raw', 'fyrst_categorized', 'datev_kontobewegungen')),
          status TEXT NOT NULL CHECK (status IN ('validated', 'has_errors', 'invalid')),
          row_count INTEGER NOT NULL DEFAULT 0,
          valid_count INTEGER NOT NULL DEFAULT 0,
          importable_count INTEGER NOT NULL DEFAULT 0,
          duplicate_count INTEGER NOT NULL DEFAULT 0,
          error_count INTEGER NOT NULL DEFAULT 0,
          total_inflow REAL NOT NULL DEFAULT 0,
          total_outflow REAL NOT NULL DEFAULT 0,
          covered_months_json TEXT NOT NULL DEFAULT '[]',
          missing_months_json TEXT NOT NULL DEFAULT '[]',
          out_of_year_count INTEGER NOT NULL DEFAULT 0,
          committed_at TEXT,
          committed_count INTEGER NOT NULL DEFAULT 0,
          commit_status TEXT CHECK (commit_status IS NULL OR commit_status IN ('committed', 'partial', 'noop')),
          storage_target TEXT,
          storage_status TEXT,
          drive_file_id TEXT,
          drive_file_url TEXT,
          local_path TEXT,
          storage_message TEXT,
          created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        CREATE TABLE service_credential (
          service TEXT PRIMARY KEY,
          encrypted_key TEXT NOT NULL,
          status TEXT NOT NULL DEFAULT 'untested',
          last_tested_at TEXT,
          last_message TEXT,
          created_at TEXT NOT NULL DEFAULT (datetime('now')),
          updated_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        CREATE TABLE tax_package_import_draft_row (
          id TEXT PRIMARY KEY,
          draft_id TEXT NOT NULL REFERENCES tax_package_import_draft(id) ON DELETE CASCADE,
          row_no INTEGER NOT NULL,
          row_status TEXT NOT NULL CHECK (row_status IN ('valid', 'error')),
          duplicate_scope TEXT NOT NULL DEFAULT 'none'
            CHECK (duplicate_scope IN ('none', 'existing_booking', 'existing_draft', 'batch', 'out_of_year', 'not_applicable')),
          booking_date TEXT,
          year INTEGER,
          month INTEGER,
          direction TEXT CHECK (direction IS NULL OR direction IN ('inflow', 'outflow')),
          counterparty TEXT NOT NULL DEFAULT '',
          purpose TEXT NOT NULL DEFAULT '',
          amount REAL,
          import_key TEXT,
          row_hash TEXT,
          error_message TEXT,
          committed_bank_transaction_id TEXT,
          committed_at TEXT,
          created_at TEXT NOT NULL DEFAULT (datetime('now')),
          UNIQUE(draft_id, row_no)
        );
        """
    )
    await db.commit()
    return db


def _upload(name: str, content: str) -> UploadFile:
    return UploadFile(filename=name, file=io.BytesIO(content.encode('utf-8')))


def _legacy_import_key(
    booking_date: str,
    amount: float,
    counterparty: str,
    purpose: str,
    direction: str = 'outflow',
) -> str:
    stable = f'{booking_date}::{direction}::{amount}::{counterparty[:60]}::{purpose[:80]}'
    return 'bk::' + hashlib.sha1(stable.encode('utf-8')).hexdigest()[:16]


@pytest.mark.asyncio
async def test_fyrst_csv_upload_creates_draft_with_coverage_duplicates_and_no_real_bookings():
    db = await _setup_db()
    csv = """Export
Buchungstag;Begünstigter / Auftraggeber;Verwendungszweck;Soll;Haben
10.01.2026;ACME GmbH;Hosting Januar;12,34;
11.01.2026;Kunde Beispiel;Rechnung 1001;;100,00
10.01.2026;ACME GmbH;Hosting Januar;12,34;
xx.01.2026;Fehler AG;Kaputte Zeile;5,00;
"""

    result = await create_fyrst_csv_draft(
        year=2026,
        file=_upload('FYRST_Kontoauszug_2026-01.csv', csv),
        v2_db=db,
    )

    assert result.draft.format == 'fyrst_raw'
    assert result.draft.status == 'has_errors'
    assert result.draft.row_count == 4
    assert result.draft.valid_count == 3
    assert result.draft.importable_count == 2
    assert result.draft.duplicate_count == 1
    assert result.draft.error_count == 1
    assert result.draft.covered_months == [1]
    assert result.draft.missing_months == [2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12]
    assert result.draft.total_inflow == 100.0
    assert result.draft.total_outflow == 12.34
    assert result.note.startswith('Entwurf gespeichert')
    assert any(row.duplicate_scope == 'batch' for row in result.preview_rows)
    assert any(row.row_status == 'error' and row.error_message for row in result.preview_rows)

    draft_count = await (await db.execute('SELECT COUNT(*) AS n FROM tax_package_import_draft')).fetchone()
    row_count = await (await db.execute('SELECT COUNT(*) AS n FROM tax_package_import_draft_row')).fetchone()
    bank_count = await (await db.execute('SELECT COUNT(*) AS n FROM bank_transaction')).fetchone()
    expense_count = await (await db.execute('SELECT COUNT(*) AS n FROM expense')).fetchone()
    audit_count = await (await db.execute('SELECT COUNT(*) AS n FROM audit_log')).fetchone()
    assert draft_count['n'] == 1
    assert row_count['n'] == 4
    assert bank_count['n'] == 0
    assert expense_count['n'] == 0
    assert audit_count['n'] == 1

    await db.close()


@pytest.mark.asyncio
async def test_datev_kontobewegungen_upload_and_commit_creates_bank_transactions():
    db = await _setup_db()
    csv = """Automat;Sammlerauflösung;Buchungsdatum;Valutadatum;Empfängername/Auftraggeber;IBAN/Kontonummer;BIC/BLZ;Verwendungszweck;Betrag in EUR;Notiz;Anzahl Belege;Geprüft
Nein;Nein;19.06.2026;19.06.2026;Finanzamt Musterstadt;DE09000000000000000001;BELADEBEXXX;StNr 12/345/67890 QI 2026 Umsatzsteuer-Vorauszahlung;-1.200,00;;0;Ja
Nein;Nein;20.06.2026;20.06.2026;Kunde Beispiel GmbH;DE89370400440532013000;TESTDEFFXXX;Rechnung 2026-1001;2.499,00;;0;Ja
Nein;Nein;19.06.2026;19.06.2026;Finanzamt Musterstadt;DE09000000000000000001;BELADEBEXXX;StNr 12/345/67890 QI 2026 Umsatzsteuer-Vorauszahlung;-1.200,00;Notiz darf keine zweite Buchung erzwingen;0;Ja
"""

    draft = await create_fyrst_csv_draft(
        year=2026,
        file=_upload('kontobewegungen_export.csv', csv),
        v2_db=db,
    )

    assert draft.draft.format == 'datev_kontobewegungen'
    assert draft.draft.status == 'has_errors'
    assert draft.draft.row_count == 3
    assert draft.draft.valid_count == 3
    assert draft.draft.importable_count == 2
    assert draft.draft.duplicate_count == 1
    assert draft.draft.covered_months == [6]
    assert draft.draft.total_inflow == 2499.0
    assert draft.draft.total_outflow == 1200.00
    assert any(row.duplicate_scope == 'batch' for row in draft.preview_rows)
    await db.commit()

    committed = await commit_fyrst_csv_draft(
        draft_id=draft.draft.id,
        body=FyrstImportDraftCommitRequest(confirmed=True),
        v2_db=db,
    )

    assert committed.status == 'partial'
    assert committed.inserted_count == 2
    assert all(item.startswith('bt-datev-') for item in committed.bank_transaction_ids)

    rows = await (await db.execute(
        """
        SELECT id, date, month, year, counterparty, purpose, amount, direction, status, source_file
        FROM bank_transaction
        ORDER BY direction, amount
        """
    )).fetchall()
    assert len(rows) == 2
    outflow = next(row for row in rows if row['direction'] == 'outflow')
    inflow = next(row for row in rows if row['direction'] == 'inflow')
    assert outflow['date'] == '2026-06-19'
    assert outflow['amount'] == 1200.00
    assert outflow['counterparty'] == 'Finanzamt Musterstadt'
    assert outflow['purpose'] == 'StNr 12/345/67890 QI 2026 Umsatzsteuer-Vorauszahlung'
    assert outflow['status'] == 'unmatched'
    assert outflow['source_file'] == 'kontobewegungen_export.csv'
    assert inflow['amount'] == 2499.0
    assert inflow['counterparty'] == 'Kunde Beispiel GmbH'

    await db.close()


@pytest.mark.asyncio
async def test_reuploading_same_fyrst_csv_draft_does_not_block_retry():
    db = await _setup_db()
    csv = """Export
Buchungstag;Begünstigter / Auftraggeber;Verwendungszweck;Soll;Haben
10.01.2026;ACME GmbH;Hosting Januar;12,34;
11.01.2026;Kunde Beispiel;Rechnung 1001;;100,00
10.01.2026;ACME GmbH;Hosting Januar;12,34;
"""

    first = await create_fyrst_csv_draft(
        year=2026,
        file=_upload('FYRST_Kontoauszug_2026-01.csv', csv),
        v2_db=db,
    )
    second = await create_fyrst_csv_draft(
        year=2026,
        file=_upload('FYRST_Kontoauszug_2026-01.csv', csv),
        v2_db=db,
    )

    assert first.draft.importable_count == 2
    assert second.draft.importable_count == 2
    assert second.draft.duplicate_count == 1
    assert all(row.duplicate_scope != 'existing_draft' for row in second.preview_rows)
    draft_count = await (await db.execute('SELECT COUNT(*) AS n FROM tax_package_import_draft')).fetchone()
    assert draft_count['n'] == 2

    await db.close()


@pytest.mark.asyncio
async def test_existing_expense_import_key_blocks_fyrst_row_as_existing_booking():
    db = await _setup_db()
    csv = """Export
Buchungstag;Begünstigter / Auftraggeber;Verwendungszweck;Soll;Haben
10.01.2026;ACME GmbH;Hosting Januar;12,34;
"""
    await db.execute(
        'INSERT INTO expense (id, import_key) VALUES (?, ?)',
        ('exp-existing', _legacy_import_key('2026-01-10', 12.34, 'ACME GmbH', 'Hosting Januar')),
    )
    await db.commit()

    result = await create_fyrst_csv_draft(
        year=2026,
        file=_upload('FYRST_Kontoauszug_2026-01.csv', csv),
        v2_db=db,
    )

    assert result.draft.status == 'invalid'
    assert result.draft.importable_count == 0
    assert result.draft.duplicate_count == 1
    assert result.preview_rows[0].duplicate_scope == 'existing_booking'

    await db.close()


@pytest.mark.asyncio
async def test_existing_bank_transaction_import_key_blocks_fyrst_row_as_existing_booking():
    db = await _setup_db()
    csv = """Export
Buchungstag;Begünstigter / Auftraggeber;Verwendungszweck;Soll;Haben
10.01.2026;ACME GmbH;Hosting Januar;12,34;
"""
    await db.execute(
        'INSERT INTO bank_transaction (id, import_key) VALUES (?, ?)',
        ('bt-existing', _legacy_import_key('2026-01-10', 12.34, 'ACME GmbH', 'Hosting Januar')),
    )
    await db.commit()

    result = await create_fyrst_csv_draft(
        year=2026,
        file=_upload('FYRST_Kontoauszug_2026-01.csv', csv),
        v2_db=db,
    )

    assert result.draft.status == 'invalid'
    assert result.draft.importable_count == 0
    assert result.draft.duplicate_count == 1
    assert result.preview_rows[0].duplicate_scope == 'existing_booking'

    await db.close()


@pytest.mark.asyncio
async def test_out_of_year_rows_are_previewed_as_excluded_not_new_ok():
    db = await _setup_db()
    csv = """Export
Buchungstag;Begünstigter / Auftraggeber;Verwendungszweck;Soll;Haben
10.12.2025;ACME GmbH;Hosting Dezember;12,34;
"""

    result = await create_fyrst_csv_draft(
        year=2026,
        file=_upload('FYRST_Kontoauszug_2025-12.csv', csv),
        v2_db=db,
    )

    assert result.draft.status == 'invalid'
    assert result.draft.importable_count == 0
    assert result.draft.duplicate_count == 0
    assert result.draft.error_count == 0
    assert result.draft.out_of_year_count == 1
    assert result.preview_rows[0].row_status == 'valid'
    assert result.preview_rows[0].duplicate_scope == 'out_of_year'
    assert result.preview_rows[0].error_message == 'Ausserhalb Zieljahr 2026.'

    await db.close()


@pytest.mark.asyncio
async def test_fyrst_csv_upload_accepts_quoted_multiline_fields():
    db = await _setup_db()
    csv = 'Export\nBuchungstag;Begünstigter / Auftraggeber;Verwendungszweck;Soll;Haben\n10.02.2026;ACME GmbH;"Hosting\nFebruar";12,34;\n'

    result = await create_fyrst_csv_draft(
        year=2026,
        file=_upload('FYRST_Kontoauszug_2026-02.csv', csv),
        v2_db=db,
    )

    assert result.draft.status == 'validated'
    assert result.draft.importable_count == 1
    assert result.draft.covered_months == [2]
    assert 'Hosting\nFebruar' == result.preview_rows[0].purpose

    await db.close()


@pytest.mark.asyncio
async def test_confirmed_fyrst_draft_commit_writes_only_importable_bank_transactions():
    db = await _setup_db()
    csv = """Export
Buchungstag;Begünstigter / Auftraggeber;Verwendungszweck;Soll;Haben
10.01.2026;ACME GmbH;Hosting Januar;12,34;
11.01.2026;Kunde Beispiel;Rechnung 1001;;100,00
10.01.2026;ACME GmbH;Hosting Januar;12,34;
xx.01.2026;Fehler AG;Kaputte Zeile;5,00;
"""
    draft = await create_fyrst_csv_draft(
        year=2026,
        file=_upload('FYRST_Kontoauszug_2026-01.csv', csv),
        v2_db=db,
    )
    await db.commit()

    result = await commit_fyrst_csv_draft(
        draft_id=draft.draft.id,
        body=FyrstImportDraftCommitRequest(confirmed=True),
        v2_db=db,
    )

    assert result.status == 'partial'
    assert result.inserted_count == 2
    assert result.skipped_not_importable_count == 2
    bank_rows = await (await db.execute(
        'SELECT * FROM bank_transaction ORDER BY date, direction'
    )).fetchall()
    expense_count = await (await db.execute('SELECT COUNT(*) AS n FROM expense')).fetchone()
    audit_count = await (await db.execute('SELECT COUNT(*) AS n FROM audit_log')).fetchone()
    assert len(bank_rows) == 2
    assert {row['direction'] for row in bank_rows} == {'inflow', 'outflow'}
    assert {row['status'] for row in bank_rows} == {'unmatched'}
    assert all(row['vendor_id'] is None and row['expense_id'] is None for row in bank_rows)
    assert expense_count['n'] == 0
    assert audit_count['n'] == 2

    await db.close()


@pytest.mark.asyncio
async def test_fyrst_csv_import_key_distinguishes_same_day_reversal_direction():
    db = await _setup_db()
    csv = """Export
Buchungstag;Begünstigter / Auftraggeber;Verwendungszweck;Soll;Haben
10.01.2026;ACME GmbH;Hosting Januar;12,34;
10.01.2026;ACME GmbH;Hosting Januar;;12,34
"""
    draft = await create_fyrst_csv_draft(
        year=2026,
        file=_upload('FYRST_Kontoauszug_2026-01.csv', csv),
        v2_db=db,
    )
    await db.commit()

    assert draft.draft.status == 'validated'
    assert draft.draft.importable_count == 2
    assert draft.draft.duplicate_count == 0

    result = await commit_fyrst_csv_draft(
        draft_id=draft.draft.id,
        body=FyrstImportDraftCommitRequest(confirmed=True),
        v2_db=db,
    )
    bank_rows = await (await db.execute(
        'SELECT direction, import_key FROM bank_transaction ORDER BY direction'
    )).fetchall()

    assert result.inserted_count == 2
    assert [row['direction'] for row in bank_rows] == ['inflow', 'outflow']
    assert len({row['import_key'] for row in bank_rows}) == 2

    await db.close()


@pytest.mark.asyncio
async def test_fyrst_draft_commit_is_idempotent_on_retry():
    db = await _setup_db()
    csv = """Export
Buchungstag;Begünstigter / Auftraggeber;Verwendungszweck;Soll;Haben
10.01.2026;ACME GmbH;Hosting Januar;12,34;
"""
    draft = await create_fyrst_csv_draft(
        year=2026,
        file=_upload('FYRST_Kontoauszug_2026-01.csv', csv),
        v2_db=db,
    )
    await db.commit()

    first = await commit_fyrst_csv_draft(
        draft_id=draft.draft.id,
        body=FyrstImportDraftCommitRequest(confirmed=True),
        v2_db=db,
    )
    await db.commit()
    second = await commit_fyrst_csv_draft(
        draft_id=draft.draft.id,
        body=FyrstImportDraftCommitRequest(confirmed=True),
        v2_db=db,
    )

    bank_count = await (await db.execute('SELECT COUNT(*) AS n FROM bank_transaction')).fetchone()
    assert first.inserted_count == 1
    assert second.inserted_count == 0
    assert second.already_committed_count == 1
    assert bank_count['n'] == 1

    await db.close()


@pytest.mark.asyncio
async def test_fyrst_draft_commit_rechecks_existing_final_duplicates():
    db = await _setup_db()
    csv = """Export
Buchungstag;Begünstigter / Auftraggeber;Verwendungszweck;Soll;Haben
10.01.2026;ACME GmbH;Hosting Januar;12,34;
"""
    draft = await create_fyrst_csv_draft(
        year=2026,
        file=_upload('FYRST_Kontoauszug_2026-01.csv', csv),
        v2_db=db,
    )
    await db.commit()
    await db.execute(
        'INSERT INTO expense (id, import_key) VALUES (?, ?)',
        ('exp-after-draft', _legacy_import_key('2026-01-10', 12.34, 'ACME GmbH', 'Hosting Januar')),
    )
    await db.commit()

    result = await commit_fyrst_csv_draft(
        draft_id=draft.draft.id,
        body=FyrstImportDraftCommitRequest(confirmed=True),
        v2_db=db,
    )

    bank_count = await (await db.execute('SELECT COUNT(*) AS n FROM bank_transaction')).fetchone()
    assert result.status == 'noop'
    assert result.inserted_count == 0
    assert result.skipped_duplicate_count == 1
    assert bank_count['n'] == 0

    await db.close()


@pytest.mark.asyncio
async def test_fyrst_draft_commit_requires_explicit_confirmation():
    db = await _setup_db()
    csv = """Export
Buchungstag;Begünstigter / Auftraggeber;Verwendungszweck;Soll;Haben
10.01.2026;ACME GmbH;Hosting Januar;12,34;
"""
    draft = await create_fyrst_csv_draft(
        year=2026,
        file=_upload('FYRST_Kontoauszug_2026-01.csv', csv),
        v2_db=db,
    )
    await db.commit()

    with pytest.raises(Exception):
        await commit_fyrst_csv_draft(
            draft_id=draft.draft.id,
            body=FyrstImportDraftCommitRequest(confirmed=False),
            v2_db=db,
        )

    bank_count = await (await db.execute('SELECT COUNT(*) AS n FROM bank_transaction')).fetchone()
    assert bank_count['n'] == 0

    await db.close()


@pytest.mark.asyncio
async def test_fyrst_draft_commit_rolls_back_when_audit_fails():
    db = await _setup_db()
    await db.execute('DROP TABLE audit_log')
    await db.execute(
        """
        CREATE TABLE audit_log (
          id TEXT PRIMARY KEY,
          entity_type TEXT NOT NULL,
          entity_id TEXT NOT NULL,
          action TEXT NOT NULL CHECK (action = 'create'),
          actor TEXT,
          before_json TEXT,
          after_json TEXT,
          reason TEXT
        )
        """
    )
    csv = """Export
Buchungstag;Begünstigter / Auftraggeber;Verwendungszweck;Soll;Haben
10.01.2026;ACME GmbH;Hosting Januar;12,34;
"""
    draft = await create_fyrst_csv_draft(
        year=2026,
        file=_upload('FYRST_Kontoauszug_2026-01.csv', csv),
        v2_db=db,
    )
    await db.commit()

    with pytest.raises(aiosqlite.IntegrityError):
        await commit_fyrst_import_draft(db, draft_id=draft.draft.id, confirmed=True)
    await db.rollback()

    bank_count = await (await db.execute('SELECT COUNT(*) AS n FROM bank_transaction')).fetchone()
    committed_rows = await (await db.execute(
        'SELECT COUNT(*) AS n FROM tax_package_import_draft_row WHERE committed_bank_transaction_id IS NOT NULL'
    )).fetchone()
    assert bank_count['n'] == 0
    assert committed_rows['n'] == 0

    await db.close()


async def _seed_match_fixture(db: aiosqlite.Connection) -> None:
    await db.execute(
        'INSERT INTO category (id, name, cost_type) VALUES (?, ?, ?)',
        ('cat-hosting', 'Hosting', 'BETRIEBSAUSG'),
    )
    await db.execute(
        'INSERT INTO vendor (id, name, category_id, status) VALUES (?, ?, ?, ?)',
        ('ven-acme', 'ACME GmbH', 'cat-hosting', 'active'),
    )
    await db.execute(
        """
        INSERT INTO expense
          (id, vendor_id, category_id, amount_netto, vat_rate, date, month, year, receipt_id, notes, import_key)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        ('exp-acme-jan', 'ven-acme', 'cat-hosting', 12.34, 0.19, '2026-01-10', 1, 2026, 'rec-1', 'Hosting Januar', 'exp-key-jan'),
    )
    await db.execute(
        """
        INSERT INTO receipt
          (id, vendor_id, file_path, mime_type, invoice_number, document_date, gross_amount, vat_amount, status, notes)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        ('rec-1', 'ven-acme', '/demo/receipt-acme.pdf', 'application/pdf', 'ACME-2026-01', '2026-01-10', 14.68, 2.34, 'linked', 'Demo-Beleg'),
    )
    await db.execute(
        """
        INSERT INTO bank_transaction
          (id, date, month, year, counterparty, purpose, amount, status, source_file, import_key, direction)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        ('bt-fyrst-open', '2026-01-10', 1, 2026, 'ACME GmbH', 'Hosting Januar', 14.68, 'unmatched', 'FYRST.csv', 'bank-key-jan', 'outflow'),
    )
    await db.commit()


@pytest.mark.asyncio
async def test_fyrst_matching_review_returns_unmatched_with_vendor_and_expense_suggestions():
    db = await _setup_db()
    await _seed_match_fixture(db)

    result = await list_fyrst_matching_review(year=2026, status='unmatched', limit=20, v2_db=db)

    assert result.summary.unmatched_count == 1
    assert result.summary.matched_count == 0
    assert result.items[0].id == 'bt-fyrst-open'
    assert result.items[0].vendor_suggestions[0].id == 'ven-acme'
    assert result.items[0].expense_suggestions[0].id == 'exp-acme-jan'
    assert result.items[0].expense_suggestions[0].category_name == 'Hosting'
    assert 'Bruttobetrag identisch' in result.items[0].expense_suggestions[0].reasons
    assert result.summary.missing_receipt_count == 0
    assert 'Steuer-KZ-Ableitung' in result.note

    await db.close()


@pytest.mark.asyncio
async def test_fyrst_matching_review_shows_matched_expense_and_receipt_details():
    db = await _setup_db()
    await _seed_match_fixture(db)
    await match_fyrst_booking(
        booking_id='bt-fyrst-open',
        body=FyrstMatchRequest(expense_id='exp-acme-jan', confirmed=True),
        v2_db=db,
    )
    await db.commit()

    result = await list_fyrst_matching_review(year=2026, status='matched', limit=20, v2_db=db)

    item = result.items[0]
    assert item.reconciliation_status == 'matched_with_receipt'
    assert item.receipt_check == 'ok'
    assert item.expense_detail is not None
    assert item.expense_detail.id == 'exp-acme-jan'
    assert item.expense_detail.category_name == 'Hosting'
    assert item.receipt_detail is not None
    assert item.receipt_detail.id == 'rec-1'
    assert item.receipt_detail.file_path == '/demo/receipt-acme.pdf'
    assert result.summary.missing_receipt_count == 0

    await db.close()


@pytest.mark.asyncio
async def test_fyrst_matching_review_filters_missing_receipt_as_clarification_case():
    db = await _setup_db()
    await _seed_match_fixture(db)
    await db.execute('UPDATE expense SET receipt_id = NULL WHERE id = ?', ('exp-acme-jan',))
    await db.commit()
    await match_fyrst_booking(
        booking_id='bt-fyrst-open',
        body=FyrstMatchRequest(expense_id='exp-acme-jan', confirmed=True),
        v2_db=db,
    )
    await db.commit()

    matched = await list_fyrst_matching_review(year=2026, status='matched', limit=20, v2_db=db)
    missing = await list_fyrst_matching_review(year=2026, status='missing_receipt', limit=20, v2_db=db)

    assert matched.summary.missing_receipt_count == 1
    assert missing.summary.status == 'missing_receipt'
    assert len(missing.items) == 1
    assert missing.items[0].id == 'bt-fyrst-open'
    assert missing.items[0].reconciliation_status == 'missing_receipt'
    assert missing.items[0].receipt_check == 'missing'
    assert missing.items[0].receipt_issue == 'Die gematchte Expense hat keinen receipt_id.'
    assert missing.items[0].expense_detail is not None
    assert missing.items[0].receipt_detail is None

    await db.close()


@pytest.mark.asyncio
async def test_fyrst_matching_missing_receipt_filter_excludes_broken_expense_links():
    db = await _setup_db()
    await _seed_match_fixture(db)
    await db.execute(
        """
        UPDATE bank_transaction
        SET status = 'matched',
            expense_id = ?
        WHERE id = ?
        """,
        ('exp-does-not-exist', 'bt-fyrst-open'),
    )
    await db.commit()

    matched = await list_fyrst_matching_review(year=2026, status='matched', limit=20, v2_db=db)
    missing = await list_fyrst_matching_review(year=2026, status='missing_receipt', limit=20, v2_db=db)

    assert matched.summary.missing_receipt_count == 0
    assert matched.items[0].reconciliation_status == 'missing_expense'
    assert matched.items[0].receipt_issue == 'Der gespeicherte Expense-Link zeigt auf keine vorhandene Expense.'
    assert len(missing.items) == 0

    await db.close()


@pytest.mark.asyncio
async def test_fyrst_missing_receipt_task_keeps_clarification_open_and_audited():
    db = await _setup_db()
    await _seed_match_fixture(db)
    await db.execute('UPDATE expense SET receipt_id = NULL WHERE id = ?', ('exp-acme-jan',))
    await db.commit()
    await match_fyrst_booking(
        booking_id='bt-fyrst-open',
        body=FyrstMatchRequest(expense_id='exp-acme-jan', confirmed=True),
        v2_db=db,
    )
    await db.commit()

    task = await create_fyrst_receipt_task_route(
        booking_id='bt-fyrst-open',
        body=FyrstReceiptTaskRequest(confirmed=True, note='Beleg bei ACME anfragen'),
        v2_db=db,
    )
    await db.commit()
    missing = await list_fyrst_matching_review(year=2026, status='missing_receipt', limit=20, v2_db=db)

    assert task.status == 'open'
    assert task.expense_id == 'exp-acme-jan'
    assert len(missing.items) == 1
    assert missing.items[0].receipt_task is not None
    assert missing.items[0].receipt_task.id == task.task_id
    assert missing.items[0].reconciliation_status == 'missing_receipt'
    audit_count = await (await db.execute(
        'SELECT COUNT(*) AS n FROM audit_log WHERE entity_type = ?',
        ('receipt_task',),
    )).fetchone()
    assert audit_count['n'] == 1

    await db.close()


@pytest.mark.asyncio
async def test_fyrst_link_receipt_resolves_missing_receipt_and_task_without_tax_write():
    db = await _setup_db()
    await _seed_match_fixture(db)
    await db.execute('UPDATE expense SET receipt_id = NULL WHERE id = ?', ('exp-acme-jan',))
    await db.commit()
    await match_fyrst_booking(
        booking_id='bt-fyrst-open',
        body=FyrstMatchRequest(expense_id='exp-acme-jan', confirmed=True),
        v2_db=db,
    )
    await db.commit()
    await create_fyrst_receipt_task_route(
        booking_id='bt-fyrst-open',
        body=FyrstReceiptTaskRequest(confirmed=True, note='Beleg fehlt'),
        v2_db=db,
    )
    await db.commit()
    await db.execute(
        """
        INSERT INTO receipt
          (id, vendor_id, file_path, mime_type, invoice_number, document_date, gross_amount, vat_amount, status, notes)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        ('rec-link', 'ven-acme', '/demo/receipt-link.pdf', 'application/pdf', 'ACME-LINK', '2026-01-10', 14.68, 2.34, 'verified', 'Nachgereicht'),
    )
    await db.commit()
    open_tasks_before_link = await list_fyrst_receipt_tasks_route(year=2026, status='open', limit=20, offset=0, v2_db=db)

    linked = await link_fyrst_receipt_route(
        booking_id='bt-fyrst-open',
        body=FyrstReceiptLinkRequest(confirmed=True, receipt_id='rec-link'),
        v2_db=db,
    )
    await db.commit()
    missing = await list_fyrst_matching_review(year=2026, status='missing_receipt', limit=20, v2_db=db)
    matched = await list_fyrst_matching_review(year=2026, status='matched', limit=20, v2_db=db)

    expense = await (await db.execute('SELECT receipt_id FROM expense WHERE id = ?', ('exp-acme-jan',))).fetchone()
    receipt = await (await db.execute('SELECT status FROM receipt WHERE id = ?', ('rec-link',))).fetchone()
    task = await (await db.execute('SELECT status, resolved_receipt_id FROM receipt_task WHERE expense_id = ?', ('exp-acme-jan',))).fetchone()
    open_tasks_after_link = await list_fyrst_receipt_tasks_route(year=2026, status='open', limit=20, offset=0, v2_db=db)
    receipt_count = await (await db.execute('SELECT COUNT(*) AS n FROM receipt')).fetchone()
    audit_counts = {
        r['entity_type']: r['n']
        for r in await (await db.execute('SELECT entity_type, COUNT(*) AS n FROM audit_log GROUP BY entity_type')).fetchall()
    }

    assert open_tasks_before_link.items[0].candidate_receipts[0].id == 'rec-link'
    assert open_tasks_before_link.items[0].candidate_receipts[0].invoice_number == 'ACME-LINK'
    assert linked.receipt_id == 'rec-link'
    assert expense['receipt_id'] == 'rec-link'
    assert receipt['status'] == 'linked'
    assert task['status'] == 'resolved'
    assert task['resolved_receipt_id'] == 'rec-link'
    assert open_tasks_after_link.items == []
    assert receipt_count['n'] == 2
    assert missing.summary.missing_receipt_count == 0
    assert missing.items == []
    assert matched.items[0].reconciliation_status == 'matched_with_receipt'
    assert matched.items[0].receipt_detail is not None
    assert matched.items[0].receipt_detail.id == 'rec-link'
    assert audit_counts['bank_transaction'] == 1
    assert audit_counts['receipt_task'] == 2
    assert audit_counts['expense'] == 1
    assert audit_counts['receipt'] == 1

    await db.close()


@pytest.mark.asyncio
async def test_fyrst_link_receipt_repairs_stale_receipt_reference_and_audits_timestamps():
    db = await _setup_db()
    await _seed_match_fixture(db)
    await db.execute('UPDATE expense SET receipt_id = ? WHERE id = ?', ('rec-missing-stale', 'exp-acme-jan'))
    await db.commit()
    await match_fyrst_booking(
        booking_id='bt-fyrst-open',
        body=FyrstMatchRequest(expense_id='exp-acme-jan', confirmed=True),
        v2_db=db,
    )
    await db.commit()
    task = await create_fyrst_receipt_task_route(
        booking_id='bt-fyrst-open',
        body=FyrstReceiptTaskRequest(confirmed=True, note='Stale Receipt-Link klaeren'),
        v2_db=db,
    )
    await db.commit()
    await db.execute(
        """
        INSERT INTO receipt
          (id, vendor_id, file_path, mime_type, invoice_number, document_date, gross_amount, vat_amount, status, notes)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        ('rec-repair', 'ven-acme', '/demo/receipt-repair.pdf', 'application/pdf', 'ACME-REPAIR', '2026-01-10', 14.68, 2.34, 'verified', 'Reparatur'),
    )
    await db.commit()

    linked = await link_fyrst_receipt_route(
        booking_id='bt-fyrst-open',
        body=FyrstReceiptLinkRequest(confirmed=True, receipt_id='rec-repair'),
        v2_db=db,
    )
    await db.commit()

    missing = await list_fyrst_matching_review(year=2026, status='missing_receipt', limit=20, v2_db=db)
    expense = await (await db.execute('SELECT receipt_id FROM expense WHERE id = ?', ('exp-acme-jan',))).fetchone()
    task_row = await (await db.execute('SELECT status, resolved_at, resolved_receipt_id FROM receipt_task WHERE id = ?', (task.task_id,))).fetchone()
    receipt_audit = await (await db.execute(
        "SELECT before_json, after_json FROM audit_log WHERE entity_type = 'receipt' AND entity_id = ?",
        ('rec-repair',),
    )).fetchone()
    task_audit = await (await db.execute(
        "SELECT after_json FROM audit_log WHERE entity_type = 'receipt_task' AND entity_id = ? AND action = 'update'",
        (task.task_id,),
    )).fetchone()
    expense_audit = await (await db.execute(
        "SELECT before_json, after_json FROM audit_log WHERE entity_type = 'expense' AND entity_id = ?",
        ('exp-acme-jan',),
    )).fetchone()

    assert linked.receipt_id == 'rec-repair'
    assert expense['receipt_id'] == 'rec-repair'
    assert task_row['status'] == 'resolved'
    assert task_row['resolved_receipt_id'] == 'rec-repair'
    assert task_row['resolved_at'] is not None
    assert missing.summary.missing_receipt_count == 0
    assert json.loads(expense_audit['before_json'])['receipt_id'] == 'rec-missing-stale'
    assert json.loads(expense_audit['after_json'])['receipt_id'] == 'rec-repair'
    assert json.loads(receipt_audit['before_json'])['updated_at'] is not None
    assert json.loads(receipt_audit['after_json'])['updated_at'] == task_row['resolved_at']
    assert json.loads(task_audit['after_json'])['resolved_at'] == task_row['resolved_at']

    await db.close()


@pytest.mark.asyncio
async def test_fyrst_receipt_actions_block_existing_real_receipt_link():
    db = await _setup_db()
    await _seed_match_fixture(db)
    await match_fyrst_booking(
        booking_id='bt-fyrst-open',
        body=FyrstMatchRequest(expense_id='exp-acme-jan', confirmed=True),
        v2_db=db,
    )
    await db.commit()
    await db.execute(
        """
        INSERT INTO receipt
          (id, vendor_id, file_path, mime_type, invoice_number, document_date, gross_amount, vat_amount, status, notes)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        ('rec-other', 'ven-acme', '/demo/receipt-other.pdf', 'application/pdf', 'ACME-OTHER', '2026-01-10', 14.68, 2.34, 'verified', 'Andere Receipt'),
    )
    await db.commit()

    with pytest.raises(Exception):
        await create_fyrst_receipt_task_route(
            booking_id='bt-fyrst-open',
            body=FyrstReceiptTaskRequest(confirmed=True, note='Soll blocken'),
            v2_db=db,
        )
    await db.rollback()
    with pytest.raises(Exception):
        await link_fyrst_receipt_route(
            booking_id='bt-fyrst-open',
            body=FyrstReceiptLinkRequest(confirmed=True, receipt_id='rec-other'),
            v2_db=db,
        )
    await db.rollback()

    expense = await (await db.execute('SELECT receipt_id FROM expense WHERE id = ?', ('exp-acme-jan',))).fetchone()
    task_count = await (await db.execute('SELECT COUNT(*) AS n FROM receipt_task WHERE expense_id = ?', ('exp-acme-jan',))).fetchone()

    assert expense['receipt_id'] == 'rec-1'
    assert task_count['n'] == 0

    await db.close()


@pytest.mark.asyncio
async def test_fyrst_receipt_task_list_filters_statuses_and_jump_context():
    db = await _setup_db()
    await _seed_match_fixture(db)
    await db.execute('UPDATE expense SET receipt_id = NULL WHERE id = ?', ('exp-acme-jan',))
    await db.commit()
    await match_fyrst_booking(
        booking_id='bt-fyrst-open',
        body=FyrstMatchRequest(expense_id='exp-acme-jan', confirmed=True),
        v2_db=db,
    )
    await db.commit()
    task = await create_fyrst_receipt_task_route(
        booking_id='bt-fyrst-open',
        body=FyrstReceiptTaskRequest(confirmed=True, note='Beleg bei ACME anfragen'),
        v2_db=db,
    )
    await db.commit()

    open_tasks = await list_fyrst_receipt_tasks_route(year=2026, status='open', limit=20, offset=0, v2_db=db)

    assert open_tasks.summary.open_count == 1
    assert open_tasks.summary.resolved_count == 0
    assert open_tasks.summary.cancelled_count == 0
    assert len(open_tasks.items) == 1
    assert open_tasks.items[0].id == task.task_id
    assert open_tasks.items[0].bank_transaction_id == 'bt-fyrst-open'
    assert open_tasks.items[0].expense_id == 'exp-acme-jan'
    assert open_tasks.items[0].vendor_name == 'ACME GmbH'
    assert open_tasks.items[0].amount == 14.68
    assert open_tasks.items[0].age_days >= 0
    assert open_tasks.items[0].resolved_receipt_id is None
    assert 'keine Steuer-KZ' in open_tasks.note

    await db.close()


@pytest.mark.asyncio
async def test_fyrst_receipt_task_cancel_is_audited_and_filterable_without_tax_write():
    db = await _setup_db()
    await _seed_match_fixture(db)
    await db.execute('UPDATE expense SET receipt_id = NULL WHERE id = ?', ('exp-acme-jan',))
    await db.commit()
    await match_fyrst_booking(
        booking_id='bt-fyrst-open',
        body=FyrstMatchRequest(expense_id='exp-acme-jan', confirmed=True),
        v2_db=db,
    )
    await db.commit()
    task = await create_fyrst_receipt_task_route(
        booking_id='bt-fyrst-open',
        body=FyrstReceiptTaskRequest(confirmed=True, note='Beleg fehlt'),
        v2_db=db,
    )
    await db.commit()

    cancelled = await cancel_fyrst_receipt_task_route(
        task_id=task.task_id,
        body=FyrstReceiptTaskCancelRequest(confirmed=True, reason='Nicht mehr noetig'),
        v2_db=db,
    )
    await db.commit()
    cancelled_tasks = await list_fyrst_receipt_tasks_route(year=2026, status='cancelled', limit=20, offset=0, v2_db=db)
    open_tasks = await list_fyrst_receipt_tasks_route(year=2026, status='open', limit=20, offset=0, v2_db=db)
    task_row = await (await db.execute('SELECT status, closed_at, cancel_reason FROM receipt_task WHERE id = ?', (task.task_id,))).fetchone()
    expense = await (await db.execute('SELECT receipt_id FROM expense WHERE id = ?', ('exp-acme-jan',))).fetchone()
    audit_rows = await (await db.execute(
        "SELECT action, before_json, after_json, reason FROM audit_log WHERE entity_type = 'receipt_task' AND entity_id = ? ORDER BY rowid",
        (task.task_id,),
    )).fetchall()

    assert cancelled.status == 'cancelled'
    assert task_row['status'] == 'cancelled'
    assert task_row['closed_at'] is not None
    assert task_row['cancel_reason'] == 'Nicht mehr noetig'
    assert expense['receipt_id'] is None
    assert open_tasks.items == []
    assert cancelled_tasks.summary.cancelled_count == 1
    assert cancelled_tasks.items[0].status == 'cancelled'
    assert cancelled_tasks.items[0].closed_at == task_row['closed_at']
    assert cancelled_tasks.items[0].cancel_reason == 'Nicht mehr noetig'
    assert len(audit_rows) == 2
    assert audit_rows[0]['action'] == 'create'
    assert audit_rows[1]['action'] == 'update'
    assert json.loads(audit_rows[1]['before_json'])['status'] == 'open'
    assert json.loads(audit_rows[1]['after_json'])['status'] == 'cancelled'
    assert json.loads(audit_rows[1]['after_json'])['closed_at'] == task_row['closed_at']
    assert 'Keine Steuer-KZ-Ableitung' in audit_rows[1]['reason']

    await db.close()


@pytest.mark.asyncio
async def test_fyrst_receipt_task_bulk_cancel_audits_each_open_task_without_tax_write():
    db = await _setup_db()
    await _seed_match_fixture(db)
    await db.execute('UPDATE expense SET receipt_id = NULL WHERE id = ?', ('exp-acme-jan',))
    await db.commit()
    await match_fyrst_booking(
        booking_id='bt-fyrst-open',
        body=FyrstMatchRequest(expense_id='exp-acme-jan', confirmed=True),
        v2_db=db,
    )
    await db.commit()
    task = await create_fyrst_receipt_task_route(
        booking_id='bt-fyrst-open',
        body=FyrstReceiptTaskRequest(confirmed=True, note='Beleg fehlt'),
        v2_db=db,
    )
    await db.commit()
    await db.execute(
        """
        INSERT INTO expense
          (id, vendor_id, category_id, amount_netto, vat_rate, date, month, year, receipt_id, notes, import_key)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        ('exp-acme-feb', 'ven-acme', 'cat-hosting', 20.0, 0.19, '2026-02-10', 2, 2026, None, 'Hosting Februar', 'exp-key-feb'),
    )
    await db.execute(
        """
        INSERT INTO receipt_task
          (id, source, bank_transaction_id, expense_id, vendor_id, status, note)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        ('rt-bulk-feb', 'fyrst_matching', 'bt-fyrst-open', 'exp-acme-feb', 'ven-acme', 'open', 'Beleg fehlt'),
    )
    await db.commit()

    result = await bulk_cancel_fyrst_receipt_tasks_route(
        body=FyrstReceiptTaskBulkCancelRequest(
            confirmed=True,
            task_ids=[task.task_id, 'rt-bulk-feb', task.task_id],
            reason='Sammeltest',
        ),
        v2_db=db,
    )
    await db.commit()
    rows = await (await db.execute(
        "SELECT id, status, closed_at, cancel_reason FROM receipt_task WHERE id IN (?, ?) ORDER BY id",
        (task.task_id, 'rt-bulk-feb'),
    )).fetchall()
    audits = await (await db.execute(
        "SELECT entity_id, reason, after_json FROM audit_log WHERE entity_type = 'receipt_task' AND action = 'update' ORDER BY rowid"
    )).fetchall()
    tax_audits = await (await db.execute(
        "SELECT COUNT(*) AS n FROM audit_log WHERE entity_type LIKE 'tax%'"
    )).fetchone()

    assert result.requested_count == 2
    assert result.updated_count == 2
    assert result.skipped_count == 0
    assert result.task_ids == [task.task_id, 'rt-bulk-feb']
    assert result.status == 'cancelled'
    assert 'keine Steuer-Kennziffern' in result.note
    assert [row['status'] for row in rows] == ['cancelled', 'cancelled']
    assert all(row['closed_at'] is not None for row in rows)
    assert all(row['cancel_reason'] == 'Sammeltest' for row in rows)
    assert len(audits) == 2
    assert {audit['entity_id'] for audit in audits} == {task.task_id, 'rt-bulk-feb'}
    assert all('Keine Steuer-KZ-Ableitung' in audit['reason'] for audit in audits)
    assert all(json.loads(audit['after_json'])['bulk'] is True for audit in audits)
    assert tax_audits['n'] == 0

    await db.close()


@pytest.mark.asyncio
async def test_fyrst_receipt_task_bulk_cancel_skips_non_open_tasks():
    db = await _setup_db()
    await _seed_match_fixture(db)
    await db.execute('UPDATE expense SET receipt_id = NULL WHERE id = ?', ('exp-acme-jan',))
    await db.commit()
    await match_fyrst_booking(
        booking_id='bt-fyrst-open',
        body=FyrstMatchRequest(expense_id='exp-acme-jan', confirmed=True),
        v2_db=db,
    )
    await db.commit()
    task = await create_fyrst_receipt_task_route(
        booking_id='bt-fyrst-open',
        body=FyrstReceiptTaskRequest(confirmed=True, note='Beleg fehlt'),
        v2_db=db,
    )
    await db.commit()
    await cancel_fyrst_receipt_task_route(
        task_id=task.task_id,
        body=FyrstReceiptTaskCancelRequest(confirmed=True, reason='Schon erledigt'),
        v2_db=db,
    )
    await db.execute(
        """
        INSERT INTO expense
          (id, vendor_id, category_id, amount_netto, vat_rate, date, month, year, receipt_id, notes, import_key)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        ('exp-acme-mar', 'ven-acme', 'cat-hosting', 25.0, 0.19, '2026-03-10', 3, 2026, None, 'Hosting Maerz', 'exp-key-mar'),
    )
    await db.execute(
        """
        INSERT INTO receipt_task
          (id, source, bank_transaction_id, expense_id, vendor_id, status, note)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        ('rt-bulk-mar', 'fyrst_matching', 'bt-fyrst-open', 'exp-acme-mar', 'ven-acme', 'open', 'Beleg fehlt'),
    )
    await db.commit()

    result = await bulk_cancel_fyrst_receipt_tasks_route(
        body=FyrstReceiptTaskBulkCancelRequest(
            confirmed=True,
            task_ids=[task.task_id, 'rt-bulk-mar'],
            reason='Sammeltest',
        ),
        v2_db=db,
    )
    await db.commit()

    assert result.requested_count == 2
    assert result.updated_count == 1
    assert result.skipped_count == 1
    assert result.task_ids == ['rt-bulk-mar']

    await db.close()


@pytest.mark.asyncio
async def test_fyrst_receipt_task_reopen_cancelled_task_is_audited_without_tax_write():
    db = await _setup_db()
    await _seed_match_fixture(db)
    await db.execute('UPDATE expense SET receipt_id = NULL WHERE id = ?', ('exp-acme-jan',))
    await db.commit()
    await match_fyrst_booking(
        booking_id='bt-fyrst-open',
        body=FyrstMatchRequest(expense_id='exp-acme-jan', confirmed=True),
        v2_db=db,
    )
    await db.commit()
    task = await create_fyrst_receipt_task_route(
        booking_id='bt-fyrst-open',
        body=FyrstReceiptTaskRequest(confirmed=True, note='Beleg fehlt'),
        v2_db=db,
    )
    await db.commit()
    await cancel_fyrst_receipt_task_route(
        task_id=task.task_id,
        body=FyrstReceiptTaskCancelRequest(confirmed=True, reason='Irrtum'),
        v2_db=db,
    )
    await db.commit()

    reopened = await reopen_fyrst_receipt_task_route(
        task_id=task.task_id,
        body=FyrstReceiptTaskReopenRequest(confirmed=True, reason='Doch offen'),
        v2_db=db,
    )
    await db.commit()
    row = await (await db.execute(
        'SELECT status, closed_at, cancel_reason FROM receipt_task WHERE id = ?',
        (task.task_id,),
    )).fetchone()
    open_tasks = await list_fyrst_receipt_tasks_route(year=2026, status='open', limit=20, offset=0, v2_db=db)
    audit_rows = await (await db.execute(
        "SELECT reason, before_json, after_json FROM audit_log WHERE entity_type = 'receipt_task' AND entity_id = ? AND action = 'update' ORDER BY rowid",
        (task.task_id,),
    )).fetchall()
    tax_audits = await (await db.execute(
        "SELECT COUNT(*) AS n FROM audit_log WHERE entity_type LIKE 'tax%'"
    )).fetchone()

    assert reopened.status == 'open'
    assert row['status'] == 'open'
    assert row['closed_at'] is None
    assert row['cancel_reason'] is None
    assert open_tasks.summary.open_count == 1
    assert open_tasks.items[0].id == task.task_id
    assert len(audit_rows) == 2
    assert json.loads(audit_rows[-1]['before_json'])['status'] == 'cancelled'
    assert json.loads(audit_rows[-1]['after_json'])['status'] == 'open'
    assert json.loads(audit_rows[-1]['after_json'])['closed_at'] is None
    assert json.loads(audit_rows[-1]['after_json'])['cancel_reason'] is None
    assert json.loads(audit_rows[-1]['after_json'])['reopen_reason'] == 'Doch offen'
    assert 'Keine Steuer-KZ-Ableitung' in audit_rows[-1]['reason']
    assert tax_audits['n'] == 0

    await db.close()


@pytest.mark.asyncio
async def test_fyrst_receipt_task_reopen_blocks_when_expense_has_receipt_link():
    db = await _setup_db()
    await _seed_match_fixture(db)
    await db.execute('UPDATE expense SET receipt_id = NULL WHERE id = ?', ('exp-acme-jan',))
    await db.commit()
    await match_fyrst_booking(
        booking_id='bt-fyrst-open',
        body=FyrstMatchRequest(expense_id='exp-acme-jan', confirmed=True),
        v2_db=db,
    )
    await db.commit()
    task = await create_fyrst_receipt_task_route(
        booking_id='bt-fyrst-open',
        body=FyrstReceiptTaskRequest(confirmed=True, note='Beleg fehlt'),
        v2_db=db,
    )
    await db.commit()
    await cancel_fyrst_receipt_task_route(
        task_id=task.task_id,
        body=FyrstReceiptTaskCancelRequest(confirmed=True, reason='Irrtum'),
        v2_db=db,
    )
    await db.execute(
        """
        INSERT INTO receipt
          (id, vendor_id, file_path, mime_type, invoice_number, document_date, gross_amount, vat_amount, status, notes)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        ('rec-after-cancel', 'ven-acme', '/demo/after-cancel.pdf', 'application/pdf', 'ACME-AFTER', '2026-01-10', 14.68, 2.34, 'linked', 'Nach Storno'),
    )
    await db.execute('UPDATE expense SET receipt_id = ? WHERE id = ?', ('rec-after-cancel', 'exp-acme-jan'))
    await db.commit()

    with pytest.raises(Exception):
        await reopen_fyrst_receipt_task_route(
            task_id=task.task_id,
            body=FyrstReceiptTaskReopenRequest(confirmed=True, reason='Doch offen'),
            v2_db=db,
        )
    row = await (await db.execute('SELECT status, closed_at, cancel_reason FROM receipt_task WHERE id = ?', (task.task_id,))).fetchone()
    update_audits = await (await db.execute(
        "SELECT COUNT(*) AS n FROM audit_log WHERE entity_type = 'receipt_task' AND action = 'update'"
    )).fetchone()

    assert row['status'] == 'cancelled'
    assert row['closed_at'] is not None
    assert row['cancel_reason'] == 'Irrtum'
    assert update_audits['n'] == 1

    await db.close()


@pytest.mark.asyncio
async def test_fyrst_receipt_task_reopen_blocks_duplicate_open_task_for_same_expense():
    db = await _setup_db()
    await _seed_match_fixture(db)
    await db.execute('UPDATE expense SET receipt_id = NULL WHERE id = ?', ('exp-acme-jan',))
    await db.commit()
    await match_fyrst_booking(
        booking_id='bt-fyrst-open',
        body=FyrstMatchRequest(expense_id='exp-acme-jan', confirmed=True),
        v2_db=db,
    )
    await db.commit()
    task = await create_fyrst_receipt_task_route(
        booking_id='bt-fyrst-open',
        body=FyrstReceiptTaskRequest(confirmed=True, note='Beleg fehlt'),
        v2_db=db,
    )
    await db.commit()
    await cancel_fyrst_receipt_task_route(
        task_id=task.task_id,
        body=FyrstReceiptTaskCancelRequest(confirmed=True, reason='Irrtum'),
        v2_db=db,
    )
    await db.execute(
        """
        INSERT INTO receipt_task
          (id, source, bank_transaction_id, expense_id, vendor_id, status, note)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        ('rt-duplicate-open', 'fyrst_matching', 'bt-fyrst-open', 'exp-acme-jan', 'ven-acme', 'open', 'Neue offene Aufgabe'),
    )
    await db.commit()

    with pytest.raises(Exception):
        await reopen_fyrst_receipt_task_route(
            task_id=task.task_id,
            body=FyrstReceiptTaskReopenRequest(confirmed=True, reason='Doch offen'),
            v2_db=db,
        )
    statuses = await (await db.execute(
        "SELECT id, status FROM receipt_task WHERE expense_id = ? ORDER BY id",
        ('exp-acme-jan',),
    )).fetchall()

    assert {(row['id'], row['status']) for row in statuses} == {
        ('rt-duplicate-open', 'open'),
        (task.task_id, 'cancelled'),
    }

    await db.close()


@pytest.mark.asyncio
async def test_fyrst_receipt_task_bulk_cancel_rolls_back_when_task_id_is_missing():
    db = await _setup_db()
    await _seed_match_fixture(db)
    await db.execute('UPDATE expense SET receipt_id = NULL WHERE id = ?', ('exp-acme-jan',))
    await db.commit()
    await match_fyrst_booking(
        booking_id='bt-fyrst-open',
        body=FyrstMatchRequest(expense_id='exp-acme-jan', confirmed=True),
        v2_db=db,
    )
    await db.commit()
    task = await create_fyrst_receipt_task_route(
        booking_id='bt-fyrst-open',
        body=FyrstReceiptTaskRequest(confirmed=True, note='Beleg fehlt'),
        v2_db=db,
    )
    await db.commit()

    with pytest.raises(Exception):
        await bulk_cancel_fyrst_receipt_tasks_route(
            body=FyrstReceiptTaskBulkCancelRequest(
                confirmed=True,
                task_ids=[task.task_id, 'rt-missing'],
                reason='Sammeltest',
            ),
            v2_db=db,
        )
    row = await (await db.execute('SELECT status, closed_at FROM receipt_task WHERE id = ?', (task.task_id,))).fetchone()
    update_audits = await (await db.execute(
        "SELECT COUNT(*) AS n FROM audit_log WHERE entity_type = 'receipt_task' AND action = 'update'"
    )).fetchone()

    assert row['status'] == 'open'
    assert row['closed_at'] is None
    assert update_audits['n'] == 0

    await db.close()


@pytest.mark.asyncio
async def test_fyrst_receipt_task_list_shows_resolved_receipt_context():
    db = await _setup_db()
    await _seed_match_fixture(db)
    await db.execute('UPDATE expense SET receipt_id = NULL WHERE id = ?', ('exp-acme-jan',))
    await db.commit()
    await match_fyrst_booking(
        booking_id='bt-fyrst-open',
        body=FyrstMatchRequest(expense_id='exp-acme-jan', confirmed=True),
        v2_db=db,
    )
    await db.commit()
    task = await create_fyrst_receipt_task_route(
        booking_id='bt-fyrst-open',
        body=FyrstReceiptTaskRequest(confirmed=True, note='Beleg fehlt'),
        v2_db=db,
    )
    await db.commit()
    await db.execute(
        """
        INSERT INTO receipt
          (id, vendor_id, file_path, mime_type, invoice_number, document_date, gross_amount, vat_amount, status, notes)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        ('rec-list', 'ven-acme', '/demo/receipt-list.pdf', 'application/pdf', 'ACME-LIST', '2026-01-10', 14.68, 2.34, 'verified', 'Liste'),
    )
    await db.commit()
    await link_fyrst_receipt_route(
        booking_id='bt-fyrst-open',
        body=FyrstReceiptLinkRequest(confirmed=True, receipt_id='rec-list'),
        v2_db=db,
    )
    await db.commit()

    resolved_tasks = await list_fyrst_receipt_tasks_route(year=2026, status='resolved', limit=20, offset=0, v2_db=db)

    assert resolved_tasks.summary.resolved_count == 1
    assert resolved_tasks.items[0].id == task.task_id
    assert resolved_tasks.items[0].status == 'resolved'
    assert resolved_tasks.items[0].resolved_receipt_id == 'rec-list'
    assert resolved_tasks.items[0].receipt_invoice_number == 'ACME-LIST'
    assert resolved_tasks.items[0].receipt_file_path == '/demo/receipt-list.pdf'
    assert resolved_tasks.items[0].closed_at is not None

    await db.close()


@pytest.mark.asyncio
async def test_fyrst_receipt_task_list_shows_compact_audit_history_read_only():
    db = await _setup_db()
    await _seed_match_fixture(db)
    await db.execute('UPDATE expense SET receipt_id = NULL WHERE id = ?', ('exp-acme-jan',))
    await db.commit()
    await match_fyrst_booking(
        booking_id='bt-fyrst-open',
        body=FyrstMatchRequest(expense_id='exp-acme-jan', confirmed=True),
        v2_db=db,
    )
    await db.commit()
    task = await create_fyrst_receipt_task_route(
        booking_id='bt-fyrst-open',
        body=FyrstReceiptTaskRequest(confirmed=True, note='Beleg fehlt'),
        v2_db=db,
    )
    await db.commit()
    await cancel_fyrst_receipt_task_route(
        task_id=task.task_id,
        body=FyrstReceiptTaskCancelRequest(confirmed=True, reason='Doppelt angelegt'),
        v2_db=db,
    )
    await db.commit()
    await reopen_fyrst_receipt_task_route(
        task_id=task.task_id,
        body=FyrstReceiptTaskReopenRequest(confirmed=True, reason='Doch offen'),
        v2_db=db,
    )
    await db.commit()
    await db.execute(
        """
        INSERT INTO receipt
          (id, vendor_id, file_path, mime_type, invoice_number, document_date, gross_amount, vat_amount, status, notes)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        ('rec-history', 'ven-acme', '/demo/receipt-history.pdf', 'application/pdf', 'ACME-HISTORY', '2026-01-10', 14.68, 2.34, 'verified', 'Historie'),
    )
    await db.commit()
    await link_fyrst_receipt_route(
        booking_id='bt-fyrst-open',
        body=FyrstReceiptLinkRequest(confirmed=True, receipt_id='rec-history'),
        v2_db=db,
    )
    await db.commit()

    resolved_tasks = await list_fyrst_receipt_tasks_route(year=2026, status='resolved', limit=20, offset=0, v2_db=db)
    item = resolved_tasks.items[0]
    tax_audits = await (await db.execute(
        "SELECT COUNT(*) AS n FROM audit_log WHERE entity_type LIKE 'tax%'"
    )).fetchone()
    receipt_count = await (await db.execute(
        "SELECT COUNT(*) AS n FROM receipt WHERE id = 'rec-history'"
    )).fetchone()

    assert item.id == task.task_id
    assert [entry.action for entry in item.history] == ['Angelegt', 'Storniert', 'Wieder geöffnet', 'Gelöst']
    assert [entry.status for entry in item.history] == ['open', 'cancelled', 'open', 'resolved']
    assert item.history[0].reason == 'Beleg fehlt'
    assert item.history[1].reason == 'Doppelt angelegt'
    assert item.history[2].reason == 'Doch offen'
    assert item.history[3].reason is None
    assert item.history[3].receipt_id == 'rec-history'
    assert item.history[3].receipt_invoice_number == 'ACME-HISTORY'
    assert item.history[3].receipt_file_path == '/demo/receipt-history.pdf'
    assert tax_audits['n'] == 0
    assert receipt_count['n'] == 1

    await db.close()


@pytest.mark.asyncio
async def test_fyrst_matching_writes_only_bank_transaction_and_audit():
    db = await _setup_db()
    await _seed_match_fixture(db)

    result = await match_fyrst_booking(
        booking_id='bt-fyrst-open',
        body=FyrstMatchRequest(expense_id='exp-acme-jan', confirmed=True),
        v2_db=db,
    )

    bank = await (await db.execute('SELECT status, vendor_id, expense_id FROM bank_transaction WHERE id = ?', ('bt-fyrst-open',))).fetchone()
    expense = await (await db.execute('SELECT amount_netto, import_key FROM expense WHERE id = ?', ('exp-acme-jan',))).fetchone()
    audit_count = await (await db.execute('SELECT COUNT(*) AS n FROM audit_log WHERE entity_type = ?', ('bank_transaction',))).fetchone()
    assert result.status == 'matched'
    assert bank['status'] == 'matched'
    assert bank['vendor_id'] == 'ven-acme'
    assert bank['expense_id'] == 'exp-acme-jan'
    assert expense['amount_netto'] == 12.34
    assert expense['import_key'] == 'exp-key-jan'
    assert audit_count['n'] == 1

    await db.close()


@pytest.mark.asyncio
async def test_fyrst_matching_blocks_expense_linked_to_another_booking():
    db = await _setup_db()
    await _seed_match_fixture(db)
    await db.execute(
        """
        INSERT INTO bank_transaction
          (id, date, month, year, counterparty, purpose, amount, vendor_id, expense_id, status, source_file, import_key, direction)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        ('bt-fyrst-linked', '2026-01-10', 1, 2026, 'ACME GmbH', 'Hosting Januar', 12.34, 'ven-acme', 'exp-acme-jan', 'matched', 'FYRST.csv', 'bank-key-linked', 'outflow'),
    )
    await db.commit()

    with pytest.raises(Exception):
        await match_fyrst_booking(
            booking_id='bt-fyrst-open',
            body=FyrstMatchRequest(expense_id='exp-acme-jan', confirmed=True),
            v2_db=db,
        )

    bank = await (await db.execute('SELECT status, expense_id FROM bank_transaction WHERE id = ?', ('bt-fyrst-open',))).fetchone()
    assert bank['status'] == 'unmatched'
    assert bank['expense_id'] is None

    await db.close()


@pytest.mark.asyncio
async def test_fyrst_matching_blocks_inflow_and_null_direction_bookings():
    db = await _setup_db()
    await _seed_match_fixture(db)

    await db.execute("UPDATE bank_transaction SET direction = 'inflow' WHERE id = ?", ('bt-fyrst-open',))
    await db.commit()
    inflow_review = await list_fyrst_matching_review(year=2026, status='unmatched', limit=20, v2_db=db)
    assert inflow_review.items[0].expense_suggestions == []
    with pytest.raises(Exception):
        await match_fyrst_booking(
            booking_id='bt-fyrst-open',
            body=FyrstMatchRequest(expense_id='exp-acme-jan', confirmed=True),
            v2_db=db,
        )

    await db.rollback()
    await db.execute('UPDATE bank_transaction SET direction = NULL WHERE id = ?', ('bt-fyrst-open',))
    await db.commit()
    null_review = await list_fyrst_matching_review(year=2026, status='unmatched', limit=20, v2_db=db)
    assert null_review.items[0].expense_suggestions == []
    with pytest.raises(Exception):
        await match_fyrst_booking(
            booking_id='bt-fyrst-open',
            body=FyrstMatchRequest(expense_id='exp-acme-jan', confirmed=True),
            v2_db=db,
        )

    bank = await (await db.execute('SELECT status, expense_id FROM bank_transaction WHERE id = ?', ('bt-fyrst-open',))).fetchone()
    assert bank['status'] == 'unmatched'
    assert bank['expense_id'] is None

    await db.close()


@pytest.mark.asyncio
async def test_fyrst_matching_ignore_and_undo_are_audited_status_changes():
    db = await _setup_db()
    await _seed_match_fixture(db)

    ignored = await ignore_fyrst_booking_route(
        booking_id='bt-fyrst-open',
        body=FyrstIgnoreRequest(confirmed=True, reason='Privat'),
        v2_db=db,
    )
    await db.commit()
    undo = await undo_fyrst_booking_route(
        booking_id='bt-fyrst-open',
        body=FyrstUndoRequest(confirmed=True),
        v2_db=db,
    )

    bank = await (await db.execute('SELECT status, vendor_id, expense_id FROM bank_transaction WHERE id = ?', ('bt-fyrst-open',))).fetchone()
    audit_count = await (await db.execute('SELECT COUNT(*) AS n FROM audit_log WHERE entity_type = ?', ('bank_transaction',))).fetchone()
    assert ignored.status == 'ignored'
    assert undo.status == 'unmatched'
    assert bank['status'] == 'unmatched'
    assert bank['vendor_id'] is None
    assert bank['expense_id'] is None
    assert audit_count['n'] == 2

    await db.close()


@pytest.mark.asyncio
async def test_fyrst_matching_rolls_back_when_audit_fails():
    db = await _setup_db()
    await _seed_match_fixture(db)
    await db.execute('DROP TABLE audit_log')
    await db.execute(
        """
        CREATE TABLE audit_log (
          id TEXT PRIMARY KEY,
          entity_type TEXT NOT NULL,
          entity_id TEXT NOT NULL,
          action TEXT NOT NULL CHECK (action = 'create'),
          actor TEXT,
          before_json TEXT,
          after_json TEXT,
          reason TEXT
        )
        """
    )
    await db.commit()

    with pytest.raises(aiosqlite.IntegrityError):
        await match_fyrst_booking_to_expense(
            db,
            booking_id='bt-fyrst-open',
            expense_id='exp-acme-jan',
            confirmed=True,
        )
    await db.rollback()

    bank = await (await db.execute('SELECT status, vendor_id, expense_id FROM bank_transaction WHERE id = ?', ('bt-fyrst-open',))).fetchone()
    assert bank['status'] == 'unmatched'
    assert bank['vendor_id'] is None
    assert bank['expense_id'] is None

    await db.close()


async def _seed_datev_booking(db: aiosqlite.Connection, booking_id: str = 'bt-datev-open') -> None:
    await db.execute(
        """
        INSERT INTO bank_transaction
          (id, date, month, year, counterparty, purpose, amount, status, source_file, import_key, direction)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (booking_id, '2026-01-10', 1, 2026, 'ACME GmbH', 'Hosting Januar', 14.68, 'unmatched', 'kontobewegungen_export (1).csv', 'bank-key-datev-jan', 'outflow'),
    )
    await db.commit()


@pytest.mark.asyncio
async def test_datev_importierte_bankzeile_erscheint_in_der_matching_review():
    db = await _setup_db()
    await _seed_match_fixture(db)
    await _seed_datev_booking(db)

    result = await list_fyrst_matching_review(year=2026, status='unmatched', limit=20, v2_db=db)

    ids = {item.id for item in result.items}
    assert 'bt-datev-open' in ids
    assert result.summary.unmatched_count == 2

    await db.close()


@pytest.mark.asyncio
async def test_datev_bankzeile_matching_setzt_status_expense_und_audit():
    db = await _setup_db()
    await _seed_match_fixture(db)
    await _seed_datev_booking(db)

    result = await match_fyrst_booking(
        booking_id='bt-datev-open',
        body=FyrstMatchRequest(expense_id='exp-acme-jan', confirmed=True),
        v2_db=db,
    )

    bank = await (await db.execute('SELECT status, vendor_id, expense_id FROM bank_transaction WHERE id = ?', ('bt-datev-open',))).fetchone()
    audit_count = await (await db.execute(
        "SELECT COUNT(*) AS n FROM audit_log WHERE entity_type = 'bank_transaction' AND entity_id = ?",
        ('bt-datev-open',),
    )).fetchone()
    assert result.status == 'matched'
    assert bank['status'] == 'matched'
    assert bank['vendor_id'] == 'ven-acme'
    assert bank['expense_id'] == 'exp-acme-jan'
    assert audit_count['n'] == 1

    await db.close()


@pytest.mark.asyncio
async def test_datev_bankzeile_ignore_setzt_status_und_audit():
    db = await _setup_db()
    await _seed_match_fixture(db)
    await _seed_datev_booking(db)

    result = await ignore_fyrst_booking_route(
        booking_id='bt-datev-open',
        body=FyrstIgnoreRequest(confirmed=True, reason='Privat'),
        v2_db=db,
    )

    bank = await (await db.execute('SELECT status FROM bank_transaction WHERE id = ?', ('bt-datev-open',))).fetchone()
    audit_count = await (await db.execute(
        "SELECT COUNT(*) AS n FROM audit_log WHERE entity_type = 'bank_transaction' AND entity_id = ?",
        ('bt-datev-open',),
    )).fetchone()
    assert result.status == 'ignored'
    assert bank['status'] == 'ignored'
    assert audit_count['n'] == 1

    await db.close()


@pytest.mark.asyncio
async def test_datev_bankzeile_undo_setzt_zurueck_auf_unmatched():
    db = await _setup_db()
    await _seed_match_fixture(db)
    await _seed_datev_booking(db)
    await match_fyrst_booking(
        booking_id='bt-datev-open',
        body=FyrstMatchRequest(expense_id='exp-acme-jan', confirmed=True),
        v2_db=db,
    )
    await db.commit()

    undo = await undo_fyrst_booking_route(
        booking_id='bt-datev-open',
        body=FyrstUndoRequest(confirmed=True),
        v2_db=db,
    )

    bank = await (await db.execute('SELECT status, vendor_id, expense_id FROM bank_transaction WHERE id = ?', ('bt-datev-open',))).fetchone()
    assert undo.status == 'unmatched'
    assert bank['status'] == 'unmatched'
    assert bank['vendor_id'] is None
    assert bank['expense_id'] is None

    await db.close()


@pytest.mark.asyncio
async def test_fremde_bankzeile_bleibt_vom_fyrst_matching_ausgeschlossen():
    db = await _setup_db()
    await _seed_match_fixture(db)
    await db.execute(
        """
        INSERT INTO bank_transaction
          (id, date, month, year, counterparty, purpose, amount, status, source_file, import_key, direction)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        ('bt-lexoffice-1', '2026-01-10', 1, 2026, 'ACME GmbH', 'Hosting Januar', 14.68, 'unmatched', 'lexoffice.csv', 'bank-key-lexoffice-jan', 'outflow'),
    )
    await db.commit()

    review = await list_fyrst_matching_review(year=2026, status='unmatched', limit=20, v2_db=db)
    ids = {item.id for item in review.items}
    assert 'bt-lexoffice-1' not in ids

    with pytest.raises(Exception):
        await match_fyrst_booking(
            booking_id='bt-lexoffice-1',
            body=FyrstMatchRequest(expense_id='exp-acme-jan', confirmed=True),
            v2_db=db,
        )

    bank = await (await db.execute('SELECT status FROM bank_transaction WHERE id = ?', ('bt-lexoffice-1',))).fetchone()
    assert bank['status'] == 'unmatched'

    await db.close()


@pytest.mark.asyncio
async def test_datev_praefix_ohne_kontobewegungen_source_ist_matchbar():
    db = await _setup_db()
    await _seed_match_fixture(db)
    await db.execute(
        """
        INSERT INTO bank_transaction
          (id, date, month, year, counterparty, purpose, amount, status, source_file, import_key, direction)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        ('bt-datev-nur-praefix', '2026-01-10', 1, 2026, 'ACME GmbH', 'Hosting Januar', 14.68, 'unmatched', 'sonstiger_import.csv', 'bank-key-datev-praefix', 'outflow'),
    )
    await db.commit()

    review = await list_fyrst_matching_review(year=2026, status='unmatched', limit=20, v2_db=db)
    ids = {item.id for item in review.items}
    assert 'bt-datev-nur-praefix' in ids

    result = await match_fyrst_booking(
        booking_id='bt-datev-nur-praefix',
        body=FyrstMatchRequest(expense_id='exp-acme-jan', confirmed=True),
        v2_db=db,
    )
    bank = await (await db.execute('SELECT status FROM bank_transaction WHERE id = ?', ('bt-datev-nur-praefix',))).fetchone()
    assert result.status == 'matched'
    assert bank['status'] == 'matched'

    await db.close()


@pytest.mark.asyncio
async def test_kontobewegungen_source_ohne_datev_praefix_ist_matchbar():
    db = await _setup_db()
    await _seed_match_fixture(db)
    await db.execute(
        """
        INSERT INTO bank_transaction
          (id, date, month, year, counterparty, purpose, amount, status, source_file, import_key, direction)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        ('bt-legacy-1', '2026-01-10', 1, 2026, 'ACME GmbH', 'Hosting Januar', 14.68, 'unmatched', 'kontobewegungen_export (2).csv', 'bank-key-legacy', 'outflow'),
    )
    await db.commit()

    review = await list_fyrst_matching_review(year=2026, status='unmatched', limit=20, v2_db=db)
    ids = {item.id for item in review.items}
    assert 'bt-legacy-1' in ids

    result = await match_fyrst_booking(
        booking_id='bt-legacy-1',
        body=FyrstMatchRequest(expense_id='exp-acme-jan', confirmed=True),
        v2_db=db,
    )
    bank = await (await db.execute('SELECT status FROM bank_transaction WHERE id = ?', ('bt-legacy-1',))).fetchone()
    assert result.status == 'matched'
    assert bank['status'] == 'matched'

    await db.close()


async def _ensure_belegtransaktion_table(db: aiosqlite.Connection) -> None:
    # Eigenständige Tabelle nur für diese Testdatei: _setup_db() bleibt bewusst ohne
    # belegtransaktion, weil test_finance_cockpit_tax_payments.py _setup_db() importiert
    # und dort selbst (mit anderem Schema) CREATE TABLE belegtransaktion ausführt.
    await db.executescript(
        """
        CREATE TABLE IF NOT EXISTS belegtransaktion (
          id TEXT PRIMARY KEY,
          type TEXT NOT NULL CHECK (type IN ('expense', 'income', 'sonstige')),
          vendor_id TEXT,
          customer_id TEXT,
          date TEXT NOT NULL,
          month INTEGER NOT NULL,
          year INTEGER NOT NULL,
          invoice_number TEXT,
          brutto REAL,
          netto REAL,
          ust_rate REAL,
          notes TEXT,
          beleg_path TEXT,
          payment_status TEXT NOT NULL DEFAULT 'unknown',
          payment_date TEXT,
          paid_via_bank_transaction_id TEXT REFERENCES bank_transaction(id),
          is_cancelled INTEGER NOT NULL DEFAULT 0
        );
        """
    )


async def _insert_belegtransaktion(
    db: aiosqlite.Connection,
    *,
    id: str,
    type: str = 'expense',
    vendor_id: Optional[str] = 'ven-acme',
    customer_id: Optional[str] = None,
    date: str = '2026-01-10',
    month: int = 1,
    year: int = 2026,
    brutto: Optional[float] = 14.68,
    netto: Optional[float] = 12.34,
    beleg_path: Optional[str] = '/demo/belegtransaktion.pdf',
    notes: Optional[str] = 'Hosting Januar',
    payment_status: str = 'unknown',
    payment_date: Optional[str] = None,
    is_cancelled: int = 0,
) -> None:
    await _ensure_belegtransaktion_table(db)
    await db.execute(
        """
        INSERT INTO belegtransaktion
          (id, type, vendor_id, customer_id, date, month, year, brutto, netto, ust_rate, notes, beleg_path, payment_status, payment_date, is_cancelled)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (id, type, vendor_id, customer_id, date, month, year, brutto, netto, 0.19, notes, beleg_path, payment_status, payment_date, is_cancelled),
    )


@pytest.mark.asyncio
async def test_belegtransaktion_expense_erscheint_getrennt_in_beleg_suggestions():
    db = await _setup_db()
    await _seed_match_fixture(db)
    await _insert_belegtransaktion(db, id='belt-acme-jan')
    await db.commit()

    result = await list_fyrst_matching_review(year=2026, status='unmatched', limit=20, v2_db=db)
    item = result.items[0]
    expense_ids = {s.id for s in item.expense_suggestions}
    beleg_ids = {s.id: s for s in item.beleg_suggestions}
    # expense_suggestions bleibt homogen (nur echte Expenses) - kein belegtransaktion-Eintrag darin.
    assert 'belt-acme-jan' not in expense_ids
    assert 'exp-acme-jan' in expense_ids
    # beleg_suggestions ist das neue, additive Feld nur für belegtransaktion-Kandidaten.
    assert 'belt-acme-jan' in beleg_ids
    assert beleg_ids['belt-acme-jan'].source == 'belegtransaktion'

    await db.close()


@pytest.mark.asyncio
async def test_belegtransaktion_income_und_stornierte_erscheinen_nie_als_kandidaten():
    db = await _setup_db()
    await _seed_match_fixture(db)
    await _insert_belegtransaktion(db, id='belt-storniert', is_cancelled=1)
    await _insert_belegtransaktion(db, id='belt-income', type='income', vendor_id=None, customer_id='cust-1')
    await db.commit()

    result = await list_fyrst_matching_review(year=2026, status='unmatched', limit=20, v2_db=db)
    beleg_suggestion_ids = {s.id for s in result.items[0].beleg_suggestions}
    assert 'belt-storniert' not in beleg_suggestion_ids
    assert 'belt-income' not in beleg_suggestion_ids

    await db.close()


@pytest.mark.asyncio
async def test_fyrst_matching_ueber_belegtransaktion_setzt_link_und_haelt_expense_id_null():
    db = await _setup_db()
    await _seed_match_fixture(db)
    await _insert_belegtransaktion(db, id='belt-acme-jan')
    await db.commit()

    result = await match_fyrst_booking(
        booking_id='bt-fyrst-open',
        body=FyrstMatchRequest(belegtransaktion_id='belt-acme-jan', confirmed=True),
        v2_db=db,
    )

    bank = await (await db.execute('SELECT status, vendor_id, expense_id FROM bank_transaction WHERE id = ?', ('bt-fyrst-open',))).fetchone()
    beleg = await (await db.execute(
        'SELECT paid_via_bank_transaction_id, payment_status, payment_date FROM belegtransaktion WHERE id = ?',
        ('belt-acme-jan',),
    )).fetchone()
    audit_bank = await (await db.execute('SELECT COUNT(*) AS n FROM audit_log WHERE entity_type = ?', ('bank_transaction',))).fetchone()
    audit_beleg = await (await db.execute('SELECT COUNT(*) AS n FROM audit_log WHERE entity_type = ?', ('belegtransaktion',))).fetchone()

    assert result.status == 'matched'
    assert result.belegtransaktion_id == 'belt-acme-jan'
    assert result.expense_id is None
    assert bank['status'] == 'matched'
    assert bank['vendor_id'] == 'ven-acme'
    assert bank['expense_id'] is None
    assert beleg['paid_via_bank_transaction_id'] == 'bt-fyrst-open'
    assert beleg['payment_status'] == 'paid'
    assert beleg['payment_date'] == '2026-01-10'
    assert audit_bank['n'] == 1
    assert audit_beleg['n'] == 1

    await db.close()


@pytest.mark.asyncio
async def test_fyrst_matching_belegtransaktion_blockt_zweite_verknuepfung_derselben_belegtransaktion():
    db = await _setup_db()
    await _seed_match_fixture(db)
    await db.execute(
        """
        INSERT INTO bank_transaction
          (id, date, month, year, counterparty, purpose, amount, status, source_file, import_key, direction)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        ('bt-fyrst-zweite', '2026-01-11', 1, 2026, 'ACME GmbH', 'Hosting Januar', 14.68, 'unmatched', 'FYRST.csv', 'bank-key-zweite', 'outflow'),
    )
    await _insert_belegtransaktion(db, id='belt-acme-jan')
    await db.commit()

    await match_fyrst_booking(
        booking_id='bt-fyrst-open',
        body=FyrstMatchRequest(belegtransaktion_id='belt-acme-jan', confirmed=True),
        v2_db=db,
    )
    await db.commit()

    with pytest.raises(Exception):
        await match_fyrst_booking(
            booking_id='bt-fyrst-zweite',
            body=FyrstMatchRequest(belegtransaktion_id='belt-acme-jan', confirmed=True),
            v2_db=db,
        )

    bank_zweite = await (await db.execute('SELECT status, expense_id FROM bank_transaction WHERE id = ?', ('bt-fyrst-zweite',))).fetchone()
    assert bank_zweite['status'] == 'unmatched'
    assert bank_zweite['expense_id'] is None

    await db.close()


@pytest.mark.asyncio
async def test_fyrst_matching_payload_verlangt_genau_ein_ziel_expense_oder_belegtransaktion():
    db = await _setup_db()
    await _seed_match_fixture(db)
    await _insert_belegtransaktion(db, id='belt-acme-jan')
    await db.commit()

    with pytest.raises(Exception):
        await match_fyrst_booking(
            booking_id='bt-fyrst-open',
            body=FyrstMatchRequest(confirmed=True),
            v2_db=db,
        )

    with pytest.raises(Exception):
        await match_fyrst_booking(
            booking_id='bt-fyrst-open',
            body=FyrstMatchRequest(expense_id='exp-acme-jan', belegtransaktion_id='belt-acme-jan', confirmed=True),
            v2_db=db,
        )

    bank = await (await db.execute('SELECT status FROM bank_transaction WHERE id = ?', ('bt-fyrst-open',))).fetchone()
    assert bank['status'] == 'unmatched'

    await db.close()


@pytest.mark.asyncio
async def test_fyrst_undo_stellt_vorherigen_payment_status_der_belegtransaktion_wieder_her():
    db = await _setup_db()
    await _seed_match_fixture(db)
    await _insert_belegtransaktion(db, id='belt-acme-jan', payment_status='paid', payment_date='2025-12-20')
    await db.commit()

    await match_fyrst_booking(
        booking_id='bt-fyrst-open',
        body=FyrstMatchRequest(belegtransaktion_id='belt-acme-jan', confirmed=True),
        v2_db=db,
    )
    await db.commit()

    await undo_fyrst_booking_route(
        booking_id='bt-fyrst-open',
        body=FyrstUndoRequest(confirmed=True),
        v2_db=db,
    )

    beleg = await (await db.execute(
        'SELECT paid_via_bank_transaction_id, payment_status, payment_date FROM belegtransaktion WHERE id = ?',
        ('belt-acme-jan',),
    )).fetchone()
    bank = await (await db.execute('SELECT status, vendor_id, expense_id FROM bank_transaction WHERE id = ?', ('bt-fyrst-open',))).fetchone()

    assert beleg['paid_via_bank_transaction_id'] is None
    assert beleg['payment_status'] == 'paid'
    assert beleg['payment_date'] == '2025-12-20'
    assert bank['status'] == 'unmatched'
    assert bank['vendor_id'] is None
    assert bank['expense_id'] is None

    await db.close()


@pytest.mark.asyncio
async def test_fyrst_matching_review_zeigt_belegtransaktion_match_als_matched_mit_beleg():
    db = await _setup_db()
    await _seed_match_fixture(db)
    await _insert_belegtransaktion(db, id='belt-acme-jan')
    await db.commit()
    await match_fyrst_booking(
        booking_id='bt-fyrst-open',
        body=FyrstMatchRequest(belegtransaktion_id='belt-acme-jan', confirmed=True),
        v2_db=db,
    )
    await db.commit()

    review = await list_fyrst_matching_review(year=2026, status='matched', limit=20, v2_db=db)
    item = review.items[0]
    assert item.reconciliation_status == 'matched_with_receipt'
    assert item.receipt_check == 'ok'
    assert item.belegtransaktion_detail is not None
    assert item.belegtransaktion_detail.id == 'belt-acme-jan'
    assert item.belegtransaktion_detail.beleg_path == '/demo/belegtransaktion.pdf'
    assert review.summary.missing_receipt_count == 0

    await db.close()


@pytest.mark.asyncio
async def test_fyrst_matching_review_belegtransaktion_ohne_belegpfad_ist_klaerfall():
    db = await _setup_db()
    await _seed_match_fixture(db)
    await _insert_belegtransaktion(db, id='belt-ohne-beleg', beleg_path=None)
    await db.commit()
    await match_fyrst_booking(
        booking_id='bt-fyrst-open',
        body=FyrstMatchRequest(belegtransaktion_id='belt-ohne-beleg', confirmed=True),
        v2_db=db,
    )
    await db.commit()

    review = await list_fyrst_matching_review(year=2026, status='matched', limit=20, v2_db=db)
    item = review.items[0]
    assert item.reconciliation_status == 'missing_receipt'
    assert item.receipt_check == 'missing'

    await db.close()


@pytest.mark.asyncio
async def test_beleg_gematchte_bankzeile_zaehlt_nicht_als_unmatched_fuer_coverage():
    db = await _setup_db()
    await _seed_match_fixture(db)
    await _insert_belegtransaktion(db, id='belt-acme-jan')
    await db.commit()
    await match_fyrst_booking(
        booking_id='bt-fyrst-open',
        body=FyrstMatchRequest(belegtransaktion_id='belt-acme-jan', confirmed=True),
        v2_db=db,
    )
    await db.commit()

    # Coverage-Bedingung aus finance_cockpit_repo._fetch_expense_coverage_months:
    # SUM(CASE WHEN status = 'unmatched' AND expense_id IS NULL THEN 1 ELSE 0 END)
    row = await (await db.execute(
        "SELECT SUM(CASE WHEN status = 'unmatched' AND expense_id IS NULL THEN 1 ELSE 0 END) AS unmatched_count "
        "FROM bank_transaction WHERE id = 'bt-fyrst-open'",
    )).fetchone()
    assert row['unmatched_count'] == 0

    await db.close()


@pytest.mark.asyncio
async def test_fyrst_undo_bricht_ab_wenn_kein_passender_audit_eintrag_fuer_belegtransaktion_existiert():
    db = await _setup_db()
    await _seed_match_fixture(db)
    await _insert_belegtransaktion(db, id='belt-acme-jan', payment_status='paid', payment_date='2025-12-20')
    await db.commit()

    # Link ohne zugehörigen Audit-Eintrag simulieren (z.B. Altdaten-Migration statt über
    # match_fyrst_booking_to_belegtransaktion, das den validierbaren Audit-Eintrag schreibt).
    await db.execute(
        "UPDATE belegtransaktion SET paid_via_bank_transaction_id = ? WHERE id = ?",
        ('bt-fyrst-open', 'belt-acme-jan'),
    )
    await db.execute(
        "UPDATE bank_transaction SET status = 'matched', vendor_id = 'ven-acme' WHERE id = ?",
        ('bt-fyrst-open',),
    )
    await db.commit()

    with pytest.raises(Exception):
        await undo_fyrst_booking_route(
            booking_id='bt-fyrst-open',
            body=FyrstUndoRequest(confirmed=True),
            v2_db=db,
        )

    beleg = await (await db.execute(
        'SELECT paid_via_bank_transaction_id, payment_status, payment_date FROM belegtransaktion WHERE id = ?',
        ('belt-acme-jan',),
    )).fetchone()
    bank = await (await db.execute('SELECT status, vendor_id FROM bank_transaction WHERE id = ?', ('bt-fyrst-open',))).fetchone()

    # Fail-safe: Zustand bleibt exakt unverändert - kein erfundener Vorzustand, keine Teil-Änderung.
    assert beleg['paid_via_bank_transaction_id'] == 'bt-fyrst-open'
    assert beleg['payment_status'] == 'paid'
    assert beleg['payment_date'] == '2025-12-20'
    assert bank['status'] == 'matched'
    assert bank['vendor_id'] == 'ven-acme'

    await db.close()


@pytest.mark.asyncio
async def test_beleg_matcher_preview_zeigt_belegtransaktion_match_mit_korrekter_beleg_referenz():
    db = await _setup_db()
    await _seed_match_fixture(db)
    await _insert_belegtransaktion(db, id='belt-acme-jan')
    await db.commit()
    await match_fyrst_booking(
        booking_id='bt-fyrst-open',
        body=FyrstMatchRequest(belegtransaktion_id='belt-acme-jan', confirmed=True),
        v2_db=db,
    )
    await db.commit()

    preview = await build_live_matcher_preview(db, '2026-01')
    row = next(r for r in preview['rows'] if r['booking_id'] == 'bt-fyrst-open')

    assert row['status'] == ST_BELEG_VERKNUEPFT
    assert row['beleg_id'] == 'belt-acme-jan'
    assert 'Belegtransaktion' in row['matching_basis']
    assert row['reconciliation_status'] == 'matched_with_receipt'

    await db.close()


@pytest.mark.asyncio
async def test_belegtransaktion_schema_gate_bleibt_geschlossen_bei_unvollstaendigem_schema():
    db = await _setup_db()
    await _seed_match_fixture(db)
    # Unvollständiges Schema: is_cancelled fehlt bewusst (ältere/andere Fixture-Variante,
    # analog zu test_finance_cockpit_tax_payments.py / test_live_rechner_preview.py).
    await db.executescript(
        """
        CREATE TABLE belegtransaktion (
          id TEXT PRIMARY KEY,
          type TEXT NOT NULL,
          vendor_id TEXT,
          date TEXT NOT NULL,
          month INTEGER NOT NULL,
          year INTEGER NOT NULL,
          brutto REAL,
          netto REAL,
          ust_rate REAL,
          notes TEXT,
          beleg_path TEXT,
          payment_status TEXT NOT NULL DEFAULT 'unknown',
          payment_date TEXT,
          paid_via_bank_transaction_id TEXT
        );
        """
    )
    await db.execute(
        """
        INSERT INTO belegtransaktion (id, type, vendor_id, date, month, year, brutto, netto, ust_rate, beleg_path)
        VALUES (?, 'expense', ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        ('belt-acme-jan', 'ven-acme', '2026-01-10', 1, 2026, 14.68, 12.34, 0.19, '/demo/beleg.pdf'),
    )
    await db.commit()

    result = await list_fyrst_matching_review(year=2026, status='unmatched', limit=20, v2_db=db)
    item = result.items[0]
    assert item.belegtransaktion_detail is None
    assert item.beleg_suggestions == []

    with pytest.raises(Exception):
        await match_fyrst_booking(
            booking_id='bt-fyrst-open',
            body=FyrstMatchRequest(belegtransaktion_id='belt-acme-jan', confirmed=True),
            v2_db=db,
        )

    await db.close()


@pytest.mark.asyncio
async def test_fyrst_undo_bricht_ab_bei_unvollstaendigem_vorzustand_im_audit_log():
    db = await _setup_db()
    await _seed_match_fixture(db)
    await _insert_belegtransaktion(db, id='belt-acme-jan', payment_status='paid', payment_date='2025-12-20')
    await db.commit()

    await match_fyrst_booking(
        booking_id='bt-fyrst-open',
        body=FyrstMatchRequest(belegtransaktion_id='belt-acme-jan', confirmed=True),
        v2_db=db,
    )
    await db.commit()

    # Simuliert einen Audit-Eintrag mit unvollständigem before_json (nur paid_via_bank_transaction_id,
    # z.B. ältere Audit-Historie vor diesem Feature) als neuesten Eintrag für diese Belegtransaktion -
    # ein Teil-Snapshot darf NIE zu payment_status='unknown'-Überschreibung führen.
    await db.execute(
        """
        INSERT INTO audit_log (id, entity_type, entity_id, action, before_json, after_json, reason)
        VALUES (?, 'belegtransaktion', ?, 'update', ?, ?, 'Teil-Snapshot Test')
        """,
        (
            'audit-teil-snapshot',
            'belt-acme-jan',
            json.dumps({'paid_via_bank_transaction_id': None}),
            json.dumps({'paid_via_bank_transaction_id': 'bt-fyrst-open'}),
        ),
    )
    await db.commit()

    with pytest.raises(Exception):
        await undo_fyrst_booking_route(
            booking_id='bt-fyrst-open',
            body=FyrstUndoRequest(confirmed=True),
            v2_db=db,
        )

    beleg = await (await db.execute(
        'SELECT paid_via_bank_transaction_id, payment_status, payment_date FROM belegtransaktion WHERE id = ?',
        ('belt-acme-jan',),
    )).fetchone()
    bank = await (await db.execute('SELECT status FROM bank_transaction WHERE id = ?', ('bt-fyrst-open',))).fetchone()

    # Fail-safe: Zustand bleibt exakt der Nach-Match-Stand - kein Teil-Rückbau, keine 'unknown'-Überschreibung.
    assert beleg['paid_via_bank_transaction_id'] == 'bt-fyrst-open'
    assert beleg['payment_status'] == 'paid'
    assert beleg['payment_date'] == '2026-01-10'
    assert bank['status'] == 'matched'

    await db.close()
