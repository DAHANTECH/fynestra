"""Wiring-Test fuer POST /documents/gmail-scan (Option C, Slice 4).

Kein echtes IMAP: getestet wird die Route-Verdrahtung + der Credential-Gate (422 ohne Gmail).
Die Scan-Logik selbst ist in test_gmail_beleg_scan.py abgedeckt.
"""
from pathlib import Path

import aiosqlite
import pytest
from httpx import ASGITransport, AsyncClient

from datetime import date

from app.core.database import get_v2_db
from app.main import app
from app.api.routes.documents import _scan_period_bounds, _hit_in_periode, GmailScanRequest


def test_period_bounds_mail_vorfilter_vs_echte_periode():
    mail_von, mail_bis, p_von, p_end = _scan_period_bounds(GmailScanRequest(mode='quartal', year=2026, quarter=1))
    # Mail-Vorfilter endet 20 Tage spaeter, echte Periode exakt Q1.
    assert (mail_von, p_von, p_end) == (date(2026, 1, 1), date(2026, 1, 1), date(2026, 3, 31))
    # Mail-Vorfilter mit weitem Spaetbeleg-Tail (nur Perf-Opt, nicht Periodengrenze)
    assert mail_bis > date(2026, 3, 31) and (mail_bis - date(2026, 3, 31)).days >= 180
    # retrospektiv = alles offen
    assert _scan_period_bounds(GmailScanRequest(mode='retrospektiv')) == (None, None, None, None)


def test_hit_in_periode_filter():
    p_von, p_end = date(2026, 1, 1), date(2026, 3, 31)
    assert _hit_in_periode('2026-02-15', p_von, p_end) is True
    assert _hit_in_periode('2026-04-02', p_von, p_end) is False   # Folgeperiode raus
    assert _hit_in_periode('2025-12-30', p_von, p_end) is False   # Vorperiode raus
    assert _hit_in_periode(None, p_von, p_end) is False           # undatiert: nicht ueber Datum gehalten
    assert _hit_in_periode('2026-02-15', None, None) is True      # offene Grenzen

_MIGRATION = Path(__file__).resolve().parents[1] / 'migrations' / '081_gmail_beleg_scan.sql'


async def _db_ohne_gmail() -> aiosqlite.Connection:
    db = await aiosqlite.connect(':memory:')
    await db.executescript(
        """
        CREATE TABLE service_credential (
          service TEXT PRIMARY KEY, encrypted_key TEXT NOT NULL,
          status TEXT NOT NULL DEFAULT 'untested', last_tested_at TEXT,
          last_message TEXT, updated_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        """
    )
    await db.executescript(_MIGRATION.read_text(encoding='utf-8'))
    await db.commit()
    return db


@pytest.mark.asyncio
async def test_gmail_scan_422_ohne_credentials():
    db = await _db_ohne_gmail()

    async def override():
        yield db

    app.dependency_overrides[get_v2_db] = override
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            res = await client.post('/api/documents/gmail-scan', json={'mode': 'retrospektiv'})
        assert res.status_code == 422
        assert 'nicht konfiguriert' in res.json()['detail']
    finally:
        app.dependency_overrides.clear()
        await db.close()


@pytest.mark.asyncio
async def test_gmail_scan_validierung_mode():
    # Ungueltiger mode -> 422 (Pydantic), noch vor IMAP.
    db = await _db_ohne_gmail()

    async def override():
        yield db

    app.dependency_overrides[get_v2_db] = override
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            res = await client.post('/api/documents/gmail-scan', json={'mode': 'unsinn'})
        assert res.status_code == 422
    finally:
        app.dependency_overrides.clear()
        await db.close()
