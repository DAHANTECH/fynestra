"""
Invoice-Repository: Ausgangsrechnungen (manuell erstellte income-Belegtransaktionen).

Scope: type='income', source='manual' — WooCommerce/LexOffice-Importe sind NICHT hier.
Positions: belegtransaktion_position JOIN.
Invoice-Nr: MAX-Suche + Vorschlag (kein harter Sequence-Constraint).
"""
import aiosqlite
from dataclasses import dataclass, field
from typing import List, Optional
import uuid

from app.repositories.tax_report_repo import income_realisierungs_filter, _has_order_snapshot
from app.repositories.audit_repo import append_audit, gesperrter_stand, lies_felder


@dataclass
class InvoicePosition:
    id: str
    position_nr: int
    description: str
    quantity: float
    unit_price_netto: float
    ust_rate: float
    total_netto: float
    total_brutto: float


@dataclass
class InvoiceRow:
    id: str
    invoice_number: Optional[str]
    customer_id: str
    customer_name: str
    date: str
    month: int
    year: int
    brutto: float
    netto: float
    ust_amount: float
    ust_rate: float
    payment_status: str
    description: Optional[str]
    notes: Optional[str]
    is_cancelled: bool
    created_at: str
    bezahlt_am: Optional[str] = field(default=None, kw_only=True)
    storno_paar: bool = field(default=False, kw_only=True)


@dataclass
class InvoiceDetail(InvoiceRow):
    positions: List[InvoicePosition]


@dataclass
class RevenueMonthSummary:
    month: int
    brutto: float
    netto: float
    ust_amount: float
    orders: int
    quantity: float


@dataclass
class RevenueProductSummary:
    label: str
    quantity: float
    brutto: float
    netto: float
    orders: int


@dataclass
class WooCommerceRevenueSummary:
    year: int
    source: str
    total_brutto: float
    total_netto: float
    total_ust_amount: float
    total_orders: int
    total_quantity: float
    months: List[RevenueMonthSummary]
    products: List[RevenueProductSummary]
    monthly_products: dict[int, List[RevenueProductSummary]]


@dataclass
class InvoiceProductOption:
    id: str
    name: str
    sku: Optional[str]
    unit: str
    default_price_netto: float
    ust_rate: float


# -----------------------------------------------------------------------
# Lesen
# -----------------------------------------------------------------------

_LIST_SQL = """
    SELECT
        bt.id,
        bt.invoice_number,
        bt.customer_id,
        COALESCE(c.display_name, c.name) AS customer_name,
        bt.date,
        bt.month,
        bt.year,
        COALESCE(bt.brutto, 0.0)     AS brutto,
        COALESCE(bt.netto,  0.0)     AS netto,
        COALESCE(bt.ust_amount, 0.0) AS ust_amount,
        COALESCE(bt.ust_rate, 0.0)   AS ust_rate,
        bt.payment_status,
        bt.bezahlt_am,
        bt.description,
        bt.notes,
        COALESCE(bt.is_cancelled, 0) AS is_cancelled,
        bt.created_at,
        {paar} AS storno_paar
    FROM belegtransaktion bt
    JOIN customer c ON c.id = bt.customer_id
    WHERE bt.type   = 'income'
      AND bt.source = 'manual'
"""

# Eigene Rechnung, die storniert ist oder selbst eine Stornorechnung ist (Migration 116).
# Original oder Gegenbeleg eines Stornopaars eigener Rechnungen (Alias `bt` = belegtransaktion).
# Beide bleiben für die Umsatzverrechnung gebucht, zählen aber nicht als Bestellung.
STORNO_PAAR_SQL = """EXISTS (SELECT 1 FROM eigene_rechnung er WHERE er.belegtransaktion_id = bt.id
        AND (er.art = 'storno' OR EXISTS (SELECT 1 FROM eigene_rechnung s
                                          WHERE s.storno_von = er.belegtransaktion_id)))"""
_LIST_SQL = _LIST_SQL.replace('{paar}', STORNO_PAAR_SQL)

