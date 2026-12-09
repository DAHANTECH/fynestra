from pathlib import Path
import aiosqlite
import httpx
import pytest

from app.repositories.document_source_sync_repo import fetch_woocommerce_klaerungsbestand
from app.repositories.invoice_repo import fetch_woocommerce_revenue_summary
from app.repositories.tax_report_repo import fetch_at_ledger_berichtigungen
from app.services import woocommerce_customer_sync, woocommerce_shipment_origin
from app.services.vat_ledger import rebuild_vat_entries
from app.services.woocommerce_customer_sync import sync_woocommerce_customers, upsert_woocommerce_order_transactions


async def _trigger_aus_migrationen(db: aiosqlite.Connection) -> None:
    """Übernimmt die Trigger der Migrationen 098 und 099 in ein Testschema.

    ⛔ Ohne sie verhalten sich die Tests anders als die Produktion: die Trigger
    verhindern die doppelte Steuerwahrheit (098), lassen den Provenienz-Zustand verfallen,
    wenn jemand die Herkunft ändert, ohne ihn mitzuziehen (099), und halten die
    Bemessungsbasis einer steuerlichen Einordnung fest (100). Genau darauf verlassen sich
    mehrere Tests hier - ein handgeschriebenes CREATE TABLE ohne Trigger liesse sie aus dem
    falschen Grund grün oder rot werden.

    Die Statements werden aus den Migrationsdateien gelesen statt kopiert, sonst driften
    Test und Schema auseinander.
    """
    verzeichnis = Path(__file__).resolve().parents[1] / 'migrations'
    for name in ('098_shipment_origin_keine_doppelte_steuerwahrheit.sql',
                 '099_shipment_origin_state.sql',
                 '100_tax_basis_steuerdrift.sql'):
        sql = (verzeichnis / name).read_text(encoding='utf-8')
        for block in sql.split('CREATE TRIGGER')[1:]:
            await db.execute('CREATE TRIGGER' + block.split('END;')[0] + 'END')


async def _setup_db() -> aiosqlite.Connection:
    db = await aiosqlite.connect(':memory:')
    db.row_factory = aiosqlite.Row
    await db.executescript(
        """
        CREATE TABLE product (
          id TEXT PRIMARY KEY,
          name TEXT NOT NULL,
          type TEXT NOT NULL DEFAULT 'physical',
          sku TEXT,
          category TEXT,
          unit TEXT NOT NULL DEFAULT 'Stk',
          default_price_netto REAL,
          ust_rate REAL DEFAULT 0.19,
          product_source TEXT,
          external_id TEXT,
          notes TEXT,
          created_at TEXT NOT NULL DEFAULT (datetime('now')),
          updated_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        CREATE TABLE customer (
          id TEXT PRIMARY KEY,
          name TEXT,
          land TEXT
        );
        CREATE TABLE belegtransaktion (
          id TEXT PRIMARY KEY,
          type TEXT NOT NULL,
          vendor_id TEXT,
          customer_id TEXT,
          date TEXT NOT NULL,
          month INTEGER NOT NULL,
          year INTEGER NOT NULL,
          invoice_number TEXT,
          brutto REAL,
          netto REAL,
          ust_amount REAL,
          ust_rate REAL,
          currency TEXT NOT NULL DEFAULT 'EUR',
          description TEXT,
          beleg_classification TEXT,
          payment_status TEXT NOT NULL DEFAULT 'unknown',
          source TEXT NOT NULL DEFAULT 'manual',
          external_id TEXT,
          needs_review INTEGER NOT NULL DEFAULT 0,
          notes TEXT,
          is_cancelled INTEGER NOT NULL DEFAULT 0,
          shipment_origin TEXT,
          shipment_origin_state TEXT,
          billing_land TEXT,
          tax_rate_id TEXT,
          realisiert_am TEXT,
          tax_basis_netto REAL,
          tax_basis_ust REAL
        );
        CREATE TABLE belegtransaktion_position (
          id TEXT PRIMARY KEY,
          belegtransaktion_id TEXT NOT NULL,
          product_id TEXT,
          position_nr INTEGER NOT NULL DEFAULT 1,
          description TEXT NOT NULL,
          quantity REAL NOT NULL DEFAULT 1,
          unit_price_netto REAL,
          ust_rate REAL,
          total_netto REAL,
          total_brutto REAL,
          created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        CREATE TABLE tax_rate (
          id TEXT PRIMARY KEY,
          country TEXT,
          rate REAL,
          treatment TEXT,
          valid_from TEXT,
          valid_to TEXT
        );
        CREATE TABLE vat_entry (
          id TEXT PRIMARY KEY,
          belegtransaktion_id TEXT NOT NULL,
          position_id TEXT,
          jurisdiction TEXT NOT NULL,
          kennzahl TEXT NOT NULL,
          bemessung REAL NOT NULL,
          steuer REAL NOT NULL,
          role TEXT NOT NULL,
          fall INTEGER,
          period_year INTEGER NOT NULL,
          period_quarter INTEGER NOT NULL,
          created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        """
    )
    await _trigger_aus_migrationen(db)
    # Migration 104 (Teilbelege) vollständig: Teil-Spalte, Aufteilungstabelle, eindeutiger Index
    # und Trigger. Ohne sie prüfte kein Test, ob der Sync die Regeln der Datenbank einhält.
    await db.executescript((Path(__file__).resolve().parents[1] / 'migrations'
                            / '104_beleg_aufteilung_teilbelege.sql').read_text(encoding='utf-8'))
    return db


@pytest.mark.asyncio
async def test_upsert_woocommerce_order_transactions_feeds_june_revenue_summary():
    db = await _setup_db()
    orders = [
        {
            'id': 981,
            'number': '981',
            'status': 'processing',
            'date_created': '2026-06-12T10:11:12',
            'total': '238.00',
            'total_tax': '38.00',
            'currency': 'EUR',
            'billing': {'email': 'kunde@example.com'},
            'line_items': [
                {
                    'product_id': 42,
                    'name': 'Starter Paket',
                    'sku': 'STARTER',
                    'quantity': 2,
                    'total': '200.00',
                    'total_tax': '38.00',
                },
            ],
        },
    ]

    inserted, updated, cancelled, _, _, _, _ = await upsert_woocommerce_order_transactions(
        db,
        orders,
        {'kunde@example.com': 'cust-1'},
    )
    await db.commit()

    summary = await fetch_woocommerce_revenue_summary(db, 2026)

    assert inserted == 1
    assert updated == 0
    assert cancelled == 0
    assert summary.months[5].brutto == 238.0
    assert summary.months[5].orders == 1
    assert summary.months[5].quantity == 2.0
    assert summary.monthly_products[6][0].label == 'Starter Paket'
    assert summary.monthly_products[6][0].quantity == 2.0
    assert summary.monthly_products[6][0].brutto == 238.0

    await db.close()


@pytest.mark.asyncio
async def test_upsert_woocommerce_order_transactions_adds_residual_shipping_position():
    # Synthetisches Zahlenmuster (P1, Codex-Review: keine realen Beleg-/Kundendaten im Repo) für
    # das am 13.08.2026 im DATEV-Ledger-Abgleich beobachtete Muster - der Belegkopf enthält
    # Versand, die line_items summieren weniger (WooCommerce führt Versand in shipping_lines,
    # nicht line_items). Der Fix ergänzt die Differenz als eigene Position mit quantity=0
    # (P2, Codex-Review: keine Phantom-Stückzahl in fetch_woocommerce_revenue_summary).
    db = await _setup_db()
    orders = [
        {
            'id': 900301,
            'number': '900301',
            'status': 'completed',
            'date_created': '2026-03-11T09:00:00',
            'total': '250.00',
            'total_tax': '47.50',
            'currency': 'EUR',
            'billing': {'email': 'kunde900301@example.com', 'country': 'DE'},
            'line_items': [
                {'name': 'Testprodukt', 'quantity': 1, 'total': '180.00', 'total_tax': '34.20'},
            ],
        },
    ]

    inserted, updated, cancelled, _, _, _, _ = await upsert_woocommerce_order_transactions(
        db, orders, {'kunde900301@example.com': 'cust-1'},
    )
    await db.commit()
    assert inserted == 1

    positions = await (await db.execute(
        'SELECT position_nr, description, product_id, quantity, total_netto, total_brutto'
        ' FROM belegtransaktion_position ORDER BY position_nr'
    )).fetchall()

    assert len(positions) == 2
    assert positions[0]['description'] == 'Testprodukt'
    rest = positions[1]
    assert rest['description'] == 'Versand / sonstige Position'
    assert rest['product_id'] is None
    assert rest['quantity'] == 0
    assert round(rest['total_netto'], 2) == 22.50
    assert round(rest['total_brutto'], 2) == 35.80

    # Kernanspruch des Fixes: Positionssumme == Belegkopf (netto/brutto)
    header = await (await db.execute(
        "SELECT netto, brutto FROM belegtransaktion WHERE external_id = '900301'"
    )).fetchone()
    assert round(sum(p['total_netto'] for p in positions), 2) == header['netto']
    assert round(sum(p['total_brutto'] for p in positions), 2) == header['brutto']

    # P2 (Codex-Review): die Residuum-Position darf keine Phantom-Stückzahl in die Cockpit-
    # Umsatzsumme einbringen - nur das reale Produkt zählt als verkaufte Einheit - und nicht als
    # eigenes 'Produkt' im Ranking auftauchen (könnte ein echtes Produkt aus dem Top-N verdrängen).
    summary = await fetch_woocommerce_revenue_summary(db, 2026)
    assert summary.months[2].quantity == 1.0
    assert [p.label for p in summary.products] == ['Testprodukt']
    assert [p.label for p in summary.monthly_products[3]] == ['Testprodukt']

    await db.close()


@pytest.mark.asyncio
async def test_upsert_woocommerce_order_transactions_no_residual_position_when_positions_match_header():
    db = await _setup_db()
    orders = [
        {
            'id': 910000005,
            'number': '910000005',
            'status': 'completed',
            'date_created': '2026-05-08T09:00:00',
            'total': '119.00',
            'total_tax': '19.00',
            'currency': 'EUR',
            'billing': {'email': 'ohneversand@example.com', 'country': 'DE'},
            'line_items': [
                {'name': 'DE Produkt', 'quantity': 1, 'total': '100.00', 'total_tax': '19.00'},
            ],
        },
    ]

    await upsert_woocommerce_order_transactions(
        db, orders, {'ohneversand@example.com': 'cust-2'},
    )
    await db.commit()

    positions = await (await db.execute(
        'SELECT description FROM belegtransaktion_position ORDER BY position_nr'
    )).fetchall()
    assert len(positions) == 1
    assert positions[0]['description'] == 'DE Produkt'

    await db.close()


@pytest.mark.asyncio
async def test_upsert_woocommerce_order_transactions_negative_residual_from_discount():
    # Rabatt-Fall: line_items summieren MEHR als der Belegkopf (Coupon reduziert nur den
    # Bestellwert, nicht jede line_item.total) - das Residuum wird dann negativ. Der Fix darf
    # nicht crashen und muss die negative Position ebenso anlegen wie eine positive.
    db = await _setup_db()
    orders = [
        {
            'id': 910000006,
            'number': '910000006',
            'status': 'completed',
            'date_created': '2026-05-09T09:00:00',
            'total': '90.00',
            'total_tax': '14.37',
            'currency': 'EUR',
            'billing': {'email': 'rabatt@example.com', 'country': 'DE'},
            'line_items': [
                {'name': 'DE Produkt', 'quantity': 1, 'total': '100.00', 'total_tax': '19.00'},
            ],
        },
    ]

    await upsert_woocommerce_order_transactions(
        db, orders, {'rabatt@example.com': 'cust-3'},
    )
    await db.commit()

    positions = await (await db.execute(
        'SELECT description, total_netto, total_brutto FROM belegtransaktion_position ORDER BY position_nr'
    )).fetchall()
    assert len(positions) == 2
    rest = positions[1]
    assert rest['description'] == 'Versand / sonstige Position'
    assert round(rest['total_netto'], 2) == -24.37
    assert round(rest['total_brutto'], 2) == -29.00

    await db.close()


@pytest.mark.asyncio
async def test_membership_only_order_with_shipping_residual_stays_excluded_from_revenue():
    # Regression (P1, Codex-Review): eine reine Foerdermitgliedschafts-Order ist Fremdgeld (0%
    # USt, kein eigener Umsatz - income_realisierungs_filter, tax_report_repo.py) und darf durch
    # die Residuum-Position (Versandanteil, product_id=NULL) NICHT faelschlich als Misch-Order
    # mit echtem Produkt gelten. Vor dem Fix (product_id IS NOT NULL im Mitgliedschafts-Filter)
    # haette die Residuum-Position die 'NOT LIKE mitgliedschaft'-EXISTS-Bedingung erfuellt und
    # die gesamte Order in die Umsatzsumme gezogen.
    db = await _setup_db()
    orders = [
        {
            'id': 900401,
            'number': '900401',
            'status': 'completed',
            'date_created': '2026-05-10T09:00:00',
            'total': '132.00',
            'total_tax': '22.00',
            'currency': 'EUR',
            'billing': {'email': 'mitglied900401@example.com', 'country': 'AT'},
            'line_items': [
                {'name': 'Fördermitgliedschaft', 'quantity': 1, 'total': '100.00', 'total_tax': '20.00'},
            ],
        },
    ]

    await upsert_woocommerce_order_transactions(
        db, orders, {'mitglied900401@example.com': 'cust-4'},
    )
    await db.commit()

    positions = await (await db.execute(
        'SELECT description, product_id FROM belegtransaktion_position ORDER BY position_nr'
    )).fetchall()
    assert len(positions) == 2
    assert positions[1]['product_id'] is None

    summary = await fetch_woocommerce_revenue_summary(db, 2026)
    assert summary.months[4].brutto == 0.0
    assert summary.months[4].orders == 0

    await db.close()


def _at_order(order_id: int, country: str) -> dict:
    return {
        'id': order_id,
        'number': str(order_id),
        'status': 'completed',
        'date_created': '2026-05-04T09:00:00',
        'total': '144.00',
        'total_tax': '24.00',
        'currency': 'EUR',
        'billing': {'email': f'kunde{order_id}@example.com', 'country': country},
        'line_items': [
            {'name': 'AT Produkt', 'product_id': 1007, 'quantity': 1,
             'total': '120.00', 'total_tax': '24.00'},
        ],
    }


# Produktzuordnung fuer die Tests: 1007 ist die Beispielprodukt A, Regel `at-bei-at-ch`
# (Lieferland AT oder CH ab Oesterreich, sonst ab Deutschland). Die Tests pruefen
# damit dieselben Endzustaende wie vorher, aber aus dem richtigen Grund: nicht weil
# das Kundenland AT ist, sondern weil dieses Produkt bei AT-Ziel aus AT kommt.
TESTREGELN = {1007: 'at-bei-at-ch'}


# Der echte Abruf, bevor die Fixture unten ihn für die Sync-Tests ersetzt.
_ECHTER_SENDUNGSABRUF = woocommerce_customer_sync._fetch_sendungen

@pytest.fixture(autouse=True)
def _keine_sendungsabfrage(monkeypatch: pytest.MonkeyPatch):
    """Die Sync-Tests laufen ohne Shop. Die Sendungs-API fragt der Sync nur bei Bestellungen ab,
    deren Herkunft die Sendungen ändern können; hier gilt sie als nicht abgefragt, damit die
    bisherigen Erwartungen weiter die Grundregel prüfen. Tests der Sendungen setzen sie selbst."""
    async def nicht_abgefragt(creds, order_ids):
        return {}
    monkeypatch.setattr(woocommerce_customer_sync, '_fetch_sendungen', nicht_abgefragt)


async def _fake_fetch_produktregeln(creds, _regeln=TESTREGELN):
    """Ersetzt den Shop-Abruf der Attributzuordnung in den Sync-Tests.

    sync_woocommerce_customers holt die Zuordnung einmal je Lauf über die
    WooCommerce-REST-API. Ohne diesen Patch bräche der Sync mit leeren Creds ab -
    das ist beabsichtigt (ein Lauf ohne Zuordnung würde Belege ohne Herkunft
    anlegen und die dauerhaft einfrieren), in den Tests wird die Zuordnung
    deshalb gestellt statt geholt.
    """
    return dict(_regeln)


@pytest.mark.asyncio
async def test_upsert_woocommerce_order_transactions_setzt_shipment_origin_at_aus_produktregel():
    # Die Herkunft kommt aus dem Shop-Attribut plus Lieferland, nicht aus dem Kundenland:
    # Produkt 1007 trägt `at-bei-at-ch`, Lieferland ist AT, also Warenbewegung ab Österreich.
    db = await _setup_db()
    await db.execute("INSERT INTO customer (id, name, land) VALUES ('cust-at', 'AT Kunde', 'AT')")
    await db.commit()

    await upsert_woocommerce_order_transactions(
        db, [_at_order(9001, 'AT')], {'kunde9001@example.com': 'cust-at'},
        produktregeln=TESTREGELN,
    )
    await db.commit()

    row = await (await db.execute(
        "SELECT shipment_origin FROM belegtransaktion WHERE external_id = '9001'"
    )).fetchone()
    assert row['shipment_origin'] == 'AT'

    # Nach rebuild_vat_entries entsteht der AT-Ledger-Eintrag (Fall 2, Kz.022) - derselbe
    # Mechanismus, der die AT-UVA-Ausgangsseite speist (vat_ledger.rebuild_vat_entries).
    await rebuild_vat_entries(db)
    entry = await (await db.execute(
        "SELECT jurisdiction, kennzahl, bemessung, steuer FROM vat_entry"
        " WHERE belegtransaktion_id = (SELECT id FROM belegtransaktion WHERE external_id = '9001')"
    )).fetchone()
    assert entry is not None
    assert entry['jurisdiction'] == 'AT'
    assert entry['kennzahl'] == '022'
    assert entry['bemessung'] == 120.00
    assert entry['steuer'] == 24.00

    await db.close()


@pytest.mark.asyncio
async def test_upsert_woocommerce_order_transactions_leaves_shipment_origin_null_for_de_billing_country():
    db = await _setup_db()
    await db.execute("INSERT INTO customer (id, name, land) VALUES ('cust-de', 'DE Kunde', 'DE')")
    await db.commit()

    await upsert_woocommerce_order_transactions(
        db, [_at_order(9002, 'DE')], {'kunde9002@example.com': 'cust-de'},
    )
    await db.commit()

    row = await (await db.execute(
        "SELECT shipment_origin FROM belegtransaktion WHERE external_id = '9002'"
    )).fetchone()
    assert row['shipment_origin'] is None

    await db.close()


@pytest.mark.asyncio
async def test_upsert_woocommerce_order_transactions_zielland_der_order_schlaegt_customer_land():
    # Das Zielland DIESER Order ist maßgeblich, nicht customer.land (das nur die Annäherung des
    # historischen Backfills ist). Kunde ist in der DB als DE geführt, liefert laut Adresse
    # dieser Order aber nach AT - bei Regel `at-bei-at-ch` heisst das Versand ab Österreich.
    db = await _setup_db()
    await db.execute("INSERT INTO customer (id, name, land) VALUES ('cust-umzug', 'Umgezogener Kunde', 'DE')")
    await db.commit()

    await upsert_woocommerce_order_transactions(
        db, [_at_order(9004, 'AT')], {'kunde9004@example.com': 'cust-umzug'},
        produktregeln=TESTREGELN,
    )
    await db.commit()

    row = await (await db.execute(
        "SELECT shipment_origin FROM belegtransaktion WHERE external_id = '9004'"
    )).fetchone()
    assert row['shipment_origin'] == 'AT'

    await db.close()


@pytest.mark.asyncio
async def test_upsert_woocommerce_order_transactions_2026_update_haelt_shipment_origin():
    # Der UPDATE-Zweig erhält eine geprüfte Versandherkunft. Das Kundenland allein
    # belegt keinen Versandursprung. Ein bestehender Wert bleibt deshalb stehen,
    # unabhängig vom Jahr. Neue Belege bekommen ihren Wert weiterhin im INSERT.
    db = await _setup_db()
    await db.execute("INSERT INTO customer (id, name, land) VALUES ('cust-2026', '2026 Kunde', 'DE')")
    await db.execute(
        """
        INSERT INTO belegtransaktion
          (id, type, customer_id, date, month, year, invoice_number, brutto, netto, ust_amount,
           ust_rate, currency, source, external_id, is_cancelled, shipment_origin)
        VALUES ('bt-2026', 'income', 'cust-2026', '2026-05-04', 5, 2026, '9005', 144.00, 120.00,
                24.00, 0.20, 'EUR', 'woocommerce', '9005', 0, NULL)
        """
    )
    await db.commit()

    await upsert_woocommerce_order_transactions(
        db, [_at_order(9005, 'AT')], {'kunde9005@example.com': 'cust-2026'},
    )
    await db.commit()

    row = await (await db.execute(
        "SELECT shipment_origin FROM belegtransaktion WHERE external_id = '9005'"
    )).fetchone()
    assert row['shipment_origin'] is None, (
        'Ein Resync darf eine geprüfte Herkunft nicht überschreiben, auch nicht ab 2026.')

    await db.close()


