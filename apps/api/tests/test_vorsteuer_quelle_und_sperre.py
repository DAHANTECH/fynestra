"""Vorsteuer-Quelle, Landregel und Auslieferungssperre.

Beide Rechnungsquellen müssen berücksichtigt werden. Ein fest verdrahteter Filter
auf nur eine Quelle würde die Vorsteuer der anderen Quelle unterschlagen.
"""
import aiosqlite
import pytest

from app.repositories.tax_package_bundle_repo import prüfe_offene_punkte
from app.repositories.tax_report_repo import fetch_vorsteuer_belegliste, fetch_vorsteuer_kz66

FENSTER = ('2026-07-01', '2026-08-01')


async def _db_mit_juli_belegen() -> aiosqlite.Connection:
    """Minimaler Bestand: je ein Beleg pro zu unterscheidendem Fall."""
    db = await aiosqlite.connect(':memory:')
    await db.executescript(
        """
        CREATE TABLE vendor (id TEXT PRIMARY KEY, name TEXT, land TEXT,
                             biz_share REAL, category_id TEXT);
        CREATE TABLE category (id TEXT PRIMARY KEY, name TEXT, cost_type TEXT);
        CREATE TABLE category_account_map (id TEXT PRIMARY KEY, category_id TEXT,
                                           account_id TEXT, ustva_kz TEXT, is_default INTEGER);
        CREATE TABLE account (id TEXT PRIMARY KEY, account_number TEXT, name TEXT,
                              skr_variant TEXT);
        CREATE TABLE tax_rate (id TEXT PRIMARY KEY, rate REAL, treatment TEXT,
                               ustva_kz_vorsteuer TEXT, ustva_kz_base TEXT,
                               ustva_kz_tax TEXT, country TEXT, valid_from TEXT);
        CREATE TABLE customer (id TEXT PRIMARY KEY, name TEXT, land TEXT, ust_idnr TEXT);
        CREATE TABLE belegtransaktion (
            id TEXT PRIMARY KEY, type TEXT, vendor_id TEXT, customer_id TEXT, date TEXT,
            invoice_number TEXT, netto REAL, brutto REAL, ust_amount REAL, ust_rate REAL,
            tax_rate_id TEXT, source TEXT, beleg_path TEXT, external_id TEXT,
            description TEXT, is_cancelled INTEGER DEFAULT 0,
            billing_land TEXT, shipment_origin TEXT, needs_review INTEGER DEFAULT 0,
            year INTEGER, shipment_origin_state TEXT);
        -- Für die Liste der Einnahmen-Klärung (fetch_ausgang_luecke_belege), an der die Sperre
        -- misst, ob ein Knopf dorthin passt.
        CREATE TABLE vat_entry (id TEXT PRIMARY KEY, belegtransaktion_id TEXT, role TEXT);
        """
    )
    await db.executemany(
        'INSERT INTO vendor (id, name, land, biz_share, category_id) VALUES (?,?,?,?,NULL)',
        [
            ('v-de', 'Deutscher Lieferant', 'DE', 1.0),
            ('v-leer', 'Lieferant ohne Land', '', 1.0),
            ('v-us', 'US-Lieferant', 'US', 1.0),
            ('v-privat', 'Privat genutzt', 'DE', 0.0),
        ],
    )
    await db.executemany(
        'INSERT INTO belegtransaktion (id, type, vendor_id, date, invoice_number, netto, '
        'brutto, ust_amount, ust_rate, source) VALUES (?,?,?,?,?,?,?,?,?,?)',
        [
            ('b-datev-de', 'expense', 'v-de', '2026-07-02', 'R-1',
             400.00, 476.00, 76.00, 0.19, 'datev_import'),
            ('b-datev-leer', 'expense', 'v-leer', '2026-07-03', 'R-2',
             50.00, 59.50, 9.50, 0.19, 'datev_import'),
            ('b-datev-us', 'expense', 'v-us', '2026-07-04', 'R-3',
             100.00, 119.00, 19.00, 0.19, 'datev_import'),
            ('b-datev-privat', 'expense', 'v-privat', '2026-07-05', 'R-4',
             100.00, 119.00, 19.00, 0.19, 'datev_import'),
            ('b-lexoffice', 'expense', 'v-de', '2026-07-10', 'R-5',
             100.00, 119.00, 19.00, 0.19, 'lexoffice'),
        ],
    )
    return db


@pytest.mark.asyncio
async def test_beide_belegquellen_speisen_die_vorsteuer():
    """DATEV UND LexOffice zaehlen. Eine Quelle gegen die andere zu tauschen behebt nichts.

    Die Quellen können unterschiedliche Rechnungen liefern und ergänzen einander.
    """
    db = await _db_mit_juli_belegen()
    try:
        ergebnis = await fetch_vorsteuer_kz66(db, FENSTER)
    finally:
        await db.close()

    # 76,00 (DATEV, DE) + 9,50 (DATEV, Land unbekannt) + 19,00 (LexOffice, DE).
    # Der US-Beleg ist Klaerungsfall, der private Beleg hat biz_share 0.
    assert ergebnis['kz66_total'] == 104.50
    assert ergebnis['review_auslands_ust']['count'] == 1
    assert ergebnis['review_auslands_ust']['ust_sum'] == 19.00


