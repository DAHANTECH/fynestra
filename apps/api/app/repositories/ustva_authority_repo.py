from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from typing import Any

import aiosqlite

from app.repositories.audit_repo import append_audit


_AUTHORITY_FIELDS = (
    'kz81_base',
    'kz81_tax',
    'kz37_summe_ust',
    'kz66_vorsteuer',
    'kz61',
    'kz67',
    'kz83_zahllast',
    'kz43_base',
    'kz89_base',
    'kz89_tax',
    'kz84_base',
    'kz84_tax',
    'kz45_base',
    'kz60_base',
    'kz62_vorsteuer',
)


@dataclass
class UstvaAuthority:
    period_label: str
    period_year: int
    period_kind: str
    period_month: int | None
    period_quarter: int | None
    period_start: str
    period_end: str
    source_kind: str
    finality: str
    source_label: str
    source_file: str
    source_sha256: str
    filed_at: str | None
    confidence: str
    owner_verified: bool
    kz81_base: float | None
    kz81_tax: float | None
    kz37_summe_ust: float | None
    kz66_vorsteuer: float | None
    kz61: float | None
    kz67: float | None
    kz83_zahllast: float | None
    kz43_base: float | None
    kz89_base: float | None
    kz89_tax: float | None
    kz84_base: float | None
    kz84_tax: float | None
    kz45_base: float | None
    kz60_base: float | None
    kz62_vorsteuer: float | None
    provenance: dict[str, Any]

    def to_response(self) -> dict[str, Any]:
        data = asdict(self)
        data['source'] = data.pop('source_kind')
        return data


async def _table_exists(db: aiosqlite.Connection, table: str) -> bool:
    row = await (await db.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table,),
    )).fetchone()
    return row is not None


def _money(value: Any) -> float | None:
    if value is None:
        return None
    return round(float(value), 2)


def _authority_from_row(row: aiosqlite.Row) -> UstvaAuthority:
    provenance_raw = str(row['provenance_json'] or '{}')
    try:
        provenance = json.loads(provenance_raw)
    except json.JSONDecodeError:
        provenance = {'parse_warning': 'provenance_json invalid', 'raw': provenance_raw}

    values = {field: _money(row[field]) for field in _AUTHORITY_FIELDS}
    return UstvaAuthority(
        period_label=str(row['period_label']),
        period_year=int(row['period_year']),
        period_kind=str(row['period_kind']),
        period_month=int(row['period_month']) if row['period_month'] is not None else None,
        period_quarter=int(row['period_quarter']) if row['period_quarter'] is not None else None,
        period_start=str(row['period_start']),
        period_end=str(row['period_end']),
        source_kind=str(row['source_kind']),
        finality=str(row['finality']),
        source_label=str(row['source_label']),
        source_file=str(row['source_file']),
        source_sha256=str(row['source_sha256']),
        filed_at=str(row['filed_at']) if row['filed_at'] else None,
        confidence=str(row['confidence']),
        owner_verified=bool(row['owner_verified']),
        provenance=provenance,
        **values,
    )


async def fetch_ustva_authority(
    db: aiosqlite.Connection,
    period_label: str,
    include_covering_quarter: bool = False,
) -> UstvaAuthority | None:
    """Eingereichte UStVA für genau period_label.

    Mit include_covering_quarter findet ein Monat ('2026-01') auch den Quartalsdatensatz, der
    ihn enthält ('2026-Q1'), wenn für den Monat selbst nichts eingereicht ist. Der Treffer
    behält period_label = '2026-Q1', damit der Aufrufer Quartalswerte nicht als Monatswerte
    ausgibt. Gesucht wird über das Quartals-LABEL, nicht über period_quarter: Monatszeilen
    tragen ebenfalls period_quarter und dürfen nie als Quartalsmeldung gelten.
    """
    if not await _table_exists(db, 'ustva_authority'):
        return None

    labels = [period_label]
    month_match = re.fullmatch(r'(\d{4})-(\d{2})', period_label)
    if include_covering_quarter and month_match:
        labels.append(f'{month_match.group(1)}-Q{(int(month_match.group(2)) - 1) // 3 + 1}')

    row = await (await db.execute(
        f"""
        SELECT *
        FROM ustva_authority
        WHERE period_label IN ({', '.join('?' for _ in labels)})
          AND source_kind = 'ustva_filed'
          AND finality = 'final'
          AND kz83_zahllast IS NOT NULL
        ORDER BY
          CASE WHEN period_label = ? THEN 0 ELSE 1 END,
          CASE confidence WHEN 'high' THEN 0 WHEN 'medium' THEN 1 ELSE 2 END,
          imported_at DESC
        LIMIT 1
        """,
        (*labels, period_label),
    )).fetchone()
    if row is None:
        return None
    return _authority_from_row(row)


