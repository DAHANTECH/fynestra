"""
Customer-Repository: Liest Kunden-Daten aus fynestra_v2.db.

Aggregat-Strategie:
  stored-Felder total_revenue_* sind 0 (nicht befuellt).
  Live-Aggregat aus belegtransaktion (type='income') - analog zu
  vendor_repo.ist_jahr aus expense.
  Jahresfilter optional - ohne Jahr = all-time Aggregat.
"""
import aiosqlite
from typing import List, Optional, Any
from dataclasses import dataclass, field
import hashlib
import json
import re
import uuid
from app.core.operator_rules import rule_list, rule_strings
from app.repositories.audit_repo import append_audit, gesperrter_stand, lies_felder
from app.repositories.invoice_repo import STORNO_PAAR_SQL


VALID_CUSTOMER_STATUS = {'active', 'inactive', 'blocked'}
VALID_TESTIMONIAL_STATUS = {'unknown', 'requested', 'received', 'not_requested'}
VALID_SHA_VERSIONS = {'V1', 'V2', 'V3', 'V4', 'V5'}


@dataclass
class CustomerOrderResult:
    id: str
    external_order_id: Optional[str]
    order_number: Optional[str]
    date: Optional[str]
    status: Optional[str]
    paid: bool
    products: list[str]
    total_brutto: float
    currency: str
    product_version: Optional[str] = None


@dataclass
class CustomerTestimonialAnswerResult:
    question: str
    answer: str
    type: str


@dataclass
class CustomerTestimonialResult:
    id: str
    source: str
    external_response_id: str
    form_id: str
    form_title: Optional[str]
    submitted_at: Optional[str]
    respondent_name: Optional[str]
    rating: Optional[float]
    summary_text: Optional[str]
    answers: list[CustomerTestimonialAnswerResult] = field(default_factory=list)


@dataclass
class CustomerReviewHistoryEntryResult:
    id: str
    happened_at: str
    kind: str
    action: str
    detail: str
    reason: Optional[str] = None
    source: Optional[str] = None


@dataclass
class CustomerResult:
    id: str
    name: str
    display_name: Optional[str]
    email: Optional[str]
    merged_into_customer_id: Optional[str]
    external_source: Optional[str]
    external_id: Optional[str]
    contact_person: Optional[str]
    phone: Optional[str]
    ust_idnr: Optional[str]
    strasse: Optional[str]
    plz: Optional[str]
    ort: Optional[str]
    land: Optional[str]
    status: str
    testimonial_status: str
    notes: Optional[str]
    url: Optional[str]
    first_order_date: Optional[str]
    # Live-Aggregat aus belegtransaktion (type='income')
    order_count: int
    revenue_netto: float
    revenue_brutto: float
    last_order_date: Optional[str]
    products: list[str] = field(default_factory=list)
    product_types: dict[str, str] = field(default_factory=dict)
    sha_version: Optional[str] = None
    sha_version_auto: Optional[str] = None
    sha_version_override: Optional[str] = None
    order_history: list[CustomerOrderResult] = field(default_factory=list)
    testimonials: list[CustomerTestimonialResult] = field(default_factory=list)
    review_history: list[CustomerReviewHistoryEntryResult] = field(default_factory=list)


@dataclass
class CustomerImportResult:
    created: int = 0
    updated: int = 0
    skipped: int = 0
    errors: list[str] = field(default_factory=list)


