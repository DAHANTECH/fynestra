from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import os
import re

import aiosqlite

from app.core.config import settings
from app.repositories.credential_repo import get_credentials
from app.repositories.tax_report_repo import income_realisierungs_filter


_BELEG_CLASSES = ('rechnungseingang', 'rechnungsausgang', 'sonstige')
_ALLOWED_EXTENSIONS = {'.pdf', '.jpg', '.jpeg', '.png', '.tif', '.tiff', '.webp', '.heic', '.gif'}
_MAX_SCAN_FILES_PER_ROOT = 25_000
_MONOLITH_PATH_MARKERS = (
    '/fynestra html monolith old/',
    '/final_monolith',
)


@dataclass(frozen=True)
class ReceiptLinkCandidate:
    file_path: str
    stored_path: str
    source: str
    basename: str
    document_type: str | None = None
    invoice_number: str | None = None
    document_date: str | None = None
    gross_amount: float | None = None


@dataclass(frozen=True)
class ReceiptLinkResult:
    expected_count: int
    already_linked_count: int
    linked_count: int
    missing_count: int
    ambiguous_count: int
    candidate_count: int


async def _table_exists(db: aiosqlite.Connection, table: str) -> bool:
    row = await (await db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
        (table,),
    )).fetchone()
    return row is not None


async def _table_columns(db: aiosqlite.Connection, table: str) -> set[str]:
    rows = await (await db.execute(f'PRAGMA table_info({table})')).fetchall()
    return {str(row['name']) for row in rows}


def _normalize(value: object | None) -> str:
    return re.sub(r'[^a-z0-9]+', '', str(value or '').lower())


def _tokens(value: object | None) -> set[str]:
    return {
        token
        for token in re.split(r'[^a-z0-9]+', str(value or '').lower())
        if len(token) >= 4
    }


def _identifier_tokens(value: object | None) -> list[str]:
    return [
        _normalize(token)
        for token in re.split(r'[^a-z0-9]+', str(value or '').lower())
        if _normalize(token)
    ]


def _identifier_in_name(identifier: object | None, name: str) -> bool:
    ident_norm = _normalize(identifier)
    if not ident_norm:
        return False
    name_tokens = _identifier_tokens(name)
    ident_tokens = _identifier_tokens(identifier)
    if ident_norm in name_tokens:
        return True
    if not ident_tokens or len(ident_tokens) > len(name_tokens):
        return False
    return any(
        name_tokens[index:index + len(ident_tokens)] == ident_tokens
        for index in range(0, len(name_tokens) - len(ident_tokens) + 1)
    )


def _amount_cents(value: object | None) -> int | None:
    if value is None:
        return None
    try:
        return int(round(float(value) * 100))
    except (TypeError, ValueError):
        return None


def _amounts_from_name(name: str) -> set[int]:
    amounts: set[int] = set()
    for match in re.finditer(r'(?<!\d)(\d{1,7}[,.]\d{2})(?!\d)', name):
        try:
            amounts.add(int(round(float(match.group(1).replace(',', '.')) * 100)))
        except ValueError:
            continue
    return amounts


def _dates_from_name(name: str) -> set[str]:
    dates: set[str] = set()
    for match in re.finditer(r'(?<!\d)(20\d{2})(\d{2})(\d{2})(?!\d)', name):
        y, m, d = match.groups()
        dates.add(f'{y}-{m}-{d}')
    return dates


def _classification_hint(value: str) -> str | None:
    tokens = set(re.split(r'[^a-z0-9]+', value.lower()))
    if tokens & {'ek', 'er', 'eingangsrechnung', 'rechnungseingang'}:
        return 'rechnungseingang'
    if tokens & {'ar', 'ra', 'wc', 'woocommerce', 'ausgangsrechnung', 'rechnungsausgang'}:
        return 'rechnungsausgang'
    return None


