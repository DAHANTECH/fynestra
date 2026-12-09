from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from typing import List, Optional
import aiosqlite

from app.core.database import get_v2_db
from app.repositories.expense_repo import fetch_expenses

router = APIRouter(tags=['expenses'])


class ExpenseItem(BaseModel):
    id: str
    vendor_id: str
    vendor_name: Optional[str] = None
    category_id: Optional[str] = None
    category_name: Optional[str] = None
    amount_netto: float
    vat_rate: float
    date: str
    month: int
    year: int
    notes: Optional[str] = None
    import_key: Optional[str] = None
    legacy_id: Optional[str] = None
    created_at: str


@router.get('/expenses', response_model=List[ExpenseItem])
async def list_expenses(
    year:      Optional[int] = Query(default=None, ge=2000, le=2100),
    month:     Optional[int] = Query(default=None, ge=1, le=12),
    vendor_id: Optional[str] = Query(default=None),
    limit:     int           = Query(default=200, ge=1, le=1000),
    db: aiosqlite.Connection = Depends(get_v2_db),
) -> List[ExpenseItem]:
    try:
        results = await fetch_expenses(
            db, year=year, month=month, vendor_id=vendor_id, limit=limit
        )
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    return [
        ExpenseItem(
            id=r.id, vendor_id=r.vendor_id, vendor_name=r.vendor_name,
            category_id=r.category_id, category_name=r.category_name,
            amount_netto=r.amount_netto, vat_rate=r.vat_rate,
            date=r.date, month=r.month, year=r.year,
            notes=r.notes, import_key=r.import_key,
            legacy_id=r.legacy_id, created_at=r.created_at,
        )
        for r in results
    ]
