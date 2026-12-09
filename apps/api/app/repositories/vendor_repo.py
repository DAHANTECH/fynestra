"""
Vendor-Repository: Liest Vendor-Daten aus der fynestra_v2.db.

Feldmapping:
- name           → v.name (v2: kein display_name)
- category_name  → JOIN category.name
- cost_type      → JOIN category.cost_type (BETRIEBSAUSG | PRIVATAUSG | GEMISCHT)
- status         → direkt
- rhythm         → v.rhythm (v2: kein rhythm_override, Wert bereits aufgeloest)
- price_netto    → v.price_netto (v2: kein price_override, Wert bereits aufgeloest)
- biz_share      → direkt; < 1.0 = gemischte private/betriebliche Nutzung
- monthly_cost   → price_netto × biz_share × Rhythmus-Faktor
- yearly_cost    → price_netto × biz_share × Jahres-Faktor (direkt, kein ×12-Fehler)
- has_override   → (price_is_manual OR rhythm_is_manual)
- ist_jahr       → Ist-Jahressumme: SUM(amount_netto * biz_share) WHERE cost_type='BETRIEBSAUSG'
                   Konsistent mit overview_repo actual_biz_ytd-Definition.
                   Ergibt 0 wenn Vendor kein BETRIEBSAUSG (gewollt).

Neu in Migration 007 (alle NULL-able):
  email, ust_idnr, iban, strasse, plz, ort, land, notes, url
"""
import uuid
import aiosqlite
from datetime import date
from typing import List, Optional
from dataclasses import dataclass

from app.repositories.audit_repo import append_audit, gesperrter_stand, lies_felder


@dataclass
class VendorResult:
    id: str
    name: str
    category_name: Optional[str]
    category_id: Optional[str]
    cost_type: Optional[str]   # BETRIEBSAUSG | PRIVATAUSG | GEMISCHT
    status: str
    rhythm: str
    price_netto: float
    monthly_cost: float
    yearly_cost: float
    biz_share: float
    has_override: bool         # price_override OR rhythm_override ist gesetzt
    # Buchhaltungsfelder (Migration 007)
    email: Optional[str]
    ust_idnr: Optional[str]
    iban: Optional[str]
    strasse: Optional[str]
    plz: Optional[str]
    ort: Optional[str]
    land: Optional[str]
    notes: Optional[str]
    url: Optional[str]
    # Ist-Jahressumme (jahresspezifisch, biz_share-gewichtet, nur BETRIEBSAUSG)
    ist_jahr: float
    # Brutto-Varianten (ungewichtet) - fuer die betrieblich<->brutto-Umschaltung im UI.
    # monthly_cost_brutto / yearly_cost_brutto: wie monthly_cost/yearly_cost, aber OHNE
    #   * biz_share (voller Abopreis laut Stammdaten).
    # ist_jahr_brutto: SUM(amount_netto) des Lieferanten im Jahr - OHNE biz_share UND
    #   OHNE cost_type-Filter, also der volle real gebuchte Betrag (auch privat/gemischt).
    #   Daher gilt immer ist_jahr_brutto >= ist_jahr.
    monthly_cost_brutto: float
    yearly_cost_brutto: float
    ist_jahr_brutto: float
    # Ausgaben-Typ (Migration 009): abo | einmalig | steuer
    ausgaben_typ: str
    # Datum der letzten Buchung (all-time, unabhaengig vom Jahr-Filter).
    # NULL wenn noch keine Buchung erfasst.
    last_expense_date: Optional[str]


