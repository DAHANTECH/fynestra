"""audit_log (017) - append-only Aenderungsprotokoll.

GoBD-Mechanismus laut ADR-015: keine harte Festschreibungssperre, stattdessen
lueckenlose Nachvollziehbarkeit. Dieser Helfer ist der erste Schreiber auf audit_log;
weitere Schreibpfade (G2-Module) nutzen ihn wieder. Das Log selbst ist per Trigger (017)
unveraenderbar (UPDATE/DELETE geblockt) - die Manipulationssicherheit liegt im Schema.

Kein eigener commit: get_v2_db committet die Request-Transaktion am Ende, sodass
Fach-Insert + Audit-Eintrag atomar in EINER Transaktion liegen (entweder beide oder keiner).
"""
from __future__ import annotations

import json
import uuid
from typing import Any, Optional

import aiosqlite

# Spiegelt das CHECK aus 017_audit_log.sql - frueh fehlschlagen statt IntegrityError.
_ACTIONS = ('create', 'update', 'storno', 'festschreiben', 'tombstone')


async def append_audit(
    db: aiosqlite.Connection,
    *,
    entity_type: str,
    entity_id: str,
    action: str,
    before: Optional[dict[str, Any]] = None,
    after: Optional[dict[str, Any]] = None,
    reason: Optional[str] = None,
    actor: Optional[str] = None,
) -> None:
    """Schreibt einen Audit-Eintrag. before/after werden als deterministisches JSON
    (sort_keys) abgelegt, damit Diffs stabil vergleichbar sind. actor bleibt None bis Auth
    existiert (017 erlaubt das explizit)."""
    if action not in _ACTIONS:
        raise ValueError(f'audit action ungueltig: {action!r}')
    await db.execute(
        'INSERT INTO audit_log '
        '(id, entity_type, entity_id, action, actor, before_json, after_json, reason) '
        'VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
        (
            'al-' + uuid.uuid4().hex[:12],
            entity_type,
            entity_id,
            action,
            actor,
            json.dumps(before, ensure_ascii=False, sort_keys=True) if before is not None else None,
            json.dumps(after, ensure_ascii=False, sort_keys=True) if after is not None else None,
            reason,
        ),
    )


async def lies_felder(db: aiosqlite.Connection, tabelle: str, zeilen_id: str,
                      felder: list[str]) -> dict[str, Any]:
    """Gespeicherter Stand der Felder einer Zeile ({} wenn es sie nicht gibt), für den
    Vorher-/Nachher-Vergleich eines Audit-Eintrags. tabelle und felder müssen Konstanten bzw.
    eine Whitelist des Aufrufers sein, nie Nutzereingabe: sie stehen im SQL-Text."""
    async with db.execute(
        'SELECT {} FROM {} WHERE id = ?'.format(', '.join(felder), tabelle), (zeilen_id,)
    ) as cur:
        row = await cur.fetchone()
    return dict(zip(felder, tuple(row))) if row else {}


async def gesperrter_stand(db: aiosqlite.Connection, tabelle: str, zeilen_id: str,
                           felder: list[str], bedingung: str = '') -> Optional[dict[str, Any]]:
    """Wie lies_felder, aber erst nach dem Erwerb der Schreibsperre gelesen; None, wenn es die
    Zeile nicht gibt oder sie die `bedingung` nicht erfüllt. `bedingung` ist ein konstantes
    SQL-Fragment des Aufrufers (" AND ..."), damit der Helfer dieselbe Schutzbedingung trägt wie
    das eigentliche UPDATE und keine geschützte Zeile sperrt.

    Ein wirkungsloses UPDATE (erste Vergleichsspalte auf sich selbst, nicht jede Tabelle hat
    updated_at) eröffnet die Schreibtransaktion der Request-Verbindung (get_v2_db: implizite
    Transaktion, Commit am Ende, Rollback bei Fehler). Bis zum Commit kann kein anderer Schreiber
    die Zeile ändern, der gelesene Vorher-Stand bleibt also bis zum eigenen Schreiben gültig. Ohne
    das liest A, B speichert, A speichert und protokolliert einen falschen oder gar keinen Wechsel
    (Codex P2)."""
    cur = await db.execute(
        'UPDATE {0} SET {1} = {1} WHERE id = ?{2}'.format(tabelle, felder[0], bedingung),
        (zeilen_id,))
    if cur.rowcount == 0:
        return None
    return await lies_felder(db, tabelle, zeilen_id, felder)
