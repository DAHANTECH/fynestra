from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional
import aiosqlite
import csv
import io
import zipfile
import re


@dataclass
class DocumentReceiptPackageBooking:
    booking_id: str
    date: str
    year: int
    counterparty: str
    purpose: str
    amount: float
    status: str
    source_file: str
    vendor_name: Optional[str]
    expense_id: Optional[str]
    receipt_id: Optional[str]
    receipt_file_path: Optional[str]
    receipt_invoice_number: Optional[str]
    receipt_document_date: Optional[str]


@dataclass
class DocumentReceiptPackageResult:
    zip_bytes: bytes
    exported_count: int
    missing_count: int
    unresolved_count: int
    booking_count: int


def _safe_filename(value: str) -> str:
    cleaned = re.sub(r'[^A-Za-z0-9._-]+', '_', value.strip())
    return cleaned.strip('._') or 'beleg'


def _guess_extension(path: str | None) -> str:
    if not path:
        return '.pdf'
    suffix = Path(path).suffix.lower()
    return suffix if suffix else '.pdf'


def _sanitize_formula(value: str) -> str:
    formula_candidate = value.lstrip(' \t\r\n\ufeff')
    return "'" + value if formula_candidate.startswith(('=', '+', '-', '@')) else value


def _manifest_text(value: object | None) -> str:
    return _sanitize_formula('' if value is None else str(value))


def _booking_export_filename(index: int, booking: DocumentReceiptPackageBooking) -> str:
    invoice = _safe_filename(booking.receipt_invoice_number or '')
    receipt_id = _safe_filename(booking.receipt_id or '')
    counterparty = _safe_filename(booking.counterparty or '')
    parts = [
        f'{index:03d}',
        _safe_filename(booking.date),
        invoice or receipt_id or counterparty,
    ]
    stem = '_'.join(part for part in parts if part)
    return f'{stem}{_guess_extension(booking.receipt_file_path)}'


async def fetch_bookings_for_receipt_package(
    db: aiosqlite.Connection,
    booking_ids: list[str],
) -> list[DocumentReceiptPackageBooking]:
    if not booking_ids:
        return []

    db.row_factory = aiosqlite.Row
    placeholders = ', '.join('?' for _ in booking_ids)
    rows = await (await db.execute(
        f"""
        SELECT
            bt.id AS booking_id,
            bt.date,
            bt.year,
            bt.counterparty,
            bt.purpose,
            bt.amount,
            bt.status,
            bt.source_file,
            v.name AS vendor_name,
            e.id AS expense_id,
            r.id AS receipt_id,
            r.file_path AS receipt_file_path,
            r.invoice_number AS receipt_invoice_number,
            r.document_date AS receipt_document_date
        FROM bank_transaction bt
        LEFT JOIN vendor v ON v.id = bt.vendor_id AND bt.status = 'matched'
        LEFT JOIN expense e ON e.id = bt.expense_id AND bt.status = 'matched'
        LEFT JOIN receipt r ON r.id = e.receipt_id
        WHERE bt.id IN ({placeholders})
        """,
        booking_ids,
    )).fetchall()

    order = {booking_id: index for index, booking_id in enumerate(booking_ids)}
    bookings = [
        DocumentReceiptPackageBooking(
            booking_id=str(row['booking_id']),
            date=str(row['date']),
            year=int(row['year']),
            counterparty=str(row['counterparty']),
            purpose=str(row['purpose']),
            amount=float(row['amount'] or 0),
            status=str(row['status']),
            source_file=str(row['source_file']),
            vendor_name=row['vendor_name'],
            expense_id=row['expense_id'],
            receipt_id=row['receipt_id'],
            receipt_file_path=row['receipt_file_path'],
            receipt_invoice_number=row['receipt_invoice_number'],
            receipt_document_date=row['receipt_document_date'],
        )
        for row in rows
    ]
    bookings.sort(key=lambda booking: order.get(booking.booking_id, len(order)))
    return bookings