@pytest.mark.asyncio
async def test_periode_nur_mit_lexoffice_belegen_faellt_nicht_auf_null():
    """Regression: eine Periode ohne DATEV-Beleg behaelt ihre Vorsteuer.

    Die synthetische Periode enthält ausschließlich LexOffice-Belege. Eine Quellenregel,
    die nur DATEV kennt, würde deren Vorsteuer lautlos ausschließen.
    """
    db = await _db_mit_juli_belegen()
    try:
        await db.execute("DELETE FROM belegtransaktion WHERE source = 'datev_import'")
        await db.commit()
        ergebnis = await fetch_vorsteuer_kz66(db, FENSTER)
    finally:
        await db.close()

    assert ergebnis['kz66_total'] == 19.00


@pytest.mark.asyncio
async def test_ust_aus_fremdquelle_wird_als_nicht_bestimmt_beziffert():
    """Eine USt-tragende Ausgabe ohne Belegautoritaet verschwindet nicht stillschweigend."""
    db = await _db_mit_juli_belegen()
    try:
        await db.execute(
            "INSERT INTO belegtransaktion (id, type, vendor_id, date, netto, brutto, "
            "ust_amount, ust_rate, source) VALUES "
            "('b-vision', 'expense', 'v-de', '2026-07-14', 100.0, 119.0, 19.0, 0.19, 'vision')"
        )
        await db.commit()
        ergebnis = await fetch_vorsteuer_kz66(db, FENSTER)
    finally:
        await db.close()

    assert ergebnis['kz66_total'] == 104.50           # unveraendert, der Beleg zaehlt nicht mit
    assert ergebnis['fremdquelle_ust']['count'] == 1  # aber er wird beziffert
    assert ergebnis['fremdquelle_ust']['ust_sum'] == 19.00


@pytest.mark.asyncio
async def test_dieselbe_rechnung_in_zwei_quellen_gilt_als_offen():
    """Ein moeglicher Doppelabzug sperrt, statt die Vorsteuer stillschweigend zu verdoppeln."""
    db = await _db_mit_juli_belegen()
    try:
        await db.execute(
            "INSERT INTO belegtransaktion (id, type, vendor_id, date, invoice_number, netto, "
            "brutto, ust_amount, ust_rate, source) VALUES "
            "('b-dublette', 'expense', 'v-de', '2026-07-02', 'R-1', 380.0, 476.00, 76.00, "
            "0.19, 'lexoffice')"
        )
        await db.commit()
        ergebnis = await fetch_vorsteuer_kz66(db, FENSTER)
        befund = await prüfe_offene_punkte(db, FENSTER)
    finally:
        await db.close()

    assert ergebnis['quellen_dublette']['count'] == 1
    assert befund.gesperrt is True
    assert any('doppelt' in zeile for zeile in befund.zeilen)


@pytest.mark.asyncio
async def test_leeres_lieferantenland_zaehlt_mit_wird_aber_als_nicht_bestimmt_beziffert():
    """Ein leeres Land ist eine Lücke im Stammsatz, keine Auslandsaussage.

    Der Beleg trägt gebuchte deutsche USt und bleibt abziehbar; die Unsicherheit wird
    als eigene Zahl ausgewiesen statt den Abzug stillschweigend zu streichen.
    """
    db = await _db_mit_juli_belegen()
    try:
        ergebnis = await fetch_vorsteuer_kz66(db, FENSTER)
    finally:
        await db.close()

    assert ergebnis['land_unbekannt']['count'] == 1
    assert ergebnis['land_unbekannt']['vst_sum'] == 9.50


@pytest.mark.asyncio
async def test_zusammenfassung_und_belegliste_zeigen_denselben_wert():
    """Zwei Sichten, eine Wahrheit - erzwungen wird die Gleichheit, nicht je die Formel."""
    db = await _db_mit_juli_belegen()
    try:
        summe = await fetch_vorsteuer_kz66(db, FENSTER)
        liste = await fetch_vorsteuer_belegliste(db, FENSTER)
    finally:
        await db.close()

    aus_liste = round(
        sum(zeile['vorsteuer_gewichtet'] for zeile in liste['belege'] if zeile['kz'] == '66'), 2
    )
    assert aus_liste == summe['kz66_total']


@pytest.mark.asyncio
async def test_offene_punkte_sperren_die_auslieferung():
    """Offene und nicht bestimmte Positionen halten die Auslieferung an.

    Der Befund wird nur aus dem Datenbestand berechnet, nie aus dem Ergebnis des
    Paketbaus - ein Gate darf nie den Zustand prüfen, den erst die Aktion dahinter
    erzeugt.
    """
    db = await _db_mit_juli_belegen()
    try:
        befund = await prüfe_offene_punkte(db, FENSTER)
    finally:
        await db.close()

    assert befund.gesperrt is True
    assert befund.offen == 1           # ausländische USt
    assert befund.nicht_bestimmt == 1  # Lieferantenland unbekannt
    assert any('Lieferantenland' in zeile for zeile in befund.zeilen)


@pytest.mark.asyncio
async def test_ohne_offene_punkte_keine_sperre():
    """Ein sauberer Bestand läuft durch - die Sperre ist kein Dauerblocker."""
    db = await _db_mit_juli_belegen()
    try:
        await db.execute("UPDATE vendor SET land = 'DE' WHERE id = 'v-leer'")
        await db.execute("DELETE FROM belegtransaktion WHERE id = 'b-datev-us'")
        await db.commit()
        befund = await prüfe_offene_punkte(db, FENSTER)
    finally:
        await db.close()

    assert befund.gesperrt is False
    assert befund.zeilen == ()


