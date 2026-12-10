"""Lesender Überblick für den geführten Einstieg, unabhängig von Modulen."""
import aiosqlite
from fastapi import APIRouter, Depends

from app.core.database import get_v2_db

router = APIRouter(tags=['erste-schritte'])


@router.get('/erste-schritte')
async def erste_schritte(db: aiosqlite.Connection = Depends(get_v2_db)):
    async def zählen(tabelle, sql, parameter=()):
        vorhanden = await (await db.execute(
            'SELECT 1 FROM sqlite_master WHERE type = ? AND name = ?',
            ('table', tabelle),
        )).fetchone()
        if not vorhanden:
            return 0
        return (await (await db.execute(sql, parameter)).fetchone())[0]

    return {
        'firmenprofil': bool(await zählen('company_profile',
            'SELECT COUNT(*) FROM company_profile WHERE TRIM(COALESCE(company_name, ?)) <> ?', ('', ''))),
        'bankumsaetze': await zählen('bank_transaction', 'SELECT COUNT(*) FROM bank_transaction'),
        'ausgabebelege': await zählen('belegtransaktion',
            'SELECT COUNT(*) FROM belegtransaktion WHERE type = ? AND COALESCE(is_cancelled, 0) = 0', ('expense',)),
        'rechnungen': await zählen('belegtransaktion',
            'SELECT COUNT(*) FROM belegtransaktion WHERE type = ? AND COALESCE(is_cancelled, 0) = 0', ('income',)),
        'kunden': await zählen('customer', 'SELECT COUNT(*) FROM customer'),
        'fixkosten': (await zählen('breakeven_firm_cost', 'SELECT COUNT(*) FROM breakeven_firm_cost')
            + await zählen('breakeven_priv_cost', 'SELECT COUNT(*) FROM breakeven_priv_cost')),
        'fahrten': (await zählen('fahrt', 'SELECT COUNT(*) FROM fahrt')
            + await zählen('tankbuchung', 'SELECT COUNT(*) FROM tankbuchung')),
    }
