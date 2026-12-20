import hashlib
import itertools
import re
import uuid
from dataclasses import dataclass, field
from typing import Optional

import aiosqlite

from app.repositories.audit_repo import append_audit, gesperrter_stand, lies_felder
from app.repositories.invoice_repo import STORNO_PAAR_SQL


_CUSTOMER_SCOPE_FILTER = """
    COALESCE(c.merged_into_customer_id, '') = ''
    AND NOT (
        LOWER(TRIM(COALESCE(c.external_source, ''))) = 'vision_klassifikation'
        OR (
            LOWER(COALESCE(c.external_source, '')) NOT LIKE '%woocommerce%'
            AND LOWER(COALESCE(c.external_source, '')) NOT LIKE '%partner_seed%'
            AND LOWER(TRIM(COALESCE(c.external_source, ''))) NOT IN ('manual', 'csv_import')
            AND NOT EXISTS (
                SELECT 1
                  FROM customer_order_snapshot cos_filter
                 WHERE cos_filter.customer_id = c.id
            )
            AND EXISTS (
                SELECT 1
                  FROM vendor v_filter
                 WHERE LOWER(TRIM(v_filter.name)) = LOWER(TRIM(c.name))
            )
        )
    )
"""

_REASON_LABELS = {
    'email_exact': 'gleiche E-Mail',
    'phone_exact': 'gleiche Telefonnummer',
    'address_exact': 'gleiche Adresse',
    'name_exact': 'gleicher Name',
    'alias_exact': 'gleiches Alias',
}

_REASON_WEIGHTS = {
    'email_exact': 6,
    'phone_exact': 5,
    'address_exact': 4,
    'alias_exact': 4,
    'name_exact': 3,
}


@dataclass
class CustomerDuplicateSnapshot:
    id: str
    name: str
    display_name: Optional[str]
    email: Optional[str]
    phone: Optional[str]
    strasse: Optional[str]
    plz: Optional[str]
    ort: Optional[str]
    land: Optional[str]
    status: str
    external_source: Optional[str]
    external_id: Optional[str]
    first_order_date: Optional[str]
    last_order_date: Optional[str]
    order_count: int
    revenue_brutto: float
    testimonial_status: str
    notes: Optional[str]
    url: Optional[str]
    contact_person: Optional[str]
    ust_idnr: Optional[str]
    sha_version_override: Optional[str]
    merged_into_customer_id: Optional[str]


@dataclass
class CustomerDuplicateCandidate:
    review_key: str
    left_customer: CustomerDuplicateSnapshot
    right_customer: CustomerDuplicateSnapshot
    suggested_primary_customer_id: str
    confidence: int
    reasons: list[str] = field(default_factory=list)
    reason_labels: list[str] = field(default_factory=list)


@dataclass
class CustomerDuplicateActionResult:
    primary_customer_id: str
    secondary_customer_id: str
    decision: str


def _norm_text(value: Optional[str]) -> str:
    if value is None:
        return ''
    return re.sub(r'\s+', ' ', str(value).strip().lower())


def _norm_name(value: Optional[str]) -> str:
    text = _norm_text(value)
    if not text:
        return ''
    text = text.replace('&', ' und ')
    text = re.sub(r'[^a-z0-9äöüß]+', ' ', text)
    return re.sub(r'\s+', ' ', text).strip()


def _norm_phone(value: Optional[str]) -> str:
    digits = re.sub(r'[^0-9+]', '', value or '')
    if digits.startswith('00'):
        digits = f'+{digits[2:]}'
    return digits.lower()


def _norm_address(row: CustomerDuplicateSnapshot) -> str:
    parts = [_norm_text(row.strasse), _norm_text(row.plz), _norm_text(row.ort), _norm_text(row.land)]
    parts = [part for part in parts if part]
    if len(parts) < 2:
        return ''
    return '|'.join(parts)


def _pair_key(left_customer_id: str, right_customer_id: str) -> str:
    left, right = sorted((left_customer_id, right_customer_id))
    digest = hashlib.sha1(f'{left}:{right}'.encode('utf-8')).hexdigest()[:16]
    return f'cust_review_{digest}'


def _ordered_pair(customer_a_id: str, customer_b_id: str) -> tuple[str, str]:
    return tuple(sorted((customer_a_id, customer_b_id)))