@pytest.mark.asyncio
async def test_oss_je_land_und_satz_mit_ausweis_offener_eu_umsätze():
    """OSS wird je Bestimmungsland und Satz gemeldet, nicht als eine Summe.

    Ein nicht klassifizierter EU-Umsatz darf die Sektion nicht vollständig aussehen
    lassen - er wird als eigene Zahl ausgewiesen.
    """
    from app.repositories.tax_report_repo import fetch_ustva_kennzahlen

    db = await _db_mit_juli_belegen()
    try:
        await db.executemany(
            'INSERT INTO tax_rate (id, rate, treatment, ustva_kz_vorsteuer, ustva_kz_base, '
            'ustva_kz_tax, country) VALUES (?,?,?,?,?,?,?)',
            [
                ('tr-oss-it', 0.22, 'oss', None, '45', None, 'IT'),
                ('tr-oss-pl', 0.23, 'oss', None, '45', None, 'PL'),
            ],
        )
        await db.executemany(
            'INSERT INTO belegtransaktion (id, type, customer_id, date, netto, brutto, '
            'ust_amount, ust_rate, tax_rate_id, source, billing_land) '
            'VALUES (?,?,?,?,?,?,?,?,?,?,?)',
            [
                ('oss-it', 'income', 'c-1', '2026-07-10',
                 1000.00, 1220.00, 220.00, 0.22, 'tr-oss-it', 'woocommerce', 'IT'),
                ('oss-pl-offen', 'income', 'c-2', '2026-07-03',
                 2000.00, 2000.00, 0.0, 0.0, None, 'woocommerce', 'PL'),
            ],
        )
        await db.commit()
        ergebnis = await fetch_ustva_kennzahlen(db, 0.0, FENSTER, kz67_total=0.0)
    finally:
        await db.close()

    oss = ergebnis['oss']
    assert oss['nach_land'] == [
        {'land': 'IT', 'satz': 0.22, 'count': 1, 'bemessung': 1000.00,
         'ust': 220.00, 'ust_rechnerisch': 220.00},
    ]
    # Der polnische Umsatz ist NICHT in den Summen, aber sichtbar beziffert.
    assert oss['nicht_bestimmt']['count'] == 1
    assert oss['nicht_bestimmt']['brutto'] == 2000.00


@pytest.mark.asyncio
async def test_nummernlose_dublette_wird_erkannt():
    """Der DATEV-Belegexport liefert die Rechnungsnummer meist nicht.

    Eine Prüfung allein anhand der Rechnungsnummer übersieht nummernlose Belege.
    Auch bei der Vereinigung mehrerer Quellen muss eine Doppelzählung verhindert werden.
    """
    db = await _db_mit_juli_belegen()
    try:
        await db.executemany(
            'INSERT INTO belegtransaktion (id, type, vendor_id, date, netto, brutto, '
            'ust_amount, ust_rate, source) VALUES (?,?,?,?,?,?,?,?,?)',
            [
                ('b-ohne-nr-a', 'expense', 'v-de', '2026-07-11',
                 200.0, 238.0, 38.0, 0.19, 'datev_import'),
                ('b-ohne-nr-b', 'expense', 'v-de', '2026-07-13',
                 200.0, 238.0, 38.0, 0.19, 'lexoffice'),
            ],
        )
        await db.commit()
        ergebnis = await fetch_vorsteuer_kz66(db, FENSTER)
    finally:
        await db.close()

    assert ergebnis['quellen_dublette']['count'] == 1


@pytest.mark.asyncio
async def test_gleicher_betrag_mit_abstand_ist_keine_dublette():
    """Eine Folgerechnung desselben Lieferanten über denselben Betrag ist keine Dublette."""
    db = await _db_mit_juli_belegen()
    try:
        await db.executemany(
            'INSERT INTO belegtransaktion (id, type, vendor_id, date, netto, brutto, '
            'ust_amount, ust_rate, source) VALUES (?,?,?,?,?,?,?,?,?)',
            [
                ('b-folge-a', 'expense', 'v-de', '2026-07-02',
                 100.0, 119.0, 19.0, 0.19, 'datev_import'),
                ('b-folge-b', 'expense', 'v-de', '2026-07-28',
                 100.0, 119.0, 19.0, 0.19, 'lexoffice'),
            ],
        )
        await db.commit()
        ergebnis = await fetch_vorsteuer_kz66(db, FENSTER)
    finally:
        await db.close()

    assert ergebnis['quellen_dublette']['count'] == 0


@pytest.mark.asyncio
async def test_dublette_lexoffice_mit_nummer_datev_ohne_nummer_wird_erkannt():
    """LexOffice liefert immer eine Rechnungsnummer, DATEV oft keine.

    Verlangt der nummernlose Weg, dass BEIDE Nummern fehlen, findet er nie ein
    LexOffice/DATEV-Paar - genau die Doppelzählung, die er bewachen soll.
    """
    db = await _db_mit_juli_belegen()
    try:
        await db.executemany(
            'INSERT INTO belegtransaktion (id, type, vendor_id, date, invoice_number, netto, '
            'brutto, ust_amount, ust_rate, source) VALUES (?,?,?,?,?,?,?,?,?,?)',
            [
                ('b-lex-mit-nr', 'expense', 'v-de', '2026-07-14', 'LX-2026-77',
                 200.0, 238.0, 38.0, 0.19, 'lexoffice'),
                ('b-datev-ohne-nr', 'expense', 'v-de', '2026-07-16', None,
                 200.0, 238.0, 38.0, 0.19, 'datev_import'),
            ],
        )
        await db.commit()
        ergebnis = await fetch_vorsteuer_kz66(db, FENSTER)
        befund = await prüfe_offene_punkte(db, FENSTER)
    finally:
        await db.close()

    assert ergebnis['quellen_dublette']['count'] == 1
    assert befund.gesperrt is True


