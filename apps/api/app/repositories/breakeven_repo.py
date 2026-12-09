"""breakeven_firm_cost / breakeven_priv_cost (030) - Persistenz der Break-Even-Kostenlisten
(Phase 2 / Slice 2).

Schreib-/Lese-Owner der vom Nutzer editierbaren Firmen- und Privat-Kostenzeilen des nativen
Break-Even-Moduls. Schreibpfad nach dem budget_repo/company_profile_repo-Muster:
parametrisierte Statements (kein String-Bau aus Nutzerwerten) + feste Spalten-Whitelist je
Tabelle fuer partielle Updates. Der Tabellenname ist NIE Nutzereingabe, sondern eine der zwei
hier definierten Literal-Konstanten. KEIN audit_log: persoenliche Planungsdaten, keine
GoBD-relevante Buchfuehrung.
"""
from __future__ import annotations

import json
import math
import uuid
from typing import Optional

import aiosqlite

# Tabellen-Literale (NIE aus Nutzereingaben gebaut) + je eine Whitelist der im SET-/INSERT-Teil
# erlaubten Spaltennamen. Werte immer parametrisiert (?), nie interpoliert.
_FIRM_TABLE = 'breakeven_firm_cost'
_PRIV_TABLE = 'breakeven_priv_cost'
_FIRM_FIELDS = ('name', 'category', 'm24', 'm25', 'm26', 'active', 'position', 'once', 'ctrl', 'mkey', 'vst', 'freq_override')
_PRIV_FIELDS = ('name', 'amt', 'active', 'position')

# Singleton-Parameter (031): die im SET-Teil von breakeven_setting erlaubten Spalten. Gleiche
# Whitelist-Disziplin - parametrisiert, nie interpoliert. Hebesatz/GewSt-an stehen bewusst NICHT
# hier (kanonisch in company_profile, keine zweite Wahrheit).
_SETTING_FIELDS = (
    'marge_pct', 'wunsch_mon', 'verheiratet', 'kinder', 'kist_satz', 'soli_on', 'ust_satz', 'ust_mode',
)

_ID_PREFIX = {_FIRM_TABLE: 'bf-', _PRIV_TABLE: 'bp-'}

# Persistierter Versionsschlüssel für den einmaligen Kostenabgleich (Migration 035).
# Der Abgleich und frische Seeds setzen den Marker, damit spätere manuelle Änderungen
# erhalten bleiben. Der bestehende Schlüssel bleibt für installierte Datenbanken stabil.
_AUDIT_MARKER = 'audit-2026-06'


async def _fetch_all(db: aiosqlite.Connection, table: str) -> list[dict]:
    """Alle Zeilen einer Kostentabelle in stabiler Anzeigereihenfolge (position, dann
    created_at/id als deterministischer Tie-Breaker)."""
    db.row_factory = aiosqlite.Row
    rows = await (await db.execute(
        f'SELECT * FROM {table} ORDER BY position, created_at, id'  # table: Literal-Konstante
    )).fetchall()
    return [dict(r) for r in rows]


async def _fetch_by_id(db: aiosqlite.Connection, table: str, row_id: str) -> Optional[dict]:
    db.row_factory = aiosqlite.Row
    row = await (await db.execute(
        f'SELECT * FROM {table} WHERE id = ?', (row_id,)  # table: Literal-Konstante
    )).fetchone()
    return dict(row) if row else None


async def _create(db: aiosqlite.Connection, table: str, fields: tuple, values: dict) -> dict:
    """Neue Zeile anlegen. Ohne explizite position wird ans Ende gehaengt (max(position)+1,
    byte-treu zum Oracle items.push). Nur Whitelist-Spalten werden geschrieben."""
    cols = [c for c in fields if c in values and c != 'position']
    row = await (await db.execute(
        f'SELECT COALESCE(MAX(position), -1) + 1 AS next_pos FROM {table}'  # table: Literal-Konstante
    )).fetchone()
    next_pos = int(row['next_pos'] if isinstance(row, (dict, aiosqlite.Row)) else row[0])
    position = values.get('position', next_pos)
    new_id = _ID_PREFIX[table] + uuid.uuid4().hex[:12]
    insert_cols = ['id'] + cols + ['position']
    placeholders = ', '.join('?' for _ in insert_cols)
    params = [new_id] + [values[c] for c in cols] + [position]
    await db.execute(
        f'INSERT INTO {table} ({", ".join(insert_cols)}) VALUES ({placeholders})',  # nur Whitelist-Namen
        params,
    )
    created = await _fetch_by_id(db, table, new_id)
    assert created is not None  # gerade geschrieben
    return created