_SELECT_SQL = """
    SELECT
        v.id,
        v.name                                          AS name,
        c.name                                          AS category_name,
        v.category_id,
        c.cost_type,
        v.status,
        v.rhythm                                        AS rhythm,
        v.price_netto                                   AS price_netto,
        v.biz_share,
        (v.price_is_manual OR v.rhythm_is_manual)       AS has_override,

        v.email,
        v.ust_idnr,
        v.iban,
        v.strasse,
        v.plz,
        v.ort,
        v.land,
        v.notes,
        v.url,

        CASE v.rhythm
            WHEN 'monthly'  THEN ROUND(v.price_netto * v.biz_share, 2)
            WHEN 'yearly'   THEN ROUND(v.price_netto / 12.0 * v.biz_share, 2)
            WHEN 'biannual' THEN ROUND(v.price_netto / 6.0  * v.biz_share, 2)
            ELSE 0.0
        END AS monthly_cost,

        CASE v.rhythm
            WHEN 'monthly'  THEN ROUND(v.price_netto * 12  * v.biz_share, 2)
            WHEN 'yearly'   THEN ROUND(v.price_netto        * v.biz_share, 2)
            WHEN 'biannual' THEN ROUND(v.price_netto * 2   * v.biz_share, 2)
            WHEN 'onetime'  THEN ROUND(v.price_netto        * v.biz_share, 2)
            ELSE 0.0
        END AS yearly_cost,

        -- Ist-Jahressumme: biz_share-gewichtet, nur BETRIEBSAUSG-Vendors.
        -- Datumsfilter: date_from/date_to wenn gesetzt, sonst e.year = :year.
        COALESCE((
            SELECT ROUND(SUM(e.amount_netto * v.biz_share), 2)
            FROM expense e
            WHERE e.vendor_id = v.id
              AND ({date_filter})
              AND c.cost_type = 'BETRIEBSAUSG'
        ), 0) AS ist_jahr,

        -- Brutto-Plan: gleiche Rhythmus-Faktoren wie oben, aber OHNE * biz_share.
        CASE v.rhythm
            WHEN 'monthly'  THEN ROUND(v.price_netto, 2)
            WHEN 'yearly'   THEN ROUND(v.price_netto / 12.0, 2)
            WHEN 'biannual' THEN ROUND(v.price_netto / 6.0, 2)
            ELSE 0.0
        END AS monthly_cost_brutto,

        CASE v.rhythm
            WHEN 'monthly'  THEN ROUND(v.price_netto * 12, 2)
            WHEN 'yearly'   THEN ROUND(v.price_netto,      2)
            WHEN 'biannual' THEN ROUND(v.price_netto * 2,  2)
            WHEN 'onetime'  THEN ROUND(v.price_netto,      2)
            ELSE 0.0
        END AS yearly_cost_brutto,

        -- Brutto-Ist: voller real gebuchter Betrag, OHNE biz_share/cost_type-Filter.
        COALESCE((
            SELECT ROUND(SUM(e.amount_netto), 2)
            FROM expense e
            WHERE e.vendor_id = v.id
              AND ({date_filter})
        ), 0) AS ist_jahr_brutto,

        COALESCE(v.ausgaben_typ, 'abo') AS ausgaben_typ,

        -- Datum der letzten Buchung (all-time, nicht jahresgefiltert).
        (SELECT MAX(e.date) FROM expense e WHERE e.vendor_id = v.id) AS last_expense_date

    FROM vendor v
    LEFT JOIN category c ON c.id = v.category_id
"""


def _render_select_sql(date_filter_sql: str) -> str:
    return _SELECT_SQL.format(date_filter=date_filter_sql)