def _status_and_path(booking: DocumentReceiptPackageBooking) -> tuple[str, Optional[Path], str]:
    if not booking.receipt_id:
        return 'missing_receipt_link', None, 'Kein echter Receipt-Link über bank_transaction -> expense -> receipt.'
    if not booking.receipt_file_path:
        return 'missing_file_path', None, 'Receipt ist verknüpft, aber ohne file_path gespeichert.'
    if booking.receipt_file_path.startswith('http://') or booking.receipt_file_path.startswith('https://'):
        return 'remote_link_not_downloaded', None, 'Web-Link wurde nicht in das ZIP geladen.'

    candidate = Path(booking.receipt_file_path)
    if not candidate.is_absolute():
        candidate = candidate.resolve()
    if not candidate.exists() or not candidate.is_file():
        return 'file_not_found', None, 'Lokale Receipt-Datei am file_path nicht gefunden.'
    return 'exported_local_file', candidate, 'Lokale Receipt-Datei in das ZIP übernommen.'


def _receipt_status_label(booking: DocumentReceiptPackageBooking, file_status: str) -> str:
    if file_status == 'exported_local_file':
        return 'Beleg verknüpft und exportiert'
    if booking.receipt_id:
        return 'Beleg verknüpft, Datei nicht exportiert'
    if booking.expense_id:
        return 'Beleg fehlt'
    if booking.status == 'ignored':
        return 'Nicht erforderlich'
    return 'Noch nicht zugeordnet'


def build_document_receipt_package(
    bookings: list[DocumentReceiptPackageBooking],
    *,
    year: int,
    scope: str,
    scope_label: str,
) -> DocumentReceiptPackageResult:
    manifest_buffer = io.StringIO()
    manifest = csv.writer(manifest_buffer, delimiter=';', lineterminator='\r\n')
    manifest.writerow([
        'Buchungs-ID',
        'Datum',
        'Gegenpartei',
        'Betrag_EUR',
        'Buchungsstatus',
        'Belegstatus',
        'Expense-ID',
        'Receipt-ID',
        'Exportdatei',
        'Receipt-Dateipfad',
        'Datei-Status',
        'Hinweis',
        'Quelle',
    ])

    exported_count = 0
    missing_count = 0
    unresolved_count = 0
    zip_buffer = io.BytesIO()

    with zipfile.ZipFile(zip_buffer, mode='w', compression=zipfile.ZIP_DEFLATED) as archive:
        for index, booking in enumerate(bookings, start=1):
            status, local_path, note = _status_and_path(booking)
            export_name = ''
            if status == 'exported_local_file' and local_path is not None:
                export_name = _booking_export_filename(index, booking)
                archive.write(local_path, arcname=f'belege/{export_name}')
                exported_count += 1
            elif status in {'missing_receipt_link', 'missing_file_path'}:
                missing_count += 1
            else:
                unresolved_count += 1

            manifest.writerow([
                _manifest_text(booking.booking_id),
                _manifest_text(booking.date),
                _manifest_text(booking.counterparty),
                f'{booking.amount:.2f}',
                _manifest_text(booking.status),
                _manifest_text(_receipt_status_label(booking, status)),
                _manifest_text(booking.expense_id or ''),
                _manifest_text(booking.receipt_id or ''),
                _manifest_text(export_name),
                _manifest_text(booking.receipt_file_path or ''),
                _manifest_text(status),
                _manifest_text(note),
                _manifest_text(booking.source_file),
            ])

        readme = '\n'.join([
            'FYNESTRA Belegpaket',
            '',
            f'Jahr: {year}',
            f'Umfang: {scope_label}',
            f'Scope: {scope}',
            f'Kontobewegungen: {len(bookings)}',
            f'Exportierte Belege: {exported_count}',
            f'Fehlende Receipt-Dateien: {missing_count}',
            f'Nicht auflösbare Pfade oder Web-Links: {unresolved_count}',
            '',
            'Hinweis:',
            'Dieses ZIP ist ein Arbeits- und Nachweispaket aus echten FYNESTRA-Receipt-Links.',
            'Es ist kein DATEV-Upload und erzeugt keine Steuer-Kennziffern.',
            'manifest.csv zeigt getrennt, was exportiert wurde, was fehlt und was nicht auflösbar war.',
        ])
        archive.writestr('README.txt', readme)
        archive.writestr('manifest.csv', '\ufeff' + manifest_buffer.getvalue())

    return DocumentReceiptPackageResult(
        zip_bytes=zip_buffer.getvalue(),
        exported_count=exported_count,
        missing_count=missing_count,
        unresolved_count=unresolved_count,
        booking_count=len(bookings),
    )