async def _update(db: aiosqlite.Connection, table: str, fields: tuple, row_id: str, patch: dict) -> Optional[dict]:
    """Partielles Update der gewhitelisteten Felder. None, wenn keine Zeile mit der id existiert
    (-> Route antwortet 404). Nicht-gewhitelistete Keys werden ignoriert."""
    set_cols = [k for k in fields if k in patch]
    if not set_cols:
        return await _fetch_by_id(db, table, row_id)
    assignments = ', '.join(f'{col} = ?' for col in set_cols)  # nur Whitelist-Namen, nie Nutzerinput
    params = [patch[col] for col in set_cols]
    params.append(row_id)
    cur = await db.execute(
        f"UPDATE {table} SET {assignments}, updated_at = datetime('now') WHERE id = ?",  # table: Literal
        params,
    )
    if cur.rowcount == 0:
        return None
    return await _fetch_by_id(db, table, row_id)


async def _delete(db: aiosqlite.Connection, table: str, row_id: str) -> bool:
    """Zeile loeschen. False, wenn keine Zeile existierte (idempotentes DELETE, Route -> 404)."""
    cur = await db.execute(f'DELETE FROM {table} WHERE id = ?', (row_id,))  # table: Literal-Konstante
    return cur.rowcount > 0


# ---- Firmen-Fixkosten ----

def _parse_month_amounts(raw) -> dict:
    """month_amounts ist in der DB ein JSON-STRING ({"24":[...],"25":[...],"26":[...]} oder '{}').
    Hier zu einem Python-dict parsen; bei fehlendem/kaputtem Wert defensiv {} (leere Reihe ->
    Frontend faellt auf Legacy/Flachverteilung zurueck). Nicht-Listen-/Nicht-Zahl-Eintraege werden
    ausgefiltert, sodass die Route nur saubere Zahlenreihen ausliefert."""
    if raw is None:
        return {}
    try:
        data = json.loads(raw) if isinstance(raw, str) else raw
    except (ValueError, TypeError):
        return {}
    if not isinstance(data, dict):
        return {}
    out: dict[str, list[float]] = {}
    for k, v in data.items():
        if str(k) not in ('24', '25', '26'):
            continue
        if not isinstance(v, list) or not (1 <= len(v) <= 12):
            continue
        # Streng: nur echte (Nicht-bool) endliche Zahlen >= 0; ein einziger ungueltiger Wert verwirft
        # die ganze Jahresreihe (lieber Fallback als vergiftete/NaN-Summe oder kaputte JSON-Response, Codex P2).
        if all(isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) and x >= 0 for x in v):
            out[str(k)] = [float(x) for x in v]
    return out


async def fetch_firm_costs(db: aiosqlite.Connection) -> list[dict]:
    rows = await _fetch_all(db, _FIRM_TABLE)
    for r in rows:
        # month_amounts von JSON-STRING zu dict parsen (Route liefert dann ein dict). Andere
        # Felder bleiben unveraendert.
        if 'month_amounts' in r:
            r['month_amounts'] = _parse_month_amounts(r['month_amounts'])
    return rows


async def create_firm_cost(db: aiosqlite.Connection, values: dict) -> dict:
    return await _create(db, _FIRM_TABLE, _FIRM_FIELDS, values)


async def update_firm_cost(db: aiosqlite.Connection, row_id: str, patch: dict) -> Optional[dict]:
    return await _update(db, _FIRM_TABLE, _FIRM_FIELDS, row_id, patch)


async def delete_firm_cost(db: aiosqlite.Connection, row_id: str) -> bool:
    return await _delete(db, _FIRM_TABLE, row_id)


async def set_firm_active_bulk(db: aiosqlite.Connection, ids: list[str], active: bool) -> int:
    """Setzt active fuer mehrere Firmenzeilen in EINER Transaktion (Master-"Alle aktiv"-Toggle,
    byte-treu tAllFirm). Parametrisiert; nur die uebergebenen ids. Rueckgabe: betroffene Zeilen."""
    if not ids:
        return 0
    placeholders = ', '.join('?' for _ in ids)
    cur = await db.execute(
        f"UPDATE {_FIRM_TABLE} SET active = ?, updated_at = datetime('now') WHERE id IN ({placeholders})",
        [1 if active else 0, *ids],
    )
    return cur.rowcount


