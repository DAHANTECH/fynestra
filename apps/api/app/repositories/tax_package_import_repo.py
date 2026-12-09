"""Import-Entwuerfe fuer Steuerpakete.

Schreibt ausschliesslich Draft-Tabellen. Echte Buchungen bleiben unangetastet.
"""
from __future__ import annotations

import json
import uuid
from collections import Counter
from dataclasses import dataclass
from typing import Optional

import aiosqlite

from app.repositories.audit_repo import append_audit
from app.services.fyrst_csv_import import FyrstParsedCsv, FyrstParsedRow


@dataclass
class FyrstDraftSummary:
    id: str
    filename: str
    file_sha256: str
    target_year: Optional[int]
    format: str
    status: str
    row_count: int
    valid_count: int
    importable_count: int
    duplicate_count: int
    error_count: int
    total_inflow: float
    total_outflow: float
    covered_months: list[int]
    missing_months: list[int]
    out_of_year_count: int


@dataclass
class FyrstDraftRow:
    id: str
    draft_id: str
    row_no: int
    row_status: str
    duplicate_scope: str
    booking_date: Optional[str]
    year: Optional[int]
    month: Optional[int]
    direction: Optional[str]
    counterparty: str
    purpose: str
    amount: Optional[float]
    import_key: Optional[str]
    error_message: Optional[str]


@dataclass
class FyrstDraftResult:
    draft: FyrstDraftSummary
    preview_rows: list[FyrstDraftRow]


@dataclass
class FyrstDraftCommitResult:
    draft_id: str
    status: str
    inserted_count: int
    already_committed_count: int
    skipped_duplicate_count: int
    skipped_not_importable_count: int
    bank_transaction_ids: list[str]


async def _existing_import_keys(db: aiosqlite.Connection) -> set[str]:
    db.row_factory = aiosqlite.Row
    final_keys: set[str] = set()
    async with db.execute(
        'SELECT import_key FROM bank_transaction WHERE import_key IS NOT NULL'
    ) as cur:
        final_keys.update(str(r['import_key']) for r in await cur.fetchall())
    async with db.execute(
        'SELECT import_key FROM expense WHERE import_key IS NOT NULL'
    ) as cur:
        final_keys.update(str(r['import_key']) for r in await cur.fetchall())
    return final_keys


async def _fetch_draft(db: aiosqlite.Connection, draft_id: str) -> aiosqlite.Row:
    db.row_factory = aiosqlite.Row
    row = await (await db.execute(
        'SELECT * FROM tax_package_import_draft WHERE id = ?',
        (draft_id,),
    )).fetchone()
    if row is None:
        raise ValueError('Import-Entwurf nicht gefunden.')
    return row


def _duplicate_scope(
    row: FyrstParsedRow,
    seen: Counter[str],
    final_keys: set[str],
    target_year: Optional[int],
) -> str:
    if row.import_key is None:
        return 'not_applicable'
    if target_year is not None and row.booking_date is not None and row.booking_date.year != target_year:
        return 'out_of_year'
    if row.import_key in final_keys:
        return 'existing_booking'
    if seen[row.import_key] > 0:
        return 'batch'
    return 'none'