def _has_purchase_history(row: CustomerDuplicateSnapshot) -> bool:
    return bool(
        row.order_count > 0
        or row.revenue_brutto > 0
        or row.first_order_date
        or row.last_order_date
    )


def _source_priority(source: Optional[str]) -> int:
    source_text = _norm_text(source)
    if 'woocommerce' in source_text:
        return 4
    if 'partner_seed' in source_text and 'woocommerce' in source_text:
        return 3
    if 'lexoffice' in source_text:
        return 2
    if source_text in {'manual', 'csv_import'}:
        return 1
    return 0


def _field_completeness(row: CustomerDuplicateSnapshot) -> int:
    return sum(
        1 for value in (
            row.email, row.phone, row.strasse, row.plz, row.ort, row.land,
            row.contact_person, row.ust_idnr, row.url, row.external_id,
        )
        if _norm_text(value)
    )


def _suggest_primary(left_row: CustomerDuplicateSnapshot, right_row: CustomerDuplicateSnapshot) -> str:
    def rank(row: CustomerDuplicateSnapshot) -> tuple[int, int, float, int, int, int, str]:
        return (
            1 if _has_purchase_history(row) else 0,
            _source_priority(row.external_source),
            row.revenue_brutto,
            row.order_count,
            1 if row.testimonial_status == 'received' else 0,
            _field_completeness(row),
            row.id,
        )

    return max((left_row, right_row), key=rank).id


def _candidate_allowed(left_row: CustomerDuplicateSnapshot, right_row: CustomerDuplicateSnapshot, reasons: set[str]) -> bool:
    score = sum(_REASON_WEIGHTS[reason] for reason in reasons)
    if {'email_exact', 'phone_exact', 'address_exact'} & reasons:
        return True
    if 'alias_exact' in reasons and (_has_purchase_history(left_row) or _has_purchase_history(right_row)):
        return True
    if 'name_exact' in reasons and (
        len(reasons) > 1
        or _has_purchase_history(left_row) != _has_purchase_history(right_row)
        or _source_priority(left_row.external_source) != _source_priority(right_row.external_source)
    ):
        return True
    return score >= 7


async def _fetch_customer_rows(db: aiosqlite.Connection) -> list[CustomerDuplicateSnapshot]:
    sql = f"""
        SELECT
            c.id,
            c.name,
            c.display_name,
            c.email,
            c.phone,
            c.strasse,
            c.plz,
            c.ort,
            c.land,
            c.status,
            c.external_source,
            c.external_id,
            c.first_order_date,
            COALESCE(agg.last_order_date, c.last_order_date) AS last_order_date,
            CASE
                WHEN agg.order_count IS NOT NULL THEN agg.order_count
                ELSE COALESCE(c.total_orders, 0)
            END AS order_count,
            CASE
                WHEN agg.order_count IS NOT NULL THEN COALESCE(agg.revenue_brutto, 0.0)
                ELSE COALESCE(c.total_revenue_brutto, 0.0)
            END AS revenue_brutto,
            c.testimonial_status,
            c.notes,
            c.url,
            c.contact_person,
            c.ust_idnr,
            c.sha_version_override,
            c.merged_into_customer_id
        FROM customer c
        LEFT JOIN (
            SELECT bt.customer_id,
                   SUM(CASE WHEN {STORNO_PAAR_SQL} THEN 0 ELSE 1 END) AS order_count,
                   SUM(COALESCE(bt.brutto, 0)) AS revenue_brutto,
                   MAX(CASE WHEN {STORNO_PAAR_SQL} THEN NULL ELSE bt.date END) AS last_order_date
              FROM belegtransaktion bt
             WHERE bt.type = 'income'
               AND bt.customer_id IS NOT NULL
               AND bt.is_cancelled = 0
             GROUP BY bt.customer_id
        ) agg ON agg.customer_id = c.id
        WHERE {_CUSTOMER_SCOPE_FILTER}
        ORDER BY LOWER(COALESCE(c.display_name, c.name)) ASC
    """
    async with db.execute(sql) as cur:
        rows = await cur.fetchall()
    return [
        CustomerDuplicateSnapshot(
            id=str(row['id']),
            name=str(row['name']),
            display_name=row['display_name'],
            email=row['email'],
            phone=row['phone'],
            strasse=row['strasse'],
            plz=row['plz'],
            ort=row['ort'],
            land=row['land'],
            status=str(row['status']),
            external_source=row['external_source'],
            external_id=row['external_id'],
            first_order_date=row['first_order_date'],
            last_order_date=row['last_order_date'],
            order_count=int(row['order_count'] or 0),
            revenue_brutto=float(row['revenue_brutto'] or 0),
            testimonial_status=str(row['testimonial_status'] or 'unknown'),
            notes=row['notes'],
            url=row['url'],
            contact_person=row['contact_person'],
            ust_idnr=row['ust_idnr'],
            sha_version_override=row['sha_version_override'],
            merged_into_customer_id=row['merged_into_customer_id'],
        )
        for row in rows
    ]


