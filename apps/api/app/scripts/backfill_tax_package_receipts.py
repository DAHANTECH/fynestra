from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import shutil
from dataclasses import dataclass
from pathlib import Path

import aiosqlite

from app.core.config import settings
from app.repositories.credential_repo import get_credentials
from app.repositories.tax_package_bundle_repo import tax_package_bundle_folder_name


ALLOWED_RECEIPT_EXTENSIONS = {'.pdf', '.jpg', '.jpeg', '.png', '.tif', '.tiff', '.webp', '.heic', '.gif'}
SOURCE_SUBFOLDERS = ('Ausgangsbelege', 'Eingangsbelege', 'Privat', 'Sonstige')


@dataclass(frozen=True)
class MigratedReceipt:
    source_path: Path
    destination_path: Path
    relative_path: str
    original_basename: str
    copied: bool


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def _month_from_period(period: str) -> int:
    try:
        year_text, month_text = period.split('-', 1)
        int(year_text)
        month = int(month_text)
    except ValueError as exc:
        raise ValueError('--period muss im Format YYYY-MM uebergeben werden.') from exc
    if not 1 <= month <= 12:
        raise ValueError('--period muss einen Monat zwischen 01 und 12 enthalten.')
    return month


def _monolith_old_period_root(year: int, period: str) -> Path:
    month = _month_from_period(period)
    folder = tax_package_bundle_folder_name('de_paket', year, 'monat', month)
    from app.services.tax_package_drive_sync_export import steuerpaket_drive_base
    return steuerpaket_drive_base(year) / 'Fynestra HTML Monolith old' / folder


async def _receipt_database_base(db: aiosqlite.Connection) -> tuple[Path, bool]:
    credentials = await get_credentials(db, 'receipt_upload') or {}
    configured = (credentials.get('local_receipt_database_path') or '').strip()
    if configured:
        return Path(configured).expanduser(), True
    return settings.db_path.parent / 'belege' / 'tax_package_backfill', False


def _iter_source_receipts(source_root: Path) -> list[Path]:
    receipts: list[Path] = []
    for subfolder in SOURCE_SUBFOLDERS:
        root = source_root / subfolder
        if not root.is_dir():
            continue
        for path in sorted(root.rglob('*')):
            if path.is_file() and path.suffix.lower() in ALLOWED_RECEIPT_EXTENSIONS:
                receipts.append(path)
    return receipts


def _unique_destination(base: Path, rel_parent: Path, basename: str, source_hash: str) -> tuple[Path, bool]:
    target_dir = base / rel_parent
    target_dir.mkdir(parents=True, exist_ok=True)
    stem = Path(basename).stem
    suffix = Path(basename).suffix
    for index in range(1, 10_000):
        candidate = target_dir / (basename if index == 1 else f'{stem}_{index}{suffix}')
        if not candidate.exists():
            return candidate, True
        if _sha256(candidate) == source_hash:
            return candidate, False
    raise RuntimeError(f'Kein freier Zielname fuer {basename}')


def _copy_receipts(source_root: Path, destination_base: Path, period: str, store_relative_to_base: bool) -> list[MigratedReceipt]:
    migrated: list[MigratedReceipt] = []
    for source_path in _iter_source_receipts(source_root):
        subfolder = source_path.relative_to(source_root).parts[0]
        rel_parent = Path(period) / subfolder
        source_hash = _sha256(source_path)
        destination_path, should_copy = _unique_destination(destination_base, rel_parent, source_path.name, source_hash)
        if should_copy:
            shutil.copy2(source_path, destination_path)
        relative_path = (
            destination_path.relative_to(destination_base)
            if store_relative_to_base
            else destination_path.relative_to(settings.db_path.parent)
        )
        migrated.append(MigratedReceipt(
            source_path=source_path,
            destination_path=destination_path,
            relative_path=relative_path.as_posix(),
            original_basename=source_path.name,
            copied=should_copy,
        ))
    return migrated


async def _update_matching_beleg_paths(db: aiosqlite.Connection, period: str, migrated: list[MigratedReceipt]) -> int:
    basename_to_paths: dict[str, set[str]] = {}
    for item in migrated:
        basename_to_paths.setdefault(item.original_basename, set()).add(item.relative_path)
    unique_by_basename = {
        basename: next(iter(paths))
        for basename, paths in basename_to_paths.items()
        if len(paths) == 1
    }
    if not unique_by_basename:
        return 0

    start = f'{period}-01'
    year, month = (int(part) for part in period.split('-', 1))
    end_month = month + 1
    end_year = year
    if end_month == 13:
        end_month = 1
        end_year += 1
    end = f'{end_year}-{end_month:02d}-01'
    rows = await (await db.execute(
        """
        SELECT id, beleg_path
        FROM belegtransaktion
        WHERE date >= ? AND date < ?
          AND is_cancelled = 0
          AND beleg_path IS NOT NULL
          AND TRIM(beleg_path) <> ''
        """,
        (start, end),
    )).fetchall()

    updates: list[tuple[str, str]] = []
    for row in rows:
        basename = Path(str(row['beleg_path']).replace('\\', '/')).name
        replacement = unique_by_basename.get(basename)
        if replacement and replacement != row['beleg_path']:
            updates.append((replacement, row['id']))
    if not updates:
        return 0
    await db.executemany('UPDATE belegtransaktion SET beleg_path = ? WHERE id = ?', updates)
    await db.commit()
    return len(updates)


async def run_backfill(*, year: int, period: str, source: str) -> dict:
    if source != 'monolith_old':
        raise ValueError('Aktuell wird nur --source monolith_old unterstuetzt.')
    if not settings.db_path.exists():
        raise ValueError(f'FYNESTRA-DB nicht gefunden: {settings.db_path}')
    source_root = _monolith_old_period_root(year, period)
    if not source_root.is_dir():
        raise ValueError(f'Monolith-Altordner nicht gefunden: {source_root}')

    async with aiosqlite.connect(settings.db_path) as db:
        db.row_factory = aiosqlite.Row
        destination_base, configured_base = await _receipt_database_base(db)
        destination_base.mkdir(parents=True, exist_ok=True)
        migrated = _copy_receipts(
            source_root,
            destination_base,
            period,
            store_relative_to_base=configured_base,
        )
        updated_paths = await _update_matching_beleg_paths(db, period, migrated)

    return {
        'source': source,
        'period': period,
        'source_root': str(source_root),
        'destination_base': str(destination_base),
        'copied_count': sum(1 for item in migrated if item.copied),
        'existing_duplicate_count': sum(1 for item in migrated if not item.copied),
        'db_path_update_count': updated_paths,
        'receipt_count': len(migrated),
    }


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description='Migriert alte Steuerpaket-Belege in FYNESTRAs eigene Belegablage.')
    parser.add_argument('--year', type=int, required=True)
    parser.add_argument('--period', required=True, help='Monat im Format YYYY-MM')
    parser.add_argument('--source', required=True, choices=('monolith_old',))
    return parser.parse_args()


def main() -> None:
    args = _parse_args()
    result = asyncio.run(run_backfill(year=args.year, period=args.period, source=args.source))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