async def create_fyrst_import_draft(
    db: aiosqlite.Connection,
    *,
    filename: str,
    target_year: Optional[int],
    parsed: FyrstParsedCsv,
    preview_limit: int = 50,
) -> FyrstDraftResult:
    final_keys = await _existing_import_keys(db)
    seen: Counter[str] = Counter()
    row_records: list[tuple[FyrstParsedRow, str]] = []
    for row in parsed.rows:
        scope = _duplicate_scope(row, seen, final_keys, target_year)
        if row.import_key is not None:
            seen[row.import_key] += 1
        row_records.append((row, scope))

    valid_rows = [row for row, _scope in row_records if row.is_valid]
    importable_rows = [
        row for row, scope in row_records
        if row.is_valid and scope == 'none' and (target_year is None or row.booking_date.year == target_year)
    ]
    duplicates = [
        row for row, scope in row_records
        if row.is_valid and scope not in {'none', 'out_of_year'}
    ]
    errors = [row for row, _scope in row_records if not row.is_valid]
    covered_months = sorted({
        row.booking_date.month for row in valid_rows
        if row.booking_date is not None and (target_year is None or row.booking_date.year == target_year)
    })
    missing_months = [m for m in range(1, 13) if m not in covered_months] if target_year is not None else []
    out_of_year_count = sum(
        1 for row in valid_rows
        if target_year is not None and row.booking_date is not None and row.booking_date.year != target_year
    )
    total_inflow = round(sum(row.amount or 0 for row in importable_rows if row.direction == 'inflow'), 2)
    total_outflow = round(sum(row.amount or 0 for row in importable_rows if row.direction == 'outflow'), 2)
    status = 'invalid' if not importable_rows else 'has_errors' if errors or duplicates or out_of_year_count else 'validated'
    draft_id = 'tpi-' + uuid.uuid4().hex[:12]

    await db.execute(
        """
        INSERT INTO tax_package_import_draft
          (id, source, filename, file_sha256, target_year, format, status,
           row_count, valid_count, importable_count, duplicate_count, error_count,
           total_inflow, total_outflow, covered_months_json, missing_months_json,
           out_of_year_count)
        VALUES (?, 'fyrst_csv', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            draft_id, filename[:255], parsed.file_sha256, target_year, parsed.format, status,
            len(parsed.rows), len(valid_rows), len(importable_rows), len(duplicates), len(errors),
            total_inflow, total_outflow, json.dumps(covered_months), json.dumps(missing_months),
            out_of_year_count,
        ),
    )
    preview: list[FyrstDraftRow] = []
    for parsed_row, scope in row_records:
        rid = 'tpir-' + uuid.uuid4().hex[:12]
        booking_date = parsed_row.booking_date.isoformat() if parsed_row.booking_date else None
        year = parsed_row.booking_date.year if parsed_row.booking_date else None
        month = parsed_row.booking_date.month if parsed_row.booking_date else None
        row_status = 'valid' if parsed_row.is_valid else 'error'
        error_message = parsed_row.error_message
        if scope == 'out_of_year':
            error_message = f'Ausserhalb Zieljahr {target_year}.'
        await db.execute(
            """
            INSERT INTO tax_package_import_draft_row
              (id, draft_id, row_no, row_status, duplicate_scope, booking_date,
               year, month, direction, counterparty, purpose, amount,
               import_key, row_hash, error_message)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                rid, draft_id, parsed_row.row_no, row_status, scope, booking_date,
                year, month, parsed_row.direction, parsed_row.counterparty, parsed_row.purpose,
                parsed_row.amount, parsed_row.import_key, parsed_row.row_hash, error_message,
            ),
        )
        if len(preview) < preview_limit:
            preview.append(FyrstDraftRow(
                id=rid,
                draft_id=draft_id,
                row_no=parsed_row.row_no,
                row_status=row_status,
                duplicate_scope=scope,
                booking_date=booking_date,
                year=year,
                month=month,
                direction=parsed_row.direction,
                counterparty=parsed_row.counterparty,
                purpose=parsed_row.purpose,
                amount=parsed_row.amount,
                import_key=parsed_row.import_key,
                error_message=error_message,
            ))

    summary = FyrstDraftSummary(
        id=draft_id,
        filename=filename[:255],
        file_sha256=parsed.file_sha256,
        target_year=target_year,
        format=parsed.format,
        status=status,
        row_count=len(parsed.rows),
        valid_count=len(valid_rows),
        importable_count=len(importable_rows),
        duplicate_count=len(duplicates),
        error_count=len(errors),
        total_inflow=total_inflow,
        total_outflow=total_outflow,
        covered_months=covered_months,
        missing_months=missing_months,
        out_of_year_count=out_of_year_count,
    )
    await append_audit(
        db,
        entity_type='tax_package_import_draft',
        entity_id=draft_id,
        action='create',
        before=None,
        after={
            'id': draft_id,
            'source': 'fyrst_csv',
            'filename': filename[:255],
            'target_year': target_year,
            'status': status,
            'row_count': len(parsed.rows),
            'importable_count': len(importable_rows),
            'duplicate_count': len(duplicates),
            'error_count': len(errors),
        },
        reason='Kontoauszug-CSV als Import-Entwurf validiert; keine echten Buchungen geschrieben.',
    )
    return FyrstDraftResult(draft=summary, preview_rows=preview)


