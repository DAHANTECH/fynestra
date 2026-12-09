"""Belegklaerung - §13b-Einordnung der lexoffice-Eingangsrechnungen ueber das
Lieferantenland. Liefert die offene Warteschlange, proxyt die Original-Rechnung aus
LexOffice (PDF) und nimmt die Einordnung entgegen.

Datenwahrheit: es gibt zu diesen Belegen keine Bankbewegung - die UI zeigt Rechnung +
Buchung, keine erfundene Bank-Matching-Zeile. Geschrieben wird nur vendor.land (->
deterministische §13b-Ableitung) bzw. needs_review (offen fuer manuelle Klaerung).
"""
from __future__ import annotations

import asyncio
import re
from pathlib import Path as FsPath
from typing import List, Optional

import aiosqlite
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, field_validator

from app.core.config import settings
from app.core.database import get_v2_db
from app.repositories.audit_repo import append_audit, gesperrter_stand
from app.repositories.credential_repo import get_credentials
from app.services.lexoffice_client import fetch_voucher_sync, fetch_file_sync
from app.services.tax_13b import treatment_for_land, region_of, is_junk_name

router = APIRouter(tags=['classification'])

# §13b-Muster: auslaendische Eingangsrechnung, netto gebucht (Satz ausgewiesen, 0 USt),
# aktiv (nicht storniert), noch nicht klassifiziert.
_PATTERN = ("source='lexoffice' AND type='expense' AND is_cancelled=0 "
            "AND ust_rate>0 AND ust_amount=0")
# Grund im audit_log für alle Einträge dieser Seite.
_AUDIT_GRUND = 'belegklaerung'


MAX_PDF_BYTES = 20 * 1024 * 1024   # 20 MB Obergrenze fuer hochgeladene Belege
_SAFE_ID = re.compile(r'[^A-Za-z0-9._-]')


def _belege_dir() -> FsPath:
    """Lokaler, gitignored Belege-Ordner neben der DB (data/<env>/belege/)."""
    d = settings.db_path.parent / 'belege'
    d.mkdir(parents=True, exist_ok=True)
    return d


def _local_beleg_file(beleg_path: Optional[str]) -> Optional[FsPath]:
    """Aufgeloester lokaler Pfad zu einem angehaengten Beleg - nur wenn er WIRKLICH
    innerhalb des belege-Ordners liegt (Schutz gegen Path-Traversal) und existiert."""
    if not beleg_path:
        return None
    base = _belege_dir().resolve()
    p = (settings.db_path.parent / beleg_path).resolve()
    try:
        p.relative_to(base)
    except ValueError:
        return None
    return p if p.is_file() else None


def _extract_file_id(files) -> Optional[str]:
    """Robust gegen beide LexOffice-Shapes: 'files' kann eine Liste von String-IDs sein
    oder ein Objekt/Listenelement mit 'documentFileId'."""
    if isinstance(files, str):
        return files or None
    if isinstance(files, dict):
        fid = files.get('documentFileId') or files.get('id')
        return fid or None
    if isinstance(files, (list, tuple)) and files:
        first = files[0]
        if isinstance(first, str):
            return first or None
        if isinstance(first, dict):
            fid = first.get('documentFileId') or first.get('id')
            return fid or None
    return None


class SampleBeleg(BaseModel):
    external_id: str
    date: str
    brutto: Optional[float]
    invoice_number: Optional[str]


class QueueVendor(BaseModel):
    vendor_id: str
    name: str
    land: Optional[str]
    belege: int
    netto: float
    sample: Optional[SampleBeleg]
    junk: bool   # nicht identifizierbarer Sammelposten/Junk-Name -> UI warnt 'eher Unklar'


class QueueResponse(BaseModel):
    open_vendors: List[QueueVendor]
    total_belege: int          # §13b-Muster gesamt (aktiv)
    resolved_belege: int       # davon klassifiziert oder als review markiert
    open_belege: int


class VendorDecision(BaseModel):
    vendor_id: str
    action: str                # 'classify' | 'review'
    land: Optional[str] = None

    @field_validator('action')
    @classmethod
    def _a(cls, v: str) -> str:
        if v not in ('classify', 'review'):
            raise ValueError("action muss 'classify' oder 'review' sein")
        return v


class DecisionResult(BaseModel):
    vendor_id: str
    action: str
    treatment: Optional[str]
    belege_updated: int


