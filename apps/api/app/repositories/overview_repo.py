"""
Overview-Repository: Plan-, Ist- und operative Kennzahlen.

Trennung:
  plan_metrics       — vendor-basiert, Stammdaten, jahresunabhängig
  actual_metrics     — expense-basiert, echte Bankbuchungen, jahresspezifisch
  operational_metrics — Systemzustand (offene Buchungen etc.)

Bekannte Einschränkungen:
  - actual_metrics nur für Monate mit Daten belastbar
    (aktuell Jan-Apr 2026; ein Jahres-Forecast waere Spekulation)
  - Ist = alle erfassten Betriebsausgaben (import_key gesetzt ODER manuell);
    cost_type='BETRIEBSAUSG' bleibt der alleinige Abgrenzungsfilter
  - year-Parameter hat keinen Effekt auf plan_metrics
    (vendor-Daten im Schema nicht jahresspezifisch)
"""
import aiosqlite
from typing import List, Dict, Any, Optional
from dataclasses import dataclass


@dataclass
class MetricResult:
    key: str
    label: str
    value: float
    subtitle: str
    format: str   # 'currency' | 'number' | 'percent'


_MONTHLY_COST_EXPR = """
    CASE v.rhythm
        WHEN 'monthly'  THEN ROUND(v.price_netto * v.biz_share, 2)
        WHEN 'yearly'   THEN ROUND(v.price_netto / 12.0 * v.biz_share, 2)
        WHEN 'biannual' THEN ROUND(v.price_netto / 6.0  * v.biz_share, 2)
        ELSE 0.0
    END
"""

_MONTH_DE = ['Jan', 'Feb', 'Mar', 'Apr', 'Mai', 'Jun',
             'Jul', 'Aug', 'Sep', 'Okt', 'Nov', 'Dez']


async def _fetch_plan_metrics(db: aiosqlite.Connection) -> List[MetricResult]:
    """Vendor-basierte Planwerte. Unabhaengig vom Jahr."""
    async with db.execute("""
        SELECT
            COUNT(CASE WHEN v.status = 'active'
                        AND NOT (v.rhythm = 'onetime' AND v.price_netto = 0) THEN 1 END) AS active_count,
            COUNT(CASE WHEN v.status = 'cancelled' THEN 1 END) AS cancelled_count,
            COUNT(CASE WHEN v.status = 'paused'    THEN 1 END) AS paused_count,
            ROUND(SUM(
                CASE
                    WHEN v.status = 'active' AND c.cost_type = 'BETRIEBSAUSG'
                    THEN """ + _MONTHLY_COST_EXPR + """
                    ELSE 0.0
                END
            ), 2) AS monthly_biz
        FROM vendor v
        LEFT JOIN category c ON c.id = v.category_id
    """) as cur:
        row = await cur.fetchone()

    monthly_biz  = float(row['monthly_biz'] or 0)
    active_count = int(row['active_count'] or 0)
    yearly_biz   = round(monthly_biz * 12, 2)

    return [
        MetricResult(
            key='plan_monthly_biz',
            label='Plan: Monatliche Kosten',
            value=monthly_biz,
            subtitle='{:,.0f} EUR / Jahr (Hochrechnung)'.format(yearly_biz).replace(',', '.'),
            format='currency',
        ),
        MetricResult(
            key='plan_active_vendors',
            label='Aktive Lieferanten',
            value=float(active_count),
            subtitle='{} gekundigt, {} pausiert'.format(row['cancelled_count'], row['paused_count']),
            format='number',
        ),
    ]


async def _fetch_actual_metrics(db: aiosqlite.Connection, year: int) -> List[MetricResult]:
    """Ist-Werte: alle erfassten Betriebsausgaben (Bankimport + manuelle Eigenbelege).
    Abgrenzung erfolgt ausschliesslich ueber cost_type='BETRIEBSAUSG'."""
    async with db.execute("""
        SELECT
            COUNT(*)                                    AS total_bookings,
            COUNT(DISTINCT e.month)                    AS covered_months,
            MIN(e.month)                               AS first_month,
            MAX(e.month)                               AS last_month,
            ROUND(SUM(e.amount_netto * v.biz_share), 2) AS actual_biz
        FROM expense e
        JOIN vendor v ON v.id = e.vendor_id
        LEFT JOIN category c ON c.id = v.category_id
        WHERE e.year = ?
          AND c.cost_type = 'BETRIEBSAUSG'
    """, (year,)) as cur:
        row = await cur.fetchone()

    covered = int(row['covered_months'] or 0)
    actual  = float(row['actual_biz'] or 0)

    if covered == 0:
        return [
            MetricResult(
                key='actual_no_data',
                label='Ist {}: Keine Daten'.format(year),
                value=0.0,
                subtitle='Noch keine Buchungen fuer {} erfasst'.format(year),
                format='currency',
            ),
        ]

    # Defensiver Zugriff: month-Werte auf 1-12 clampen
    # (Schutz gegen fehlerhafte CSV-Imports mit month=0 oder month=13)
    def _safe_month(val: object) -> int:
        m = int(val or 1)
        return max(1, min(12, m))

    first = _MONTH_DE[_safe_month(row['first_month']) - 1]
    last  = _MONTH_DE[_safe_month(row['last_month'])  - 1]
    period = '{}-{} {}'.format(first, last, year) if first != last else '{} {}'.format(first, year)

    return [
        MetricResult(
            key='actual_biz_ytd',
            label='Ist: Betriebsausgaben {}'.format(period),
            value=actual,
            subtitle='{} Buchungen, {} Monate mit Daten'.format(int(row['total_bookings']), covered),
            format='currency',
        ),
    ]


