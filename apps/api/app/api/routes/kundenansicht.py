"""Kundenansicht: Land, B2B, PLZ-Umkreis, Produktfilter, Empfängerliste als CSV für Brevo.

Nur lesen und lokal exportieren: kein Upload zu Brevo, kein Versand, kein Geocoding-Dienst.
Der einzige Schreibweg ist der Import von Einwilligungs- und Widerspruchsnachweisen.
"""
import csv
import io
from typing import Dict, List, Optional

import aiosqlite
from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel

from app.api.routes.customers import _parse_customer_csv
from app.api.routes.datensicherung import _lokale_herkunft
from app.core.database import get_v2_db
from app.repositories.kundenansicht_repo import (
    EXPORTBEREIT, RADIUS_MAX_KM, Kundenansicht, importiere_nachweise, lade_kundenansicht)

router = APIRouter(tags=['kundenansicht'])


class UwgKriteriumRow(BaseModel):
    belegt: Optional[bool] = None
    text: str


class KundenansichtKundeRow(BaseModel):
    id: str
    name: str
    email: Optional[str] = None
    plz: Optional[str] = None
    ort: Optional[str] = None
    land: Optional[str] = None
    ust_idnr: Optional[str] = None
    b2b: bool
    produkte: List[str] = []
    lat: Optional[float] = None
    lon: Optional[float] = None
    karten_plz: Optional[str] = None
    entfernung_km: Optional[float] = None
    grundlage: str
    grundlage_text: str
    nachweis_quelle: Optional[str] = None
    nachweis_datum: Optional[str] = None
    uwg_7_3: Dict[str, UwgKriteriumRow] = {}


class LandAnzahl(BaseModel):
    land: str
    anzahl: int


class Koordinate(BaseModel):
    lat: float
    lon: float


class KundenansichtResponse(BaseModel):
    gesamt: int
    je_land: List[LandAnzahl]
    b2b_mit_ustidnr: int
    mit_koordinate: int
    ohne_koordinate: int
    grundlagen: Dict[str, int]
    exportbereit: int
    produkte: List[str]
    laender: List[str]
    einwilligungsnachweise: int
    widersprüche: int
    kunden: List[KundenansichtKundeRow]
    zentrum: Optional[Koordinate] = None


class NachweisImportResponse(BaseModel):
    neu: int
    aktualisiert: int
    gleich_geblieben: int
    abgelehnt: int = 0
    # Höchstens 50 Meldungen; `abgelehnt` zählt alle abgelehnten Zeilen.
    fehler: List[str] = []


def _antwort(ansicht: Kundenansicht) -> KundenansichtResponse:
    return KundenansichtResponse(
        gesamt=ansicht.gesamt,
        je_land=[LandAnzahl(land=land, anzahl=n) for land, n in ansicht.je_land],
        b2b_mit_ustidnr=ansicht.b2b_mit_ustidnr,
        mit_koordinate=ansicht.mit_koordinate,
        ohne_koordinate=ansicht.ohne_koordinate,
        grundlagen=dict(ansicht.grundlagen),
        exportbereit=ansicht.exportbereit,
        produkte=ansicht.produkte,
        laender=ansicht.laender,
        einwilligungsnachweise=ansicht.einwilligungsnachweise,
        widersprüche=ansicht.widersprüche,
        zentrum=Koordinate(lat=ansicht.zentrum[0], lon=ansicht.zentrum[1]) if ansicht.zentrum else None,
        kunden=[
            KundenansichtKundeRow(
                id=k.id, name=k.name, email=k.email, plz=k.plz, ort=k.ort, land=k.land,
                ust_idnr=k.ust_idnr, b2b=k.b2b, produkte=k.produkte, lat=k.lat, lon=k.lon, karten_plz=k.karten_plz,
                entfernung_km=k.entfernung_km, grundlage=k.grundlage,
                grundlage_text=k.grundlage_text, nachweis_quelle=k.nachweis_quelle,
                nachweis_datum=k.nachweis_datum,
                uwg_7_3={name: UwgKriteriumRow(belegt=v.belegt, text=v.text)
                         for name, v in k.uwg_7_3.items()},
            )
            for k in ansicht.kunden
        ],
    )


async def _ansicht(db, land, produkt, zentrum_land, zentrum_plz, radius_km) -> Kundenansicht:
    try:
        return await lade_kundenansicht(
            db, land=land, produkt=produkt, zentrum_land=zentrum_land,
            zentrum_plz=zentrum_plz, radius_km=radius_km)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get('/kundenansicht', response_model=KundenansichtResponse)