async def fetch_vendors(
    db: aiosqlite.Connection,
    status: Optional[str] = None,
    search: Optional[str] = None,
    category_id: Optional[str] = None,
    year: Optional[int] = None,
    date_from: Optional[str] = None,  # ISO YYYY-MM-DD, überschreibt year fuer Expense-Filter
    date_to: Optional[str] = None,    # ISO YYYY-MM-DD
) -> List[VendorResult]:
    """Liest alle Vendors inkl. Buchhaltungsfelder und ist_jahr/ist_jahr_brutto.

    Datumsfilter fuer Expense-Subqueries:
      - date_from/date_to gesetzt: e.date BETWEEN :date_from AND :date_to
      - sonst: e.year = :year (Fallback, Default = aktuelles Jahr)
    """
    if year is None:
        year = date.today().year

    # Expense-Datumsfilter: date_from/date_to haben Vorrang vor year
    if date_from and date_to:
        date_filter_sql = 'e.date BETWEEN :date_from AND :date_to'
    else:
        date_filter_sql = 'e.year = :year'

    conditions: List[str] = []
    named_params: dict = {'year': year}
    if date_from:
        named_params['date_from'] = date_from
    if date_to:
        named_params['date_to'] = date_to

    if status:
        conditions.append('v.status = :status')
        named_params['status'] = status

    if category_id:
        conditions.append('v.category_id = :category_id')
        named_params['category_id'] = category_id

    if search:
        conditions.append(
            "(LOWER(v.name) LIKE :search OR LOWER(COALESCE(c.name, '')) LIKE :search)"
        )
        named_params['search'] = '%{}%'.format(search.lower())

    where = 'WHERE {}'.format(' AND '.join(conditions)) if conditions else ''
    sql = _render_select_sql(date_filter_sql) + ' {} ORDER BY v.name'.format(where)

    async with db.execute(sql, named_params) as cur:
        rows = await cur.fetchall()

    return [
        VendorResult(
            id=str(r['id']),
            name=str(r['name']),
            category_name=r['category_name'],
            category_id=r['category_id'],
            cost_type=r['cost_type'],
            status=str(r['status']),
            rhythm=str(r['rhythm']),
            price_netto=float(r['price_netto'] or 0),
            monthly_cost=float(r['monthly_cost'] or 0),
            yearly_cost=float(r['yearly_cost'] or 0),
            biz_share=float(r['biz_share']) if r['biz_share'] is not None else 1.0,
            has_override=bool(r['has_override']),
            email=r['email'],
            ust_idnr=r['ust_idnr'],
            iban=r['iban'],
            strasse=r['strasse'],
            plz=r['plz'],
            ort=r['ort'],
            land=r['land'],
            notes=r['notes'],
            url=r['url'],
            ist_jahr=float(r['ist_jahr'] or 0),
            monthly_cost_brutto=float(r['monthly_cost_brutto'] or 0),
            yearly_cost_brutto=float(r['yearly_cost_brutto'] or 0),
            ist_jahr_brutto=float(r['ist_jahr_brutto'] or 0),
            ausgaben_typ=str(r['ausgaben_typ'] or 'abo'),
            last_expense_date=r['last_expense_date'],
        )
        for r in rows
    ]


