"""Repo fuer den Gmail-Beleg-Scan (Option C): Job-Status + Idempotenz-SSOT.

Reine Persistenz - keine IMAP-/PDF-Logik. Die Idempotenz-Funktionen sind die Bremse gegen
Doppel-/verlorene Belege bei Re-Runs, ueberlappenden Zeitraeumen und Doppel-Triggern.
"""
from __future__ import annotations

import uuid
from typing import Any, Optional

import aiosqlite

# Nur diese scan_job-Spalten duerfen per update_scan_job geschrieben werden (kein SQL-Bau
# aus beliebigen Keys - Whitelist).
_SCAN_JOB_UPDATABLE = {
    'mode', 'period_from', 'period_to', 'datumskriterium', 'status', 'cursor',
    'gesehen', 'neu', 'dubletten', 'verworfen', 'manuell', 'error', 'heartbeat_at',
}


async def create_scan_job(
    db: aiosqlite.Connection,
    *,
    mode: str,
    period_from: Optional[str] = None,
    period_to: Optional[str] = None,
    status: str = 'queued',
) -> str:
    job_id = 'scan-' + uuid.uuid4().hex[:12]
    await db.execute(
        """
        INSERT INTO scan_job (job_id, mode, period_from, period_to, status)
        VALUES (?, ?, ?, ?, ?)
        """,
        (job_id, mode, period_from, period_to, status),
    )
    await db.commit()
    return job_id


async def update_scan_job(db: aiosqlite.Connection, job_id: str, **fields: Any) -> None:
    cols = [k for k in fields if k in _SCAN_JOB_UPDATABLE]
    if not cols:
        return
    set_sql = ', '.join(f'{c} = ?' for c in cols) + ", updated_at = datetime('now')"
    params = [fields[c] for c in cols] + [job_id]
    await db.execute(f'UPDATE scan_job SET {set_sql} WHERE job_id = ?', params)
    await db.commit()


async def get_scan_job(db: aiosqlite.Connection, job_id: str) -> Optional[dict]:
    db.row_factory = aiosqlite.Row
    row = await (await db.execute('SELECT * FROM scan_job WHERE job_id = ?', (job_id,))).fetchone()
    return dict(row) if row else None


async def is_processed(
    db: aiosqlite.Connection, gmail_message_id: str, attachment_idx: int = 0
) -> bool:
    """True, wenn diese Nachricht/dieser Anhang schon (nicht-invalidiert) verarbeitet wurde."""
    row = await (await db.execute(
        """
        SELECT 1 FROM processed_message
        WHERE gmail_message_id = ? AND attachment_idx = ? AND status != 'invalidiert'
        """,
        (gmail_message_id, attachment_idx),
    )).fetchone()
    return row is not None


async def processed_status(
    db: aiosqlite.Connection, gmail_message_id: str, attachment_idx: int = 0
) -> Optional[str]:
    """Status der aktiven (nicht-invalidierten) processed_message-Zeile, sonst None.

    Wird beim Re-Scan gebraucht, um ECHT verarbeitete Belege (-> Dublette) von einem nur zur
    Pruefung markierten Review-Kandidaten ('manuell', NICHT hochgeladen) zu unterscheiden - der
    Kandidat darf nicht still zur Dublette werden (sonst verschwindet ein evtl. echter Beleg)."""
    row = await (await db.execute(
        """
        SELECT status FROM processed_message
        WHERE gmail_message_id = ? AND attachment_idx = ? AND status != 'invalidiert'
        """,
        (gmail_message_id, attachment_idx),
    )).fetchone()
    return row[0] if row else None