def _existing_file_key(path_value: str | None, roots: tuple[str, ...]) -> str | None:
    if not path_value:
        return None
    try:
        if os.path.isabs(path_value):
            return os.path.realpath(path_value) if Path(path_value).is_file() else None
        for root in roots:
            real_root = os.path.realpath(root)
            candidate = os.path.realpath(os.path.join(root, path_value))
            if (candidate == real_root or candidate.startswith(real_root + os.sep)) and os.path.isfile(candidate):
                return candidate
    except (OSError, ValueError):
        return None
    return None


def _default_backfill_root() -> Path:
    return settings.db_path.parent / 'belege' / 'tax_package_backfill'


def _is_stale_monolith_path(path_value: str | None) -> bool:
    if not path_value:
        return False
    normalized = str(path_value).replace('\\', '/').casefold()
    if any(marker in normalized for marker in _MONOLITH_PATH_MARKERS):
        return True
    parts = [part.casefold() for part in Path(normalized).parts]
    for index in range(0, len(parts) - 3):
        if (
            parts[index] == 'steuerpaket'
            and parts[index + 1] == 'de'
            and re.match(r'20\d{2}-(?:\d{2}|q[1-4])_', parts[index + 2] or '')
        ):
            return True
    return False


def _stored_path(path: Path, database_root: Path | None) -> str:
    if database_root is not None:
        try:
            return path.relative_to(database_root).as_posix()
        except ValueError:
            pass
    return str(path)


def _candidate_from_file(path: Path, *, source: str, database_root: Path | None) -> ReceiptLinkCandidate | None:
    if path.name.startswith('.') or path.suffix.lower() not in _ALLOWED_EXTENSIONS:
        return None
    if _is_stale_monolith_path(str(path)):
        return None
    try:
        if not path.is_file():
            return None
    except OSError:
        return None
    hint = _classification_hint(path.as_posix())
    return ReceiptLinkCandidate(
        file_path=str(path),
        stored_path=_stored_path(path, database_root),
        source=source,
        basename=path.name,
        document_type=hint,
    )


def _iter_receipt_database_files(root: Path, *, database_root: Path | None) -> list[ReceiptLinkCandidate]:
    candidates: list[ReceiptLinkCandidate] = []
    if not root.is_dir():
        return candidates
    count = 0
    for path in root.rglob('*'):
        count += 1
        if count > _MAX_SCAN_FILES_PER_ROOT:
            break
        candidate = _candidate_from_file(path, source='receipt_database', database_root=database_root)
        if candidate is not None:
            candidates.append(candidate)
    return candidates


async def _receipt_table_candidates(db: aiosqlite.Connection) -> list[ReceiptLinkCandidate]:
    if not await _table_exists(db, 'receipt'):
        return []
    columns = await _table_columns(db, 'receipt')
    if 'file_path' not in columns:
        return []
    select = [
        'file_path',
        'document_type' if 'document_type' in columns else 'NULL AS document_type',
        'invoice_number' if 'invoice_number' in columns else 'NULL AS invoice_number',
        'document_date' if 'document_date' in columns else 'NULL AS document_date',
        'gross_amount' if 'gross_amount' in columns else 'NULL AS gross_amount',
    ]
    rows = await (await db.execute(
        f"""
        SELECT {', '.join(select)}
        FROM receipt
        WHERE file_path IS NOT NULL AND TRIM(file_path) <> ''
        """
    )).fetchall()
    out: list[ReceiptLinkCandidate] = []
    for row in rows:
        path = Path(str(row['file_path']))
        if _is_stale_monolith_path(str(path)):
            continue
        if not path.is_file() or path.suffix.lower() not in _ALLOWED_EXTENSIONS:
            continue
        out.append(ReceiptLinkCandidate(
            file_path=str(path),
            stored_path=str(path),
            source='receipt',
            basename=path.name,
            document_type=(row['document_type'] or None),
            invoice_number=(row['invoice_number'] or None),
            document_date=(row['document_date'] or None),
            gross_amount=float(row['gross_amount']) if row['gross_amount'] is not None else None,
        ))
    return out