_SELECT_SQL = """
    SELECT
        c.id,
        COALESCE(c.display_name, c.name) AS name,
        c.display_name,
        c.email,
        c.merged_into_customer_id,
        c.external_source,
        c.external_id,
        c.contact_person,
        c.phone,
        c.ust_idnr,
        c.strasse,
        c.plz,
        c.ort,
        c.land,
        c.status,
        c.testimonial_status,
        c.notes,
        c.url,
        c.sha_version_override,
        c.first_order_date,
        CASE
            WHEN agg.order_count IS NOT NULL THEN agg.order_count
            ELSE COALESCE(c.total_orders, 0)
        END AS order_count,
        CASE
            WHEN agg.order_count IS NOT NULL THEN COALESCE(agg.revenue_netto, 0.0)
            ELSE COALESCE(c.total_revenue_netto, 0.0)
        END AS revenue_netto,
        CASE
            WHEN agg.order_count IS NOT NULL THEN COALESCE(agg.revenue_brutto, 0.0)
            ELSE COALESCE(c.total_revenue_brutto, 0.0)
        END AS revenue_brutto,
        COALESCE(agg.last_order_date, c.last_order_date) AS last_order_date
    FROM customer c
    LEFT JOIN (
        SELECT
            bt.customer_id,
            -- Bestellungen, nicht Zeilen: Teilbelege (Migration 104) teilen die Bestell-ID.
            -- Stornopaare eigener Rechnungen verrechnen sich im Umsatz, zählen aber nicht als Kauf.
            COUNT(DISTINCT CASE WHEN {storno_paar} THEN NULL
                                WHEN bt.source = 'woocommerce' AND bt.external_id IS NOT NULL
                                THEN 'woocommerce:' || bt.external_id ELSE bt.id END) AS order_count,
            SUM(COALESCE(bt.netto,  0)) AS revenue_netto,
            SUM(COALESCE(bt.brutto, 0)) AS revenue_brutto,
            MAX(CASE WHEN {storno_paar} THEN NULL ELSE bt.date END) AS last_order_date
        FROM belegtransaktion bt
        WHERE bt.type = 'income'
          AND bt.customer_id IS NOT NULL
          AND bt.is_cancelled = 0
          {year_filter}
        GROUP BY bt.customer_id
    ) agg ON agg.customer_id = c.id
"""


def _map(r) -> CustomerResult:
    return CustomerResult(
        id=str(r['id']),
        name=str(r['name']),
        display_name=r['display_name'],
        email=r['email'],
        merged_into_customer_id=r['merged_into_customer_id'],
        external_source=r['external_source'],
        external_id=r['external_id'],
        contact_person=r['contact_person'],
        phone=r['phone'],
        ust_idnr=r['ust_idnr'],
        strasse=r['strasse'],
        plz=r['plz'],
        ort=r['ort'],
        land=r['land'],
        status=str(r['status']),
        testimonial_status=str(r['testimonial_status'] or 'unknown'),
        notes=r['notes'],
        url=r['url'],
        sha_version_override=r['sha_version_override'],
        first_order_date=r['first_order_date'],
        order_count=int(r['order_count'] or 0),
        revenue_netto=float(r['revenue_netto'] or 0),
        revenue_brutto=float(r['revenue_brutto'] or 0),
        last_order_date=r['last_order_date'],
    )


def _sha_gen_from_date(date_str: Optional[str]) -> Optional[str]:
    if not date_str:
        return None
    ym = date_str[:7]
    for row in reversed(rule_list('customer_product_version_ranges')):
        if not isinstance(row, list) or len(row) != 3:
            continue
        version, start, end = row
        if not isinstance(version, str) or version not in VALID_SHA_VERSIONS:
            continue
        if any(value is not None and (not isinstance(value, str) or not re.fullmatch(r'\d{4}-(0[1-9]|1[0-2])', value)) for value in (start, end)):
            continue
        if start and ym < start:
            continue
        if end and ym > end:
            continue
        return version
    return None


def _product_type(product: str) -> Optional[str]:
    """Produktzuordnung ausschließlich aus der privaten Installationskonfiguration."""
    name = product.casefold()
    for kind in ('accessory', 'versioned', 'unversioned'):
        if any(term.casefold() in name for term in rule_strings(f'customer_{kind}_product_terms')):
            return kind
    return None