_POSITIONS_SQL = """
    SELECT id, position_nr, description,
           COALESCE(quantity, 1.0)          AS quantity,
           COALESCE(unit_price_netto, 0.0)  AS unit_price_netto,
           COALESCE(ust_rate, 0.0)          AS ust_rate,
           COALESCE(total_netto, 0.0)       AS total_netto,
           COALESCE(total_brutto, 0.0)      AS total_brutto
    FROM belegtransaktion_position
    WHERE belegtransaktion_id = :bt_id
    ORDER BY position_nr
"""


def _map_row(r) -> InvoiceRow:
    return InvoiceRow(
        id=str(r['id']),
        invoice_number=r['invoice_number'],
        customer_id=str(r['customer_id']),
        customer_name=str(r['customer_name']),
        date=str(r['date']),
        month=int(r['month']),
        year=int(r['year']),
        brutto=float(r['brutto']),
        netto=float(r['netto']),
        ust_amount=float(r['ust_amount']),
        ust_rate=float(r['ust_rate']),
        payment_status=str(r['payment_status']),
        bezahlt_am=r['bezahlt_am'],
        description=r['description'],
        notes=r['notes'],
        is_cancelled=bool(r['is_cancelled']),
        created_at=str(r['created_at']),
        storno_paar=bool(r['storno_paar']),
    )


def _map_pos(p) -> InvoicePosition:
    return InvoicePosition(
        id=str(p['id']),
        position_nr=int(p['position_nr']),
        description=str(p['description']),
        quantity=float(p['quantity']),
        unit_price_netto=float(p['unit_price_netto']),
        ust_rate=float(p['ust_rate']),
        total_netto=float(p['total_netto']),
        total_brutto=float(p['total_brutto']),
    )


def _money_value(value) -> float:
    return round(float(value or 0.0), 2)


async def _table_exists(db: aiosqlite.Connection, name: str) -> bool:
    row = await (await db.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (name,),
    )).fetchone()
    return row is not None


async def fetch_invoices(
    db: aiosqlite.Connection,
    year: Optional[int] = None,
    customer_id: Optional[str] = None,
    state: str = 'active',
    limit: int = 500,
) -> List[InvoiceRow]:
    sql = _LIST_SQL
    named: dict = {}
    conditions_extra: List[str] = []

    if year:
        conditions_extra.append('bt.year = :year')
        named['year'] = year
    if customer_id:
        conditions_extra.append('bt.customer_id = :customer_id')
        named['customer_id'] = customer_id
    if state == 'active':
        conditions_extra.append(f'bt.is_cancelled = 0 AND NOT {STORNO_PAAR_SQL}')
    elif state == 'cancelled':
        conditions_extra.append(f'(bt.is_cancelled = 1 OR {STORNO_PAAR_SQL})')
    elif state != 'all':
        raise ValueError(f'Ungueltiger Rechnungsfilter: {state!r}')
    if conditions_extra:
        sql += ' AND ' + ' AND '.join(conditions_extra)

    sql += ' ORDER BY bt.date DESC, bt.created_at DESC LIMIT :limit'
    named['limit'] = limit

    async with db.execute(sql, named) as cur:
        rows = await cur.fetchall()
    return [_map_row(r) for r in rows]


async def fetch_invoice_by_id(
    db: aiosqlite.Connection,
    invoice_id: str,
    include_cancelled: bool = False,
) -> Optional[InvoiceDetail]:
    sql = _LIST_SQL + ' AND bt.id = :id'
    if not include_cancelled:
        sql += ' AND bt.is_cancelled = 0'
    async with db.execute(sql, {'id': invoice_id}) as cur:
        row = await cur.fetchone()
    if row is None:
        return None

    base = _map_row(row)

    async with db.execute(_POSITIONS_SQL, {'bt_id': invoice_id}) as cur:
        pos_rows = await cur.fetchall()

    return InvoiceDetail(**vars(base), positions=[_map_pos(p) for p in pos_rows])