@pytest.mark.asyncio
async def test_upsert_woocommerce_order_transactions_pre_2026_update_keeps_shipment_origin_null():
    # Gegencheck MITTEL 9: ein 2024er-Beleg (vor der Datumsgrenze) bleibt bei einem Resync
    # unverändert NULL, selbst wenn die aktuelle Order-Adresse AT wäre - reconcile_at_ledger_
    # fibu.py hat genau diese Jahrgänge (2023-2025) gezielt zurückgesetzt, das darf ein
    # Resync nicht stillschweigend wieder aufheben.
    db = await _setup_db()
    await db.execute("INSERT INTO customer (id, name, land) VALUES ('cust-2024', '2024 Kunde', 'DE')")
    await db.execute(
        """
        INSERT INTO belegtransaktion
          (id, type, customer_id, date, month, year, invoice_number, brutto, netto, ust_amount,
           ust_rate, currency, source, external_id, is_cancelled, shipment_origin)
        VALUES ('bt-2024', 'income', 'cust-2024', '2024-05-04', 5, 2024, '9006', 144.00, 120.00,
                24.00, 0.20, 'EUR', 'woocommerce', '9006', 0, NULL)
        """
    )
    await db.commit()

    old_order = _at_order(9006, 'AT')
    old_order['date_created'] = '2024-05-04T09:00:00'
    await upsert_woocommerce_order_transactions(
        db, [old_order], {'kunde9006@example.com': 'cust-2024'},
    )
    await db.commit()

    row = await (await db.execute(
        "SELECT shipment_origin FROM belegtransaktion WHERE external_id = '9006'"
    )).fetchone()
    assert row['shipment_origin'] is None

    await db.close()


@pytest.mark.asyncio
async def test_upsert_woocommerce_order_transactions_resync_does_not_overwrite_existing_shipment_origin():
    # Gegencheck zu reconcile_at_ledger_fibu.py und zur DATEV-Gegenprobe: beide setzen die
    # Herkunft einzelner Belege gezielt, und ein Resync darf das nicht stillschweigend wieder
    # aufheben. Der Beleg entsteht hier mit einer echten Herkunft aus der Produktregel ('AT',
    # Lieferland AT bei Regel at-bei-at-ch) und wird danach gezielt zurückgesetzt - erst damit
    # beweist der Test etwas. Ohne die Regeln lieferte schon der INSERT NULL, und die Prüfung
    # am Ende wäre die Tautologie "NULL bleibt NULL".
    db = await _setup_db()
    await db.execute("INSERT INTO customer (id, name, land) VALUES ('cust-at', 'AT Kunde', 'AT')")
    await db.commit()
    order = _at_order(9003, 'AT')
    await upsert_woocommerce_order_transactions(
        db, [order], {'kunde9003@example.com': 'cust-at'}, produktregeln=TESTREGELN,
    )
    await db.commit()
    vorher = await (await db.execute(
        "SELECT shipment_origin FROM belegtransaktion WHERE external_id = '9003'"
    )).fetchone()
    assert vorher['shipment_origin'] == 'AT', 'Vorbedingung: der INSERT setzt die Herkunft.'

    # Reconcile-Skript-Effekt simulieren: shipment_origin gezielt zurückgesetzt.
    await db.execute(
        "UPDATE belegtransaktion SET shipment_origin = NULL WHERE external_id = '9003'"
    )
    await db.commit()

    await upsert_woocommerce_order_transactions(
        db, [order], {'kunde9003@example.com': 'cust-at'}, produktregeln=TESTREGELN,
    )
    await db.commit()

    row = await (await db.execute(
        "SELECT shipment_origin FROM belegtransaktion WHERE external_id = '9003'"
    )).fetchone()
    assert row['shipment_origin'] is None, (
        'Der Resync darf die zurückgesetzte Herkunft nicht aus der Produktregel neu setzen.')

    await db.close()


@pytest.mark.asyncio
async def test_upsert_woocommerce_order_transactions_resync_haelt_abweichende_gepruefte_herkunft():
    # Ein geprüfter DATEV-Befund hat Vorrang vor der Produktregel. Ein Resync muss
    # die bestätigte Herkunft erhalten, auch wenn sie dem Produktattribut widerspricht.
    db = await _setup_db()
    await db.execute("INSERT INTO customer (id, name, land) VALUES ('cust-datev', 'AT Kunde', 'AT')")
    await db.commit()
    order = _at_order(9414, 'AT')
    await upsert_woocommerce_order_transactions(
        db, [order], {'kunde9414@example.com': 'cust-datev'}, produktregeln=TESTREGELN,
    )
    await db.commit()
    # DATEV-Gegenprobe simulieren: der Beleg ist nachweislich deutsche Ausfuhr.
    await db.execute(
        "UPDATE belegtransaktion SET shipment_origin = 'DE' WHERE external_id = '9414'"
    )
    await db.commit()

    await upsert_woocommerce_order_transactions(
        db, [order], {'kunde9414@example.com': 'cust-datev'}, produktregeln=TESTREGELN,
    )
    await db.commit()

    row = await (await db.execute(
        "SELECT shipment_origin FROM belegtransaktion WHERE external_id = '9414'"
    )).fetchone()
    assert row['shipment_origin'] == 'DE', (
        'Eine geprüfte Einzelfallbuchung schlägt die Produktregel und darf nicht '
        'vom Resync überschrieben werden.')

    await db.close()


@pytest.mark.asyncio
async def test_upsert_woocommerce_order_transactions_sets_realisiert_am_on_first_paid_observation():
    # P1 Runde 4 (Codex-Review): der dauerhafte Realisierungsnachweis wird beim ersten
    # beobachteten payment_status='paid' gesetzt - direkt im selben INSERT (Migration 095).
    db = await _setup_db()
    await db.execute("INSERT INTO customer (id, name, land) VALUES ('cust-at', 'AT Kunde', 'AT')")
    await db.commit()

    await upsert_woocommerce_order_transactions(
        db, [_at_order(9007, 'AT')], {'kunde9007@example.com': 'cust-at'},
    )
    await db.commit()

    row = await (await db.execute(
        "SELECT realisiert_am FROM belegtransaktion WHERE external_id = '9007'"
    )).fetchone()
    assert row['realisiert_am'] is not None

    await db.close()


@pytest.mark.asyncio
async def test_upsert_woocommerce_order_transactions_keeps_realisiert_am_after_cancellation():
    # P1 Runde 4 (Codex-Review): realisiert_am ist ein One-Way-Marker - der Cancel-Zweig setzt
    # payment_status auf 'unknown' zurück, darf realisiert_am aber NICHT anfassen, sonst geht
    # der einzige Nachweis verloren, dass der Beleg vor der Stornierung realisiert war.
    db = await _setup_db()
    await db.execute("INSERT INTO customer (id, name, land) VALUES ('cust-at', 'AT Kunde', 'AT')")
    await db.commit()

    order = _at_order(9008, 'AT')
    await upsert_woocommerce_order_transactions(db, [order], {'kunde9008@example.com': 'cust-at'})
    await db.commit()
    marker_before = (await (await db.execute(
        "SELECT realisiert_am FROM belegtransaktion WHERE external_id = '9008'"
    )).fetchone())['realisiert_am']
    assert marker_before is not None

    cancelled_order = dict(order, status='cancelled')
    await upsert_woocommerce_order_transactions(db, [cancelled_order], {'kunde9008@example.com': 'cust-at'})
    await db.commit()

    row = await (await db.execute(
        "SELECT is_cancelled, payment_status, realisiert_am FROM belegtransaktion WHERE external_id = '9008'"
    )).fetchone()
    assert row['is_cancelled'] == 1
    assert row['payment_status'] == 'unknown'
    assert row['realisiert_am'] == marker_before

    await db.close()


@pytest.mark.asyncio
async def test_completed_then_cancelled_woocommerce_order_appears_as_berichtigung():
    # Codex-Repro (P1, Runde 4): completed -> cancelled lieferte vorher eine LEERE
    # Berichtigungsliste, weil der Cancel-Zweig payment_status auf 'unknown' zurücksetzte und
    # fetch_at_ledger_berichtigungen bis dahin genau darauf filterte. Mit realisiert_am (One-
    # Way-Marker, Migration 095) erscheint der vormals bezahlte, jetzt stornierte AT-Beleg
    # korrekt als eigene Berichtigungszeile.
    db = await _setup_db()
    await db.execute("INSERT INTO customer (id, name, land) VALUES ('cust-at-storno', 'AT Kunde Storno', 'AT')")
    await db.commit()

    order = _at_order(9009, 'AT')
    order['status'] = 'completed'
    await upsert_woocommerce_order_transactions(
        db, [order], {'kunde9009@example.com': 'cust-at-storno'}, produktregeln=TESTREGELN)
    await db.commit()

    cancelled_order = dict(order, status='cancelled')
    await upsert_woocommerce_order_transactions(
        db, [cancelled_order], {'kunde9009@example.com': 'cust-at-storno'}, produktregeln=TESTREGELN)
    await db.commit()

    berichtigungen = await fetch_at_ledger_berichtigungen(db, ('2026-04-01', '2026-07-01'))
    assert len(berichtigungen) == 1
    assert berichtigungen[0]['external_id'] == '9009'
    assert berichtigungen[0]['netto'] == 120.00

    await db.close()


@pytest.mark.asyncio
async def test_upsert_woocommerce_order_transactions_processing_status_does_not_set_realisiert_am():
    # P1-a (Codex-Review Runde 5): PAID_STATUSES ist weiter gefasst als die tatsächliche Ledger-
    # Realisierung (nur status=='completed', s. _is_realisiert) - eine 'processing'-Order darf
    # realisiert_am NICHT setzen, sonst markiert der Marker auch nie realisierte Belege.
    db = await _setup_db()
    await db.execute("INSERT INTO customer (id, name, land) VALUES ('cust-at', 'AT Kunde', 'AT')")
    await db.commit()

    order = _at_order(9010, 'AT')
    order['status'] = 'processing'
    await upsert_woocommerce_order_transactions(db, [order], {'kunde9010@example.com': 'cust-at'})
    await db.commit()

    row = await (await db.execute(
        "SELECT realisiert_am FROM belegtransaktion WHERE external_id = '9010'"
    )).fetchone()
    assert row['realisiert_am'] is None

    await db.close()


@pytest.mark.asyncio
async def test_processing_then_cancelled_woocommerce_order_is_not_a_berichtigung():
    # Codex-Szenario (Runde 5): processing -> cancelled, nie 'completed' gewesen, darf NICHT als
    # Berichtigung erscheinen - kein realisiert_am gesetzt, da _is_realisiert('processing') False
    # ist (Gegencheck zum Codex-Repro completed->cancelled aus Runde 4).
    db = await _setup_db()
    await db.execute("INSERT INTO customer (id, name, land) VALUES ('cust-at-proc', 'AT Kunde processing', 'AT')")
    await db.commit()

    order = _at_order(9011, 'AT')
    order['status'] = 'processing'
    await upsert_woocommerce_order_transactions(db, [order], {'kunde9011@example.com': 'cust-at-proc'})
    await db.commit()

    cancelled_order = dict(order, status='cancelled')
    await upsert_woocommerce_order_transactions(db, [cancelled_order], {'kunde9011@example.com': 'cust-at-proc'})
    await db.commit()

    berichtigungen = await fetch_at_ledger_berichtigungen(db, ('2026-04-01', '2026-07-01'))
    assert berichtigungen == []

    await db.close()


async def _setup_sync_db() -> aiosqlite.Connection:
    """Vollständigeres Schema für den End-to-End-Sync-Test (sync_woocommerce_customers) -
    braucht mehr Spalten/Tabellen als _setup_db (customer-Stammdaten, customer_order_snapshot)."""
    db = await _setup_db()
    await db.executescript(
        """
        ALTER TABLE customer ADD COLUMN display_name TEXT;
        ALTER TABLE customer ADD COLUMN email TEXT;
        ALTER TABLE customer ADD COLUMN contact_person TEXT;
        ALTER TABLE customer ADD COLUMN phone TEXT;
        ALTER TABLE customer ADD COLUMN strasse TEXT;
        ALTER TABLE customer ADD COLUMN plz TEXT;
        ALTER TABLE customer ADD COLUMN ort TEXT;
        ALTER TABLE customer ADD COLUMN status TEXT NOT NULL DEFAULT 'active';
        ALTER TABLE customer ADD COLUMN external_source TEXT;
        ALTER TABLE customer ADD COLUMN external_id TEXT;
        ALTER TABLE customer ADD COLUMN first_order_date TEXT;
        ALTER TABLE customer ADD COLUMN last_order_date TEXT;
        ALTER TABLE customer ADD COLUMN total_orders INTEGER NOT NULL DEFAULT 0;
        ALTER TABLE customer ADD COLUMN total_revenue_netto REAL NOT NULL DEFAULT 0;
        ALTER TABLE customer ADD COLUMN total_revenue_brutto REAL NOT NULL DEFAULT 0;
        ALTER TABLE customer ADD COLUMN notes TEXT;
        ALTER TABLE customer ADD COLUMN updated_at TEXT;
        CREATE TABLE customer_order_snapshot (
          id TEXT PRIMARY KEY,
          customer_id TEXT NOT NULL,
          source TEXT NOT NULL DEFAULT 'woocommerce',
          external_order_id TEXT,
          order_number TEXT,
          date TEXT,
          status TEXT,
          paid INTEGER NOT NULL DEFAULT 0,
          products_json TEXT NOT NULL DEFAULT '[]',
          total_brutto REAL NOT NULL DEFAULT 0,
          currency TEXT NOT NULL DEFAULT 'EUR',
          lieferland TEXT,
          created_at TEXT NOT NULL DEFAULT (datetime('now')),
          updated_at TEXT NOT NULL DEFAULT (datetime('now')),
          UNIQUE(source, external_order_id)
        );
        """
    )
    await db.commit()
    await _trigger_aus_migrationen(db)
    return db


@pytest.mark.asyncio
async def test_rebuild_vat_entries_snapshot_fallback_keeps_paid_belege_without_snapshot():
    # P1 (Codex-Re-Review, Realisierungsfilter-Regression): ein älterer/rückwirkend
    # befüllter AT-Beleg OHNE customer_order_snapshot-Zeile darf beim delete-and-rebuild
    # NICHT dauerhaft aus dem Ledger fallen. Fallback: bezahlt (payment_status='paid') -> bleibt;
    # nicht bezahlt -> bleibt draußen (kein stiller Realisierungs-Freifahrtschein).
    db = await _setup_sync_db()
    await db.execute("INSERT INTO customer (id, name, land) VALUES ('cust-alt-at', 'Altbestand AT Kunde', 'AT')")
    await db.executemany(
        """
        INSERT INTO belegtransaktion
          (id, type, customer_id, date, month, year, invoice_number, brutto, netto, ust_amount,
           ust_rate, currency, source, external_id, is_cancelled, shipment_origin, payment_status)
        VALUES (?, 'income', 'cust-alt-at', '2025-05-04', 5, 2025, ?, 144.00, 120.00, 24.00, 0.20,
                'EUR', 'woocommerce', ?, 0, 'AT', ?)
        """,
        [
            ('bt-alt-paid', '910000012', '8501', 'paid'),
            ('bt-alt-unpaid', '910000013', '8502', 'unknown'),
        ],
    )
    await db.commit()
    # Bewusst KEINE customer_order_snapshot-Zeile für 8501/8502 - genau der Altbestand-Fall.

    await rebuild_vat_entries(db)

    entry_paid = await (await db.execute(
        "SELECT jurisdiction, kennzahl FROM vat_entry WHERE belegtransaktion_id = 'bt-alt-paid'"
    )).fetchone()
    assert entry_paid is not None
    assert entry_paid['jurisdiction'] == 'AT'
    assert entry_paid['kennzahl'] == '022'

    entry_unpaid = await (await db.execute(
        "SELECT id FROM vat_entry WHERE belegtransaktion_id = 'bt-alt-unpaid'"
    )).fetchone()
    assert entry_unpaid is None

    await db.close()


@pytest.mark.asyncio
async def test_rebuild_vat_entries_uses_billing_land_over_customer_land():
    # P1-1 (Codex-Review): billing.country DIESER Order muss auch die Fall-Klassifikation
    # erreichen, nicht nur shipment_origin - ein DE-Kunde mit AT-Order darf nicht in Fall 3
    # (Kz.81) landen, sondern muss Fall 2 (Kz.022) sein ("billing gewinnt" war sonst nur
    # halb umgesetzt).
    db = await _setup_db()
    await db.execute("INSERT INTO customer (id, name, land) VALUES ('cust-de-at-order', 'DE Kunde', 'DE')")
    await db.commit()

    await upsert_woocommerce_order_transactions(
        db, [_at_order(9201, 'AT')], {'kunde9201@example.com': 'cust-de-at-order'},
        produktregeln=TESTREGELN,
    )
    await db.commit()
    await rebuild_vat_entries(db)

    beleg = await (await db.execute(
        "SELECT id FROM belegtransaktion WHERE external_id = '9201'"
    )).fetchone()
    entry = await (await db.execute(
        "SELECT jurisdiction, kennzahl FROM vat_entry WHERE belegtransaktion_id = ?",
        (beleg['id'],),
    )).fetchone()
    assert entry is not None
    assert entry['jurisdiction'] == 'AT'
    assert entry['kennzahl'] == '022'

    await db.close()


@pytest.mark.asyncio
async def test_2026_update_erzeugt_keine_zwei_steuerwahrheiten():
    # ⛔ UMGESCHRIEBEN am 21.08.2026. Das frühere P1-2 (Codex-Review) sicherte, dass eine
    # 2026er-Adresskorrektur auf AT die tax_rate_id im selben UPDATE nullt, damit ein Umsatz
    # nicht gleichzeitig als DE-Inlandsumsatz und im AT-Ledger zählt. Seit der Sync die
    # Herkunft gar nicht mehr überschreibt, entsteht dieser Wechsel im Resync nicht mehr -
    # und damit auch der Anlass zum Nullen nicht. Die Invariante dahinter bleibt und wird
    # hier weiter geprüft: ein Beleg trägt nie zwei Steuerwahrheiten gleichzeitig. Wer die
    # Herkunft eines Bestandsbelegs ändern will, nutzt den geprüften Korrekturlauf, der
    # rebuild_vat_entries selbst aufruft.
    db = await _setup_db()
    await db.execute("INSERT INTO customer (id, name, land) VALUES ('cust-reklass', 'Reklassifizierter Kunde', 'DE')")
    await db.execute("INSERT INTO tax_rate (id, country, rate, treatment) VALUES ('tr-de-19', 'DE', 0.19, 'inland_regelsatz')")
    await db.execute(
        """
        INSERT INTO belegtransaktion
          (id, type, customer_id, date, month, year, invoice_number, brutto, netto, ust_amount,
           ust_rate, currency, source, external_id, is_cancelled, shipment_origin, tax_rate_id)
        VALUES ('bt-reklass', 'income', 'cust-reklass', '2026-05-04', 5, 2026, '9202', 144.00,
                120.00, 24.00, 0.20, 'EUR', 'woocommerce', '9202', 0, NULL, 'tr-de-19')
        """
    )
    await db.commit()

    await upsert_woocommerce_order_transactions(
        db, [_at_order(9202, 'AT')], {'kunde9202@example.com': 'cust-reklass'},
    )
    await db.commit()
    await rebuild_vat_entries(db)

    row = await (await db.execute(
        "SELECT tax_rate_id, shipment_origin FROM belegtransaktion WHERE external_id = '9202'"
    )).fetchone()
    # Der Resync lässt beide Felder unangetastet: Herkunft bleibt NULL, die
    # DE-Klassifikation bleibt bestehen.
    assert row['shipment_origin'] is None
    assert row['tax_rate_id'] == 'tr-de-19'
    # Die Invariante: kein AT-Ledger-Eintrag, solange die Herkunft nicht AT ist.
    # Sonst stünde derselbe Umsatz zugleich in der DE-Menge und im AT-Ledger.
    entry = await (await db.execute(
        "SELECT jurisdiction, kennzahl FROM vat_entry WHERE belegtransaktion_id = 'bt-reklass'"
    )).fetchone()
    assert entry is None

    await db.close()