def _derive_sha_version(orders: list[CustomerOrderResult]) -> Optional[str]:
    earliest_versioned_purchase: Optional[str] = None
    for order in orders:
        if not order.paid:
            continue
        for product in order.products:
            if _product_type(product) == 'versioned':
                if order.date and (earliest_versioned_purchase is None or order.date < earliest_versioned_purchase):
                    earliest_versioned_purchase = order.date
    if earliest_versioned_purchase:
        return _sha_gen_from_date(earliest_versioned_purchase)
    return None


def _parse_products(raw: Optional[str]) -> list[str]:
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return []
    if not isinstance(data, list):
        return []
    # Der Shop-Sync schreibt Namen; der Demo-Bestand führt Objekte mit "name".
    namen = [x.get('name') if isinstance(x, dict) else x for x in data]
    return [str(x).strip() for x in namen if x is not None and str(x).strip()]


def _parse_testimonial_answers(raw: Optional[str]) -> list[CustomerTestimonialAnswerResult]:
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return []
    if not isinstance(data, list):
        return []
    out: list[CustomerTestimonialAnswerResult] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        question = str(item.get('question') or '').strip()
        answer = str(item.get('answer') or '').strip()
        if not question or not answer:
            continue
        out.append(CustomerTestimonialAnswerResult(
            question=question,
            answer=answer,
            type=str(item.get('type') or 'text'),
        ))
    return out


_BLOCK = 500


async def _zeilen_je_block(db: aiosqlite.Connection, sql: str, ids: list[str]) -> list:
    """IN-Abfrage in Blöcken: SQLite begrenzt die Zahl der Parameter je Anweisung. Alle Zeilen
    eines Kunden liegen im selben Block, die Sortierung je Kunde bleibt erhalten."""
    rows: list = []
    for start in range(0, len(ids), _BLOCK):
        block = ids[start:start + _BLOCK]
        async with db.execute(sql.format(platzhalter=','.join('?' for _ in block)), block) as cur:
            rows.extend(await cur.fetchall())
    return rows


async def _attach_order_history(db: aiosqlite.Connection, customers: list[CustomerResult]) -> None:
    if not customers:
        return
    ids = [c.id for c in customers]
    sql = """
        SELECT id, customer_id, external_order_id, order_number, date, status, paid,
               products_json, total_brutto, currency
          FROM customer_order_snapshot
         WHERE customer_id IN ({platzhalter})
         ORDER BY date DESC, external_order_id DESC
    """
    by_customer: dict[str, list[CustomerOrderResult]] = {c.id: [] for c in customers}
    rows = await _zeilen_je_block(db, sql, ids)
    for r in rows:
        by_customer.setdefault(str(r['customer_id']), []).append(CustomerOrderResult(
            id=str(r['id']),
            external_order_id=r['external_order_id'],
            order_number=r['order_number'],
            date=r['date'],
            status=r['status'],
            paid=bool(r['paid']),
            products=_parse_products(r['products_json']),
            total_brutto=float(r['total_brutto'] or 0),
            currency=str(r['currency'] or 'EUR'),
        ))

    for customer in customers:
        orders = by_customer.get(customer.id, [])
        customer.order_history = orders
        product_names: list[str] = []
        seen: set[str] = set()
        for order in orders:
            if not order.paid:
                continue
            for product in order.products:
                key = product.lower()
                if key in seen:
                    continue
                seen.add(key)
                product_names.append(product)
        customer.products = product_names
        customer.product_types = {name: kind for name in product_names if (kind := _product_type(name))}
        for order in orders:
            if order.paid and any(_product_type(name) in ('versioned', 'unversioned') for name in order.products):
                order.product_version = _sha_gen_from_date(order.date)
        customer.sha_version_auto = _derive_sha_version(orders)
        customer.sha_version = customer.sha_version_override or customer.sha_version_auto


