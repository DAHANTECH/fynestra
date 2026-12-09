"""Safe duplicate cleanup for the Belege-Zentrale.

The cleanup is intentionally conservative: receipts are only merged when they
share a stable technical identity (content hash, source external id, or a
hashable legacy file). Business-similar rows without that proof are reported as
unsafe and left untouched.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
from pathlib import Path
from typing import Optional
import uuid

import aiosqlite

from app.repositories.audit_repo import append_audit


@dataclass(frozen=True)
class ReceiptDuplicateGroup:
    key: str
    canonical_id: str
    duplicate_ids: list[str]
    reason: str


@dataclass(frozen=True)
class UnsafeDuplicateGroup:
    key: str
    receipt_ids: list[str]
    reason: str


@dataclass
class DocumentDedupCleanupResult:
    applied: bool
    receipts_seen: int = 0
    receipt_duplicate_groups: list[ReceiptDuplicateGroup] = field(default_factory=list)
    unsafe_receipt_groups: list[UnsafeDuplicateGroup] = field(default_factory=list)
    receipts_merged: int = 0
    receipt_hashes_backfilled: int = 0
    upload_events_removed: int = 0
    source_sync_events_removed: int = 0

    @property
    def duplicate_groups_found(self) -> int:
        return len(self.receipt_duplicate_groups)

    @property
    def unsafe_groups_found(self) -> int:
        return len(self.unsafe_receipt_groups)


def _hash_existing_file(file_path: Optional[str]) -> Optional[str]:
    if not file_path:
        return None
    path = Path(file_path)
    try:
        if not path.is_file():
            return None
        hasher = hashlib.sha256()
        with path.open('rb') as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b''):
                hasher.update(chunk)
        return hasher.hexdigest()
    except OSError:
        return None


def _metadata_score(row: aiosqlite.Row) -> int:
    fields = (
        'vendor_id',
        'document_type',
        'file_path',
        'mime_type',
        'invoice_number',
        'document_date',
        'gross_amount',
        'vat_amount',
        'file_sha256',
        'source_external_id',
        'notes',
    )
    return sum(1 for field_name in fields if row[field_name] not in (None, ''))


async def _linked_expense_ids(db: aiosqlite.Connection, receipt_id: str) -> list[str]:
    rows = await (await db.execute(
        """
        SELECT id
        FROM expense
        WHERE receipt_id = ?
        UNION
        SELECT expense_id AS id
        FROM receipt_task
        WHERE resolved_receipt_id = ?
          AND expense_id IS NOT NULL
        ORDER BY id
        """,
        (receipt_id, receipt_id),
    )).fetchall()
    return [str(row['id']) for row in rows]


async def _direct_expense_ids(db: aiosqlite.Connection, receipt_id: str) -> list[str]:
    rows = await (await db.execute(
        'SELECT id FROM expense WHERE receipt_id = ? ORDER BY id',
        (receipt_id,),
    )).fetchall()
    return [str(row['id']) for row in rows]


async def _receipt_rows(db: aiosqlite.Connection) -> list[aiosqlite.Row]:
    db.row_factory = aiosqlite.Row
    return await (await db.execute('SELECT * FROM receipt ORDER BY created_at, id')).fetchall()


async def _build_receipt_groups(
    db: aiosqlite.Connection,
) -> tuple[list[ReceiptDuplicateGroup], list[UnsafeDuplicateGroup], dict[str, str]]:
    rows = await _receipt_rows(db)
    by_id = {str(row['id']): row for row in rows}
    fingerprints: dict[str, list[str]] = {}
    computed_hashes: dict[str, str] = {}

    for row in rows:
        receipt_id = str(row['id'])
        file_hash = row['file_sha256']
        if not file_hash:
            file_hash = _hash_existing_file(row['file_path'])
            if file_hash:
                computed_hashes[receipt_id] = file_hash
        if file_hash:
            fingerprints.setdefault(f'sha256:{file_hash}', []).append(receipt_id)
        source_external_id = row['source_external_id']
        if source_external_id:
            fingerprints.setdefault(f'source:{source_external_id}', []).append(receipt_id)

    duplicate_groups: list[ReceiptDuplicateGroup] = []
    unsafe_groups: list[UnsafeDuplicateGroup] = []
    already_grouped: set[str] = set()

    for key, ids in sorted(fingerprints.items()):
        unique_ids = list(dict.fromkeys(ids))
        if len(unique_ids) < 2 or any(receipt_id in already_grouped for receipt_id in unique_ids):
            continue

        linked_by_receipt = {
            receipt_id: await _linked_expense_ids(db, receipt_id)
            for receipt_id in unique_ids
        }
        direct_linked_by_receipt = {
            receipt_id: await _direct_expense_ids(db, receipt_id)
            for receipt_id in unique_ids
        }
        linked_receipts = [
            receipt_id
            for receipt_id, expense_ids in linked_by_receipt.items()
            if expense_ids
        ]
        all_linked_expenses = sorted({
            expense_id
            for expense_ids in linked_by_receipt.values()
            for expense_id in expense_ids
        })
        if len(linked_receipts) > 1 and len(all_linked_expenses) > 1:
            unsafe_groups.append(UnsafeDuplicateGroup(
                key=key,
                receipt_ids=unique_ids,
                reason='Mehrere identische Receipts sind bereits mit unterschiedlichen Expenses verknuepft.',
            ))
            continue

        canonical_id = sorted(
            unique_ids,
            key=lambda receipt_id: (
                1 if direct_linked_by_receipt[receipt_id] else 0,
                1 if linked_by_receipt[receipt_id] else 0,
                _metadata_score(by_id[receipt_id]),
                by_id[receipt_id]['created_at'] or '',
                receipt_id,
            ),
            reverse=True,
        )[0]
        duplicate_ids = [receipt_id for receipt_id in unique_ids if receipt_id != canonical_id]
        duplicate_groups.append(ReceiptDuplicateGroup(
            key=key,
            canonical_id=canonical_id,
            duplicate_ids=duplicate_ids,
            reason='Stabile technische Identitaet ({})'.format(key.split(':', 1)[0]),
        ))
        already_grouped.update(unique_ids)

    business_fingerprints: dict[str, list[str]] = {}
    for row in rows:
        if str(row['id']) in already_grouped:
            continue
        if row['file_sha256'] or row['source_external_id'] or _hash_existing_file(row['file_path']):
            continue
        key = '|'.join(str(row[field_name] or '').strip().casefold() for field_name in (
            'vendor_id',
            'invoice_number',
            'document_date',
            'gross_amount',
            'vat_amount',
        ))
        if key.replace('|', ''):
            business_fingerprints.setdefault(key, []).append(str(row['id']))

    for key, ids in sorted(business_fingerprints.items()):
        if len(ids) > 1:
            unsafe_groups.append(UnsafeDuplicateGroup(
                key='business:{}'.format(hashlib.sha256(key.encode('utf-8')).hexdigest()[:16]),
                receipt_ids=ids,
                reason='Nur fachlich aehnliche Metadaten ohne technische Datei-/Quellenidentitaet.',
            ))

    return duplicate_groups, unsafe_groups, computed_hashes


def _merge_text(existing: Optional[str], duplicate_id: str, duplicate_notes: Optional[str]) -> Optional[str]:
    if not duplicate_notes:
        return existing
    addition = 'Zusammengefuehrt aus {}:\n{}'.format(duplicate_id, duplicate_notes.strip())
    if not existing:
        return addition
    if addition in existing:
        return existing
    return '{}\n\n{}'.format(existing.rstrip(), addition)


def _merge_conflict_text(existing: Optional[str], duplicate_id: str, conflicts: list[str]) -> Optional[str]:
    if not conflicts:
        return existing
    addition = 'Abweichende Dubletten-Metadaten aus {}:\n{}'.format(
        duplicate_id,
        '\n'.join('- {}'.format(conflict) for conflict in conflicts),
    )
    if not existing:
        return addition
    if addition in existing:
        return existing
    return '{}\n\n{}'.format(existing.rstrip(), addition)


def _metadata_conflicts(canonical: dict[str, object], duplicate: aiosqlite.Row) -> list[str]:
    conflicts: list[str] = []
    for field_name in (
        'vendor_id',
        'document_type',
        'file_path',
        'mime_type',
        'invoice_number',
        'document_date',
        'gross_amount',
        'vat_amount',
        'file_sha256',
        'source_external_id',
        'status',
    ):
        canonical_value = canonical.get(field_name)
        duplicate_value = duplicate[field_name]
        if canonical_value in (None, '') or duplicate_value in (None, ''):
            continue
        if str(canonical_value) != str(duplicate_value):
            conflicts.append('{}: canonical={!r}, duplicate={!r}'.format(
                field_name,
                canonical_value,
                duplicate_value,
            ))
    return conflicts


async def _merge_receipt_group(
    db: aiosqlite.Connection,
    group: ReceiptDuplicateGroup,
    computed_hashes: dict[str, str],
) -> int:
    canonical = await (await db.execute(
        'SELECT * FROM receipt WHERE id = ?',
        (group.canonical_id,),
    )).fetchone()
    if canonical is None:
        return 0

    before = dict(canonical)
    merged = dict(canonical)
    status_rank = {'pending': 0, 'verified': 1, 'linked': 2}

    for duplicate_id in group.duplicate_ids:
        duplicate = await (await db.execute(
            'SELECT * FROM receipt WHERE id = ?',
            (duplicate_id,),
        )).fetchone()
        if duplicate is None:
            continue
        conflicts = _metadata_conflicts(merged, duplicate)
        for field_name in (
            'vendor_id',
            'document_type',
            'file_path',
            'mime_type',
            'invoice_number',
            'document_date',
            'gross_amount',
            'vat_amount',
            'file_sha256',
            'source_external_id',
        ):
            if merged.get(field_name) in (None, '') and duplicate[field_name] not in (None, ''):
                merged[field_name] = duplicate[field_name]
        if merged.get('file_sha256') in (None, ''):
            merged['file_sha256'] = computed_hashes.get(group.canonical_id) or computed_hashes.get(duplicate_id)
        merged['notes'] = _merge_text(merged.get('notes'), duplicate_id, duplicate['notes'])
        merged['notes'] = _merge_conflict_text(merged.get('notes'), duplicate_id, conflicts)
        if status_rank.get(str(duplicate['status']), 0) > status_rank.get(str(merged.get('status')), 0):
            merged['status'] = duplicate['status']

        direct_duplicate_links = await _direct_expense_ids(db, duplicate_id)
        if direct_duplicate_links:
            direct_canonical_links = await _direct_expense_ids(db, group.canonical_id)
            if direct_canonical_links and set(direct_canonical_links) != set(direct_duplicate_links):
                raise ValueError('Unsichere Receipt-Dublette wurde nicht zusammengefuehrt: unterschiedliche Expense-Links.')

        await db.execute(
            'UPDATE expense SET receipt_id = ? WHERE receipt_id = ?',
            (group.canonical_id, duplicate_id),
        )
        await db.execute(
            'UPDATE receipt_task SET resolved_receipt_id = ? WHERE resolved_receipt_id = ?',
            (group.canonical_id, duplicate_id),
        )
        await _rewrite_receipt_match_references(db, duplicate_id, group.canonical_id)
        await append_audit(
            db,
            entity_type='receipt',
            entity_id=duplicate_id,
            action='tombstone',
            before=dict(duplicate),
            after={'merged_into': group.canonical_id, 'dedup_key': group.key},
            reason='Automatische Belege-Dublettenbereinigung: technischer Duplicate wurde zusammengefuehrt.',
        )
        await db.execute('DELETE FROM receipt WHERE id = ?', (duplicate_id,))

    await db.execute(
        """
        UPDATE receipt
        SET vendor_id = ?,
            document_type = ?,
            file_path = ?,
            mime_type = ?,
            invoice_number = ?,
            document_date = ?,
            gross_amount = ?,
            vat_amount = ?,
            file_sha256 = ?,
            source_external_id = ?,
            status = ?,
            notes = ?,
            updated_at = datetime('now')
        WHERE id = ?
        """,
        (
            merged.get('vendor_id'),
            merged.get('document_type'),
            merged.get('file_path'),
            merged.get('mime_type'),
            merged.get('invoice_number'),
            merged.get('document_date'),
            merged.get('gross_amount'),
            merged.get('vat_amount'),
            merged.get('file_sha256'),
            merged.get('source_external_id'),
            merged.get('status'),
            merged.get('notes'),
            group.canonical_id,
        ),
    )
    await append_audit(
        db,
        entity_type='receipt',
        entity_id=group.canonical_id,
        action='update',
        before=before,
        after={**merged, 'dedup_key': group.key, 'merged_receipt_ids': group.duplicate_ids},
        reason='Automatische Belege-Dublettenbereinigung: kanonischer Receipt erhaelt zusammengefuehrte Metadaten.',
    )
    return len(group.duplicate_ids)


async def _rewrite_receipt_match_references(
    db: aiosqlite.Connection,
    duplicate_id: str,
    canonical_id: str,
) -> None:
    old_suggestion_id = 'receipt:{}'.format(duplicate_id)
    new_suggestion_id = 'receipt:{}'.format(canonical_id)
    await _rewrite_receipt_match_table(
        db,
        table='document_match_review',
        duplicate_id=duplicate_id,
        canonical_id=canonical_id,
        old_suggestion_id=old_suggestion_id,
        new_suggestion_id=new_suggestion_id,
    )
    await _rewrite_receipt_match_table(
        db,
        table='document_match_suggestion',
        duplicate_id=duplicate_id,
        canonical_id=canonical_id,
        old_suggestion_id=old_suggestion_id,
        new_suggestion_id=new_suggestion_id,
    )


async def _rewrite_receipt_match_table(
    db: aiosqlite.Connection,
    *,
    table: str,
    duplicate_id: str,
    canonical_id: str,
    old_suggestion_id: str,
    new_suggestion_id: str,
) -> None:
    rows = await (await db.execute(
        """
        SELECT *
        FROM {table}
        WHERE receipt_id = ?
           OR suggestion_id = ?
        ORDER BY bank_transaction_id, id
        """.format(table=table),
        (duplicate_id, old_suggestion_id),
    )).fetchall()
    for row in rows:
        before = dict(row)
        target_suggestion_id = new_suggestion_id if row['suggestion_id'] == old_suggestion_id else row['suggestion_id']
        conflict = await (await db.execute(
            """
            SELECT *
            FROM {table}
            WHERE bank_transaction_id = ?
              AND suggestion_id = ?
              AND id <> ?
            LIMIT 1
            """.format(table=table),
            (row['bank_transaction_id'], target_suggestion_id, row['id']),
        )).fetchone()
        if conflict is not None:
            conflict_before = dict(conflict)
            if _match_row_should_replace(row, conflict):
                await _copy_match_row_payload(
                    db,
                    table=table,
                    source=row,
                    target_id=str(conflict['id']),
                    receipt_id=canonical_id,
                    suggestion_id=target_suggestion_id,
                )
                await append_audit(
                    db,
                    entity_type=table,
                    entity_id=str(conflict['id']),
                    action='update',
                    before=conflict_before,
                    after={
                        **before,
                        'id': conflict['id'],
                        'bank_transaction_id': conflict['bank_transaction_id'],
                        'receipt_id': canonical_id,
                        'suggestion_id': target_suggestion_id,
                    },
                    reason='Automatische Belege-Dublettenbereinigung: neuerer Receipt-Match-Verweis auf kanonische Zeile uebernommen.',
                )
            await append_audit(
                db,
                entity_type=table,
                entity_id=str(row['id']),
                action='tombstone',
                before=before,
                after={
                    'merged_into': conflict['id'],
                    'receipt_id': canonical_id,
                    'suggestion_id': target_suggestion_id,
                },
                reason='Automatische Belege-Dublettenbereinigung: redundanter Receipt-Match-Verweis zusammengefuehrt.',
            )
            await db.execute('DELETE FROM {table} WHERE id = ?'.format(table=table), (row['id'],))
            continue

        await db.execute(
            """
            UPDATE {table}
            SET receipt_id = ?,
                suggestion_id = ?
            WHERE id = ?
            """.format(table=table),
            (canonical_id, target_suggestion_id, row['id']),
        )
        await append_audit(
            db,
            entity_type=table,
            entity_id=str(row['id']),
            action='update',
            before=before,
            after={
                **before,
                'receipt_id': canonical_id,
                'suggestion_id': target_suggestion_id,
            },
            reason='Automatische Belege-Dublettenbereinigung: Receipt-Match-Verweis auf kanonischen Beleg umgeschrieben.',
        )


async def _backfill_unique_hashes(
    db: aiosqlite.Connection,
    computed_hashes: dict[str, str],
    duplicate_groups: list[ReceiptDuplicateGroup],
) -> int:
    grouped_ids = {
        receipt_id
        for group in duplicate_groups
        for receipt_id in [group.canonical_id, *group.duplicate_ids]
    }
    count = 0
    for receipt_id, file_hash in sorted(computed_hashes.items()):
        if receipt_id in grouped_ids:
            continue
        existing = await (await db.execute(
            'SELECT id FROM receipt WHERE file_sha256 = ? AND id <> ? LIMIT 1',
            (file_hash, receipt_id),
        )).fetchone()
        if existing is not None:
            continue
        cursor = await db.execute(
            'UPDATE receipt SET file_sha256 = ?, updated_at = datetime(\'now\') WHERE id = ? AND file_sha256 IS NULL',
            (file_hash, receipt_id),
        )
        if cursor.rowcount:
            count += 1
            await append_audit(
                db,
                entity_type='receipt',
                entity_id=receipt_id,
                action='update',
                before={'file_sha256': None},
                after={'file_sha256': file_hash},
                reason='Automatische Belege-Dublettenbereinigung: Legacy-Dateihash nachgetragen.',
            )
    return count


def _match_row_should_replace(candidate: aiosqlite.Row, current: aiosqlite.Row) -> bool:
    return _match_row_rank(candidate) > _match_row_rank(current)


def _match_row_rank(row: aiosqlite.Row) -> tuple[int, str, str]:
    keys = row.keys()
    status = str(row['status']) if 'status' in keys and row['status'] is not None else ''
    status_rank = {
        'active': 3,
        'confirmed': 2,
        'rejected': 2,
        'follow_up': 2,
        'stale': 0,
    }.get(status, 1 if status else 0)
    timestamp = ''
    for field_name in ('updated_at', 'decided_at', 'created_at'):
        if field_name in keys and row[field_name]:
            timestamp = max(timestamp, str(row[field_name]))
    return status_rank, timestamp, str(row['id'])


async def _copy_match_row_payload(
    db: aiosqlite.Connection,
    *,
    table: str,
    source: aiosqlite.Row,
    target_id: str,
    receipt_id: str,
    suggestion_id: str,
) -> None:
    assignments: list[str] = []
    values: list[object] = []
    for column in source.keys():
        if column in {'id', 'bank_transaction_id'}:
            continue
        assignments.append('{} = ?'.format(column))
        if column == 'receipt_id':
            values.append(receipt_id)
        elif column == 'suggestion_id':
            values.append(suggestion_id)
        else:
            values.append(source[column])
    values.append(target_id)
    await db.execute(
        'UPDATE {table} SET {assignments} WHERE id = ?'.format(
            table=table,
            assignments=', '.join(assignments),
        ),
        values,
    )


async def _duplicate_source_sync_event_rows(db: aiosqlite.Connection) -> list[aiosqlite.Row]:
    return await (await db.execute(
        """
        WITH keyed AS (
          SELECT
            rowid AS event_rowid,
            *,
            COALESCE(period_start, '') AS period_start_key,
            COALESCE(period_end, '') AS period_end_key,
            COALESCE(message, '') AS message_key,
            date(occurred_at) AS event_day,
            COUNT(*) OVER (
              PARTITION BY source, action, status, COALESCE(period_start, ''), COALESCE(period_end, ''),
                item_count, imported_count, updated_count, duplicate_count, fee_count, error_count,
                COALESCE(message, ''), date(occurred_at)
            ) AS duplicate_count_in_group,
            FIRST_VALUE(id) OVER (
              PARTITION BY source, action, status, COALESCE(period_start, ''), COALESCE(period_end, ''),
                item_count, imported_count, updated_count, duplicate_count, fee_count, error_count,
                COALESCE(message, ''), date(occurred_at)
              ORDER BY occurred_at DESC, rowid DESC
            ) AS kept_id
          FROM document_source_sync_event
        )
        SELECT *
        FROM keyed
        WHERE duplicate_count_in_group > 1
          AND id <> kept_id
        ORDER BY source, action, status, event_day, occurred_at, event_rowid
        """
    )).fetchall()


async def _count_duplicate_source_sync_events(db: aiosqlite.Connection) -> int:
    return len(await _duplicate_source_sync_event_rows(db))


async def _remove_duplicate_source_sync_events(db: aiosqlite.Connection) -> int:
    rows = await _duplicate_source_sync_event_rows(db)
    removed = 0
    for row in rows:
        duplicate_id = str(row['id'])
        await append_audit(
            db,
            entity_type='document_source_sync_event',
            entity_id=duplicate_id,
            action='tombstone',
            before=dict(row),
            after={'kept_event_id': row['kept_id']},
            reason='Automatische Belege-Dublettenbereinigung: identischer Quellen-Sync-Status zusammengefuehrt.',
        )
        await db.execute('DELETE FROM document_source_sync_event WHERE id = ?', (duplicate_id,))
        removed += 1
    return removed


async def _redundant_duplicate_only_upload_event_rows(db: aiosqlite.Connection) -> list[aiosqlite.Row]:
    return await (await db.execute(
        """
        SELECT dup.id, created.id AS kept_id
        FROM document_upload_event dup
        JOIN document_upload_event created
          ON created.kind = dup.kind
         AND created.source = dup.source
         AND COALESCE(created.filename, '') = COALESCE(dup.filename, '')
         AND COALESCE(created.file_sha256, '') = COALESCE(dup.file_sha256, '')
         AND COALESCE(created.document_type, '') = COALESCE(dup.document_type, '')
         AND COALESCE(created.period_start, '') = COALESCE(dup.period_start, '')
         AND COALESCE(created.period_end, '') = COALESCE(dup.period_end, '')
         AND COALESCE(created.scan_path, '') = COALESCE(dup.scan_path, '')
         AND date(created.occurred_at) = date(dup.occurred_at)
         AND created.created_count >= dup.item_count
        WHERE dup.created_count = 0
          AND dup.item_count > 0
          AND dup.duplicate_count >= dup.item_count
          AND dup.rejected_count >= dup.item_count
          AND created.id <> dup.id
        """
    )).fetchall()


async def _count_redundant_duplicate_only_upload_events(db: aiosqlite.Connection) -> int:
    return len(await _redundant_duplicate_only_upload_event_rows(db))


async def _remove_redundant_duplicate_only_upload_events(db: aiosqlite.Connection) -> int:
    rows = await _redundant_duplicate_only_upload_event_rows(db)
    removed = 0
    for row in rows:
        duplicate_id = str(row['id'])
        event = await (await db.execute(
            'SELECT * FROM document_upload_event WHERE id = ?',
            (duplicate_id,),
        )).fetchone()
        if event is not None:
            await append_audit(
                db,
                entity_type='document_upload_event',
                entity_id=duplicate_id,
                action='tombstone',
                before=dict(event),
                after={'kept_event_id': row['kept_id']},
                reason='Automatische Belege-Dublettenbereinigung: redundanter Duplicate-only Scan zusammengefuehrt.',
            )
        await db.execute('DELETE FROM document_upload_event WHERE id = ?', (duplicate_id,))
        removed += 1
    return removed


async def cleanup_document_duplicates(
    db: aiosqlite.Connection,
    *,
    apply: bool,
) -> DocumentDedupCleanupResult:
    db.row_factory = aiosqlite.Row

    if not apply:
        receipt_count_row = await (await db.execute('SELECT COUNT(*) AS n FROM receipt')).fetchone()
        duplicate_groups, unsafe_groups, _computed_hashes = await _build_receipt_groups(db)
        result = DocumentDedupCleanupResult(
            applied=apply,
            receipts_seen=int(receipt_count_row['n']),
            receipt_duplicate_groups=duplicate_groups,
            unsafe_receipt_groups=unsafe_groups,
        )
        result.source_sync_events_removed = await _count_duplicate_source_sync_events(db)
        result.upload_events_removed = await _count_redundant_duplicate_only_upload_events(db)
        return result

    await db.execute('BEGIN IMMEDIATE')
    try:
        receipt_count_row = await (await db.execute('SELECT COUNT(*) AS n FROM receipt')).fetchone()
        duplicate_groups, unsafe_groups, computed_hashes = await _build_receipt_groups(db)
        result = DocumentDedupCleanupResult(
            applied=apply,
            receipts_seen=int(receipt_count_row['n']),
            receipt_duplicate_groups=duplicate_groups,
            unsafe_receipt_groups=unsafe_groups,
        )
        for group in duplicate_groups:
            result.receipts_merged += await _merge_receipt_group(db, group, computed_hashes)
        result.receipt_hashes_backfilled = await _backfill_unique_hashes(db, computed_hashes, duplicate_groups)
        result.source_sync_events_removed = await _remove_duplicate_source_sync_events(db)
        result.upload_events_removed = await _remove_redundant_duplicate_only_upload_events(db)
        await append_audit(
            db,
            entity_type='document_dedup_cleanup',
            entity_id='ddc-{}'.format(uuid.uuid4().hex[:12]),
            action='create',
            before=None,
            after={
                'receipts_seen': result.receipts_seen,
                'duplicate_groups_found': result.duplicate_groups_found,
                'unsafe_groups_found': result.unsafe_groups_found,
                'receipts_merged': result.receipts_merged,
                'receipt_hashes_backfilled': result.receipt_hashes_backfilled,
                'upload_events_removed': result.upload_events_removed,
                'source_sync_events_removed': result.source_sync_events_removed,
            },
            reason='Automatische Belege-Dublettenbereinigung ausgefuehrt.',
        )
        await db.commit()
    except Exception:
        await db.rollback()
        raise

    return result