async def fetch_ustva_authority_periods(db: aiosqlite.Connection) -> list[UstvaAuthority]:
    if not await _table_exists(db, 'ustva_authority'):
        return []

    # Pro period_label genau EINE Zeile, nach demselben Ranking wie fetch_ustva_authority
    # (confidence, dann imported_at). Sonst koennte bei mehreren finalen Importen einer
    # Periode die Kachel einen anderen (z.B. niedriger-confidence) KZ83-Wert zeigen als
    # die Detail-Ansicht - eine zweite Wahrheit fuer denselben Steuerwert.
    rows = await (await db.execute(
        """
        SELECT * FROM (
          SELECT *, ROW_NUMBER() OVER (
            PARTITION BY period_label
            ORDER BY CASE confidence WHEN 'high' THEN 0 WHEN 'medium' THEN 1 ELSE 2 END,
                     imported_at DESC
          ) AS _rn
          FROM ustva_authority
          WHERE source_kind = 'ustva_filed'
            AND finality = 'final'
            AND kz83_zahllast IS NOT NULL
        )
        WHERE _rn = 1
        ORDER BY period_year DESC, COALESCE(period_quarter, 0) DESC, COALESCE(period_month, 0) DESC
        """
    )).fetchall()
    return [_authority_from_row(row) for row in rows]


def _value(value: float | None) -> float:
    return round(float(value or 0.0), 2)


def _optional_value(value: float | None) -> float | None:
    if value is None:
        return None
    return round(float(value), 2)