async def _attach_testimonials(db: aiosqlite.Connection, customers: list[CustomerResult]) -> None:
    if not customers:
        return
    ids = [c.id for c in customers]
    sql = """
        SELECT id, customer_id, source, external_response_id, form_id, form_title,
               submitted_at, respondent_name, rating, summary_text, answers_json
          FROM customer_testimonial_snapshot
         WHERE customer_id IN ({platzhalter})
         ORDER BY submitted_at DESC, external_response_id DESC
    """
    by_customer: dict[str, list[CustomerTestimonialResult]] = {c.id: [] for c in customers}
    rows = await _zeilen_je_block(db, sql, ids)
    for r in rows:
        by_customer.setdefault(str(r['customer_id']), []).append(CustomerTestimonialResult(
            id=str(r['id']),
            source=str(r['source'] or 'typeform'),
            external_response_id=str(r['external_response_id'] or ''),
            form_id=str(r['form_id'] or ''),
            form_title=r['form_title'],
            submitted_at=r['submitted_at'],
            respondent_name=r['respondent_name'],
            rating=float(r['rating']) if r['rating'] is not None else None,
            summary_text=r['summary_text'],
            answers=_parse_testimonial_answers(r['answers_json']),
        ))
    for customer in customers:
        customer.testimonials = by_customer.get(customer.id, [])


def _review_source_label(value: Optional[str]) -> str:
    if value == 'queue_batch_sha':
        return 'Sammelmodus'
    if value == 'queue_quick_sha':
        return 'Prüfqueue'
    if value == 'flyout_sha':
        return 'Flyout'
    if value and 'Sammelmodus' in value:
        return 'Sammelmodus'
    return 'Einzelfall'


def _review_action_label(before_sha: Optional[str], after_sha: Optional[str]) -> tuple[str, str]:
    before_label = before_sha or 'Automatik'
    after_label = after_sha or 'Automatik'
    if before_sha and after_sha and before_sha != after_sha:
        return 'Produktversion geändert', f'Von {before_label} auf {after_label}'
    if not before_sha and after_sha:
        return 'Produktversion gesetzt', f'Auf {after_label} gesetzt'
    if before_sha and not after_sha:
        return 'Produktversion zurückgesetzt', f'Von {before_label} auf {after_label}'
    return 'Produktversion bestätigt', f'Bleibt bei {after_label}'


async def _attach_review_history(db: aiosqlite.Connection, customers: list[CustomerResult]) -> None:
    if not customers:
        return
    ids = [customer.id for customer in customers]
    placeholders = ', '.join('?' for _ in ids)
    history_by_customer: dict[str, list[CustomerReviewHistoryEntryResult]] = {customer_id: [] for customer_id in ids}

    try:
        async with db.execute(
            f"""
            SELECT id, entity_id, changed_at, before_json, after_json, reason
              FROM audit_log
             WHERE entity_type = 'customer'
               AND entity_id IN ({placeholders})
             ORDER BY changed_at DESC, id DESC
            """,
            ids,
        ) as cur:
            audit_rows = await cur.fetchall()
    except aiosqlite.OperationalError:
        audit_rows = []

    for row in audit_rows:
        before = json.loads(row['before_json']) if row['before_json'] else {}
        after = json.loads(row['after_json']) if row['after_json'] else {}
        before_sha = before.get('sha_version_override')
        after_sha = after.get('sha_version_override')
        if before_sha == after_sha:
            continue
        action, detail = _review_action_label(before_sha, after_sha)
        history_by_customer[str(row['entity_id'])].append(CustomerReviewHistoryEntryResult(
            id=f"audit-{row['id']}",
            happened_at=str(row['changed_at']),
            kind='sha',
            action=action,
            detail=detail,
            reason=row['reason'],
            source=_review_source_label(row['reason']),
        ))

    try:
        async with db.execute(
            f"""
            SELECT
                r.id,
                r.left_customer_id,
                r.right_customer_id,
                r.decision,
                r.winner_customer_id,
                r.reason,
                COALESCE(r.updated_at, r.created_at) AS happened_at,
                left_c.name AS left_name,
                right_c.name AS right_name,
                winner_c.name AS winner_name
            FROM customer_duplicate_review r
            JOIN customer left_c ON left_c.id = r.left_customer_id
            JOIN customer right_c ON right_c.id = r.right_customer_id
            LEFT JOIN customer winner_c ON winner_c.id = r.winner_customer_id
            WHERE r.left_customer_id IN ({placeholders})
               OR r.right_customer_id IN ({placeholders})
            ORDER BY happened_at DESC, r.id DESC
            """,
            [*ids, *ids],
        ) as cur:
            duplicate_rows = await cur.fetchall()
    except aiosqlite.OperationalError:
        duplicate_rows = []

    for row in duplicate_rows:
        left_id = str(row['left_customer_id'])
        right_id = str(row['right_customer_id'])
        for customer_id, other_name in (
            (left_id, row['right_name']),
            (right_id, row['left_name']),
        ):
            if customer_id not in history_by_customer:
                continue
            if row['decision'] == 'keep_separate':
                action = 'Dublette getrennt belassen'
                detail = f'Mit {other_name} als eigenständiger Kontakt bestätigt'
            elif row['winner_customer_id'] == customer_id:
                action = 'Dublette zusammengeführt'
                detail = f'{other_name} in diesen Hauptkontakt übernommen'
            else:
                winner_name = row['winner_name'] or 'Hauptkontakt'
                action = 'In Hauptkontakt zusammengeführt'
                detail = f'Zusammengeführt in {winner_name}'

            history_by_customer[customer_id].append(CustomerReviewHistoryEntryResult(
                id=f"dup-{row['id']}-{customer_id}",
                happened_at=str(row['happened_at']),
                kind='duplicate',
                action=action,
                detail=detail,
                reason=row['reason'],
                source=_review_source_label(row['reason']),
            ))

    for customer in customers:
        customer.review_history = sorted(
            history_by_customer.get(customer.id, []),
            key=lambda item: (item.happened_at, item.id),
            reverse=True,
        )