_OVER_PLAN_SQL = """
    WITH ist AS (
        SELECT e.vendor_id,
               ROUND(SUM(e.amount_netto) * v.biz_share, 2) AS ist_biz,
               ROUND(SUM(e.amount_netto), 2)               AS ist_brutto
        FROM expense e
        JOIN vendor v ON v.id = e.vendor_id
        WHERE e.year = ?
        GROUP BY e.vendor_id, v.biz_share
    )
    SELECT
        v.id,
        v.name,
        c.name    AS category_name,
        v.category_id,
        c.cost_type,
        v.status,
        v.rhythm,
        v.price_netto,
        v.biz_share,
        (v.price_is_manual OR v.rhythm_is_manual) AS has_override,
        CASE v.rhythm
            WHEN 'monthly'  THEN ROUND(v.price_netto * v.biz_share,        2)
            WHEN 'yearly'   THEN ROUND(v.price_netto / 12.0 * v.biz_share, 2)
            WHEN 'biannual' THEN ROUND(v.price_netto / 6.0  * v.biz_share, 2)
            ELSE 0 END AS monthly_cost,
        CASE v.rhythm
            WHEN 'monthly'  THEN ROUND(v.price_netto * 12 * v.biz_share, 2)
            WHEN 'yearly'   THEN ROUND(v.price_netto       * v.biz_share, 2)
            WHEN 'biannual' THEN ROUND(v.price_netto * 2   * v.biz_share, 2)
            WHEN 'onetime'  THEN ROUND(v.price_netto       * v.biz_share, 2)
            ELSE 0 END AS yearly_cost,
        CASE v.rhythm
            WHEN 'monthly'  THEN ROUND(v.price_netto * 12 * v.biz_share, 2)
            WHEN 'yearly'   THEN ROUND(v.price_netto       * v.biz_share, 2)
            WHEN 'biannual' THEN ROUND(v.price_netto * 2   * v.biz_share, 2)
            WHEN 'onetime'  THEN ROUND(v.price_netto       * v.biz_share, 2)
            ELSE 0 END AS plan_year,
        -- ist_jahr konsistent zu fetch_vendors: biz_share-gewichtete Ist-Summe.
        -- ist.ist_biz ist bereits biz_share-gewichtet; Vendors sind hier per
        -- WHERE auf BETRIEBSAUSG gefiltert, also dieselbe Ist-Definition.
        COALESCE(ist.ist_biz, 0) AS ist_jahr,
        -- Brutto-Varianten (ungewichtet), konsistent zu _SELECT_SQL.
        CASE v.rhythm
            WHEN 'monthly'  THEN ROUND(v.price_netto,        2)
            WHEN 'yearly'   THEN ROUND(v.price_netto / 12.0, 2)
            WHEN 'biannual' THEN ROUND(v.price_netto / 6.0,  2)
            ELSE 0 END AS monthly_cost_brutto,
        CASE v.rhythm
            WHEN 'monthly'  THEN ROUND(v.price_netto * 12, 2)
            WHEN 'yearly'   THEN ROUND(v.price_netto,      2)
            WHEN 'biannual' THEN ROUND(v.price_netto * 2,  2)
            WHEN 'onetime'  THEN ROUND(v.price_netto,      2)
            ELSE 0 END AS yearly_cost_brutto,
        COALESCE(ist.ist_brutto, 0) AS ist_jahr_brutto,
        COALESCE(v.ausgaben_typ, 'abo') AS ausgaben_typ,
        (SELECT MAX(e.date) FROM expense e WHERE e.vendor_id = v.id) AS last_expense_date
    FROM vendor v
    LEFT JOIN category c ON c.id = v.category_id
    LEFT JOIN ist        ON ist.vendor_id = v.id
    WHERE v.status = 'active'
      AND v.biz_share > 0
      -- Identische Abgrenzung wie der over_plan_vendors-KPI (overview_repo
      -- vendor_plans): nur Betriebsausgaben, sonst zeigt der Drilldown
      -- private/gemischte Vendors, die der KPI ausschliesst.
      AND c.cost_type = 'BETRIEBSAUSG'
      -- Nur Vendors mit echtem Planpreis (plan_year > 0)
      -- Vendors ohne Planpreis (price_netto=0) werden ausgeschlossen
      AND CASE v.rhythm
              WHEN 'monthly'  THEN ROUND(v.price_netto * 12 * v.biz_share, 2)
              WHEN 'yearly'   THEN ROUND(v.price_netto       * v.biz_share, 2)
              WHEN 'biannual' THEN ROUND(v.price_netto * 2   * v.biz_share, 2)
              WHEN 'onetime'  THEN ROUND(v.price_netto       * v.biz_share, 2)
              ELSE 0 END > 0
      AND (COALESCE(ist.ist_biz, 0) -
           CASE v.rhythm
               WHEN 'monthly'  THEN ROUND(v.price_netto * 12 * v.biz_share, 2)
               WHEN 'yearly'   THEN ROUND(v.price_netto       * v.biz_share, 2)
               WHEN 'biannual' THEN ROUND(v.price_netto * 2   * v.biz_share, 2)
               WHEN 'onetime'  THEN ROUND(v.price_netto       * v.biz_share, 2)
               ELSE 0 END) > 0.05
    ORDER BY v.name
"""


async def fetch_vendors_over_plan(
    v2_db: aiosqlite.Connection,
    year: int,
) -> List[VendorResult]:
    """Gibt aktive Biz-Vendors zurück die ihr Jahresbudget bereits überschritten haben.
    Liest aus fynestra_v2.db (vendor + expense + category).
    Gleiche VendorResult-Shape wie fetch_vendors() — frontend-kompatibel."""
    async with v2_db.execute(_OVER_PLAN_SQL, (year,)) as cur:
        rows = await cur.fetchall()

    return [
        VendorResult(
            id=str(r['id']),
            name=str(r['name']),
            category_name=r['category_name'],
            category_id=r['category_id'],
            cost_type=r['cost_type'],
            status=str(r['status']),
            rhythm=str(r['rhythm']),
            price_netto=float(r['price_netto'] or 0),
            monthly_cost=float(r['monthly_cost'] or 0),
            yearly_cost=float(r['yearly_cost'] or 0),
            biz_share=float(r['biz_share']) if r['biz_share'] is not None else 1.0,
            has_override=bool(r['has_override']),
            # Kontaktfelder nicht im over-plan-Query (Filter-KPI, keine Detailansicht) — Defaults
            email=None, ust_idnr=None, iban=None,
            strasse=None, plz=None, ort=None, land=None,
            notes=None, url=None,
            ist_jahr=float(r['ist_jahr'] or 0),
            monthly_cost_brutto=float(r['monthly_cost_brutto'] or 0),
            yearly_cost_brutto=float(r['yearly_cost_brutto'] or 0),
            ist_jahr_brutto=float(r['ist_jahr_brutto'] or 0),
            ausgaben_typ=str(r['ausgaben_typ'] or 'abo'),
            last_expense_date=r['last_expense_date'],
        )
        for r in rows
    ]


