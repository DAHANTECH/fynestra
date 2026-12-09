from pathlib import Path
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from typing import AsyncGenerator, Optional
import aiosqlite
import re
import sqlite3
from .config import settings

_MIGRATIONS_DIR = Path(__file__).parent.parent.parent / 'migrations'

_async_engine = None
_AsyncSessionLocal = None

_ADD_COLUMN_RE = re.compile(
    r'\bALTER\s+TABLE\s+(?:"([^"]+)"|`([^`]+)`|\[([^\]]+)\]|([A-Za-z_][\w]*))'
    r'\s+ADD\s+COLUMN\s+(?:"([^"]+)"|`([^`]+)`|\[([^\]]+)\]|([A-Za-z_][\w]*))\b',
    re.IGNORECASE | re.DOTALL,
)


def _ensure_engine():
    global _async_engine, _AsyncSessionLocal
    if _async_engine is None:
        settings.db_path.parent.mkdir(parents=True, exist_ok=True)
        _async_engine = create_async_engine(
            f'sqlite+aiosqlite:///{settings.db_path}',
            echo=(settings.log_level == 'debug'),
            connect_args={'check_same_thread': False},
        )
        _AsyncSessionLocal = async_sessionmaker(
            bind=_async_engine,
            class_=AsyncSession,
            expire_on_commit=False,
        )
    return _async_engine, _AsyncSessionLocal


async def _apply_pragmas(db: aiosqlite.Connection) -> None:
    """Zentrale PRAGMA-Einstellungen fuer alle Verbindungen.
    P2.3-Fix: einheitlich 5s busy_timeout ueberall."""
    await db.execute('PRAGMA foreign_keys = ON')
    await db.execute('PRAGMA busy_timeout = 5000')


def _parse_sql_statements(sql: str) -> list:
    """Zerlegt SQL-Migrationsdatei in ausfuehrbare Einzelstatements.

    Verwendet sqlite3.complete_statement() statt naivem Split auf ';'.
    Das ist die einzig korrekte Methode — sie behandelt:
    - Semikolons in Single/Double-Quoted Strings ('a;b')
    - Inline-Kommentare (-- ...)
    - Blockkommentare (/* ... ; ... */)
    - Trigger-Bodies (BEGIN ... ; ... END;)
    - CRLF-Zeilenenden

    Hintergrund: Naiver Split auf ';' bricht bei Strings mit Semikolons,
    und Inline-Kommentar-Stripping bricht bei '--' in Strings.
    """
    import sqlite3 as _sqlite3

    statements: list = []
    buf: list[str] = []

    for line in sql.splitlines():
        buf.append(line)
        chunk = '\n'.join(buf)
        if _sqlite3.complete_statement(chunk):
            s = chunk.strip()
            if s:
                statements.append(s)
            buf = []

    # Abschluss: verbleibende Zeilen (z.B. reiner Kommentar am Dateiende)
    if buf:
        s = '\n'.join(buf).strip()
        # Nur ausfuehren wenn complete_statement es akzeptieren wuerde
        if s and _sqlite3.complete_statement(s + ';'):
            statements.append(s)

    return statements


def _parse_add_column_statement(stmt: str) -> Optional[tuple[str, str]]:
    match = _ADD_COLUMN_RE.search(stmt)
    if not match:
        return None
    table = next(group for group in match.groups()[0:4] if group)
    column = next(group for group in match.groups()[4:8] if group)
    return table, column