@router.get('/classification/queue', response_model=QueueResponse)
async def get_queue(v2_db: aiosqlite.Connection = Depends(get_v2_db)) -> QueueResponse:
    v2_db.row_factory = aiosqlite.Row
    total = (await (await v2_db.execute(
        f'SELECT COUNT(*) n FROM belegtransaktion WHERE {_PATTERN}')).fetchone())['n']
    resolved = (await (await v2_db.execute(
        f'SELECT COUNT(*) n FROM belegtransaktion WHERE {_PATTERN} '
        'AND (tax_rate_id IS NOT NULL OR needs_review=1)')).fetchone())['n']

    rows = await (await v2_db.execute(
        f"""SELECT v.id vendor_id, v.name, v.land, COUNT(*) belege, ROUND(SUM(b.netto),2) netto
            FROM belegtransaktion b JOIN vendor v ON b.vendor_id=v.id
            WHERE {_PATTERN} AND b.tax_rate_id IS NULL AND b.needs_review=0
            GROUP BY v.id ORDER BY netto DESC""")).fetchall()

    out: list[QueueVendor] = []
    for r in rows:
        s = await (await v2_db.execute(
            f"""SELECT external_id, date, brutto, invoice_number FROM belegtransaktion
                WHERE vendor_id=? AND {_PATTERN} AND tax_rate_id IS NULL AND needs_review=0
                ORDER BY netto DESC LIMIT 1""", (r['vendor_id'],))).fetchone()
        sample = SampleBeleg(external_id=s['external_id'], date=s['date'],
                             brutto=s['brutto'], invoice_number=s['invoice_number']) if s else None
        out.append(QueueVendor(vendor_id=r['vendor_id'], name=r['name'], land=r['land'],
                               belege=r['belege'], netto=r['netto'] or 0.0, sample=sample,
                               junk=is_junk_name(r['name'])))
    return QueueResponse(open_vendors=out, total_belege=total,
                         resolved_belege=resolved, open_belege=total - resolved)


@router.get('/classification/voucher-file/{external_id}')
async def get_voucher_file(external_id: str,
                           v2_db: aiosqlite.Connection = Depends(get_v2_db)) -> Response:
    """Proxyt die Original-Rechnung (PDF) aus LexOffice. Nur fuer bekannte lexoffice-Belege
    (kein offener Proxy). Credential bleibt serverseitig."""
    v2_db.row_factory = aiosqlite.Row
    known = await (await v2_db.execute(
        "SELECT beleg_path FROM belegtransaktion WHERE external_id=? AND source='lexoffice' LIMIT 1",
        (external_id,))).fetchone()
    if known is None:
        raise HTTPException(status_code=404, detail='Beleg nicht gefunden')

    # Lokal angehängte PDF-Rechnung hat Vorrang vor der LexOffice-Datei.
    local = _local_beleg_file(known['beleg_path'])
    if local is not None:
        return Response(content=local.read_bytes(), media_type='application/pdf',
                        headers={'Content-Disposition': 'inline',
                                 'X-Content-Type-Options': 'nosniff', 'Cache-Control': 'no-store'})

    creds = await get_credentials(v2_db, 'lexoffice')
    api_key = (creds or {}).get('api_key')
    if not api_key:
        raise HTTPException(status_code=503, detail='LexOffice nicht verbunden')

    status, body = await asyncio.to_thread(fetch_voucher_sync, api_key, external_id)
    if status != 200 or not body:
        raise HTTPException(status_code=502, detail=f'Voucher nicht abrufbar (HTTP {status})')
    file_id = _extract_file_id(body.get('files'))
    if not file_id:
        raise HTTPException(status_code=404, detail='Keine Belegdatei vorhanden')
    fstatus, content, ctype = await asyncio.to_thread(fetch_file_sync, api_key, file_id)
    if fstatus != 200 or not content:
        raise HTTPException(status_code=502, detail=f'Datei nicht abrufbar (HTTP {fstatus})')
    # Inline anzeigen; nosniff + kein Caching sensibler Belege.
    return Response(content=content, media_type=ctype or 'application/pdf',
                    headers={'Content-Disposition': 'inline',
                             'X-Content-Type-Options': 'nosniff',
                             'Cache-Control': 'no-store'})


