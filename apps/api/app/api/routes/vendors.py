from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, field_validator
from typing import List, Literal, Optional
from sqlite3 import IntegrityError
import aiosqlite
from datetime import date

from app.core.database import get_v2_db
from app.repositories.vendor_repo import (
    fetch_vendors,
    fetch_vendors_over_plan,
    fetch_vendor_by_id,
    create_vendor,
    update_vendor,
    delete_vendor,
    count_vendor_expenses,
    vendor_exists,
    category_exists,
)

router = APIRouter(tags=['vendors'])

_VALID_STATUS = {'active', 'cancelled', 'paused'}

CostType = Literal['BETRIEBSAUSG', 'PRIVATAUSG', 'GEMISCHT']
VendorStatusT = Literal['active', 'cancelled', 'paused']
VendorRhythmT = Literal['monthly', 'yearly', 'biannual', 'onetime']


class VendorRow(BaseModel):
    id: str
    name: str
    category_name: Optional[str]
    category_id: Optional[str]
    cost_type: Optional[CostType]
    status: Literal['active', 'cancelled', 'paused']
    rhythm: Literal['monthly', 'yearly', 'biannual', 'onetime']
    price_netto: float
    monthly_cost: float
    yearly_cost: float
    biz_share: float
    has_override: bool
    # Buchhaltungsfelder (Migration 007)
    email: Optional[str] = None
    ust_idnr: Optional[str] = None
    iban: Optional[str] = None
    strasse: Optional[str] = None
    plz: Optional[str] = None
    ort: Optional[str] = None
    land: Optional[str] = None
    notes: Optional[str] = None
    url: Optional[str] = None
    # Ist-Jahressumme (biz_share-gewichtet, nur BETRIEBSAUSG)
    ist_jahr: float = 0.0
    # Brutto-Varianten (ungewichtet) fuer die betrieblich<->brutto-Umschaltung im UI
    monthly_cost_brutto: float = 0.0
    yearly_cost_brutto: float = 0.0
    ist_jahr_brutto: float = 0.0
    # Ausgaben-Typ (Migration 009)
    ausgaben_typ: str = 'abo'
    # Letzter Kauf: Datum der letzten Buchung (all-time), NULL wenn noch keine.
    last_expense_date: Optional[str] = None


def _to_row(r) -> VendorRow:
    return VendorRow(
        id=r.id, name=r.name,
        category_name=r.category_name, category_id=r.category_id,
        cost_type=r.cost_type,   # type: ignore[arg-type]
        status=r.status,         # type: ignore[arg-type]
        rhythm=r.rhythm,         # type: ignore[arg-type]
        price_netto=r.price_netto, monthly_cost=r.monthly_cost,
        yearly_cost=r.yearly_cost, biz_share=r.biz_share,
        has_override=r.has_override,
        email=r.email, ust_idnr=r.ust_idnr, iban=r.iban,
        strasse=r.strasse, plz=r.plz, ort=r.ort, land=r.land,
        notes=r.notes, url=r.url,
        ist_jahr=r.ist_jahr,
        monthly_cost_brutto=r.monthly_cost_brutto,
        yearly_cost_brutto=r.yearly_cost_brutto,
        ist_jahr_brutto=r.ist_jahr_brutto,
        ausgaben_typ=r.ausgaben_typ,
        last_expense_date=r.last_expense_date,
    )


