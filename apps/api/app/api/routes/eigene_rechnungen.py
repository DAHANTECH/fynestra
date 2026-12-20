"""Eigene Rechnungen: Entwurf, Finalisieren, Storno, PDF/E-Rechnung, Versand nur als Entwurf."""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import List, Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import aiosqlite
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field, field_validator

from app.core.database import get_v2_db
from app.repositories.company_profile_repo import fetch_company_profile
from app.repositories import eigene_rechnung_repo as repo
from app.services import eigene_rechnung_dokument as dokument
from app.services.eigene_rechnung_export import export_aktiv, schreibe_export_sicher

router = APIRouter(tags=['eigene-rechnungen'])

_ERLAUBTE_SAETZE = (0.0, 0.07, 0.19)


def _berlin_jetzt(jetzt_utc: datetime) -> datetime:
    """Geschäftszeit Europe/Berlin; ohne Zeitzonendaten (schlankes Docker-Image) nach EU-Regel:
    Sommerzeit vom letzten Sonntag im März bis zum letzten Sonntag im Oktober, je 01:00 UTC."""
    try:
        return jetzt_utc.astimezone(ZoneInfo('Europe/Berlin'))
    except ZoneInfoNotFoundError:
        def letzter_sonntag(monat: int) -> datetime:
            tag = datetime(jetzt_utc.year, monat, 31, 1, tzinfo=timezone.utc)
            return tag - timedelta(days=(tag.weekday() + 1) % 7)
        sommer = letzter_sonntag(3) <= jetzt_utc < letzter_sonntag(10)
        return jetzt_utc.astimezone(timezone(timedelta(hours=2 if sommer else 1)))


def _heute() -> date:
    """Rechnungsdatum und Nummernjahr nach deutscher Geschäftszeit, nicht nach der Serverzeitzone."""
    return _berlin_jetzt(datetime.now(timezone.utc)).date()


def _fehler(exc: Exception) -> HTTPException:
    if isinstance(exc, (repo.RechnungFehler, dokument.DokumentFehler)):
        return HTTPException(status_code=exc.status_code, detail=exc.detail)
    return HTTPException(status_code=503, detail=str(exc))


def _nachkommastellen(wert: float, stellen: int, name: str) -> float:
    if Decimal(str(wert)).as_tuple().exponent < -stellen:
        raise ValueError(f'{name}: höchstens {stellen} Nachkommastellen.')
    return wert


class PositionIn(BaseModel):
    description: str = Field(..., min_length=1, max_length=500)
    quantity: float = Field(..., gt=0, le=1_000_000)
    einheit: str = Field(default='Stk.', min_length=1, max_length=20)
    unit_price_netto: float = Field(..., ge=0, le=1_000_000_000)
    ust_rate: float

    @field_validator('quantity')
    @classmethod
    def _menge(cls, v: float) -> float:
        return _nachkommastellen(v, 3, 'Menge')

    @field_validator('unit_price_netto')
    @classmethod
    def _preis(cls, v: float) -> float:
        return _nachkommastellen(v, 4, 'Einzelpreis')

    @field_validator('ust_rate')
    @classmethod
    def _satz(cls, v: float) -> float:
        if v not in _ERLAUBTE_SAETZE:
            raise ValueError('Steuersatz 0, 0.07 oder 0.19.')
        return v


class EntwurfIn(BaseModel):
    customer_id: str = Field(..., min_length=1, max_length=100)
    steuerfall: str = Field(default='inland')
    leistungsdatum: Optional[str] = None
    titel: Optional[str] = Field(default=None, max_length=200)
    notiz: Optional[str] = Field(default=None, max_length=2000)
    zahlungsziel_tage: int = Field(default=14, ge=0, le=365)
    positionen: List[PositionIn] = Field(default_factory=list, max_length=50)

    @field_validator('steuerfall')
    @classmethod
    def _fall(cls, v: str) -> str:
        if v not in repo.STEUERFAELLE:
            raise ValueError('Unbekannter Steuerfall.')
        return v

    @field_validator('leistungsdatum')
    @classmethod
    def _datum(cls, v: Optional[str]) -> Optional[str]:
        if v in (None, ''):
            return None
        if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', v):
            raise ValueError('Leistungsdatum im Format JJJJ-MM-TT.')
        date.fromisoformat(v)
        return v


class VersandIn(BaseModel):
    an: str = Field(..., min_length=3, max_length=320)
    betreff: str = Field(..., min_length=1, max_length=300)
    text: str = Field(..., min_length=1, max_length=12000)

    @field_validator('an', 'betreff')
    @classmethod
    def _eine_zeile(cls, v: str) -> str:
        if any(ch in v for ch in '\r\n'):
            raise ValueError('Ungültiger Zeilenumbruch.')
        return v.strip()