def _compatible(row: aiosqlite.Row, candidate: ReceiptLinkCandidate) -> bool:
    doc_type = (candidate.document_type or '').strip()
    if doc_type and doc_type != row['beleg_classification']:
        return False
    name_hint = _classification_hint(candidate.basename)
    if name_hint and name_hint != row['beleg_classification']:
        return False
    return True


def _score(row: aiosqlite.Row, candidate: ReceiptLinkCandidate) -> int:
    invoice_norm = _normalize(row['invoice_number'])
    candidate_invoice_norm = _normalize(candidate.invoice_number)
    external_norm = _normalize(row['external_id'])
    row_amount = _amount_cents(row['brutto'])
    candidate_amount = _amount_cents(candidate.gross_amount)

    score = 0
    if invoice_norm and (invoice_norm == candidate_invoice_norm or _identifier_in_name(row['invoice_number'], candidate.basename)):
        score += 70
    if external_norm and _identifier_in_name(row['external_id'], candidate.basename):
        score += 70
    if row_amount is not None and (
        row_amount == candidate_amount or row_amount in _amounts_from_name(candidate.basename)
    ):
        score += 25
    if row['date'] and (
        row['date'] == candidate.document_date or row['date'] in _dates_from_name(candidate.basename)
    ):
        score += 20
    partner_tokens = _tokens(row['partner_name'])
    if partner_tokens and partner_tokens & _tokens(candidate.basename):
        score += 10
    return score


def _unique_match(row: aiosqlite.Row, candidates: list[ReceiptLinkCandidate]) -> ReceiptLinkCandidate | None:
    scored = [
        (score, candidate)
        for candidate in candidates
        if _compatible(row, candidate) and (score := _score(row, candidate)) >= 75
    ]
    if not scored:
        return None
    scored.sort(key=lambda item: item[0], reverse=True)
    best_score, best = scored[0]
    if len(scored) > 1 and scored[1][0] >= best_score - 10:
        return None
    return best


async def _fetch_receipt_rows(db: aiosqlite.Connection, window: tuple[str, str]) -> list[aiosqlite.Row]:
    db.row_factory = aiosqlite.Row
    realisiert = income_realisierungs_filter(
        await _table_exists(db, 'customer_order_snapshot'),
        has_positions=await _table_exists(db, 'belegtransaktion_position'),
    )
    spalten = await _table_columns(db, 'belegtransaktion')
    teil = 'b.teil' if 'teil' in spalten else 'NULL AS teil'
    rows = await (await db.execute(
        f"""
        SELECT b.id, b.date, b.beleg_classification, b.beleg_path, b.invoice_number,
               b.brutto, b.external_id, b.source, {teil}, COALESCE(v.name, c.name) AS partner_name
        FROM belegtransaktion b
        LEFT JOIN vendor v ON b.vendor_id = v.id
        LEFT JOIN customer c ON b.customer_id = c.id
        WHERE b.beleg_classification IN ({','.join('?' for _ in _BELEG_CLASSES)})
          AND COALESCE(b.is_cancelled, 0) = 0
          AND (b.type <> 'income' OR (1 = 1{realisiert}))
          AND b.date >= ?
          AND b.date < ?
        ORDER BY b.date, b.id
        """,
        (*_BELEG_CLASSES, *window),
    )).fetchall()
    return list(rows)


