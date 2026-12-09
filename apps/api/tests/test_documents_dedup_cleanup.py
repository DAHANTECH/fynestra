from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.database import get_v2_db
from app.main import app
from app.repositories.document_dedup_repo import cleanup_document_duplicates
from test_receipt_booking_link import _setup_db


async def _insert_receipt(
    db,
    receipt_id: str,
    file_path: Path,
    *,
    status: str = 'pending',
    notes: str = '',
) -> None:
    await db.execute(
        """
        INSERT INTO receipt
          (id, file_path, mime_type, invoice_number, document_date, gross_amount, vat_amount, status, notes)
        VALUES (?, ?, 'application/pdf', 'INV-1', '2026-01-10', 119.0, 19.0, ?, ?)
        """,
        (receipt_id, str(file_path), status, notes),
    )


@pytest.mark.asyncio
async def test_document_dedup_merges_same_legacy_file_and_repoints_receipt_references(tmp_path: Path):
    db = await _setup_db()
    first_file = tmp_path / 'erste-rechnung.pdf'
    second_file = tmp_path / 'kopie-rechnung.pdf'
    content = b'%PDF-1.4\nsame receipt bytes\n'
    first_file.write_bytes(content)
    second_file.write_bytes(content)

    await _insert_receipt(db, 'rec-canonical', first_file, status='linked', notes='Kanonische Notiz')
    await _insert_receipt(db, 'rec-copy', second_file, notes='Kopierte Notiz')
    await db.execute(
        """
        INSERT INTO expense
          (id, vendor_id, category_id, amount_netto, vat_rate, date, month, year, receipt_id)
        VALUES ('exp-linked', 'ven-acme', 'cat-hosting', 100.0, 0.19, '2026-01-10', 1, 2026, 'rec-canonical')
        """
    )
    await db.execute(
        """
        INSERT INTO receipt_task
          (id, source, expense_id, status, resolved_receipt_id)
        VALUES ('rt-copy', 'fyrst_matching', 'exp-linked', 'resolved', 'rec-copy')
        """
    )
    await db.execute(
        """
        INSERT INTO document_match_review
          (id, bank_transaction_id, suggestion_id, status, suggestion_kind, suggestion_source, confidence, receipt_id)
        VALUES ('dmr-copy', 'bt-x', 'receipt:rec-copy', 'confirmed', 'receipt_candidate', 'receipt', 95, 'rec-copy')
        """
    )
    await db.execute(
        """
        INSERT INTO document_match_suggestion
          (id, bank_transaction_id, suggestion_id, suggestion_kind, suggestion_source, confidence, label, detail, receipt_id)
        VALUES ('dms-copy', 'bt-x', 'receipt:rec-copy', 'receipt_candidate', 'receipt', 95, 'Beleg', 'Kopie', 'rec-copy')
        """
    )
    await db.commit()

    dry_run = await cleanup_document_duplicates(db, apply=False)
    result = await cleanup_document_duplicates(db, apply=True)
    second_run = await cleanup_document_duplicates(db, apply=True)

    receipts = await (await db.execute('SELECT id, file_sha256, notes FROM receipt ORDER BY id')).fetchall()
    task = await (await db.execute('SELECT resolved_receipt_id FROM receipt_task WHERE id = ?', ('rt-copy',))).fetchone()
    review = await (await db.execute(
        'SELECT receipt_id, suggestion_id FROM document_match_review WHERE id = ?',
        ('dmr-copy',),
    )).fetchone()
    suggestion = await (await db.execute(
        'SELECT receipt_id, suggestion_id FROM document_match_suggestion WHERE id = ?',
        ('dms-copy',),
    )).fetchone()
    audits = await (await db.execute(
        "SELECT entity_type, action, reason FROM audit_log WHERE entity_type IN ('receipt', 'document_dedup_cleanup')"
    )).fetchall()

    assert dry_run.applied is False
    assert dry_run.duplicate_groups_found == 1
    assert result.receipts_merged == 1
    assert result.receipt_hashes_backfilled == 0
    assert second_run.receipts_merged == 0
    assert len(receipts) == 1
    assert receipts[0]['id'] == 'rec-canonical'
    assert len(receipts[0]['file_sha256']) == 64
    assert 'Kanonische Notiz' in receipts[0]['notes']
    assert 'Kopierte Notiz' in receipts[0]['notes']
    assert task['resolved_receipt_id'] == 'rec-canonical'
    assert review['receipt_id'] == 'rec-canonical'
    assert review['suggestion_id'] == 'receipt:rec-canonical'
    assert suggestion['receipt_id'] == 'rec-canonical'
    assert suggestion['suggestion_id'] == 'receipt:rec-canonical'
    assert any(row['action'] == 'tombstone' and 'Dublettenbereinigung' in row['reason'] for row in audits)
    assert any(row['entity_type'] == 'document_dedup_cleanup' for row in audits)

    await db.close()


