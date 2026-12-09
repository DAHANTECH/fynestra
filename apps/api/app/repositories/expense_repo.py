"""
Expense-Repository: Liest v2-Expenses aus fynestra_v2.db (read-only).

Phase 5G: Erster Lesepfad. Kein POST/PUT/DELETE.
receipt_id immer NULL in Phase 5G (FK-Schritt ausstehend).
"""
import aiosqlite
from typing import List, Optional
from dataclasses import dataclass


@dataclass
class ExpenseResult:
    id: str
    vendor_id: str
    vendor_name: Optional[str]
    category_id: Optional[str]
    category_name: Optional[str]
    amount_netto: float
    vat_rate: float
    date: str
    month: int
    year: int
    notes: Optional[str]
    import_key: Optional[str]
    legacy_id: Optional[str]
    created_at: str


_SELECT_SQL = """
    SELECT
        e.id,
        e.vendor_id,
        COALESCE(v.name, e.vendor_id)  AS vendor_name,
        e.category_id,
        c.name                          AS category_name,
        e.amount_netto,
        e.vat_rate,
        e.date,
        e.month,
        e.year,
        e.notes,
        e.import_key,
        e.legacy_id,
        e.created_at
    FROM expense e
    LEFT JOIN vendor   v ON v.id = e.vendor_id
    LEFT JOIN category c ON c.id = e.category_id
"""


async def fetch_expenses(
    db: aiosqlite.Connection,
    year: Optional[int] = None,
    month: Optional[int] = None,
    vendor_id: Optional[str] = None,
    limit: int = 200,
) -> List[ExpenseResult]:
    conditions: List[str] = []
    params: List[object] = []

    # Explizit auf None prüfen statt truthy — schützt vor vendor_id='' oder year=0
    if year is not None:
        conditions.append('e.year = ?')
        params.append(year)
    if month is not None:
        conditions.append('e.month = ?')
        params.append(month)
    if vendor_id is not None and vendor_id.strip():
        conditions.append('e.vendor_id = ?')
        params.append(vendor_id)

    where = 'WHERE {}'.format(' AND '.join(conditions)) if conditions else ''
    sql = '{} {} ORDER BY e.date DESC, e.id LIMIT ?'.format(_SELECT_SQL, where)
    params.append(limit)

    async with db.execute(sql, params) as cur:
        rows = await cur.fetchall()

    return [
        ExpenseResult(
            id=str(r['id']),
            vendor_id=str(r['vendor_id']),
            vendor_name=r['vendor_name'],
            category_id=r['category_id'],
            category_name=r['category_name'],
            amount_netto=float(r['amount_netto']),
            vat_rate=float(r['vat_rate']),
            date=str(r['date']),
            month=int(r['month']),
            year=int(r['year']),
            notes=r['notes'],
            import_key=r['import_key'],
            legacy_id=r['legacy_id'],
            created_at=str(r['created_at']),
        )
        for r in rows
    ]
