"""Invariante: kein Beleg trägt zwei Steuerwahrheiten zugleich.

Ein Beleg mit österreichischer Warenherkunft (`shipment_origin = 'AT'`) erzeugt über
`vat_ledger.classify_vat_fall` einen AT-Ledger-Fall. Bekäme er zusätzlich eine deutsche
`tax_rate_id`, stünde derselbe Umsatz in beiden Ausgangsseiten - und der Widerspruch
wäre in keinem Report sichtbar, weil `fetch_belegliste` die `tax_rate_id` vor der
Ledger-Jurisdiktion prüft. Die Income-Regeln der Live-UVA-Klassifikation müssen deshalb
alle denselben Guard tragen.
"""
import sqlite3

from app.services.steuerpaket_native.live_uva_classification import (
    INLAND_19_ID,
    collect_income_actions,
)

SCHEMA = """
CREATE TABLE customer (id TEXT PRIMARY KEY, land TEXT, ust_idnr TEXT);
CREATE TABLE belegtransaktion (
  id TEXT PRIMARY KEY, type TEXT, customer_id TEXT, date TEXT, ust_rate REAL,
  tax_rate_id TEXT, is_cancelled INTEGER DEFAULT 0, shipment_origin TEXT, shipment_origin_state TEXT,
  billing_land TEXT, source TEXT
);
CREATE TABLE tax_rate (
  id TEXT PRIMARY KEY, country TEXT, rate REAL, treatment TEXT,
  valid_from TEXT, valid_to TEXT
);
"""


def _db(shipment_origin: str | None) -> sqlite3.Connection:
    con = sqlite3.connect(':memory:')
    con.executescript(SCHEMA)
    con.execute("INSERT INTO customer (id, land) VALUES ('c1', 'DE')")
    con.execute(
        "INSERT INTO tax_rate (id, country, rate, treatment, valid_from, valid_to)"
        " VALUES (?, 'DE', 0.19, 'inland_regelsatz', '2020-01-01', NULL)", (INLAND_19_ID,))
    con.execute(
        "INSERT INTO belegtransaktion"
        " (id, type, customer_id, date, ust_rate, tax_rate_id, is_cancelled, shipment_origin, source)"
        " VALUES ('b1', 'income', 'c1', '2026-05-04', 0.19, NULL, 0, ?, 'woocommerce')",
        (shipment_origin,))
    con.commit()
    return con


def test_income_de_19_erfasst_den_normalen_deutschen_ausgangsumsatz():
    # Bekannte deutsche Warenherkunft - seit dem Herkunfts-Guard die Voraussetzung dafuer,
    # dass ein WooCommerce-Beleg ab 2026 ueberhaupt automatisch klassifiziert wird.
    con = _db('DE')
    aktionen = [a for a in collect_income_actions(con, ['2026-Q2']) if a.rule == 'income_de_19']
    assert [a.target_id for a in aktionen] == ['b1']
    con.close()


def test_income_de_19_erfasst_belege_mit_deutscher_warenherkunft():
    # 'DE' ist seit dem Attribut-Slice ein tatsächlich vorkommender Wert und muss
    # genauso behandelt werden wie NULL - beides heisst "nicht aus Österreich".
    con = _db('DE')
    aktionen = [a for a in collect_income_actions(con, ['2026-Q2']) if a.rule == 'income_de_19']
    assert [a.target_id for a in aktionen] == ['b1']
    con.close()


def test_income_de_19_laesst_belege_mit_oesterreichischer_warenherkunft_aus():
    # ⛔ Die Invariante. Ohne diesen Guard bekäme der Beleg eine deutsche tax_rate_id,
    # obwohl er bereits als AT-Ledger-Fall zählt. income_de_19 war die einzige
    # Income-Regel ohne den Guard, den die Nachbarregeln längst tragen.
    con = _db('AT')
    aktionen = [a for a in collect_income_actions(con, ['2026-Q2']) if a.rule == 'income_de_19']
    assert aktionen == [], (
        'Ein Beleg mit österreichischer Warenherkunft darf keine deutsche '
        'tax_rate_id bekommen - sonst trägt er zwei Steuerwahrheiten.')
    con.close()


# ---------------------------------------------------------------------------
# Dieselbe Invariante an der zweiten Regel: eine Ausfuhr aus Österreich ist keine
# DEUTSCHE Ausfuhr nach § 4 Nr. 1a UStG. Der Fall ist real - `at-bei-at-ch` mit
# Lieferland CH ergibt Herkunft AT bei einem Schweizer Kunden.
# ---------------------------------------------------------------------------

AUSFUHR = 'tr-de-ausfuhr'

SCHEMA_AUSFUHR = SCHEMA + """
CREATE TABLE belegtransaktion_position (
  id TEXT PRIMARY KEY, belegtransaktion_id TEXT, product_id TEXT
);
CREATE TABLE product (id TEXT PRIMARY KEY, type TEXT);
"""