async def fetch_next_invoice_number(
    db: aiosqlite.Connection,
    year: int,
) -> str:
    """Schlaegt die naechste freie Rechnungsnummer im Format YYYY-NNN vor."""
    sql = """
        SELECT invoice_number FROM belegtransaktion
        WHERE type = 'income'
          AND year = :year
          AND invoice_number LIKE :prefix
        ORDER BY invoice_number DESC
        LIMIT 1
    """
    prefix = f'{year}-%'
    async with db.execute(sql, {'year': year, 'prefix': prefix}) as cur:
        row = await cur.fetchone()

    if row and row['invoice_number']:
        last = row['invoice_number']  # z.B. "2026-003"
        try:
            seq = int(last.split('-')[-1]) + 1
        except (ValueError, IndexError):
            seq = 1
    else:
        seq = 1

    return f'{year}-{seq:03d}'


async def fetch_woocommerce_revenue_summary(
    db: aiosqlite.Connection,
    year: int,
    product_limit: int = 8,
    alle_quellen: bool = False,
) -> WooCommerceRevenueSummary:
    """Liest echte WooCommerce-Umsaetze. Kopfwerte sind Umsatzwahrheit, Positionen Produktmix.

    alle_quellen=True: Kopfwerte (Monate, Summen, Belege) zaehlen jeden realisierten
    Ausgangsbeleg, auch manuelle Rechnungen - dieselbe Basis wie Kz81 und EUeR
    (income_realisierungs_filter ohne Quellenfilter). Der Produktmix bleibt WooCommerce."""
    months = {
        month: RevenueMonthSummary(month=month, brutto=0.0, netto=0.0, ust_amount=0.0, orders=0, quantity=0.0)
        for month in range(1, 13)
    }
    if not await _table_exists(db, 'belegtransaktion'):
        return WooCommerceRevenueSummary(
            year=year,
            source='woocommerce',
            total_brutto=0.0,
            total_netto=0.0,
            total_ust_amount=0.0,
            total_orders=0,
            total_quantity=0.0,
            months=list(months.values()),
            products=[],
            monthly_products={month: [] for month in range(1, 13)},
        )

    # Nur REALISIERTE Ausgangsumsaetze (completed + bezahlt) zaehlen - dieselbe Wahrheit wie
    # die UVA (Kz81) / EUeR, damit das Cockpit nicht offene processing/on-hold-Orders als Umsatz
    # ausweist. EINE Quelle: income_realisierungs_filter (Alias bt). Stornos via is_cancelled.
    realis_filter = income_realisierungs_filter(await _has_order_snapshot(db), alias='bt', has_positions=await _table_exists(db, 'belegtransaktion_position'))
    quellen_filter = '' if alle_quellen else "AND bt.source = 'woocommerce'"
    # Stornopaare eigener Rechnungen verrechnen sich im Umsatz, zählen aber nicht als Verkauf.
    paar = STORNO_PAAR_SQL if alle_quellen and await _table_exists(db, 'eigene_rechnung') else '0'

    async with db.execute(
        f"""
        SELECT
            bt.month AS month,
            -- Bestellungen, nicht Zeilen: Teilbelege (Migration 104) teilen die Bestell-ID.
            COUNT(DISTINCT CASE WHEN {paar} THEN NULL ELSE COALESCE(bt.external_id, bt.id) END) AS orders,
            COALESCE(SUM(bt.brutto), 0.0) AS brutto,
            COALESCE(SUM(bt.netto), 0.0) AS netto,
            COALESCE(SUM(bt.ust_amount), 0.0) AS ust_amount
          FROM belegtransaktion bt
         WHERE bt.type = 'income'
           {quellen_filter}
           AND bt.year = :year
           AND COALESCE(bt.is_cancelled, 0) = 0
           {realis_filter}
         GROUP BY bt.month
        """,
        {'year': year},
    ) as cur:
        month_rows = await cur.fetchall()

    for row in month_rows:
        month = int(row['month'])
        if month in months:
            months[month] = RevenueMonthSummary(
                month=month,
                brutto=_money_value(row['brutto']),
                netto=_money_value(row['netto']),
                ust_amount=_money_value(row['ust_amount']),
                orders=int(row['orders'] or 0),
                quantity=0.0,
            )

    has_positions = await _table_exists(db, 'belegtransaktion_position')
    has_product = await _table_exists(db, 'product')
    if not has_positions:
        return WooCommerceRevenueSummary(
            year=year,
            source='woocommerce',
            total_brutto=_money_value(sum(month.brutto for month in months.values())),
            total_netto=_money_value(sum(month.netto for month in months.values())),
            total_ust_amount=_money_value(sum(month.ust_amount for month in months.values())),
            total_orders=sum(month.orders for month in months.values()),
            total_quantity=0.0,
            months=list(months.values()),
            products=[],
            monthly_products={month: [] for month in range(1, 13)},
        )

    async with db.execute(
        f"""
        SELECT
            bt.month AS month,
            COALESCE(SUM(pos.quantity), 0.0) AS quantity
          FROM belegtransaktion bt
          JOIN belegtransaktion_position pos ON pos.belegtransaktion_id = bt.id
         WHERE bt.type = 'income'
           AND bt.source = 'woocommerce'
           AND bt.year = :year
           AND COALESCE(bt.is_cancelled, 0) = 0
           {realis_filter}
         GROUP BY bt.month
        """,
        {'year': year},
    ) as cur:
        quantity_rows = await cur.fetchall()

    for row in quantity_rows:
        month = int(row['month'])
        if month in months:
            current = months[month]
            current.quantity = float(row['quantity'] or 0.0)

    product_label_expr = (
        "COALESCE(NULLIF(TRIM(product.name), ''), NULLIF(TRIM(pos.description), ''), 'Ohne Produktname')"
        if has_product
        else "COALESCE(NULLIF(TRIM(pos.description), ''), 'Ohne Produktname')"
    )
    product_join = 'LEFT JOIN product ON product.id = pos.product_id' if has_product else ''

    # pos.product_id IS NOT NULL (Codex-Review, wc-versand-position-Slice): woocommerce_customer_sync
    # legt bei Versand-/Gebühren-/Rabattresiduum eine Position mit product_id=NULL an, damit die
    # Positionssumme den Belegkopf trifft. Ohne diesen Ausschluss taucht 'Versand / sonstige Position'
    # als eigenes Produkt im Ranking auf und könnte ein echtes Produkt aus dem Top-N verdrängen.
    async with db.execute(
        f"""
        SELECT
            {product_label_expr} AS label,
            COALESCE(SUM(pos.quantity), 0.0) AS quantity,
            COALESCE(SUM(pos.total_brutto), 0.0) AS brutto,
            COALESCE(SUM(pos.total_netto), 0.0) AS netto,
            COUNT(DISTINCT bt.id) AS orders
          FROM belegtransaktion bt
          JOIN belegtransaktion_position pos ON pos.belegtransaktion_id = bt.id
          {product_join}
         WHERE bt.type = 'income'
           AND bt.source = 'woocommerce'
           AND bt.year = :year
           AND COALESCE(bt.is_cancelled, 0) = 0
           AND pos.product_id IS NOT NULL
           {realis_filter}
         GROUP BY label
         ORDER BY brutto DESC, quantity DESC, label ASC
         LIMIT :limit
        """,
        {'year': year, 'limit': product_limit},
    ) as cur:
        product_rows = await cur.fetchall()

    async with db.execute(
        f"""
        SELECT
            bt.month AS month,
            {product_label_expr} AS label,
            COALESCE(SUM(pos.quantity), 0.0) AS quantity,
            COALESCE(SUM(pos.total_brutto), 0.0) AS brutto,
            COALESCE(SUM(pos.total_netto), 0.0) AS netto,
            COUNT(DISTINCT bt.id) AS orders
          FROM belegtransaktion bt
          JOIN belegtransaktion_position pos ON pos.belegtransaktion_id = bt.id
          {product_join}
         WHERE bt.type = 'income'
           AND bt.source = 'woocommerce'
           AND bt.year = :year
           AND COALESCE(bt.is_cancelled, 0) = 0
           AND pos.product_id IS NOT NULL
           {realis_filter}
         GROUP BY bt.month, label
         ORDER BY bt.month ASC, brutto DESC, quantity DESC, label ASC
        """,
        {'year': year},
    ) as cur:
        monthly_product_rows = await cur.fetchall()

    month_list = [months[month] for month in range(1, 13)]
    total_brutto = _money_value(sum(row.brutto for row in month_list))
    total_netto = _money_value(sum(row.netto for row in month_list))
    total_ust_amount = _money_value(sum(row.ust_amount for row in month_list))
    total_orders = sum(row.orders for row in month_list)
    total_quantity = sum(row.quantity for row in month_list)
    monthly_products: dict[int, List[RevenueProductSummary]] = {month: [] for month in range(1, 13)}
    for row in monthly_product_rows:
        month = int(row['month'])
        if month not in monthly_products:
            continue
        monthly_products[month].append(RevenueProductSummary(
            label=str(row['label']),
            quantity=float(row['quantity'] or 0.0),
            brutto=_money_value(row['brutto']),
            netto=_money_value(row['netto']),
            orders=int(row['orders'] or 0),
        ))

    return WooCommerceRevenueSummary(
        year=year,
        source='woocommerce',
        total_brutto=total_brutto,
        total_netto=total_netto,
        total_ust_amount=total_ust_amount,
        total_orders=total_orders,
        total_quantity=total_quantity,
        months=month_list,
        products=[
            RevenueProductSummary(
                label=str(row['label']),
                quantity=float(row['quantity'] or 0.0),
                brutto=_money_value(row['brutto']),
                netto=_money_value(row['netto']),
                orders=int(row['orders'] or 0),
            )
            for row in product_rows
        ],
        monthly_products={
            month: products[:product_limit]
            for month, products in monthly_products.items()
        },
    )


