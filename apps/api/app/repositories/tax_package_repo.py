"""Steuerpaket-Laeufe: Workflow-Metadaten, keine Steuerwert-Wahrheit.

Die Steuerwerte werden weiterhin aus tax_report_repo berechnet. Dieses Repo speichert
nur, dass fuer einen Pakettyp/Zeitraum ein Paket vorbereitet/eingereicht/bezahlt wurde.
"""
from __future__ import annotations

from dataclasses import dataclass
import uuid
from typing import Optional

import aiosqlite

from app.repositories.audit_repo import append_audit

_AUDIT_ENTITY = 'tax_package_run'
_VALID_TYPES = ('de_paket', 'de_ustva', 'at_uva', 'oss', 'jahresabschluss')
_VALID_STATUS = ('prepared', 'submitted', 'paid')
_STATUS_RANK = {'prepared': 1, 'submitted': 2, 'paid': 3}
_VALID_PERIOD_KIND = ('monat', 'quartal', 'jahr')
_ALLOWED_PERIOD_KINDS = {
    'de_paket': ('monat', 'quartal'),
    'de_ustva': ('monat', 'quartal'),
    'at_uva': ('quartal',),
    'oss': ('quartal',),
    'jahresabschluss': ('jahr',),
}
_COUNTRY_BY_TYPE = {
    'de_paket': 'DE',
    'de_ustva': 'DE',
    'at_uva': 'AT',
    'oss': 'EU',
    'jahresabschluss': 'DE',
}


@dataclass(frozen=True)
class VorsteuerKontierungsentscheidungApplyResult:
    vendor_id: str
    vendor_name: str
    previous_category_id: Optional[str]
    previous_category_name: Optional[str]
    category_id: str
    category_name: str
    datev_konto: str
    datev_konto_name: str
    updated: bool
    note: str


@dataclass(frozen=True)
class VorsteuerKontierungsziel:
    category_id: str
    category_name: str
    cost_type: str
    datev_konto: str
    datev_konto_name: str


def build_package_key(package_type: str, period_year: int, period_kind: str, period_index: int) -> str:
    pk = 'M' if period_kind == 'monat' else 'Q' if period_kind == 'quartal' else 'Y'
    return f'{package_type}:{period_year}:{pk}{period_index}'


def validate_package_period(package_type: str, period_kind: str, period_index: int) -> None:
    if package_type not in _VALID_TYPES:
        raise ValueError(f'package_type ungueltig: {package_type!r}')
    if period_kind not in _VALID_PERIOD_KIND:
        raise ValueError(f'period_kind ungueltig: {period_kind!r}')
    allowed = _ALLOWED_PERIOD_KINDS[package_type]
    if period_kind not in allowed:
        joined = ', '.join(allowed)
        raise ValueError(f'{package_type} erlaubt period_kind {period_kind!r} nicht (erlaubt: {joined})')
    ok = (
        (period_kind == 'monat' and 1 <= period_index <= 12)
        or (period_kind == 'quartal' and 1 <= period_index <= 4)
        or (period_kind == 'jahr' and period_index == 1)
    )
    if not ok:
        raise ValueError(f'period_index {period_index} unzulaessig fuer {period_kind!r}')


async def _fetch_by_key(db: aiosqlite.Connection, key: str) -> Optional[dict]:
    db.row_factory = aiosqlite.Row
    row = await (await db.execute(
        'SELECT * FROM tax_package_run WHERE package_key = ?',
        (key,),
    )).fetchone()
    return dict(row) if row else None


async def fetch_package_runs_for_year(db: aiosqlite.Connection, year: int) -> list[dict]:
    db.row_factory = aiosqlite.Row
    rows = await (await db.execute(
        'SELECT * FROM tax_package_run WHERE period_year = ? ORDER BY period_year, period_kind, period_index, package_type',
        (year,),
    )).fetchall()
    return [dict(r) for r in rows]