def _positionen(body: EntwurfIn) -> list[repo.EntwurfPosition]:
    return [repo.EntwurfPosition(description=p.description, quantity=p.quantity,
                                 unit_price_netto=p.unit_price_netto, ust_rate=p.ust_rate,
                                 einheit=p.einheit) for p in body.positionen]


async def _entwurf_antwort(db: aiosqlite.Connection, entwurf: dict) -> dict:
    entwurf['befunde'] = await repo.entwurf_prüfen(db, entwurf['id'],
                                                    reverse_charge_gesperrt=export_aktiv())
    return entwurf


# ---------------------------------------------------------------------------
# Steuerfälle und Entwürfe
# ---------------------------------------------------------------------------

@router.get('/eigene-rechnungen/steuerfaelle')
async def steuerfaelle() -> list[dict]:
    gesperrt = export_aktiv()
    return [{'id': fall, 'label': repo.STEUERFALL_LABEL[fall], 'hinweis': repo.PFLICHTHINWEIS[fall],
             'gesperrt': fall == 'reverse_charge' and gesperrt} for fall in repo.STEUERFAELLE]


@router.get('/eigene-rechnungen/entwuerfe')
async def entwuerfe(db: aiosqlite.Connection = Depends(get_v2_db)) -> list[dict]:
    return await repo.fetch_entwuerfe(db)


@router.post('/eigene-rechnungen/entwuerfe', status_code=201)
async def entwurf_anlegen(body: EntwurfIn, db: aiosqlite.Connection = Depends(get_v2_db)) -> dict:
    try:
        entwurf = await repo.speichere_entwurf(
            db, entwurf_id=None, customer_id=body.customer_id, steuerfall=body.steuerfall,
            leistungsdatum=body.leistungsdatum, titel=body.titel, notiz=body.notiz,
            zahlungsziel_tage=body.zahlungsziel_tage, positionen=_positionen(body))
    except repo.RechnungFehler as exc:
        raise _fehler(exc) from exc
    return await _entwurf_antwort(db, entwurf)


@router.get('/eigene-rechnungen/entwuerfe/{entwurf_id}')
async def entwurf_lesen(entwurf_id: str, db: aiosqlite.Connection = Depends(get_v2_db)) -> dict:
    entwurf = await repo.fetch_entwurf(db, entwurf_id)
    if entwurf is None:
        raise HTTPException(status_code=404, detail='Entwurf nicht gefunden.')
    return await _entwurf_antwort(db, entwurf)


@router.put('/eigene-rechnungen/entwuerfe/{entwurf_id}')
async def entwurf_speichern(entwurf_id: str, body: EntwurfIn,
                            db: aiosqlite.Connection = Depends(get_v2_db)) -> dict:
    try:
        entwurf = await repo.speichere_entwurf(
            db, entwurf_id=entwurf_id, customer_id=body.customer_id, steuerfall=body.steuerfall,
            leistungsdatum=body.leistungsdatum, titel=body.titel, notiz=body.notiz,
            zahlungsziel_tage=body.zahlungsziel_tage, positionen=_positionen(body))
    except repo.RechnungFehler as exc:
        raise _fehler(exc) from exc
    if entwurf is None:
        raise HTTPException(status_code=404, detail='Entwurf nicht gefunden.')
    return await _entwurf_antwort(db, entwurf)


@router.delete('/eigene-rechnungen/entwuerfe/{entwurf_id}', status_code=204)
async def entwurf_löschen(entwurf_id: str, db: aiosqlite.Connection = Depends(get_v2_db)) -> Response:
    if not await repo.lösche_entwurf(db, entwurf_id):
        raise HTTPException(status_code=404, detail='Entwurf nicht gefunden.')
    return Response(status_code=204)


@router.post('/eigene-rechnungen/entwuerfe/{entwurf_id}/finalisieren', status_code=201)
async def finalisieren(entwurf_id: str, db: aiosqlite.Connection = Depends(get_v2_db)) -> dict:
    try:
        bt_id = await repo.finalisiere(db, entwurf_id, heute=_heute(),
                                       reverse_charge_gesperrt=export_aktiv())
    except repo.RechnungFehler as exc:
        raise _fehler(exc) from exc
    hinweis = await schreibe_export_sicher(db)
    rechnung = await repo.fetch_eigene_rechnung(db, bt_id)
    return {'rechnung': rechnung, 'hinweis': hinweis}


# ---------------------------------------------------------------------------
# Finalisierte Rechnungen
# ---------------------------------------------------------------------------

async def _rechnung(db: aiosqlite.Connection, bt_id: str) -> dict:
    rechnung = await repo.fetch_eigene_rechnung(db, bt_id)
    if rechnung is None:
        raise HTTPException(status_code=404, detail='Eigene Rechnung nicht gefunden.')
    return rechnung


