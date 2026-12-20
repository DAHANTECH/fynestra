"""Übergabe der eigenen Rechnungen an den Steuerpaket-Generator (ein Rechenweg).

FYNESTRA rechnet aus eigenen Rechnungen keine UStVA. Es schreibt alle finalisierten Rechnungen und
Stornos mit Steuerfall, Beträgen je Steuersatz und Zahltag in eine Datei unter DATEV_DATA_ROOT; der
Generator (`scripts/steuerpaket/de/fynestra_rechnungen.py`) bildet daraus die Kennzahlen.

Geschrieben wird nur im Echtbetrieb mit eingerichtetem Generator (APP_ENV=live); die Datei trägt
`app_env`, und der Generator nimmt nur `live` an. Jede Änderung (Finalisieren, Storno, Zahlstatus)
schreibt die Datei vollständig neu (atomar), ebenso jeder Start der Anwendung.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path

import aiosqlite

from app.core.config import settings

FORMAT = 'fynestra-eigene-rechnungen'
VERSION = 1
_LOG = logging.getLogger(__name__)
# Innerhalb eines Prozesses; prozessübergreifend sichert BEGIN IMMEDIATE in schreibe_export.
_LOCK = asyncio.Lock()


def export_aktiv() -> bool:
    return settings.app_env == 'live' and settings.steuerpaket_generator_dir is not None


def export_pfad() -> Path:
    return settings.datev_data_root / 'fynestra' / 'eigene_rechnungen.json'


async def export_inhalt(db: aiosqlite.Connection) -> dict:
    rows = await (await db.execute(
        'SELECT er.nummer, er.art, er.steuerfall, er.rechnungsdatum, er.leistungsdatum, er.dokument_json,'
        ' (SELECT o.nummer FROM eigene_rechnung o WHERE o.belegtransaktion_id = er.storno_von) AS storno_von,'
        ' bt.payment_status, bt.bezahlt_am'
        ' FROM eigene_rechnung er JOIN belegtransaktion bt ON bt.id = er.belegtransaktion_id'
        ' ORDER BY er.jahr, er.laufnummer')).fetchall()
    rechnungen = []
    for r in rows:
        dok = json.loads(r['dokument_json'])
        bezahlt = r['payment_status'] == 'paid' and r['bezahlt_am']
        rechnungen.append({
            'nummer': r['nummer'],
            'art': r['art'],
            'storno_von': r['storno_von'],
            'steuerfall': r['steuerfall'],
            'rechnungsdatum': r['rechnungsdatum'],
            'leistungsdatum': r['leistungsdatum'],
            'land': dok['kunde']['land'],
            'kunde_ust_idnr': dok['kunde'].get('ust_idnr'),
            'bezahlt_am': str(r['bezahlt_am'])[:10] if bezahlt else None,
            'gruppen': dok['gruppen'],
            'netto': dok['summen']['netto'],
            'ust': dok['summen']['ust'],
            'brutto': dok['summen']['brutto'],
        })
    return {'format': FORMAT, 'version': VERSION, 'app_env': settings.app_env,
            'erzeugt_am': datetime.now(timezone.utc).isoformat(timespec='seconds'),
            'rechnungen': rechnungen}


async def schreibe_export(db: aiosqlite.Connection) -> Path | None:
    """Schreibt die Übergabedatei neu, wenn der Export aktiv ist. Gibt den Pfad zurück."""
    if not export_aktiv():
        return None
    async with _LOCK:
        if db.in_transaction:
            await db.commit()
        # Prozessübergreifend: Lesen und Veröffentlichen unter der SQLite-Schreibsperre. Solange sie
        # gehalten wird, kann kein anderer Worker eine Rechnung anlegen oder seinen Export schreiben;
        # ein älterer Stand überschreibt so nie einen neueren.
        await db.execute('BEGIN IMMEDIATE')
        try:
            inhalt = await export_inhalt(db)
            ziel = export_pfad()
            ziel.parent.mkdir(parents=True, exist_ok=True)
            tmp = ziel.with_name(f'.{ziel.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp')
            try:
                tmp.write_text(json.dumps(inhalt, ensure_ascii=False, indent=1), encoding='utf-8')
                os.replace(tmp, ziel)
            finally:
                tmp.unlink(missing_ok=True)
        finally:
            await db.rollback()  # nur gelesen; gibt die Sperre frei
        return ziel


async def schreibe_export_sicher(db: aiosqlite.Connection) -> str | None:
    """Wie schreibe_export, aber ein Fehler bricht die bereits gespeicherte Änderung nicht ab.
    Rückgabe: Hinweistext bei Fehler, sonst None."""
    try:
        await schreibe_export(db)
    except Exception as exc:  # noqa: BLE001 - die Rechnung ist gespeichert, nur die Übergabe fehlt
        _LOG.exception('Übergabe eigener Rechnungen an den Generator fehlgeschlagen')
        return f'Übergabe an den Steuerpaket-Generator fehlgeschlagen ({type(exc).__name__}); ' \
               'sie wird beim nächsten Start nachgeholt.'
    return None