@pytest.mark.asyncio
async def test_document_dedup_merges_conflicting_match_reference_rows_without_losing_canonical_review(tmp_path: Path):
    db = await _setup_db()
    first_file = tmp_path / 'review-canonical.pdf'
    second_file = tmp_path / 'review-copy.pdf'
    content = b'%PDF-1.4\nsame receipt review bytes\n'
    first_file.write_bytes(content)
    second_file.write_bytes(content)

    await _insert_receipt(db, 'rec-review-a', first_file)
    await _insert_receipt(db, 'rec-review-b', second_file)
    await db.execute(
        """
        INSERT INTO expense
          (id, vendor_id, category_id, amount_netto, vat_rate, date, month, year, receipt_id)
        VALUES ('exp-review', 'ven-acme', 'cat-hosting', 100.0, 0.19, '2026-01-10', 1, 2026, 'rec-review-a')
        """
    )
    await db.execute(
        """
        INSERT INTO document_match_review
          (id, bank_transaction_id, suggestion_id, status, suggestion_kind, suggestion_source, confidence, receipt_id)
        VALUES ('dmr-canonical', 'bt-review', 'receipt:rec-review-a', 'confirmed', 'receipt_candidate', 'receipt', 95, 'rec-review-a')
        """
    )
    await db.execute(
        """
        INSERT INTO document_match_review
          (id, bank_transaction_id, suggestion_id, status, suggestion_kind, suggestion_source, confidence, receipt_id)
        VALUES ('dmr-duplicate', 'bt-review', 'receipt:rec-review-b', 'rejected', 'receipt_candidate', 'receipt', 80, 'rec-review-b')
        """
    )
    await db.execute(
        """
        INSERT INTO document_match_suggestion
          (id, bank_transaction_id, suggestion_id, suggestion_kind, suggestion_source, confidence, label, detail, receipt_id)
        VALUES ('dms-canonical', 'bt-review', 'receipt:rec-review-a', 'receipt_candidate', 'receipt', 95, 'Beleg', 'Original', 'rec-review-a')
        """
    )
    await db.execute(
        """
        INSERT INTO document_match_suggestion
          (id, bank_transaction_id, suggestion_id, suggestion_kind, suggestion_source, confidence, label, detail, receipt_id)
        VALUES ('dms-duplicate', 'bt-review', 'receipt:rec-review-b', 'receipt_candidate', 'receipt', 80, 'Beleg', 'Kopie', 'rec-review-b')
        """
    )
    await db.execute(
        """
        UPDATE document_match_review
        SET updated_at = '2026-01-10 10:00:00', decided_at = '2026-01-10 10:00:00'
        WHERE id = 'dmr-canonical'
        """
    )
    await db.execute(
        """
        UPDATE document_match_review
        SET updated_at = '2026-01-11 10:00:00', decided_at = '2026-01-11 10:00:00'
        WHERE id = 'dmr-duplicate'
        """
    )
    await db.execute(
        """
        UPDATE document_match_suggestion
        SET status = 'stale', updated_at = '2026-01-10 10:00:00'
        WHERE id = 'dms-canonical'
        """
    )
    await db.execute(
        """
        UPDATE document_match_suggestion
        SET status = 'active', updated_at = '2026-01-11 10:00:00'
        WHERE id = 'dms-duplicate'
        """
    )
    await db.commit()

    result = await cleanup_document_duplicates(db, apply=True)

    reviews = await (await db.execute(
        'SELECT id, suggestion_id, status, receipt_id FROM document_match_review ORDER BY id'
    )).fetchall()
    suggestions = await (await db.execute(
        'SELECT id, suggestion_id, status, confidence, detail, receipt_id FROM document_match_suggestion ORDER BY id'
    )).fetchall()

    assert result.receipts_merged == 1
    assert [(row['id'], row['suggestion_id'], row['status'], row['receipt_id']) for row in reviews] == [
        ('dmr-canonical', 'receipt:rec-review-a', 'rejected', 'rec-review-a'),
    ]
    assert [(row['id'], row['suggestion_id'], row['status'], row['confidence'], row['detail'], row['receipt_id']) for row in suggestions] == [
        ('dms-canonical', 'receipt:rec-review-a', 'active', 80, 'Kopie', 'rec-review-a'),
    ]

    await db.close()