async def audit_sync_firm_costs(
    db: aiosqlite.Connection,
    updates: list[dict],
    inserts: list[dict],
) -> dict:
    """Kostenabgleich ohne Überschreiben manueller Änderungen, in einer Transaktion:
      - m26/active eines Bestands-Vendors NUR aktualisieren, wenn der gespeicherte Wert noch dem
        mitgelieferten alten Seed-Wert entspricht (Non-Clobber im WHERE-Guard, Match per mkey).
      - fehlende Posten einfuegen, idempotent per ``WHERE NOT EXISTS (mkey ODER name)`` - keine
        Duplikate, auch bei parallelen Requests (SQLite serialisiert Writes); mkey + ctrl werden
        direkt gesetzt (wie ein frischer Seed, inkl. FIRM_LAST-Join).
    Werte sind parametrisiert; Spaltennamen/Tabelle sind Literale (kein Nutzer-String im SQL-Text).
    inserts: bereits to_values()-normalisiert (active/once/vst als 0/1).

    ONE-SHOT per DB ueber breakeven_audit_marker (PRIMARY KEY): ist die Audit-Version schon vermerkt
    (Sync gelaufen ODER frischer Seed/Reset = bereits Audit-Version), passiert NICHTS -> ein
    spaeteres User-Delete einer Audit-Zeile wird NICHT rueckgaengig gemacht (kein Resurrect). Der
    PRIMARY-KEY-Insert serialisiert zugleich parallele Erst-Calls (nur einer gewinnt)."""
    try:
        await db.execute('INSERT INTO breakeven_audit_marker (version) VALUES (?)', (_AUDIT_MARKER,))
    except aiosqlite.IntegrityError:
        return {'updated': 0, 'inserted': 0, 'already_synced': True}
    updated = 0
    for u in updates:
        cur = await db.execute(
            f"UPDATE {_FIRM_TABLE} SET m26 = ?, updated_at = datetime('now') WHERE mkey = ? AND m26 = ?",
            (u['new_m26'], u['mkey'], u['old_m26']),
        )
        updated += cur.rowcount
        if u.get('old_active') is not None and u.get('new_active') is not None:
            cur2 = await db.execute(
                f"UPDATE {_FIRM_TABLE} SET active = ?, updated_at = datetime('now') WHERE mkey = ? AND active = ?",
                (1 if u['new_active'] else 0, u['mkey'], 1 if u['old_active'] else 0),
            )
            updated += cur2.rowcount
    inserted = 0
    for ins in inserts:
        new_id = _ID_PREFIX[_FIRM_TABLE] + uuid.uuid4().hex[:12]
        cur = await db.execute(
            f"INSERT INTO {_FIRM_TABLE} "
            f"(id, name, category, m24, m25, m26, active, once, vst, ctrl, mkey, position) "
            f"SELECT ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, "
            f"(SELECT COALESCE(MAX(position), -1) + 1 FROM {_FIRM_TABLE}) "
            f"WHERE NOT EXISTS (SELECT 1 FROM {_FIRM_TABLE} WHERE mkey = ? OR name = ?)",
            (new_id, ins['name'], ins['category'], ins['m24'], ins['m25'], ins['m26'],
             ins['active'], ins['once'], ins['vst'], ins['ctrl'], ins['mkey'],
             ins['mkey'], ins['name']),
        )
        inserted += cur.rowcount
    return {'updated': updated, 'inserted': inserted, 'already_synced': False}


