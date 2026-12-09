"""Sicherheitsnetz der Sperre für die Versandherkunft (Plan Versandherkunft, P2-1).

Zwei Wege liessen einen Ausgangsumsatz bisher unbemerkt falsch oder gar nicht in die Meldung:

1. Warenherkunft Österreich ohne Meldungsweg. Die deutsche Sperre schloss jede AT-Herkunft aus,
   weil sie in die österreichische UVA gehört - der AT-Ledger kennt aber keinen Fall für eine
   Lieferung ab Österreich ins Drittland. Eine Palette in die Schweiz fiel damit still aus
   beiden Meldungen.
2. Zielland-Abweichung zum Shop. Zwei Januar-Belege standen mit Zielland Schweiz als Ausfuhr in
   Kz 43, obwohl die Ware nach Deutschland ging und 19 % deutsche USt trug. Die Sperre sah das
   nicht, weil der Beleg klassifiziert war.
"""
import aiosqlite
import pytest

from app.repositories.tax_package_bundle_repo import prüfe_offene_punkte
from app.repositories.tax_report_repo import fetch_unklassifizierte_ausgangsumsaetze
from app.services.woocommerce_customer_sync import WooCustomerSyncResult, _group_orders_by_email

AUGUST = ('2026-08-01', '2026-09-01')
JANUAR = ('2026-01-01', '2026-02-01')
DEZEMBER_2025 = ('2025-12-01', '2026-01-01')

_SCHEMA = """
    CREATE TABLE vendor (id TEXT PRIMARY KEY, name TEXT, land TEXT, biz_share REAL, category_id TEXT);
    CREATE TABLE category (id TEXT PRIMARY KEY, name TEXT, cost_type TEXT);
    CREATE TABLE category_account_map (id TEXT PRIMARY KEY, category_id TEXT, account_id TEXT,
                                       ustva_kz TEXT, is_default INTEGER);
    CREATE TABLE account (id TEXT PRIMARY KEY, account_number TEXT, name TEXT, skr_variant TEXT);
    CREATE TABLE tax_rate (id TEXT PRIMARY KEY, rate REAL, treatment TEXT, ustva_kz_vorsteuer TEXT,
                           ustva_kz_base TEXT, ustva_kz_tax TEXT, country TEXT, valid_from TEXT);
    CREATE TABLE customer (id TEXT PRIMARY KEY, name TEXT, land TEXT, ust_idnr TEXT);
    CREATE TABLE belegtransaktion (
        id TEXT PRIMARY KEY, type TEXT, vendor_id TEXT, customer_id TEXT, date TEXT,
        invoice_number TEXT, netto REAL, brutto REAL, ust_amount REAL, ust_rate REAL,
        tax_rate_id TEXT, source TEXT, beleg_path TEXT, external_id TEXT,
        description TEXT, is_cancelled INTEGER DEFAULT 0,
        billing_land TEXT, shipment_origin TEXT, needs_review INTEGER DEFAULT 0,
        year INTEGER, shipment_origin_state TEXT, payment_status TEXT);
    CREATE TABLE vat_entry (id TEXT PRIMARY KEY, belegtransaktion_id TEXT, role TEXT);
"""
_SNAPSHOT = """
    CREATE TABLE customer_order_snapshot (
        id TEXT PRIMARY KEY, customer_id TEXT, source TEXT, external_order_id TEXT,
        status TEXT, paid INTEGER DEFAULT 0 {lieferland});
"""


async def _db(mit_lieferland_spalte: bool = True) -> aiosqlite.Connection:
    db = await aiosqlite.connect(':memory:')
    await db.executescript(_SCHEMA + _SNAPSHOT.format(
        lieferland=', lieferland TEXT' if mit_lieferland_spalte else ''))
    return db


async def _umsatz(db, beleg_id: str, datum: str, netto: float, *, ust: float = 0.0,
                  land: str | None = None, herkunft: str | None = None,
                  rate: str | None = None, status: str = 'completed',
                  lieferland: str | None = None, ledger: bool = False,
                  lieferland_spalte: bool = True) -> None:
    """Ein WooCommerce-Umsatz mit Snapshot; `ledger` legt eine Ausgangszeile im AT-Ledger an."""
    await db.execute(
        'INSERT INTO belegtransaktion (id, type, date, netto, brutto, ust_amount, tax_rate_id, '
        "source, external_id, billing_land, shipment_origin, year) VALUES "
        "(?, 'income', ?, ?, ?, ?, ?, 'woocommerce', ?, ?, ?, ?)",
        (beleg_id, datum, netto, round(netto + ust, 2), ust, rate, beleg_id, land, herkunft,
         int(datum[:4])))
    if lieferland_spalte:
        await db.execute(
            'INSERT INTO customer_order_snapshot (id, customer_id, source, external_order_id, '
            "status, paid, lieferland) VALUES (?, 'k', 'woocommerce', ?, ?, 1, ?)",
            (f's-{beleg_id}', beleg_id, status, lieferland))
    else:
        await db.execute(
            'INSERT INTO customer_order_snapshot (id, customer_id, source, external_order_id, '
            "status, paid) VALUES (?, 'k', 'woocommerce', ?, ?, 1)",
            (f's-{beleg_id}', beleg_id, status))
    if ledger:
        await db.execute("INSERT INTO vat_entry VALUES (?, ?, 'output')", (f've-{beleg_id}', beleg_id))
    await db.commit()