async def fetch_invoice_product_options(db: aiosqlite.Connection) -> List[InvoiceProductOption]:
    if not await _table_exists(db, 'product'):
        return []
    async with db.execute(
        """
        SELECT id, name, sku, unit, default_price_netto, ust_rate
          FROM product
         WHERE product_source = 'shop_visible'
         ORDER BY name COLLATE NOCASE ASC, id ASC
        """
    ) as cur:
        rows = await cur.fetchall()
    return [
        InvoiceProductOption(
            id=str(row['id']),
            name=str(row['name']),
            sku=row['sku'],
            unit=str(row['unit'] or 'Stk'),
            default_price_netto=_money_value(row['default_price_netto']),
            ust_rate=float(row['ust_rate'] if row['ust_rate'] is not None else 0.19),
        )
        for row in rows
    ]


# -----------------------------------------------------------------------
# Schreiben
# -----------------------------------------------------------------------

_ALLOWED_STATUSES = {'open', 'paid', 'overdue', 'unknown'}


async def update_payment_status(
    db: aiosqlite.Connection,
    invoice_id: str,
    status: str,
    paid_on: Optional[str] = None,
) -> bool:
    """Setzt payment_status für eine manuelle Ausgangsrechnung. Gibt True zurück wenn gefunden.

    P1-b (Codex-Review Runde 5): realisiert_am (dauerhafter One-Way-Realisierungsnachweis, s.
    Migration 095/woocommerce_customer_sync.py) wird beim ersten status='paid' mitgesetzt (one-way,
    nur wenn bisher NULL). Ohne diesen Schritt verliert fetch_at_ledger_berichtigungen (die seit
    Runde 4 realisiert_am statt payment_status prüft) genau die manuellen Rechnungen, die vor der
    Stornierung bezahlt waren - der alte payment_status-Filter zeigte sie noch korrekt, weil
    cancel_invoice payment_status (anders als der WooCommerce-Cancel-Zweig) unverändert lässt."""
    if status not in _ALLOWED_STATUSES:
        raise ValueError(f'Ungueltiger Status: {status!r}')
    async with db.execute(
        """
        UPDATE belegtransaktion
           SET payment_status = :status,
               bezahlt_am = CASE WHEN :status = 'paid'
                  THEN COALESCE(:paid_on, date('now')) ELSE NULL END,
               realisiert_am = CASE
                  WHEN :status = 'paid' THEN COALESCE(realisiert_am, datetime('now'))
                  ELSE realisiert_am
               END
         WHERE id = :id
           AND type   = 'income'
           AND source = 'manual'
           AND is_cancelled = 0
        """,
        {'status': status, 'id': invoice_id, 'paid_on': paid_on},
    ) as cur:
        updated = cur.rowcount
    await db.commit()
    return updated > 0