async def backfill_firm_month_amounts(db: aiosqlite.Connection, rows: list[dict]) -> int:
    """Echte Monatsreihen je Firmen-Posten und Jahr in month_amounts einpflegen (Backfill).
    rows = [{"name","category","year","amounts":[...]}]. Pro row: die bestehende month_amounts-JSON
    der passenden Zeile (Match per lower(trim(name)) AND lower(trim(category))) laden, den Schluessel
    year (='24'/'25'/'26') auf amounts setzen (merge - andere Jahre bleiben erhalten) und
    zurueckschreiben. EINE Transaktion (get_v2_db committet am Request-Ende), parametrisiert.
    Rueckgabe: Anzahl aktualisierter Zeilen (Treffer mit geschriebenem UPDATE)."""
    updated = 0
    for row in rows:
        name_key = (row.get('name') or '').strip().lower()
        cat_key = (row.get('category') or '').strip().lower()
        amounts = [float(x) for x in row.get('amounts', [])]
        year = str(row.get('year'))
        # Bestehende month_amounts der passenden Zeile(n) laden (Match case-/whitespace-insensitiv).
        existing = await (await db.execute(
            f"SELECT id, month_amounts FROM {_FIRM_TABLE} "
            f"WHERE lower(trim(name)) = ? AND lower(trim(category)) = ?",
            (name_key, cat_key),
        )).fetchall()
        for r in existing:
            rid = r['id'] if isinstance(r, (dict, aiosqlite.Row)) else r[0]
            raw = r['month_amounts'] if isinstance(r, (dict, aiosqlite.Row)) else r[1]
            merged = _parse_month_amounts(raw)
            merged[year] = amounts  # nur das eine Jahr setzen, andere Jahre behalten
            cur = await db.execute(
                f"UPDATE {_FIRM_TABLE} SET month_amounts = ?, updated_at = datetime('now') WHERE id = ?",
                (json.dumps(merged), rid),
            )
            updated += cur.rowcount
    return updated


async def is_audit_synced(db: aiosqlite.Connection) -> bool:
    """True, wenn die aktuelle Audit-Version in dieser DB vermerkt ist (Sync gelaufen ODER frisch
    geseedet/reset). Das Frontend liest dies (GET /firm-costs) und ueberspringt den Sync dann - so
    wird auch nach dem Loeschen einer Audit-Zeile NICHTS mehr eingefuegt (Marker = EINE Wahrheit,
    unabhaengig von loeschbaren Datenzeilen)."""
    row = await (await db.execute(
        'SELECT 1 FROM breakeven_audit_marker WHERE version = ?', (_AUDIT_MARKER,)
    )).fetchone()
    return row is not None


async def _count(db: aiosqlite.Connection, table: str) -> int:
    row = await (await db.execute(
        f'SELECT COUNT(*) AS n FROM {table}'  # table: Literal-Konstante
    )).fetchone()
    return int(row['n'] if isinstance(row, (dict, aiosqlite.Row)) else row[0])


async def _seed(db: aiosqlite.Connection, table: str, marker: str, fields: tuple, rows: list[dict]) -> tuple[bool, int]:
    """Erstbefuellung einer Kostentabelle aus dem Frontend-Daten-Modul (Original-Posten).

    RACE-SICHERER GUARD: zuerst wird der Idempotenz-Marker (breakeven_seed_marker, PRIMARY KEY)
    fuer diese Liste eingefuegt. Schlaegt das fehl (IntegrityError = schon geseedet, auch bei
    parallelem zweiten Request), wird NICHT geseedet - so kann kein gleichzeitiger Doppel-Seed
    Duplikate erzeugen (zwei Requests koennten sonst beide COUNT(*)=0 sehen). Danach alle Zeilen
    in DERSELBEN Transaktion (get_v2_db committet atomar) mit position = Listenindex (byte-treue
    Reihenfolge). Nur Whitelist-Spalten.

    Rueckgabe: (seeded, count). seeded=False + bestehende Anzahl, wenn schon geseedet.
    """
    try:
        await db.execute('INSERT INTO breakeven_seed_marker (list) VALUES (?)', (marker,))
    except aiosqlite.IntegrityError:
        return (False, await _count(db, table))
    # Defensiv: Marker frisch gesetzt, aber die Tabelle ist nicht leer (Posten ohne vorherigen
    # Seed) -> Liste gilt als initialisiert, aber wir kippen NICHT den Seed obendrauf.
    existing = await _count(db, table)
    if existing > 0:
        return (False, existing)
    for pos, values in enumerate(rows):
        cols = [c for c in fields if c in values and c != 'position']
        new_id = _ID_PREFIX[table] + uuid.uuid4().hex[:12]
        insert_cols = ['id'] + cols + ['position']
        placeholders = ', '.join('?' for _ in insert_cols)
        params = [new_id] + [values[c] for c in cols] + [pos]
        await db.execute(
            f'INSERT INTO {table} ({", ".join(insert_cols)}) VALUES ({placeholders})',  # nur Whitelist-Namen
            params,
        )
    return (True, len(rows))