async def fetch_customers(
    db: aiosqlite.Connection,
    status: Optional[str] = None,
    search: Optional[str] = None,
    year: Optional[int] = None,
    limit: int = 2000,
    sort: str = 'revenue_brutto',
    direction: str = 'desc',
) -> List[CustomerResult]:
    year_filter = 'AND bt.year = :year' if year else ''
    sql = _SELECT_SQL.format(year_filter=year_filter, storno_paar=STORNO_PAAR_SQL)

    conditions: List[str] = []
    named: dict = {}
    if year:
        named['year'] = year
    conditions.append("COALESCE(c.merged_into_customer_id, '') = ''")
    # Keep the customer master buyer-focused: supplier-only detections belong to
    # the vendor/expenses area. WooCommerce snapshots are strong buyer evidence,
    # even when Lexoffice later enriched the same contact.
    conditions.append("""
        NOT (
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
    """)
    if status:
        if status not in VALID_CUSTOMER_STATUS:
            raise ValueError('status ungueltig: {!r}'.format(status))
        conditions.append('c.status = :status')
        named['status'] = status
    if search:
        conditions.append(
            "(LOWER(COALESCE(c.display_name, c.name)) LIKE :search"
            " OR LOWER(COALESCE(c.email, '')) LIKE :search"
            " OR LOWER(COALESCE(c.ort, '')) LIKE :search"
            " OR LOWER(COALESCE(c.plz, '')) LIKE :search"
            " OR LOWER(COALESCE(c.land, '')) LIKE :search"
            " OR LOWER(COALESCE(c.phone, '')) LIKE :search)"
        )
        named['search'] = '%{}%'.format(search.lower())

    if conditions:
        sql += ' WHERE {}'.format(' AND '.join(conditions))
    sort_sql = {
        'name': 'LOWER(c.name)',
        'email': 'LOWER(COALESCE(c.email, ""))',
        'first_order_date': 'first_order_date',
        'last_order_date': 'last_order_date',
        'plz': 'NULLIF(LOWER(TRIM(COALESCE(c.plz, ""))), "")',
        'ort': 'NULLIF(LOWER(TRIM(COALESCE(c.ort, ""))), "")',
        'order_count': 'order_count',
        'revenue_brutto': 'revenue_brutto',
        'sha_version': 'sha_version',
        'testimonial_status': 'c.testimonial_status',
    }.get(sort, 'revenue_brutto')
    direction_sql = 'ASC' if direction == 'asc' else 'DESC'
    # sha_version wird nach dem Snapshot-Attach im Python stabil sortiert.
    if sort == 'sha_version':
        sql += ' ORDER BY c.name ASC'
    else:
        sql += ' ORDER BY {} {} NULLS LAST, c.name ASC'.format(sort_sql, direction_sql)
    sql += ' LIMIT :limit'
    named['limit'] = limit

    async with db.execute(sql, named) as cur:
        rows = await cur.fetchall()
    results = [_map(r) for r in rows]
    await _attach_order_history(db, results)
    await _attach_testimonials(db, results)
    if sort == 'sha_version':
        reverse = direction != 'asc'
        results.sort(key=lambda c: (c.sha_version or 'zz', c.name.lower()), reverse=reverse)
    return results