async def cancel_invoice(
    db: aiosqlite.Connection,
    invoice_id: str,
    reason: Optional[str] = None,
) -> bool:
    """Markiert eine manuelle Ausgangsrechnung reversibel als storniert.

    Kein physisches DELETE: Reports und Kundenaggregate filtern is_cancelled=0.

    P1-b (Codex-Review Runde 5): realisiert_am wird hier bewusst NICHT angefasst (kein SET) -
    der One-Way-Marker bleibt bei einer Stornierung erhalten, s. update_payment_status.
    """
    marker = '[STORNIERT]'
    clean_reason = (reason or '').strip()
    note_addition = marker if not clean_reason else f'{marker} {clean_reason}'
    async with db.execute(
        """
        UPDATE belegtransaktion
           SET is_cancelled = 1,
               notes = CASE
                 WHEN notes IS NULL OR TRIM(notes) = '' THEN :note
                 ELSE notes || char(10) || :note
               END
         WHERE id = :id
           AND type = 'income'
           AND source = 'manual'
           AND is_cancelled = 0
        """,
        {'id': invoice_id, 'note': note_addition},
    ) as cur:
        updated = cur.rowcount
    if updated > 0:
        await db.execute(
            "DELETE FROM vat_entry WHERE belegtransaktion_id = ?",
            (invoice_id,),
        )
    await db.commit()
    return updated > 0