@dataclass
class FyrstDraftStorageRef:
    storage_target: Optional[str]
    storage_status: Optional[str]
    drive_file_id: Optional[str]
    drive_file_url: Optional[str]
    local_path: Optional[str]
    storage_message: Optional[str]


async def find_archived_storage_by_sha256(
    db: aiosqlite.Connection,
    *,
    file_sha256: str,
    exclude_draft_id: Optional[str] = None,
) -> Optional[FyrstDraftStorageRef]:
    """Idempotenz: war eine inhaltsgleiche CSV (gleicher file_sha256) schon erfolgreich
    abgelegt, gib deren Ablage-Referenz zurueck - dann wird nicht erneut hochgeladen."""
    db.row_factory = aiosqlite.Row
    row = await (await db.execute(
        """
        SELECT storage_target, storage_status, drive_file_id, drive_file_url, local_path, storage_message
        FROM tax_package_import_draft
        WHERE file_sha256 = ?
          AND id != COALESCE(?, '')
          AND storage_status IN ('archived', 'reused')
          AND storage_target IS NOT NULL
        ORDER BY created_at DESC
        LIMIT 1
        """,
        (file_sha256, exclude_draft_id),
    )).fetchone()
    if row is None:
        return None
    return FyrstDraftStorageRef(
        storage_target=row['storage_target'],
        storage_status=row['storage_status'],
        drive_file_id=row['drive_file_id'],
        drive_file_url=row['drive_file_url'],
        local_path=row['local_path'],
        storage_message=row['storage_message'],
    )


async def set_draft_storage(
    db: aiosqlite.Connection,
    *,
    draft_id: str,
    storage_target: Optional[str],
    storage_status: str,
    drive_file_id: Optional[str] = None,
    drive_file_url: Optional[str] = None,
    local_path: Optional[str] = None,
    storage_message: Optional[str] = None,
) -> FyrstDraftStorageRef:
    """Schreibt die Ablage-Referenz an den Import-Entwurf. Reiner Metadaten-Write -
    beruehrt weder bank_transaction noch Steuer-KZ."""
    await db.execute(
        """
        UPDATE tax_package_import_draft
        SET storage_target = ?, storage_status = ?, drive_file_id = ?,
            drive_file_url = ?, local_path = ?, storage_message = ?
        WHERE id = ?
        """,
        (storage_target, storage_status, drive_file_id, drive_file_url,
         local_path, storage_message, draft_id),
    )
    return FyrstDraftStorageRef(
        storage_target=storage_target,
        storage_status=storage_status,
        drive_file_id=drive_file_id,
        drive_file_url=drive_file_url,
        local_path=local_path,
        storage_message=storage_message,
    )