async def upsert_package_run(
    db: aiosqlite.Connection,
    *,
    package_type: str,
    period_year: int,
    period_kind: str,
    period_index: int,
    status: str,
    package_ref: Optional[str] = None,
    protocol_ref: Optional[str] = None,
    note: Optional[str] = None,
    submitted_at_override: Optional[str] = None,
) -> dict:
    if status not in _VALID_STATUS:
        raise ValueError(f'status ungueltig: {status!r}')
    validate_package_period(package_type, period_kind, period_index)

    key = build_package_key(package_type, period_year, period_kind, period_index)
    before = await _fetch_by_key(db, key)
    new_id = 'tpr-' + uuid.uuid4().hex[:12]
    country = _COUNTRY_BY_TYPE[package_type]
    effective_status = status
    if before and _STATUS_RANK[before['status']] > _STATUS_RANK[status]:
        effective_status = before['status']

    prepared_at = before.get('prepared_at') if before else None
    submitted_at = before.get('submitted_at') if before else None
    paid_at = before.get('paid_at') if before else None
    now = _now_sql()
    if status == 'prepared' and prepared_at is None:
        prepared_at = now
    if status == 'submitted' and submitted_at is None:
        # Einreichdatum ist unveraenderlich: Override gilt nur bei Erst-Einreichung.
        # Bei Re-Submission bleibt das urspruengliche Datum (submitted_at != None).
        prepared_at = prepared_at or now
        submitted_at = submitted_at_override or now
    if status == 'paid':
        prepared_at = prepared_at or now
        submitted_at = submitted_at or now
        paid_at = paid_at or now

    await db.execute(
        'INSERT INTO tax_package_run '
        '(id, package_key, package_type, country, period_year, period_kind, period_index, '
        ' status, prepared_at, submitted_at, paid_at, package_ref, protocol_ref, note) '
        'VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) '
        'ON CONFLICT(package_key) DO UPDATE SET '
        '  status = CASE '
        "    WHEN tax_package_run.status = 'paid' THEN 'paid' "
        "    WHEN tax_package_run.status = 'submitted' AND excluded.status = 'prepared' THEN 'submitted' "
        '    ELSE excluded.status '
        '  END, '
        '  prepared_at = COALESCE(tax_package_run.prepared_at, excluded.prepared_at), '
        '  submitted_at = COALESCE(tax_package_run.submitted_at, excluded.submitted_at), '
        '  paid_at = COALESCE(tax_package_run.paid_at, excluded.paid_at), '
        '  package_ref = COALESCE(excluded.package_ref, tax_package_run.package_ref), '
        '  protocol_ref = COALESCE(excluded.protocol_ref, tax_package_run.protocol_ref), '
        '  note = COALESCE(excluded.note, tax_package_run.note), '
        "  updated_at = datetime('now')",
        (
            new_id, key, package_type, country, period_year, period_kind, period_index,
            effective_status, prepared_at, submitted_at, paid_at, package_ref, protocol_ref, note,
        ),
    )
    after = await _fetch_by_key(db, key)
    assert after is not None
    action = 'create' if after['id'] == new_id else 'update'
    await append_audit(db, entity_type=_AUDIT_ENTITY, entity_id=key, action=action, before=before, after=after)
    return after