@pytest.mark.asyncio
async def test_sync_woocommerce_customers_only_realizes_completed_paid_at_orders(
    monkeypatch: pytest.MonkeyPatch,
):
    # P1-3 (Codex-Review): Kz.022 zählte bisher auch unbezahlte/processing-Orders - die
    # Rechnungsliste (income_realisierungs_filter) tat das nicht, Zusammenfassung und Liste
    # liefen auseinander. rebuild_vat_entries nutzt jetzt denselben Realisierungsfilter.
    db = await _setup_sync_db()

    async def fake_fetch_orders_processing(creds, year=None):
        order = _at_order(9301, 'AT')
        order['status'] = 'processing'
        return [order]

    monkeypatch.setattr(woocommerce_customer_sync, '_fetch_orders', fake_fetch_orders_processing)
    monkeypatch.setattr(woocommerce_customer_sync, '_fetch_produktregeln', _fake_fetch_produktregeln)
    await sync_woocommerce_customers(db, {})
    await db.commit()

    beleg = await (await db.execute(
        "SELECT id FROM belegtransaktion WHERE external_id = '9301'"
    )).fetchone()
    assert beleg is not None
    entry_processing = await (await db.execute(
        "SELECT id FROM vat_entry WHERE belegtransaktion_id = ?", (beleg['id'],),
    )).fetchone()
    assert entry_processing is None

    async def fake_fetch_orders_completed(creds, year=None):
        order = _at_order(9301, 'AT')
        order['status'] = 'completed'
        return [order]

    monkeypatch.setattr(woocommerce_customer_sync, '_fetch_orders', fake_fetch_orders_completed)
    await sync_woocommerce_customers(db, {})
    await db.commit()

    entry_completed = await (await db.execute(
        "SELECT jurisdiction, kennzahl FROM vat_entry WHERE belegtransaktion_id = ?", (beleg['id'],),
    )).fetchone()
    assert entry_completed is not None
    assert entry_completed['jurisdiction'] == 'AT'
    assert entry_completed['kennzahl'] == '022'

    await db.close()


@pytest.mark.asyncio
async def test_sync_woocommerce_customers_converges_at_ledger_without_manual_rebuild(
    monkeypatch: pytest.MonkeyPatch,
):
    # Konvergenz-Invariante: nach sync_woocommerce_customers muss der AT-Ledger-Eintrag
    # (Kz.022) existieren, OHNE dass ein separater rebuild_vat_entries-Aufruf nötig ist -
    # der Sync ruft rebuild_vat_entries jetzt selbst auf (sonst blieben neue AT-Belege im
    # Steuerpaket unsichtbar, obwohl shipment_origin bereits gesetzt war).
    db = await _setup_sync_db()

    async def fake_fetch_orders(creds, year=None):
        return [_at_order(9101, 'AT')]

    monkeypatch.setattr(woocommerce_customer_sync, '_fetch_orders', fake_fetch_orders)
    monkeypatch.setattr(woocommerce_customer_sync, '_fetch_produktregeln', _fake_fetch_produktregeln)

    await sync_woocommerce_customers(db, {})
    await db.commit()

    beleg = await (await db.execute(
        "SELECT id, shipment_origin FROM belegtransaktion WHERE external_id = '9101'"
    )).fetchone()
    assert beleg['shipment_origin'] == 'AT'

    entry = await (await db.execute(
        "SELECT jurisdiction, kennzahl, bemessung, steuer FROM vat_entry WHERE belegtransaktion_id = ?",
        (beleg['id'],),
    )).fetchone()
    assert entry is not None
    assert entry['jurisdiction'] == 'AT'
    assert entry['kennzahl'] == '022'
    assert entry['bemessung'] == 120.00
    assert entry['steuer'] == 24.00

    await db.close()


# ---------------------------------------------------------------------------
# Slice 3: die Versandherkunft neuer Belege kommt aus `pa_versand-ab` plus
# Lieferland, nicht mehr aus dem Kundenland (billing.country).
# ---------------------------------------------------------------------------


def _order_mit_positionen(order_id: int, ziel: str, positionen: list[dict]) -> dict:
    """Bestellung mit frei gewählten Positionen; `ziel` ist das Lieferland."""
    brutto = sum(float(p['total']) + float(p.get('total_tax', 0)) for p in positionen)
    return {
        'id': order_id,
        'number': str(order_id),
        'status': 'completed',
        'date_created': '2026-05-04T09:00:00',
        'total': f'{brutto:.2f}',
        'total_tax': f"{sum(float(p.get('total_tax', 0)) for p in positionen):.2f}",
        'currency': 'EUR',
        'billing': {'email': f'kunde{order_id}@example.com', 'country': 'DE'},
        'shipping': {'country': ziel},
        'line_items': positionen,
    }


async def _herkunft_nach_insert(order: dict, produktregeln: dict[int, str] | None) -> str | None:
    db = await _setup_db()
    await db.execute("INSERT INTO customer (id, name, land) VALUES ('cust-x', 'Kunde', 'AT')")
    await db.commit()
    await upsert_woocommerce_order_transactions(
        db, [order], {f"kunde{order['id']}@example.com": 'cust-x'}, produktregeln=produktregeln)
    await db.commit()
    row = await (await db.execute(
        'SELECT shipment_origin FROM belegtransaktion WHERE external_id = ?', (str(order['id']),),
    )).fetchone()
    wert = row['shipment_origin'] if row is not None else None
    await db.close()
    return wert


@pytest.mark.asyncio
async def test_insert_ohne_produktzuordnung_laesst_herkunft_null_trotz_at_kunde():
    # ⛔ Der Kern von Slice 3: ohne Zuordnung wird NICHT geraten. Vorher hätte allein die
    # AT-Rechnungsadresse 'AT' erzeugt (Kundenland-Falle) - NULL ist steuerlich neutral,
    # ein falsches 'AT' wäre es nicht (classify_vat_fall reagiert nur auf 'AT').
    assert await _herkunft_nach_insert(_at_order(9401, 'AT'), None) is None
    assert await _herkunft_nach_insert(_at_order(9402, 'AT'), {}) is None


@pytest.mark.asyncio
async def test_insert_at_produkt_mit_de_ziel_wird_de():
    # Regel `at-bei-at-ch`: nur AT- und CH-Ziele werden ab Österreich beliefert, alles
    # andere ab Deutschland. Die Produktregel entscheidet unabhängig vom Kundenland.
    assert await _herkunft_nach_insert(_at_order(9403, 'DE'), TESTREGELN) == 'DE'


@pytest.mark.asyncio
async def test_insert_at_produkt_mit_ch_ziel_wird_at():
    # Die Schweiz ist die Sonderzone der Regel: Ziel CH, aber Warenbewegung ab Österreich.
    order = _at_order(9404, 'DE')
    order['shipping'] = {'country': 'CH'}
    assert await _herkunft_nach_insert(order, TESTREGELN) == 'AT'


@pytest.mark.asyncio
async def test_insert_lieferadresse_schlaegt_rechnungsadresse():
    # Lieferlandbasierte Abrechnung: Rechnungsadresse DE, Lieferung
    # nach AT: die Ware bewegt sich ab Österreich, die Rechnungsadresse ändert daran nichts.
    order = _at_order(9405, 'DE')
    order['shipping'] = {'country': 'AT'}
    assert await _herkunft_nach_insert(order, TESTREGELN) == 'AT'


@pytest.mark.asyncio
async def test_insert_gemischte_bestellung_bleibt_null():
    # Ein Beleg führt genau einen shipment_origin. Trägt die Bestellung eine DE- und eine
    # AT-Position, kann das Feld die Wahrheit nicht abbilden - dann bleibt es leer, statt die
    # grössere Position gewinnen zu lassen.
    order = _order_mit_positionen(9406, 'AT', [
        {'name': 'Beispielprodukt A', 'product_id': 1007, 'quantity': 1, 'total': '120.00', 'total_tax': '24.00'},
        {'name': 'Beispielprodukt D', 'product_id': 40000, 'quantity': 1, 'total': '80.00', 'total_tax': '15.20'},
    ])
    regeln = {**TESTREGELN, 40000: 'de'}
    assert await _herkunft_nach_insert(order, regeln) is None


@pytest.mark.asyncio
async def test_insert_eine_unbekannte_position_macht_den_ganzen_beleg_unaufgeloest():
    # Eine einzige Position ohne Attributwert genügt, unabhängig von ihrem Betrag: sonst
    # ginge eine kleine unbekannte Position neben einer grossen AT-Position unter und der
    # Beleg liefe als sauber 'AT' durch.
    order = _order_mit_positionen(9407, 'AT', [
        {'name': 'Beispielprodukt A', 'product_id': 1007, 'quantity': 1, 'total': '120.00', 'total_tax': '24.00'},
        {'name': 'Unbekannt', 'product_id': 49999, 'quantity': 1, 'total': '5.00', 'total_tax': '0.95'},
    ])
    assert await _herkunft_nach_insert(order, TESTREGELN) is None


@pytest.mark.asyncio
async def test_insert_reine_mitgliedschaft_ohne_warenbewegung_bleibt_null():
    # `keine-warenlieferung` ist keine Warenbewegung und trägt deshalb keine Herkunft.
    order = _order_mit_positionen(9408, 'AT', [
        {'name': 'Fördermitgliedschaft', 'product_id': 41000, 'quantity': 1,
         'total': '10.00', 'total_tax': '0.00'},
    ])
    assert await _herkunft_nach_insert(order, {41000: 'keine-warenlieferung'}) is None
    # ... und sie ist KEINE Datenlücke: eine Mitgliedschaft bewegt keine Ware, das leere
    # Feld ist hier die richtige Antwort. Sie darf den Warnzähler nicht hochtreiben,
    # sonst meldet jeder Lauf Lücken, die keine sind (Codex-Review 21.08.2026, P2).
    _, zustand, grund = woocommerce_customer_sync._shipment_origin_aus_attribut(
        order, {41000: 'keine-warenlieferung'}, 2026)
    assert grund is None
    # ... und der Zustand sagt das jetzt auch ausdrücklich, statt es dem Leser zu
    # überlassen: no_goods ist nicht dasselbe wie unresolved.
    assert zustand == woocommerce_shipment_origin.STATE_NO_GOODS


@pytest.mark.asyncio
async def test_insert_in_fibu_abgestimmtem_jahr_bleibt_null():
    # ⛔ 2023 bis 2025 sind gegen das StB-Konto 240 abgestimmt. Ein Beleg, der dort neu
    # entsteht (nachträglich bezahlte Altbestellung), dürfte die abgestimmte Kz.022-Summe
    # nicht still verschieben - schreibfreigabe() gilt auch im INSERT-Pfad, nicht nur im
    # Korrekturlauf. Solche Fälle gehören in den geprüften Bestandslauf.
    order = _at_order(9409, 'AT')
    order['date_created'] = '2025-05-04T09:00:00'
    assert await _herkunft_nach_insert(order, TESTREGELN) is None


@pytest.mark.asyncio
async def test_insert_de_regel_in_fibu_jahr_bleibt_erlaubt():
    # Gegenprobe zum Test darüber: der FiBu-Schutz greift nur, wo AT im Spiel ist. Eine
    # reine DE-Herkunft berührt Konto 240 nicht und darf auch in 2025 geschrieben werden.
    order = _at_order(9410, 'DE')
    order['date_created'] = '2025-05-04T09:00:00'
    assert await _herkunft_nach_insert(order, TESTREGELN) == 'DE'


@pytest.mark.asyncio
async def test_sync_bricht_ab_wenn_die_produktzuordnung_nicht_geholt_werden_kann(
    monkeypatch: pytest.MonkeyPatch,
):
    # ⛔ Invariante: lieber kein Lauf als ein Lauf ohne Herkunft. Ein Weiterlaufen mit leerer
    # Zuordnung legte jeden neuen Beleg mit NULL an, und weil der Resync bestehende Werte
    # nicht mehr überschreibt, bliebe dieser Zustand dauerhaft stehen.
    db = await _setup_sync_db()

    async def fake_fetch_orders(creds, year=None):
        return [_at_order(9411, 'AT')]

    async def kaputter_abruf(creds):
        raise ValueError('Shop nicht erreichbar.')

    monkeypatch.setattr(woocommerce_customer_sync, '_fetch_orders', fake_fetch_orders)
    monkeypatch.setattr(woocommerce_customer_sync, '_fetch_produktregeln', kaputter_abruf)

    with pytest.raises(ValueError):
        await sync_woocommerce_customers(db, {})

    beleg = await (await db.execute(
        "SELECT id FROM belegtransaktion WHERE external_id = '9411'"
    )).fetchone()
    assert beleg is None, 'Ein abgebrochener Abruf darf keinen Beleg ohne Herkunft hinterlassen.'

    await db.close()


@pytest.mark.asyncio
async def test_sync_holt_die_produktzuordnung_genau_einmal(monkeypatch: pytest.MonkeyPatch):
    # Die Zuordnung ist für alle Bestellungen dieselbe. Ein Abruf je Bestellung
    # würde die Shop-Last ohne zusätzlichen Erkenntnisgewinn erhöhen.
    db = await _setup_sync_db()
    aufrufe = []

    async def fake_fetch_orders(creds, year=None):
        return [_at_order(9412, 'AT'), _at_order(9413, 'AT')]

    async def zaehlender_abruf(creds):
        aufrufe.append(creds)
        return dict(TESTREGELN)

    monkeypatch.setattr(woocommerce_customer_sync, '_fetch_orders', fake_fetch_orders)
    monkeypatch.setattr(woocommerce_customer_sync, '_fetch_produktregeln', zaehlender_abruf)

    await sync_woocommerce_customers(db, {})
    await db.commit()

    assert len(aufrufe) == 1
    zeilen = await (await db.execute(
        "SELECT shipment_origin FROM belegtransaktion WHERE external_id IN ('9412', '9413')"
    )).fetchall()
    assert [z['shipment_origin'] for z in zeilen] == ['AT', 'AT']

    await db.close()


# ---------------------------------------------------------------------------
# Der Abruf der Produktzuordnung selbst: ein leeres Ergebnis ist ein Fehler,
# kein Ergebnis. Sonst legte der Lauf jeden neuen Beleg mit NULL an - leise und
# dauerhaft, weil der Resync bestehende Werte nicht mehr überschreibt.
# ---------------------------------------------------------------------------


def _shop_mock(monkeypatch: pytest.MonkeyPatch, antworten: dict) -> list[httpx.Request]:
    """Setzt einen HTTP-Mock für _fetch_produktregeln und protokolliert die Anfragen.

    `antworten` bildet den Pfad-Suffix ('terms' oder 'products') auf ein Tupel
    (zeilen, gesamt, seiten) ab; None statt der Zahl lässt den Header weg.
    """
    gesehen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        gesehen.append(request)
        schlüssel = 'terms' if request.url.path.endswith('/terms') else 'products'
        zeilen, gesamt, seiten = antworten[schlüssel]
        header = {}
        if gesamt is not None:
            header['X-WP-Total'] = str(gesamt)
        if seiten is not None:
            header['X-WP-TotalPages'] = str(seiten)
        return httpx.Response(200, json=zeilen, headers=header)

    transport = httpx.MockTransport(handler)
    echt = httpx.AsyncClient

    class _Client(echt):
        def __init__(self, *args, **kwargs):
            kwargs['transport'] = transport
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(woocommerce_customer_sync.httpx, 'AsyncClient', _Client)
    return gesehen


_CREDS = {'base_url': 'https://shop.example', 'consumer_key': 'ck', 'consumer_secret': 'cs'}
_TERMS = [{'name': 'Österreich bei AT und CH', 'slug': 'at-bei-at-ch'}, {'name': 'Deutschland', 'slug': 'de'}]
_PRODUKTE = [{'id': 1007, 'attributes': [{'id': 13, 'options': ['Österreich bei AT und CH']}]}]


@pytest.mark.asyncio
async def test_fetch_produktregeln_liefert_die_zuordnung(monkeypatch: pytest.MonkeyPatch):
    gesehen = _shop_mock(monkeypatch, {
        'terms': (_TERMS, 2, 1),
        'products': (_PRODUKTE, 1, 1),
    })
    regeln = await woocommerce_customer_sync._fetch_produktregeln(_CREDS)
    assert regeln == {1007: 'at-bei-at-ch'}
    # Die Produktabfrage muss sortiert sein: die Vorgabe sortiert nach Datum, dann könnte
    # ein während des Blätterns geändertes Produkt über eine gelesene Seitengrenze
    # rutschen und unbemerkt fehlen.
    produktanfrage = [r for r in gesehen if not r.url.path.endswith('/terms')][0]
    assert produktanfrage.url.params['orderby'] == 'id'
    assert produktanfrage.url.params['status'] == 'any'


@pytest.mark.asyncio
async def test_fetch_produktregeln_bricht_ohne_terms_ab(monkeypatch: pytest.MonkeyPatch):
    # ⛔ Attribut umbenannt oder gelöscht: der Abruf gelingt, liefert aber nichts.
    # Ohne diese Prüfung liefe der Sync durch und friere überall NULL ein.
    _shop_mock(monkeypatch, {'terms': ([], 0, 0), 'products': (_PRODUKTE, 1, 1)})
    with pytest.raises(ValueError, match='keine Terms'):
        await woocommerce_customer_sync._fetch_produktregeln(_CREDS)


@pytest.mark.asyncio
async def test_fetch_produktregeln_bricht_ab_wenn_kein_produkt_eine_regel_traegt(
    monkeypatch: pytest.MonkeyPatch,
):
    _shop_mock(monkeypatch, {
        'terms': (_TERMS, 2, 1),
        'products': ([{'id': 1007, 'attributes': []}], 1, 1),
    })
    with pytest.raises(ValueError, match='keine[sn]? trägt eine gültige'):
        await woocommerce_customer_sync._fetch_produktregeln(_CREDS)


@pytest.mark.asyncio
async def test_fetch_produktregeln_bricht_ohne_paginierungs_header_ab(
    monkeypatch: pytest.MonkeyPatch,
):
    # Ohne die Header lässt sich Vollständigkeit nicht beweisen - und ein stiller
    # Teilabzug nimmt einzelnen Produkten die Regel, ohne dass es auffällt.
    _shop_mock(monkeypatch, {'terms': (_TERMS, None, None), 'products': (_PRODUKTE, 1, 1)})
    with pytest.raises(ValueError, match='Paginierungs-Header'):
        await woocommerce_customer_sync._fetch_produktregeln(_CREDS)


@pytest.mark.asyncio
async def test_fetch_produktregeln_bricht_bei_teilabzug_ab(monkeypatch: pytest.MonkeyPatch):
    # Der Shop meldet 400 Produkte, liefert aber nur eines. Ein Teilabzug ist hier
    # teurer als ein Abbruch: fehlt ein Produkt, fällt der ganze Beleg auf NULL.
    _shop_mock(monkeypatch, {'terms': (_TERMS, 2, 1), 'products': (_PRODUKTE, 400, 1)})
    with pytest.raises(ValueError, match='unvollständig'):
        await woocommerce_customer_sync._fetch_produktregeln(_CREDS)


@pytest.mark.asyncio
async def test_fetch_produktregeln_verlangt_vollstaendige_credentials():
    with pytest.raises(ValueError, match='Shop-URL'):
        await woocommerce_customer_sync._fetch_produktregeln({})
    with pytest.raises(ValueError, match='Credentials'):
        await woocommerce_customer_sync._fetch_produktregeln({'base_url': 'https://shop.example'})


@pytest.mark.asyncio
async def test_sync_meldet_wie_viele_belege_ohne_versandherkunft_entstanden_sind(
    monkeypatch: pytest.MonkeyPatch,
):
    # ⛔ Der einzige Kanal, über den ein Lauf diesen Zustand überhaupt meldet: der Resync
    # setzt eine fehlende Herkunft nicht nach, ein leer angelegter Beleg bleibt also leer.
    # Ohne diese Zahl liest sich "3 Umsatzbelege neu" wie ein sauberer Lauf, obwohl zwei
    # davon steuerlich unzugeordnet sind.
    db = await _setup_sync_db()

    async def fake_fetch_orders(creds, year=None):
        mit_regel = _at_order(9501, 'AT')
        ohne_regel = _at_order(9502, 'AT')
        ohne_regel['line_items'] = [
            {'name': 'Unbekannt', 'product_id': 49998, 'quantity': 1,
             'total': '120.00', 'total_tax': '24.00'},
        ]
        gemischt = _order_mit_positionen(9503, 'AT', [
            {'name': 'Beispielprodukt A', 'product_id': 1007, 'quantity': 1,
             'total': '120.00', 'total_tax': '24.00'},
            {'name': 'Beispielprodukt D', 'product_id': 40000, 'quantity': 1,
             'total': '80.00', 'total_tax': '15.20'},
        ])
        return [mit_regel, ohne_regel, gemischt]

    async def regeln(creds):
        return {**TESTREGELN, 40000: 'de'}

    monkeypatch.setattr(woocommerce_customer_sync, '_fetch_orders', fake_fetch_orders)
    monkeypatch.setattr(woocommerce_customer_sync, '_fetch_produktregeln', regeln)

    ergebnis = await sync_woocommerce_customers(db, {})
    await db.commit()

    assert ergebnis.revenue_inserted == 3
    assert ergebnis.revenue_ohne_herkunft == 2, (
        'Der unbekannte Artikel und die gemischte Bestellung bleiben ohne Herkunft, '
        'die Beispielprodukt A nach Österreich nicht.')

    zeilen = await (await db.execute(
        "SELECT external_id, shipment_origin FROM belegtransaktion"
        " WHERE external_id IN ('9501', '9502', '9503') ORDER BY external_id"
    )).fetchall()
    assert [(z['external_id'], z['shipment_origin']) for z in zeilen] == [
        ('9501', 'AT'), ('9502', None), ('9503', None)]

    await db.close()