def _quote_identifier(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


async def _column_exists(db: aiosqlite.Connection, table: str, column: str) -> bool:
    table_sql = _quote_identifier(table)
    async with db.execute(f'PRAGMA table_info({table_sql})') as cur:
        rows = await cur.fetchall()
    return any(row[1] == column for row in rows)


async def _execute_migration_statement(db: aiosqlite.Connection, stmt: str) -> None:
    try:
        await db.execute(stmt)
    except sqlite3.OperationalError as exc:
        is_duplicate_column = 'duplicate column name' in str(exc).lower()
        add_column = _parse_add_column_statement(stmt)
        if is_duplicate_column and add_column is not None:
            table, column = add_column
            if await _column_exists(db, table, column):
                return
        raise


def _migration_alias_glob(name: str) -> str:
    """Neutral umbenannte Migrationen gelten als angewendet, wenn ihr früherer Name eingetragen ist."""
    if name == '015_account_full.sql':
        return '015_account_*_full.sql'
    if name.endswith('_entfernt.sql') and name[:3].isdigit():
        return f'{name[:3]}_*'
    return name


async def _run_migrations(db: aiosqlite.Connection) -> None:
    """Fuehrt ausstehende SQL-Migrationen atomar aus.

    P1.1-Fix: Migration + _migrations-Eintrag in einer Transaktion.
    BEGIN IMMEDIATE serialisiert parallele Prozesse (defensiv fuer lokale Nutzung).
    Kein Partial-Schema bei Absturz zwischen DDL und Tracking-Eintrag.
    """
    await db.execute(
        'CREATE TABLE IF NOT EXISTS _migrations (name TEXT PRIMARY KEY, applied_at TEXT)'
    )
    await db.commit()

    for sql_file in sorted(_MIGRATIONS_DIR.glob('*.sql')):
        # Schnelle Pruefung vor dem Lock
        async with db.execute(
            'SELECT 1 FROM _migrations WHERE name = ? OR name GLOB ?',
            (sql_file.name, _migration_alias_glob(sql_file.name))
        ) as cur:
            if await cur.fetchone():
                continue

        # BEGIN IMMEDIATE: exklusiver Lock fuer Migration + Tracking
        await db.execute('BEGIN IMMEDIATE')
        try:
            # TOCTOU-Schutz: nach Lock nochmal pruefen
            async with db.execute(
                'SELECT 1 FROM _migrations WHERE name = ? OR name GLOB ?',
                (sql_file.name, _migration_alias_glob(sql_file.name))
            ) as cur:
                if await cur.fetchone():
                    await db.execute('ROLLBACK')
                    continue

            sql = sql_file.read_text(encoding='utf-8')
            for stmt in _parse_sql_statements(sql):
                await _execute_migration_statement(db, stmt)

            await db.execute(
                "INSERT INTO _migrations (name, applied_at) VALUES (?, datetime('now'))",
                (sql_file.name,)
            )
            await db.commit()
        except Exception:
            await db.execute('ROLLBACK')
            raise


async def init_db() -> None:
    """Initialisiert fynestra_v2.db.

    P1.2-Fix: SQLModel.metadata.create_all() entfernt.
    SQL-Migrationen (migrations/*.sql) sind die einzige Schema-Autoritaet.
    create_all() wuerde bei zukuenftigen SQLModel-Modellen eine zweite
    Schema-Quelle einfuehren und mit IF-NOT-EXISTS-Migrations kollidieren.

    P2.4-Fix: WAL wird einmalig hier gesetzt (DB-datei-persistent,
    kein erneutes Setzen pro Connection noetig).
    """
    settings.db_path.parent.mkdir(parents=True, exist_ok=True)
    async with aiosqlite.connect(settings.db_path) as db:
        db.row_factory = aiosqlite.Row
        await _apply_pragmas(db)
        await db.execute('PRAGMA journal_mode = WAL')
        await db.commit()
        await _run_migrations(db)


async def get_v2_db() -> AsyncGenerator[aiosqlite.Connection, None]:
    """Read-write Verbindung zu fynestra_v2.db.

    P2.4-Fix: kein journal_mode-PRAGMA mehr — WAL ist persistent.
    P2.5-Fix: explizites commit/rollback — Repositories muessen nicht selbst committen.
    """
    settings.db_path.parent.mkdir(parents=True, exist_ok=True)
    async with aiosqlite.connect(settings.db_path) as db:
        db.row_factory = aiosqlite.Row
        await _apply_pragmas(db)
        try:
            yield db
            await db.commit()
        except Exception:
            await db.rollback()
            raise


async def get_legacy_db() -> AsyncGenerator[aiosqlite.Connection, None]:
    """Read-only Verbindung zu fynestra.db.
    query_only=ON schuetzt gegen versehentliche Schreiboperationen.
    """
    db_path = settings.legacy_db_path
    if not db_path.exists():
        raise FileNotFoundError(
            'Legacy-DB nicht gefunden: {}. APP_ENV={}'.format(db_path, settings.app_env)
        )
    async with aiosqlite.connect(db_path) as db:
        db.row_factory = aiosqlite.Row
        await _apply_pragmas(db)
        await db.execute('PRAGMA query_only = ON')
        yield db


async def get_legacy_db_optional() -> AsyncGenerator[Optional[aiosqlite.Connection], None]:
    """Wie get_legacy_db, liefert aber None statt FileNotFoundError, wenn die
    Legacy-DB fehlt (z.B. Demo-Umgebung ohne Bankdaten, oder spaeter nach
    Legacy-Abschaltung). bank_transaction-DATEN sind weiterhin Legacy-only; das
    v2-Schema existiert ab Migration 010, der Daten-Backfill folgt in G0. Bis dahin
    lesen die Konsumenten (overview-operational, bookings) read-only aus der Legacy-DB
    und muessen den None-Fall behandeln, damit eine fehlende Legacy-DB nicht die ganze
    Route mit 500 abbricht."""
    db_path = settings.legacy_db_path
    if not db_path.exists():
        yield None
        return
    async with aiosqlite.connect(db_path) as db:
        db.row_factory = aiosqlite.Row
        await _apply_pragmas(db)
        await db.execute('PRAGMA query_only = ON')
        yield db
