"""Break-Even Fixkosten-Import - Commit + "Zuletzt aktualisiert"-Log (G3 Slice 1).

Schreibt die vom Nutzer in der Vorschau BESTAETIGTEN Import-Zeilen in breakeven_firm_cost und haelt
eine leichte Import-Historie (breakeven_import_log, Migration 088) fuer das Feature "zuletzt
aktualisiert". KEINE Draft-Persistenz - die Vorschau ist stateless; breakeven_firm_cost bleibt die
EINZIGE Verarbeitungswahrheit.

Disziplin wie breakeven_repo: parametrisierte Statements, Jahres-Spalte aus fester Whitelist (nie
Nutzereingabe). Dedup: bestehende Posten werden per (name, category) - case-insensitiv getrimmt -
erkannt und im Ziel-Jahr AKTUALISIERT statt dupliziert (kein Doppel-Insert bei wiederholtem Import).
"""
from __future__ import annotations

import uuid

import aiosqlite

# Tabellen-Literale (NIE aus Nutzereingaben gebaut). Ziel-Jahr -> DB-Spalte (feste Whitelist; das Jahr
# ist nie als Spaltenname interpoliert).
_FIRM_TABLE = 'breakeven_firm_cost'
_PRIV_TABLE = 'breakeven_priv_cost'
_YEAR_COLS = {'24': 'm24', '25': 'm25', '26': 'm26'}

# Dedup-Hinweis: das Matching nutzt SQL lower(trim(...)) - case-insensitiv ASCII. Re-Import derselben
# Datei (identische Schreibweise) wird damit IMMER korrekt dedupliziert; nur Namen, die sich
# ausschliesslich in der Gross-/Kleinschreibung eines Umlauts unterscheiden (z.B. 'Buero' vs 'BUERO'
# mit echten Umlauten), werden nicht gefaltet - vernachlaessigbar fuer reale Fixkostennamen.


async def commit_firm_import(db: aiosqlite.Connection, *, target_year: str, rows: list[dict]) -> dict:
    """Bestaetigte Zeilen in breakeven_firm_cost schreiben. Match per (name, category) ->
    Update der Ziel-Jahres-Spalte, sonst Insert (uebrige Jahre 0). Gibt Zaehler zurueck.

    NEBENLAEUFIGKEITS-SICHER (Codex P2): die Insert/Update-Entscheidung liegt ATOMAR in der DB
    (UPDATE-first; sonst INSERT ... WHERE NOT EXISTS, dem audit_sync-Idiom des breakeven_repo folgend).
    Zwei gleichzeitige Commits derselben neuen Zeile koennen so kein Duplikat erzeugen - der zweite
    INSERT trifft auf WHERE NOT EXISTS und wird zum Update. Deckt auch Doppel-Zeilen INNERHALB eines
    Imports ab (die zweite findet die gerade eingefuegte erste).

    rows: list of {name, category, amount, vst, once}. amount/active sind im Endpunkt-Body validiert."""
    col = _YEAR_COLS.get(target_year)
    if col is None:
        raise ValueError(f'Ungueltiges Ziel-Jahr: {target_year!r}')

    inserted = updated = 0
    for row in rows:
        name = (row.get('name') or '').strip()[:80]
        if not name:
            continue
        category = (row.get('category') or '').strip()[:60]
        amount = round(float(row.get('amount') or 0), 2)
        once = 1 if row.get('once') else 0
        vst = 1 if row.get('vst') else 0

        cur = await db.execute(
            f"UPDATE {_FIRM_TABLE} SET {col} = ?, updated_at = datetime('now') "
            f"WHERE lower(trim(name)) = lower(trim(?)) AND lower(trim(category)) = lower(trim(?))",
            (amount, name, category),
        )
        if cur.rowcount > 0:
            updated += 1
            continue

        new_id = 'bf-' + uuid.uuid4().hex[:12]
        m24, m25, m26 = 0.0, 0.0, 0.0
        if col == 'm24':
            m24 = amount
        elif col == 'm25':
            m25 = amount
        else:
            m26 = amount
        # ctrl/mkey bewusst NICHT gesetzt -> DB-Default (wie der normale create-Pfad). position als
        # SKALARE Subquery (nicht Aggregat im Haupt-SELECT) - sonst liefert die Aggregat-Query auch bei
        # erfuelltem Duplikat-Filter eine Zeile und der WHERE-NOT-EXISTS-Guard wuerde NICHT greifen
        # (Codex P2). FROM-loses SELECT: liefert 1 Zeile nur, wenn NOT EXISTS wahr ist, sonst 0.
        cur2 = await db.execute(
            f"INSERT INTO {_FIRM_TABLE} (id, name, category, m24, m25, m26, active, once, vst, position) "
            f"SELECT ?, ?, ?, ?, ?, ?, 1, ?, ?, (SELECT COALESCE(MAX(position), -1) + 1 FROM {_FIRM_TABLE}) "
            f"WHERE NOT EXISTS (SELECT 1 FROM {_FIRM_TABLE} "
            f"WHERE lower(trim(name)) = lower(trim(?)) AND lower(trim(category)) = lower(trim(?)))",
            (new_id, name, category, m24, m25, m26, once, vst, name, category),
        )
        if cur2.rowcount > 0:
            inserted += 1
        else:
            # Race: zwischenzeitlich eingefuegt -> als Update behandeln (Ziel-Jahr setzen).
            await db.execute(
                f"UPDATE {_FIRM_TABLE} SET {col} = ?, updated_at = datetime('now') "
                f"WHERE lower(trim(name)) = lower(trim(?)) AND lower(trim(category)) = lower(trim(?))",
                (amount, name, category),
            )
            updated += 1

    return {'inserted': inserted, 'updated': updated}