@pytest.mark.asyncio
async def test_produktregeln_nur_als_keyword_argument():
    # ⛔ Ein positional eingeschobenes Argument landete an der Stelle von `orders` und
    # brächte den Lauf still durcheinander, statt sofort zu scheitern.
    db = await _setup_db()
    with pytest.raises(TypeError):
        await upsert_woocommerce_order_transactions(db, [], {}, TESTREGELN)  # type: ignore[misc]
    await db.close()


@pytest.mark.asyncio
async def test_herkunft_und_zielland_stammen_aus_derselben_lieferung():
    # ⛔ Rechnung in Deutschland, Lieferung nach Österreich, Produkt `at-bei-at-ch`: die Ware
    # bewegt sich innerhalb Österreichs. Käme das Zielland weiter aus der Rechnungsadresse,
    # beschriebe der Beleg eine Lieferung AT nach DE - Fall 3 mit Kz.81 statt Fall 2 mit
    # Kz.022. Zwei Länder für eine Lieferung, und die falsche Jurisdiktion.
    db = await _setup_db()
    await db.execute("INSERT INTO customer (id, name, land) VALUES ('cust-ziel', 'Kunde', 'DE')")
    await db.commit()

    order = _at_order(9415, 'DE')
    order['shipping'] = {'country': 'AT'}
    await upsert_woocommerce_order_transactions(
        db, [order], {'kunde9415@example.com': 'cust-ziel'}, produktregeln=TESTREGELN)
    await db.commit()
    await rebuild_vat_entries(db)

    beleg = await (await db.execute(
        "SELECT id, shipment_origin, billing_land FROM belegtransaktion WHERE external_id = '9415'"
    )).fetchone()
    assert beleg['shipment_origin'] == 'AT'
    assert beleg['billing_land'] == 'AT', (
        'Das Zielland muss aus derselben Lieferung stammen wie die Herkunft.')

    entry = await (await db.execute(
        "SELECT jurisdiction, kennzahl FROM vat_entry WHERE belegtransaktion_id = ?",
        (beleg['id'],),
    )).fetchone()
    assert entry is not None
    assert (entry['jurisdiction'], entry['kennzahl']) == ('AT', '022'), (
        'Lieferung innerhalb Österreichs gehört in die österreichische UVA, nicht in Kz.81.')

    await db.close()


@pytest.mark.asyncio
async def test_ohne_lieferadresse_bleibt_die_rechnungsadresse_das_zielland():
    # Ohne Lieferadresse bleibt die Rechnungsadresse maßgeblich.
    db = await _setup_db()
    await db.execute("INSERT INTO customer (id, name, land) VALUES ('cust-ohne', 'Kunde', 'DE')")
    await db.commit()

    order = _at_order(9416, 'AT')
    order.pop('shipping', None)
    await upsert_woocommerce_order_transactions(
        db, [order], {'kunde9416@example.com': 'cust-ohne'}, produktregeln=TESTREGELN)
    await db.commit()

    beleg = await (await db.execute(
        "SELECT shipment_origin, billing_land FROM belegtransaktion WHERE external_id = '9416'"
    )).fetchone()
    assert beleg['billing_land'] == 'AT'
    assert beleg['shipment_origin'] == 'AT'

    await db.close()


@pytest.mark.asyncio
async def test_resync_haelt_zielland_und_herkunft_zusammen():
    # ⛔ Herkunft und Zielland beschreiben dieselbe Lieferung. Konvergierte nur das Ziel,
    # während die daraus abgeleitete Herkunft eingefroren bleibt, beschriebe der Beleg zwei
    # verschiedene Lieferungen - und rebuild_vat_entries baute das Ledger aus der Mischung.
    db = await _setup_db()
    await db.execute("INSERT INTO customer (id, name, land) VALUES ('cust-um', 'Kunde', 'DE')")
    await db.commit()

    order = _at_order(9417, 'DE')
    order['shipping'] = {'country': 'AT'}
    await upsert_woocommerce_order_transactions(
        db, [order], {'kunde9417@example.com': 'cust-um'}, produktregeln=TESTREGELN)
    await db.commit()

    vorher = await (await db.execute(
        "SELECT shipment_origin, billing_land FROM belegtransaktion WHERE external_id = '9417'"
    )).fetchone()
    assert (vorher['shipment_origin'], vorher['billing_land']) == ('AT', 'AT')

    # Die Lieferadresse wird im Shop nachträglich korrigiert. Beide Felder bleiben stehen:
    # ⛔ der Resync revalidiert eine bereits aufgelöste Herkunft NICHT. Täte er es, liefe die
    # Änderung an `schreibfreigabe()` vorbei - die Funktion sieht nur den Kandidaten, nicht
    # den bestehenden Wert, und liesse einen 2023-2025-Beleg von AT auf DE wandern, obwohl
    # diese Jahre gegen das StB-Konto 240 abgestimmt sind (Codex-Review 25.08.2026, Runde 4,
    # P1-1). Eine Korrektur läuft deshalb über den geprüften Korrekturlauf, nicht über den
    # automatischen Sync.
    korrigiert = dict(order, shipping={'country': 'DE'})
    await upsert_woocommerce_order_transactions(
        db, [korrigiert], {'kunde9417@example.com': 'cust-um'}, produktregeln=TESTREGELN)
    await db.commit()

    nachher = await (await db.execute(
        "SELECT shipment_origin, billing_land FROM belegtransaktion WHERE external_id = '9417'"
    )).fetchone()
    assert (nachher['shipment_origin'], nachher['billing_land']) == ('AT', 'AT'), (
        'Beide Felder bleiben stehen; eine Korrektur läuft über den geprüften Korrekturlauf.')

    await db.close()


@pytest.mark.asyncio
async def test_resync_laesst_geprueftes_zielland_und_herkunft_unangetastet():
    # ⛔ Die Gegenprobe zur Revalidierung: bei einem geprüften Beleg ändert sich nichts,
    # auch wenn sich die Bestellung ändert. Das ist der Unterschied zwischen einem
    # Regelergebnis und einer fachlichen Entscheidung - die DATEV-Gegenprobe zu Beleg
    # 90041 darf kein Sync überschreiben.
    db = await _setup_db()
    await db.execute("INSERT INTO customer (id, name, land) VALUES ('cust-gep', 'Kunde', 'DE')")
    await db.commit()

    order = _at_order(9418, 'DE')
    order['shipping'] = {'country': 'AT'}
    await upsert_woocommerce_order_transactions(
        db, [order], {'kunde9418@example.com': 'cust-gep'}, produktregeln=TESTREGELN)
    await db.commit()
    await db.execute(
        "UPDATE belegtransaktion SET shipment_origin_state = 'verified'"
        " WHERE external_id = '9418'")
    await db.commit()

    korrigiert = dict(order, shipping={'country': 'DE'})
    _, _, _, _, _, geheilt, _ = await upsert_woocommerce_order_transactions(
        db, [korrigiert], {'kunde9418@example.com': 'cust-gep'}, produktregeln=TESTREGELN)
    await db.commit()

    assert geheilt == 0
    nachher = await (await db.execute(
        "SELECT shipment_origin, billing_land, shipment_origin_state FROM belegtransaktion"
        " WHERE external_id = '9418'")).fetchone()
    assert (nachher['shipment_origin'], nachher['billing_land'],
            nachher['shipment_origin_state']) == ('AT', 'AT', 'verified')

    await db.close()


@pytest.mark.asyncio
async def test_sync_schluesselt_die_gruende_der_fehlenden_herkunft_auf(
    monkeypatch: pytest.MonkeyPatch,
):
    # Eine aufgezählte Ursachenliste in der Meldung wäre unvollständig und damit
    # irreführend: Drittanbieter und Betragsgleichstand kämen darin nicht vor. Gemeldet
    # werden deshalb die tatsächlich aufgetretenen Gründe.
    db = await _setup_sync_db()

    async def fake_fetch_orders(creds, year=None):
        gemischt = _order_mit_positionen(9601, 'AT', [
            {'name': 'Beispielprodukt A', 'product_id': 1007, 'quantity': 1,
             'total': '120.00', 'total_tax': '24.00'},
            {'name': 'Beispielprodukt D', 'product_id': 40000, 'quantity': 1,
             'total': '80.00', 'total_tax': '15.20'},
        ])
        drittanbieter = _order_mit_positionen(9602, 'AT', [
            {'name': 'Beispielprodukt G', 'product_id': 1010, 'quantity': 1,
             'total': '500.00', 'total_tax': '100.00'},
        ])
        gleichstand = _order_mit_positionen(9603, 'AT', [
            {'name': 'Beispielprodukt A', 'product_id': 1007, 'quantity': 1,
             'total': '100.00', 'total_tax': '20.00'},
            {'name': 'Beispielprodukt D', 'product_id': 40000, 'quantity': 1,
             'total': '100.00', 'total_tax': '19.00'},
        ])
        return [gemischt, drittanbieter, gleichstand]

    async def regeln(creds):
        return {**TESTREGELN, 40000: 'de', 1010: 'drittanbieter'}

    monkeypatch.setattr(woocommerce_customer_sync, '_fetch_orders', fake_fetch_orders)
    monkeypatch.setattr(woocommerce_customer_sync, '_fetch_produktregeln', regeln)

    ergebnis = await sync_woocommerce_customers(db, {})
    await db.commit()

    assert ergebnis.revenue_ohne_herkunft == 3
    assert ergebnis.herkunft_gruende == {
        'gemischte Bestellung': 1,
        'Position ohne Attributwert oder Drittanbieter': 1,
        'Betragsgleichstand zwischen DE und AT': 1,
    }
    assert ergebnis.revenue_ohne_herkunft == sum(ergebnis.herkunft_gruende.values())

    await db.close()


@pytest.mark.asyncio
async def test_resync_meldet_wenn_ein_eingeordneter_beleg_neue_betraege_bekommt():
    # ⛔ Der Resync zieht Beträge nach, lässt die steuerliche Einordnung aber stehen - sie
    # kann geprüft sein (DATEV-Gegenprobe, FiBu-Abstimmung). Ändert sich dabei der Betrag,
    # galt die Prüfung für eine andere Zahl als die, die danach im Ledger steht. Das ist
    # kein Grund, die Einordnung zu überschreiben, aber einer, es zu melden.
    db = await _setup_db()
    await db.execute("INSERT INTO customer (id, name, land) VALUES ('cust-drift', 'Kunde', 'AT')")
    await db.commit()

    order = _at_order(9418, 'AT')
    _, _, _, _, drift_beim_insert, _, _ = await upsert_woocommerce_order_transactions(
        db, [order], {'kunde9418@example.com': 'cust-drift'}, produktregeln=TESTREGELN)
    await db.commit()
    assert drift_beim_insert == 0, 'Ein neuer Beleg kann nicht driften.'

    teurer = dict(order, total='200.00', total_tax='33.33')
    teurer['line_items'] = [dict(order['line_items'][0], total='166.67', total_tax='33.33')]
    _, _, _, _, drift, _, _ = await upsert_woocommerce_order_transactions(
        db, [teurer], {'kunde9418@example.com': 'cust-drift'}, produktregeln=TESTREGELN)
    await db.commit()

    assert drift == 1
    zeile = await (await db.execute(
        "SELECT netto, shipment_origin FROM belegtransaktion WHERE external_id = '9418'"
    )).fetchone()
    assert zeile['netto'] == 166.67, 'Der Betrag wird nachgezogen.'
    assert zeile['shipment_origin'] == 'AT', 'Die Einordnung bleibt stehen.'

    await db.close()


@pytest.mark.asyncio
async def test_resync_meldet_keine_drift_bei_unveraendertem_betrag():
    # Gegenprobe: ein Resync ohne Betragsänderung ist kein Klärungsfall, sonst meldete
    # jeder Routinelauf jeden Beleg.
    db = await _setup_db()
    await db.execute("INSERT INTO customer (id, name, land) VALUES ('cust-ruhig', 'Kunde', 'AT')")
    await db.commit()

    order = _at_order(9419, 'AT')
    await upsert_woocommerce_order_transactions(
        db, [order], {'kunde9419@example.com': 'cust-ruhig'}, produktregeln=TESTREGELN)
    await db.commit()
    _, _, _, _, drift, _, _ = await upsert_woocommerce_order_transactions(
        db, [order], {'kunde9419@example.com': 'cust-ruhig'}, produktregeln=TESTREGELN)
    await db.commit()

    assert drift == 0

    await db.close()


@pytest.mark.asyncio
async def test_resync_meldet_keine_drift_bei_noch_nicht_eingeordnetem_beleg():
    # Ein Beleg ohne Herkunft und ohne tax_rate_id ist steuerlich noch gar nicht
    # eingeordnet - bei ihm gibt es keine Prüfung, die veralten könnte.
    db = await _setup_db()
    await db.execute("INSERT INTO customer (id, name, land) VALUES ('cust-offen', 'Kunde', 'DE')")
    await db.commit()

    order = _at_order(9420, 'AT')
    await upsert_woocommerce_order_transactions(
        db, [order], {'kunde9420@example.com': 'cust-offen'})
    await db.commit()
    teurer = dict(order, total='200.00', total_tax='33.33')
    teurer['line_items'] = [dict(order['line_items'][0], total='166.67', total_tax='33.33')]
    _, _, _, _, drift, _, _ = await upsert_woocommerce_order_transactions(
        db, [teurer], {'kunde9420@example.com': 'cust-offen'})
    await db.commit()

    assert drift == 0

    await db.close()


# ---------------------------------------------------------------------------
# Heilung: eine als `unresolved` markierte Lücke trägt ein späterer Lauf nach,
# sobald das Shop-Attribut gepflegt ist. Eine geprüfte Zuordnung niemals.
# ---------------------------------------------------------------------------


async def _stand(db, external_id: str) -> tuple:
    zeile = await (await db.execute(
        'SELECT shipment_origin, shipment_origin_state FROM belegtransaktion'
        ' WHERE external_id = ?', (external_id,))).fetchone()
    return zeile['shipment_origin'], zeile['shipment_origin_state']


@pytest.mark.asyncio
async def test_resync_heilt_eine_unaufgeloeste_herkunft():
    # ⛔ Der Zweck des Provenienz-Feldes. Beim ersten Lauf fehlt die Produktregel, der
    # Beleg entsteht ohne Herkunft und wird als `unresolved` markiert. Wird das Attribut
    # danach im Shop gepflegt, trägt der nächste Lauf die Herkunft nach. Ohne den Zustand
    # blieb die Lücke für immer stehen, weil der Resync grundsätzlich nichts überschrieb.
    db = await _setup_db()
    await db.execute("INSERT INTO customer (id, name, land) VALUES ('cust-heil', 'Kunde', 'AT')")
    await db.commit()

    order = _at_order(9701, 'AT')
    await upsert_woocommerce_order_transactions(
        db, [order], {'kunde9701@example.com': 'cust-heil'}, produktregeln={})
    await db.commit()
    assert await _stand(db, '9701') == (None, 'unresolved')

    # Das Attribut ist jetzt gepflegt.
    _, _, _, _, _, geheilt, _ = await upsert_woocommerce_order_transactions(
        db, [order], {'kunde9701@example.com': 'cust-heil'}, produktregeln=TESTREGELN)
    await db.commit()

    assert geheilt == 1
    assert await _stand(db, '9701') == ('AT', 'resolved')

    await db.close()


@pytest.mark.asyncio
async def test_resync_heilt_eine_geprueft_geleerte_herkunft_nicht():
    # ⛔ Die Gegenprobe, und der Grund für das ganze Feld: Beleg 90041 steht auf NULL,
    # weil die DATEV-Gegenprobe die Produktregel für ihn widerlegt hat (Konto 4120,
    # deutsche Ausfuhr statt österreichisch). Ein Lauf, der jedes leere Feld nachträgt,
    # hätte diese Prüfung aufgehoben. `verified_none` verhindert das.
    db = await _setup_db()
    await db.execute("INSERT INTO customer (id, name, land) VALUES ('cust-datev', 'Kunde', 'AT')")
    await db.commit()

    order = _at_order(9702, 'AT')
    await upsert_woocommerce_order_transactions(
        db, [order], {'kunde9702@example.com': 'cust-datev'}, produktregeln={})
    await db.commit()
    await db.execute(
        "UPDATE belegtransaktion SET shipment_origin_state = 'verified_none'"
        " WHERE external_id = '9702'")
    await db.commit()

    _, _, _, _, _, geheilt, _ = await upsert_woocommerce_order_transactions(
        db, [order], {'kunde9702@example.com': 'cust-datev'}, produktregeln=TESTREGELN)
    await db.commit()

    assert geheilt == 0
    assert await _stand(db, '9702') == (None, 'verified_none'), (
        'Eine geprüfte Leerung darf kein automatischer Lauf nachtragen.')

    await db.close()


@pytest.mark.asyncio
async def test_resync_heilt_belege_ohne_warenbewegung_nicht():
    # `no_goods` ist keine Lücke: eine Fördermitgliedschaft bewegt keine Ware, das leere
    # Feld ist die richtige Antwort. Solange die Bestellung dieselbe bleibt, bleibt auch
    # der Zustand - revalidiert wird er trotzdem, s. die beiden Tests darunter.
    db = await _setup_db()
    await db.execute("INSERT INTO customer (id, name, land) VALUES ('cust-mitgl', 'Kunde', 'AT')")
    await db.commit()

    order = _order_mit_positionen(9703, 'AT', [
        {'name': 'Fördermitgliedschaft', 'product_id': 41000, 'quantity': 1,
         'total': '10.00', 'total_tax': '0.00'},
    ])
    regeln = {41000: 'keine-warenlieferung'}
    await upsert_woocommerce_order_transactions(
        db, [order], {'kunde9703@example.com': 'cust-mitgl'}, produktregeln=regeln)
    await db.commit()
    assert await _stand(db, '9703') == (None, 'no_goods')

    _, _, _, _, _, geheilt, _ = await upsert_woocommerce_order_transactions(
        db, [order], {'kunde9703@example.com': 'cust-mitgl'}, produktregeln=regeln)
    await db.commit()

    assert geheilt == 0
    assert await _stand(db, '9703') == (None, 'no_goods')

    await db.close()


@pytest.mark.asyncio
async def test_resync_fasst_altbestand_ohne_zustand_vor_2026_nicht_an():
    # Kein Rückschluss aus einem fehlenden Zustand: aus "kein Zustand" lässt sich vor 2026
    # nicht ableiten, dass niemand geprüft hat. Altbestand vor dem Backfill bleibt unberührt.
    db = await _setup_db()
    await db.execute("INSERT INTO customer (id, name, land) VALUES ('cust-alt', 'Kunde', 'AT')")
    await db.commit()

    order = dict(_at_order(9704, 'AT'), date_created='2025-05-04T09:00:00')
    await upsert_woocommerce_order_transactions(
        db, [order], {'kunde9704@example.com': 'cust-alt'}, produktregeln={})
    await db.commit()
    await db.execute(
        "UPDATE belegtransaktion SET shipment_origin_state = NULL WHERE external_id = '9704'")
    await db.commit()

    _, _, _, _, _, geheilt, _ = await upsert_woocommerce_order_transactions(
        db, [order], {'kunde9704@example.com': 'cust-alt'}, produktregeln=TESTREGELN)
    await db.commit()

    assert geheilt == 0
    assert await _stand(db, '9704') == (None, None)

    await db.close()


async def _zustandsloser_beleg(db, order: dict, kunde: str, **felder) -> None:
    """Legt den Beleg ohne Produktregeln an und nimmt ihm den Zustand, wie bei den Belegen,
    die vor dem Resolver im Einfügepfad entstanden (Lücke 2, Plan Versandherkunft)."""
    await db.execute("INSERT INTO customer (id, name, land) VALUES (?, 'Kunde', 'DE')", (kunde,))
    await db.commit()
    await upsert_woocommerce_order_transactions(
        db, [order], {f"kunde{order['id']}@example.com": kunde}, produktregeln={})
    await db.commit()
    zuweisung = ', '.join(['shipment_origin_state = NULL'] + [f'{k} = ?' for k in felder])
    await db.execute(f'UPDATE belegtransaktion SET {zuweisung} WHERE external_id = ?',
                     (*felder.values(), str(order['id'])))
    await db.commit()