async def _fetch_operational_metrics(db: aiosqlite.Connection, year: int) -> List[MetricResult]:
    """Systemzustand: offene Buchungen des gewaehlten Jahres.

    JAHRES-GESCOPT (konsistent zu den uebrigen Jahres-KPIs actual_biz_ytd/over_plan_vendors
    UND zur Drilldown-Zielseite Bookings, die immer auf den selektierten Jahrgang filtert):
    bank_transaction traegt eine `year`-Spalte (Migration 010, idx_bt_year). Frueher zaehlte
    dieser KPI jahresuebergreifend - dann landete der Klick auf eine jahres-gescopte Liste,
    die den all-time-Zaehler nie spiegeln konnte.

    bank_transaction liegt in v2 (Schema via Migration 010). Die Tabelle existiert
    ab dieser Migration immer - der
    Guard prueft daher die ZEILENANZAHL DES JAHRES, nicht nur die Existenz. Gibt es fuer das
    Jahr gar keine Bankbewegungen (Tabelle leer, Demo-Seed ohne Bankdaten oder ein Jahr ohne
    Import), wird der KPI weggelassen - ehrlich kein Wert statt eines falschen 'Alle
    zugeordnet', das einen fehlenden Backfill bzw. ein datenleeres Jahr maskieren wuerde."""
    async with db.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='bank_transaction'"
    ) as cur:
        table_exists = await cur.fetchone()
    if not table_exists:
        return []

    # Keine Bankbewegungen FUER DAS JAHR -> KPI weglassen (kein gefaktes 0, das ein
    # datenleeres Jahr als 'alles zugeordnet' tarnt).
    async with db.execute(
        "SELECT COUNT(*) AS n FROM bank_transaction WHERE year = ?", (year,)
    ) as cur:
        total = int((await cur.fetchone())['n'] or 0)
    if total == 0:
        return []

    async with db.execute(
        "SELECT COUNT(*) AS n FROM bank_transaction WHERE status = 'unmatched' AND year = ?",
        (year,),
    ) as cur:
        row = await cur.fetchone()
    unmatched = int(row['n'] or 0)

    return [
        MetricResult(
            key='unmatched_bookings',
            label='Offene Buchungen',
            value=float(unmatched),
            subtitle='Alle zugeordnet' if unmatched == 0 else '{} noch zuzuordnen'.format(unmatched),
            format='number',
        ),
    ]


async def fetch_monthly_ist(v2_db: aiosqlite.Connection, year: int) -> List[Dict[str, Any]]:
    """Monatsweise biz_share-gewichtete Betriebsausgaben fuer Chart.
    Gleiche Semantik wie actual_biz_ytd: biz_share angewendet, BETRIEBSAUSG gefiltert,
    alle erfassten Buchungen (Bankimport + manuelle Eigenbelege).
    Gibt Liste von {month, ist_biz} zurueck, nur Monate mit Daten."""
    SQL = """
        SELECT e.month,
               ROUND(SUM(e.amount_netto * v.biz_share), 2) AS ist_biz
        FROM expense e
        JOIN vendor v ON v.id = e.vendor_id
        LEFT JOIN category c ON c.id = v.category_id
        WHERE e.year = ?
          AND c.cost_type = 'BETRIEBSAUSG'
        GROUP BY e.month
        ORDER BY e.month
    """
    async with v2_db.execute(SQL, (year,)) as cur:
        rows = await cur.fetchall()
    return [{'month': int(r['month']), 'ist_biz': float(r['ist_biz'] or 0)} for r in rows]


