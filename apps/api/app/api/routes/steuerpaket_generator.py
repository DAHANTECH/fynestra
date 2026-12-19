"""Probeläufe und ausdrücklich freigegebene Echtläufe des Steuerpaket-Generators."""
from fastapi import APIRouter, HTTPException, Path
from pydantic import BaseModel

from app.services import steuerpaket_generator

router = APIRouter(prefix='/steuerpaket-generator', tags=['steuerpaket-generator'])


class Bestaetigung(BaseModel):
    bestaetigung: str


@router.get('/status')
async def status() -> dict:
    return await steuerpaket_generator.status()


@router.post('/{zeitraum}/probelauf')
async def probelauf(zeitraum: str = Path(pattern=steuerpaket_generator.ZEITRAUM_MUSTER)) -> dict:
    try:
        return await steuerpaket_generator.probelauf(zeitraum)
    except steuerpaket_generator.GeneratorFehler as fehler:
        raise HTTPException(status_code=fehler.status_code, detail=fehler.detail) from None


@router.post('/{zeitraum}/echtlauf')
async def echtlauf(body: Bestaetigung,
                   zeitraum: str = Path(pattern=steuerpaket_generator.ZEITRAUM_MUSTER)) -> dict:
    try:
        return await steuerpaket_generator.echtlauf(zeitraum, body.bestaetigung)
    except steuerpaket_generator.GeneratorFehler as fehler:
        raise HTTPException(status_code=fehler.status_code, detail=fehler.detail) from None