@pytest.mark.asyncio
async def test_resync_revalidiert_belege_2026_ohne_zustand_wie_unaufgeloest():
    # P2-3: 2026 hat keine FiBu-Gegenprobe, ein fehlender Zustand stammt dort aus der Zeit
    # vor dem Resolver im Einfügepfad. Der Resync behandelt ihn wie `unresolved`.
    db = await _setup_db()
    order = dict(_at_order(9708, 'DE'), shipping={'country': 'DE'})
    await _zustandsloser_beleg(db, order, 'cust-2026')

    _, _, _, _, _, geheilt, _ = await upsert_woocommerce_order_transactions(
        db, [order], {'kunde9708@example.com': 'cust-2026'}, produktregeln=TESTREGELN)
    await db.commit()

    assert geheilt == 1
    assert await _stand(db, '9708') == ('DE', 'resolved')

    await db.close()


@pytest.mark.asyncio
async def test_zustandsloser_beleg_2026_bekommt_nie_automatisch_at():
    # Ohne Zustand ist der alte Wert unbekannt: das leere Feld kann eine gezielt
    # zurückgesetzte AT-Herkunft sein (Korrekturskript plus Verfallstrigger aus Migration 099).
    # AT daraus neu zu setzen verschöbe Kz 022 - der Beleg bleibt unberührt.
    db = await _setup_db()
    order = _at_order(9712, 'AT')
    await _zustandsloser_beleg(db, order, 'cust-at-2026')

    _, _, _, _, _, geheilt, konflikte = await upsert_woocommerce_order_transactions(
        db, [order], {'kunde9712@example.com': 'cust-at-2026'}, produktregeln=TESTREGELN)
    await db.commit()

    assert (geheilt, konflikte) == (0, 0)
    assert await _stand(db, '9712') == (None, None)

    await db.close()


@pytest.mark.asyncio
async def test_zustandsloser_beleg_2026_wird_auch_über_zwei_läufe_nicht_at():
    # Der Weg aus dem Codex-Kettenreview: eine gezielt geleerte AT-Herkunft (Zustand per
    # Trigger 099 verfallen). Erster Lauf ohne Attributwert, zweiter mit. Früher setzte der
    # erste `unresolved` und der zweite heilte daraus AT.
    db = await _setup_db()
    order = _at_order(9713, 'AT')
    await _zustandsloser_beleg(db, order, 'cust-at-zwei')
    zuordnung = {'kunde9713@example.com': 'cust-at-zwei'}

    await upsert_woocommerce_order_transactions(db, [order], zuordnung, produktregeln={})
    await db.commit()
    assert await _stand(db, '9713') == (None, None)

    await upsert_woocommerce_order_transactions(db, [order], zuordnung, produktregeln=TESTREGELN)
    await db.commit()
    assert await _stand(db, '9713') == (None, None)

    await db.close()


@pytest.mark.asyncio
async def test_zustandsloser_gemischter_beleg_bleibt_unberührt_und_zeigt_seine_aufteilung():
    # Ohne Zustand schreibt der Lauf nichts und teilt nicht auf; die Aufteilung aus den Sendungen
    # gehört trotzdem in die Meldung, sonst sähe niemand, worauf der Beleg wartet.
    db = await _setup_db()
    order = _palettenbestellung(9714, mit_produkt_d=True)
    await _zustandsloser_beleg(db, order, 'cust-gemischt-ohne')
    prueffaelle: list = []
    await upsert_woocommerce_order_transactions(
        db, [order], {'kunde9714@example.com': 'cust-gemischt-ohne'},
        produktregeln=SENDUNGSREGELN, sendungen={'9714': [_sendung(914, 1, 2), _sendung(912, 3)]},
        prueffaelle=prueffaelle)
    await db.commit()
    assert await _stand(db, '9714') == (None, None)
    assert [(p['bestellung'], p['art'], p.get('teilbelege')) for p in prueffaelle] == [
        ('9714', 'gemischt', None)]
    await db.close()


@pytest.mark.asyncio
@pytest.mark.parametrize('datum, zustandslos, grund', [
    ('2025-05-04T09:00:00', False, 'Jahr gegen die FiBu abgestimmt'),
    ('2026-05-04T09:00:00', True, 'Beleg ohne Herkunftszustand'),
])
async def test_nicht_aufteilbare_gemischte_bestellung_verspricht_keine_teilbelege(
        datum, zustandslos, grund):
    # Der Sync teilt eine gemischte Bestellung in einem FiBu-Jahr und einen Beleg ohne Zustand
    # nie selbst auf; die Meldung nennt den Grund statt "bleibt offen bis zu den Teilbelegen"
    # (Code-Review Teilbelege 11.09.2026).
    order = {**_palettenbestellung(9840 + zustandslos, mit_produkt_d=True), 'date_created': datum}
    oid = str(order['id'])
    prueffaelle: list = []
    if zustandslos:
        db = await _setup_db()
        await _zustandsloser_beleg(db, order, 'cust-ch')
        await upsert_woocommerce_order_transactions(
            db, [order], {f'kunde{oid}@example.com': 'cust-ch'}, produktregeln=SENDUNGSREGELN,
            sendungen=_versendet(oid), prueffaelle=prueffaelle)
    else:
        db, _ = await _einfügen_mit_sendungen(order, _versendet(oid), prueffaelle)
    [fall] = prueffaelle
    assert (fall['art'], fall.get('teilbelege'), fall['nicht_aufteilbar']) == ('gemischt', None, grund)
    assert woocommerce_customer_sync.prüffall_meldung(fall).endswith(
        f'wird nicht automatisch aufgeteilt ({grund}), erst prüfen.')
    await db.close()


@pytest.mark.asyncio
async def test_zustandsloser_beleg_2026_mit_deutscher_kennzeichnung_heilt_zu_de():
    # Lieferung nach Deutschland, deutsche
    # Kennzeichnung schon gesetzt. Herkunft DE passt dazu, die Kennzeichnung bleibt.
    db = await _setup_db()
    await db.execute("INSERT INTO tax_rate (id, country, rate, treatment)"
                     " VALUES ('tr-de-19', 'DE', 0.19, 'inland_regelsatz')")
    order = dict(_at_order(9709, 'DE'), shipping={'country': 'DE'})
    await _zustandsloser_beleg(db, order, 'cust-de-2026', tax_rate_id='tr-de-19')

    _, _, _, _, _, geheilt, konflikte = await upsert_woocommerce_order_transactions(
        db, [order], {'kunde9709@example.com': 'cust-de-2026'}, produktregeln=TESTREGELN)
    await db.commit()

    zeile = await (await db.execute(
        "SELECT tax_rate_id FROM belegtransaktion WHERE external_id = '9709'")).fetchone()
    assert (geheilt, konflikte) == (1, 0)
    assert await _stand(db, '9709') == ('DE', 'resolved')
    assert zeile['tax_rate_id'] == 'tr-de-19'

    await db.close()


@pytest.mark.asyncio
async def test_zustandsloser_beleg_2026_mit_kennzeichnung_und_anderem_zielland_wird_gemeldet():
    # Der Januar-Fall: gespeichert Zielland CH und Ausfuhr, im Shop Lieferung nach
    # Deutschland. Welche Kennzeichnung zum neuen Ziel passt, entscheidet kein Resync - er
    # meldet den Widerspruch, lässt Zielland und Kennzeichnung stehen und setzt den Vorbehalt.
    db = await _setup_db()
    await db.execute("INSERT INTO tax_rate (id, country, rate, treatment)"
                     " VALUES ('tr-de-ausfuhr', 'DE', 0.0, 'steuerfrei_ausfuhr')")
    order = dict(_at_order(9710, 'CH'), shipping={'country': 'DE'})
    await _zustandsloser_beleg(db, order, 'cust-januar', billing_land='CH',
                               tax_rate_id='tr-de-ausfuhr')

    _, _, _, _, _, geheilt, konflikte = await upsert_woocommerce_order_transactions(
        db, [order], {'kunde9710@example.com': 'cust-januar'}, produktregeln=TESTREGELN)
    await db.commit()

    zeile = await (await db.execute(
        "SELECT billing_land, tax_rate_id, needs_review FROM belegtransaktion"
        " WHERE external_id = '9710'")).fetchone()
    assert (geheilt, konflikte) == (0, 1)
    assert await _stand(db, '9710') == (None, None)
    assert (zeile['billing_land'], zeile['tax_rate_id'], zeile['needs_review']) == (
        'CH', 'tr-de-ausfuhr', 1)

    await db.close()


@pytest.mark.asyncio
async def test_zustandsloser_gemischter_beleg_2026_bleibt_ohne_zustand():
    # Synthetische gemischte Bestellung: eine Position ab AT, eine ab DE. Ohne Zustand schreibt der
    # Lauf kein `unresolved`: aus ihm dürfte ein späterer Lauf AT heilen (Codex-Kettenreview
    # 11.09.2026, P1). Der leere Zustand sperrt die Klassifikation ebenso.
    db = await _setup_db()
    order = _order_mit_positionen(9711, 'CH', [
        {'name': 'Beispielprodukt A', 'product_id': 1007, 'quantity': 1, 'total': '6000.00', 'total_tax': '0'},
        {'name': 'Beispielprodukt D', 'product_id': 1008, 'quantity': 1, 'total': '120.00', 'total_tax': '0'},
    ])
    await _zustandsloser_beleg(db, order, 'cust-gemischt')

    _, _, _, _, _, geheilt, konflikte = await upsert_woocommerce_order_transactions(
        db, [order], {'kunde9711@example.com': 'cust-gemischt'},
        produktregeln={1007: 'at-bei-at-ch', 1008: 'de'})
    await db.commit()

    assert (geheilt, konflikte) == (0, 0)
    assert await _stand(db, '9711') == (None, None)

    await db.close()


@pytest.mark.asyncio
async def test_resync_heilt_nicht_zu_einer_weiterhin_unaufgeloesten_herkunft():
    # Bleibt die Bestellung auch mit gepflegtem Attribut unaufgelöst (hier: gemischt),
    # ändert sich nichts - geheilt wird nur zu einem eindeutigen Ergebnis.
    db = await _setup_db()
    await db.execute("INSERT INTO customer (id, name, land) VALUES ('cust-gem', 'Kunde', 'AT')")
    await db.commit()

    order = _order_mit_positionen(9705, 'AT', [
        {'name': 'Beispielprodukt A', 'product_id': 1007, 'quantity': 1,
         'total': '120.00', 'total_tax': '24.00'},
        {'name': 'Beispielprodukt D', 'product_id': 40000, 'quantity': 1,
         'total': '80.00', 'total_tax': '15.20'},
    ])
    await upsert_woocommerce_order_transactions(
        db, [order], {'kunde9705@example.com': 'cust-gem'}, produktregeln={})
    await db.commit()
    assert await _stand(db, '9705') == (None, 'unresolved')

    _, _, _, _, _, geheilt, _ = await upsert_woocommerce_order_transactions(
        db, [order], {'kunde9705@example.com': 'cust-gem'},
        produktregeln={**TESTREGELN, 40000: 'de'})
    await db.commit()

    assert geheilt == 0
    assert await _stand(db, '9705') == (None, 'unresolved')

    await db.close()


@pytest.mark.asyncio
async def test_resync_loest_no_goods_auf_wenn_die_bestellung_ware_bekommt():
    # ⛔ Ein Zustand ist eine Aussage über die Datenlage, und die ändert sich. Wird aus
    # einer Fördermitgliedschaft eine Warenposition, bliebe ein eingefrorenes `no_goods`
    # stehen - der Klassifikations-Guard lässt `no_goods` ausdrücklich durch, der Beleg
    # bekäme also eine deutsche tax_rate_id, obwohl jetzt Ware bewegt wird
    # (Codex-Review 25.08.2026, Runde 5, P1).
    db = await _setup_db()
    await db.execute("INSERT INTO customer (id, name, land) VALUES ('cust-wandel', 'Kunde', 'AT')")
    await db.commit()

    mitgliedschaft = _order_mit_positionen(9801, 'AT', [
        {'name': 'Fördermitgliedschaft', 'product_id': 41000, 'quantity': 1,
         'total': '10.00', 'total_tax': '0.00'},
    ])
    regeln = {41000: 'keine-warenlieferung', 1007: 'at-bei-at-ch'}
    await upsert_woocommerce_order_transactions(
        db, [mitgliedschaft], {'kunde9801@example.com': 'cust-wandel'}, produktregeln=regeln)
    await db.commit()
    assert await _stand(db, '9801') == (None, 'no_goods')

    # Dieselbe Bestellung trägt jetzt ein Produkt mit Attributregel.
    mit_ware = _order_mit_positionen(9801, 'AT', [
        {'name': 'AT Produkt', 'product_id': 1007, 'quantity': 1,
         'total': '120.00', 'total_tax': '24.00'},
    ])
    _, _, _, _, _, geheilt, _ = await upsert_woocommerce_order_transactions(
        db, [mit_ware], {'kunde9801@example.com': 'cust-wandel'}, produktregeln=regeln)
    await db.commit()

    assert await _stand(db, '9801') == ('AT', 'resolved'), (
        'Die neue Warenposition löst den Zustand auf, statt ihn einzufrieren.')
    assert geheilt == 1

    await db.close()


@pytest.mark.asyncio
async def test_resync_oeffnet_no_goods_wieder_wenn_die_neue_ware_ungeklaert_ist():
    # Die Gegenrichtung, und die sicherheitsrelevante: die neue Position ist gemischt, die
    # Herkunft also offen. `no_goods` darf hier NICHT stehen bleiben - sonst liesse der
    # Guard den Beleg passieren, obwohl seine Jurisdiktion ungeklärt ist. Der Zustand fällt
    # auf `unresolved` zurück, der Beleg landet wieder in der Lückenliste.
    db = await _setup_db()
    await db.execute("INSERT INTO customer (id, name, land) VALUES ('cust-offen', 'Kunde', 'AT')")
    await db.commit()

    regeln = {41000: 'keine-warenlieferung', 1007: 'at-bei-at-ch', 40000: 'de'}
    mitgliedschaft = _order_mit_positionen(9802, 'AT', [
        {'name': 'Fördermitgliedschaft', 'product_id': 41000, 'quantity': 1,
         'total': '10.00', 'total_tax': '0.00'},
    ])
    await upsert_woocommerce_order_transactions(
        db, [mitgliedschaft], {'kunde9802@example.com': 'cust-offen'}, produktregeln=regeln)
    await db.commit()
    assert await _stand(db, '9802') == (None, 'no_goods')

    gemischt = _order_mit_positionen(9802, 'AT', [
        {'name': 'AT Produkt', 'product_id': 1007, 'quantity': 1,
         'total': '120.00', 'total_tax': '24.00'},
        {'name': 'DE Produkt', 'product_id': 40000, 'quantity': 1,
         'total': '80.00', 'total_tax': '15.20'},
    ])
    _, _, _, _, _, geheilt, _ = await upsert_woocommerce_order_transactions(
        db, [gemischt], {'kunde9802@example.com': 'cust-offen'}, produktregeln=regeln)
    await db.commit()

    assert await _stand(db, '9802') == (None, 'unresolved'), (
        'Ungeklärte Ware öffnet den Zustand wieder, statt hinter `no_goods` zu verschwinden.')
    assert geheilt == 0, 'Ein Rückfall auf `unresolved` ist keine Heilung.'
    zeile = await (await db.execute(
        "SELECT needs_review FROM belegtransaktion WHERE external_id = '9802'")).fetchone()
    assert zeile['needs_review'] == 0, (
        'Ohne Konflikt bleibt das Review-Flag unangetastet - der Guard genügt hier.')

    await db.close()


@pytest.mark.asyncio
async def test_revalidierung_zieht_das_zielland_auch_ohne_herkunft_mit():
    # ⛔ `no_goods` gibt die automatische Klassifikation frei - sie muss dann das AKTUELLE
    # Zielland verwenden. Zog das Zielland nur mit, wenn auch eine Herkunft herauskam,
    # klassifizierte der Klassifikator eine Fördermitgliedschaft nach dem Lieferland des
    # ersten Syncs (Codex-Review 25.08.2026, Runde 7, P1).
    db = await _setup_db()
    await db.execute("INSERT INTO customer (id, name, land) VALUES ('cust-zielng', 'Kunde', 'AT')")
    await db.commit()

    regeln = {41000: 'keine-warenlieferung'}
    positionen = [{'name': 'Fördermitgliedschaft', 'product_id': 41000, 'quantity': 1,
                   'total': '10.00', 'total_tax': '0.00'}]
    await upsert_woocommerce_order_transactions(
        db, [_order_mit_positionen(9805, 'DE', positionen)],
        {'kunde9805@example.com': 'cust-zielng'}, produktregeln=regeln)
    await db.commit()
    assert await _stand(db, '9805') == (None, 'no_goods')

    # Die Lieferadresse wird korrigiert; eine Herkunft entsteht dabei weiterhin nicht.
    await upsert_woocommerce_order_transactions(
        db, [_order_mit_positionen(9805, 'AT', positionen)],
        {'kunde9805@example.com': 'cust-zielng'}, produktregeln=regeln)
    await db.commit()

    zeile = await (await db.execute(
        "SELECT shipment_origin, shipment_origin_state, billing_land FROM belegtransaktion"
        " WHERE external_id = '9805'")).fetchone()
    assert (zeile['shipment_origin'], zeile['shipment_origin_state']) == (None, 'no_goods')
    assert zeile['billing_land'] == 'AT', (
        'Das Zielland folgt der aktuellen Bestellung, auch wenn keine Herkunft entsteht.')

    await db.close()


def test_herkunft_gruende_aufteilen_trennt_den_geschuetzten_grund():
    from app.services.woocommerce_customer_sync import (
        GRUND_FIBU_GESCHUETZT, herkunft_gruende_aufteilen)

    uebrige, fibu, rest = herkunft_gruende_aufteilen(
        5, {'gemischte Bestellung': 3, GRUND_FIBU_GESCHUETZT: 2})
    assert (uebrige, fibu) == (3, 2)
    assert rest == {'gemischte Bestellung': 3}


def test_herkunft_gruende_aufteilen_zaehlt_ohne_gruende_alles_als_uebrig():
    # ⛔ Der Grenzfall, der beim ersten Anlauf den Bestandstest rot gemacht hat: ohne
    # Aufschlüsselung hängte die Meldung gar keinen Befund mehr an. Ohne Gründe ist
    # unbekannt, welcher Anteil geschützt ist - die Zahl steht dann ohne Grundangabe da,
    # und die Meldung ordnet sie NICHT ein (Codex-Review 26.08.2026, Runde 3).
    from app.services.woocommerce_customer_sync import herkunft_gruende_aufteilen

    assert herkunft_gruende_aufteilen(2, {}) == (2, 0, {})


def test_herkunft_gruende_aufteilen_meldet_reine_fibu_faelle_nicht_als_uebrig():
    from app.services.woocommerce_customer_sync import (
        GRUND_FIBU_GESCHUETZT, herkunft_gruende_aufteilen)

    assert herkunft_gruende_aufteilen(4, {GRUND_FIBU_GESCHUETZT: 4}) == (0, 4, {})


def test_grund_fibu_geschuetzt_ist_woertlich_stabil():
    # ⛔ Kopplungsschutz über die Sprachgrenze: routes/customers.py, routes/documents.py
    # UND das Frontend (customerReviewQueue.ts, GRUND_FIBU_GESCHUETZT) matchen auf genau
    # diesen Wortlaut, um den einzigen Grund zu trennen, zu dem sich eine konkrete
    # Aussage belegen lässt: nur beim FiBu-Jahr steht fest, dass ausschliesslich der
    # geprüfte Korrekturlauf hilft. Ändert er sich unbemerkt, fällt ein geschützter Beleg
    # still unter den allgemeinen Text (Codex-Review 26.08.2026, Runden 2 und 3).
    from app.services.woocommerce_customer_sync import GRUND_FIBU_GESCHUETZT
    assert GRUND_FIBU_GESCHUETZT == 'Jahr gegen die FiBu abgestimmt'


@pytest.mark.asyncio
async def test_neuer_beleg_im_fibu_jahr_meldet_den_geschuetzten_grund():
    # Die Gegenprobe am echten Pfad: ein neuer AT-Beleg in einem abgestimmten Jahr bekommt
    # keine Herkunft, und der Grund ist genau der Wert, auf den die Meldungen matchen.
    from app.services.woocommerce_customer_sync import GRUND_FIBU_GESCHUETZT
    db = await _setup_db()
    await db.execute("INSERT INTO customer (id, name, land) VALUES ('cust-fibu', 'Kunde', 'AT')")
    await db.commit()

    order = _at_order(9808, 'AT')
    order['date_created'] = '2024-05-04T09:00:00'
    _, _, _, gruende, _, _, _ = await upsert_woocommerce_order_transactions(
        db, [order], {'kunde9808@example.com': 'cust-fibu'}, produktregeln=TESTREGELN)
    await db.commit()

    assert gruende.get(GRUND_FIBU_GESCHUETZT) == 1
    assert await _stand(db, '9808') == (None, 'fibu_protected')

    await db.close()


