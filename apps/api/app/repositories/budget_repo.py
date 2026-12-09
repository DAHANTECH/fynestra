"""budget_item (025) - Persistenz der Budget-Planer-Ausgaben (B2 Slice 5).

Schreib-/Lese-Owner der vom Nutzer eingegebenen Budget-Zeilen. Speichert NUR User-Items;
das KV/PV-Auto-Item ist eine aus dem Kern abgeleitete Groesse und wird im Frontend
vorangestellt, nicht hier (Fachregel A, keine zweite Wahrheit).

Schreibpfad nach dem company_profile_repo/tax_filing_repo-Muster: parametrisierte Statements
(kein String-Bau aus Nutzerwerten) + eine feste Spalten-Whitelist fuer das partielle Update.
KEIN audit_log: Budget-Items sind persoenliche Planungsdaten, keine GoBD-relevante Buchfuehrung.
"""
from __future__ import annotations

import uuid
from typing import Optional

import aiosqlite

# Spalten, die ein Update setzen darf. Die Whitelist ist die EINZIGE Quelle der im SET-Teil
# erlaubten Spaltennamen - es wird nie ein Spaltenname aus Nutzereingaben gebaut. Werte immer
# parametrisiert (?), nie interpoliert.
_UPDATABLE_FIELDS = ('label', 'amount', 'position')

# Singleton-Settings (026): die im SET-Teil von budget_setting erlaubten Spalten. Gleiche
# Whitelist-Disziplin wie oben - parametrisiert, nie interpoliert. Aktuell nur das Einkommens-
# Override; bleibt als Tupel, damit weitere Budget-weite Einstellungen additiv andocken koennen.
_SETTING_FIELDS = ('manual_income',)


async def fetch_budget_items(db: aiosqlite.Connection) -> list[dict]:
    """Alle Budget-Items in stabiler Anzeigereihenfolge (position, dann created_at/id als
    deterministischer Tie-Breaker)."""
    db.row_factory = aiosqlite.Row
    rows = await (await db.execute(
        'SELECT * FROM budget_item ORDER BY position, created_at, id'
    )).fetchall()
    return [dict(r) for r in rows]


async def _fetch_by_id(db: aiosqlite.Connection, item_id: str) -> Optional[dict]:
    db.row_factory = aiosqlite.Row
    row = await (await db.execute(
        'SELECT * FROM budget_item WHERE id = ?', (item_id,)
    )).fetchone()
    return dict(row) if row else None


async def create_budget_item(
    db: aiosqlite.Connection, *, label: str, amount: int, position: Optional[int] = None
) -> dict:
    """Neue Zeile anlegen. Ohne explizite position wird ans Ende gehaengt (max(position)+1,
    byte-treu zum Oracle items.push)."""
    if position is None:
        row = await (await db.execute(
            'SELECT COALESCE(MAX(position), -1) + 1 AS next_pos FROM budget_item'
        )).fetchone()
        position = int(row['next_pos'] if isinstance(row, dict) else row[0])
    new_id = 'bi-' + uuid.uuid4().hex[:12]
    await db.execute(
        'INSERT INTO budget_item (id, label, amount, position) VALUES (?, ?, ?, ?)',
        (new_id, label, amount, position),
    )
    created = await _fetch_by_id(db, new_id)
    assert created is not None  # gerade geschrieben
    return created


async def update_budget_item(
    db: aiosqlite.Connection, item_id: str, fields: dict
) -> Optional[dict]:
    """Partielles Update der gewhitelisteten Felder. Gibt None zurueck, wenn keine Zeile mit
    der id existiert (-> Route antwortet 404). Nicht-gewhitelistete Keys werden ignoriert."""
    set_cols = [k for k in _UPDATABLE_FIELDS if k in fields]
    if not set_cols:
        # Nichts zu aendern: bestehenden Stand zurueckgeben (oder None, falls die id fehlt).
        return await _fetch_by_id(db, item_id)
    assignments = ', '.join(f'{col} = ?' for col in set_cols)  # nur Whitelist-Namen, nie Nutzerinput
    values = [fields[col] for col in set_cols]
    values.append(item_id)
    cur = await db.execute(
        f"UPDATE budget_item SET {assignments}, updated_at = datetime('now') WHERE id = ?",
        values,
    )
    if cur.rowcount == 0:
        return None
    return await _fetch_by_id(db, item_id)


async def delete_budget_item(db: aiosqlite.Connection, item_id: str) -> bool:
    """Zeile loeschen. Gibt False zurueck, wenn keine Zeile existierte (idempotentes DELETE,
    Route antwortet dann 404)."""
    cur = await db.execute('DELETE FROM budget_item WHERE id = ?', (item_id,))
    return cur.rowcount > 0


# ---- Singleton-Settings: Einkommens-Override (026) ----
# manual_income IS NULL = "auto" (Kern-Netto bleibt einzige Default-Quelle); ein gesetzter Wert ist
# ein bewusstes Override. Keine zweite Wahrheit, kein Reverse-Write-back in den Rechner.


async def get_budget_setting(db: aiosqlite.Connection) -> dict:
    """Singleton-Einstellungen lesen. Migration 026 seedet die Zeile id='default' mit
    manual_income=NULL; falls sie (frische/teil-migrierte DB) doch fehlt, wird "auto"
    (manual_income=None) zurueckgegeben - nie eine erfundene zweite Wahrheit."""
    db.row_factory = aiosqlite.Row
    row = await (await db.execute(
        "SELECT manual_income FROM budget_setting WHERE id = 'default'"
    )).fetchone()
    return {'manual_income': (row['manual_income'] if row else None)}


async def set_budget_setting(db: aiosqlite.Connection, fields: dict) -> dict:
    """Partielles Update der Singleton-Zeile (nur _SETTING_FIELDS). Legt die Zeile bei Bedarf
    idempotent an (INSERT OR IGNORE), damit set nie an einer fehlenden Seed-Zeile scheitert.
    manual_income=None ist ein gueltiger Wert ("auto") und wird bewusst geschrieben (NULL),
    nicht als "kein Update" interpretiert."""
    await db.execute(
        "INSERT OR IGNORE INTO budget_setting (id, manual_income) VALUES ('default', NULL)"
    )
    set_cols = [k for k in _SETTING_FIELDS if k in fields]  # nur Whitelist-Namen, nie Nutzerinput
    if set_cols:
        assignments = ', '.join(f'{col} = ?' for col in set_cols)
        values = [fields[col] for col in set_cols]
        await db.execute(
            f"UPDATE budget_setting SET {assignments}, updated_at = datetime('now') WHERE id = 'default'",
            values,
        )
    return await get_budget_setting(db)
