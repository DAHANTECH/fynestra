from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from typing import List, Optional
import aiosqlite

from app.core.database import get_v2_db

router = APIRouter(tags=['categories'])


class CategoryItem(BaseModel):
    id: str
    name: str
    cost_type: str
    tax_relevant: bool
    sort_order: int


@router.get('/categories', response_model=List[CategoryItem])
async def list_categories(
    db: aiosqlite.Connection = Depends(get_v2_db),
) -> List[CategoryItem]:
    try:
        async with db.execute(
            'SELECT id, name, cost_type, tax_relevant, sort_order FROM category ORDER BY sort_order, name'
        ) as cur:
            rows = await cur.fetchall()
    except FileNotFoundError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    return [
        CategoryItem(
            id=str(r['id']),
            name=str(r['name']),
            cost_type=str(r['cost_type']),
            tax_relevant=bool(r['tax_relevant']),
            sort_order=int(r['sort_order']),
        )
        for r in rows
    ]