async def reset_and_seed(db: aiosqlite.Connection, firm_rows: list[dict], priv_rows: list[dict]) -> dict:
    """Kosten-Audit-Reset (byte-treu resetAll, nur Kostenlisten): loescht ALLE firm/priv-Zeilen +
    beide Seed-Marker UND seedet die mitgelieferten Default-Posten - alles in EINER Transaktion
    (get_v2_db committet atomar am Request-Ende). ATOMAR: schlaegt ein Insert fehl, rollt der
    GANZE Reset zurueck (kein leerer Zwischenzustand, anders als ein getrennter delete+seed). Der
    Re-Seed laeuft ueber _seed (Marker frisch -> greift). Beruehrt NICHT breakeven_setting."""
    await db.execute(f'DELETE FROM {_FIRM_TABLE}')  # table: Literal-Konstante
    await db.execute(f'DELETE FROM {_PRIV_TABLE}')  # table: Literal-Konstante
    await db.execute('DELETE FROM breakeven_seed_marker')
    _, firm_n = await _seed(db, _FIRM_TABLE, 'firm', _FIRM_FIELDS, firm_rows)
    _, priv_n = await _seed(db, _PRIV_TABLE, 'priv', _PRIV_FIELDS, priv_rows)
    # Re-Seed ist Audit-Version (Reset hat oben alle Marker geloescht) -> Audit-Marker neu setzen.
    await db.execute('INSERT OR IGNORE INTO breakeven_audit_marker (version) VALUES (?)', (_AUDIT_MARKER,))
    return {'firm': firm_n, 'priv': priv_n}


async def seed_firm_costs(db: aiosqlite.Connection, rows: list[dict]) -> tuple[bool, int]:
    result = await _seed(db, _FIRM_TABLE, 'firm', _FIRM_FIELDS, rows)
    # defFirm ist bereits Audit-Version -> Audit-Marker mitsetzen, damit ein spaeterer audit-sync
    # eine vom Nutzer geloeschte Seed-Zeile (z.B. DB Bahn) NICHT wieder einfuegt (kein Resurrect).
    await db.execute('INSERT OR IGNORE INTO breakeven_audit_marker (version) VALUES (?)', (_AUDIT_MARKER,))
    return result


async def seed_priv_costs(db: aiosqlite.Connection, rows: list[dict]) -> tuple[bool, int]:
    return await _seed(db, _PRIV_TABLE, 'priv', _PRIV_FIELDS, rows)


# ---- Private Ausgaben ----

async def fetch_priv_costs(db: aiosqlite.Connection) -> list[dict]:
    rows = await _fetch_all(db, _PRIV_TABLE)
    for r in rows:
        # month_amounts (Migration 091) von JSON-STRING zu dict parsen - gleiche Strenge wie Firma.
        if 'month_amounts' in r:
            r['month_amounts'] = _parse_month_amounts(r['month_amounts'])
    return rows


async def backfill_priv_month_amounts(db: aiosqlite.Connection, rows: list[dict]) -> int:
    """Echte Monatsreihen je Privatposten und Jahr in month_amounts einpflegen (Backfill, analog
    Firma). rows = [{"name","year","amounts":[...]}]. Match per lower(trim(name)) - die Privatliste
    hat KEINE Kategorie (anders als Firma). Pro row: die bestehende month_amounts-JSON der passenden
    Zeile(n) laden, den Schluessel year (='24'/'25'/'26') auf amounts setzen (merge - andere Jahre
    bleiben erhalten) und zurueckschreiben. EINE Transaktion (get_v2_db committet am Request-Ende),
    parametrisiert. Rueckgabe: Anzahl aktualisierter Zeilen."""
    updated = 0
    for row in rows:
        name_key = (row.get('name') or '').strip().lower()
        amounts = [float(x) for x in row.get('amounts', [])]
        year = str(row.get('year'))
        existing = await (await db.execute(
            f"SELECT id, month_amounts FROM {_PRIV_TABLE} WHERE lower(trim(name)) = ?",
            (name_key,),
        )).fetchall()
        for r in existing:
            rid = r['id'] if isinstance(r, (dict, aiosqlite.Row)) else r[0]
            raw = r['month_amounts'] if isinstance(r, (dict, aiosqlite.Row)) else r[1]
            merged = _parse_month_amounts(raw)
            merged[year] = amounts  # nur das eine Jahr setzen, andere Jahre behalten
            cur = await db.execute(
                f"UPDATE {_PRIV_TABLE} SET month_amounts = ?, updated_at = datetime('now') WHERE id = ?",
                (json.dumps(merged), rid),
            )
            updated += cur.rowcount
    return updated


