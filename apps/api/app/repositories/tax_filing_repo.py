"""tax_filing (023) - Abgabe-/Erledigt-Status als Overlay ueber die berechneten Fristen.

Schreib-Owner des Status. Die Faelligkeit selbst wird NICHT hier gehalten - sie bleibt
deterministisch in apps/web/src/lib/feiertage + pages/tax-calendar/fristen.ts. Diese
Schicht speichert nur "Frist X wurde am Datum Y eingereicht/bezahlt".

Schreibpfad nach dem company_profile_repo-Muster: eingereicht und bezahlt sind konkrete,
parallel moegliche Markierungen. Die legacy status-Spalte bleibt fuer alte Caller erhalten.
Die Strukturfelder bilden den kanonischen Idempotenz-Schluessel. Jede Aenderung schreibt
einen audit_log-Eintrag (before/after) - GoBD-Audit statt stillem Ueberschreiben (ADR-015).
"""
from __future__ import annotations

import uuid
from typing import Optional

import aiosqlite

from app.repositories.audit_repo import append_audit

_AUDIT_ENTITY = 'tax_filing'

_VALID_KINDS = {
    'uva', 'oss', 'gewst_vz', 'est_vz',
    'erk_est', 'erk_ust', 'erk_gewst',
    'at_uva', 'at_datenfrist',
}
_VALID_STATUS = ('eingereicht', 'bezahlt')
_VALID_PERIOD_KIND = ('monat', 'quartal', 'jahr')
_VALID_PERIOD_KIND_BY_KIND = {
    'uva': {'monat', 'quartal'},
    'oss': {'quartal'},
    'gewst_vz': {'quartal'},
    'est_vz': {'quartal'},
    'erk_est': {'jahr'},
    'erk_ust': {'jahr'},
    'erk_gewst': {'jahr'},
    'at_uva': {'quartal'},
    'at_datenfrist': {'quartal'},
}
_DEFAULT_STATUS_BY_KIND = {
    'gewst_vz': 'bezahlt',
    'est_vz': 'bezahlt',
}


def build_idempotenz_key(
    country: str, kind: str, period_year: int, period_kind: str, period_index: int
) -> str:
    """Kanonischer Schluessel - EINZIGE Stelle, an der das Backend-Format definiert wird.
    Cockpit und Kalender liefern dieselben Strukturfelder -> identischer Schluessel, eine
    Wahrheit. Format: '<country>:<kind>:<jahr>:<M|Q|Y><index>'."""
    pk = 'M' if period_kind == 'monat' else 'Q' if period_kind == 'quartal' else 'Y'
    return f'{country}:{kind}:{period_year}:{pk}{period_index}'


def _legacy_status(eingereicht_am: Optional[str], bezahlt_am: Optional[str], fallback: str) -> str:
    if bezahlt_am:
        return 'bezahlt'
    if eingereicht_am:
        return 'eingereicht'
    return fallback


def _legacy_erledigt_am(
    eingereicht_am: Optional[str],
    bezahlt_am: Optional[str],
    legacy_status: str,
) -> Optional[str]:
    if legacy_status == 'bezahlt':
        return bezahlt_am
    if legacy_status == 'eingereicht':
        return eingereicht_am
    return bezahlt_am or eingereicht_am


def validate_filing_period(kind: str, period_kind: str, period_index: int) -> None:
    allowed_period_kinds = _VALID_PERIOD_KIND_BY_KIND.get(kind)
    if allowed_period_kinds is None:
        raise ValueError(f'kind ungueltig: {kind!r}')
    if period_kind not in allowed_period_kinds:
        allowed = ', '.join(sorted(allowed_period_kinds))
        raise ValueError(f'period_kind {period_kind!r} unzulaessig fuer kind {kind!r}. Erlaubt: {allowed}')
    ok = (
        (period_kind == 'monat' and 1 <= period_index <= 12)
        or (period_kind == 'quartal' and 1 <= period_index <= 4)
        or (period_kind == 'jahr' and period_index == 1)
    )
    if not ok:
        raise ValueError(f'period_index {period_index} unzulaessig fuer period_kind {period_kind!r}')


async def fetch_filings_for_year(db: aiosqlite.Connection, year: int) -> list[dict]:
    """Status-Zeilen, deren Periode ins Vorjahr ODER laufende Jahr faellt. Der Kalender
    iteriert die Perioden ueber mehrere Steuerjahre (z.B. Jahreserklaerung VZ 2024 ist
    2026 faellig). period_year BETWEEN year-2 AND year deckt die angezeigten Fristen ab;
    das Frontend filtert per Schluessel auf die tatsaechlich angezeigten Fristen."""
    db.row_factory = aiosqlite.Row
    rows = await (await db.execute(
        'SELECT * FROM tax_filing WHERE period_year BETWEEN ? AND ? ORDER BY period_year, period_index',
        (year - 2, year),
    )).fetchall()
    return [dict(r) for r in rows]


async def fetch_filings_by_kind(db: aiosqlite.Connection, country: str, kind: str) -> list[dict]:
    """Alle Status-Zeilen einer Steuerart ueber ALLE Jahre (kein Jahr-Fenster). Fuer
    jahresuebergreifende Sichten wie die UVA-Zahlungshistorie, die jede gemeldete Periode
    abdecken muss - sonst faellt ein bezahltes Quartal ausserhalb eines Jahr-Fensters
    faelschlich auf 'eingereicht' zurueck (verlorenes bezahlt_am)."""
    db.row_factory = aiosqlite.Row
    rows = await (await db.execute(
        'SELECT * FROM tax_filing WHERE country = ? AND kind = ? ORDER BY period_year, period_index',
        (country, kind),
    )).fetchall()
    return [dict(r) for r in rows]