@pytest.mark.asyncio
async def test_vision_paar_loest_keine_dublettensperre_aus():
    """Ein Vision/LexOffice-Paar ist kein Doppelabzug, denn Vision läuft nicht in KZ 66.

    Die Vision-Zeile bleibt als USt aus Fremdquelle sichtbar, sperrt aber nicht zusätzlich
    als Dublette.
    """
    db = await _db_mit_juli_belegen()
    try:
        await db.executemany(
            'INSERT INTO belegtransaktion (id, type, vendor_id, date, invoice_number, netto, '
            'brutto, ust_amount, ust_rate, source) VALUES (?,?,?,?,?,?,?,?,?,?)',
            [
                # nummernlos neben b-lexoffice (R-5, 119,00, v-de, 10.07.)
                ('b-vision-ohne-nr', 'expense', 'v-de', '2026-07-11', None,
                 100.0, 119.0, 19.0, 0.19, 'vision'),
                # gleiche Nummer wie b-lexoffice
                ('b-vision-mit-nr', 'expense', 'v-de', '2026-07-10', 'R-5',
                 100.0, 119.0, 19.0, 0.19, 'vision'),
            ],
        )
        await db.commit()
        ergebnis = await fetch_vorsteuer_kz66(db, FENSTER)
    finally:
        await db.close()

    assert ergebnis['quellen_dublette']['count'] == 0
    assert ergebnis['fremdquelle_ust']['count'] == 2


@pytest.mark.asyncio
async def test_dublette_ueber_monatsgrenze_zaehlt_in_beiden_monaten():
    """Ein Paar vom 30.06. und 01.07. verschwindet nicht aus beiden Monaten.

    Es zählt in jedem Monat, in dem mindestens einer der beiden Belege liegt, und ohne
    Zeitfenster wie bisher.
    """
    db = await _db_mit_juli_belegen()
    try:
        await db.executemany(
            'INSERT INTO belegtransaktion (id, type, vendor_id, date, invoice_number, netto, '
            'brutto, ust_amount, ust_rate, source) VALUES (?,?,?,?,?,?,?,?,?,?)',
            [
                ('b-grenze-datev', 'expense', 'v-de', '2026-06-30', None,
                 200.0, 238.0, 38.0, 0.19, 'datev_import'),
                ('b-grenze-lex', 'expense', 'v-de', '2026-07-01', 'LX-2026-61',
                 200.0, 238.0, 38.0, 0.19, 'lexoffice'),
            ],
        )
        await db.commit()
        juni = await fetch_vorsteuer_kz66(db, ('2026-06-01', '2026-07-01'))
        juli = await fetch_vorsteuer_kz66(db, FENSTER)
        august = await fetch_vorsteuer_kz66(db, ('2026-08-01', '2026-09-01'))
        gesamt = await fetch_vorsteuer_kz66(db)
    finally:
        await db.close()

    assert juni['quellen_dublette']['count'] == 1
    assert juli['quellen_dublette']['count'] == 1
    assert august['quellen_dublette']['count'] == 0
    assert gesamt['quellen_dublette']['count'] == 1


@pytest.mark.asyncio
async def test_gleiche_nummer_verschiedene_jahre_ist_keine_dublette():
    """Zwei Lieferanten vergeben unabhängig dieselbe Rechnungsnummer.

    Nummer 1001 über 119 EUR im Januar 2025 (LexOffice) und im Juli 2026 (DATEV) ist kein
    doppelter Beleg. Ohne Datumsabstand verglich Weg 1 den ganzen Bestand und sperrte
    beide Monate.
    """
    db = await _db_mit_juli_belegen()
    try:
        await db.execute(
            "INSERT INTO vendor (id, name, land, biz_share, category_id) "
            "VALUES ('v-zweit', 'Zweiter Lieferant', 'DE', 1.0, NULL)"
        )
        await db.executemany(
            'INSERT INTO belegtransaktion (id, type, vendor_id, date, invoice_number, netto, '
            'brutto, ust_amount, ust_rate, source) VALUES (?,?,?,?,?,?,?,?,?,?)',
            [
                ('b-1001-lex', 'expense', 'v-de', '2025-01-15', '1001',
                 100.0, 119.0, 19.0, 0.19, 'lexoffice'),
                ('b-1001-datev', 'expense', 'v-zweit', '2026-07-03', '1001',
                 100.0, 119.0, 19.0, 0.19, 'datev_import'),
            ],
        )
        await db.commit()
        januar = await fetch_vorsteuer_kz66(db, ('2025-01-01', '2025-02-01'))
        juli = await fetch_vorsteuer_kz66(db, FENSTER)
        gesamt = await fetch_vorsteuer_kz66(db)
    finally:
        await db.close()

    assert januar['quellen_dublette']['count'] == 0
    assert juli['quellen_dublette']['count'] == 0
    assert gesamt['quellen_dublette']['count'] == 0