@router.post('/classification/vendor', response_model=DecisionResult)
async def decide_vendor(body: VendorDecision,
                        v2_db: aiosqlite.Connection = Depends(get_v2_db)) -> DecisionResult:
    v2_db.row_factory = aiosqlite.Row
    # Land erst nach dem Erwerb der Schreibsperre lesen, damit der protokollierte Vorher-Stand
    # nicht von einem parallelen Speichern überholt wird.
    vorher = await gesperrter_stand(v2_db, 'vendor', body.vendor_id, ['land'])
    if vorher is None:
        raise HTTPException(status_code=404, detail='Lieferant nicht gefunden')

    # Jede Änderung geht ins audit_log (ADR-015): Lieferantenland, Steuersatz und Prüfvorbehalt
    # bestimmen Vorsteuer und § 13b-Kennzahlen. Die Belege kommen per RETURNING aus dem UPDATE
    # selbst - protokolliert wird genau, was geändert wurde, nichts dazwischen Eingefügtes.
    if body.action == 'classify':
        treatment = treatment_for_land(body.land)
        if treatment is None:
            raise HTTPException(
                status_code=400,
                detail=f"Land '{body.land}' ergibt kein §13b ({region_of(body.land)}) - "
                       "für Inland/unbekannt bitte 'review' nutzen.")
        neues_land = (body.land or '').strip().upper()
        await v2_db.execute('UPDATE vendor SET land=? WHERE id=?', (neues_land, body.vendor_id))
        if vorher['land'] != neues_land:
            await append_audit(v2_db, entity_type='vendor', entity_id=body.vendor_id,
                               action='update', before={'land': vorher['land']},
                               after={'land': neues_land}, reason=_AUDIT_GRUND)
        cur = await v2_db.execute(
            f'UPDATE belegtransaktion SET tax_rate_id=? '
            f'WHERE vendor_id=? AND {_PATTERN} AND tax_rate_id IS NULL RETURNING id',
            (treatment, body.vendor_id))
        ids = [r['id'] for r in await cur.fetchall()]
        for beleg_id in ids:
            await append_audit(v2_db, entity_type='belegtransaktion', entity_id=beleg_id,
                               action='update', before={'tax_rate_id': None},
                               after={'tax_rate_id': treatment}, reason=_AUDIT_GRUND)
        return DecisionResult(vendor_id=body.vendor_id, action='classify',
                              treatment=treatment, belege_updated=len(ids))

    # action == 'review': als manuell zu klären markieren (kein §13b geraten).
    cur = await v2_db.execute(
        f'UPDATE belegtransaktion SET needs_review=1 '
        f'WHERE vendor_id=? AND {_PATTERN} AND tax_rate_id IS NULL AND needs_review=0 RETURNING id',
        (body.vendor_id,))
    ids = [r['id'] for r in await cur.fetchall()]
    for beleg_id in ids:
        await append_audit(v2_db, entity_type='belegtransaktion', entity_id=beleg_id,
                           action='update', before={'needs_review': 0},
                           after={'needs_review': 1}, reason=_AUDIT_GRUND)
    return DecisionResult(vendor_id=body.vendor_id, action='review',
                          treatment=None, belege_updated=len(ids))


class AttachResult(BaseModel):
    external_id: str
    beleg_path: str
    bytes: int


@router.post('/classification/beleg/{external_id}/invoice', response_model=AttachResult)
async def attach_invoice(external_id: str, request: Request,
                         v2_db: aiosqlite.Connection = Depends(get_v2_db)) -> AttachResult:
    """Hängt die zugehörige PDF-Rechnung lokal an einen lexoffice-Beleg an und setzt
    beleg_path. Ersetzt damit die in der UI gezeigte LexOffice-Datei (z.B. eine
    Amazon-Bestelluebersicht). Speichert NICHTS in LexOffice. Roh-Body = PDF.

    Bewusste Grenze: korrigiert NICHT netto/ust - das ist der Inlands-Vorsteuer-Slice."""
    v2_db.row_factory = aiosqlite.Row
    row = await (await v2_db.execute(
        "SELECT id FROM belegtransaktion WHERE external_id=? AND source='lexoffice' LIMIT 1",
        (external_id,))).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail='Beleg nicht gefunden')

    # Groesse VOR dem Puffern begrenzen: Content-Length pruefen + Body gestreamt mit
    # laufendem Cap lesen (kein Buffern eines uebergrossen Uploads -> kein Speicherdruck).
    cl = request.headers.get('content-length')
    if cl and cl.isdigit() and int(cl) > MAX_PDF_BYTES:
        raise HTTPException(status_code=413, detail='Datei zu gross (max 20 MB)')
    chunks: list[bytes] = []
    total = 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > MAX_PDF_BYTES:
            raise HTTPException(status_code=413, detail='Datei zu gross (max 20 MB)')
        chunks.append(chunk)
    body = b''.join(chunks)
    if not body:
        raise HTTPException(status_code=400, detail='Leerer Upload')
    if body[:5] != b'%PDF-':
        raise HTTPException(status_code=415, detail='Nur PDF-Dateien werden akzeptiert')

    fname = f'{_SAFE_ID.sub("_", external_id)}.pdf'
    target = _belege_dir() / fname
    target.write_bytes(body)
    rel = f'belege/{fname}'
    await v2_db.execute(
        "UPDATE belegtransaktion SET beleg_path=? WHERE external_id=? AND source='lexoffice'",
        (rel, external_id))
    return AttachResult(external_id=external_id, beleg_path=rel, bytes=len(body))