@pytest.fixture
async def db():
    """Eine fehlgeschlagene Assertion darf die Verbindung nicht offen lassen, sonst hängt der
    Testprozess beim Beenden am aiosqlite-Thread."""
    verbindung = await _db()
    yield verbindung
    await verbindung.close()


@pytest.fixture
async def db_ohne_lieferland():
    verbindung = await _db(mit_lieferland_spalte=False)
    yield verbindung
    await verbindung.close()


def _arten(befund) -> list[str]:
    return [g.art for g in befund.gruende]


@pytest.mark.asyncio
async def test_lieferung_ab_österreich_in_die_schweiz_ohne_meldungsweg_sperrt(db):
    """Die Palette ab Österreich in die Schweiz hat keinen Ledger-Fall und darf nicht still fehlen."""
    await _umsatz(db, 'palette', '2026-08-11', 6300.00, land='CH', herkunft='AT', lieferland='CH')
    befund = await prüfe_offene_punkte(db, AUGUST)
    assert befund.nicht_bestimmt == 1
    assert _arten(befund) == ['ausgang_at_ohne_meldung']
    assert 'Österreich' in befund.gruende[0].text


@pytest.mark.asyncio
async def test_lieferung_ab_österreich_nach_österreich_sperrt_nicht(db):
    """Fall 2 steht im AT-Ledger (Kz 022) und gehört nicht in die deutsche Sperre."""
    await _umsatz(db, 'at-at', '2026-08-10', 1200.00, ust=240.00, land='AT', herkunft='AT',
                  lieferland='AT', ledger=True)
    befund = await prüfe_offene_punkte(db, AUGUST)
    assert befund.nicht_bestimmt == 0
    assert befund.gruende == ()


@pytest.mark.asyncio
async def test_herkunft_österreich_ohne_zielland_und_ohne_ledger_sperrt(db):
    """Ohne Zielland gibt es ebenfalls keinen Ledger-Fall - gemessen wird die Invariante, nicht
    eine Länderliste."""
    await _umsatz(db, 'at-leer', '2026-08-05', 500.00, herkunft='AT')
    befund = await prüfe_offene_punkte(db, AUGUST)
    assert _arten(befund) == ['ausgang_at_ohne_meldung']


@pytest.mark.asyncio
async def test_bezahlte_lieferung_ab_österreich_ohne_snapshot_zeile_sperrt(db):
    """Der Ledger realisiert einen bezahlten Beleg auch ohne Snapshot-Zeile (Rückfall in
    rebuild_vat_entries). Misst die Sperre enger, fällt genau dieser AT-Beleg ins Drittland wieder
    still aus beiden Meldungen."""
    await db.execute(
        "INSERT INTO belegtransaktion (id, type, date, netto, brutto, ust_amount, source, "
        "external_id, billing_land, shipment_origin, year, payment_status) VALUES "
        "('ohne-snapshot', 'income', '2026-08-20', 900.0, 900.0, 0.0, 'woocommerce', "
        "'ohne-snapshot', 'CH', 'AT', 2026, 'paid')")
    await db.commit()
    befund = await prüfe_offene_punkte(db, AUGUST)
    assert _arten(befund) == ['ausgang_at_ohne_meldung']


@pytest.mark.asyncio
async def test_nicht_realisierte_lieferung_ab_österreich_sperrt_nicht(db):
    """Die Sperre misst auf derselben Grundgesamtheit wie die Kennzahlen: nur realisierte Umsätze."""
    await _umsatz(db, 'offen', '2026-08-11', 6300.00, land='CH', herkunft='AT', status='processing',
                  lieferland='CH')
    befund = await prüfe_offene_punkte(db, AUGUST)
    assert befund.nicht_bestimmt == 0