def _db_drittland(shipment_origin: str | None,
                  zustand: str | None = None) -> sqlite3.Connection:
    con = sqlite3.connect(':memory:')
    con.executescript(SCHEMA_AUSFUHR)
    con.execute("INSERT INTO customer (id, land) VALUES ('c1', 'CH')")
    con.execute(
        "INSERT INTO tax_rate (id, country, rate, treatment, valid_from, valid_to)"
        " VALUES (?, 'DE', 0.0, 'ausfuhr', '2020-01-01', NULL)", (AUSFUHR,))
    con.execute(
        "INSERT INTO belegtransaktion"
        " (id, type, customer_id, date, ust_rate, tax_rate_id, is_cancelled, shipment_origin,"
        "  shipment_origin_state, source)"
        " VALUES ('b1', 'income', 'c1', '2026-05-04', 0.0, NULL, 0, ?, ?, 'woocommerce')",
        (shipment_origin, zustand))
    con.execute("INSERT INTO product (id, type) VALUES ('p1', 'physical')")
    con.execute(
        "INSERT INTO belegtransaktion_position (id, belegtransaktion_id, product_id)"
        " VALUES ('pos1', 'b1', 'p1')")
    con.commit()
    return con


def _ausfuhr_aktionen(con: sqlite3.Connection) -> list:
    return [a for a in collect_income_actions(con, ['2026-Q2'])
            if a.rule == 'income_third_country_physical_export']


def test_drittland_ausfuhr_erfasst_belege_ohne_oesterreichische_herkunft():
    con = _db_drittland('DE')
    assert [a.target_id for a in _ausfuhr_aktionen(con)] == ['b1']
    con.close()


def test_drittland_ausfuhr_laesst_belege_ohne_warenbewegung_aus():
    # ⛔ Hier gilt `no_goods` NICHT als Freigabe, anders als bei income_de_19. Der Zustand
    # sagt "diese Bestellung bewegt keine Ware", die Regel verlangt eine physische
    # Position - beides zusammen ist ein Widerspruch zwischen zwei Datenquellen und keine
    # Grundlage, den Beleg als deutsche Ausfuhr zu kennzeichnen (Codex-Review 25.08.2026,
    # Runde 8, P1). Er bleibt in der Lueckenliste.
    con = _db_drittland(None, zustand='no_goods')
    assert _ausfuhr_aktionen(con) == [], (
        'Kein Automatismus, wo Zustand und Positionsdaten sich widersprechen.')
    con.close()


def test_drittland_ausfuhr_erfasst_geprueft_leere_herkunft():
    # `verified_none` dagegen oeffnet auch hier: die leere Herkunft ist dokumentiert
    # geprueft, es widerspricht ihr nichts.
    con = _db_drittland(None, zustand='verified_none')
    assert [a.target_id for a in _ausfuhr_aktionen(con)] == ['b1']
    con.close()


def test_drittland_ausfuhr_laesst_belege_mit_oesterreichischer_warenherkunft_aus():
    # ⛔ Ohne diesen Guard bekäme eine Lieferung ab Österreich in die Schweiz die deutsche
    # Ausfuhr-Kennzeichnung, obwohl sie Deutschland nie berührt hat.
    con = _db_drittland('AT')
    assert _ausfuhr_aktionen(con) == [], (
        'Eine Ausfuhr ab Österreich darf nicht als deutsche Ausfuhr klassifiziert werden.')
    con.close()


# ---------------------------------------------------------------------------
# Zweite Invariante derselben Familie: weicht das Lieferland vom Kundenstamm-Land ab,
# klassifiziert keine Regel automatisch. Die Income-Regeln entscheiden nach dem
# Kundenstamm-Land, das Ledger nach dem Zielland - solange beide gleich sind, ist das
# dasselbe. Weichen sie ab, wäre jede automatische Zuordnung geraten.
# ---------------------------------------------------------------------------


def _db_mit_zielland(billing_land: str | None,
                     herkunft: str | None = None,
                     zustand: str | None = None) -> sqlite3.Connection:
    con = sqlite3.connect(':memory:')
    con.executescript(SCHEMA)
    con.execute("INSERT INTO customer (id, land) VALUES ('c1', 'DE')")
    con.execute(
        "INSERT INTO tax_rate (id, country, rate, treatment, valid_from, valid_to)"
        " VALUES (?, 'DE', 0.19, 'inland_regelsatz', '2020-01-01', NULL)", (INLAND_19_ID,))
    con.execute(
        "INSERT INTO belegtransaktion"
        " (id, type, customer_id, date, ust_rate, tax_rate_id, is_cancelled,"
        "  shipment_origin, shipment_origin_state, billing_land, source)"
        " VALUES ('b1', 'income', 'c1', '2026-05-04', 0.19, NULL, 0, ?, ?, ?, 'woocommerce')",
        (herkunft, zustand, billing_land))
    con.commit()
    return con


def test_klassifikation_greift_wenn_zielland_und_kundenland_uebereinstimmen():
    con = _db_mit_zielland('DE', herkunft='DE')
    aktionen = [a for a in collect_income_actions(con, ['2026-Q2']) if a.rule == 'income_de_19']
    assert [a.target_id for a in aktionen] == ['b1']
    con.close()