async def commit_fyrst_import_draft(
    db: aiosqlite.Connection,
    *,
    draft_id: str,
    confirmed: bool,
) -> FyrstDraftCommitResult:
    if not confirmed:
        raise ValueError('FYRST-Import muss explizit bestaetigt werden.')

    await db.execute('BEGIN IMMEDIATE')
    draft = await _fetch_draft(db, draft_id)
    if draft['source'] != 'fyrst_csv':
        raise ValueError('Nur Kontoauszug-CSV-Entwuerfe koennen uebernommen werden.')

    rows = await (await db.execute(
        """
        SELECT *
        FROM tax_package_import_draft_row
        WHERE draft_id = ?
        ORDER BY row_no
        """,
        (draft_id,),
    )).fetchall()

    final_keys = await _existing_import_keys(db)
    inserted_ids: list[str] = []
    already_committed_count = 0
    skipped_duplicate_count = 0
    skipped_not_importable_count = 0
    now_expr = "datetime('now')"

    for row in rows:
        committed_id = row['committed_bank_transaction_id'] if 'committed_bank_transaction_id' in row.keys() else None
        if committed_id:
            already_committed_count += 1
            continue

        import_key = row['import_key']
        importable = (
            row['row_status'] == 'valid'
            and row['duplicate_scope'] == 'none'
            and import_key
            and row['booking_date']
            and row['direction'] in {'inflow', 'outflow'}
            and row['amount'] is not None
        )
        if not importable:
            skipped_not_importable_count += 1
            continue
        if import_key in final_keys:
            skipped_duplicate_count += 1
            continue

        bt_prefix = {
            'datev_kontobewegungen': 'bt-datev-',
            'bank_standard': 'bt-bank-',
        }.get(draft['format'], 'bt-fyrst-')
        bt_id = bt_prefix + uuid.uuid4().hex[:12]
        await db.execute(
            """
            INSERT INTO bank_transaction
              (id, date, month, year, counterparty, purpose, amount,
               vendor_id, expense_id, status, source_file, import_key, direction)
            VALUES (?, ?, ?, ?, ?, ?, ?, NULL, NULL, 'unmatched', ?, ?, ?)
            """,
            (
                bt_id,
                row['booking_date'],
                row['month'],
                row['year'],
                row['counterparty'][:200],
                row['purpose'][:500],
                row['amount'],
                draft['filename'],
                import_key,
                row['direction'],
            ),
        )
        await db.execute(
            f"""
            UPDATE tax_package_import_draft_row
            SET committed_bank_transaction_id = ?, committed_at = {now_expr}
            WHERE id = ?
            """,
            (bt_id, row['id']),
        )
        final_keys.add(import_key)
        inserted_ids.append(bt_id)

    committed_total = already_committed_count + len(inserted_ids)
    status = 'committed' if committed_total > 0 and skipped_not_importable_count == 0 and skipped_duplicate_count == 0 else \
        'partial' if committed_total > 0 else 'noop'
    await db.execute(
        f"""
        UPDATE tax_package_import_draft
        SET committed_at = COALESCE(committed_at, {now_expr}),
            committed_count = ?,
            commit_status = ?
        WHERE id = ?
        """,
        (committed_total, status, draft_id),
    )
    await append_audit(
        db,
        entity_type='tax_package_import_draft',
        entity_id=draft_id,
        action='update',
        before={
            'commit_status': draft['commit_status'] if 'commit_status' in draft.keys() else None,
            'committed_count': draft['committed_count'] if 'committed_count' in draft.keys() else 0,
        },
        after={
            'commit_status': status,
            'committed_count': committed_total,
            'inserted_count': len(inserted_ids),
            'already_committed_count': already_committed_count,
            'skipped_duplicate_count': skipped_duplicate_count,
            'skipped_not_importable_count': skipped_not_importable_count,
            'bank_transaction_ids': inserted_ids,
        },
        reason='Kontoauszug-Import-Entwurf explizit als bank_transaction-Rohbuchungen uebernommen.',
    )
    return FyrstDraftCommitResult(
        draft_id=draft_id,
        status=status,
        inserted_count=len(inserted_ids),
        already_committed_count=already_committed_count,
        skipped_duplicate_count=skipped_duplicate_count,
        skipped_not_importable_count=skipped_not_importable_count,
        bank_transaction_ids=inserted_ids,
    )