async def create_priv_cost(db: aiosqlite.Connection, values: dict) -> dict:
    return await _create(db, _PRIV_TABLE, _PRIV_FIELDS, values)


async def update_priv_cost(db: aiosqlite.Connection, row_id: str, patch: dict) -> Optional[dict]:
    return await _update(db, _PRIV_TABLE, _PRIV_FIELDS, row_id, patch)


async def delete_priv_cost(db: aiosqlite.Connection, row_id: str) -> bool:
    return await _delete(db, _PRIV_TABLE, row_id)


async def reorder_priv_costs(db: aiosqlite.Connection, ids: list[str]) -> int:
    """Setzt position = Listenindex fuer die uebergebenen ids (Drag&Drop-Umsortierung, byte-treu
    dPrivDrop). EINE Transaktion (get_v2_db committet atomar). Der Aufrufer (Frontend) schickt ALLE
    Privat-ids in der neuen Reihenfolge -> die Positionen werden vollstaendig 0..n-1 neu vergeben,
    keine Kollision mit ausgelassenen Zeilen. Nicht-existente ids sind ein No-op. Parametrisiert."""
    n = 0
    for pos, row_id in enumerate(ids):
        cur = await db.execute(
            f"UPDATE {_PRIV_TABLE} SET position = ?, updated_at = datetime('now') WHERE id = ?",  # table: Literal
            (pos, row_id),
        )
        n += cur.rowcount
    return n


async def set_priv_active_bulk(db: aiosqlite.Connection, ids: list[str], active: bool) -> int:
    """Setzt active fuer mehrere Privatzeilen in EINER Transaktion (Master-"Alle aktiv"-Toggle,
    byte-treu tAllPriv). Parametrisiert; nur die uebergebenen ids. Rueckgabe: betroffene Zeilen."""
    if not ids:
        return 0
    placeholders = ', '.join('?' for _ in ids)
    cur = await db.execute(
        f"UPDATE {_PRIV_TABLE} SET active = ?, updated_at = datetime('now') WHERE id IN ({placeholders})",
        [1 if active else 0, *ids],
    )
    return cur.rowcount


# ---- Singleton-Parameter (031) ----
# Break-even-spezifische Planungs-Parameter. Hebesatz/GewSt-an bleiben in company_profile
# (Frontend liest sie von dort) - hier keine zweite Wahrheit.

async def get_breakeven_setting(db: aiosqlite.Connection) -> dict:
    """Singleton-Parameter lesen. Migration 031 seedet die Zeile id='default'; falls sie
    (frische/teil-migrierte DB) fehlt, idempotent anlegen, sodass immer genau eine Zeile
    mit den Default-Werten zurueckkommt."""
    await db.execute("INSERT OR IGNORE INTO breakeven_setting (id) VALUES ('default')")
    db.row_factory = aiosqlite.Row
    row = await (await db.execute(
        'SELECT * FROM breakeven_setting WHERE id = ?', ('default',)
    )).fetchone()
    return dict(row) if row else {}


async def set_breakeven_setting(db: aiosqlite.Connection, fields: dict) -> dict:
    """Partielles Update der Singleton-Zeile (nur _SETTING_FIELDS). Legt die Zeile bei Bedarf
    idempotent an. Nicht-gewhitelistete Keys werden ignoriert; Werte parametrisiert."""
    await db.execute("INSERT OR IGNORE INTO breakeven_setting (id) VALUES ('default')")
    set_cols = [k for k in _SETTING_FIELDS if k in fields]  # nur Whitelist-Namen, nie Nutzerinput
    if set_cols:
        assignments = ', '.join(f'{col} = ?' for col in set_cols)
        values = [fields[col] for col in set_cols]
        await db.execute(
            f"UPDATE breakeven_setting SET {assignments}, updated_at = datetime('now') WHERE id = 'default'",
            values,
        )
    return await get_breakeven_setting(db)
