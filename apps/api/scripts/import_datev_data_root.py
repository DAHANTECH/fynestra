#!/usr/bin/env python3
"""Import aus dem DATEV-Datenort (Belegexport, Kontobewegungen, FYRST-Exporte).

Standard ist ein reiner Probelauf: er liest den Datenort und die DB und berichtet, was neu
wäre. `--apply` schreibt erst nach einem DB-Backup. Die Dateien im Datenort werden nie
verändert. Die DB muss bereits migriert sein (die App migriert beim Start).

    .venv/bin/python scripts/import_datev_data_root.py              # Probelauf, live-DB
    .venv/bin/python scripts/import_datev_data_root.py --apply      # schreibt nach Backup
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

API_ROOT = Path(__file__).resolve().parents[1]
if str(API_ROOT) not in sys.path:
    sys.path.insert(0, str(API_ROOT))

from app.core.config import settings  # noqa: E402
from app.services.datev_root_import import (  # noqa: E402
    build_datev_root_plan,
    import_datev_root,
    report_dict,
    report_markdown,
)

PFLICHT_TABELLEN = ('bank_transaction', 'datev_import_source', 'datev_document_export_row', 'audit_log')


def _sicherung(db_path: Path) -> Path:
    """Konsistente Kopie über die SQLite-Backup-API: ein Schnappschuss inklusive WAL-Inhalt,
    auch wenn die App gleichzeitig läuft. Getrennte Dateikopien von DB, WAL und SHM könnten
    zwischen zwei Kopien von einem Checkpoint überholt werden und bestätigte Zeilen verlieren."""
    stempel = datetime.now().strftime('%Y%m%d-%H%M%S')
    for nr in range(1000):
        ziel = db_path.with_name(f'{db_path.name}.bak-datev-root-{stempel}' + (f'-{nr}' if nr else ''))
        try:
            # Exklusiv anlegen: eine vorhandene Sicherung wird nie geöffnet und überschrieben.
            os.close(os.open(ziel, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
            break
        except FileExistsError:
            continue
    else:
        raise RuntimeError(f'Kein freier Sicherungsname neben {db_path}')
    quelle = sqlite3.connect(db_path.resolve().as_uri() + '?mode=ro', uri=True)
    try:
        kopie = sqlite3.connect(ziel)
        try:
            quelle.backup(kopie)
        finally:
            kopie.close()
    finally:
        quelle.close()
    return ziel


def _db_pruefen(db: sqlite3.Connection) -> None:
    fehlend = [
        t for t in PFLICHT_TABELLEN
        if db.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (t,)).fetchone() is None
    ]
    if fehlend:
        raise SystemExit(f'DB nicht migriert, Tabellen fehlen: {", ".join(fehlend)} - App einmal starten.')


def main() -> int:
    parser = argparse.ArgumentParser(description='Import aus dem DATEV-Datenort (Probelauf/Schreiben)')
    parser.add_argument('--root', type=Path, default=settings.datev_data_root,
                        help='DATEV-Datenort (Default: settings.datev_data_root / DATEV_DATA_ROOT)')
    parser.add_argument('--db', type=Path, default=settings.db_path,
                        help='Ziel-DB (Default: settings.db_path der APP_ENV)')
    parser.add_argument('--apply', action='store_true', help='Schreiben (nach DB-Backup)')
    parser.add_argument('--json', action='store_true', help='Bericht als JSON')
    args = parser.parse_args()

    db_path = args.db.expanduser()
    if not db_path.exists():
        raise SystemExit(f'DB nicht gefunden: {db_path}')
    root = args.root.expanduser()

    if args.apply:
        backup = _sicherung(db_path)
        print(f'DB-Backup: {backup}', file=sys.stderr)
        db = sqlite3.connect(db_path)
    else:
        db = sqlite3.connect(db_path.resolve().as_uri() + '?mode=ro', uri=True)
    try:
        db.execute('PRAGMA foreign_keys = ON')
        _db_pruefen(db)
        if args.apply:
            plan, ergebnis = import_datev_root(db, root)
        else:
            plan, ergebnis = build_datev_root_plan(root, db), None
        print(json.dumps(report_dict(plan), ensure_ascii=False, indent=2) if args.json else report_markdown(plan))
        if ergebnis is not None:
            print(f'Geschrieben: {ergebnis}', file=sys.stderr)
        else:
            print('Probelauf: nichts geschrieben. Mit --apply schreiben.', file=sys.stderr)
    finally:
        db.close()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