@pytest.mark.asyncio
async def test_document_dedup_does_not_merge_same_file_when_two_expenses_are_linked(tmp_path: Path):
    db = await _setup_db()
    first_file = tmp_path / 'teilzahlung-1.pdf'
    second_file = tmp_path / 'teilzahlung-2.pdf'
    content = b'%PDF-1.4\nsame invoice but two linked expenses\n'
    first_file.write_bytes(content)
    second_file.write_bytes(content)

    await _insert_receipt(db, 'rec-a', first_file, status='linked')
    await _insert_receipt(db, 'rec-b', second_file, status='linked')
    await db.executemany(
        """
        INSERT INTO expense
          (id, vendor_id, category_id, amount_netto, vat_rate, date, month, year, receipt_id)
        VALUES (?, 'ven-acme', 'cat-hosting', 50.0, 0.19, '2026-01-10', 1, 2026, ?)
        """,
        [('exp-a', 'rec-a'), ('exp-b', 'rec-b')],
    )
    await db.commit()

    result = await cleanup_document_duplicates(db, apply=True)

    receipts = await (await db.execute('SELECT id FROM receipt ORDER BY id')).fetchall()
    expenses = await (await db.execute('SELECT id, receipt_id FROM expense ORDER BY id')).fetchall()

    assert result.receipts_merged == 0
    assert result.unsafe_groups_found == 1
    assert [row['id'] for row in receipts] == ['rec-a', 'rec-b']
    assert [(row['id'], row['receipt_id']) for row in expenses] == [('exp-a', 'rec-a'), ('exp-b', 'rec-b')]

    await db.close()


@pytest.mark.asyncio
async def test_document_dedup_does_not_merge_same_file_when_two_receipt_tasks_point_to_different_expenses(tmp_path: Path):
    db = await _setup_db()
    first_file = tmp_path / 'task-a.pdf'
    second_file = tmp_path / 'task-b.pdf'
    content = b'%PDF-1.4\nsame task receipt bytes\n'
    first_file.write_bytes(content)
    second_file.write_bytes(content)

    await _insert_receipt(db, 'rec-task-a', first_file, status='verified')
    await _insert_receipt(db, 'rec-task-b', second_file, status='verified')
    await db.executemany(
        """
        INSERT INTO expense
          (id, vendor_id, category_id, amount_netto, vat_rate, date, month, year, receipt_id)
        VALUES (?, 'ven-acme', 'cat-hosting', 50.0, 0.19, '2026-01-10', 1, 2026, NULL)
        """,
        [('exp-task-a',), ('exp-task-b',)],
    )
    await db.executemany(
        """
        INSERT INTO receipt_task
          (id, source, expense_id, status, resolved_receipt_id)
        VALUES (?, 'fyrst_matching', ?, 'resolved', ?)
        """,
        [('rt-a', 'exp-task-a', 'rec-task-a'), ('rt-b', 'exp-task-b', 'rec-task-b')],
    )
    await db.commit()

    result = await cleanup_document_duplicates(db, apply=True)

    receipts = await (await db.execute('SELECT id FROM receipt ORDER BY id')).fetchall()
    tasks = await (await db.execute('SELECT id, resolved_receipt_id FROM receipt_task ORDER BY id')).fetchall()

    assert result.receipts_merged == 0
    assert result.unsafe_groups_found == 1
    assert [row['id'] for row in receipts] == ['rec-task-a', 'rec-task-b']
    assert [(row['id'], row['resolved_receipt_id']) for row in tasks] == [
        ('rt-a', 'rec-task-a'),
        ('rt-b', 'rec-task-b'),
    ]

    await db.close()


@pytest.mark.asyncio
async def test_document_dedup_preserves_conflicting_duplicate_metadata_in_notes(tmp_path: Path):
    db = await _setup_db()
    first_file = tmp_path / 'metadata-a.pdf'
    second_file = tmp_path / 'metadata-b.pdf'
    content = b'%PDF-1.4\nsame metadata receipt bytes\n'
    first_file.write_bytes(content)
    second_file.write_bytes(content)

    await _insert_receipt(db, 'rec-meta-a', first_file, notes='Original')
    await _insert_receipt(db, 'rec-meta-b', second_file, notes='Kopie')
    await db.execute(
        "UPDATE receipt SET source_external_id = 'drive:file-a' WHERE id = 'rec-meta-a'"
    )
    await db.execute(
        """
        UPDATE receipt
        SET invoice_number = 'INV-2',
            gross_amount = 238.0,
            source_external_id = 'drive:file-b'
        WHERE id = 'rec-meta-b'
        """
    )
    await db.commit()

    result = await cleanup_document_duplicates(db, apply=True)

    receipt = await (await db.execute('SELECT id, notes FROM receipt')).fetchone()

    assert result.receipts_merged == 1
    assert receipt['id'] in {'rec-meta-a', 'rec-meta-b'}
    assert 'Abweichende Dubletten-Metadaten' in receipt['notes']
    assert 'invoice_number' in receipt['notes']
    assert 'gross_amount' in receipt['notes']
    assert 'source_external_id' in receipt['notes']
    assert 'Kopie' in receipt['notes']

    await db.close()