def _map_result(r, biz_share_fallback: float = 1.0) -> VendorResult:
    """Mappt eine _SELECT_SQL-Zeile auf VendorResult.
    Genutzt von fetch_vendor_by_id (Einzelabruf nach Schreibaktion)."""
    return VendorResult(
        id=str(r['id']),
        name=str(r['name']),
        category_name=r['category_name'],
        category_id=r['category_id'],
        cost_type=r['cost_type'],
        status=str(r['status']),
        rhythm=str(r['rhythm']),
        price_netto=float(r['price_netto'] or 0),
        monthly_cost=float(r['monthly_cost'] or 0),
        yearly_cost=float(r['yearly_cost'] or 0),
        biz_share=float(r['biz_share']) if r['biz_share'] is not None else biz_share_fallback,
        has_override=bool(r['has_override']),
        email=r['email'],
        ust_idnr=r['ust_idnr'],
        iban=r['iban'],
        strasse=r['strasse'],
        plz=r['plz'],
        ort=r['ort'],
        land=r['land'],
        notes=r['notes'],
        url=r['url'],
        ist_jahr=float(r['ist_jahr'] or 0),
        monthly_cost_brutto=float(r['monthly_cost_brutto'] or 0),
        yearly_cost_brutto=float(r['yearly_cost_brutto'] or 0),
        ist_jahr_brutto=float(r['ist_jahr_brutto'] or 0),
            ausgaben_typ=str(r['ausgaben_typ'] or 'abo'),
            last_expense_date=r['last_expense_date'],
    )


async def fetch_vendor_by_id(
    db: aiosqlite.Connection,
    vendor_id: str,
    year: Optional[int] = None,
) -> Optional[VendorResult]:
    """Liest genau einen Vendor inkl. abgeleiteter Felder + ist_jahr.
    Gibt None zurueck, wenn kein Vendor mit der id existiert.
    Wiederverwendet _SELECT_SQL (gleiche Semantik wie die Liste)."""
    if year is None:
        year = date.today().year
    sql = '{} WHERE v.id = :id'.format(_render_select_sql('e.year = :year'))
    async with db.execute(sql, {'year': year, 'id': vendor_id}) as cur:
        row = await cur.fetchone()
    if row is None:
        return None
    return _map_result(row)


# Spalten, die ueber das Formular schreibbar sind.
# Hinweis zu den manuellen Flags:
# - is_manual (Migration 003): Herkunft des Datensatzes. Wird beim Anlegen auf 1
#   gesetzt (siehe create_vendor) - ein per Formular angelegter Lieferant ist
#   per Definition manuell, nicht importiert.
# - price_is_manual / rhythm_is_manual (Migration 004): bedeuten "Wert weicht vom
#   CSV-Import ab". Bleiben bei 0 - ein manuell angelegter Lieferant hat keinen
#   Import-Baseline, ein Override-Flag waere hier fachlich falsch.
_WRITABLE_FIELDS = (
    'name', 'category_id', 'status', 'rhythm', 'price_netto', 'biz_share',
    'email', 'ust_idnr', 'iban', 'strasse', 'plz', 'ort', 'land', 'notes', 'url',
    'ausgaben_typ',
)


async def category_exists(db: aiosqlite.Connection, category_id: str) -> bool:
    """Prueft, ob eine category-id existiert (FK-Vorpruefung fuer klare 422
    statt generischem IntegrityError)."""
    async with db.execute('SELECT 1 FROM category WHERE id = ?', (category_id,)) as cur:
        return await cur.fetchone() is not None


