"""ustva_export_snapshot (101): die heruntergeladene ELSTER-XML als Sollfassung.

Der UVA-Tab schreibt beim Download eine Zeile; der Protokoll-Upload vergleicht das
Übertragungsprotokoll mit der jüngsten Zeile des Zeitraums.
"""
from __future__ import annotations

import hashlib
import json
import uuid
from typing import Optional

import aiosqlite


def xml_sha256(xml: str) -> str:
    """Prüfsumme der Bytes, wie sie heruntergeladen werden (ISO-8859-15, siehe encodeElsterXml)."""
    try:
        daten = xml.encode('iso8859_15')
    except UnicodeEncodeError:
        daten = xml.encode('utf-8')
    return hashlib.sha256(daten).hexdigest()


async def insert_snapshot(
    db: aiosqlite.Connection,
    *,
    period_year: int,
    period_kind: str,
    period_index: int,
    berichtigt: bool,
    kennzahlen: dict[str, str],
    xml: str,
) -> dict:
    snapshot_id = 'ues-' + uuid.uuid4().hex[:12]
    sha = xml_sha256(xml)
    await db.execute(
        'INSERT INTO ustva_export_snapshot '
        '(id, period_year, period_kind, period_index, berichtigt, kennzahlen_json, xml_sha256, xml_text) '
        'VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
        (snapshot_id, period_year, period_kind, period_index, 1 if berichtigt else 0,
         json.dumps(kennzahlen, sort_keys=True), sha, xml),
    )
    return {'id': snapshot_id, 'xml_sha256': sha}


async def fetch_latest_snapshot(
    db: aiosqlite.Connection, period_year: int, period_kind: str, period_index: int,
) -> Optional[dict]:
    db.row_factory = aiosqlite.Row
    row = await (await db.execute(
        'SELECT * FROM ustva_export_snapshot '
        'WHERE period_year = ? AND period_kind = ? AND period_index = ? '
        'ORDER BY created_at DESC, rowid DESC LIMIT 1',
        (period_year, period_kind, period_index),
    )).fetchone()
    return dict(row) if row else None