async def _load_aliases(db: aiosqlite.Connection) -> dict[str, set[str]]:
    async with db.execute('SELECT customer_id, alias_name FROM customer_alias') as cur:
        rows = await cur.fetchall()
    aliases: dict[str, set[str]] = {}
    for row in rows:
        key = str(row['customer_id'])
        aliases.setdefault(key, set()).add(_norm_name(row['alias_name']))
    return aliases


async def _load_review_decisions(db: aiosqlite.Connection) -> dict[tuple[str, str], dict[str, str | None]]:
    async with db.execute(
        'SELECT left_customer_id, right_customer_id, decision, winner_customer_id FROM customer_duplicate_review'
    ) as cur:
        rows = await cur.fetchall()
    return {
        _ordered_pair(str(row['left_customer_id']), str(row['right_customer_id'])): {
            'decision': row['decision'],
            'winner_customer_id': row['winner_customer_id'],
        }
        for row in rows
    }


def _add_group_pairs(groups: dict[str, list[str]], reason: str, matches: dict[tuple[str, str], set[str]]) -> None:
    for ids in groups.values():
        if len(ids) < 2:
            continue
        unique_ids = sorted(set(ids))
        for left_id, right_id in itertools.combinations(unique_ids, 2):
            matches.setdefault((left_id, right_id), set()).add(reason)


def _build_reason_groups(rows: list[CustomerDuplicateSnapshot], aliases: dict[str, set[str]]) -> dict[tuple[str, str], set[str]]:
    email_groups: dict[str, list[str]] = {}
    phone_groups: dict[str, list[str]] = {}
    name_groups: dict[str, list[str]] = {}
    address_groups: dict[str, list[str]] = {}
    alias_groups: dict[str, list[str]] = {}

    for row in rows:
        email_key = _norm_text(row.email)
        if email_key and '@' in email_key:
            email_groups.setdefault(email_key, []).append(row.id)
        phone_key = _norm_phone(row.phone)
        if len(phone_key) >= 7:
            phone_groups.setdefault(phone_key, []).append(row.id)
        name_key = _norm_name(row.display_name or row.name)
        if len(name_key) >= 4 and '@' not in name_key:
            name_groups.setdefault(name_key, []).append(row.id)
        address_key = _norm_address(row)
        if address_key:
            address_groups.setdefault(address_key, []).append(row.id)
        alias_values = {
            _norm_name(row.name),
            _norm_name(row.display_name),
            _norm_name(row.external_id),
            *aliases.get(row.id, set()),
        }
        for alias in alias_values:
            if alias and len(alias) >= 4 and '@' not in alias:
                alias_groups.setdefault(alias, []).append(row.id)

    matches: dict[tuple[str, str], set[str]] = {}
    _add_group_pairs(email_groups, 'email_exact', matches)
    _add_group_pairs(phone_groups, 'phone_exact', matches)
    _add_group_pairs(name_groups, 'name_exact', matches)
    _add_group_pairs(address_groups, 'address_exact', matches)
    _add_group_pairs(alias_groups, 'alias_exact', matches)
    return matches