@pytest.mark.asyncio
async def test_gleiche_nummer_zählt_bis_31_tage_auch_an_den_fensterrändern():
    """Der Vorfilter im erweiterten Fenster darf kein Paar mit höchstens 31 Tagen verlieren.

    Juli endet exklusiv am 01.08.: ein Partner am 31.08. liegt genau 31 Tage nach dem
    31.07. und zählt noch, ebenso der 31.05. vor dem 01.07. Ein Paar mit 32 Tagen zählt
    nirgends.
    """
    db = await _db_mit_juli_belegen()
    try:
        await db.executemany(
            'INSERT INTO belegtransaktion (id, type, vendor_id, date, invoice_number, netto, '
            'brutto, ust_amount, ust_rate, source) VALUES (?,?,?,?,?,?,?,?,?,?)',
            [
                ('b-rand-oben-lex', 'expense', 'v-de', '2026-07-31', 'R-77',
                 200.0, 238.0, 38.0, 0.19, 'lexoffice'),
                ('b-rand-oben-datev', 'expense', 'v-de', '2026-08-31', 'R-77',
                 200.0, 238.0, 38.0, 0.19, 'datev_import'),
                ('b-rand-unten-datev', 'expense', 'v-de', '2026-05-31', 'R-78',
                 300.0, 357.0, 57.0, 0.19, 'datev_import'),
                ('b-rand-unten-lex', 'expense', 'v-de', '2026-07-01', 'R-78',
                 300.0, 357.0, 57.0, 0.19, 'lexoffice'),
                ('b-32-tage-lex', 'expense', 'v-de', '2026-07-31', 'R-79',
                 400.0, 476.0, 76.0, 0.19, 'lexoffice'),
                ('b-32-tage-datev', 'expense', 'v-de', '2026-09-01', 'R-79',
                 400.0, 476.0, 76.0, 0.19, 'datev_import'),
            ],
        )
        await db.commit()
        mai = await fetch_vorsteuer_kz66(db, ('2026-05-01', '2026-06-01'))
        juli = await fetch_vorsteuer_kz66(db, FENSTER)
        august = await fetch_vorsteuer_kz66(db, ('2026-08-01', '2026-09-01'))
        september = await fetch_vorsteuer_kz66(db, ('2026-09-01', '2026-10-01'))
        gesamt = await fetch_vorsteuer_kz66(db)
    finally:
        await db.close()

    assert mai['quellen_dublette']['count'] == 1
    assert juli['quellen_dublette']['count'] == 2
    assert august['quellen_dublette']['count'] == 1
    assert september['quellen_dublette']['count'] == 0
    assert gesamt['quellen_dublette']['count'] == 2


@pytest.mark.asyncio
async def test_beleg_mit_gebuchter_ust_und_13b_satz_zaehlt_nur_einmal():
    """Ein Beleg darf nicht gleichzeitig in KZ 66 und KZ 67 laufen.

    §13b hat Vorrang; der Betrag steht in KZ 67. Ohne diese Abgrenzung würde derselbe
    Beleg zweimal abgezogen, und die Belegliste zeigte ihn nur einmal.
    """
    db = await _db_mit_juli_belegen()
    try:
        await db.execute(
            "INSERT INTO tax_rate (id, rate, treatment, ustva_kz_vorsteuer, ustva_kz_base, "
            "ustva_kz_tax, country) VALUES "
            "('tr-de-13b-eu', 0.19, 'reverse_charge_13b', '67', '46', '47', NULL)"
        )
        await db.execute(
            "INSERT INTO belegtransaktion (id, type, vendor_id, date, invoice_number, netto, "
            "brutto, ust_amount, ust_rate, tax_rate_id, source) VALUES "
            "('b-13b-mit-ust', 'expense', 'v-de', '2026-07-03', 'RC-1', 100.0, 119.0, "
            "19.0, 0.19, 'tr-de-13b-eu', 'datev_import')"
        )
        await db.commit()
        summe = await fetch_vorsteuer_kz66(db, FENSTER)
        liste = await fetch_vorsteuer_belegliste(db, FENSTER)
    finally:
        await db.close()

    # Der Beleg zählt in KZ 67, nicht zusätzlich in KZ 66.
    assert summe['kz66_total'] == 104.50
    assert summe['kz67_total'] == 19.00

    # Beide Sichten führen ihn unter derselben Kennziffer.
    zeile = next(z for z in liste['belege'] if z['id'] == 'b-13b-mit-ust')
    assert zeile['kz'] == '67'
    aus_liste_66 = round(
        sum(z['vorsteuer_gewichtet'] for z in liste['belege'] if z['kz'] == '66'), 2)
    aus_liste_67 = round(
        sum(z['vorsteuer_gewichtet'] for z in liste['belege'] if z['kz'] == '67'), 2)
    assert aus_liste_66 == summe['kz66_total']
    assert aus_liste_67 == summe['kz67_total']


