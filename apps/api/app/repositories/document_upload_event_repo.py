"""Persisted upload events for the Belege-Zentrale."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional
import uuid

import aiosqlite

_VALID_KINDS = {'fyrst_csv_upload', 'receipt_inbox_upload'}
_VALID_SOURCES = {'fyrst_csv', 'receipt_inbox', 'google_drive_import'}
_VALID_DOCUMENT_TYPES = {'rechnungseingang', 'rechnungsausgang', 'sonstige', 'kasse'}


@dataclass(frozen=True)
class DocumentUploadEventInput:
    kind: str
    source: str
    filename: Optional[str] = None
    file_sha256: Optional[str] = None
    document_type: Optional[str] = None
    period_start: Optional[str] = None
    period_end: Optional[str] = None
    scan_path: Optional[str] = None
    item_count: int = 0
    created_count: int = 0
    duplicate_count: int = 0
    rejected_count: int = 0


@dataclass(frozen=True)
class DocumentUploadStatusResult:
    source: str
    kind: str
    last_upload_at: str
    last_filename: Optional[str]
    file_sha256: Optional[str]
    document_type: Optional[str]
    period_start: Optional[str]
    period_end: Optional[str]
    scan_path: Optional[str]
    item_count: int
    created_count: int
    duplicate_count: int
    rejected_count: int


def _validate_non_negative(name: str, value: int) -> None:
    if value < 0:
        raise ValueError('{} darf nicht negativ sein'.format(name))


def _validate_optional_sha256(file_sha256: Optional[str]) -> None:
    if file_sha256 is None:
        return
    if len(file_sha256) != 64 or any(char not in '0123456789abcdef' for char in file_sha256):
        raise ValueError('file_sha256 ist kein gueltiger SHA-256-Hash.')


def _validate_optional_date(name: str, value: Optional[str]) -> None:
    if value is None:
        return
    if len(value) != 10 or value[4] != '-' or value[7] != '-':
        raise ValueError('{} ist kein gueltiges Datum.'.format(name))


async def record_document_upload_event(
    db: aiosqlite.Connection,
    data: DocumentUploadEventInput,
) -> str:
    if data.kind not in _VALID_KINDS:
        raise ValueError('Upload-Art ist ungueltig.')
    if data.source not in _VALID_SOURCES:
        raise ValueError('Upload-Quelle ist ungueltig.')
    if data.document_type is not None and data.document_type not in _VALID_DOCUMENT_TYPES:
        raise ValueError('document_type ist ungueltig.')
    _validate_optional_sha256(data.file_sha256)
    _validate_optional_date('period_start', data.period_start)
    _validate_optional_date('period_end', data.period_end)
    _validate_non_negative('item_count', data.item_count)
    _validate_non_negative('created_count', data.created_count)
    _validate_non_negative('duplicate_count', data.duplicate_count)
    _validate_non_negative('rejected_count', data.rejected_count)

    event_id = 'due-{}'.format(uuid.uuid4().hex[:12])
    await db.execute(
        """
        INSERT INTO document_upload_event
          (id, kind, source, filename, file_sha256, document_type, period_start, period_end,
           scan_path, item_count,
           created_count, duplicate_count, rejected_count)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            event_id,
            data.kind,
            data.source,
            data.filename,
            data.file_sha256,
            data.document_type,
            data.period_start,
            data.period_end,
            data.scan_path,
            data.item_count,
            data.created_count,
            data.duplicate_count,
            data.rejected_count,
        ),
    )
    return event_id


async def fetch_latest_document_upload_status(
    db: aiosqlite.Connection,
) -> list[DocumentUploadStatusResult]:
    db.row_factory = aiosqlite.Row
    rows = await (await db.execute(
        """
        SELECT e.*
        FROM document_upload_event e
        WHERE e.rowid = (
            SELECT e2.rowid
            FROM document_upload_event e2
            WHERE e2.source = e.source
            ORDER BY e2.occurred_at DESC, e2.rowid DESC
            LIMIT 1
        )
        ORDER BY e.source
        """
    )).fetchall()

    return [
        DocumentUploadStatusResult(
            source=str(row['source']),
            kind=str(row['kind']),
            last_upload_at=str(row['occurred_at']),
            last_filename=row['filename'],
            file_sha256=row['file_sha256'],
            document_type=row['document_type'],
            period_start=row['period_start'] if 'period_start' in row.keys() else None,
            period_end=row['period_end'] if 'period_end' in row.keys() else None,
            scan_path=row['scan_path'] if 'scan_path' in row.keys() else None,
            item_count=int(row['item_count']),
            created_count=int(row['created_count']),
            duplicate_count=int(row['duplicate_count']),
            rejected_count=int(row['rejected_count']),
        )
        for row in rows
    ]
