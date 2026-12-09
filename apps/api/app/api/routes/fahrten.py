"""Modulreine API für Fahrten und private Tankbuchungen."""
from typing import Literal

import aiosqlite
from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from app.core.database import get_v2_db
from app.repositories import fahrten_repo as repo
from app.services.fahrten_abgleich import km_pauschale_monat
from app.services.fahrten_csv import CsvFehler, parse_csv


class SichereRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def ohne_rohwerte(request):
            try:
                return await handler(request)
            except RequestValidationError:
                raise HTTPException(422, 'Eingabe ungültig. Felder und Formate prüfen.') from None
        return ohne_rohwerte


router = APIRouter(prefix='/fahrten', tags=['fahrten'], route_class=SichereRoute)
Art = Literal['fahrten', 'tankbuchungen']
MONAT = r'^\d{4}-(0[1-9]|1[0-2])$'


class BankImport(BaseModel):
    model_config = ConfigDict(extra='forbid')
    bank_transaction_ids: list[str] = Field(min_length=1, max_length=500)


class TankPatch(BaseModel):
    model_config = ConfigDict(extra='forbid')
    klassifikation: Literal['privat', 'betrieblich'] = 'privat'
    bestaetigte_fahrt_id: str | None = None
    erledigt: StrictBool = False
    notiz: str = Field(default='', max_length=2000)


async def _import(art, file, db, schreiben):
    if not (file.filename or '').lower().endswith('.csv'):
        raise HTTPException(422, 'Nur CSV-Dateien sind zulässig.')
    inhalt = await file.read(5 * 1024 * 1024 + 1)
    if len(inhalt) > 5 * 1024 * 1024:
        raise HTTPException(413, 'Datei überschreitet 5 MB.')
    try:
        return await repo.import_csv(db, art, parse_csv(inhalt, art), schreiben)
    except CsvFehler as e:
        raise HTTPException(422, str(e)) from None


@router.post('/import/{art}/vorschau')
async def vorschau(art: Art, file: UploadFile = File(...), db: aiosqlite.Connection = Depends(get_v2_db)):
    return await _import(art, file, db, False)


@router.post('/import/{art}')
async def importieren(art: Art, file: UploadFile = File(...), db: aiosqlite.Connection = Depends(get_v2_db)):
    return await _import(art, file, db, True)


@router.get('/bank-kandidaten')
async def bank_kandidaten(monat: str = Query(pattern=MONAT), db: aiosqlite.Connection = Depends(get_v2_db)):
    return await repo.bank_kandidaten(db, monat)


@router.post('/bank-import')
async def bank_import(body: BankImport, db: aiosqlite.Connection = Depends(get_v2_db)):
    try:
        return await repo.bank_import(db, body.bank_transaction_ids)
    except ValueError as e:
        raise HTTPException(422, str(e)) from None


@router.get('/fahrten')
async def fahrten(monat: str = Query(pattern=MONAT), db: aiosqlite.Connection = Depends(get_v2_db)):
    return await repo.fahrten_monat(db, monat)


@router.get('/tankbuchungen')
async def tankbuchungen(monat: str = Query(pattern=MONAT), db: aiosqlite.Connection = Depends(get_v2_db)):
    return await repo.monatszeilen(db, 'tankbuchungen', monat)


@router.get('/abgleich')
async def abgleich(monat: str = Query(pattern=MONAT), db: aiosqlite.Connection = Depends(get_v2_db)):
    return await repo.abgleich(db, monat)


@router.get('/pauschale')
async def pauschale(jahr: int = Query(ge=1, le=9999), db: aiosqlite.Connection = Depends(get_v2_db)):
    fahrten = await repo.zeilen(db, 'SELECT * FROM fahrt WHERE substr(datum, 1, 4) = ?', (f'{jahr:04d}',))
    return [km_pauschale_monat(fahrten, f'{jahr:04d}-{m:02d}') for m in range(1, 13)]


@router.patch('/tankbuchungen/{tid}')
async def patch(tid: str, body: TankPatch, db: aiosqlite.Connection = Depends(get_v2_db)):
    try:
        return await repo.patch_tankbuchung(db, tid, body.model_dump(exclude_unset=True))
    except KeyError:
        raise HTTPException(404, 'Tankbuchung nicht gefunden.') from None
    except ValueError as e:
        raise HTTPException(422, str(e)) from None


@router.delete('/{art}/{rid}', status_code=204)
async def loeschen(art: Art, rid: str, db: aiosqlite.Connection = Depends(get_v2_db)):
    try:
        await repo.loeschen(db, art, rid)
    except KeyError:
        raise HTTPException(404, 'Eintrag nicht gefunden.') from None