@pytest.mark.asyncio
async def test_zielland_abweichung_sperrt_auch_wenn_klassifiziert(db):
    """Der Januar-Fall: Zielland Schweiz, Ausfuhr, im Shop aber Lieferung nach Deutschland."""
    await _umsatz(db, 'januar', '2026-01-08', 903.78, ust=171.72, land='CH', rate='tr-de-ausfuhr',
                  lieferland='DE')
    befund = await prüfe_offene_punkte(db, JANUAR)
    assert befund.nicht_bestimmt == 1
    assert _arten(befund) == ['ausgang_zielland_abweichung']
    assert 'Zielland' in befund.gruende[0].text


@pytest.mark.asyncio
async def test_leeres_gespeichertes_zielland_gegen_shop_land_sperrt(db):
    """Ein leeres Zielland ist keine Übereinstimmung mit dem Lieferland des Shops."""
    await _umsatz(db, 'leer', '2026-01-05', 800.24, ust=152.05, rate='tr-de-19', lieferland='DE')
    befund = await prüfe_offene_punkte(db, JANUAR)
    assert _arten(befund) == ['ausgang_zielland_abweichung']


@pytest.mark.asyncio
async def test_gleiches_zielland_sperrt_nicht_auch_bei_anderer_schreibweise(db):
    await _umsatz(db, 'gleich', '2026-01-08', 903.78, ust=171.72, land='de ', rate='tr-de-19',
                  lieferland='DE')
    befund = await prüfe_offene_punkte(db, JANUAR)
    assert befund.nicht_bestimmt == 0


@pytest.mark.asyncio
async def test_ohne_gelesenes_lieferland_keine_aussage(db):
    """NULL im Snapshot heisst: der Shop wurde seit Migration 103 nicht gelesen. Daraus eine
    Abweichung zu machen, sperrte jeden Monat."""
    await _umsatz(db, 'ungelesen', '2026-01-08', 903.78, ust=171.72, land='CH',
                  rate='tr-de-ausfuhr', lieferland=None)
    befund = await prüfe_offene_punkte(db, JANUAR)
    assert befund.nicht_bestimmt == 0


@pytest.mark.asyncio
async def test_zielland_abweichung_vor_2026_sperrt_nicht(db):
    """2023 bis 2025: Zielland aus der Rechnungsadresse, gemeldet und gegen die FiBu abgestimmt."""
    await _umsatz(db, 'alt', '2025-12-29', 903.78, ust=171.72, rate='tr-de-19', lieferland='DE')
    befund = await prüfe_offene_punkte(db, DEZEMBER_2025)
    assert befund.nicht_bestimmt == 0


@pytest.mark.asyncio
async def test_beleg_mit_zwei_befunden_zählt_einmal_unter_der_zielland_abweichung(db):
    """Ein nicht klassifizierter Drittlandsumsatz mit falschem Zielland zählt genau einmal. Die
    OSS- und Drittland-Teilmengen der OSS-Sektion bleiben unverändert."""
    await _umsatz(db, 'doppelt', '2026-08-11', 120.00, land='CH', lieferland='DE')
    ergebnis = await fetch_unklassifizierte_ausgangsumsaetze(db, AUGUST)
    assert ergebnis['count'] == 1
    assert [b['teilmenge'] for b in ergebnis['belege']] == ['zielland_abweichung']
    assert ergebnis['drittland_count'] == 1
    assert ergebnis['eu_count'] == 0


@pytest.mark.asyncio
async def test_bestand_ohne_lieferland_spalte_prüft_nur_die_herkunft(db_ohne_lieferland):
    """Ein Bestand vor Migration 103 bricht nicht, er kennt nur die Zielland-Prüfung noch nicht."""
    db = db_ohne_lieferland
    await _umsatz(db, 'januar', '2026-01-08', 903.78, ust=171.72, land='CH', rate='tr-de-ausfuhr',
                  lieferland_spalte=False)
    await _umsatz(db, 'palette', '2026-01-20', 7000.00, land='CH', herkunft='AT',
                  lieferland_spalte=False)
    befund = await prüfe_offene_punkte(db, JANUAR)
    assert _arten(befund) == ['ausgang_at_ohne_meldung']


def test_sync_schreibt_das_lieferland_des_shops_in_den_snapshot():
    """Lieferadresse vor Rechnungsadresse, dieselbe Funktion wie für Herkunft und Zielland."""
    _, snapshots = _group_orders_by_email([
        {'id': 1, 'status': 'completed', 'total': '100',
         'billing': {'email': 'a@example.org', 'country': 'CH'}, 'shipping': {'country': 'DE'}},
        {'id': 2, 'status': 'completed', 'total': '100',
         'billing': {'email': 'b@example.org', 'country': 'AT'}, 'shipping': {'country': ''}},
        {'id': 3, 'status': 'completed', 'total': '100', 'billing': {'email': 'c@example.org'}},
    ], WooCustomerSyncResult())
    assert [s[-1] for s in snapshots] == ['DE', 'AT', None]