async def link_tax_package_receipts(
    db: aiosqlite.Connection,
    *,
    window: tuple[str, str],
    commit: bool = True,
) -> ReceiptLinkResult:
    """Verknuepft belegpflichtige Transaktionen konservativ mit FYNESTRA-eigenen Belegquellen.

    Der Linker ist die Bruecke von Drive/Gmail/Inbox-Importen zur Steuerpaket-Wahrheit
    ``belegtransaktion.beleg_path``. Er nutzt keine alten Monolith-Paketordner. Nur eindeutige,
    stark bewertete Treffer werden automatisch geschrieben; fehlende/mehrdeutige Faelle bleiben
    danach im Coverage-Manifest sichtbar.
    """
    if not await _table_exists(db, 'belegtransaktion'):
        return ReceiptLinkResult(0, 0, 0, 0, 0, 0)

    receipt_cfg = await get_credentials(db, 'receipt_upload') or {}
    database_path = str(receipt_cfg.get('local_receipt_database_path') or '').strip()
    upload_path = str(receipt_cfg.get('local_upload_folder_path') or '').strip()
    database_root = Path(database_path).expanduser() if database_path else None
    upload_root = Path(upload_path).expanduser() if upload_path else None
    fallback_root = _default_backfill_root()
    roots = tuple(str(root) for root in (database_root, upload_root, fallback_root, settings.db_path.parent) if root)
    scan_roots = (
        (database_root, database_root),
        (upload_root, database_root),
        (fallback_root, settings.db_path.parent),
    )

    candidates = await _receipt_table_candidates(db)
    seen_paths = {os.path.realpath(candidate.file_path) for candidate in candidates}
    for root, store_root in scan_roots:
        if root is None:
            continue
        for candidate in _iter_receipt_database_files(root, database_root=store_root):
            real = os.path.realpath(candidate.file_path)
            if real in seen_paths:
                continue
            seen_paths.add(real)
            candidates.append(candidate)

    rows = await _fetch_receipt_rows(db, window)
    updates: list[tuple[str | None, str]] = []
    matched_rows: list[tuple[aiosqlite.Row, ReceiptLinkCandidate, bool]] = []
    # Datei -> Gruppen, die sie schon tragen. Teilbelege einer Bestellung (Migration 104) sind
    # eine Rechnung mit einer PDF und bilden eine Gruppe; sonst ist jede Buchung ihre eigene.
    # Ohne die Gruppe galt die gemeinsame Rechnungs-PDF als mehrdeutig, und ein Teil blieb ohne
    # Beleg (Code-Review Teilbelege 11.09.2026).
    existing_claims: dict[str, set[str]] = {}

    def gruppe(row: aiosqlite.Row) -> str:
        if row['teil'] is not None and row['external_id']:
            return f"{row['source']}:{row['external_id']}"
        return str(row['id'])
    already_linked = 0
    missing = 0
    ambiguous = 0

    for row in rows:
        stale_existing_path = _is_stale_monolith_path(row['beleg_path'])
        existing_key = None if stale_existing_path else _existing_file_key(row['beleg_path'], roots)
        if existing_key is not None:
            existing_claims.setdefault(existing_key, set()).add(gruppe(row))
            already_linked += 1
            continue
        compatible_scores = [
            _score(row, candidate)
            for candidate in candidates
            if _compatible(row, candidate)
        ]
        match = _unique_match(row, candidates)
        if match is None:
            if stale_existing_path:
                updates.append((None, row['id']))
            if any(score >= 75 for score in compatible_scores):
                ambiguous += 1
            else:
                missing += 1
            continue
        matched_rows.append((row, match, stale_existing_path))

    gruppen_je_datei: dict[str, set[str]] = {}
    for row, match, _ in matched_rows:
        gruppen_je_datei.setdefault(os.path.realpath(match.file_path), set()).add(gruppe(row))
    for row, match, stale_existing_path in matched_rows:
        match_key = os.path.realpath(match.file_path)
        fremd_belegt = match_key in existing_claims and existing_claims[match_key] != {gruppe(row)}
        if fremd_belegt or len(gruppen_je_datei[match_key]) > 1:
            if stale_existing_path:
                updates.append((None, row['id']))
            ambiguous += 1
            continue
        updates.append((match.stored_path, row['id']))

    if updates:
        await db.executemany(
            'UPDATE belegtransaktion SET beleg_path = ? WHERE id = ?',
            updates,
        )
        if commit:
            await db.commit()

    return ReceiptLinkResult(
        expected_count=len(rows),
        already_linked_count=already_linked,
        linked_count=len(updates),
        missing_count=missing,
        ambiguous_count=ambiguous,
        candidate_count=len(candidates),
    )