@pytest.mark.asyncio
async def test_revalidierung_raeumt_ein_entferntes_zielland_ab():
    # ⛔ Raeumt der Shop Liefer- UND Rechnungsland ab, liefert `lieferland()` None. Ein
    # COALESCE liesse dann das ALTE Zielland stehen, und weil `no_goods` die automatische
    # Klassifikation freigibt, klassifizierte der Klassifikator danach nach einer
    # Jurisdiktion, die die Bestellung nicht mehr hat (Codex-Review 25.08.2026, Runde 9).
    db = await _setup_db()
    await db.execute("INSERT INTO customer (id, name, land) VALUES ('cust-leer', 'Kunde', 'AT')")
    await db.commit()

    regeln = {41000: 'keine-warenlieferung'}
    positionen = [{'name': 'Fördermitgliedschaft', 'product_id': 41000, 'quantity': 1,
                   'total': '10.00', 'total_tax': '0.00'}]
    await upsert_woocommerce_order_transactions(
        db, [_order_mit_positionen(9807, 'DE', positionen)],
        {'kunde9807@example.com': 'cust-leer'}, produktregeln=regeln)
    await db.commit()
    zeile = await (await db.execute(
        "SELECT billing_land FROM belegtransaktion WHERE external_id = '9807'")).fetchone()
    assert zeile['billing_land'] == 'DE'

    ohne_land = _order_mit_positionen(9807, 'DE', positionen)
    ohne_land['shipping'] = {'country': ''}
    ohne_land['billing'] = dict(ohne_land['billing'], country='')
    await upsert_woocommerce_order_transactions(
        db, [ohne_land], {'kunde9807@example.com': 'cust-leer'}, produktregeln=regeln)
    await db.commit()

    zeile = await (await db.execute(
        "SELECT billing_land, shipment_origin_state FROM belegtransaktion"
        " WHERE external_id = '9807'")).fetchone()
    assert zeile['shipment_origin_state'] == 'no_goods'
    assert zeile['billing_land'] is None, (
        'Ein abgeraeumtes Zielland kommt als NULL an, nicht als alter Wert.')

    await db.close()


@pytest.mark.asyncio
async def test_ziellandwechsel_mit_steuerkennzeichnung_wird_gemeldet():
    # Die Gegenprobe: derselbe Ziellandwechsel, aber der Beleg ist bereits klassifiziert.
    # Die vorhandene Rate galt für das alte Ziel; welche zum neuen passt, weiss der
    # Klassifikator, nicht der Sync. Also bleibt beides stehen und der Fall wird gemeldet -
    # sonst stünde das neue Zielland neben der alten Rate (Runde 7, P1).
    db = await _setup_db()
    await db.execute("INSERT INTO customer (id, name, land) VALUES ('cust-zielk', 'Kunde', 'AT')")
    await db.execute(
        "INSERT INTO tax_rate (id, country, rate, treatment)"
        " VALUES ('tr-de-19', 'DE', 0.19, 'inland_regelsatz')")
    await db.commit()

    regeln = {41000: 'keine-warenlieferung'}
    positionen = [{'name': 'Fördermitgliedschaft', 'product_id': 41000, 'quantity': 1,
                   'total': '10.00', 'total_tax': '0.00'}]
    await upsert_woocommerce_order_transactions(
        db, [_order_mit_positionen(9806, 'DE', positionen)],
        {'kunde9806@example.com': 'cust-zielk'}, produktregeln=regeln)
    await db.commit()
    await db.execute(
        "UPDATE belegtransaktion SET tax_rate_id = 'tr-de-19' WHERE external_id = '9806'")
    await db.commit()

    _, _, _, _, _, _, konflikte = await upsert_woocommerce_order_transactions(
        db, [_order_mit_positionen(9806, 'AT', positionen)],
        {'kunde9806@example.com': 'cust-zielk'}, produktregeln=regeln)
    await db.commit()

    assert konflikte == 1, 'Der Ziellandwechsel stellt die vorhandene Rate in Frage.'
    zeile = await (await db.execute(
        "SELECT billing_land, tax_rate_id FROM belegtransaktion WHERE external_id = '9806'"
    )).fetchone()
    assert (zeile['billing_land'], zeile['tax_rate_id']) == ('DE', 'tr-de-19'), (
        'Das neue Ziel darf nicht neben der alten Rate stehen - beides bleibt, bis geklärt.')

    await db.close()


@pytest.mark.asyncio
async def test_rueckfall_mit_steuerkennzeichnung_wird_gemeldet_statt_vollzogen():
    # ⛔ Die Gegenprobe zum Test darüber: derselbe Rückfall, aber der Beleg trägt bereits
    # eine tax_rate_id. Sie stehen zu lassen UND den Zustand auf `unresolved` zu setzen
    # trüge zwei Wahrheiten - der Beleg bliebe in den Steuerberichten und fehlte zugleich
    # in `fetch_ausgang_luecke`, die `tax_rate_id IS NULL` verlangt. Sie zu löschen wäre
    # eine fachliche Entscheidung, die ein Sync nicht trifft. Also: beides bleibt stehen,
    # der Widerspruch wird gemeldet (Codex-Review 25.08.2026, Runde 6, P1).
    db = await _setup_db()
    await db.execute("INSERT INTO customer (id, name, land) VALUES ('cust-kennz', 'Kunde', 'AT')")
    await db.execute(
        "INSERT INTO tax_rate (id, country, rate, treatment)"
        " VALUES ('tr-de-19', 'DE', 0.19, 'inland_regelsatz')")
    await db.commit()

    regeln = {41000: 'keine-warenlieferung', 1007: 'at-bei-at-ch', 40000: 'de'}
    mitgliedschaft = _order_mit_positionen(9804, 'AT', [
        {'name': 'Fördermitgliedschaft', 'product_id': 41000, 'quantity': 1,
         'total': '10.00', 'total_tax': '0.00'},
    ])
    await upsert_woocommerce_order_transactions(
        db, [mitgliedschaft], {'kunde9804@example.com': 'cust-kennz'}, produktregeln=regeln)
    await db.commit()
    assert await _stand(db, '9804') == (None, 'no_goods')

    # Der Guard lässt `no_goods` durch, der Beleg hat also eine Klassifikation bekommen.
    await db.execute(
        "UPDATE belegtransaktion SET tax_rate_id = 'tr-de-19' WHERE external_id = '9804'")
    await db.commit()

    gemischt = _order_mit_positionen(9804, 'AT', [
        {'name': 'AT Produkt', 'product_id': 1007, 'quantity': 1,
         'total': '120.00', 'total_tax': '24.00'},
        {'name': 'DE Produkt', 'product_id': 40000, 'quantity': 1,
         'total': '80.00', 'total_tax': '15.20'},
    ])
    _, _, _, gruende, _, geheilt, konflikte = await upsert_woocommerce_order_transactions(
        db, [gemischt], {'kunde9804@example.com': 'cust-kennz'}, produktregeln=regeln)
    await db.commit()

    assert konflikte == 1, 'Der Widerspruch gehört gemeldet.'
    assert gruende == {}, 'Ein bestehender Konflikt ist kein neu angelegter Beleg.'
    assert geheilt == 0
    assert await _stand(db, '9804') == (None, 'no_goods'), (
        'Der Zustand bleibt stehen, solange die Kennzeichnung stehen bleibt.')
    zeile = await (await db.execute(
        "SELECT tax_rate_id, needs_review FROM belegtransaktion WHERE external_id = '9804'"
    )).fetchone()
    assert zeile['tax_rate_id'] == 'tr-de-19', (
        'Eine vorhandene Steuerkennzeichnung löscht der Sync nicht automatisch.')
    # ⛔ Der Zähler allein macht den Beleg nicht auffindbar - er braucht einen Marker am
    # Beleg selbst, sonst weiss der Nutzer nur, DASS etwas zu klären ist (Runde 8, P2).
    assert zeile['needs_review'] == 1, 'Der Konflikt ist am Beleg markiert und auffindbar.'

    await db.close()


@pytest.mark.asyncio
async def test_heilung_zieht_das_zielland_mit():
    # ⛔ Herkunft und Zielland beschreiben dieselbe Lieferung. Die Herkunft wird beim Heilen
    # aus der AKTUELLEN Bestellung abgeleitet; bliebe das Zielland auf dem Stand des ersten
    # Syncs, beschriebe der Beleg zwei verschiedene Lieferungen und rebuild_vat_entries
    # baute Fall 3 mit Kz.81 statt Fall 2 mit Kz.022 (Codex-Review 25.08.2026, Runde 5, P1).
    db = await _setup_db()
    await db.execute("INSERT INTO customer (id, name, land) VALUES ('cust-ziel', 'Kunde', 'AT')")
    await db.commit()

    # Erster Lauf ohne Attributzuordnung: die Herkunft bleibt unaufgelöst, das Zielland DE.
    order = _order_mit_positionen(9803, 'DE', [
        {'name': 'AT Produkt', 'product_id': 1007, 'quantity': 1,
         'total': '120.00', 'total_tax': '24.00'},
    ])
    await upsert_woocommerce_order_transactions(
        db, [order], {'kunde9803@example.com': 'cust-ziel'}, produktregeln={})
    await db.commit()
    assert await _stand(db, '9803') == (None, 'unresolved')

    # Die Lieferadresse wird korrigiert UND die Zuordnung ist inzwischen gepflegt.
    korrigiert = _order_mit_positionen(9803, 'AT', [
        {'name': 'AT Produkt', 'product_id': 1007, 'quantity': 1,
         'total': '120.00', 'total_tax': '24.00'},
    ])
    await upsert_woocommerce_order_transactions(
        db, [korrigiert], {'kunde9803@example.com': 'cust-ziel'}, produktregeln=TESTREGELN)
    await db.commit()

    zeile = await (await db.execute(
        "SELECT shipment_origin, billing_land FROM belegtransaktion WHERE external_id = '9803'"
    )).fetchone()
    assert (zeile['shipment_origin'], zeile['billing_land']) == ('AT', 'AT'), (
        'Beide Felder folgen derselben Lieferung.')

    await db.close()


@pytest.mark.asyncio
async def test_heilung_bricht_nicht_an_der_doppelten_steuerwahrheit_ab():
    # ⛔ Ein Beleg trägt bereits eine deutsche Steuerkennzeichnung, und die Attributregel
    # sagt österreichische Herkunft. Beides zusammen verbietet Migration 098 - eine
    # Heilung liesse den ganzen Sync mit einem IntegrityError abbrechen, nicht nur diesen
    # einen Beleg. Die bestehende Steuerkennzeichnung muss geschützt bleiben.
    db = await _setup_db()
    await db.execute("INSERT INTO customer (id, name, land) VALUES ('cust-koll', 'Kunde', 'AT')")
    await db.execute(
        "INSERT INTO tax_rate (id, country, rate, treatment)"
        " VALUES ('tr-de-ausfuhr', 'DE', 0.0, 'ausfuhr')")
    await db.commit()

    order = _at_order(9706, 'AT')
    await upsert_woocommerce_order_transactions(
        db, [order], {'kunde9706@example.com': 'cust-koll'}, produktregeln={})
    await db.commit()
    await db.execute(
        "UPDATE belegtransaktion SET tax_rate_id = 'tr-de-ausfuhr' WHERE external_id = '9706'")
    await db.commit()
    assert await _stand(db, '9706') == (None, 'unresolved')

    _, _, _, gruende, _, geheilt, konflikte = await upsert_woocommerce_order_transactions(
        db, [order], {'kunde9706@example.com': 'cust-koll'}, produktregeln=TESTREGELN)
    await db.commit()

    assert geheilt == 0, 'Der Widerspruch wird nicht durch eine Heilung aufgelöst.'
    assert await _stand(db, '9706') == (None, 'unresolved')
    assert konflikte == 1, (
        'Der Fall gehört gemeldet - er ist eine fachliche Frage, keine, die ein Sync '
        'entscheidet.')
    # ⛔ Aber NICHT in `gruende`: deren Summe meldet die API als "neue Belege ohne
    # Versandherkunft angelegt". Hier geht es um einen bestehenden Beleg, und der
    # Konflikt taucht bei jedem Resync erneut auf - die Meldung behauptete sonst jedes
    # Mal einen neu angelegten Beleg (Codex-Review 25.08.2026, Runde 5, P2).
    assert gruende == {}, 'Ein bestehender Konflikt ist kein neu angelegter Beleg.'

    await db.close()


@pytest.mark.asyncio
async def test_heilung_auf_de_bleibt_trotz_vorhandener_steuerkennzeichnung_erlaubt():
    # Die Gegenprobe: nur AT kollidiert mit einer gesetzten tax_rate_id. Eine deutsche
    # Herkunft neben einer deutschen Steuerkennzeichnung ist widerspruchsfrei, und diese
    # Kombination darf nicht blockiert werden.
    db = await _setup_db()
    await db.execute("INSERT INTO customer (id, name, land) VALUES ('cust-de-ok', 'Kunde', 'DE')")
    await db.execute(
        "INSERT INTO tax_rate (id, country, rate, treatment)"
        " VALUES ('tr-de-19', 'DE', 0.19, 'inland_regelsatz')")
    await db.commit()

    order = _at_order(9707, 'DE')  # Lieferland DE -> Regel at-bei-at-ch ergibt DE
    await upsert_woocommerce_order_transactions(
        db, [order], {'kunde9707@example.com': 'cust-de-ok'}, produktregeln={})
    await db.commit()
    await db.execute(
        "UPDATE belegtransaktion SET tax_rate_id = 'tr-de-19' WHERE external_id = '9707'")
    await db.commit()

    _, _, _, _, _, geheilt, _ = await upsert_woocommerce_order_transactions(
        db, [order], {'kunde9707@example.com': 'cust-de-ok'}, produktregeln=TESTREGELN)
    await db.commit()

    assert geheilt == 1
    assert await _stand(db, '9707') == ('DE', 'resolved')

    await db.close()


@pytest.mark.asyncio
async def test_heilung_korrigiert_unresolved_zu_no_goods():
    # ⛔ Eine Fördermitgliedschaft, deren Attribut beim ersten Lauf noch fehlte, ist
    # `unresolved` - und der Klassifikations-Guard blockiert sie. Wird `keine-warenlieferung`
    # danach gepflegt, muss der Zustand nachziehen, sonst bleibt sie dauerhaft blockiert
    # und fehlt in der UStVA, obwohl es an ihr nichts zu klären gibt.
    db = await _setup_db()
    await db.execute("INSERT INTO customer (id, name, land) VALUES ('cust-mg', 'Kunde', 'DE')")
    await db.commit()

    order = _order_mit_positionen(9708, 'DE', [
        {'name': 'Fördermitgliedschaft', 'product_id': 41000, 'quantity': 1,
         'total': '100.00', 'total_tax': '19.00'},
    ])
    await upsert_woocommerce_order_transactions(
        db, [order], {'kunde9708@example.com': 'cust-mg'}, produktregeln={})
    await db.commit()
    assert await _stand(db, '9708') == (None, 'unresolved')

    _, _, _, _, _, geheilt, _ = await upsert_woocommerce_order_transactions(
        db, [order], {'kunde9708@example.com': 'cust-mg'},
        produktregeln={41000: 'keine-warenlieferung'})
    await db.commit()

    assert geheilt == 1
    assert await _stand(db, '9708') == (None, 'no_goods'), (
        'Ohne Warenbewegung gibt es nichts zu klären - der Zustand muss das festhalten.')

    await db.close()


def _de_order_mit_betrag(order_id: int, netto: str, ust: str, brutto: str) -> dict:
    order = _at_order(order_id, 'DE')
    order['total'] = brutto
    order['total_tax'] = ust
    order['line_items'][0]['total'] = netto
    order['line_items'][0]['total_tax'] = ust
    return order


@pytest.mark.asyncio
async def test_der_bestand_zaehlt_den_driftfall_weiter_wenn_der_ereigniszaehler_schon_null_meldet():
    """⛔ Der ganze Grund für den Klärungsbestand.

    Die Zähler der Sync-Antwort sind Ereigniszähler EINES Laufs. Ein zweiter Sync ohne
    Änderung im Shop meldet 0 Steuerdrift, obwohl derselbe Beleg unverändert eine
    Einordnung trägt, die für einen anderen Betrag vergeben wurde. Genau deshalb durfte
    die Revenue-Seite bis 26.08.2026 kein "alles geklärt" zeigen (Codex-Review, Runde 4,
    P1) - und genau das prüft dieser Test: Ereignis geht auf 0, Bestand bleibt.
    """
    db = await _setup_db()
    await db.execute("INSERT INTO customer (id, name, land) VALUES ('cust-de', 'DE Kunde', 'DE')")
    await db.commit()

    await upsert_woocommerce_order_transactions(
        db, [_de_order_mit_betrag(9101, '120.00', '24.00', '144.00')],
        {'kunde9101@example.com': 'cust-de'})
    # Die Einordnung wird vergeben - der Trigger aus Migration 100 hält fest, für welche
    # Beträge das geschah.
    await db.execute(
        "UPDATE belegtransaktion SET tax_rate_id = 'de19' WHERE external_id = '9101'")
    await db.commit()
    basis = await (await db.execute(
        "SELECT tax_basis_netto, tax_basis_ust FROM belegtransaktion"
        " WHERE external_id = '9101'")).fetchone()
    assert (basis['tax_basis_netto'], basis['tax_basis_ust']) == (120.00, 24.00)

    # Resync mit geändertem Betrag: der Lauf meldet den Driftfall, der Bestand kennt ihn.
    order_neu = [_de_order_mit_betrag(9101, '200.00', '38.00', '238.00')]
    *_, drift_ereignis, _geheilt, _konflikte = await upsert_woocommerce_order_transactions(
        db, order_neu, {'kunde9101@example.com': 'cust-de'})
    await db.commit()
    assert drift_ereignis == 1
    assert (await fetch_woocommerce_klaerungsbestand(db)).steuerdrift == 1

    # Zweiter Resync, nichts geändert: das Ereignis ist weg, der offene Fall nicht.
    *_, drift_zweiter, _geheilt2, _konflikte2 = await upsert_woocommerce_order_transactions(
        db, order_neu, {'kunde9101@example.com': 'cust-de'})
    await db.commit()
    assert drift_zweiter == 0
    assert (await fetch_woocommerce_klaerungsbestand(db)).steuerdrift == 1

    # Eine neue Einordnung gilt für die heutige Zahl - damit ist der Fall geklärt, ohne
    # dass irgendwer ein Flag zurücksetzen musste.
    await db.execute(
        "UPDATE belegtransaktion SET tax_rate_id = 'de07' WHERE external_id = '9101'")
    await db.commit()
    assert (await fetch_woocommerce_klaerungsbestand(db)).steuerdrift == 0

    await db.close()


@pytest.mark.asyncio
async def test_ein_altbeleg_ohne_bekannte_basis_bleibt_unbestimmt_statt_geraten():
    """⛔ Eine unbekannte Altbasis bleibt unbekannt.

    Ein früherer Anlauf trug beim ersten erkannten Drift den letzten bekannten Betrag als
    Basis nach - aus der Datenbank gelesen, nicht geraten. Er ist trotzdem eine Vermutung
    über die Vergabe: hatte der Beleg vorher einen ungezählten Wechsel, ist es nur der
    letzte Stand davor, und ein Betrag, der später auf den echten Vergabewert zurückwandert,
    liesse den Fall verschwinden oder erzeugte eine erfundene Drift (Codex-Review
    26.08.2026, P1). Der Lauf meldet den Drift als Ereignis, der Bestand führt den Beleg
    weiter als unbestimmt - die ehrliche Antwort auf eine Frage, die die Daten nicht
    beantworten.
    """
    db = await _setup_db()
    await db.execute("INSERT INTO customer (id, name, land) VALUES ('cust-de', 'DE Kunde', 'DE')")
    await db.commit()
    await upsert_woocommerce_order_transactions(
        db, [_de_order_mit_betrag(9102, '120.00', '24.00', '144.00')],
        {'kunde9102@example.com': 'cust-de'})
    # Altbestand nachgestellt: Einordnung vorhanden, Basis fehlt (wie vor Migration 100).
    # ⛔ Zwei getrennte Statements. Stünden beide in einem, zöge der Trigger aus Migration
    # 100 die Basis direkt wieder auf die Beträge - er läuft AFTER dem Statement. Das
    # zweite nennt `tax_rate_id` nicht, also feuert dort kein `UPDATE OF`.
    await db.execute(
        "UPDATE belegtransaktion SET tax_rate_id = 'de19' WHERE external_id = '9102'")
    await db.execute(
        "UPDATE belegtransaktion SET tax_basis_netto = NULL, tax_basis_ust = NULL"
        " WHERE external_id = '9102'")
    await db.commit()
    vorher = await fetch_woocommerce_klaerungsbestand(db)
    assert vorher.steuerdrift == 0
    assert vorher.steuerdrift_unbestimmt == 1

    *_, drift_ereignis, _geheilt, _konflikte = await upsert_woocommerce_order_transactions(
        db, [_de_order_mit_betrag(9102, '200.00', '38.00', '238.00')],
        {'kunde9102@example.com': 'cust-de'})
    await db.commit()
    assert drift_ereignis == 1
    nachher = await fetch_woocommerce_klaerungsbestand(db)
    assert nachher.steuerdrift == 0
    assert nachher.steuerdrift_unbestimmt == 1

    # Erst eine echte Neuvergabe macht die Basis bekannt - danach ist der Beleg geklärt.
    await db.execute(
        "UPDATE belegtransaktion SET tax_rate_id = 'de07' WHERE external_id = '9102'")
    await db.commit()
    danach = await fetch_woocommerce_klaerungsbestand(db)
    assert danach.steuerdrift == 0
    assert danach.steuerdrift_unbestimmt == 0

    await db.close()


