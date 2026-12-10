"""Installationsspezifische Regeln aus einer privaten JSON-Datei lesen.

FYNESTRA_RULES_FILE ist optional. Ohne Datei gelten keine Betreiberregeln.
Die Datei gehört außerhalb des Repositorys; das Beispiel enthält erfundene Namen.
"""
from __future__ import annotations

from functools import lru_cache
import json
import logging
import os
import re
from contextlib import closing, contextmanager
from contextvars import ContextVar
from pathlib import Path

from app.core.config import settings


@lru_cache(maxsize=4)
def _read_rules(path: str, modified: int, size: int) -> dict:
    try:
        value = json.loads(Path(path).read_text(encoding='utf-8'))
        if not isinstance(value, dict):
            raise ValueError('Regeln müssen ein JSON-Objekt sein')
        return value
    except (OSError, ValueError):
        logging.getLogger(__name__).warning('Betreiberregeln nicht lesbar; keine Betreiberregeln aktiv.')
        return {}


def rule_value(key: str, default=None):
    """Einen Regelwert lesen; fehlende oder unlesbare Dateien bleiben neutral."""
    configured = os.environ.get('FYNESTRA_RULES_FILE', str(settings.fynestra_rules_file or '')).strip()
    if not configured:
        return default
    path = Path(configured).expanduser()
    try:
        stat = path.stat()
    except OSError:
        return default
    return _read_rules(str(path), stat.st_mtime_ns, stat.st_size).get(key, default)


def rule_list(key: str) -> list:
    """Eine Regelliste lesen; fehlende Datei, Schlüssel und falsche Typen bleiben neutral."""
    value = rule_value(key)
    return list(value) if isinstance(value, list) else []


def rule_strings(key: str) -> tuple[str, ...]:
    """Leere Suchmuster ausschließen: sie würden jeden Datensatz treffen."""
    return tuple(value.strip() for value in rule_list(key) if isinstance(value, str) and value.strip())


def rule_pairs(key: str) -> tuple[tuple[str, str], ...]:
    return tuple(
        (row[0].strip(), row[1].strip()) for row in rule_list(key)
        if isinstance(row, list) and len(row) == 2
        and all(isinstance(value, str) and value.strip() for value in row)
    )


# Bestehende Privat-Heuristik: persönliche Zuordnungen ergänzt die Regeldatei.
PRIVATE_BANK_MARKERS = (
    'privat', 'krankenkasse', 'krankenversicherung', 'pflegeversicherung',
    'kfz-steuer', 'kfz steuer', 'kraftfahrzeugsteuer', 'bäckerei',
    'tankstelle', 'service-station', 'service station', 'sprit',
    'hem tank', 'bft tank', 'star tank', 'raststätte',
)


_MATCHER_STOPWORDS: ContextVar[frozenset[str] | None] = ContextVar('matcher_stopwords', default=None)


def matcher_stopwords(normalize, profile: dict | None = None) -> frozenset[str]:
    current = _MATCHER_STOPWORDS.get()
    if current is not None:
        return current
    profile = profile or {}
    names = (*rule_strings('stopwords'), profile.get('company_name'), profile.get('inhaber'))
    return frozenset(word for name in names if name for word in re.split(r'[^a-z0-9]+', normalize(name)) if word)


@contextmanager
def matching_context(normalize, profile: dict | None = None):
    """Einmal pro Lauf laden; getrennte Kontexte verhindern Profilvermischung."""
    token = _MATCHER_STOPWORDS.set(None)
    try:
        _MATCHER_STOPWORDS.set(matcher_stopwords(normalize, profile))
        yield
    finally:
        _MATCHER_STOPWORDS.reset(token)


_FUEL_BRANDS = re.compile(r'\b(?:shell|aral|agip|esso|avia|omv|jet|total)\b', re.IGNORECASE)


def generic_private_marker(text: str) -> bool:
    """Kurze Tankstellenmarken nur als Wort, damit etwa Softwareanbieter nicht treffen."""
    return bool(_FUEL_BRANDS.search(text)) or any(marker in text.casefold() for marker in PRIVATE_BANK_MARKERS)


def read_matcher_profile() -> dict:
    """Dateibasierter Matcher: Profil ausschließlich lesend aus der Installation holen."""
    import sqlite3
    path = settings.db_path
    if not path.is_file():
        return {}
    with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True)) as db:
        db.execute('PRAGMA query_only = ON')
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='company_profile'").fetchone():
            return {}
        db.row_factory = sqlite3.Row
        row = db.execute('SELECT * FROM company_profile LIMIT 1').fetchone()
        return dict(row) if row else {}