async def claim(
    db: aiosqlite.Connection,
    *,
    gmail_message_id: str,
    attachment_idx: int = 0,
    job_id: Optional[str] = None,
) -> bool:
    """Atomar reservieren VOR den Side-Effects (PDF-Download/Drive-Ablage).

    Genau EIN ueberlappender Trigger gewinnt den Claim (DB-Constraint entscheidet, nicht ein
    check-then-act) -> schliesst die TOCTOU-Luecke von is_processed()+record_processed(), die
    sonst zu Doppel-Upload fuehrt. Eine 'invalidiert'-Zeile (Force-Reprocess) ist neu beanspruchbar;
    eine aktive (nicht-invalidiert) Zeile blockiert den Claim. Gibt True zurueck, wenn beansprucht.
    """
    cur = await db.execute(
        """
        INSERT INTO processed_message (id, gmail_message_id, attachment_idx, status, job_id)
        VALUES (?, ?, ?, 'claimed', ?)
        ON CONFLICT (gmail_message_id, attachment_idx) DO UPDATE SET
            status = 'claimed',
            job_id = excluded.job_id,
            processed_at = datetime('now')
        WHERE processed_message.status = 'invalidiert'
        """,
        ('pm-' + uuid.uuid4().hex[:12], gmail_message_id, attachment_idx, job_id),
    )
    await db.commit()
    return cur.rowcount == 1


async def record_processed(
    db: aiosqlite.Connection,
    *,
    gmail_message_id: str,
    attachment_idx: int = 0,
    status: str = 'verarbeitet',
    source_sha256: Optional[str] = None,
    beleg_typ: Optional[str] = None,
    ziel_dateiname: Optional[str] = None,
    rechnungsdatum: Optional[str] = None,
    period_label: Optional[str] = None,
    job_id: Optional[str] = None,
) -> None:
    """Finalisiert eine (ggf. geclaimte) Zeile: pro (message_id, attachment_idx) genau eine Zeile.
    Vorhandene Metadaten bleiben erhalten, wenn der Aufruf ein Feld als None laesst (COALESCE) -
    so korrumpiert ein metadaten-armer Re-Run/Retry die SSOT NICHT (ueberschreibt nicht mit NULL).
    Der Endstatus wird immer gesetzt."""
    await db.execute(
        """
        INSERT INTO processed_message
            (id, gmail_message_id, attachment_idx, source_sha256, beleg_typ, ziel_dateiname,
             rechnungsdatum, period_label, status, job_id)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT (gmail_message_id, attachment_idx) DO UPDATE SET
            source_sha256 = COALESCE(excluded.source_sha256, processed_message.source_sha256),
            beleg_typ = COALESCE(excluded.beleg_typ, processed_message.beleg_typ),
            ziel_dateiname = COALESCE(excluded.ziel_dateiname, processed_message.ziel_dateiname),
            rechnungsdatum = COALESCE(excluded.rechnungsdatum, processed_message.rechnungsdatum),
            period_label = COALESCE(excluded.period_label, processed_message.period_label),
            status = excluded.status,
            job_id = COALESCE(excluded.job_id, processed_message.job_id),
            processed_at = datetime('now')
        """,
        ('pm-' + uuid.uuid4().hex[:12], gmail_message_id, attachment_idx, source_sha256,
         beleg_typ, ziel_dateiname, rechnungsdatum, period_label, status, job_id),
    )
    await db.commit()


async def invalidate_processed(
    db: aiosqlite.Connection, gmail_message_id: str, attachment_idx: int = 0
) -> int:
    """Force-Reprocess: markiert die Zeile als 'invalidiert' (auditierbar, nie still geloescht),
    sodass is_processed wieder False liefert. Gibt die Anzahl betroffener Zeilen zurueck."""
    cur = await db.execute(
        """
        UPDATE processed_message SET status = 'invalidiert', processed_at = datetime('now')
        WHERE gmail_message_id = ? AND attachment_idx = ? AND status != 'invalidiert'
        """,
        (gmail_message_id, attachment_idx),
    )
    await db.commit()
    return cur.rowcount


async def period_offene_manuell(db: aiosqlite.Connection, period_label: str) -> int:
    """Anzahl offener Manuell-Faelle einer Periode - Kopplung fuer den Vollstaendigkeits-Status
    (Periode gilt erst als 'vollstaendig', wenn das 0 ist)."""
    row = await (await db.execute(
        "SELECT COUNT(*) FROM processed_message WHERE period_label = ? AND status = 'manuell'",
        (period_label,),
    )).fetchone()
    return int(row[0]) if row else 0
