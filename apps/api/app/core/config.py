from __future__ import annotations

import json
from pydantic_settings import BaseSettings
from pydantic import field_validator, model_validator
from typing import Literal
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[4]  # apps/api/app/core/config.py → project root
# Lokale Daten bleiben standardmäßig unter data/ im Repository.
DEFAULT_DATA_DIR = PROJECT_ROOT / 'data'
DEFAULT_DATEV_DATA_ROOT = DEFAULT_DATA_DIR / 'datev'
DEFAULT_MANIFEST_PFAD = DEFAULT_DATEV_DATA_ROOT / 'arbeitsliste' / 'belege_manifest.js'


class Settings(BaseSettings):
    app_env: Literal['live', 'demo', 'dev'] = 'dev'
    fynestra_data_dir: Path = DEFAULT_DATA_DIR
    datev_data_root: Path = DEFAULT_DATEV_DATA_ROOT
    datev_manifest_pfad: Path = DEFAULT_MANIFEST_PFAD
    steuerpaket_generator_dir: Path | None = None
    steuerpaket_echtlauf_erlaubt: bool = False
    # Ohne expliziten Pfad bleibt die Drive-Ablage deaktiviert.
    steuerpaket_drive_root: Path | None = None
    buchhaltung_drive_root: Path | None = None
    fynestra_datev_arbeitsliste_dir: Path | None = None
    fynestra_payout_csv_dir: Path | None = None
    datev_authority_file: Path | None = None
    datev_annual_years: str = ''
    fynestra_rules_file: Path | None = None
    # Eigene Rechnungen: Skript der PDF-Vorlage (daten.json -> PDF). Ohne Pfad keine Rechnungs-PDF.
    rechnung_pdf_skript: Path | None = None
    fynestra_inbox_dirs: list[Path] | str = []
    backend_host: str = '127.0.0.1'
    backend_port: int = 8001          # 8001 um Konflikt mit altem System zu vermeiden
    log_level: str = 'info'
    fynestra_backup_work_dir: Path | None = None
    fynestra_backup_remote_dir: str | None = None
    fynestra_backup_key: str = ''
    fynestra_backup_upload_max_mb: int = 4096
    fynestra_backup_unpack_max_mb: int = 20480
    fynestra_backup_keep_daily: int = 30
    fynestra_backup_keep_monthly: int = 12

    @field_validator('app_env')
    @classmethod
    def _validate_env(cls, v: str) -> str:
        if v not in ('live', 'demo', 'dev'):
            raise ValueError(f'APP_ENV muss live, demo oder dev sein - nicht "{v}"')
        return v

    @field_validator('fynestra_data_dir', 'datev_data_root', 'datev_manifest_pfad', mode='before')
    @classmethod
    def _expand_data_dir(cls, v: str | Path) -> Path:
        return Path(v).expanduser()

    @field_validator('steuerpaket_generator_dir', 'steuerpaket_drive_root', 'buchhaltung_drive_root',
                     'fynestra_datev_arbeitsliste_dir', 'fynestra_payout_csv_dir',
                     'datev_authority_file', 'fynestra_rules_file', 'rechnung_pdf_skript', mode='before')
    @classmethod
    def _optional_path(cls, value: str | Path | None) -> Path | None:
        return Path(value).expanduser() if value else None

    @field_validator('fynestra_inbox_dirs', mode='before')
    @classmethod
    def _expand_inbox_dirs(cls, value: list[Path] | str) -> list[Path]:
        if isinstance(value, str):
            value = json.loads(value) if value.lstrip().startswith('[') else value.split(':')
        return [Path(path).expanduser() for path in value if str(path).strip()]

    @model_validator(mode='after')
    def _manifest_aus_datev_root(self) -> 'Settings':
        """Ohne eigenen Manifest-Pfad folgt das Manifest dem DATEV-Datenort."""
        if 'datev_manifest_pfad' not in self.model_fields_set:
            self.datev_manifest_pfad = self.datev_arbeitsliste_dir / 'belege_manifest.js'
        return self

    @property
    def datev_arbeitsliste_dir(self) -> Path:
        """Konfigurierbarer Ordner der DATEV-Arbeitsliste."""
        return self.fynestra_datev_arbeitsliste_dir or self.datev_data_root / 'arbeitsliste'

    @property
    def data_dir(self) -> Path:
        """Worktree-unabhaengiger Datenanker fuer lokale Persistenz."""
        return self.fynestra_data_dir.expanduser()

    @property
    def db_path(self) -> Path:
        """Neues Schema (fynestra_v2.db) - wird in Phase 4 mit echten Daten befüllt."""
        data_dir = self.data_dir
        path = data_dir / self.app_env / 'fynestra_v2.db'
        try:
            path.relative_to(data_dir)
        except ValueError as e:
            raise ValueError(f'Ungültiger DB-Pfad: {path}') from e
        return path

    @property
    def legacy_db_path(self) -> Path:
        """Bestehende Produktions-DB (fynestra.db) - read-only Datenzugriff für Phase 3.
        Phase 4: Repositories werden auf db_path umgestellt sobald Migration abgeschlossen."""
        return self.data_dir / self.app_env / 'fynestra.db'

    model_config = {
        'env_file': str(PROJECT_ROOT / '.env'),
        'env_file_encoding': 'utf-8',
        'extra': 'ignore',
    }


settings = Settings()
