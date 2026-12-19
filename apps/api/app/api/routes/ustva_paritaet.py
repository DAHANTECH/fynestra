"""Monatsabgleich über den externen Steuerpaket-Generator, ohne Datenbankzugriff."""
from fastapi import APIRouter, HTTPException, Path

from app.services import ustva_paritaet

router = APIRouter(prefix='/ustva-paritaet', tags=['ustva-paritaet'])


@router.get('/status')
async def status() -> dict:
    return {'generator_eingerichtet': ustva_paritaet.generator_eingerichtet()}


@router.get('/{monat}')
async def abgleich(monat: str = Path(pattern=r'^\d{4}-(0[1-9]|1[0-2])$')) -> dict:
    try:
        return await ustva_paritaet.abgleichen(monat)
    except ustva_paritaet.ParitaetFehler as fehler:
        raise HTTPException(status_code=fehler.status_code, detail=fehler.detail) from None