async def delete_invoice(
    db: aiosqlite.Connection,
    invoice_id: str,
) -> bool:
    """Loescht eine manuelle Ausgangsrechnung vollstaendig.

    Nur type='income' + source='manual' ist erlaubt. Importierte Belege bleiben geschuetzt.
    Abgeleitete VAT-Zeilen und Positionen werden explizit entfernt, bevor der Kopf
    geloescht wird, damit die Funktion auch ohne aktivierte SQLite-FK-Cascades stabil ist.
    """
    async with db.execute(
        """
        SELECT id
          FROM belegtransaktion
         WHERE id = :id
           AND type = 'income'
           AND source = 'manual'
        """,
        {'id': invoice_id},
    ) as cur:
        row = await cur.fetchone()
    if row is None:
        return False

    await db.execute(
        'DELETE FROM vat_entry WHERE belegtransaktion_id = ?',
        (invoice_id,),
    )
    await db.execute(
        'DELETE FROM belegtransaktion_position WHERE belegtransaktion_id = ?',
        (invoice_id,),
    )
    async with db.execute(
        """
        DELETE FROM belegtransaktion
         WHERE id = :id
           AND type = 'income'
           AND source = 'manual'
        """,
        {'id': invoice_id},
    ) as cur:
        deleted = cur.rowcount
    await db.commit()
    return deleted > 0


@dataclass
class PositionInput:
    description: str
    quantity: float
    unit_price_netto: float
    ust_rate: float


# Kopffelder einer manuellen Ausgangsrechnung mit Steuerwirkung; ihre Änderung wird protokolliert.
_RECHNUNG_AUDIT_FELDER = ['customer_id', 'date', 'invoice_number', 'brutto', 'netto',
                          'ust_amount', 'ust_rate']
# Dieselbe Schutzbedingung wie das UPDATE in update_invoice: nur manuelle, aktive Ausgangsrechnungen.
_MANUELL_AKTIV = " AND type = 'income' AND source = 'manual' AND is_cancelled = 0"


