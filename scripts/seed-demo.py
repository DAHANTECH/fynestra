"""
Befüllt data/demo/fynestra_v2.db mit synthetischen Demo-Daten (v2-Schema).
Keine echten Firmennamen, Personen oder realen Beträge.

Vorgehen:
  1. Bestehende data/demo/fynestra_v2.db löschen (reproduzierbares Reset).
  2. v2-Migrationen aus apps/api/migrations/ anwenden.
  3. Synthetischen Seed aus data/demo/seed_v2.sql einspielen.

Aufruf: APP_ENV=demo python scripts/seed-demo.py
"""
import sqlite3
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MIGRATIONS_DIR = ROOT / 'apps' / 'api' / 'migrations'
SEED_FILE = ROOT / 'data' / 'demo' / 'seed_v2.sql'
# Wie app.core.config.DEFAULT_DATA_DIR.
DEFAULT_DATA_DIR = ROOT / 'data'
DATA_DIR = Path(os.environ.get('FYNESTRA_DATA_DIR', DEFAULT_DATA_DIR)).expanduser()
DB_PATH = DATA_DIR / 'demo' / 'fynestra_v2.db'


def main():
    # Frisch aufbauen für reproduzierbare Demo-DB
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    if DB_PATH.exists():
        DB_PATH.unlink()
        print(f'Bestehende Demo-DB gelöscht: {DB_PATH}')

    con = sqlite3.connect(DB_PATH)
    con.execute('PRAGMA foreign_keys = ON')
    con.execute('PRAGMA journal_mode = WAL')

    # _migrations-Tabelle anlegen (identisch zur database.py-Logik),
    # damit init_db() beim API-Start die bereits angewandten Migrationen
    # korrekt erkennt und nicht erneut ausführt.
    con.execute(
        'CREATE TABLE IF NOT EXISTS _migrations '
        '(name TEXT PRIMARY KEY, applied_at TEXT)'
    )
    con.commit()

    # v2-Migrationen anwenden (001..006) und in _migrations tracken
    migration_files = sorted(MIGRATIONS_DIR.glob('*.sql'))
    if not migration_files:
        print(f'FEHLER: Keine Migrations-Dateien in {MIGRATIONS_DIR}', flush=True)
        raise SystemExit(1)

    for sql_file in migration_files:
        print(f'  Migration: {sql_file.name}')
        con.executescript(sql_file.read_text(encoding='utf-8'))
        con.execute(
            "INSERT OR IGNORE INTO _migrations (name, applied_at) "
            "VALUES (?, datetime('now'))",
            (sql_file.name,)
        )
        con.commit()

    # Demo-Seed einspielen
    if SEED_FILE.exists():
        print(f'  Seed: {SEED_FILE.name}')
        con.executescript(SEED_FILE.read_text(encoding='utf-8'))
    else:
        print(f'WARNUNG: Seed-Datei nicht gefunden: {SEED_FILE}')

    con.commit()
    con.close()

    # Counts ausgeben
    read_con = sqlite3.connect(DB_PATH)
    vendor_count   = read_con.execute('SELECT COUNT(*) FROM vendor').fetchone()[0]
    category_count = read_con.execute('SELECT COUNT(*) FROM category').fetchone()[0]
    expense_count  = read_con.execute('SELECT COUNT(*) FROM expense').fetchone()[0]
    read_con.close()

    print(f'\nDemo-DB fertig: {DB_PATH}')
    print(f'  {category_count} Categories eingetragen.')
    print(f'  {vendor_count} Vendors eingetragen.')
    print(f'  {expense_count} Expenses eingetragen.')


if __name__ == '__main__':
    main()