async def commit_priv_import(db: aiosqlite.Connection, *, rows: list[dict]) -> dict:
    """Bestaetigte Privat-Zeilen in breakeven_priv_cost schreiben. Privat hat KEINE Jahres-Spalten und
    keine Kategorie - der Monatsbetrag landet direkt in amt. Dedup per Name, ATOMAR wie commit_firm_import
    (UPDATE-first; sonst INSERT ... WHERE NOT EXISTS) -> nebenlaeufigkeitssicher (Codex P2).

    rows: list of {name, amount}. amount ist im Endpunkt-Body validiert (>= 0)."""
    inserted = updated = 0
    for row in rows:
        name = (row.get('name') or '').strip()[:80]
        if not name:
            continue
        amount = round(float(row.get('amount') or 0), 2)

        cur = await db.execute(
            f"UPDATE {_PRIV_TABLE} SET amt = ?, updated_at = datetime('now') "
            f"WHERE lower(trim(name)) = lower(trim(?))",
            (amount, name),
        )
        if cur.rowcount > 0:
            updated += 1
            continue

        new_id = 'bp-' + uuid.uuid4().hex[:12]
        # position als skalare Subquery + FROM-loses SELECT (s. firm-Pfad, Codex P2).
        cur2 = await db.execute(
            f"INSERT INTO {_PRIV_TABLE} (id, name, amt, active, position) "
            f"SELECT ?, ?, ?, 1, (SELECT COALESCE(MAX(position), -1) + 1 FROM {_PRIV_TABLE}) "
            f"WHERE NOT EXISTS (SELECT 1 FROM {_PRIV_TABLE} WHERE lower(trim(name)) = lower(trim(?)))",
            (new_id, name, amount, name),
        )
        if cur2.rowcount > 0:
            inserted += 1
        else:
            await db.execute(
                f"UPDATE {_PRIV_TABLE} SET amt = ?, updated_at = datetime('now') "
                f"WHERE lower(trim(name)) = lower(trim(?))",
                (amount, name),
            )
            updated += 1

    return {'inserted': inserted, 'updated': updated}


async def log_import(
    db: aiosqlite.Connection, *, list_kind: str, source_format: str, source_kind: str,
    filename: str, target_year: str, inserted: int, updated: int,
) -> dict:
    """Eine Zeile in breakeven_import_log schreiben (Audit/"zuletzt aktualisiert"). CHECKs der
    Migration erzwingen gueltige list_kind/source_format/source_kind/target_year-Werte."""
    new_id = 'bil-' + uuid.uuid4().hex[:12]
    await db.execute(
        'INSERT INTO breakeven_import_log '
        '(id, list_kind, source_format, source_kind, filename, target_year, inserted_count, updated_count) '
        'VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
        (new_id, list_kind, source_format, source_kind, filename, target_year, inserted, updated),
    )
    return await fetch_latest_import(db, list_kind) or {}


async def fetch_latest_import(db: aiosqlite.Connection, list_kind: str) -> dict | None:
    """Letzter Import einer Liste (firm/priv) fuer die "zuletzt aktualisiert"-Anzeige."""
    db.row_factory = aiosqlite.Row
    # rowid als monotoner Tie-Breaker: bei zwei Commits in derselben Sekunde (gleiches committed_at)
    # ist die id ein zufaelliger UUID-Suffix, KEINE Einfuegereihenfolge -> rowid DESC liefert den
    # tatsaechlich letzten Import (sonst koennte ein aelterer "zuletzt aktualisiert" gewinnen).
    row = await (await db.execute(
        'SELECT * FROM breakeven_import_log WHERE list_kind = ? ORDER BY committed_at DESC, rowid DESC LIMIT 1',
        (list_kind,),
    )).fetchone()
    return dict(row) if row else None