async def update_invoice(
    db: aiosqlite.Connection,
    invoice_id: str,
    customer_id: str,
    date: str,
    year: int,
    month: int,
    invoice_number: Optional[str],
    description: Optional[str],
    notes: Optional[str],
    positions: List[PositionInput],
) -> Optional[InvoiceDetail]:
    """
    Aktualisiert eine manuelle Ausgangsrechnung vollstaendig (Kopf + Positionen).
    Gibt None zurueck wenn nicht gefunden oder kein Manual/Active-Guard (WC-Schutz).
    Positionen werden atomar ersetzt (DELETE + INSERT). vat_entry-Zeilen werden
    per CASCADE mitgeloescht (abgeleitete Schicht, delete-and-rebuild-Semantik).
    payment_status bleibt unveraendert.
    """
    # Aggregat aus neuen Positionen berechnen (Server-seitig, nicht Frontend-Wert vertrauen)
    netto = 0.0
    ust_amount = 0.0
    for p in positions:
        pos_netto = round(p.quantity * p.unit_price_netto, 2)
        pos_ust = round(pos_netto * p.ust_rate, 2)
        netto += pos_netto
        ust_amount += pos_ust
    netto = round(netto, 2)
    ust_amount = round(ust_amount, 2)
    brutto = round(netto + ust_amount, 2)
    ust_rate = positions[0].ust_rate if positions else 0.0

    # Kunde, Datum und Beträge bestimmen Einnahmen-Klärung und Kz 81: jede Änderung ins audit_log
    # (ADR-015), Vorher-Stand erst nach dem Erwerb der Schreibsperre.
    vorher = await gesperrter_stand(db, 'belegtransaktion', invoice_id, _RECHNUNG_AUDIT_FELDER,
                                    bedingung=_MANUELL_AKTIV)
    if vorher is None:
        return None

    async with db.execute(
        """
        UPDATE belegtransaktion
           SET customer_id    = :customer_id,
               date           = :date,
               month          = :month,
               year           = :year,
               invoice_number = :inv_nr,
               description    = :description,
               notes          = :notes,
               brutto         = :brutto,
               netto          = :netto,
               ust_amount     = :ust_amount,
               ust_rate       = :ust_rate
         WHERE id      = :id
           AND type    = 'income'
           AND source  = 'manual'
           AND is_cancelled = 0
        """,
        {
            'id': invoice_id,
            'customer_id': customer_id,
            'date': date,
            'month': month,
            'year': year,
            'inv_nr': invoice_number,
            'description': description,
            'notes': notes,
            'brutto': brutto,
            'netto': netto,
            'ust_amount': ust_amount,
            'ust_rate': ust_rate,
        },
    ) as cur:
        updated = cur.rowcount

    if updated == 0:
        return None

    nachher = await lies_felder(db, 'belegtransaktion', invoice_id, _RECHNUNG_AUDIT_FELDER)
    geaendert = [f for f in _RECHNUNG_AUDIT_FELDER if vorher.get(f) != nachher.get(f)]
    if geaendert:
        await append_audit(db, entity_type='belegtransaktion', entity_id=invoice_id,
                           action='update', before={f: vorher.get(f) for f in geaendert},
                           after={f: nachher.get(f) for f in geaendert},
                           reason='rechnung_bearbeitet')

    # Positionen atomar ersetzen (CASCADE loescht vat_entry-Ableitungen mit)
    await db.execute(
        'DELETE FROM belegtransaktion_position WHERE belegtransaktion_id = :bt_id',
        {'bt_id': invoice_id},
    )

    pos_list: List[InvoicePosition] = []
    for i, p in enumerate(positions, start=1):
        pos_netto = round(p.quantity * p.unit_price_netto, 2)
        pos_ust = round(pos_netto * p.ust_rate, 2)
        pos_brutto = round(pos_netto + pos_ust, 2)
        pos_id = str(uuid.uuid4())
        await db.execute(
            """
            INSERT INTO belegtransaktion_position
                (id, belegtransaktion_id, position_nr, description,
                 quantity, unit_price_netto, ust_rate,
                 total_netto, total_brutto)
            VALUES
                (:id, :bt_id, :nr, :desc, :qty, :upn, :ust,
                 :tnetto, :tbrutto)
            """,
            {
                'id': pos_id,
                'bt_id': invoice_id,
                'nr': i,
                'desc': p.description,
                'qty': p.quantity,
                'upn': p.unit_price_netto,
                'ust': p.ust_rate,
                'tnetto': pos_netto,
                'tbrutto': pos_brutto,
            },
        )
        pos_list.append(InvoicePosition(
            id=pos_id,
            position_nr=i,
            description=p.description,
            quantity=p.quantity,
            unit_price_netto=p.unit_price_netto,
            ust_rate=p.ust_rate,
            total_netto=pos_netto,
            total_brutto=pos_brutto,
        ))

    await db.commit()

    # Aktuellen Stand (inkl. beibehaltener payment_status) neu lesen
    return await fetch_invoice_by_id(db, invoice_id)


