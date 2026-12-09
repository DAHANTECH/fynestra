"""Tests fuer gmail_scan_repo: Job-Status + Idempotenz-SSOT (Option C, Slice 2)."""
from pathlib import Path

import aiosqlite
import pytest

from app.repositories import gmail_scan_repo as repo

_MIGRATION = Path(__file__).resolve().parents[1] / 'migrations' / '081_gmail_beleg_scan.sql'


async def _setup_db() -> aiosqlite.Connection:
    db = await aiosqlite.connect(':memory:')
    await db.executescript(_MIGRATION.read_text(encoding='utf-8'))
    await db.commit()
    return db


@pytest.mark.asyncio
async def test_scan_job_create_update_get():
    db = await _setup_db()
    job_id = await repo.create_scan_job(db, mode='quartal', period_from='2026-01-01', period_to='2026-03-31')
    job = await repo.get_scan_job(db, job_id)
    assert job is not None and job['status'] == 'queued' and job['mode'] == 'quartal'
    await repo.update_scan_job(db, job_id, status='running', gesehen=42, neu=9)
    job = await repo.get_scan_job(db, job_id)
    assert job['status'] == 'running' and job['gesehen'] == 42 and job['neu'] == 9
    # Nicht-Whitelist-Felder werden ignoriert (kein SQL-Bau aus beliebigen Keys)
    await repo.update_scan_job(db, job_id, created_at='1999-01-01', unbekannt='x')
    job = await repo.get_scan_job(db, job_id)
    assert job['job_id'] == job_id and not job['created_at'].startswith('1999')
    await db.close()


@pytest.mark.asyncio
async def test_idempotenz_und_force_reprocess():
    db = await _setup_db()
    mid = 'gmail-msg-1'
    assert await repo.is_processed(db, mid, 0) is False
    # Erstverarbeitung
    await repo.record_processed(db, gmail_message_id=mid, attachment_idx=0, beleg_typ='EK',
                                ziel_dateiname='20260210_EK_Anthropic_50,00EUR.pdf', period_label='2026-Q1')
    assert await repo.is_processed(db, mid, 0) is True
    # Re-Run derselben Nachricht -> bleibt EINE Zeile (Upsert), kein Doppel
    await repo.record_processed(db, gmail_message_id=mid, attachment_idx=0, beleg_typ='EK', period_label='2026-Q1')
    cnt = await (await db.execute('SELECT COUNT(*) FROM processed_message WHERE gmail_message_id = ?', (mid,))).fetchone()
    assert cnt[0] == 1
    # Verschiedene Anhaenge derselben Mail sind getrennt
    assert await repo.is_processed(db, mid, 1) is False
    # Force-Reprocess: invalidieren -> wieder verarbeitbar
    affected = await repo.invalidate_processed(db, mid, 0)
    assert affected == 1
    assert await repo.is_processed(db, mid, 0) is False
    # erneute Invalidierung trifft nichts mehr
    assert await repo.invalidate_processed(db, mid, 0) == 0
    await db.close()


@pytest.mark.asyncio
async def test_claim_ist_atomar_und_force_reprocess():
    db = await _setup_db()
    mid = 'gmail-claim-1'
    # Erster Claim gewinnt, zweiter (aktive Zeile) verliert -> kein Doppel-Side-Effect
    assert await repo.claim(db, gmail_message_id=mid, attachment_idx=0, job_id='j1') is True
    assert await repo.claim(db, gmail_message_id=mid, attachment_idx=0, job_id='j2') is False
    assert await repo.is_processed(db, mid, 0) is True  # 'claimed' zaehlt als verarbeitet
    # Nach Invalidierung wieder beanspruchbar (Force-Reprocess)
    await repo.invalidate_processed(db, mid, 0)
    assert await repo.claim(db, gmail_message_id=mid, attachment_idx=0, job_id='j3') is True
    # weiterhin genau EINE Zeile
    cnt = await (await db.execute('SELECT COUNT(*) FROM processed_message WHERE gmail_message_id = ?', (mid,))).fetchone()
    assert cnt[0] == 1
    await db.close()


@pytest.mark.asyncio
async def test_record_processed_behaelt_metadaten_bei_metaarmem_rerun():
    db = await _setup_db()
    mid = 'gmail-meta-1'
    await repo.record_processed(db, gmail_message_id=mid, beleg_typ='EK',
                                ziel_dateiname='20260210_EK_Anthropic_50,00EUR.pdf',
                                rechnungsdatum='2026-01-15', period_label='2026-Q1', source_sha256='abc')
    # Re-Run nur mit Key + neuem Status, OHNE Metadaten -> darf SSOT nicht mit NULL ueberschreiben
    await repo.record_processed(db, gmail_message_id=mid, status='dublette')
    db.row_factory = aiosqlite.Row
    row = dict(await (await db.execute('SELECT * FROM processed_message WHERE gmail_message_id = ?', (mid,))).fetchone())
    assert row['status'] == 'dublette'                                   # Status aktualisiert
    assert row['ziel_dateiname'] == '20260210_EK_Anthropic_50,00EUR.pdf' # Metadaten erhalten
    assert row['period_label'] == '2026-Q1' and row['source_sha256'] == 'abc'
    await db.close()


@pytest.mark.asyncio
async def test_period_offene_manuell_kopplung():
    db = await _setup_db()
    await repo.record_processed(db, gmail_message_id='m1', period_label='2026-Q1', status='verarbeitet')
    await repo.record_processed(db, gmail_message_id='m2', period_label='2026-Q1', status='manuell')
    await repo.record_processed(db, gmail_message_id='m3', period_label='2026-Q1', status='manuell')
    assert await repo.period_offene_manuell(db, '2026-Q1') == 2
    assert await repo.period_offene_manuell(db, '2026-Q2') == 0
    await db.close()
