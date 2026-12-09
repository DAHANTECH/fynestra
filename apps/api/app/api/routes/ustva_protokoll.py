"""ELSTER-Übertragungsprotokoll: Momentaufnahme, Upload, Abgleich und Ablage (Teilauftrag 1).

Spezifikation: docs/steuerpaket/spec-übertragungsprotokoll-upload.md.

POST /ustva/export-snapshot   hält die heruntergeladene ELSTER-XML als Sollfassung fest.
POST /ustva/protokoll         liest das Protokoll, gleicht es ab und übernimmt es:
                              PDF nach `DE/<JJJJ-MM>_<Monat>_Steuerpaket_DE/Sonstige/`,
                              ustva_authority, tax_filing und tax_package_run in einer Transaktion.
GET  /ustva/protokoll         Stand des Zeitraums; holt einen fehlenden Drive-Link nach.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import re
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal, Optional

import aiosqlite
from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, model_validator

from app.core.config import settings
from app.core.database import get_v2_db
from app.repositories.tax_filing_repo import build_idempotenz_key, upsert_filing
from app.repositories.tax_package_repo import build_package_key, upsert_package_run
from app.repositories.ustva_authority_repo import (
    fetch_meldung_mit_protokoll,
    fetch_protokoll_meldung,
    fetch_sollfassung_meldung,
    meldung_aus_protokoll_anlegen,
    period_label_für,
    protokoll_an_meldung,
    protokoll_link_setzen,
)
from app.repositories.ustva_export_snapshot_repo import fetch_latest_snapshot, insert_snapshot
from app.services.elster_protokoll import (
    Protokoll,
    ProtokollFehler,
    Sollfassung,
    abgleichen,
    berichtigt_aus_meldung,
    kennzahlen_aus_meldung,
    meldung_aus_kennzahlen,
    protokoll_lesen,
)
from app.services.tax_package_drive_sync_export import (
    drive_datei_id,
    drive_link,
    protokoll_ablage_zurücknehmen,
    protokoll_ablegen,
    steuerpaket_drive_base,
    steuerpaket_monatsordner,
)

router = APIRouter(tags=['ustva-protokoll'])

MAX_PROTOKOLL_BYTES = 20 * 1024 * 1024
# Google Drive für Desktop setzt die Datei-ID erst nach dem Sync; so lange wartet der Upload.
DRIVE_ID_WARTEZEIT_S = 30.0
DRIVE_ID_INTERVALL_S = 1.0
_KZ = re.compile(r'^\d{2}$')


def _prüfe_periode(period_kind: str, period_index: int) -> None:
    grenze = 12 if period_kind == 'monat' else 4
    if not 1 <= period_index <= grenze:
        raise HTTPException(status_code=422, detail=f'period_index {period_index} passt nicht zu {period_kind}')


class SnapshotBody(BaseModel):
    period_year: int = Field(ge=2000, le=2100)
    period_kind: Literal['monat', 'quartal']
    period_index: int
    berichtigt: bool = False
    kennzahlen: dict[str, float]
    xml: str = Field(min_length=1, max_length=2_000_000)

    @model_validator(mode='after')
    def _check(self) -> 'SnapshotBody':
        _prüfe_periode(self.period_kind, self.period_index)
        falsch = [kz for kz in self.kennzahlen if not _KZ.match(kz)]
        if falsch:
            raise ValueError(f'Ungültige Kennzahl: {", ".join(falsch)}')
        if '83' not in self.kennzahlen:
            raise ValueError('Kz 83 fehlt')
        return self


@router.post('/ustva/export-snapshot')
async def export_snapshot(body: SnapshotBody, v2_db: aiosqlite.Connection = Depends(get_v2_db)) -> dict:
    # Beträge als Dezimaltext speichern (keine Fließkomma-Artefakte in der Sollfassung).
    kennzahlen = {kz: format(Decimal(str(wert)), 'f') for kz, wert in body.kennzahlen.items()}
    return await insert_snapshot(
        v2_db, period_year=body.period_year, period_kind=body.period_kind,
        period_index=body.period_index, berichtigt=body.berichtigt, kennzahlen=kennzahlen, xml=body.xml,
    )


def protokoll_dateiname(label: str, transferticket: str) -> str:
    return f'UStVA_{label}_Uebertragungsprotokoll_{transferticket}.pdf'


def _de_base(period_year: int) -> Path:
    root = settings.steuerpaket_drive_root
    if root is None and settings.app_env != 'live':
        raise HTTPException(
            status_code=409,
            detail='Drive-Ablage nur im Live-Betrieb oder mit STEUERPAKET_DRIVE_ROOT (Test-Ordner).',
        )
    try:
        return steuerpaket_drive_base(period_year, 'DE', root)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


def _protokoll_pfad(period_year: int, period_kind: str, period_index: int, transferticket: str) -> Path:
    label = period_label_für(period_year, period_kind, period_index)
    return (_de_base(period_year) / steuerpaket_monatsordner(period_year, period_kind, period_index)
            / 'Sonstige' / protokoll_dateiname(label, transferticket))


async def _warte_auf_drive_id(pfad: Path) -> Optional[str]:
    versuche = max(1, int(DRIVE_ID_WARTEZEIT_S / DRIVE_ID_INTERVALL_S) + 1)
    for versuch in range(versuche):
        item_id = await asyncio.to_thread(drive_datei_id, pfad)
        if item_id or versuch == versuche - 1:
            return item_id
        await asyncio.sleep(DRIVE_ID_INTERVALL_S)
    return None


def _nachweis_vorläufig(transferticket: str) -> str:
    # Steht in tax_filing/tax_package_run, bis Drive die Datei-ID vergeben hat.
    return f'ELSTER-Transferticket {transferticket}'


async def _sollfassung(db: aiosqlite.Connection, period_year: int, period_kind: str,
                       period_index: int) -> Optional[Sollfassung]:
    """Jüngste XML-Momentaufnahme oder jüngste Meldung ohne Transferticket; die jüngere gewinnt.

    Eine Momentaufnahme, nach der schon eine neuere Meldung (etwa eine außerhalb von FYNESTRA
    erzeugte Berichtigung) angelegt wurde, ist nicht mehr die Fassung, die eingereicht wurde.
    """
    snapshot = await fetch_latest_snapshot(db, period_year, period_kind, period_index)
    meldung = await fetch_sollfassung_meldung(db, period_label_für(period_year, period_kind, period_index))
    if meldung and (snapshot is None or str(meldung['imported_at']) > str(snapshot['created_at'])):
        try:
            provenance = json.loads(meldung['provenance_json'] or '{}')
        except json.JSONDecodeError:
            provenance = {}
        return Sollfassung(quelle='meldung', ref_id=meldung['id'], zeitpunkt=str(meldung['imported_at']),
                           berichtigt=berichtigt_aus_meldung(provenance),
                           kennzahlen=kennzahlen_aus_meldung(meldung, provenance))
    if snapshot:
        return Sollfassung(quelle='momentaufnahme', ref_id=snapshot['id'], zeitpunkt=str(snapshot['created_at']),
                           berichtigt=bool(snapshot['berichtigt']),
                           kennzahlen={kz: Decimal(w) for kz, w in json.loads(snapshot['kennzahlen_json']).items()})
    return None


async def _steuernummer(db: aiosqlite.Connection) -> Optional[str]:
    row = await (await db.execute('SELECT st_nr_de FROM company_profile LIMIT 1')).fetchone()
    return row[0] if row and row[0] else None


async def _status_setzen(db: aiosqlite.Connection, *, period_year: int, period_kind: str, period_index: int,
                         eingang_server_at: str, nachweis: str) -> None:
    """tax_filing (UVA) auf eingereicht, tax_package_run (de_ustva) auf submitted, beide mit
    demselben Nachweis. Die Notiz der Frist bleibt erhalten."""
    key = build_idempotenz_key('DE', 'uva', period_year, period_kind, period_index)
    row = await (await db.execute('SELECT note FROM tax_filing WHERE idempotenz_key = ?', (key,))).fetchone()
    await upsert_filing(
        db, country='DE', kind='uva', period_year=period_year, period_kind=period_kind,
        period_index=period_index, status='eingereicht', erledigt_am=eingang_server_at[:10],
        nachweis_ref=nachweis, note=row[0] if row else None,
    )
    await upsert_package_run(
        db, package_type='de_ustva', period_year=period_year, period_kind=period_kind,
        period_index=period_index, status='submitted', protocol_ref=nachweis,
        submitted_at_override=eingang_server_at,
    )


async def _link_nachholen(db: aiosqlite.Connection, meldung: dict[str, Any]) -> dict[str, Any]:
    """Setzt den Drive-Link, sobald das Dateiattribut da ist, an Meldung, Frist und Paketlauf.
    Frist und Paketlauf nur, wenn sie noch den vorläufigen Nachweis dieses Tickets tragen."""
    if meldung.get('protokoll_link') or not meldung.get('transferticket'):
        return meldung
    year = int(meldung['period_year'])
    kind = 'monat' if meldung['period_kind'] == 'month' else 'quartal'
    index = int(meldung['period_month'] if kind == 'monat' else meldung['period_quarter'])
    try:
        pfad = _protokoll_pfad(year, kind, index, meldung['transferticket'])
    except HTTPException:
        return meldung
    item_id = await asyncio.to_thread(drive_datei_id, pfad) if pfad.exists() else None
    if not item_id:
        return meldung
    link = drive_link(item_id)
    meldung = await protokoll_link_setzen(db, meldung['id'], link)
    vorläufig = _nachweis_vorläufig(meldung['transferticket'])
    key = build_idempotenz_key('DE', 'uva', year, kind, index)
    filing = await (await db.execute(
        'SELECT nachweis_ref, note, eingereicht_am FROM tax_filing WHERE idempotenz_key = ?', (key,))).fetchone()
    if filing and filing[0] == vorläufig:
        await upsert_filing(db, country='DE', kind='uva', period_year=year, period_kind=kind,
                            period_index=index, status='eingereicht', erledigt_am=filing[2],
                            nachweis_ref=link, note=filing[1])
    run = await (await db.execute(
        'SELECT protocol_ref, status FROM tax_package_run WHERE package_key = ?',
        (build_package_key('de_ustva', year, kind, index),))).fetchone()
    if run and run[0] == vorläufig:
        await upsert_package_run(db, package_type='de_ustva', period_year=year, period_kind=kind,
                                 period_index=index, status=run[1], protocol_ref=link)
    return meldung


def _antwort(meldung: dict[str, Any], status: Optional[str] = None) -> dict[str, Any]:
    link = meldung.get('protokoll_link')
    return {
        'transferticket': meldung['transferticket'],
        'eingang_server_at': meldung['eingang_server_at'],
        'drive_link': link,
        'datei': protokoll_dateiname(meldung['period_label'], meldung['transferticket']),
        'status': status or ('übernommen' if link else 'link folgt'),
    }


def _ablehnen(detail: str, abweichungen: list[dict[str, Any]] | None = None) -> JSONResponse:
    return JSONResponse(status_code=422, content={'detail': detail, 'abweichungen': abweichungen or []})


@router.post('/ustva/protokoll')
async def protokoll_übernehmen(
    datei: UploadFile = File(...),
    period_year: int = Query(..., ge=2000, le=2100),
    period_kind: Literal['monat', 'quartal'] = Query(...),
    period_index: int = Query(...),
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> Any:
    _prüfe_periode(period_kind, period_index)
    inhalt = await datei.read(MAX_PROTOKOLL_BYTES + 1)
    if len(inhalt) > MAX_PROTOKOLL_BYTES:
        raise HTTPException(status_code=413, detail='Datei zu groß (max. 20 MB)')
    if not inhalt.startswith(b'%PDF-'):
        raise HTTPException(status_code=415, detail='Nur PDF-Dateien werden akzeptiert')
    sha = hashlib.sha256(inhalt).hexdigest()

    vorhanden = await fetch_meldung_mit_protokoll(v2_db, sha256=sha)
    if vorhanden:
        vorhanden = await _link_nachholen(v2_db, vorhanden)
        return _antwort(vorhanden, 'bereits übernommen')

    try:
        protokoll: Protokoll = await asyncio.to_thread(protokoll_lesen, inhalt)
    except ProtokollFehler as fehler:
        return _ablehnen(str(fehler))

    vorhanden = await fetch_meldung_mit_protokoll(v2_db, transferticket=protokoll.transferticket)
    if vorhanden:
        vorhanden = await _link_nachholen(v2_db, vorhanden)
        return _antwort(vorhanden, 'bereits übernommen')

    soll = await _sollfassung(v2_db, period_year, period_kind, period_index)
    if soll is None:
        return _ablehnen('Für diesen Zeitraum gibt es keine Sollfassung: weder eine heruntergeladene '
                         'ELSTER-XML noch eine Meldung ohne Transferticket.')
    abweichungen = abgleichen(
        protokoll, soll, steuernummer_soll=await _steuernummer(v2_db),
        period_year=period_year, period_kind=period_kind, period_index=period_index,
    )
    if abweichungen:
        return _ablehnen('Das Protokoll weicht von der Sollfassung ab; nichts wurde übernommen.', abweichungen)

    label = period_label_für(period_year, period_kind, period_index)
    dateiname = protokoll_dateiname(label, protokoll.transferticket)
    try:
        ablage = await asyncio.to_thread(
            protokoll_ablegen, inhalt, de_base=_de_base(period_year),
            ordnername=steuerpaket_monatsordner(period_year, period_kind, period_index), dateiname=dateiname,
        )
    except ValueError as fehler:
        raise HTTPException(status_code=503, detail=str(fehler)) from fehler

    gleichzeitig = False
    try:
        item_id = await _warte_auf_drive_id(ablage.pfad)
        link = drive_link(item_id) if item_id else None
        protokoll_felder = dict(transferticket=protokoll.transferticket,
                                eingang_server_at=protokoll.eingang_server_at,
                                protokoll_link=link, protokoll_sha256=sha)
        if soll.quelle == 'meldung':
            meldung = await protokoll_an_meldung(v2_db, soll.ref_id, **protokoll_felder)
        else:
            spalten, zusatz = meldung_aus_kennzahlen(protokoll.kennzahlen)
            meldung = await meldung_aus_protokoll_anlegen(
                v2_db, period_year=period_year, period_kind=period_kind, period_index=period_index,
                spalten=spalten, source_file=dateiname,
                provenance={'quelle': 'elster_protokoll', 'momentaufnahme_id': soll.ref_id,
                            'berichtigt': protokoll.berichtigt, 'parser': 'elster_protokoll.protokoll_lesen',
                            **zusatz},
                **protokoll_felder,
            )
        if meldung is None:
            # Doppelklick: ein gleichzeitiger Upload desselben Protokolls hat die Meldung zwischen
            # Idempotenzprüfung und Schreiben übernommen. Unten zurücknehmen, nicht hier: der
            # except-Zweig darf die Ablage nicht ein zweites Mal zurücknehmen.
            gleichzeitig = True
        else:
            # Frist und Paketlauf folgen nur dem jüngsten Protokoll: ein nachgereichtes älteres
            # Protokoll (etwa die Erstmeldung vor einer Berichtigung) setzt das Datum nicht zurück.
            jüngstes = await fetch_protokoll_meldung(v2_db, label)
            if jüngstes and jüngstes['transferticket'] == protokoll.transferticket:
                await _status_setzen(v2_db, period_year=period_year, period_kind=period_kind,
                                     period_index=period_index, eingang_server_at=protokoll.eingang_server_at,
                                     nachweis=link or _nachweis_vorläufig(protokoll.transferticket))
            await v2_db.commit()
    except Exception:
        await v2_db.rollback()
        protokoll_ablage_zurücknehmen(ablage)
        raise
    if gleichzeitig:
        await v2_db.rollback()
        protokoll_ablage_zurücknehmen(ablage)
        vorhanden = await fetch_meldung_mit_protokoll(v2_db, transferticket=protokoll.transferticket)
        if vorhanden:
            return _antwort(vorhanden, 'bereits übernommen')
        raise HTTPException(status_code=409, detail='Ein gleichzeitiger Upload lief; bitte den Stand neu laden.')
    return _antwort(meldung)


@router.get('/ustva/protokoll')
async def protokoll_stand(
    period_year: int = Query(..., ge=2000, le=2100),
    period_kind: Literal['monat', 'quartal'] = Query(...),
    period_index: int = Query(...),
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> dict:
    _prüfe_periode(period_kind, period_index)
    meldung = await fetch_protokoll_meldung(v2_db, period_label_für(period_year, period_kind, period_index))
    if meldung is None:
        return {'status': 'fehlt'}
    return _antwort(await _link_nachholen(v2_db, meldung))
