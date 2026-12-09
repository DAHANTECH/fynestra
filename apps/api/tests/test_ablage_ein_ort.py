"""Ablage an einem Ort (09.12.2026): Datenorte und Quellenregister."""
from pathlib import Path

import aiosqlite
import pytest

from app.core.config import DEFAULT_DATEV_DATA_ROOT, DEFAULT_DATA_DIR, Settings
from app.core.database import _run_migrations


def test_fynestra_daten_liegen_im_datev_datenort(monkeypatch):
    for name in ('FYNESTRA_DATA_DIR', 'DATEV_DATA_ROOT', 'DATEV_MANIFEST_PFAD'):
        monkeypatch.delenv(name, raising=False)
    s = Settings(_env_file=None)
    assert s.datev_data_root == DEFAULT_DATEV_DATA_ROOT
    assert s.fynestra_data_dir == DEFAULT_DATA_DIR
    assert s.datev_manifest_pfad == DEFAULT_DATEV_DATA_ROOT / 'arbeitsliste' / 'belege_manifest.js'


def test_manifest_folgt_datev_data_root(monkeypatch, tmp_path):
    monkeypatch.delenv('DATEV_MANIFEST_PFAD', raising=False)
    monkeypatch.setenv('DATEV_DATA_ROOT', str(tmp_path / 'data'))
    s = Settings(_env_file=None)
    assert s.datev_arbeitsliste_dir == tmp_path / 'data' / 'arbeitsliste'
    assert s.datev_manifest_pfad == tmp_path / 'data' / 'arbeitsliste' / 'belege_manifest.js'


def test_ausdruecklicher_manifest_pfad_gewinnt(monkeypatch, tmp_path):
    monkeypatch.setenv('DATEV_DATA_ROOT', str(tmp_path / 'data'))
    monkeypatch.setenv('DATEV_MANIFEST_PFAD', str(tmp_path / 'eigen.js'))
    s = Settings(_env_file=None)
    assert s.datev_manifest_pfad == tmp_path / 'eigen.js'


@pytest.mark.asyncio
async def test_neue_installation_hat_keine_betreiberquellen(tmp_path: Path):
    async with aiosqlite.connect(tmp_path / 'v2.db') as db:
        await _run_migrations(db)
        async with db.execute(
            "SELECT source_file, drive_file_id FROM finance_data_source WHERE id = 'src-drive-est-soli-2024'"
        ) as cur:
            assert await cur.fetchone() is None
        async with db.execute(
            "SELECT source_label, import_status, period_start FROM finance_data_source "
            "WHERE id = 'src-missing-tax-reserve-account'"
        ) as cur:
            assert await cur.fetchone() is None


def test_arbeitslisten_manifest_und_drive_defaults(monkeypatch, tmp_path):
    monkeypatch.delenv('APP_ENV', raising=False)
    monkeypatch.delenv('DATEV_MANIFEST_PFAD', raising=False)
    monkeypatch.delenv('BUCHHALTUNG_DRIVE_ROOT', raising=False)
    monkeypatch.delenv('STEUERPAKET_DRIVE_ROOT', raising=False)
    monkeypatch.setenv('FYNESTRA_DATEV_ARBEITSLISTE_DIR', str(tmp_path / 'arbeitsliste'))
    s = Settings(_env_file=None)
    assert s.app_env == 'dev'
    assert s.buchhaltung_drive_root is None
    assert s.steuerpaket_drive_root is None
    assert s.datev_manifest_pfad == tmp_path / 'arbeitsliste' / 'belege_manifest.js'


@pytest.mark.asyncio
async def test_neue_profilfelder_sind_leer_und_editierbar(tmp_path):
    from app.api.routes.company_profile import CompanyProfileUpdate
    from app.repositories.company_profile_repo import fetch_company_profile, update_company_profile

    async with aiosqlite.connect(tmp_path / 'profil.db') as db:
        await _run_migrations(db)
        assert await fetch_company_profile(db) is None
        profile = await update_company_profile(db, {})
        fields = ('ust_idnr_at', 'finanzamt_name', 'oss_kassenzeichen',
                  'steuerberater_de_name', 'steuerberater_de_email', 'steuerberater_de_anrede',
                  'steuerberater_at_name', 'steuerberater_at_email', 'steuerberater_at_cc',
                  'steuerberater_at_anrede')
        assert all(profile[field] is None for field in fields)
        request = CompanyProfileUpdate(**{field: 'Testkonfiguration' for field in fields})
        profile = await update_company_profile(db, request.model_dump(exclude_unset=True))
        assert all(profile[field] == 'Testkonfiguration' for field in fields)
        await _run_migrations(db)
        assert (await fetch_company_profile(db))['steuerberater_at_name'] == 'Testkonfiguration'