@pytest.mark.asyncio
async def test_ein_stornierter_beleg_zaehlt_nicht_in_den_klaerungsbestand():
    """Ein Storno trägt keinen Umsatz und braucht keine steuerliche Klärung.

    Prüfmarker auf stornierten Belegen begründen keine offene Umsatzklärung.
    """
    db = await _setup_db()
    await db.execute("INSERT INTO customer (id, name, land) VALUES ('cust-de', 'DE Kunde', 'DE')")
    await db.commit()
    await upsert_woocommerce_order_transactions(
        db, [_de_order_mit_betrag(9103, '120.00', '24.00', '144.00')],
        {'kunde9103@example.com': 'cust-de'})
    await db.execute(
        "UPDATE belegtransaktion SET needs_review = 1 WHERE external_id = '9103'")
    await db.commit()
    assert (await fetch_woocommerce_klaerungsbestand(db)).zu_pruefen == 1

    await db.execute(
        "UPDATE belegtransaktion SET is_cancelled = 1 WHERE external_id = '9103'")
    await db.commit()
    assert (await fetch_woocommerce_klaerungsbestand(db)).zu_pruefen == 0

    await db.close()


# Notizschutz: der Resync darf eine manuell angehängte Belegbegründung nicht auf den
# Sync-Standardtext zurücksetzen. Die Tests schließen die Verbindung vor den Assertions,
# damit ein Fehlschlag keine offene aiosqlite-Verbindung zurücklässt.
SYNC_NOTIZ = 'Aus WooCommerce synchronisiert.'
STORNO_NOTIZ = 'WooCommerce-Order nicht mehr als bezahlter Umsatz importiert.'
MANUELLE_NOTIZ = 'Versandherkunft DE belegt durch die eingereichte UStVA'


async def _notiz_nach_sync(order_id: int, notiz_vorher: str | None, status: str,
                              laeufe: int = 1) -> tuple[str | None, int, int]:
    """Legt den Beleg per Sync an, setzt die Notiz, synchronisiert `laeufe` Mal mit `status`.

    Gibt (Notiz danach, updated des letzten Laufs, cancelled des letzten Laufs) zurück.
    """
    db = await _setup_db()
    try:
        order = _at_order(order_id, 'DE')
        zuordnung = {f'kunde{order_id}@example.com': 'cust-de'}
        await upsert_woocommerce_order_transactions(db, [order], zuordnung)
        await db.execute('UPDATE belegtransaktion SET notes = ? WHERE external_id = ?',
                         (notiz_vorher, str(order_id)))
        await db.commit()
        for _ in range(laeufe):
            _, updated, cancelled, _, _, _, _ = await upsert_woocommerce_order_transactions(
                db, [dict(order, status=status)], zuordnung)
            await db.commit()
        row = await (await db.execute(
            'SELECT notes FROM belegtransaktion WHERE external_id = ?', (str(order_id),)
        )).fetchone()
        return row['notes'], updated, cancelled
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_resync_behaelt_manuelle_notiz():
    notiz, updated, _ = await _notiz_nach_sync(9201, MANUELLE_NOTIZ, 'completed')

    assert updated == 1
    assert notiz == MANUELLE_NOTIZ


@pytest.mark.asyncio
async def test_resync_setzt_standardnotiz_bei_leerer_notiz():
    # Leer, nur Leerzeichen oder ein reiner Sync-Text dürfen weiter vom Sync gesetzt werden,
    # sonst bliebe ein wieder bezahlter Beleg mit dem Storno-Text stehen.
    for order_id, vorher in ((9211, None), (9212, '  '), (9213, STORNO_NOTIZ)):
        notiz, _, _ = await _notiz_nach_sync(order_id, vorher, 'completed')
        assert notiz == SYNC_NOTIZ, vorher


@pytest.mark.asyncio
async def test_storno_vermerk_wird_angehaengt_nicht_ueberschrieben():
    notiz, _, cancelled = await _notiz_nach_sync(9221, MANUELLE_NOTIZ, 'cancelled')

    assert cancelled == 1
    assert notiz == MANUELLE_NOTIZ + '\n' + STORNO_NOTIZ

    # Eine reine Sync-Notiz wird dagegen wie bisher durch den Storno-Text ersetzt.
    notiz, _, _ = await _notiz_nach_sync(9222, SYNC_NOTIZ, 'cancelled')
    assert notiz == STORNO_NOTIZ


@pytest.mark.asyncio
async def test_wiederholter_sync_haengt_nichts_doppelt_an():
    notiz, _, _ = await _notiz_nach_sync(9231, MANUELLE_NOTIZ, 'cancelled', laeufe=3)
    assert notiz == MANUELLE_NOTIZ + '\n' + STORNO_NOTIZ

    # Der reine Standardtext wird weder an eine manuelle Notiz noch an sich selbst gehängt.
    notiz, _, _ = await _notiz_nach_sync(9232, MANUELLE_NOTIZ, 'completed', laeufe=3)
    assert notiz == MANUELLE_NOTIZ
    notiz, _, _ = await _notiz_nach_sync(9233, SYNC_NOTIZ, 'completed', laeufe=3)
    assert notiz == SYNC_NOTIZ


# Prüfvorbehalt: needs_review=1 ist auch die manuelle Markierung "noch zu prüfen". Der Resync
# darf sie setzen (Konflikt), aber nie von 1 auf 0 senken - dasselbe Muster wie beim
# Notizschutz. Die Tests lesen, schließen die Verbindung und prüfen erst dann (s. oben).
@pytest.mark.asyncio
async def test_resync_behaelt_manuellen_pruefvorbehalt():
    db = await _setup_db()
    try:
        order = _at_order(9241, 'DE')
        zuordnung = {'kunde9241@example.com': 'cust-de'}
        await upsert_woocommerce_order_transactions(db, [order], zuordnung)
        await db.execute(
            "UPDATE belegtransaktion SET needs_review = 1 WHERE external_id = '9241'")
        await db.commit()
        for _ in range(2):
            _, updated, _, _, _, _, konflikte = await upsert_woocommerce_order_transactions(
                db, [order], zuordnung)
            await db.commit()
        row = await (await db.execute(
            "SELECT needs_review FROM belegtransaktion WHERE external_id = '9241'")).fetchone()
        needs_review = row['needs_review']
    finally:
        await db.close()

    assert (updated, konflikte) == (1, 0), 'Ein gewöhnlicher Resync ohne Konflikt.'
    assert needs_review == 1, 'Der manuelle Prüfvorbehalt überlebt den Resync.'


@pytest.mark.asyncio
async def test_konflikt_setzt_pruefvorbehalt_weiter():
    db = await _setup_db()
    try:
        await db.execute(
            "INSERT INTO tax_rate (id, country, rate, treatment)"
            " VALUES ('tr-de-19', 'DE', 0.19, 'inland_regelsatz')")
        regeln = {41000: 'keine-warenlieferung'}
        positionen = [{'name': 'Fördermitgliedschaft', 'product_id': 41000, 'quantity': 1,
                       'total': '10.00', 'total_tax': '0.00'}]
        zuordnung = {'kunde9242@example.com': 'cust-de'}
        await upsert_woocommerce_order_transactions(
            db, [_order_mit_positionen(9242, 'DE', positionen)], zuordnung, produktregeln=regeln)
        await db.execute(
            "UPDATE belegtransaktion SET tax_rate_id = 'tr-de-19' WHERE external_id = '9242'")
        await db.commit()
        vorher = (await (await db.execute(
            "SELECT needs_review FROM belegtransaktion WHERE external_id = '9242'"
        )).fetchone())['needs_review']
        # Der Ziellandwechsel stellt die vorhandene Rate in Frage - ein Konflikt.
        _, _, _, _, _, _, konflikte = await upsert_woocommerce_order_transactions(
            db, [_order_mit_positionen(9242, 'AT', positionen)], zuordnung, produktregeln=regeln)
        await db.commit()
        nachher = (await (await db.execute(
            "SELECT needs_review FROM belegtransaktion WHERE external_id = '9242'"
        )).fetchone())['needs_review']
    finally:
        await db.close()

    assert konflikte == 1
    assert (vorher, nachher) == (0, 1), 'Der Konflikt setzt den Prüfvorbehalt weiterhin.'


# ---------------------------------------------------------------------------
# P2-2: Sendungen je Bestellung (Plan Versandherkunft, Abschnitt 3). Sendung plus Attribut
# entscheiden, ohne Sendung die vorläufige Verbundregel; gemischt und Prüffall bleiben ohne
# Herkunft, bis Teilbelege stehen (P2-5).
# ---------------------------------------------------------------------------

SENDUNGSREGELN = {1007: 'at-bei-at-ch', 1008: 'de', 1009: 'at-bei-at'}


def _sendung(sid: int, *positionen: int, status: str = 'shipped') -> dict:
    """Ein Eintrag der Sendungs-API in der am Shop gelesenen Form (Nutzlast unter `data`)."""
    return {'data': {'id': sid, 'type': 'simple', 'status': status,
                     'items': [{'order_item_id': p, 'quantity': 1} for p in positionen]},
            'headers': [], 'status': 200}


def _palettenbestellung(order_id: int, mit_produkt_d: bool) -> dict:
    positionen = [
        {'id': 1, 'name': 'Beispielprodukt A', 'product_id': 1007, 'quantity': 1,
         'total': '6000.00', 'total_tax': '0.00'},
        {'id': 2, 'name': 'Beispielzubehör', 'product_id': 1009, 'quantity': 1,
         'total': '200.00', 'total_tax': '0.00'},
    ]
    if mit_produkt_d:
        positionen.append({'id': 3, 'name': 'Beispielprodukt D', 'product_id': 1008, 'quantity': 1,
                           'total': '120.00', 'total_tax': '0.00'})
    order = _order_mit_positionen(order_id, 'CH', positionen)
    netto = sum(float(p['total']) for p in positionen) + 100.00   # Versand zur Palette
    order['total'] = f'{netto:.2f}'
    return order


async def _einfügen_mit_sendungen(order: dict, sendungen: dict | None, prueffaelle: list | None):
    db = await _setup_db()
    await db.execute("INSERT INTO customer (id, name, land) VALUES ('cust-ch', 'Kunde', 'CH')")
    await db.commit()
    _, _, _, gruende, _, _, _ = await upsert_woocommerce_order_transactions(
        db, [order], {f"kunde{order['id']}@example.com": 'cust-ch'},
        produktregeln=SENDUNGSREGELN, sendungen=sendungen, prueffaelle=prueffaelle)
    await db.commit()
    return db, gruende


@pytest.mark.asyncio
async def test_palette_mit_zubehör_in_einer_sendung_geht_ganz_ab_österreich():
    # Zubehör reist mit der Palette: Das Beispielzubehör trägt `at-bei-at`,
    # ergibt für die Schweiz allein DE, liegt aber in der Palettensendung.
    order = _palettenbestellung(9801, mit_produkt_d=False)
    prueffaelle: list = []
    db, gruende = await _einfügen_mit_sendungen(
        order, {'9801': [_sendung(914, 1, 2)]}, prueffaelle)
    assert await _stand(db, '9801') == ('AT', 'resolved')
    assert gruende == {}
    assert prueffaelle == []
    await db.close()


@pytest.mark.asyncio
async def test_gemischte_bestellung_zeigt_die_aufteilung_als_prüffall():
    # Testfall: Palette und Beispielzubehör in einer Sendung, Beispielprodukt D getrennt.
    # Mit versendeten Sendungen legt der Lauf Teilbelege an (P2-5) und meldet die Aufteilung.
    order = _palettenbestellung(9802, mit_produkt_d=True)
    prueffaelle: list = []
    db, gruende = await _einfügen_mit_sendungen(
        order, {'9802': [_sendung(914, 1, 2), _sendung(912, 3, status='delivered')]}, prueffaelle)
    assert gruende == {}
    assert len(prueffaelle) == 1
    assert prueffaelle[0]['teilbelege'] is True
    teile = {t['herkunft']: t for t in prueffaelle[0]['teile']}
    assert (teile['DE']['netto'], teile['DE']['sendungen']) == (120.00, [912])
    assert (teile['AT']['netto'], teile['AT']['mit_versand']) == (6300.00, True)
    await db.close()


@pytest.mark.asyncio
async def test_produkt_d_in_der_palettensendung_ist_ein_prüffall():
    order = _palettenbestellung(9803, mit_produkt_d=True)
    prueffaelle: list = []
    db, gruende = await _einfügen_mit_sendungen(
        order, {'9803': [_sendung(914, 1, 2, 3)]}, prueffaelle)
    assert await _stand(db, '9803') == (None, 'unresolved')
    assert gruende == {'Sendungen widersprechen der Versandregel (Prüffall)': 1}
    assert [p['art'] for p in prueffaelle] == ['prüffall']
    await db.close()


@pytest.mark.asyncio
async def test_ohne_sendung_schreibt_die_vorläufige_verbundregel_keine_herkunft():
    # Beispielprodukt A und Beispielzubehör ohne Sendung: vorläufig reist der Beispielzubehör mit, aber
    # eine gesetzte Herkunft prüfte kein späterer Lauf mehr (Review P2-2, P1). Der Beleg bleibt
    # offen, bis die Sendungen entscheiden.
    order = _palettenbestellung(9804, mit_produkt_d=False)
    db, gruende = await _einfügen_mit_sendungen(order, {'9804': []}, None)
    assert await _stand(db, '9804') == (None, 'unresolved')
    assert gruende == {'vorläufig nach Versandverbund, Sendungen offen oder noch nicht versendet': 1}
    await db.close()


@pytest.mark.asyncio
@pytest.mark.parametrize('status', ['draft', 'processing'])
async def test_nicht_versendete_sendung_schreibt_keine_herkunft_und_meldet_keinen_prüffall(status):
    # Beispielprodukt A und Beispielprodukt D in einem Entwurf: meist nur noch nicht aufgeteilt, kein Prüffall.
    order = _palettenbestellung(9813, mit_produkt_d=True)
    prueffaelle: list = []
    db, gruende = await _einfügen_mit_sendungen(
        order, {'9813': [_sendung(914, 1, 2, 3, status=status)]}, prueffaelle)
    assert await _stand(db, '9813') == (None, 'unresolved')
    assert prueffaelle == []
    assert gruende == {'vorläufig nach Versandverbund, Sendungen offen oder noch nicht versendet': 1}
    await db.close()


@pytest.mark.asyncio
async def test_entwurfssendung_schreibt_keine_herkunft():
    # Shiptastic legt Sendungen als Entwurf an; aufgeteilt wird danach.
    order = _palettenbestellung(9809, mit_produkt_d=False)
    db, _ = await _einfügen_mit_sendungen(order, {'9809': [_sendung(914, 1, 2, status='draft')]},
                                          None)
    assert await _stand(db, '9809') == (None, 'unresolved')
    await db.close()


@pytest.mark.asyncio
async def test_spätere_abweichende_sendung_wird_prüffall_statt_still_at():
    # Erster Lauf ohne Sendung, zweiter mit Sendungen, die den Beispielzubehör getrennt zeigen:
    # der Widerspruch zur Verbundregel wird gemeldet, nichts wird still AT.
    order = _palettenbestellung(9810, mit_produkt_d=False)
    db, _ = await _einfügen_mit_sendungen(order, {'9810': []}, None)
    prueffaelle: list = []
    await upsert_woocommerce_order_transactions(
        db, [order], {'kunde9810@example.com': 'cust-ch'}, produktregeln=SENDUNGSREGELN,
        sendungen={'9810': [_sendung(914, 1), _sendung(915, 2)]}, prueffaelle=prueffaelle)
    await db.commit()
    assert await _stand(db, '9810') == (None, 'unresolved')
    assert [p['art'] for p in prueffaelle] == ['prüffall']
    await db.close()


@pytest.mark.asyncio
async def test_geprüfte_leerung_bleibt_auch_mit_sendungen_stehen():
    order = _palettenbestellung(9811, mit_produkt_d=False)
    db, _ = await _einfügen_mit_sendungen(order, {'9811': []}, None)
    await db.execute("UPDATE belegtransaktion SET shipment_origin_state = 'verified_none'"
                     " WHERE external_id = '9811'")
    await db.commit()
    prueffaelle: list = []
    await upsert_woocommerce_order_transactions(
        db, [order], {'kunde9811@example.com': 'cust-ch'}, produktregeln=SENDUNGSREGELN,
        sendungen={'9811': [_sendung(914, 1, 2)]}, prueffaelle=prueffaelle)
    await db.commit()
    assert await _stand(db, '9811') == (None, 'verified_none')
    assert prueffaelle == []
    await db.close()


@pytest.mark.asyncio
async def test_doppelte_bestellung_ergibt_nur_einen_prüffall():
    order = _palettenbestellung(9812, mit_produkt_d=True)
    db = await _setup_db()
    await db.execute("INSERT INTO customer (id, name, land) VALUES ('cust-ch', 'Kunde', 'CH')")
    prueffaelle: list = []
    await upsert_woocommerce_order_transactions(
        db, [order, order], {'kunde9812@example.com': 'cust-ch'}, produktregeln=SENDUNGSREGELN,
        sendungen={'9812': [_sendung(914, 1, 2), _sendung(912, 3)]}, prueffaelle=prueffaelle)
    assert [p['bestellung'] for p in prueffaelle] == ['9812']
    await db.close()


def _shop_mit(antwort):
    """httpx-Client, der jede Anfrage mit `antwort(request)` beantwortet."""
    echter_client = httpx.AsyncClient

    def client(**kwargs):
        return echter_client(transport=httpx.MockTransport(antwort), **kwargs)
    return client


@pytest.mark.asyncio
async def test_sendungsabruf_liest_je_bestellung_mit_filter(monkeypatch: pytest.MonkeyPatch):
    gefragt: list = []

    def antwort(request):
        gefragt.append((request.url.path, request.url.params.get('order_id')))
        return httpx.Response(200, json=[_sendung(914, 1)],
                              headers={'X-WP-Total': '1', 'X-WP-TotalPages': '1'})

    monkeypatch.setattr(woocommerce_customer_sync.httpx, 'AsyncClient', _shop_mit(antwort))
    zugang = {'base_url': 'https://shop.example', 'consumer_key': 'ck', 'consumer_secret': 'cs'}
    ergebnis = await _ECHTER_SENDUNGSABRUF(zugang, ['9801'])
    assert gefragt == [('/wp-json/wc/v3/shipments', '9801')]
    assert ergebnis == {'9801': [_sendung(914, 1)]}


@pytest.mark.asyncio
@pytest.mark.parametrize('status, kopf', [(500, {}), (200, {})])
async def test_sendungsabruf_bricht_bei_fehler_oder_fehlenden_seitenangaben_ab(
        monkeypatch: pytest.MonkeyPatch, status, kopf):
    # Ein gescheiterter oder nicht als vollständig belegbarer Abruf darf nie wie "noch keine
    # Sendung" aussehen: die Verbundregel entschiede sonst, wo der Shop längst aufgeteilt hat.
    def antwort(request):
        return httpx.Response(status, json=[], headers=kopf)

    monkeypatch.setattr(woocommerce_customer_sync.httpx, 'AsyncClient', _shop_mit(antwort))
    zugang = {'base_url': 'https://shop.example', 'consumer_key': 'ck', 'consumer_secret': 'cs'}
    with pytest.raises((httpx.HTTPStatusError, ValueError)):
        await _ECHTER_SENDUNGSABRUF(zugang, ['9801'])