def build_authority_output_overlay(
    live_output: dict[str, Any],
    authority: UstvaAuthority,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Overlay eingereichte UStVA-KZ auf den Live-Output, ohne die Live-Rechnung zu aendern."""
    authority_output = dict(live_output)
    # Die Live-Aufschlüsselung je Kennzahl (ELSTER-Export) gehört nicht zur eingereichten Meldung.
    authority_output.pop('ustva_kennzahlen', None)
    deduction_values = [
        value
        for value in (
            authority.kz66_vorsteuer,
            authority.kz61,
            authority.kz67,
            authority.kz62_vorsteuer,
        )
        if value is not None
    ]
    total_deductions = round(sum(float(value) for value in deduction_values), 2)
    authority_output.update({
        'ausgangs_ust': _value(authority.kz37_summe_ust),
        'vorsteuer': round(total_deductions, 2),
        'vorsteuer_kz66': _value(authority.kz66_vorsteuer),
        'vorsteuer_kz61': _optional_value(authority.kz61),
        'vorsteuer_kz67': _optional_value(authority.kz67),
        'vorsteuer_kz62': _optional_value(authority.kz62_vorsteuer),
        'ust_zahllast': _value(authority.kz83_zahllast),
        'ust_noch_offen': round(_value(authority.kz83_zahllast) - _value(live_output.get('ust_bereits_bezahlt')), 2),
        'authority_kz': {
            field: getattr(authority, field)
            for field in _AUTHORITY_FIELDS
            if getattr(authority, field) is not None
        },
        'truth_source': 'ustva_authority',
        'truth_label': 'eingereicht/final',
    })

    live_snapshot = {
        'ausgangs_ust': _value(live_output.get('ausgangs_ust')),
        'vorsteuer': _value(live_output.get('vorsteuer')),
        'ust_zahllast': _value(live_output.get('ust_zahllast')),
        'source': 'tax_report_repo',
        'label': 'vorlaeufig - nicht gegen Meldung abgestimmt',
    }
    authority_snapshot = {
        'ausgangs_ust': _value(authority.kz37_summe_ust),
        'vorsteuer': round(total_deductions, 2),
        'ust_zahllast': _value(authority.kz83_zahllast),
        'source': 'ustva_authority',
        'label': 'eingereicht/final',
    }
    deltas = {
        key: round(authority_snapshot[key] - live_snapshot[key], 2)
        for key in ('ausgangs_ust', 'vorsteuer', 'ust_zahllast')
    }
    comparison = {
        'live': live_snapshot,
        'authority': authority_snapshot,
        'delta_authority_minus_live': deltas,
    }
    return authority_output, comparison


# ---------------------------------------------------------------------------
# ELSTER-Übertragungsprotokoll an der Meldung (Migration 101, Teilauftrag 1)
# ---------------------------------------------------------------------------

_AUDIT_ENTITY = 'ustva_authority'


def period_label_für(period_year: int, period_kind: str, period_index: int) -> str:
    """tax_filing-Periode ('monat'/'quartal') -> ustva_authority.period_label."""
    if period_kind == 'monat':
        return f'{period_year:04d}-{period_index:02d}'
    return f'{period_year:04d}-Q{period_index}'


async def _row_by_id(db: aiosqlite.Connection, row_id: str) -> dict[str, Any] | None:
    db.row_factory = aiosqlite.Row
    row = await (await db.execute('SELECT * FROM ustva_authority WHERE id = ?', (row_id,))).fetchone()
    return dict(row) if row else None


async def fetch_sollfassung_meldung(db: aiosqlite.Connection, period_label: str) -> dict[str, Any] | None:
    """Jüngste eingereichte Meldung des Zeitraums, zu der noch kein Transferticket vorliegt."""
    db.row_factory = aiosqlite.Row
    row = await (await db.execute(
        """
        SELECT * FROM ustva_authority
        WHERE period_label = ? AND source_kind = 'ustva_filed' AND finality = 'final'
          AND transferticket IS NULL
        ORDER BY imported_at DESC, rowid DESC
        LIMIT 1
        """,
        (period_label,),
    )).fetchone()
    return dict(row) if row else None


async def fetch_meldung_mit_protokoll(
    db: aiosqlite.Connection, *, sha256: str | None = None, transferticket: str | None = None,
) -> dict[str, Any] | None:
    """Bereits übernommenes Protokoll (gleiche Prüfsumme oder gleiches Transferticket)."""
    db.row_factory = aiosqlite.Row
    row = await (await db.execute(
        'SELECT * FROM ustva_authority WHERE (protokoll_sha256 = ? OR transferticket = ?) '
        'ORDER BY eingang_server_at DESC LIMIT 1',
        (sha256, transferticket),
    )).fetchone()
    return dict(row) if row else None


async def fetch_protokoll_meldung(db: aiosqlite.Connection, period_label: str) -> dict[str, Any] | None:
    """Die Meldung mit dem jüngsten übernommenen Protokoll des Zeitraums."""
    db.row_factory = aiosqlite.Row
    row = await (await db.execute(
        'SELECT * FROM ustva_authority WHERE period_label = ? AND transferticket IS NOT NULL '
        'ORDER BY eingang_server_at DESC, rowid DESC LIMIT 1',
        (period_label,),
    )).fetchone()
    return dict(row) if row else None


async def protokoll_an_meldung(
    db: aiosqlite.Connection,
    row_id: str,
    *,
    transferticket: str,
    eingang_server_at: str,
    protokoll_link: str | None,
    protokoll_sha256: str,
) -> dict[str, Any] | None:
    """Trägt Ticket, Eingang, Link und Prüfsumme an eine vorhandene Meldung (Sollfassung aus
    ustva_authority); filed_at wird das Datum aus "Eingang auf Server".

    Nur an eine Meldung ohne Ticket: hat ein gleichzeitiger Upload sie schon belegt, bleibt sie
    unverändert und das Ergebnis ist None."""
    before = await _row_by_id(db, row_id)
    cursor = await db.execute(
        'UPDATE ustva_authority SET transferticket = ?, eingang_server_at = ?, protokoll_link = ?, '
        "protokoll_sha256 = ?, filed_at = ?, updated_at = datetime('now') "
        'WHERE id = ? AND transferticket IS NULL',
        (transferticket, eingang_server_at, protokoll_link, protokoll_sha256,
         eingang_server_at[:10], row_id),
    )
    if cursor.rowcount == 0:
        return None
    after = await _row_by_id(db, row_id)
    assert after is not None
    await append_audit(db, entity_type=_AUDIT_ENTITY, entity_id=row_id, action='update',
                       before=before, after=after, reason='ELSTER-Übertragungsprotokoll übernommen')
    return after


async def meldung_aus_protokoll_anlegen(
    db: aiosqlite.Connection,
    *,
    period_year: int,
    period_kind: str,
    period_index: int,
    spalten: dict[str, float],
    provenance: dict[str, Any],
    source_file: str,
    protokoll_sha256: str,
    transferticket: str,
    eingang_server_at: str,
    protokoll_link: str | None,
) -> dict[str, Any] | None:
    """Neue Meldungszeile, wenn das Protokoll einer XML-Momentaufnahme entspricht. None, wenn
    ein gleichzeitiger Upload desselben Protokolls die Zeile schon angelegt hat."""
    label = period_label_für(period_year, period_kind, period_index)
    if period_kind == 'monat':
        month, quarter = period_index, (period_index - 1) // 3 + 1
        start_month, months = period_index, 1
    else:
        month, quarter = None, period_index
        start_month, months = (period_index - 1) * 3 + 1, 3
    end_month = start_month + months
    period_start = f'{period_year:04d}-{start_month:02d}-01'
    period_end = (f'{period_year + 1:04d}-{end_month - 12:02d}-01' if end_month > 12
                  else f'{period_year:04d}-{end_month:02d}-01')
    row_id = f'ustva-authority-{label}-elster-{transferticket}'
    werte = {field: spalten.get(field) for field in _AUTHORITY_FIELDS}
    columns = [
        'id', 'period_label', 'period_year', 'period_kind', 'period_month', 'period_quarter',
        'period_start', 'period_end', 'source_kind', 'finality', 'source_label', 'source_file',
        'source_sha256', 'filed_at', 'confidence', 'owner_verified', *_AUTHORITY_FIELDS,
        'provenance_json', 'transferticket', 'eingang_server_at', 'protokoll_link', 'protokoll_sha256',
    ]
    values = [
        row_id, label, period_year, 'month' if period_kind == 'monat' else 'quarter', month, quarter,
        period_start, period_end, 'ustva_filed', 'final', 'ELSTER-Übertragungsprotokoll (FYNESTRA-XML)',
        source_file, protokoll_sha256, eingang_server_at[:10], 'high', 0, *werte.values(),
        json.dumps(provenance, ensure_ascii=False, sort_keys=True),
        transferticket, eingang_server_at, protokoll_link, protokoll_sha256,
    ]
    cursor = await db.execute(
        f"INSERT OR IGNORE INTO ustva_authority ({', '.join(columns)}) "
        f"VALUES ({', '.join('?' for _ in columns)})",
        values,
    )
    if cursor.rowcount == 0:
        return None
    after = await _row_by_id(db, row_id)
    assert after is not None
    await append_audit(db, entity_type=_AUDIT_ENTITY, entity_id=row_id, action='create',
                       before=None, after=after, reason='ELSTER-Übertragungsprotokoll übernommen')
    return after


async def protokoll_link_setzen(db: aiosqlite.Connection, row_id: str, protokoll_link: str) -> dict[str, Any]:
    """Holt den Drive-Link nach, wenn Drive die Datei-ID erst nach dem Upload vergeben hat."""
    before = await _row_by_id(db, row_id)
    await db.execute(
        "UPDATE ustva_authority SET protokoll_link = ?, updated_at = datetime('now') "
        'WHERE id = ? AND protokoll_link IS NULL',
        (protokoll_link, row_id),
    )
    after = await _row_by_id(db, row_id)
    assert after is not None
    if before != after:
        await append_audit(db, entity_type=_AUDIT_ENTITY, entity_id=row_id, action='update',
                           before=before, after=after, reason='Drive-Link des Protokolls nachgeholt')
    return after