async def _db_mit_einem_vorsteuerbeleg(**overrides) -> aiosqlite.Connection:
    """Minimaler Bestand: genau ein Ausgabebeleg für die Prüfvorbehalt-Tests.

    Eigenes, schlankes Fixture statt _db_mit_juli_belegen: dieses trägt bereits einen
    Auslands-Klärungsfall (v-us), der die offen-Zahl der Prüfvorbehalt-Tests verfälschen
    würde.
    """
    felder = {
        'land': 'DE', 'biz_share': 1.0, 'ust_amount': 50.0, 'source': 'datev_import',
        'needs_review': 1, 'is_cancelled': 0,
    }
    felder.update(overrides)
    db = await aiosqlite.connect(':memory:')
    await db.executescript(
        """
        CREATE TABLE vendor (id TEXT PRIMARY KEY, name TEXT, land TEXT,
                             biz_share REAL, category_id TEXT);
        CREATE TABLE category_account_map (id TEXT PRIMARY KEY, category_id TEXT,
                                           account_id TEXT, ustva_kz TEXT, is_default INTEGER);
        CREATE TABLE tax_rate (id TEXT PRIMARY KEY, rate REAL, treatment TEXT,
                               ustva_kz_vorsteuer TEXT, ustva_kz_base TEXT,
                               ustva_kz_tax TEXT, country TEXT, valid_from TEXT);
        CREATE TABLE vat_entry (id TEXT PRIMARY KEY, belegtransaktion_id TEXT, role TEXT);
        CREATE TABLE belegtransaktion (
            id TEXT PRIMARY KEY, type TEXT, vendor_id TEXT, customer_id TEXT, date TEXT,
            invoice_number TEXT, netto REAL, brutto REAL, ust_amount REAL, ust_rate REAL,
            tax_rate_id TEXT, source TEXT, beleg_path TEXT, external_id TEXT,
            description TEXT, is_cancelled INTEGER DEFAULT 0,
            billing_land TEXT, shipment_origin TEXT, needs_review INTEGER DEFAULT 0);
        """
    )
    await db.execute(
        'INSERT INTO vendor (id, name, land, biz_share, category_id) VALUES '
        "('v-1', 'Testlieferant', ?, ?, NULL)", (felder['land'], felder['biz_share']),
    )
    await db.execute(
        'INSERT INTO belegtransaktion (id, type, vendor_id, date, invoice_number, netto, '
        'brutto, ust_amount, ust_rate, source, is_cancelled, needs_review) VALUES '
        "('b-1', 'expense', 'v-1', '2026-07-02', 'R-1', 100.0, ?, ?, 0.19, ?, ?, ?)",
        (100.0 + felder['ust_amount'], felder['ust_amount'], felder['source'],
         felder['is_cancelled'], felder['needs_review']),
    )
    await db.commit()
    return db


@pytest.mark.asyncio
async def test_prüfvorbehalt_sperrt_inlandsbeleg_mit_needs_review():
    """Ein Inlandsbeleg mit needs_review=1 sperrt die Auslieferung als offen."""
    db = await _db_mit_einem_vorsteuerbeleg()
    try:
        ergebnis = await fetch_vorsteuer_kz66(db, FENSTER)
        befund = await prüfe_offene_punkte(db, FENSTER)
    finally:
        await db.close()

    assert ergebnis['prüfvorbehalt']['count'] == 1
    assert befund.offen == 1
    assert befund.gesperrt is True
    assert any('Prüfvorbehalt' in zeile for zeile in befund.zeilen)


@pytest.mark.asyncio
async def test_prüfvorbehalt_zaehlt_stornierte_und_nullbelege_nicht():
    """Stornierte, umsatzsteuerlose oder rein private Belege zählen nicht als Prüfvorbehalt."""
    for overrides in (
        {'is_cancelled': 1},
        {'ust_amount': 0.0},
        {'biz_share': 0.0},
    ):
        db = await _db_mit_einem_vorsteuerbeleg(**overrides)
        try:
            befund = await prüfe_offene_punkte(db, FENSTER)
        finally:
            await db.close()
        assert befund.offen == 0, overrides


@pytest.mark.asyncio
async def test_prüfvorbehalt_zaehlt_nicht_doppelt_mit_auslands_ust():
    """Ein Beleg mit needs_review=1 zählt nur einmal, nicht in zwei Kategorien zugleich.

    Eine Position trägt genau einen Klärungszustand: ein ausländischer Lieferant zählt
    als ausländische USt (offen), ein leeres Lieferantenland als land_unbekannt (nicht
    bestimmt) - Prüfvorbehalt greift nur bei gesetztem Inland (Land = DE), sonst würde
    eine Position doppelt in offen und nicht_bestimmt einzahlen.
    """
    db = await _db_mit_einem_vorsteuerbeleg(land='US')
    try:
        ergebnis = await fetch_vorsteuer_kz66(db, FENSTER)
        befund = await prüfe_offene_punkte(db, FENSTER)
    finally:
        await db.close()

    assert ergebnis['prüfvorbehalt']['count'] == 0
    assert ergebnis['review_auslands_ust']['count'] == 1
    assert befund.offen == 1

    db = await _db_mit_einem_vorsteuerbeleg(land='')
    try:
        ergebnis = await fetch_vorsteuer_kz66(db, FENSTER)
        befund = await prüfe_offene_punkte(db, FENSTER)
    finally:
        await db.close()

    assert ergebnis['prüfvorbehalt']['count'] == 0
    assert ergebnis['land_unbekannt']['count'] == 1
    assert befund.offen == 0
    assert befund.nicht_bestimmt == 1


# Ausgangsseite: unklassifizierte Umsätze ins Drittland oder ohne Land. Bis zu dieser
# Änderung zählte die Sperre einen unklassifizierten Ausgangsumsatz nur, wenn er USt auswies
# oder in ein EU-Land ging. Eine Ausfuhr in die Schweiz (synthetischer Betrag, netto,
# USt 0) fiel damit durch: Juli zeigte keine Sperre, obwohl ihre Bemessung für KZ 43 in der
# Meldung fehlte.