async def create_invoice(
    db: aiosqlite.Connection,
    customer_id: str,
    date: str,
    year: int,
    month: int,
    invoice_number: Optional[str],
    description: Optional[str],
    notes: Optional[str],
    positions: List[PositionInput],
) -> InvoiceDetail:
    # Aggregat aus Positionen berechnen
    netto = 0.0
    ust_amount = 0.0
    for p in positions:
        pos_netto = round(p.quantity * p.unit_price_netto, 2)
        pos_ust = round(pos_netto * p.ust_rate, 2)
        netto += pos_netto
        ust_amount += pos_ust
    netto = round(netto, 2)
    ust_amount = round(ust_amount, 2)
    brutto = round(netto + ust_amount, 2)

    # Haupt-USt-Satz: der aus der ersten Position (oder 0 wenn keine)
    ust_rate = positions[0].ust_rate if positions else 0.0

    bt_id = str(uuid.uuid4())

    await db.execute(
        """
        INSERT INTO belegtransaktion
            (id, type, customer_id, date, month, year,
             invoice_number, brutto, netto, ust_amount, ust_rate,
             beleg_classification, payment_status, source,
             description, notes, is_cancelled)
        VALUES
            (:id, 'income', :customer_id, :date, :month, :year,
             :inv_nr, :brutto, :netto, :ust_amount, :ust_rate,
             'rechnungsausgang', 'open', 'manual',
             :description, :notes, 0)
        """,
        {
            'id': bt_id,
            'customer_id': customer_id,
            'date': date,
            'month': month,
            'year': year,
            'inv_nr': invoice_number,
            'brutto': brutto,
            'netto': netto,
            'ust_amount': ust_amount,
            'ust_rate': ust_rate,
            'description': description,
            'notes': notes,
        },
    )

    pos_list: List[InvoicePosition] = []
    for i, p in enumerate(positions, start=1):
        pos_netto = round(p.quantity * p.unit_price_netto, 2)
        pos_ust = round(pos_netto * p.ust_rate, 2)
        pos_brutto = round(pos_netto + pos_ust, 2)
        pos_id = str(uuid.uuid4())
        await db.execute(
            """
            INSERT INTO belegtransaktion_position
                (id, belegtransaktion_id, position_nr, description,
                 quantity, unit_price_netto, ust_rate,
                 total_netto, total_brutto)
            VALUES
                (:id, :bt_id, :nr, :desc, :qty, :upn, :ust,
                 :tnetto, :tbrutto)
            """,
            {
                'id': pos_id,
                'bt_id': bt_id,
                'nr': i,
                'desc': p.description,
                'qty': p.quantity,
                'upn': p.unit_price_netto,
                'ust': p.ust_rate,
                'tnetto': pos_netto,
                'tbrutto': pos_brutto,
            },
        )
        pos_list.append(InvoicePosition(
            id=pos_id,
            position_nr=i,
            description=p.description,
            quantity=p.quantity,
            unit_price_netto=p.unit_price_netto,
            ust_rate=p.ust_rate,
            total_netto=pos_netto,
            total_brutto=pos_brutto,
        ))

    await db.commit()

    return InvoiceDetail(
        id=bt_id,
        invoice_number=invoice_number,
        customer_id=customer_id,
        customer_name='',  # wird vom Route-Handler nachgeladen
        date=date,
        month=month,
        year=year,
        brutto=brutto,
        netto=netto,
        ust_amount=ust_amount,
        ust_rate=ust_rate,
        payment_status='open',
        description=description,
        notes=notes,
        is_cancelled=False,
        created_at='',
        positions=pos_list,
    )