async def fetch_customer_by_id(
    db: aiosqlite.Connection,
    customer_id: str,
    year: Optional[int] = None,
) -> Optional[CustomerResult]:
    year_filter = 'AND bt.year = :year' if year else ''
    sql = _SELECT_SQL.format(year_filter=year_filter, storno_paar=STORNO_PAAR_SQL)
    sql += ' WHERE c.id = :cid'
    named: dict = {'cid': customer_id}
    if year:
        named['year'] = year

    async with db.execute(sql, named) as cur:
        row = await cur.fetchone()
    if row is None:
        return None
    result = _map(row)
    await _attach_order_history(db, [result])
    await _attach_testimonials(db, [result])
    await _attach_review_history(db, [result])
    return result


async def update_customer(
    db: aiosqlite.Connection,
    customer_id: str,
    fields: dict[str, Any],
    review_reason: Optional[str] = None,
) -> Optional[CustomerResult]:
    allowed = {
        'name', 'display_name', 'email', 'contact_person', 'phone', 'ust_idnr',
        'strasse', 'plz', 'ort', 'land', 'status', 'testimonial_status',
        'notes', 'url',
        'sha_version_override',
    }
    clean = {k: v for k, v in fields.items() if k in allowed}
    if not clean:
        return await fetch_customer_by_id(db, customer_id)
    current = await fetch_customer_by_id(db, customer_id)
    if current is None:
        return None
    if 'status' in clean and clean['status'] not in VALID_CUSTOMER_STATUS:
        raise ValueError('status ungueltig.')
    if 'testimonial_status' in clean and clean['testimonial_status'] not in VALID_TESTIMONIAL_STATUS:
        raise ValueError('testimonial_status ungueltig.')
    if 'sha_version_override' in clean:
        if clean['sha_version_override'] == '':
            clean['sha_version_override'] = None
        if clean['sha_version_override'] is not None and clean['sha_version_override'] not in VALID_SHA_VERSIONS:
            raise ValueError('sha_version_override ungueltig.')
    if 'name' in clean and not str(clean['name'] or '').strip():
        raise ValueError('name darf nicht leer sein.')

    # Vorher-Stand aus den gespeicherten Spalten, gelesen nach dem Erwerb der Schreibsperre:
    # fetch_customer_by_id zeigt als name COALESCE(display_name, name) und taugt nicht zum
    # Vergleich, und ein paralleles Speichern darf nicht zwischen Lesen und Schreiben fallen
    # (Codex P2).
    felder = list(clean)
    vorher = await gesperrter_stand(db, 'customer', customer_id, felder)
    if vorher is None:
        return None
    assignments = ', '.join('{} = :{}'.format(k, k) for k in clean)
    named = {**clean, 'cid': customer_id}
    await db.execute(
        'UPDATE customer SET {}, updated_at = datetime("now") WHERE id = :cid'.format(assignments),
        named,
    )
    updated = await fetch_customer_by_id(db, customer_id)
    if updated is None:
        return None

    # Jede tatsächliche Änderung ins audit_log (ADR-015), nicht nur die Produktversion: Land und
    # USt-IdNr bestimmen Einnahmen-Klärung, igL und Paketsperre.
    nachher = await lies_felder(db, 'customer', customer_id, felder)
    geaendert = [k for k in felder if vorher.get(k) != nachher.get(k)]
    if geaendert:
        await append_audit(
            db,
            entity_type='customer',
            entity_id=customer_id,
            action='update',
            before={k: vorher.get(k) for k in geaendert},
            after={k: nachher.get(k) for k in geaendert},
            reason=review_reason,
        )
        updated = await fetch_customer_by_id(db, customer_id)
    return updated