async def _sauberer_bestand_mit_ausgang(*umsätze: tuple) -> aiosqlite.Connection:
    """Juli-Bestand ohne offene Eingangsseite, ergänzt um die übergebenen Ausgangsumsätze.

    Je Umsatz: (id, billing_land, netto, ust_amount, tax_rate_id, shipment_origin).
    """
    db = await _db_mit_juli_belegen()
    await db.execute("UPDATE vendor SET land = 'DE' WHERE id = 'v-leer'")
    await db.execute("DELETE FROM belegtransaktion WHERE id = 'b-datev-us'")
    await db.execute(
        "INSERT INTO tax_rate (id, rate, treatment, ustva_kz_vorsteuer, ustva_kz_base, "
        "ustva_kz_tax, country) VALUES ('tr-de-ausfuhr', 0.0, 'steuerfrei', NULL, '43', NULL, NULL)"
    )
    await db.executemany(
        "INSERT INTO belegtransaktion (id, type, date, netto, brutto, ust_amount, tax_rate_id, "
        "source, billing_land, shipment_origin) VALUES (?, 'income', '2026-07-14', ?, ?, ?, ?, "
        "'woocommerce', ?, ?)",
        [(beleg_id, netto, round(netto + ust, 2), ust, satz, land, herkunft)
         for beleg_id, land, netto, ust, satz, herkunft in umsätze],
    )
    await db.commit()
    return db


@pytest.mark.asyncio
async def test_drittland_ohne_klassifizierung_ist_nicht_bestimmt():
    """Eine Ausfuhr ohne Klassifizierung sperrt, obwohl sie keine USt trägt.

    Ihre Bemessung gehört in KZ 43 und fehlt sonst lautlos in der Meldung.
    """
    db = await _sauberer_bestand_mit_ausgang(('wc-ch', 'CH', 500.0, 0.0, None, None))
    try:
        befund = await prüfe_offene_punkte(db, FENSTER)
    finally:
        await db.close()

    assert befund.gesperrt is True
    assert befund.offen == 0
    assert befund.nicht_bestimmt == 1
    assert len(befund.zeilen) == 1
    assert 'Drittland ohne Klassifizierung' in befund.zeilen[0]
    assert 'KZ 43' in befund.zeilen[0]
    assert '500,00' in befund.zeilen[0]


@pytest.mark.asyncio
async def test_eu_umsatz_ohne_ust_hat_eigene_zeile_statt_ausgewiesener_ust():
    """Ein EU-Umsatz ohne USt und ohne Klassifizierung trägt keine ausgewiesene Umsatzsteuer.

    Bisher lief er in die Zeile "mit ausgewiesener Umsatzsteuer" und damit auf die
    Einnahmen-Klärung, die ihn gar nicht listet. Jetzt hat er eine eigene Art.
    """
    db = await _sauberer_bestand_mit_ausgang(('wc-pl', 'PL', 400.0, 0.0, None, 'DE'))
    try:
        befund = await prüfe_offene_punkte(db, FENSTER)
    finally:
        await db.close()

    assert (befund.offen, befund.nicht_bestimmt) == (0, 1)
    assert [g.art for g in befund.gruende] == ['ausgang_eu_ohne_ust']
    assert 'ausgewiesener Umsatzsteuer' not in befund.zeilen[0]
    assert '400,00' in befund.zeilen[0]
    assert 'innergemeinschaftliche Lieferung' in befund.zeilen[0]


@pytest.mark.asyncio
async def test_umsatz_ausserhalb_der_einnahmen_klaerung_bekommt_keinen_knopf():
    """Ein EU-Privatkunde ohne USt-IdNr und ohne USt steht nicht in der Einnahmen-Klärung.

    Die Sperre zählt ihn weiter, markiert ihn aber als dort nicht gelistet - ein Knopf dorthin
    führte ins Leere. Ein Umsatz derselben Art, den die Liste zeigt, bleibt eine eigene Zeile.
    """
    db = await _sauberer_bestand_mit_ausgang(
        ('wc-pl-privat', 'PL', 400.0, 0.0, None, 'DE'),
        ('wc-pl-b2b', 'PL', 250.0, 0.0, None, 'DE'),
    )
    await db.executemany('INSERT INTO customer (id, land, ust_idnr) VALUES (?, ?, ?)',
                         [('k-privat', 'PL', None), ('k-b2b', 'PL', 'PL1234567890')])
    await db.execute("UPDATE belegtransaktion SET customer_id = 'k-privat', ust_rate = 0 "
                     "WHERE id = 'wc-pl-privat'")
    await db.execute("UPDATE belegtransaktion SET customer_id = 'k-b2b', ust_rate = 0 "
                     "WHERE id = 'wc-pl-b2b'")
    await db.commit()
    try:
        befund = await prüfe_offene_punkte(db, FENSTER)
    finally:
        await db.close()

    assert befund.nicht_bestimmt == 2
    assert [(g.art, g.in_einnahmen_klaerung) for g in befund.gruende] == [
        ('ausgang_eu_ohne_ust', True), ('ausgang_eu_ohne_ust', False)]
    assert '250,00' in befund.zeilen[0]
    assert 'listet diese Umsätze nicht' not in befund.zeilen[0]
    assert '400,00' in befund.zeilen[1]
    assert 'listet diese Umsätze nicht' in befund.zeilen[1]


@pytest.mark.asyncio
async def test_ausgangsgründe_sind_disjunkt_und_zeilen_folgen_den_gründen():
    """Je Umsatz genau eine Art; die Zählung nicht bestimmt bleibt die Summe aller Umsätze.

    EU mit ausgewiesener USt gehört zu "mit ausgewiesener Umsatzsteuer", nicht zu EU ohne USt.
    """
    db = await _sauberer_bestand_mit_ausgang(
        ('wc-de', 'DE', 100.0, 19.0, None, None),
        ('wc-fr', 'FR', 100.0, 20.0, None, None),
        ('wc-pl', 'PL', 300.0, 0.0, None, None),
        ('wc-ch', 'CH', 500.0, 0.0, None, None),
    )
    try:
        befund = await prüfe_offene_punkte(db, FENSTER)
    finally:
        await db.close()

    assert befund.nicht_bestimmt == 4
    assert [g.art for g in befund.gruende] == [
        'ausgang_mit_ust', 'ausgang_eu_ohne_ust', 'ausgang_drittland']
    assert befund.zeilen[0].startswith('2 Ausgangsumsatz/Ausgangsumsätze mit ausgewiesener')
    assert befund.zeilen == tuple(g.text for g in befund.gruende)
    assert all(g.periode is None for g in befund.gruende)