async def _fetch_by_key(db: aiosqlite.Connection, key: str) -> Optional[dict]:
    db.row_factory = aiosqlite.Row
    row = await (await db.execute(
        'SELECT * FROM tax_filing WHERE idempotenz_key = ?', (key,)
    )).fetchone()
    return dict(row) if row else None


async def upsert_filing(
    db: aiosqlite.Connection,
    *,
    country: str,
    kind: str,
    period_year: int,
    period_kind: str,
    period_index: int,
    status: Optional[str] = None,
    erledigt_am: str,
    faellig_at_filing: Optional[str] = None,
    rule_version: Optional[str] = None,
    nachweis_ref: Optional[str] = None,
    note: Optional[str] = None,
) -> dict:
    """Frist als erledigt markieren oder bestehende Markierung aktualisieren. Schreibt
    audit_log: 'create' bei Neuanlage, 'update' beim Aendern."""
    if kind not in _VALID_KINDS:
        raise ValueError(f'kind ungueltig: {kind!r}')
    if period_kind not in _VALID_PERIOD_KIND:
        raise ValueError(f'period_kind ungueltig: {period_kind!r}')
    validate_filing_period(kind, period_kind, period_index)
    if status is not None and status not in _VALID_STATUS:
        raise ValueError(f'status ungueltig: {status!r}')
    key = build_idempotenz_key(country, kind, period_year, period_kind, period_index)

    # before fuer den Audit-Vorzustand. Bewusst akzeptierte Grenze (lokal-first, Einzelnutzer):
    # bei zwei GLEICHZEITIGEN Marks desselben Schluessels koennte der Verlierer ein veraltetes
    # before_json (oft null) protokollieren - die action bleibt korrekt (id-Vergleich unten) und
    # die FINANZDATEN sind immer korrekt (atomarer Upsert). Ein exakter Vorzustand unter
    # Nebenlaeufigkeit braeuchte DB-Level-Serialisierung (BEGIN IMMEDIATE), unverhaeltnismaessig
    # fuer den Einzelnutzer-lokal-Betrieb; ein solcher Race tritt hier faktisch nicht auf.
    before = await _fetch_by_key(db, key)
    effective_status = status or (before['status'] if before else _DEFAULT_STATUS_BY_KIND.get(kind, 'eingereicht'))
    eingereicht_am = before.get('eingereicht_am') if before else None
    bezahlt_am = before.get('bezahlt_am') if before else None
    if status == 'eingereicht' or (status is None and before is None and effective_status == 'eingereicht'):
        eingereicht_am = erledigt_am
    if status == 'bezahlt' or (status is None and before is None and effective_status == 'bezahlt'):
        bezahlt_am = erledigt_am
    legacy_status = _legacy_status(eingereicht_am, bezahlt_am, effective_status)
    legacy_erledigt_am = _legacy_erledigt_am(eingereicht_am, bezahlt_am, legacy_status)
    # Atomarer Upsert (kein read-then-insert-Race -> kein UNIQUE-500 bei Cross-Tab/Retry).
    # GoBD-Anker schuetzen: faellig_at_filing/rule_version werden bei Konflikt OHNE diese
    # Felder NICHT geleert (COALESCE behaelt den Bestand) - sonst wuerde z.B. ein Re-Mark
    # aus dem Cockpit (das keine Frist rechnet) den vom Kalender gesetzten Drift-Anker
    # stillschweigend wegwischen. Ein explizit mitgegebener Wert gewinnt. id/created_at
    # bleiben beim Update unangetastet (DO UPDATE setzt nur die gelisteten Spalten).
    new_id = 'tf-' + uuid.uuid4().hex[:12]
    await db.execute(
        'INSERT INTO tax_filing '
        '(id, idempotenz_key, country, kind, period_year, period_kind, period_index, '
        ' status, erledigt_am, faellig_at_filing, rule_version, nachweis_ref, note, '
        ' eingereicht_am, bezahlt_am) '
        'VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) '
        'ON CONFLICT(idempotenz_key) DO UPDATE SET '
        '  status = excluded.status, '
        '  erledigt_am = excluded.erledigt_am, '
        '  faellig_at_filing = COALESCE(excluded.faellig_at_filing, tax_filing.faellig_at_filing), '
        '  rule_version = COALESCE(excluded.rule_version, tax_filing.rule_version), '
        '  nachweis_ref = excluded.nachweis_ref, '
        '  note = excluded.note, '
        '  eingereicht_am = excluded.eingereicht_am, '
        '  bezahlt_am = excluded.bezahlt_am, '
        "  updated_at = datetime('now')",
        (new_id, key, country, kind, period_year, period_kind,
         period_index, legacy_status, legacy_erledigt_am, faellig_at_filing, rule_version,
         nachweis_ref, note, eingereicht_am, bezahlt_am),
    )

    after = await _fetch_by_key(db, key)
    assert after is not None  # gerade geschrieben
    # action aus dem TATSAECHLICHEN Ergebnis, nicht aus dem Pre-Read: behielt die Zeile die
    # neu generierte id, war es ein INSERT ('create'); sonst hat der ON-CONFLICT-Zweig eine
    # bestehende Zeile aktualisiert ('update'). Race-fest - selbst wenn zwei gleichzeitige
    # Marks denselben neuen Schluessel beide mit before=None sehen, wird der Verlierer korrekt
    # als 'update' protokolliert.
    action = 'create' if after['id'] == new_id else 'update'
    await append_audit(db, entity_type=_AUDIT_ENTITY, entity_id=key, action=action,
                       before=before, after=after)
    return after
