import aiosqlite
import pytest

from app.repositories.tax_filing_repo import upsert_filing, validate_filing_period


async def _setup_db() -> aiosqlite.Connection:
    db = await aiosqlite.connect(':memory:')
    await db.executescript(
        """
        CREATE TABLE tax_filing (
          id TEXT PRIMARY KEY,
          idempotenz_key TEXT NOT NULL UNIQUE,
          country TEXT NOT NULL DEFAULT 'DE',
          kind TEXT NOT NULL,
          period_year INTEGER NOT NULL,
          period_kind TEXT NOT NULL,
          period_index INTEGER NOT NULL,
          status TEXT NOT NULL,
          erledigt_am TEXT NOT NULL,
          faellig_at_filing TEXT,
          rule_version TEXT,
          nachweis_ref TEXT,
          note TEXT,
          created_at TEXT NOT NULL DEFAULT (datetime('now')),
          updated_at TEXT,
          eingereicht_am TEXT,
          bezahlt_am TEXT
        );
        CREATE TABLE audit_log (
          id TEXT PRIMARY KEY,
          entity_type TEXT NOT NULL,
          entity_id TEXT NOT NULL,
          action TEXT NOT NULL CHECK (action IN ('create', 'update', 'storno', 'festschreiben', 'tombstone')),
          changed_at TEXT NOT NULL DEFAULT (datetime('now')),
          actor TEXT,
          before_json TEXT,
          after_json TEXT,
          reason TEXT,
          reversal_of TEXT
        );
        """
    )
    await db.commit()
    return db


@pytest.mark.asyncio
async def test_upsert_paid_then_submitted_keeps_legacy_done_date_on_paid_date():
    db = await _setup_db()

    paid = await upsert_filing(
        db,
        country='DE',
        kind='uva',
        period_year=2026,
        period_kind='monat',
        period_index=1,
        status='bezahlt',
        erledigt_am='2026-02-14',
    )
    assert paid['status'] == 'bezahlt'
    assert paid['erledigt_am'] == '2026-02-14'

    submitted = await upsert_filing(
        db,
        country='DE',
        kind='uva',
        period_year=2026,
        period_kind='monat',
        period_index=1,
        status='eingereicht',
        erledigt_am='2026-02-10',
    )

    assert submitted['status'] == 'bezahlt'
    assert submitted['erledigt_am'] == '2026-02-14'
    assert submitted['bezahlt_am'] == '2026-02-14'
    assert submitted['eingereicht_am'] == '2026-02-10'

    await db.close()


def test_validate_filing_period_rejects_kind_period_combinations_not_used_by_calendar():
    with pytest.raises(ValueError):
        validate_filing_period('oss', 'monat', 1)
    with pytest.raises(ValueError):
        validate_filing_period('erk_ust', 'quartal', 1)

    validate_filing_period('uva', 'monat', 1)
    validate_filing_period('uva', 'quartal', 4)
    validate_filing_period('oss', 'quartal', 4)
    validate_filing_period('erk_ust', 'jahr', 1)