async def fetch_customer_duplicate_candidates(
    db: aiosqlite.Connection,
    limit: int = 200,
) -> list[CustomerDuplicateCandidate]:
    rows = await _fetch_customer_rows(db)
    rows_by_id = {row.id: row for row in rows}
    aliases = await _load_aliases(db)
    decisions = await _load_review_decisions(db)
    matches = _build_reason_groups(rows, aliases)

    candidates: list[CustomerDuplicateCandidate] = []
    for pair, reasons in matches.items():
        decision = decisions.get(pair)
        if decision and decision.get('decision') in {'keep_separate', 'merged'}:
            continue
        left_row = rows_by_id.get(pair[0])
        right_row = rows_by_id.get(pair[1])
        if left_row is None or right_row is None:
            continue
        if not _candidate_allowed(left_row, right_row, reasons):
            continue
        suggested_primary_customer_id = _suggest_primary(left_row, right_row)
        ordered_reasons = sorted(reasons, key=lambda reason: (-_REASON_WEIGHTS[reason], reason))
        candidates.append(CustomerDuplicateCandidate(
            review_key=_pair_key(*pair),
            left_customer=left_row,
            right_customer=right_row,
            suggested_primary_customer_id=suggested_primary_customer_id,
            confidence=sum(_REASON_WEIGHTS[reason] for reason in reasons),
            reasons=ordered_reasons,
            reason_labels=[_REASON_LABELS[reason] for reason in ordered_reasons],
        ))

    candidates.sort(
        key=lambda item: (
            -item.confidence,
            0 if item.suggested_primary_customer_id == item.left_customer.id else 1,
            -(item.left_customer.order_count + item.right_customer.order_count),
            -(item.left_customer.revenue_brutto + item.right_customer.revenue_brutto),
            item.left_customer.name.lower(),
            item.right_customer.name.lower(),
        )
    )
    return candidates[:limit]


def _merge_sources(primary_source: Optional[str], secondary_source: Optional[str]) -> Optional[str]:
    values: list[str] = []
    for raw in (primary_source, secondary_source):
        for part in (_norm_text(raw).split('+') if raw else []):
            token = part.strip()
            if token and token not in values:
                values.append(token)
    return '+'.join(values) if values else None


def _coalesce_text(primary_value: Optional[str], secondary_value: Optional[str]) -> Optional[str]:
    return primary_value if _norm_text(primary_value) else secondary_value


def _min_date(first_value: Optional[str], second_value: Optional[str]) -> Optional[str]:
    values = [value for value in (first_value, second_value) if value]
    return min(values) if values else None


def _max_date(first_value: Optional[str], second_value: Optional[str]) -> Optional[str]:
    values = [value for value in (first_value, second_value) if value]
    return max(values) if values else None


async def _fetch_customer_record(db: aiosqlite.Connection, customer_id: str) -> Optional[aiosqlite.Row]:
    async with db.execute('SELECT * FROM customer WHERE id = ?', (customer_id,)) as cur:
        return await cur.fetchone()


async def _insert_customer_alias(db: aiosqlite.Connection, customer_id: str, alias_name: Optional[str], source: str = 'customer_merge') -> None:
    value = (alias_name or '').strip()
    if not value:
        return
    await db.execute(
        'INSERT OR IGNORE INTO customer_alias (id, customer_id, alias_name, source) VALUES (?, ?, ?, ?)',
        (f'calias_{uuid.uuid4().hex[:16]}', customer_id, value, source),
    )


def _merge_note(secondary_row: aiosqlite.Row, reason: Optional[str]) -> str:
    detail_parts = [
        f'Zusammengeführt aus {secondary_row["name"]}',
        f'id={secondary_row["id"]}',
    ]
    if secondary_row['email']:
        detail_parts.append(f'E-Mail={secondary_row["email"]}')
    if secondary_row['phone']:
        detail_parts.append(f'Telefon={secondary_row["phone"]}')
    if reason:
        detail_parts.append(f'Grund={reason.strip()}')
    return ' · '.join(detail_parts)


def _append_note(existing_notes: Optional[str], addition: str) -> str:
    current = (existing_notes or '').strip()
    if not current:
        return addition
    if addition in current:
        return current
    return f'{current}\n{addition}'