async def create_vendor(
    db: aiosqlite.Connection,
    data: dict,
    year: Optional[int] = None,
) -> VendorResult:
    """Legt einen Vendor an und gibt ihn frisch gelesen zurueck.
    data enthaelt die bereits validierten Felder aus der Route (Pydantic).
    Commit uebernimmt get_v2_db (P2.5)."""
    new_id = str(uuid.uuid4())
    # is_manual=1: per Formular angelegter Lieferant ist manuell, nicht importiert.
    cols = ['id', 'is_manual'] + [f for f in _WRITABLE_FIELDS if f in data]
    placeholders = ', '.join(':{}'.format(c) for c in cols)
    params = {c: data.get(c) for c in cols}
    params['id'] = new_id
    params['is_manual'] = 1
    sql = 'INSERT INTO vendor ({}) VALUES ({})'.format(', '.join(cols), placeholders)
    await db.execute(sql, params)
    # Land, biz_share und Kategorie bestimmen die Vorsteuer: jede Stammdatenänderung ins
    # audit_log (ADR-015), atomar mit dem Schreibvorgang (get_v2_db committet am Ende).
    await append_audit(db, entity_type='vendor', entity_id=new_id, action='create',
                       after={c: params[c] for c in cols if c not in ('id', 'is_manual')})
    result = await fetch_vendor_by_id(db, new_id, year=year)
    assert result is not None  # gerade eingefuegt
    return result


async def update_vendor(
    db: aiosqlite.Connection,
    vendor_id: str,
    data: dict,
    year: Optional[int] = None,
) -> Optional[VendorResult]:
    """Aktualisiert einen Vendor (Vollupdate ueber das Formular).
    Gibt None zurueck, wenn die id nicht existiert (Route -> 404).
    Setzt updated_at explizit (DEFAULT greift nur beim INSERT)."""
    set_cols = [f for f in _WRITABLE_FIELDS if f in data]
    if not set_cols:
        # Nichts zu schreiben: existierenden Stand zurueckgeben (oder None bei 404)
        return await fetch_vendor_by_id(db, vendor_id, year=year)
    # Vorher-Stand erst nach dem Erwerb der Schreibsperre lesen, sonst kann ein paralleles
    # Speichern dazwischen den Vergleich verfälschen (Codex P2).
    vorher = await gesperrter_stand(db, 'vendor', vendor_id, set_cols)
    if vorher is None:
        return None
    set_clause = ', '.join('{} = :{}'.format(c, c) for c in set_cols)
    params = {c: data.get(c) for c in set_cols}
    params['id'] = vendor_id
    sql = "UPDATE vendor SET {}, updated_at = datetime('now') WHERE id = :id".format(set_clause)
    cur = await db.execute(sql, params)
    if cur.rowcount == 0:
        return None
    # Nur tatsächlich geänderte Felder ins audit_log; ein Speichern ohne Änderung schreibt nichts.
    nachher = await lies_felder(db, 'vendor', vendor_id, set_cols)
    geaendert = [f for f in set_cols if vorher.get(f) != nachher.get(f)]
    if geaendert:
        await append_audit(db, entity_type='vendor', entity_id=vendor_id, action='update',
                           before={f: vorher.get(f) for f in geaendert},
                           after={f: nachher.get(f) for f in geaendert})
    return await fetch_vendor_by_id(db, vendor_id, year=year)


async def count_vendor_expenses(db: aiosqlite.Connection, vendor_id: str) -> int:
    """Anzahl verknuepfter Buchungen - Basis fuer den DELETE-Guard."""
    async with db.execute(
        'SELECT COUNT(*) AS n FROM expense WHERE vendor_id = ?', (vendor_id,)
    ) as cur:
        row = await cur.fetchone()
    return int(row['n']) if row else 0


async def vendor_exists(db: aiosqlite.Connection, vendor_id: str) -> bool:
    async with db.execute('SELECT 1 FROM vendor WHERE id = ?', (vendor_id,)) as cur:
        return await cur.fetchone() is not None


async def delete_vendor(db: aiosqlite.Connection, vendor_id: str) -> int:
    """Loescht einen Vendor ohne verknuepfte Buchungen.
    Gibt die geloeschte Zeilenzahl zurueck (0 = nicht gefunden, 1 = geloescht).
    Der Buchungs-Guard (409) liegt in der Route; FK ON DELETE RESTRICT ist
    der DB-seitige Backstop und kann hier als IntegrityError hochschlagen."""
    vorher = await gesperrter_stand(db, 'vendor', vendor_id, list(_WRITABLE_FIELDS))
    if vorher is None:
        return 0
    cur = await db.execute('DELETE FROM vendor WHERE id = ?', (vendor_id,))
    if cur.rowcount:
        await append_audit(db, entity_type='vendor', entity_id=vendor_id, action='tombstone',
                           before=vorher)
    return cur.rowcount
