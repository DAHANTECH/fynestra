"""Selbst geschriebene Rechnungen zählen im Cockpit als Umsatz und als Umsatzquelle."""
from datetime import date

import aiosqlite
import pytest

from app.core import database
from app.repositories.finance_cockpit_repo import fetch_finance_cockpit_summary


@pytest.mark.asyncio
async def test_manuelle_rechnung_ist_umsatz_mit_quelle(tmp_path):
    async with aiosqlite.connect(tmp_path / 'cockpit.sqlite') as db:
        db.row_factory = aiosqlite.Row
        await db.execute('PRAGMA foreign_keys = ON')
        await database._run_migrations(db)
        await db.execute("INSERT INTO customer (id, name) VALUES ('k-1', 'Muster GmbH')")
        for nr, (brutto, netto, storno) in enumerate([(119.0, 100.0, 0), (238.0, 200.0, 1)], start=1):
            await db.execute(
                """INSERT INTO belegtransaktion
                   (id, type, customer_id, date, month, year, invoice_number, brutto, netto, ust_amount,
                    ust_rate, beleg_classification, payment_status, source, is_cancelled)
                   VALUES (?, 'income', 'k-1', '2026-03-10', 3, 2026, ?, ?, ?, ?, 0.19,
                           'rechnungsausgang', 'open', 'manual', ?)""",
                (f'r-{nr}', f'2026-00{nr}', brutto, netto, brutto - netto, storno),
            )

        summary = await fetch_finance_cockpit_summary(db, 2026)

        # Unabhängig gerechnet: nur die nicht stornierte Rechnung über 119 € brutto.
        assert summary.total_revenue_brutto == 119.0
        assert summary.total_revenue_netto == 100.0
        assert next(m for m in summary.months if m.month == 3).revenue_brutto == 119.0
        quellen = [q for q in summary.data_sources if q.data_domain == 'revenue']
        assert [(q.source_label, q.import_status) for q in quellen] == [('Rechnungen in FYNESTRA', 'imported')]
        assert not any('ohne Quellenregister' in n for n in summary.data_notes)
        heute = date.today().isoformat()
        assert quellen[0].period_end == (heute if heute < '2026-12-31' else '2026-12-31')

        leer = await fetch_finance_cockpit_summary(db, 2025)
        assert leer.total_revenue_brutto == 0
        assert not [q for q in leer.data_sources if q.data_domain == 'revenue']