@pytest.mark.asyncio
async def test_drittland_mit_ausfuhrsatz_zaehlt_nicht():
    """Ist die Ausfuhr als steuerfrei klassifiziert (tr-de-ausfuhr, KZ 43), ist nichts offen."""
    db = await _sauberer_bestand_mit_ausgang(('wc-ch', 'CH', 500.0, 0.0, 'tr-de-ausfuhr', None))
    try:
        befund = await prüfe_offene_punkte(db, FENSTER)
    finally:
        await db.close()

    assert befund.gesperrt is False
    assert befund.zeilen == ()


@pytest.mark.asyncio
async def test_land_leer_mit_netto_null_zaehlt_nicht():
    """Ein Nullbetrag ohne Land kann in keiner Meldung fehlen und sperrt nicht.

    Ohne Land, aber mit Betrag, zählt der Umsatz
    dagegen: ob Inland oder Ausfuhr, ist dann gerade nicht bestimmt.
    """
    db = await _sauberer_bestand_mit_ausgang(
        ('null-land-leer', '', 0.0, 0.0, None, None),
        ('null-land-fehlt', None, 0.0, 0.0, None, None),
    )
    try:
        befund = await prüfe_offene_punkte(db, FENSTER)
    finally:
        await db.close()

    assert befund.gesperrt is False

    db = await _sauberer_bestand_mit_ausgang(('betrag-land-leer', '', 7.50, 0.0, None, None))
    try:
        befund = await prüfe_offene_punkte(db, FENSTER)
    finally:
        await db.close()

    assert befund.nicht_bestimmt == 1


@pytest.mark.asyncio
async def test_at_warenherkunft_bleibt_nur_mit_ledgerzeile_ausgenommen():
    """Umsätze mit österreichischer Warenherkunft gehören in die österreichische UVA - aber nur,
    wenn der AT-Ledger sie führt.

    Bei Drittland und leerem Land gibt es keinen Ledger-Fall; bis P2-1 sperrten sie das deutsche
    Paket trotzdem nicht und fielen still aus beiden Meldungen (Plan Versandherkunft, Abschnitt 6).
    """
    db = await _sauberer_bestand_mit_ausgang(
        ('at-ch', 'CH', 500.0, 0.0, None, 'AT'),
        ('at-land-leer', '', 80.0, 0.0, None, 'AT'),
        ('at-at', 'AT', 300.0, 60.0, None, 'AT'),
    )
    try:
        await db.execute("INSERT INTO vat_entry VALUES ('ve-at-at', 'at-at', 'output')")
        befund = await prüfe_offene_punkte(db, FENSTER)
    finally:
        await db.close()

    assert befund.nicht_bestimmt == 2
    assert [g.art for g in befund.gruende] == ['ausgang_at_ohne_meldung']


@pytest.mark.asyncio
async def test_drittland_ändert_die_oss_sektion_nicht():
    """Die OSS-Sektion weist weiter nur EU-Umsätze als nicht bestimmt aus.

    Sperre und OSS-Sektion lesen dieselbe Definition. Die Ausfuhr erhöht die Sperre, gehört
    aber nicht in OSS (KZ 45) und darf dort weder in den Summen noch im Ausweis der offenen
    EU-Umsätze erscheinen.
    """
    from app.repositories.tax_report_repo import fetch_ustva_kennzahlen

    db = await _sauberer_bestand_mit_ausgang(
        ('pl-offen', 'PL', 2000.00, 0.0, None, None),
        ('wc-ch', 'CH', 500.0, 0.0, None, None),
    )
    try:
        await db.execute(
            "INSERT INTO tax_rate (id, rate, treatment, ustva_kz_vorsteuer, ustva_kz_base, "
            "ustva_kz_tax, country) VALUES ('tr-oss-it', 0.22, 'oss', NULL, '45', NULL, 'IT')"
        )
        await db.execute(
            "INSERT INTO belegtransaktion (id, type, customer_id, date, netto, brutto, "
            "ust_amount, ust_rate, tax_rate_id, source, billing_land) VALUES ('oss-it', "
            "'income', 'c-1', '2026-07-10', 1000.00, 1220.00, 220.00, 0.22, 'tr-oss-it', "
            "'woocommerce', 'IT')"
        )
        await db.commit()
        ergebnis = await fetch_ustva_kennzahlen(db, 0.0, FENSTER, kz67_total=0.0)
        befund = await prüfe_offene_punkte(db, FENSTER)
    finally:
        await db.close()

    oss = ergebnis['oss']
    assert oss['count'] == 1
    assert oss['bemessung'] == 1000.00
    assert oss['nach_land'] == [
        {'land': 'IT', 'satz': 0.22, 'count': 1, 'bemessung': 1000.00,
         'ust': 220.00, 'ust_rechnerisch': 220.00},
    ]
    assert oss['nicht_bestimmt']['count'] == 1
    assert oss['nicht_bestimmt']['brutto'] == 2000.00
    # Die Sperre zählt beide: den offenen EU-Umsatz und die Ausfuhr, je mit eigener Zeile.
    assert befund.nicht_bestimmt == 2
    assert len(befund.zeilen) == 2