async def merge_customers(
    db: aiosqlite.Connection,
    primary_customer_id: str,
    secondary_customer_id: str,
    reason: Optional[str] = None,
) -> CustomerDuplicateActionResult:
    if primary_customer_id == secondary_customer_id:
        raise ValueError('Dubletten-Merge braucht zwei unterschiedliche Kunden.')

    primary_row = await _fetch_customer_record(db, primary_customer_id)
    secondary_row = await _fetch_customer_record(db, secondary_customer_id)
    if primary_row is None or secondary_row is None:
        raise ValueError('Mindestens ein Kunde wurde nicht gefunden.')
    if primary_row['merged_into_customer_id']:
        raise ValueError('Der gewählte Hauptkunde ist bereits zusammengeführt.')
    if secondary_row['merged_into_customer_id']:
        raise ValueError('Der zusammenzuführende Kunde wurde bereits zusammengeführt.')

    merged_source = _merge_sources(primary_row['external_source'], secondary_row['external_source'])
    merge_note = _merge_note(secondary_row, reason)
    primary_payload = {
        'cid': primary_customer_id,
        'display_name': _coalesce_text(primary_row['display_name'], secondary_row['display_name']),
        'email': _coalesce_text(primary_row['email'], secondary_row['email']),
        'contact_person': _coalesce_text(primary_row['contact_person'], secondary_row['contact_person']),
        'phone': _coalesce_text(primary_row['phone'], secondary_row['phone']),
        'ust_idnr': _coalesce_text(primary_row['ust_idnr'], secondary_row['ust_idnr']),
        'strasse': _coalesce_text(primary_row['strasse'], secondary_row['strasse']),
        'plz': _coalesce_text(primary_row['plz'], secondary_row['plz']),
        'ort': _coalesce_text(primary_row['ort'], secondary_row['ort']),
        'land': _coalesce_text(primary_row['land'], secondary_row['land']) or 'DE',
        'url': _coalesce_text(primary_row['url'], secondary_row['url']),
        'sha_version_override': _coalesce_text(primary_row['sha_version_override'], secondary_row['sha_version_override']),
        'external_source': merged_source,
        'first_order_date': _min_date(primary_row['first_order_date'], secondary_row['first_order_date']),
        'last_order_date': _max_date(primary_row['last_order_date'], secondary_row['last_order_date']),
        'notes': _append_note(primary_row['notes'], merge_note),
    }
    # Zusammenführen ändert Stammdaten mit Steuerwirkung (Land, USt-IdNr) und hängt Belege um:
    # alles ins audit_log (ADR-015), Vorher-Stand erst nach dem Erwerb der Schreibsperre.
    audit_grund = 'customer_merge' + (f': {reason.strip()}' if reason and reason.strip() else '')
    primary_felder = [k for k in primary_payload if k != 'cid']
    primary_vorher = await gesperrter_stand(db, 'customer', primary_customer_id, primary_felder)
    if primary_vorher is None:
        raise ValueError('Mindestens ein Kunde wurde nicht gefunden.')
    await db.execute(
        """
        UPDATE customer
           SET display_name = :display_name,
               email = :email,
               contact_person = :contact_person,
               phone = :phone,
               ust_idnr = :ust_idnr,
               strasse = :strasse,
               plz = :plz,
               ort = :ort,
               land = :land,
               url = :url,
               sha_version_override = :sha_version_override,
               external_source = :external_source,
               first_order_date = :first_order_date,
               last_order_date = :last_order_date,
               notes = :notes,
               updated_at = datetime('now')
         WHERE id = :cid
        """,
        primary_payload,
    )
    primary_nachher = await lies_felder(db, 'customer', primary_customer_id, primary_felder)
    geaendert = [k for k in primary_felder if primary_vorher.get(k) != primary_nachher.get(k)]
    if geaendert:
        await append_audit(db, entity_type='customer', entity_id=primary_customer_id,
                           action='update',
                           before={k: primary_vorher.get(k) for k in geaendert},
                           after={k: primary_nachher.get(k) for k in geaendert},
                           reason=audit_grund)

    cur = await db.execute(
        'UPDATE belegtransaktion SET customer_id = ? WHERE customer_id = ? RETURNING id',
        (primary_customer_id, secondary_customer_id),
    )
    umgehaengt = [r[0] for r in await cur.fetchall()]
    for beleg_id in umgehaengt:
        await append_audit(db, entity_type='belegtransaktion', entity_id=beleg_id,
                           action='update', before={'customer_id': secondary_customer_id},
                           after={'customer_id': primary_customer_id}, reason=audit_grund)
    await db.execute(
        'UPDATE customer_order_snapshot SET customer_id = ? WHERE customer_id = ?',
        (primary_customer_id, secondary_customer_id),
    )
    await db.execute(
        'UPDATE OR IGNORE customer_testimonial_snapshot SET customer_id = ? WHERE customer_id = ?',
        (primary_customer_id, secondary_customer_id),
    )
    await db.execute(
        'DELETE FROM customer_testimonial_snapshot WHERE customer_id = ?',
        (secondary_customer_id,),
    )
    await db.execute(
        'UPDATE OR IGNORE customer_alias SET customer_id = ? WHERE customer_id = ?',
        (primary_customer_id, secondary_customer_id),
    )
    await db.execute(
        'DELETE FROM customer_alias WHERE customer_id = ?',
        (secondary_customer_id,),
    )

    for alias in (
        primary_row['name'],
        primary_row['display_name'],
        primary_row['email'],
        secondary_row['name'],
        secondary_row['display_name'],
        secondary_row['email'],
        secondary_row['external_id'],
    ):
        await _insert_customer_alias(db, primary_customer_id, alias)

    secondary_note = _append_note(
        secondary_row['notes'],
        f'Zusammengeführt in {primary_row["name"]} (id={primary_customer_id})'
        + (f' · Grund={reason.strip()}' if reason and reason.strip() else ''),
    )
    sekundaer_felder = ['merged_into_customer_id', 'status']
    sekundaer_vorher = await gesperrter_stand(
        db, 'customer', secondary_customer_id, sekundaer_felder)
    if sekundaer_vorher is None:
        raise ValueError('Mindestens ein Kunde wurde nicht gefunden.')
    await db.execute(
        """
        UPDATE customer
           SET merged_into_customer_id = ?,
               status = 'inactive',
               notes = ?,
               updated_at = datetime('now')
         WHERE id = ?
        """,
        (primary_customer_id, secondary_note, secondary_customer_id),
    )
    await append_audit(db, entity_type='customer', entity_id=secondary_customer_id,
                       action='update', before=sekundaer_vorher,
                       after=await lies_felder(db, 'customer', secondary_customer_id,
                                               sekundaer_felder),
                       reason=audit_grund)

    left_customer_id, right_customer_id = _ordered_pair(primary_customer_id, secondary_customer_id)
    await db.execute(
        """
        INSERT INTO customer_duplicate_review
            (id, left_customer_id, right_customer_id, decision, winner_customer_id, reason, created_at, updated_at)
        VALUES
            (?, ?, ?, 'merged', ?, ?, datetime('now'), datetime('now'))
        ON CONFLICT(left_customer_id, right_customer_id) DO UPDATE SET
            decision = 'merged',
            winner_customer_id = excluded.winner_customer_id,
            reason = excluded.reason,
            updated_at = datetime('now')
        """,
        (_pair_key(left_customer_id, right_customer_id), left_customer_id, right_customer_id, primary_customer_id, (reason or '').strip() or None),
    )

    return CustomerDuplicateActionResult(
        primary_customer_id=primary_customer_id,
        secondary_customer_id=secondary_customer_id,
        decision='merged',
    )


