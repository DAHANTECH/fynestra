"""Nutzerentscheidungen im Steuerpaket: Klärungspunkte und Belegfakten je Monat (Migration 102).

Die Maske auf der Steuerpaket-Seite liest und schreibt hier. Jede Änderung legt einen
audit_log-Eintrag in derselben Transaktion ab; die Paketsperre (`prüfe_offene_punkte`) liest
OFFEN mit Versandhindernis aus derselben Tabelle, es gibt keinen zweiten Speicherort.
"""
from __future__ import annotations

from datetime import date
from typing import Literal, Optional

import aiosqlite
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field

from app.core.database import get_v2_db
from app.repositories.tax_package_klaerung_repo import (
    KlärungFehler,
    KlärungKonflikt,
    KlärungNichtGefunden,
    create_klärung,
    delete_klärung,
    list_belegfakten,
    list_klärungen,
    status_text,
    update_belegfakt,
    update_klärung,
)

router = APIRouter(tags=['tax-package-klaerung'])

KlärungStatus = Literal['OFFEN', 'ERLEDIGT', 'HINWEIS']


class Klärung(BaseModel):
    id: str
    period_year: int
    period_index: int
    position: int
    punkt: str
    status: KlärungStatus
    versandhindernis: bool
    # Die Regel der Paketsperre, einmal hier ausgewertet, damit die Maske sie nicht nachbaut.
    sperrt_versand: bool
    sachverhalt: str
    nächster_schritt: str
    entschieden_am: Optional[str] = None
    status_zusatz: str
    # Die Statuszelle, wie sie im Blatt Klärungsbedarf steht.
    status_text: str
    quelle: str
    created_at: str
    updated_at: Optional[str] = None


class Belegfakt(BaseModel):
    id: str
    period_year: int
    period_index: int
    position: int
    rechnungsdatum: Optional[str] = None
    aussteller: Optional[str] = None
    rechnungsnummer: Optional[str] = None
    brutto: Optional[str] = None
    währung: Optional[str] = None
    steuer_im_dokument: Optional[str] = None
    steuerwährung: Optional[str] = None
    einordnung: str
    beleg_id: str
    dokumentnachweis: Optional[str] = None
    steuerfreigabe: str
    prüfhinweis: str
    quelle: str
    updated_at: Optional[str] = None


class KlärungListe(BaseModel):
    period_year: int
    klärungen: list[Klärung]
    belegfakten: list[Belegfakt]


class KlärungNeu(BaseModel):
    model_config = ConfigDict(extra='forbid')

    period_year: int = Field(ge=2000, le=2100)
    period_index: int = Field(ge=1, le=12)
    punkt: str
    status: KlärungStatus = 'OFFEN'
    # Standard ja: ein neuer offener Punkt hält den Versand an, bis jemand das Gegenteil sagt.
    versandhindernis: bool = True
    sachverhalt: str = ''
    nächster_schritt: str = ''
    entschieden_am: Optional[date] = None
    status_zusatz: str = ''


class KlärungÄnderung(BaseModel):
    """Nur gesetzte Felder werden übernommen (exclude_unset)."""
    model_config = ConfigDict(extra='forbid')

    punkt: Optional[str] = None
    status: Optional[KlärungStatus] = None
    versandhindernis: Optional[bool] = None
    sachverhalt: Optional[str] = None
    nächster_schritt: Optional[str] = None
    entschieden_am: Optional[date] = None
    status_zusatz: Optional[str] = None


class BelegfaktÄnderung(BaseModel):
    model_config = ConfigDict(extra='forbid')

    einordnung: Optional[str] = None
    steuerfreigabe: Optional[str] = None
    prüfhinweis: Optional[str] = None


def _klärung(k: dict) -> Klärung:
    return Klärung(
        **{f: k[f] for f in ('id', 'period_year', 'period_index', 'position', 'punkt', 'status',
                             'sachverhalt', 'nächster_schritt', 'entschieden_am',
                             'status_zusatz', 'quelle', 'created_at', 'updated_at')},
        versandhindernis=bool(k['versandhindernis']),
        sperrt_versand=k['status'] == 'OFFEN' and bool(k['versandhindernis']),
        status_text=status_text(k['status'], k['versandhindernis'], k['entschieden_am'],
                                k['status_zusatz']),
    )


def _belegfakt(b: dict) -> Belegfakt:
    return Belegfakt(**{f: b[f] for f in Belegfakt.model_fields})


def _http_fehler(exc: Exception) -> HTTPException:
    if isinstance(exc, KlärungNichtGefunden):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, KlärungKonflikt):
        return HTTPException(status_code=409, detail=str(exc))
    return HTTPException(status_code=422, detail=str(exc))


@router.get('/tax-package/klaerungen', response_model=KlärungListe)
async def list_klärungen_route(
    period_year: int = Query(ge=2000, le=2100),
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> KlärungListe:
    return KlärungListe(
        period_year=period_year,
        klärungen=[_klärung(k) for k in await list_klärungen(v2_db, period_year)],
        belegfakten=[_belegfakt(b) for b in await list_belegfakten(v2_db, period_year)],
    )


@router.post('/tax-package/klaerungen', response_model=Klärung, status_code=201)
async def create_klärung_route(
    body: KlärungNeu,
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> Klärung:
    try:
        return _klärung(await create_klärung(v2_db, **body.model_dump()))
    except (KlärungFehler, KlärungKonflikt) as exc:
        raise _http_fehler(exc) from exc


@router.patch('/tax-package/klaerungen/{eintrag_id}', response_model=Klärung)
async def update_klärung_route(
    eintrag_id: str,
    body: KlärungÄnderung,
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> Klärung:
    try:
        return _klärung(await update_klärung(v2_db, eintrag_id,
                                               body.model_dump(exclude_unset=True)))
    except (KlärungFehler, KlärungKonflikt, KlärungNichtGefunden) as exc:
        raise _http_fehler(exc) from exc


@router.delete('/tax-package/klaerungen/{eintrag_id}', status_code=204)
async def delete_klärung_route(
    eintrag_id: str,
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> Response:
    try:
        await delete_klärung(v2_db, eintrag_id)
    except KlärungNichtGefunden as exc:
        raise _http_fehler(exc) from exc
    return Response(status_code=204)


@router.patch('/tax-package/belegfakten/{belegfakt_id}', response_model=Belegfakt)
async def update_belegfakt_route(
    belegfakt_id: str,
    body: BelegfaktÄnderung,
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> Belegfakt:
    try:
        return _belegfakt(await update_belegfakt(v2_db, belegfakt_id,
                                                 body.model_dump(exclude_unset=True)))
    except (KlärungFehler, KlärungNichtGefunden) as exc:
        raise _http_fehler(exc) from exc
