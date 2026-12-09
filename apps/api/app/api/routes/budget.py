"""budget_item - Persistenz der Budget-Planer-Ausgaben (B2 Slice 5).

GET liefert alle Items in Anzeigereihenfolge (nach position). POST legt eine Zeile an
(ans Ende). PUT /budget-items/{id} aktualisiert Label + Betrag. DELETE /budget-items/{id}
entfernt eine Zeile. Es werden NUR User-Items gehalten; das KV/PV-Auto-Item leitet das
Frontend aus dem Kern-Rechner ab und stellt es voran (keine Persistenz abgeleiteter Werte).
"""
import re
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
import aiosqlite

from app.core.database import get_v2_db
from app.repositories.budget_repo import (
    fetch_budget_items,
    create_budget_item,
    update_budget_item,
    delete_budget_item,
    get_budget_setting,
    set_budget_setting,
)

router = APIRouter(tags=['budget'])

DERIVED_KV_PV_RE = re.compile(r'\b(kv|pv)\b|kranken|pflege|barmer', re.IGNORECASE)


class BudgetItemBody(BaseModel):
    """Anlegen/Aktualisieren einer Budget-Zeile. amount in ganzen Euro/Monat (>= 0, byte-treu
    zum Oracle), label 1..40 Zeichen (Oracle-maxlength). position wird serverseitig vergeben."""
    label: str = Field(min_length=1, max_length=40)
    amount: int = Field(ge=0)

    @field_validator('label')
    @classmethod
    def _trim_nonblank(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError('label darf nicht leer sein')
        if DERIVED_KV_PV_RE.search(v):
            raise ValueError('KV/PV wird automatisch aus dem Einkommen berechnet')
        return v


@router.get('/budget-items')
async def list_budget_items(
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> dict:
    return {'items': await fetch_budget_items(v2_db)}


@router.post('/budget-items')
async def create_item(
    body: BudgetItemBody,
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> dict:
    item = await create_budget_item(v2_db, label=body.label, amount=body.amount)
    return {'item': item}


@router.put('/budget-items/{item_id}')
async def update_item(
    item_id: str,
    body: BudgetItemBody,
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> dict:
    item = await update_budget_item(v2_db, item_id, {'label': body.label, 'amount': body.amount})
    if item is None:
        raise HTTPException(status_code=404, detail='Budget-Item nicht gefunden')
    return {'item': item}


@router.delete('/budget-items/{item_id}')
async def remove_item(
    item_id: str,
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> dict:
    deleted = await delete_budget_item(v2_db, item_id)
    if not deleted:
        raise HTTPException(status_code=404, detail='Budget-Item nicht gefunden')
    return {'deleted': True}


# ---- Singleton-Settings: Einkommens-Override (026) ----


class BudgetSettingBody(BaseModel):
    """Budget-weite Einstellungen. manual_income = manuelles Monats-Netto-Override (>= 0); None
    bedeutet "auto" (Kern-Netto des Rechners bleibt einzige Default-Quelle). Eine explizit
    getippte 0 ist ein gueltiges Override (manuell 0) und kommt als 0 (nicht None) an."""
    manual_income: Optional[int] = Field(default=None, ge=0)


@router.get('/budget-setting')
async def read_budget_setting(
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> dict:
    return await get_budget_setting(v2_db)


@router.put('/budget-setting')
async def write_budget_setting(
    body: BudgetSettingBody,
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> dict:
    # manual_income wird IMMER gesetzt (auch None -> NULL = "auto"): das Feld ist die ganze
    # Nutzeraussage dieses Endpunkts, None ist ein bewusster Wert, kein "nicht senden".
    return await set_budget_setting(v2_db, {'manual_income': body.manual_income})
