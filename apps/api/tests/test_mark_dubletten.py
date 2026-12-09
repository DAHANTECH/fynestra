"""Tests fuer mark_dubletten: ein Review-Kandidat (processed_message.status='manuell', NICHT
hochgeladen) darf beim Re-Scan NICHT zur 'dublette' werden (sonst verschwindet ein evtl. echter
Beleg aus der Auswahl - Codex-P1-Invariante). Nur echt Verarbeitetes wird Dublette."""
from pathlib import Path

import aiosqlite
import pytest

from app.repositories import gmail_scan_repo as scan_repo
from app.services import gmail_beleg_scan as gscan
from app.services.gmail_beleg_scan import ScanHit

_MIG = Path(__file__).resolve().parents[1] / 'migrations' / '081_gmail_beleg_scan.sql'


async def _db() -> aiosqlite.Connection:
    db = await aiosqlite.connect(':memory:')
    await db.executescript(_MIG.read_text(encoding='utf-8'))
    await db.commit()
    return db


def _hit(mid: str, status: str = 'neu', vorschlag: str = 'x.pdf') -> ScanHit:
    return ScanHit(gmail_message_id=mid, attachment_idx=0, attachment_name='a.pdf', betreff='b',
                   absender='s@absender13.example.com', mail_datum=None, rechnungsdatum=None, betrag=None,
                   beleg_typ='EK', vorschlag_dateiname=vorschlag, status=status)


@pytest.mark.asyncio
async def test_manuell_kandidat_bleibt_sichtbar_kein_dublette():
    db = await _db()
    try:
        await scan_repo.record_processed(db, gmail_message_id='<m>', attachment_idx=0, status='manuell')
        hit = _hit('<m>')
        await gscan.mark_dubletten(db, [hit])
        assert hit.status == 'manuell'              # sichtbar/reviewbar, NICHT verschluckt
        assert hit.vorschlag_dateiname == 'x.pdf'   # Vorschlag bleibt sichtbar
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_verarbeiteter_beleg_wird_dublette():
    db = await _db()
    try:
        await scan_repo.record_processed(db, gmail_message_id='<m>', attachment_idx=0, status='verarbeitet')
        hit = _hit('<m>')
        await gscan.mark_dubletten(db, [hit])
        assert hit.status == 'dublette'
        assert hit.vorschlag_dateiname is None
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_unverarbeiteter_bleibt_neu():
    db = await _db()
    try:
        hit = _hit('<unbekannt>')
        await gscan.mark_dubletten(db, [hit])
        assert hit.status == 'neu'
    finally:
        await db.close()