async def delete_package_run(
    db: aiosqlite.Connection,
    *,
    package_type: str,
    period_year: int,
    period_kind: str,
    period_index: int,
) -> bool:
    """Loescht einen Paket-Lauf vollstaendig (Status-Reset).

    Da `upsert_package_run` ratchet-only ist (Status kann nie zurueck, submitted_at ist
    unveraenderlich), ist das Loeschen der einzige Weg, eine versehentliche/falsche
    Einreich-Markierung zurueckzunehmen. Der naechste Lauf legt den Eintrag neu an.
    Gibt True zurueck, wenn ein Eintrag entfernt wurde, sonst False.
    """
    validate_package_period(package_type, period_kind, period_index)
    key = build_package_key(package_type, period_year, period_kind, period_index)
    before = await _fetch_by_key(db, key)
    if before is None:
        return False
    # rowcount bindet das Audit an die TATSAECHLICHE Loeschung: bei zwei parallelen
    # Ruecknahmen (Doppelklick) loescht nur eine wirklich eine Zeile; die andere matcht
    # 0 Zeilen -> kein Tombstone-Audit, Rueckgabe False (Endpoint -> 404), kein Doppel-Log.
    cursor = await db.execute('DELETE FROM tax_package_run WHERE package_key = ?', (key,))
    if cursor.rowcount == 0:
        return False
    # 'tombstone' = erlaubte Audit-Action fuer eine Loeschung (audit_log CHECK laesst
    # kein 'delete' zu); protokolliert die Ruecknahme lueckenlos mit before-Stand.
    await append_audit(db, entity_type=_AUDIT_ENTITY, entity_id=key, action='tombstone', before=before, after=None)
    return True


async def _fetch_vendor_category(db: aiosqlite.Connection, vendor_id: str) -> Optional[dict]:
    db.row_factory = aiosqlite.Row
    row = await (await db.execute(
        """
        SELECT v.id, v.name, v.category_id, c.name AS category_name
        FROM vendor v
        LEFT JOIN category c ON c.id = v.category_id
        WHERE v.id = ?
        """,
        (vendor_id,),
    )).fetchone()
    return dict(row) if row else None


async def _fetch_skr04_category_mapping(db: aiosqlite.Connection, category_id: str) -> Optional[dict]:
    db.row_factory = aiosqlite.Row
    row = await (await db.execute(
        """
        SELECT c.id AS category_id,
               c.name AS category_name,
               c.cost_type AS cost_type,
               a.account_number AS datev_konto,
               a.name AS datev_konto_name,
               cam.ustva_kz AS ustva_kz
        FROM category c
        JOIN category_account_map cam
          ON cam.category_id = c.id
         AND cam.is_default = 1
         AND cam.ustva_kz IS NOT NULL
        JOIN account a
          ON a.id = cam.account_id
         AND a.skr_variant = 'SKR04'
         AND a.is_active = 1
        WHERE c.id = ?
          AND c.cost_type IN ('BETRIEBSAUSG', 'GEMISCHT')
        """,
        (category_id,),
    )).fetchone()
    return dict(row) if row else None


async def fetch_vorsteuer_kontierungsziele(db: aiosqlite.Connection) -> list[VorsteuerKontierungsziel]:
    """Liefert nur bestehende Zielkategorien mit aktivem Default-SKR04-Mapping.

    Die Liste ist eine UI-Auswahlhilfe. Sie erzeugt keine Konten, BU-Schluessel
    oder Steuer-KZ und bleibt damit dieselbe Quelle, die der Apply-Pfad validiert.
    """
    db.row_factory = aiosqlite.Row
    rows = await (await db.execute(
        """
        SELECT c.id AS category_id,
               c.name AS category_name,
               c.cost_type AS cost_type,
               a.account_number AS datev_konto,
               a.name AS datev_konto_name
        FROM category c
        JOIN category_account_map cam
          ON cam.category_id = c.id
         AND cam.is_default = 1
         AND cam.ustva_kz IS NOT NULL
        JOIN account a
          ON a.id = cam.account_id
         AND a.skr_variant = 'SKR04'
         AND a.is_active = 1
        WHERE c.cost_type IN ('BETRIEBSAUSG', 'GEMISCHT')
        ORDER BY c.sort_order, c.name
        """
    )).fetchall()
    return [
        VorsteuerKontierungsziel(
            category_id=str(row['category_id']),
            category_name=str(row['category_name']),
            cost_type=str(row['cost_type']),
            datev_konto=str(row['datev_konto']),
            datev_konto_name=str(row['datev_konto_name']),
        )
        for row in rows
    ]