async def _fetch_comparison_metrics(v2_db: aiosqlite.Connection, year: int) -> List[MetricResult]:
    """
    Konservative Plan-vs-Ist KPI: Vendors die ihr Jahresbudget bereits ueberschritten haben.

    Konservativ bedeutet: nur zaehlen wenn ist_biz > plan_year + Toleranz (0.05 EUR).
    Kein Forecast, keine Hochrechnung. Auch bei Teiljahresdaten gilt:
    wer die volle Jahressumme bereits ueberschritten hat, hat sie ueberschritten.

    Nenner: aktive Vendors mit biz_share > 0 (private Vendors ausgeschlossen).
    Zähler: davon ist_biz > plan_year.

    Teiljahres-Hinweis: wird in subtitle kommuniziert wenn < 12 Importmonate.
    """
    SQL = """
        WITH expense_totals AS (
            SELECT e.vendor_id,
                   ROUND(SUM(e.amount_netto * v.biz_share), 2) AS ist_biz,
                   COUNT(DISTINCT e.month) AS months_covered,
                   MIN(e.month) AS first_month,
                   MAX(e.month) AS last_month
            FROM expense e
            JOIN vendor v ON v.id = e.vendor_id
            WHERE e.year = ?
            GROUP BY e.vendor_id
        ),
        vendor_plans AS (
            SELECT v.id,
                   CASE v.rhythm
                       WHEN 'monthly'  THEN ROUND(v.price_netto * 12 * v.biz_share, 2)
                       WHEN 'yearly'   THEN ROUND(v.price_netto      * v.biz_share, 2)
                       WHEN 'biannual' THEN ROUND(v.price_netto * 2  * v.biz_share, 2)
                       WHEN 'onetime'  THEN ROUND(v.price_netto      * v.biz_share, 2)
                       ELSE 0 END AS plan_year
            FROM vendor v
            LEFT JOIN category c ON c.id = v.category_id
            WHERE v.status = 'active' AND v.biz_share > 0 AND c.cost_type = 'BETRIEBSAUSG'
        )
        SELECT
            -- Nur Vendors mit plan_year > 0 im Nenner (Vendors ohne Planpreis bedeutungslos)
            COUNT(CASE WHEN vp.plan_year > 0 THEN 1 END)               AS total_vendors,
            COUNT(CASE WHEN vp.plan_year > 0
                        AND (COALESCE(et.ist_biz, 0) - vp.plan_year) > 0.05
                       THEN 1 END)                                     AS over_plan_count,
            MAX(COALESCE(et.months_covered, 0))                        AS max_months,
            MIN(CASE WHEN et.months_covered > 0 THEN et.first_month END) AS first_month,
            MAX(et.last_month)                                          AS last_month
        FROM vendor_plans vp
        LEFT JOIN expense_totals et ON et.vendor_id = vp.id
    """
    async with v2_db.execute(SQL, (year,)) as cur:
        row = await cur.fetchone()

    total      = int(row['total_vendors'] or 0)
    over_plan  = int(row['over_plan_count'] or 0)
    max_months = int(row['max_months'] or 0)

    if total == 0:
        return []

    # Zeitraum-Label fuer Subtitle
    first = _MONTH_DE[(int(row['first_month'] or 1) - 1)] if row['first_month'] else None
    last  = _MONTH_DE[(int(row['last_month']  or 1) - 1)] if row['last_month']  else None
    # P2.4-Fix: "vollständig" entfernt — max_months == 12 bedeutet nur dass ein
    # einzelner Vendor 12 Monate hat, nicht dass der Import vollständig ist.
    # Zeitraum-Hint zeigt den globalen Min-Max-Bereich als ungefähre Orientierung.
    period_hint = ''
    if first and last:
        if first == last:
            period_hint = ' ({})'.format(first)
        else:
            period_hint = ' ({}-{})'.format(first, last)

    return [
        MetricResult(
            key='over_plan_vendors',
            label='Jahresbudget bereits überschritten',
            value=float(over_plan),
            subtitle='von {} Biz-Vendors mit Plan > 0{}'.format(total, period_hint),
            format='number',
        ),
    ]


async def fetch_overview(
    year: int,
    v2_db: aiosqlite.Connection,
) -> Dict[str, Any]:
    # Alle Quellen liegen in v2, einschließlich bank_transaction (Migration 010).
    plan        = await _fetch_plan_metrics(v2_db)
    actual      = await _fetch_actual_metrics(v2_db, year)
    operational = await _fetch_operational_metrics(v2_db, year)
    comparison  = await _fetch_comparison_metrics(v2_db, year)
    return {
        'plan_metrics':        plan,
        'actual_metrics':      actual,
        'operational_metrics': operational,
        'comparison_metrics':  comparison,
    }