@pytest.mark.asyncio
async def test_ohne_abgefragte_sendungen_bleibt_die_bisherige_regel():
    # Ohne Sendungsantwort entscheidet die Grundregel wie bisher: gemischt, unaufgelöst.
    order = _palettenbestellung(9805, mit_produkt_d=False)
    db, gruende = await _einfügen_mit_sendungen(order, None, None)
    assert await _stand(db, '9805') == (None, 'unresolved')
    assert gruende == {'gemischte Bestellung': 1}
    await db.close()


@pytest.mark.asyncio
async def test_resync_zeigt_die_aufteilung_der_offenen_bestellung_bei_jedem_lauf():
    # Der offene Beleg wird bei jedem Lauf revalidiert; die Aufteilung steht dann wieder in
    # der Meldung, der Zustand bleibt `unresolved`, solange die Palette nicht versendet ist.
    order = _palettenbestellung(9806, mit_produkt_d=True)
    sendungen = {'9806': [_sendung(914, 1, 2, status='processing'), _sendung(912, 3)]}
    db, _ = await _einfügen_mit_sendungen(order, sendungen, None)
    prueffaelle: list = []
    await upsert_woocommerce_order_transactions(
        db, [order], {'kunde9806@example.com': 'cust-ch'}, produktregeln=SENDUNGSREGELN,
        sendungen=sendungen, prueffaelle=prueffaelle)
    await db.commit()
    assert await _stand(db, '9806') == (None, 'unresolved')
    assert [p['bestellung'] for p in prueffaelle] == ['9806']
    await db.close()


@pytest.mark.asyncio
async def test_sync_fragt_sendungen_nur_für_bestellungen_ab_deren_herkunft_sie_ändern(
        monkeypatch: pytest.MonkeyPatch):
    db = await _setup_sync_db()
    gefragt: list = []

    async def fake_fetch_orders(creds, year=None):
        return [_palettenbestellung(9807, mit_produkt_d=True), _at_order(9808, 'AT')]

    async def fake_regeln(creds):
        return dict(SENDUNGSREGELN)

    async def fake_sendungen(creds, order_ids):
        gefragt.extend(order_ids)
        return {oid: [_sendung(914, 1, 2), _sendung(912, 3)] for oid in order_ids}

    monkeypatch.setattr(woocommerce_customer_sync, '_fetch_orders', fake_fetch_orders)
    monkeypatch.setattr(woocommerce_customer_sync, '_fetch_produktregeln', fake_regeln)
    monkeypatch.setattr(woocommerce_customer_sync, '_fetch_sendungen', fake_sendungen)

    ergebnis = await sync_woocommerce_customers(db, {})
    await db.commit()

    assert gefragt == ['9807']
    assert [p['bestellung'] for p in ergebnis.herkunft_prueffaelle] == ['9807']
    await db.close()


@pytest.mark.asyncio
async def test_sync_meldung_nennt_die_aufteilung_aus_den_sendungen(monkeypatch: pytest.MonkeyPatch):
    # Der Beleg bleibt offen; ohne die Teile in der Meldung sähe niemand, worauf er wartet.
    from app.api.routes import customers as route

    async def zugang(db, dienst):
        return {'base_url': 'https://shop.example'}

    async def sync(db, creds):
        ergebnis = woocommerce_customer_sync.WooCustomerSyncResult()
        ergebnis.herkunft_prueffaelle = [
            {'bestellung': '9802', 'art': 'gemischt', 'gruende': [],
             'teile': [{'herkunft': 'DE', 'netto': 120.00}, {'herkunft': 'AT', 'netto': 6300.00}]},
            {'bestellung': '9803', 'art': 'prüffall', 'teile': [],
             'gruende': ['Position 3 (Beispielprodukt D): Regel "de" in einer Sendung ab AT']},
        ]
        return ergebnis

    meldungen: list = []

    async def status(db, dienst, zustand, meldung=None):
        meldungen.append(meldung)

    monkeypatch.setattr(route, 'get_credentials', zugang)
    monkeypatch.setattr(route, 'sync_woocommerce_customers', sync)
    monkeypatch.setattr(route, 'update_status', status)

    antwort = await route.sync_customers_from_woocommerce(db=None)

    assert ('Bestellung 9802: Aufteilung aus den Sendungen (DE 120,00 EUR netto, '
            'AT 6.300,00 EUR netto), bleibt offen bis zu den Teilbelegen.') in meldungen[0]
    assert 'Bestellung 9803: Prüffall Versandherkunft (Position 3 (Beispielprodukt D)' in meldungen[0]
    assert [f['bestellung'] for f in antwort.herkunft_prueffaelle] == ['9802', '9803']


# ---------------------------------------------------------------------------
# P2-5: Teilbelege (Plan Versandherkunft, Abschnitt 9, Migration 104). Gemischt aus versendeten
# Sendungen: je Herkunft ein Belegkopf mit derselben Bestell-ID und Rechnungsnummer; Storno und
# Resync behandeln alle Teile gemeinsam, Beträge ändert kein Lauf.
# ---------------------------------------------------------------------------

def _versendet(order_id: str) -> dict:
    return {order_id: [_sendung(914, 1, 2), _sendung(912, 3, status='delivered')]}


def _noch_nicht_versendet(order_id: str) -> dict:
    return {order_id: [_sendung(914, 1, 2, status='processing'),
                       _sendung(912, 3, status='delivered')]}


async def _zeilen(db, external_id: str) -> list[dict]:
    return [dict(z) for z in await (await db.execute(
        "SELECT id, teil, netto, ust_amount, brutto, shipment_origin, shipment_origin_state,"
        " invoice_number, is_cancelled, needs_review, notes, billing_land, realisiert_am"
        " FROM belegtransaktion WHERE external_id = ? ORDER BY id", (external_id,))).fetchall()]


async def _positionen(db, beleg_id: str) -> list[tuple]:
    return [(p['description'], p['total_netto']) for p in await (await db.execute(
        'SELECT description, total_netto FROM belegtransaktion_position'
        ' WHERE belegtransaktion_id = ? ORDER BY position_nr', (beleg_id,))).fetchall()]


async def _lauf(db, order: dict, sendungen: dict, prueffaelle: list | None = None):
    ergebnis = await upsert_woocommerce_order_transactions(
        db, [order], {f"kunde{order['id']}@example.com": 'cust-ch'}, produktregeln=SENDUNGSREGELN,
        sendungen=sendungen, prueffaelle=prueffaelle)
    await db.commit()
    return ergebnis


@pytest.mark.asyncio
async def test_gemischte_bestellung_aus_versendeten_sendungen_wird_zu_zwei_teilbelegen():
    order = _palettenbestellung(9820, mit_produkt_d=True)
    db, gruende = await _einfügen_mit_sendungen(order, _versendet('9820'), None)
    zeilen = await _zeilen(db, '9820')
    assert [(z['id'], z['teil'], z['netto'], z['brutto'], z['shipment_origin'],
             z['shipment_origin_state']) for z in zeilen] == [
        ('wc_order_9820', 'AT', 6300.00, 6300.00, 'AT', 'resolved'),
        ('wc_order_9820_teil_de', 'DE', 120.00, 120.00, 'DE', 'resolved')]
    assert round(sum(z['netto'] for z in zeilen), 2) == float(order['total'])
    assert {(z['invoice_number'], z['billing_land']) for z in zeilen} == {('9820', 'CH')}
    assert gruende == {}
    # Positionen nach Line-Item-ID, der Versand beim Teil mit der Palette.
    assert await _positionen(db, 'wc_order_9820') == [
        ('Beispielprodukt A', 6000.00), ('Beispielzubehör', 200.0), ('Versand / sonstige Position', 100.0)]
    assert await _positionen(db, 'wc_order_9820_teil_de') == [('Beispielprodukt D', 120.00)]
    aufteilung = [tuple(r) for r in await (await db.execute(
        "SELECT teil, sendungs_ids, item_ids, rest, netto_cent, bestell_netto_cent, quelle, zustand"
        " FROM beleg_aufteilung WHERE external_id = '9820' ORDER BY teil")).fetchall()]
    assert aufteilung == [('AT', '[914]', '[1, 2]', 1, 630000, 642000, 'sendung', 'resolved'),
                          ('DE', '[912]', '[3]', 0, 12000, 642000, 'sendung', 'resolved')]
    # Die Umsatzübersicht zählt eine Bestellung, nicht zwei Zeilen.
    summary = await fetch_woocommerce_revenue_summary(db, 2026)
    assert (summary.months[4].orders, summary.months[4].netto) == (1, 6420.00)
    await db.close()


@pytest.mark.asyncio
async def test_offener_beleg_wird_mit_versendeten_sendungen_zum_teil_mit_dem_rest():
    order = _palettenbestellung(9821, mit_produkt_d=True)
    db, _ = await _einfügen_mit_sendungen(order, _noch_nicht_versendet('9821'), None)
    assert [(z['teil'], z['shipment_origin_state']) for z in await _zeilen(db, '9821')] == [
        (None, 'unresolved')]
    await db.execute("UPDATE belegtransaktion SET notes = 'Teilsendung Beispielprodukt D zugestellt'"
                     " WHERE external_id = '9821'")
    prueffaelle: list = []
    eingefügt, aktualisiert, *_ = await _lauf(db, order, _versendet('9821'), prueffaelle)
    zeilen = await _zeilen(db, '9821')
    assert [(z['id'], z['teil'], z['netto']) for z in zeilen] == [
        ('wc_order_9821', 'AT', 6300.00), ('wc_order_9821_teil_de', 'DE', 120.00)]
    assert zeilen[0]['notes'] == 'Teilsendung Beispielprodukt D zugestellt', 'Die Notiz bleibt am Rest-Teil.'
    assert (eingefügt, aktualisiert) == (1, 1)
    assert [p.get('teilbelege') for p in prueffaelle] == [True]
    await db.close()


@pytest.mark.asyncio
async def test_resync_zieht_gemeinsame_felder_nach_und_lässt_die_beträge_stehen():
    order = {**_palettenbestellung(9822, mit_produkt_d=True), 'status': 'processing'}
    db, _ = await _einfügen_mit_sendungen(order, _versendet('9822'), None)
    assert [z['realisiert_am'] for z in await _zeilen(db, '9822')] == [None, None]
    prueffaelle: list = []
    eingefügt, aktualisiert, *_ = await _lauf(db, {**order, 'status': 'completed'},
                                              _versendet('9822'), prueffaelle)
    zeilen = await _zeilen(db, '9822')
    assert [(z['netto'], z['needs_review']) for z in zeilen] == [(6300.00, 0), (120.00, 0)]
    assert all(z['realisiert_am'] for z in zeilen), 'Die Realisierung gilt für beide Teile.'
    assert (eingefügt, aktualisiert) == (0, 2)
    assert prueffaelle == []
    assert await _positionen(db, 'wc_order_9822_teil_de') == [('Beispielprodukt D', 120.00)]
    await db.close()


@pytest.mark.asyncio
async def test_storno_und_erneute_zahlung_treffen_alle_teilbelege():
    order = _palettenbestellung(9823, mit_produkt_d=True)
    db, _ = await _einfügen_mit_sendungen(order, _versendet('9823'), None)
    _, _, storniert, *_ = await _lauf(db, {**order, 'status': 'cancelled'}, _versendet('9823'))
    assert storniert == 1
    assert [z['is_cancelled'] for z in await _zeilen(db, '9823')] == [1, 1]
    await _lauf(db, order, _versendet('9823'))
    assert [z['is_cancelled'] for z in await _zeilen(db, '9823')] == [0, 0]
    await db.close()


@pytest.mark.asyncio
async def test_geänderte_bestellsumme_ist_steuerdrift_und_die_teile_bleiben_stehen():
    order = _palettenbestellung(9824, mit_produkt_d=True)
    db, _ = await _einfügen_mit_sendungen(order, _versendet('9824'), None)
    geändert = {**order, 'total': '8000.00',
                'line_items': [dict(p) for p in order['line_items']]}
    geändert['line_items'][0]['total'] = '7000.00'
    prueffaelle: list = []
    await _lauf(db, geändert, _versendet('9824'), prueffaelle)
    zeilen = await _zeilen(db, '9824')
    assert [(z['netto'], z['needs_review']) for z in zeilen] == [(6300.00, 1), (120.00, 1)]
    assert [p['art'] for p in prueffaelle] == ['teilbelege_abweichung']
    assert any(g.startswith('Steuerdrift') for g in prueffaelle[0]['gruende'])
    # Positionen bleiben beim Stand der Aufteilung, sonst passten sie nicht mehr zum Teilbeleg.
    assert (await _positionen(db, 'wc_order_9824'))[0:1] == [('Beispielprodukt A', 6000.00)]
    await db.close()


@pytest.mark.asyncio
async def test_neue_positions_id_bei_gleichem_betrag_ist_prüffall_und_positionen_bleiben():
    # Der Shop legt den Beispielprodukt D mit neuer ID an, Betrag und Sendung gleich: ohne Vergleich der
    # IDs fände kein Teil die Position, und ihr Betrag landete still in der Restposition.
    order = _palettenbestellung(9827, mit_produkt_d=True)
    db, _ = await _einfügen_mit_sendungen(order, _versendet('9827'), None)
    neu = {**order, 'line_items': [dict(p) for p in order['line_items']]}
    neu['line_items'][2]['id'] = 4
    prueffaelle: list = []
    await _lauf(db, neu, {'9827': [_sendung(914, 1, 2), _sendung(912, 4, status='delivered')]},
                prueffaelle)
    assert [p['art'] for p in prueffaelle] == ['teilbelege_abweichung']
    assert [z['needs_review'] for z in await _zeilen(db, '9827')] == [1, 1]
    assert await _positionen(db, 'wc_order_9827_teil_de') == [('Beispielprodukt D', 120.00)]
    await db.close()


@pytest.mark.asyncio
async def test_position_ohne_id_im_resync_ist_prüffall_statt_abbruch():
    order = _palettenbestellung(9828, mit_produkt_d=True)
    db, _ = await _einfügen_mit_sendungen(order, _versendet('9828'), None)
    ohne_id = {**order, 'line_items': [dict(p) for p in order['line_items']]}
    del ohne_id['line_items'][2]['id']
    prueffaelle: list = []
    await _lauf(db, ohne_id, _versendet('9828'), prueffaelle)
    assert [p['art'] for p in prueffaelle] == ['teilbelege_abweichung']
    assert [z['needs_review'] for z in await _zeilen(db, '9828')] == [1, 1]
    assert await _positionen(db, 'wc_order_9828_teil_de') == [('Beispielprodukt D', 120.00)]
    await db.close()


@pytest.mark.asyncio
async def test_in_einem_fibu_jahr_entstehen_keine_teilbelege():
    order = {**_palettenbestellung(9825, mit_produkt_d=True), 'date_created': '2025-05-04T09:00:00'}
    db, _ = await _einfügen_mit_sendungen(order, _versendet('9825'), None)
    assert [(z['teil'], z['shipment_origin_state']) for z in await _zeilen(db, '9825')] == [
        (None, 'unresolved')]
    await db.close()


@pytest.mark.asyncio
@pytest.mark.parametrize('spalte, wert', [('shipment_origin_state', 'verified_none'),
                                          ('tax_rate_id', 'tr-de-ausfuhr')])
async def test_geprüfter_oder_eingeordneter_beleg_wird_nicht_umgebaut(spalte, wert):
    order = _palettenbestellung(9826, mit_produkt_d=True)
    db, _ = await _einfügen_mit_sendungen(order, _noch_nicht_versendet('9826'), None)
    await db.execute(f"UPDATE belegtransaktion SET {spalte} = ? WHERE external_id = '9826'",
                     (wert,))
    await db.commit()
    await _lauf(db, order, _versendet('9826'))
    assert [z['teil'] for z in await _zeilen(db, '9826')] == [None]
    assert (await (await db.execute(
        "SELECT COUNT(*) FROM beleg_aufteilung WHERE external_id = '9826'")).fetchone())[0] == 0
    await db.close()


@pytest.mark.asyncio
async def test_sync_meldung_nennt_angelegte_teilbelege(monkeypatch: pytest.MonkeyPatch):
    from app.api.routes import customers as route

    async def zugang(db, dienst):
        return {'base_url': 'https://shop.example'}

    async def sync(db, creds):
        ergebnis = woocommerce_customer_sync.WooCustomerSyncResult()
        ergebnis.herkunft_prueffaelle = [
            {'bestellung': '9820', 'art': 'gemischt', 'gruende': [], 'teilbelege': True,
             'teile': [{'herkunft': 'DE', 'netto': 120.00}, {'herkunft': 'AT', 'netto': 6300.00}]}]
        return ergebnis

    meldungen: list = []

    async def status(db, dienst, zustand, meldung=None):
        meldungen.append(meldung)

    monkeypatch.setattr(route, 'get_credentials', zugang)
    monkeypatch.setattr(route, 'sync_woocommerce_customers', sync)
    monkeypatch.setattr(route, 'update_status', status)
    await route.sync_customers_from_woocommerce(db=None)
    assert ('Bestellung 9820: Aufteilung aus den Sendungen (DE 120,00 EUR netto, '
            'AT 6.300,00 EUR netto), als Teilbelege angelegt.') in meldungen[0]


@pytest.mark.asyncio
async def test_jahressync_der_belege_meldet_abweichende_teilbelege_als_teilweise(
        monkeypatch: pytest.MonkeyPatch):
    # Der jahresweise Sync der Belege bildet seinen Status aus den Zählern. Eine Abweichung von
    # Teilbelegen steht nur als Prüffall im Ergebnis und darf dort nicht als Erfolg ankommen.
    from app.api.routes import documents as route

    async def zugang(db, dienst):
        return {'base_url': 'https://shop.example'}

    async def sync(db, creds, year=None):
        ergebnis = woocommerce_customer_sync.WooCustomerSyncResult()
        ergebnis.orders_seen = 1
        ergebnis.herkunft_prueffaelle = [
            {'bestellung': '9824', 'art': 'teilbelege_abweichung', 'verbindlich': True,
             'teile': [],
             'gruende': ['Steuerdrift: die Bestellsumme weicht von der Summe der Teilbelege ab']}]
        return ergebnis

    async def kontext(db, year):
        return 1, 1

    ereignisse: list = []

    async def protokoll(db, ereignis):
        ereignisse.append(ereignis)

    monkeypatch.setattr(route, 'get_credentials', zugang)
    monkeypatch.setattr(route, 'sync_woocommerce_customers', sync)
    monkeypatch.setattr(route, 'count_woocommerce_order_context', kontext)
    monkeypatch.setattr(route, 'record_document_source_sync_event', protokoll)
    antwort = await route.sync_document_source('woocommerce', year=2026, v2_db=None)
    assert (antwort.status, ereignisse[0].status) == ('partial', 'partial')
    assert ('Bestellung 9824: die Bestellung weicht von ihren Teilbelegen ab (Steuerdrift'
            in antwort.message)


@pytest.mark.asyncio
@pytest.mark.parametrize('teilbelege, status', [(False, 'partial'), (True, 'success')])
async def test_jahressync_der_belege_gibt_die_prüffälle_weiter(
        monkeypatch: pytest.MonkeyPatch, teilbelege, status):
    # Eine wartende Aufteilung ist offen (partial), eine als Teilbelege angelegte erledigt. In
    # beiden Fällen steht sie in Antwort und Meldung (Codex-Kettenreview 11.09.2026, P2).
    from app.api.routes import documents as route

    async def zugang(db, dienst):
        return {'base_url': 'https://shop.example'}

    fall = {'bestellung': '9830', 'art': 'gemischt', 'verbindlich': teilbelege,
            'teilbelege': teilbelege, 'gruende': [],
            'teile': [{'herkunft': 'DE', 'netto': 120.00}, {'herkunft': 'AT', 'netto': 6300.00}]}

    async def sync(db, creds, year=None):
        ergebnis = woocommerce_customer_sync.WooCustomerSyncResult()
        ergebnis.orders_seen = 1
        ergebnis.herkunft_prueffaelle = [fall]
        return ergebnis

    async def kontext(db, year):
        return 1, 1

    async def protokoll(db, ereignis):
        return None

    monkeypatch.setattr(route, 'get_credentials', zugang)
    monkeypatch.setattr(route, 'sync_woocommerce_customers', sync)
    monkeypatch.setattr(route, 'count_woocommerce_order_context', kontext)
    monkeypatch.setattr(route, 'record_document_source_sync_event', protokoll)
    antwort = await route.sync_document_source('woocommerce', year=2026, v2_db=None)
    assert antwort.status == status
    assert antwort.herkunft_prueffaelle == [fall]
    assert 'Bestellung 9830: Aufteilung aus den Sendungen' in antwort.message
    assert ('⛔ Bestellung 9830' in antwort.message) is (not teilbelege)