async def apply_vorsteuer_kontierungsentscheidung(
    db: aiosqlite.Connection,
    *,
    vendor_id: str,
    category_id: str,
    expected_datev_konto: str,
    expected_previous_category_id: Optional[str],
    confirmed: bool,
    reason: Optional[str] = None,
) -> VorsteuerKontierungsentscheidungApplyResult:
    """Setzt fuer genau einen Lieferanten die Kategorie aus einer bestaetigten
    Steuerpaket-Entscheidung. Konto/BU/Steuer-KZ werden nicht geschrieben, sondern
    nur das bestehende Default-SKR04-Mapping der Zielkategorie validiert."""
    if not confirmed:
        raise ValueError('Kontierungsentscheidung muss explizit bestaetigt werden.')
    vendor_id = vendor_id.strip()
    category_id = category_id.strip()
    expected_datev_konto = expected_datev_konto.strip()
    expected_previous_category_id = (
        expected_previous_category_id.strip()
        if expected_previous_category_id and expected_previous_category_id.strip()
        else None
    )
    if not vendor_id:
        raise ValueError('Lieferant fehlt.')
    if not category_id:
        raise ValueError('Kategorie fehlt.')
    if not expected_datev_konto:
        raise ValueError('Erwartetes SKR04-Konto fehlt.')

    await db.execute('BEGIN IMMEDIATE')
    before = await _fetch_vendor_category(db, vendor_id)
    if before is None:
        raise ValueError('Lieferant nicht gefunden.')
    if before['category_id'] != expected_previous_category_id:
        raise ValueError('Lieferanten-Kategorie hat sich seit der Vorschau geaendert. Bitte Steuerpaket neu laden.')

    mapping = await _fetch_skr04_category_mapping(db, category_id)
    if mapping is None:
        raise ValueError('Zielkategorie hat kein aktives Default-SKR04-Mapping.')
    if mapping['datev_konto'] != expected_datev_konto:
        raise ValueError('Zielkategorie passt nicht mehr zum ausgewaehlten SKR04-Konto.')

    before_audit = {
        'id': before['id'],
        'name': before['name'],
        'category_id': before['category_id'],
        'category_name': before['category_name'],
    }
    after_audit = {
        'id': before['id'],
        'name': before['name'],
        'category_id': mapping['category_id'],
        'category_name': mapping['category_name'],
    }
    updated = before['category_id'] != category_id
    if updated:
        await db.execute(
            "UPDATE vendor SET category_id = ?, updated_at = datetime('now') WHERE id = ?",
            (category_id, vendor_id),
        )
        await append_audit(
            db,
            entity_type='vendor',
            entity_id=vendor_id,
            action='update',
            before=before_audit,
            after=after_audit,
            reason=(
                (reason.strip()[:500] + ' - ') if reason and reason.strip() else ''
            ) + 'Steuerpaket-Kontierungsentscheidung bestaetigt. Nur vendor.category_id gesetzt; keine Konto-, BU-Schluessel- oder Steuer-KZ-Erzeugung.',
        )

    return VorsteuerKontierungsentscheidungApplyResult(
        vendor_id=vendor_id,
        vendor_name=str(before['name']),
        previous_category_id=before['category_id'],
        previous_category_name=before['category_name'],
        category_id=str(mapping['category_id']),
        category_name=str(mapping['category_name']),
        datev_konto=str(mapping['datev_konto']),
        datev_konto_name=str(mapping['datev_konto_name']),
        updated=updated,
        note='Kontierungsentscheidung wurde angewendet.' if updated else 'Kontierungsentscheidung war bereits angewendet.',
    )


def _now_sql() -> str:
    # SQLite setzt created_at; fuer Statuszeitpunkte brauchen wir denselben UTC-String.
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()