@pytest.mark.asyncio
async def test_document_dedup_reports_business_similar_unhashable_receipts_with_different_paths_as_unsafe():
    db = await _setup_db()
    await db.execute(
        """
        INSERT INTO receipt
          (id, vendor_id, file_path, invoice_number, document_date, gross_amount, vat_amount, status)
        VALUES
          ('rec-business-a', 'ven-acme', '/missing/a.pdf', 'INV-BIZ', '2026-01-10', 119.0, 19.0, 'pending'),
          ('rec-business-b', 'ven-acme', '/missing/b.pdf', 'INV-BIZ', '2026-01-10', 119.0, 19.0, 'pending')
        """
    )
    await db.commit()

    result = await cleanup_document_duplicates(db, apply=False)

    assert result.duplicate_groups_found == 0
    assert result.unsafe_groups_found == 1
    assert result.unsafe_receipt_groups[0].receipt_ids == ['rec-business-a', 'rec-business-b']

    await db.close()


@pytest.mark.asyncio
async def test_document_dedup_removes_redundant_status_events():
    db = await _setup_db()
    await db.executemany(
        """
        INSERT INTO document_source_sync_event
          (id, source, action, status, period_start, period_end, item_count, imported_count, updated_count, message, occurred_at)
        VALUES (?, 'woocommerce', 'sync', 'success', '2026-01-01', '2026-12-31', 10, 0, 10, 'gleich', ?)
        """,
        [
            ('sync-new', '2026-06-21 10:00:00'),
            ('sync-old', '2026-06-21 08:00:00'),
            ('sync-middle', '2026-06-21 09:00:00'),
        ],
    )
    await db.executemany(
        """
        INSERT INTO document_upload_event
          (id, kind, source, filename, item_count, created_count, duplicate_count, rejected_count, occurred_at, scan_path)
        VALUES (?, 'receipt_inbox_upload', 'google_drive_import', 'Inbox', 2, ?, ?, ?, ?, '/Drive/Inbox')
        """,
        [
            ('upload-created', 2, 0, 0, '2026-06-20 22:00:00'),
            ('upload-duplicate-only', 0, 2, 2, '2026-06-20 22:30:00'),
        ],
    )
    await db.commit()

    result = await cleanup_document_duplicates(db, apply=True)

    sync_rows = await (await db.execute('SELECT id FROM document_source_sync_event ORDER BY id')).fetchall()
    upload_rows = await (await db.execute('SELECT id FROM document_upload_event ORDER BY id')).fetchall()

    assert result.source_sync_events_removed == 2
    assert result.upload_events_removed == 1
    assert [row['id'] for row in sync_rows] == ['sync-new']
    assert [row['id'] for row in upload_rows] == ['upload-created']

    await db.close()


@pytest.mark.asyncio
async def test_documents_deduplicate_route_supports_dry_run_and_apply(tmp_path: Path):
    db = await _setup_db()
    first_file = tmp_path / 'route-a.pdf'
    second_file = tmp_path / 'route-b.pdf'
    content = b'%PDF-1.4\nroute duplicate\n'
    first_file.write_bytes(content)
    second_file.write_bytes(content)
    await _insert_receipt(db, 'rec-route-a', first_file)
    await _insert_receipt(db, 'rec-route-b', second_file)
    await db.commit()

    async def override_v2_db():
        yield db

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            dry_run = await client.post('/api/documents/deduplicate', json={'apply': False})
            apply = await client.post('/api/documents/deduplicate', json={'apply': True})
    finally:
        app.dependency_overrides.clear()

    assert dry_run.status_code == 200
    assert dry_run.json()['applied'] is False
    assert dry_run.json()['duplicate_groups_found'] == 1
    assert apply.status_code == 200
    assert apply.json()['applied'] is True
    assert apply.json()['receipts_merged'] == 1

    await db.close()