async def create_customer(
    db: aiosqlite.Connection,
    fields: dict[str, Any],
) -> CustomerResult:
    allowed = {
        'name', 'display_name', 'email', 'contact_person', 'phone', 'ust_idnr',
        'strasse', 'plz', 'ort', 'land', 'status', 'testimonial_status',
        'notes', 'url',
        'sha_version_override',
    }
    clean = {key: _clean_import_value(value) for key, value in fields.items() if key in allowed}
    clean = {key: value for key, value in clean.items() if value is not None}
    name = clean.get('name') or clean.get('display_name')
    if not name:
        raise ValueError('name darf nicht leer sein.')
    if 'status' in clean and clean['status'] not in VALID_CUSTOMER_STATUS:
        raise ValueError('status ungueltig.')
    if 'testimonial_status' in clean and clean['testimonial_status'] not in VALID_TESTIMONIAL_STATUS:
        raise ValueError('testimonial_status ungueltig.')
    if 'sha_version_override' in clean and clean['sha_version_override'] not in VALID_SHA_VERSIONS:
        raise ValueError('sha_version_override ungueltig.')

    email = clean.get('email')
    if email:
        async with db.execute(
            'SELECT id FROM customer WHERE LOWER(COALESCE(email, "")) = LOWER(?) LIMIT 1',
            (email,),
        ) as cur:
            found = await cur.fetchone()
        if found:
            raise ValueError('Ein Kunde mit dieser E-Mail existiert bereits.')

    customer_id = f'cust_manual_{uuid.uuid4().hex[:16]}'
    payload = {
        'id': customer_id,
        'name': name,
        'display_name': clean.get('display_name'),
        'email': email,
        'contact_person': clean.get('contact_person'),
        'phone': clean.get('phone'),
        'ust_idnr': clean.get('ust_idnr'),
        'strasse': clean.get('strasse'),
        'plz': clean.get('plz'),
        'ort': clean.get('ort'),
        'land': clean.get('land') or 'DE',
        'status': clean.get('status') or 'active',
        'testimonial_status': clean.get('testimonial_status') or 'unknown',
        'notes': clean.get('notes'),
        'url': clean.get('url'),
        'sha_version_override': clean.get('sha_version_override'),
        'external_source': 'manual',
        'external_id': customer_id,
    }
    await db.execute(
        """
        INSERT INTO customer
            (id, name, display_name, email, contact_person, phone, ust_idnr,
             strasse, plz, ort, land, status, testimonial_status, notes, url,
             sha_version_override, external_source, external_id)
        VALUES
            (:id, :name, :display_name, :email, :contact_person, :phone, :ust_idnr,
             :strasse, :plz, :ort, :land, :status, :testimonial_status, :notes, :url,
             :sha_version_override, :external_source, :external_id)
        """,
        payload,
    )
    created = await fetch_customer_by_id(db, customer_id)
    if created is None:
        raise RuntimeError('Kunde wurde angelegt, konnte aber nicht geladen werden.')
    return created


def _clean_import_value(value: Any) -> Optional[str]:
    if value is None:
        return None
    text = str(value).strip()
    return text if text else None


