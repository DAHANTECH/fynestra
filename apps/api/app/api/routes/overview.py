from fastapi import APIRouter, Depends
from pydantic import BaseModel
from typing import List, Literal, Optional
import aiosqlite

from app.core.database import get_v2_db
from app.repositories.overview_repo import fetch_overview, fetch_monthly_ist, MetricResult

router = APIRouter(tags=['overview'])


class MetricItem(BaseModel):
    key: str
    label: str
    value: float
    subtitle: Optional[str] = None
    format: Literal['currency', 'number', 'percent'] = 'number'


class MonthlyIstItem(BaseModel):
    month: int        # 1-12
    ist_biz: float    # biz_share-gewichtet, nur BETRIEBSAUSG, alle erfassten Buchungen


class OverviewResponse(BaseModel):
    year: int
    plan_metrics: List[MetricItem]
    actual_metrics: List[MetricItem]
    operational_metrics: List[MetricItem]
    comparison_metrics: List[MetricItem]
    monthly_ist: List[MonthlyIstItem]  # fuer Monatsverlauf-Chart


def _to_item(r: MetricResult) -> MetricItem:
    return MetricItem(
        key=r.key, label=r.label, value=r.value,
        subtitle=r.subtitle or None,
        format=r.format,  # type: ignore[arg-type]
    )


@router.get('/overview', response_model=OverviewResponse)
async def get_overview(
    year: int = 2026,
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> OverviewResponse:
    # Ab G0 liegen alle Quellen (inkl. bank_transaction-operational) in v2.
    data    = await fetch_overview(year, v2_db)
    monthly = await fetch_monthly_ist(v2_db, year)

    return OverviewResponse(
        year=year,
        plan_metrics=[_to_item(r) for r in data['plan_metrics']],
        actual_metrics=[_to_item(r) for r in data['actual_metrics']],
        operational_metrics=[_to_item(r) for r in data['operational_metrics']],
        comparison_metrics=[_to_item(r) for r in data['comparison_metrics']],
        monthly_ist=[MonthlyIstItem(month=m['month'], ist_biz=m['ist_biz']) for m in monthly],
    )
