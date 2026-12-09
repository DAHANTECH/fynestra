"""Repo fuer den Live-Drive-Dedup-Index (Migration 083).

Reine Persistenz - die "welcher Beleg existiert schon"-Registry, getrennt von der
Gmail-Idempotenz (gmail_scan_repo / processed_message). Vor jedem Upload wird find_duplicate()
befragt; nach erfolgreichem Upload und beim Backfill wird record() geschrieben.
"""
from __future__ import annotations

import uuid
from typing import Optional, Tuple

import aiosqlite


async def find_duplicate(
    db: aiosqlite.Connection,
    *,
    source_sha256: str,
    semantic_key: Optional[str] = None,
) -> Tuple[Optional[str], Optional[dict]]:
    """Existiert der Beleg bereits?

    Rueckgabe (kind, row):
      - ('sha', row)       -> byte-gleicher Treffer (SHA-256). EINDEUTIG -> Auto-Dublette.
      - ('semantic', row)  -> nur Zweitschluessel-Treffer (re-gerendert/andere Bytes).
                              WAHRSCHEINLICH, nicht sicher -> Review-Kandidat, NIE stiller Skip.
      - (None, None)       -> kein Treffer.

    SHA hat Vorrang (die staerkere Aussage). Der semantische Lookup ignoriert NULL-Keys.
    """
    db.row_factory = aiosqlite.Row
    sha_row = await (await db.execute(
        'SELECT * FROM dedup_index WHERE source_sha256 = ? LIMIT 1', (source_sha256,)
    )).fetchone()
    if sha_row is not None:
        return ('sha', dict(sha_row))

    if semantic_key:
        sem_row = await (await db.execute(
            'SELECT * FROM dedup_index WHERE semantic_key = ? LIMIT 1', (semantic_key,)
        )).fetchone()
        if sem_row is not None:
            return ('semantic', dict(sem_row))

    return (None, None)


async def record(
    db: aiosqlite.Connection,
    *,
    source_sha256: str,
    semantic_key: Optional[str] = None,
    dedup_source: str,
    source_ref: Optional[str] = None,
    beleg_nr: Optional[str] = None,
    betrag: Optional[str] = None,
    ziel_dateiname: Optional[str] = None,
    commit: bool = True,
) -> bool:
    """Beleg in die Registry aufnehmen. Idempotent ueber UNIQUE(source_sha256) (INSERT OR IGNORE):
    ein erneuter Backfill oder ein Doppel-Record legt keine zweite Zeile an. Gibt True zurueck,
    wenn eine neue Zeile entstand. commit=False, wenn der Aufrufer den Record als Teil einer
    GROESSEREN Transaktion schreibt (z.B. _import_receipt_candidates: ein Commit/Rollback fuer
    Receipt + Datei + Dedup-Eintrag) - dann darf record() nicht zwischen-committen."""
    cur = await db.execute(
        """
        INSERT OR IGNORE INTO dedup_index
            (id, source_sha256, semantic_key, dedup_source, source_ref, beleg_nr, betrag, ziel_dateiname)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        ('di-' + uuid.uuid4().hex[:12], source_sha256, semantic_key, dedup_source,
         source_ref, beleg_nr, betrag, ziel_dateiname),
    )
    if commit:
        await db.commit()
    return cur.rowcount == 1


async def remove_by_source_ref(db: aiosqlite.Connection, source_ref: str) -> int:
    """Registry-Zeile(n) zu einer Quelle entfernen - Kopplung an den Force-Reprocess
    (invalidate_processed): wird ein Gmail-Beleg bewusst erneut eingelesen, darf der Dedup-Index
    den Re-Upload nicht blockieren. Gibt die Anzahl entfernter Zeilen zurueck."""
    cur = await db.execute('DELETE FROM dedup_index WHERE source_ref = ?', (source_ref,))
    await db.commit()
    return cur.rowcount