def test_klassifikation_greift_auch_ohne_gesetztes_zielland():
    # Alter Bestand ohne billing_land: unverändertes Verhalten.
    con = _db_mit_zielland(None, herkunft='DE')
    aktionen = [a for a in collect_income_actions(con, ['2026-Q2']) if a.rule == 'income_de_19']
    assert [a.target_id for a in aktionen] == ['b1']
    con.close()


def test_klassifikation_laesst_belege_ohne_bekannte_warenherkunft_aus():
    # ⛔ Ab 2026 wird ein WooCommerce-Warenumsatz ohne bekannte Herkunft nicht mehr
    # automatisch klassifiziert. NULL heisst "unaufgeloest", nicht "nachgewiesen deutsch" -
    # eine deutsche Behandlung wäre daraus geraten.
    con = _db_mit_zielland('DE', herkunft=None, zustand='unresolved')
    aktionen = [a for a in collect_income_actions(con, ['2026-Q2']) if a.rule == 'income_de_19']
    assert aktionen == [], (
        'Ohne bekannte Warenherkunft darf ab 2026 keine Regel automatisch greifen.')
    con.close()


def test_klassifikation_greift_bei_belegen_ohne_warenbewegung():
    # ⛔ Der Gewinn des Provenienz-Feldes: eine Fördermitgliedschaft oder Zahlungsposition
    # trägt ebenfalls keine Herkunft, aber das ist die richtige Antwort und keine Lücke.
    # Bis der Zustand existierte, blockierte der Guard sie mit - eine steuerpflichtige
    # Zahlungsposition bekam keine tax_rate_id und fehlte in der UStVA.
    con = _db_mit_zielland('DE', herkunft=None, zustand='no_goods')
    aktionen = [a for a in collect_income_actions(con, ['2026-Q2']) if a.rule == 'income_de_19']
    assert [a.target_id for a in aktionen] == ['b1'], (
        'Ohne Warenbewegung gibt es keine Herkunft zu klären - der Guard darf nicht greifen.')
    con.close()


def test_klassifikation_greift_bei_geprueft_leerer_herkunft():
    # Zweiter Eintrag der Positivliste: `verified_none` heisst "geprüft, und die Prüfung
    # ergab keine Herkunft". Anders als bei `unresolved` ist hier nichts mehr offen,
    # der Beleg gehört also klassifiziert.
    con = _db_mit_zielland('DE', herkunft=None, zustand='verified_none')
    aktionen = [a for a in collect_income_actions(con, ['2026-Q2']) if a.rule == 'income_de_19']
    assert [a.target_id for a in aktionen] == ['b1'], (
        'Eine dokumentierte Prüfung ohne Herkunft ist geklärt - der Guard darf nicht greifen.')
    con.close()


def test_klassifikation_bleibt_bei_altbestand_ohne_zustand_gesperrt():
    # ⛔ Kein Rückschluss aus einem fehlenden Zustand - und zwar in BEIDE Richtungen. Ein
    # Beleg ohne Zustand verhält sich wie vor Migration 099: gesperrt. Die Sperre öffnet nur,
    # was ein Zustand ausdrücklich belegt (`no_goods`, `verified_none`).
    #
    # Die umgekehrte Lesart - "kein Zustand, also hat niemand widersprochen, also darf die
    # Regel greifen" - wäre eine unbelegte Freigabe. Ein leeres Zustandsfeld bleibt gesperrt.
    con = _db_mit_zielland('DE', herkunft=None, zustand=None)
    aktionen = [a for a in collect_income_actions(con, ['2026-Q2']) if a.rule == 'income_de_19']
    assert aktionen == [], (
        'Ohne Zustand bleibt der Beleg gesperrt - ein leeres Feld belegt keine Prüfung.')
    con.close()


def test_klassifikation_greift_vor_2026_auch_ohne_bekannte_herkunft():
    # Die Datumsgrenze erhält das bestehende Klassifikationsverhalten für ältere Belege.
    con = _db_mit_zielland('DE', herkunft=None)
    con.execute("UPDATE belegtransaktion SET date = '2025-05-04' WHERE id = 'b1'")
    con.commit()
    aktionen = [a for a in collect_income_actions(con, ['2025-Q2']) if a.rule == 'income_de_19']
    assert [a.target_id for a in aktionen] == ['b1']
    con.close()


def test_klassifikation_laesst_belege_mit_abweichendem_zielland_aus():
    # ⛔ Kunde in Deutschland registriert, Lieferung nach Polen. Der deutsche Regelsatz
    # wäre hier geraten - der Beleg gehört in die Lückenliste, nicht in eine automatische
    # Zuordnung. Bei Ländern mit gleichem Steuersatz träfe die Regel sonst unbemerkt
    # das falsche Land.
    con = _db_mit_zielland('PL', herkunft='DE')
    aktionen = [a for a in collect_income_actions(con, ['2026-Q2']) if a.rule == 'income_de_19']
    assert aktionen == [], (
        'Weicht das Lieferland vom Kundenstamm-Land ab, darf keine Regel automatisch greifen.')
    con.close()