@router.get('/eigene-rechnungen')
async def liste(jahr: Optional[int] = Query(default=None, ge=2000, le=2100),
                db: aiosqlite.Connection = Depends(get_v2_db)) -> list[dict]:
    return await repo.fetch_eigene_rechnungen(db, jahr)


@router.get('/eigene-rechnungen/{bt_id}')
async def lesen(bt_id: str, db: aiosqlite.Connection = Depends(get_v2_db)) -> dict:
    return await _rechnung(db, bt_id)


@router.post('/eigene-rechnungen/{bt_id}/storno', status_code=201)
async def stornieren(bt_id: str, db: aiosqlite.Connection = Depends(get_v2_db)) -> dict:
    try:
        neu_id = await repo.storniere(db, bt_id, heute=_heute())
    except repo.RechnungFehler as exc:
        raise _fehler(exc) from exc
    hinweis = await schreibe_export_sicher(db)
    return {'rechnung': await repo.fetch_eigene_rechnung(db, neu_id), 'hinweis': hinweis}


@router.get('/eigene-rechnungen/{bt_id}/pdf')
async def pdf(bt_id: str, db: aiosqlite.Connection = Depends(get_v2_db)) -> Response:
    rechnung = await _rechnung(db, bt_id)
    try:
        daten, hash_pdf = await dokument.archiv_pdf(db, bt_id, rechnung['dokument'])
    except dokument.DokumentFehler as exc:
        raise _fehler(exc) from exc
    return Response(content=daten, media_type='application/pdf', headers={
        'Content-Disposition': f'inline; filename="{dokument.dateiname(rechnung["dokument"])}"',
        'X-PDF-SHA256': hash_pdf})


@router.get('/eigene-rechnungen/{bt_id}/zugferd.xml')
async def zugferd(bt_id: str, db: aiosqlite.Connection = Depends(get_v2_db)) -> Response:
    rechnung = await _rechnung(db, bt_id)
    try:
        xml = dokument.baue_xml(rechnung['dokument'])
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=f'E-Rechnung ungültig: {exc}') from exc
    gespeichert = await (await db.execute(
        'SELECT xml_sha256 FROM eigene_rechnung_dokument WHERE belegtransaktion_id = ?', (bt_id,))).fetchone()
    if gespeichert is not None and gespeichert['xml_sha256'] != dokument.sha256(xml):
        raise HTTPException(status_code=500, detail='E-Rechnung weicht von der archivierten PDF ab.')
    return Response(content=xml, media_type='application/xml', headers={
        'Content-Disposition': f'attachment; filename="{rechnung["nummer"]}.xml"'})


@router.get('/eigene-rechnungen/{bt_id}/versand-vorgaben')
async def versand_vorgaben(bt_id: str, db: aiosqlite.Connection = Depends(get_v2_db)) -> dict:
    rechnung = await _rechnung(db, bt_id)
    dok = rechnung['dokument']
    profil = await fetch_company_profile(db)
    return {'an': dok['kunde'].get('email'), 'betreff': dokument.standard_betreff(dok, profil),
            'text': dokument.standard_text(dok, profil), 'dateiname': dokument.dateiname(dok)}


@router.get('/eigene-rechnungen/{bt_id}/versand')
async def versand_protokoll(bt_id: str, db: aiosqlite.Connection = Depends(get_v2_db)) -> list[dict]:
    await _rechnung(db, bt_id)
    rows = await (await db.execute(
        'SELECT id, erstellt_am, empfaenger, betreff, pdf_sha256, eml_sha256 FROM eigene_rechnung_versand'
        ' WHERE belegtransaktion_id = ? ORDER BY id DESC', (bt_id,))).fetchall()
    return [dict(r) for r in rows]


@router.post('/eigene-rechnungen/{bt_id}/versand-entwurf.eml')
async def versand_entwurf(bt_id: str, body: VersandIn,
                          db: aiosqlite.Connection = Depends(get_v2_db)) -> Response:
    """Erzeugt nur eine .eml-Datei zum Öffnen im Mailprogramm. Es wird nichts gesendet."""
    rechnung = await _rechnung(db, bt_id)
    dok = rechnung['dokument']
    try:
        daten, hash_pdf = await dokument.archiv_pdf(db, bt_id, dok)
    except dokument.DokumentFehler as exc:
        raise _fehler(exc) from exc
    eml = dokument.baue_eml(dok, an=body.an, betreff=body.betreff, text=body.text, pdf=daten)
    await dokument.protokolliere_versand(db, bt_id, an=body.an, betreff=body.betreff, pdf_hash=hash_pdf, eml=eml)
    return Response(content=eml, media_type='message/rfc822', headers={
        'Content-Disposition': f'attachment; filename="{rechnung["nummer"]}.eml"',
        'X-PDF-SHA256': hash_pdf})