async def get_kundenansicht(
    land: Optional[str] = Query(default=None, max_length=20),
    produkt: Optional[str] = Query(default=None, max_length=300),
    zentrum_land: Optional[str] = Query(default=None, pattern='^(DE|AT|CH)$'),
    zentrum_plz: Optional[str] = Query(default=None, max_length=10),
    radius_km: Optional[float] = Query(default=None, gt=0, le=RADIUS_MAX_KM),
    db: aiosqlite.Connection = Depends(get_v2_db),
) -> KundenansichtResponse:
    return _antwort(await _ansicht(db, land, produkt, zentrum_land, zentrum_plz, radius_km))


def _formelschutz(wert: Optional[str]) -> str:
    text = '' if wert is None else str(wert)
    return "'" + text if text.lstrip(' \t\r\n\ufeff').startswith(('=', '+', '-', '@')) else text


BREVO_SPALTEN = ['EMAIL', 'NAME', 'LAND', 'GRUNDLAGE', 'NACHWEIS_QUELLE', 'NACHWEIS_DATUM']


def brevo_csv(ansicht: Kundenansicht) -> tuple[str, int]:
    """Nur exportbereite Kontakte (Einwilligung oder belegte Bestandskundenausnahme), eine Zeile
    je E-Mail-Adresse: der Nachweis hängt an der Adresse, und Brevo führt Kontakte je Adresse."""
    puffer = io.StringIO()
    schreiber = csv.writer(puffer, delimiter=';', lineterminator='\n')
    schreiber.writerow(BREVO_SPALTEN)
    anzahl = 0
    gesehen: set[str] = set()
    for k in ansicht.kunden:
        if k.grundlage not in EXPORTBEREIT or not k.email or k.email in gesehen:
            continue
        gesehen.add(k.email)
        schreiber.writerow([_formelschutz(v) for v in (
            k.email, k.kontaktperson or k.name, k.land, k.grundlage,
            k.nachweis_quelle, k.nachweis_datum)])
        anzahl += 1
    return puffer.getvalue(), anzahl


@router.get('/kundenansicht/brevo-export.csv')
async def get_brevo_export(
    land: Optional[str] = Query(default=None, max_length=20),
    produkt: Optional[str] = Query(default=None, max_length=300),
    zentrum_land: Optional[str] = Query(default=None, pattern='^(DE|AT|CH)$'),
    zentrum_plz: Optional[str] = Query(default=None, max_length=10),
    radius_km: Optional[float] = Query(default=None, gt=0, le=RADIUS_MAX_KM),
    db: aiosqlite.Connection = Depends(get_v2_db),
) -> Response:
    ansicht = await _ansicht(db, land, produkt, zentrum_land, zentrum_plz, radius_km)
    text, anzahl = brevo_csv(ansicht)
    return Response(
        content='\ufeff' + text,
        media_type='text/csv; charset=utf-8',
        headers={
            'Content-Disposition': 'attachment; filename="brevo-empfaenger.csv"',
            'X-Anzahl-Exportiert': str(anzahl),
            'X-Anzahl-Grundlage-Fehlt': str(ansicht.grundlagen.get('grundlage_fehlt', 0)),
            'Cache-Control': 'no-store',
        },
    )


async def _nur_eigene_oberfläche(request: Request) -> None:
    """Ein Multipart-POST braucht keinen CORS-Vorabruf: ohne diese Prüfung könnte eine fremde
    Webseite Einwilligungen eintragen oder Widersprüche überschreiben (Codex P1). Gleiche Regel
    wie die Sicherungs-API; ohne Origin-Kopf (kein Browser) bleibt der Aufruf erlaubt."""
    origin = request.headers.get('origin')
    if origin is not None and not _lokale_herkunft(origin, request.app.state.local_origins):
        raise HTTPException(status_code=403, detail='Diese Herkunft ist nicht erlaubt.')


@router.post('/kundenansicht/nachweise/import-csv', response_model=NachweisImportResponse,
             dependencies=[Depends(_nur_eigene_oberfläche)])
async def post_nachweise_import(
    file: UploadFile = File(...),
    db: aiosqlite.Connection = Depends(get_v2_db),
) -> NachweisImportResponse:
    name = file.filename or ''
    if not name.lower().endswith(('.csv', '.txt')):
        raise HTTPException(status_code=422, detail='Bitte eine CSV-Datei hochladen.')
    try:
        zeilen = _parse_customer_csv(await file.read())
    except UnicodeDecodeError as exc:
        raise HTTPException(status_code=422, detail='CSV muss UTF-8 kodiert sein.') from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    ergebnis = await importiere_nachweise(db, zeilen, name[:200])
    return NachweisImportResponse(
        neu=ergebnis.neu, aktualisiert=ergebnis.aktualisiert,
        gleich_geblieben=ergebnis.gleich_geblieben, abgelehnt=len(ergebnis.fehler),
        fehler=ergebnis.fehler[:50])