async def dismiss_customer_duplicate(
    db: aiosqlite.Connection,
    customer_a_id: str,
    customer_b_id: str,
    reason: Optional[str] = None,
) -> CustomerDuplicateActionResult:
    if customer_a_id == customer_b_id:
        raise ValueError('Review-Entscheidungen brauchen zwei unterschiedliche Kunden.')
    left_customer_id, right_customer_id = _ordered_pair(customer_a_id, customer_b_id)
    left_row = await _fetch_customer_record(db, left_customer_id)
    right_row = await _fetch_customer_record(db, right_customer_id)
    if left_row is None or right_row is None:
        raise ValueError('Mindestens ein Kunde wurde nicht gefunden.')

    await db.execute(
        """
        INSERT INTO customer_duplicate_review
            (id, left_customer_id, right_customer_id, decision, winner_customer_id, reason, created_at, updated_at)
        VALUES
            (?, ?, ?, 'keep_separate', NULL, ?, datetime('now'), datetime('now'))
        ON CONFLICT(left_customer_id, right_customer_id) DO UPDATE SET
            decision = 'keep_separate',
            winner_customer_id = NULL,
            reason = excluded.reason,
            updated_at = datetime('now')
        """,
        (_pair_key(left_customer_id, right_customer_id), left_customer_id, right_customer_id, (reason or '').strip() or None),
    )

    return CustomerDuplicateActionResult(
        primary_customer_id=left_customer_id,
        secondary_customer_id=right_customer_id,
        decision='keep_separate',
    )
