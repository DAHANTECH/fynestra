"""Zahlungshistorie-Endpoint: gemeldete Quartale (authority + tax_filing-Status) +
offene laufende Monate als Live-Rollup. Baut auf dem Live-UVA-Fixture auf."""
import pytest
from httpx import ASGITransport, AsyncClient

from app.core.database import get_v2_db
from app.main import app

from test_live_rechner_preview import _setup_live_uva_db


async def _seed(db):
    await db.execute(
        """CREATE TABLE tax_filing (
             id TEXT PRIMARY KEY, idempotenz_key TEXT, country TEXT, kind TEXT,
             period_year INTEGER, period_kind TEXT, period_index INTEGER, status TEXT,
             erledigt_am TEXT, faellig_at_filing TEXT, rule_version TEXT, nachweis_ref TEXT,
             note TEXT, created_at TEXT, updated_at TEXT, eingereicht_am TEXT, bezahlt_am TEXT)"""
    )
    await db.execute(
        """INSERT INTO tax_filing (id, idempotenz_key, country, kind, period_year, period_kind,
             period_index, status, eingereicht_am, bezahlt_am)
           VALUES ('tf1','DE:uva:2025:Q4','DE','uva',2025,'quartal',4,'bezahlt','2026-03-04','2026-02-20')"""
    )
    await db.execute(
        """INSERT INTO ustva_authority
             (id, period_label, period_year, period_kind, period_month, period_quarter,
              period_start, period_end, source_kind, finality, source_label, source_file,
              source_sha256, filed_at, confidence, owner_verified, kz81_base, kz81_tax,
              kz37_summe_ust, kz66_vorsteuer, kz83_zahllast, provenance_json)
           VALUES ('a-q4','2025-Q4',2025,'quarter',NULL,4,'2025-10-01','2026-01-01','ustva_filed',
              'final','DATEV UStVA PDF','UStVA_2025-Q4.pdf','sha',' 2026-03-04','high',1,
              12000.0,2280.00,2850.00,800.00,1480.00,'{}')"""
    )
    await db.commit()


@pytest.mark.asyncio
async def test_zahlungshistorie_quartal_status_und_offener_monat():
    db = await _setup_live_uva_db()
    await _seed(db)

    async def override():
        yield db

    app.dependency_overrides[get_v2_db] = override
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            resp = await client.get('/api/steuerpaket/zahlungshistorie?year=2026')
    finally:
        app.dependency_overrides.clear()
        await db.close()

    assert resp.status_code == 200
    data = resp.json()
    by_label = {e['period_label']: e for e in data['entries']}

    # Gemeldetes Quartal: Zahllast aus authority, Status aus tax_filing (bezahlt + Datum).
    assert '2025-Q4' in by_label
    q4 = by_label['2025-Q4']
    assert q4['kind'] == 'quarter'
    assert q4['zahllast'] == 1480.00
    assert q4['status'] == 'bezahlt'
    assert q4['bezahlt_am'] == '2026-02-20'

    # Offener laufender Monat (2026-06, kein finales Quartal): vorlaeufiger Live-Rollup.
    assert '2026-06' in by_label
    jun = by_label['2026-06']
    assert jun['kind'] == 'month'
    assert jun['status'] == 'vorlaeufig'
    assert jun['zahllast'] is not None

    # Summen: bezahlt enthaelt Q4, vorlaeufig enthaelt den offenen Monat.
    assert data['summe_bezahlt'] == 1480.00
    assert data['summe_eingereicht'] >= 1480.00

    # Sortierung: neuester Endmonat zuerst (offener Monat 2026-06 vor 2025-Q4).
    labels = [e['period_label'] for e in data['entries']]
    assert labels.index('2026-06') < labels.index('2025-Q4')