@router.get('/vendors', response_model=List[VendorRow])
async def list_vendors(
    status:      Optional[str] = Query(default=None),
    search:      Optional[str] = Query(default=None),
    category_id: Optional[str] = Query(default=None),
    over_plan:   int           = Query(default=0, ge=0, le=1),
    year:        int           = Query(default=date.today().year, ge=2000, le=2100),
    date_from:   Optional[str] = Query(default=None, description='ISO YYYY-MM-DD, Zeitraum-Start'),
    date_to:     Optional[str] = Query(default=None, description='ISO YYYY-MM-DD, Zeitraum-Ende'),
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> List[VendorRow]:
    if status and status not in _VALID_STATUS:
        raise HTTPException(
            status_code=422,
            detail='Ungültiger Status: {}. Erlaubt: {}'.format(status, sorted(_VALID_STATUS)),
        )

    try:
        if over_plan == 1:
            # over_plan=1: Nur aktive Biz-Vendors die Jahresbudget bereits überschritten haben
            results = await fetch_vendors_over_plan(v2_db, year=year)
        else:
            # over_plan=0: Alle Vendors aus v2-DB (vendor + category identisch zu Legacy)
            results = await fetch_vendors(v2_db, status=status, search=search, category_id=category_id, year=year, date_from=date_from, date_to=date_to)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    return [_to_row(r) for r in results]


# --------------------------------------------------------------------------
# Schreib-Operationen (Slice 2 - CRUD)
# --------------------------------------------------------------------------

# Optionale Freitext-/Kontaktfelder: leer ('' oder nur Whitespace) wird zu None
# normalisiert, damit keine leeren Strings in der DB landen.
_OPTIONAL_TEXT_FIELDS = (
    'email', 'ust_idnr', 'iban', 'strasse', 'plz', 'ort', 'land', 'notes', 'url',
)


class VendorWrite(BaseModel):
    """Gemeinsames Schreib-Schema fuer POST (anlegen) und PUT (Vollupdate).
    Das Formular sendet immer alle Felder; PUT ist daher ein echter Vollersatz."""
    name: str
    category_id: Optional[str] = None
    status: VendorStatusT = 'active'
    rhythm: VendorRhythmT = 'monthly'
    price_netto: float = 0.0
    biz_share: float = 1.0
    email: Optional[str] = None
    ust_idnr: Optional[str] = None
    iban: Optional[str] = None
    strasse: Optional[str] = None
    plz: Optional[str] = None
    ort: Optional[str] = None
    land: Optional[str] = 'DE'
    notes: Optional[str] = None
    url: Optional[str] = None
    ausgaben_typ: str = 'abo'

    @field_validator('ausgaben_typ')
    @classmethod
    def _ausgaben_typ_valid(cls, v: str) -> str:
        if v not in ('abo', 'einmalig', 'steuer'):
            raise ValueError('Ausgaben-Typ muss abo, einmalig oder steuer sein.')
        return v

    @field_validator('name')
    @classmethod
    def _name_not_empty(cls, v: str) -> str:
        v = (v or '').strip()
        if not v:
            raise ValueError('Name darf nicht leer sein.')
        return v

    @field_validator('price_netto')
    @classmethod
    def _price_non_negative(cls, v: float) -> float:
        if v < 0:
            raise ValueError('Netto-Preis darf nicht negativ sein.')
        return v

    @field_validator('biz_share')
    @classmethod
    def _biz_share_range(cls, v: float) -> float:
        if not (0.0 <= v <= 1.0):
            raise ValueError('Betriebsanteil muss zwischen 0 und 1 liegen.')
        return v

    @field_validator(*_OPTIONAL_TEXT_FIELDS, mode='before')
    @classmethod
    def _empty_to_none(cls, v):
        if v is None:
            return None
        if isinstance(v, str):
            s = v.strip()
            return s or None
        return v

    @field_validator('iban')
    @classmethod
    def _iban_light_check(cls, v: Optional[str]) -> Optional[str]:
        # Leichte Pruefung: Leerzeichen raus, Grossschreibung. Keine Pruefsummen-
        # Validierung (zu strikt fuer Auslands-IBANs). Nur grobe Plausibilitaet.
        if v is None:
            return None
        compact = v.replace(' ', '').upper()
        if not compact.isalnum() or not (15 <= len(compact) <= 34):
            raise ValueError('IBAN sieht ungueltig aus (15-34 alphanumerische Zeichen).')
        return compact


async def _validate_category(v2_db: aiosqlite.Connection, category_id: Optional[str]) -> None:
    """Klare 422 statt generischem FK-IntegrityError, wenn category_id nicht existiert."""
    if category_id is not None and not await category_exists(v2_db, category_id):
        raise HTTPException(
            status_code=422,
            detail='Kategorie nicht gefunden: {}'.format(category_id),
        )


@router.post('/vendors', response_model=VendorRow, status_code=status.HTTP_201_CREATED)
async def create_vendor_route(
    payload: VendorWrite,
    year: int = Query(default=date.today().year, ge=2000, le=2100),
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> VendorRow:
    await _validate_category(v2_db, payload.category_id)
    result = await create_vendor(v2_db, payload.model_dump(), year=year)
    return _to_row(result)


@router.put('/vendors/{vendor_id}', response_model=VendorRow)
async def update_vendor_route(
    vendor_id: str,
    payload: VendorWrite,
    year: int = Query(default=date.today().year, ge=2000, le=2100),
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> VendorRow:
    await _validate_category(v2_db, payload.category_id)
    result = await update_vendor(v2_db, vendor_id, payload.model_dump(), year=year)
    if result is None:
        raise HTTPException(status_code=404, detail='Lieferant nicht gefunden.')
    return _to_row(result)


@router.delete('/vendors/{vendor_id}', status_code=status.HTTP_204_NO_CONTENT)
async def delete_vendor_route(
    vendor_id: str,
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> Response:
    if not await vendor_exists(v2_db, vendor_id):
        raise HTTPException(status_code=404, detail='Lieferant nicht gefunden.')

    # Guard: Lieferanten mit verknuepften Buchungen nicht loeschen (archivieren!).
    if await count_vendor_expenses(v2_db, vendor_id) > 0:
        raise HTTPException(
            status_code=409,
            detail='Lieferant hat verknuepfte Buchungen. Bitte archivieren statt loeschen.',
        )

    try:
        deleted = await delete_vendor(v2_db, vendor_id)
    except IntegrityError as exc:
        # DB-seitiger Backstop (FK ON DELETE RESTRICT) - faengt eine Race zwischen
        # COUNT und DELETE ab. Gleiche Aussage wie der 409-Guard oben.
        raise HTTPException(
            status_code=409,
            detail='Lieferant hat verknuepfte Buchungen. Bitte archivieren statt loeschen.',
        ) from exc

    if deleted == 0:
        # Zwischen vendor_exists und DELETE entfernt (Race) - idempotent als 404 behandeln.
        raise HTTPException(status_code=404, detail='Lieferant nicht gefunden.')

    return Response(status_code=status.HTTP_204_NO_CONTENT)