def _customer_import_id(name: str, email: Optional[str]) -> str:
    raw = (email or name).strip().lower()
    digest = hashlib.sha1(raw.encode('utf-8')).hexdigest()[:12]
    slug = re.sub(r'[^a-z0-9]+', '_', raw)[:36].strip('_') or 'kunde'
    return f'cust_csv_{slug}_{digest}'


async def import_customers(
    db: aiosqlite.Connection,
    rows: list[dict[str, Any]],
) -> CustomerImportResult:
    result = CustomerImportResult()
    allowed = {
        'name', 'display_name', 'email', 'contact_person', 'phone', 'ust_idnr',
        'strasse', 'plz', 'ort', 'land', 'status', 'testimonial_status',
        'notes', 'url',
        'sha_version_override',
    }

    for idx, row in enumerate(rows, start=2):
        clean = {key: _clean_import_value(value) for key, value in row.items() if key in allowed}
        clean = {key: value for key, value in clean.items() if value is not None}
        name = clean.get('name') or clean.get('display_name')
        email = clean.get('email')
        if not name:
            result.skipped += 1
            result.errors.append(f'Zeile {idx}: Name fehlt.')
            continue
        if 'status' in clean and clean['status'] not in VALID_CUSTOMER_STATUS:
            result.skipped += 1
            result.errors.append(f'Zeile {idx}: status ungueltig.')
            continue
        if 'testimonial_status' in clean and clean['testimonial_status'] not in VALID_TESTIMONIAL_STATUS:
            result.skipped += 1
            result.errors.append(f'Zeile {idx}: testimonial_status ungueltig.')
            continue
        if 'sha_version_override' in clean and clean['sha_version_override'] not in VALID_SHA_VERSIONS:
            result.skipped += 1
            result.errors.append(f'Zeile {idx}: sha_version_override ungueltig.')
            continue

        existing_id: Optional[str] = None
        if email:
            async with db.execute(
                'SELECT id FROM customer WHERE LOWER(COALESCE(email, "")) = LOWER(?) LIMIT 1',
                (email,),
            ) as cur:
                found = await cur.fetchone()
            if found:
                existing_id = str(found['id'])

        if existing_id:
            assignments = ', '.join(f'{key} = :{key}' for key in clean)
            await db.execute(
                f'UPDATE customer SET {assignments}, updated_at = datetime("now") WHERE id = :cid',
                {**clean, 'cid': existing_id},
            )
            result.updated += 1
            continue

        customer_id = _customer_import_id(name, email) if email else f'cust_csv_{uuid.uuid4().hex[:16]}'
        payload = {
            'id': customer_id,
            'name': name,
            'display_name': clean.get('display_name'),
            'email': email,
            'contact_person': clean.get('contact_person'),
            'phone': clean.get('phone'),
            'ust_idnr': clean.get('ust_idnr'),
            'strasse': clean.get('strasse'),
            'plz': clean.get('plz'),
            'ort': clean.get('ort'),
            'land': clean.get('land') or 'DE',
            'status': clean.get('status') or 'active',
            'testimonial_status': clean.get('testimonial_status') or 'unknown',
            'notes': clean.get('notes'),
            'url': clean.get('url'),
            'sha_version_override': clean.get('sha_version_override'),
            'external_source': 'csv_import',
            'external_id': email or customer_id,
        }
        await db.execute(
            """
            INSERT INTO customer
                (id, name, display_name, email, contact_person, phone, ust_idnr,
                 strasse, plz, ort, land, status, testimonial_status, notes, url,
                 sha_version_override, external_source, external_id)
            VALUES
                (:id, :name, :display_name, :email, :contact_person, :phone, :ust_idnr,
                 :strasse, :plz, :ort, :land, :status, :testimonial_status, :notes, :url,
                 :sha_version_override, :external_source, :external_id)
            """,
            payload,
        )
        result.created += 1

    await db.commit()
    return result
