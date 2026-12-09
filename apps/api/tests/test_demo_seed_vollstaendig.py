"""Abnahme des synthetischen Bestands über echte ASGI-GETs und Gegenrechnung.

Ein eigener Prozess ist nötig: andere Tests importieren globale App-Einstellungen.
Aufnahme und Test teilen deshalb isolated_demo(), einschließlich der technischen
Sperren für Netzwerk, private Ablagen, .env und produktive Datenbanken.
"""
from decimal import Decimal, ROUND_HALF_UP
import importlib.util
import json
from pathlib import Path
import re
import sqlite3
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[3]


def cent(value):
    return int((Decimal(str(value)) * 100).quantize(Decimal('1'), rounding=ROUND_HALF_UP))


def prüfe_demo():
    script = ROOT / 'scripts/demo-aufnahme.py'
    spec = importlib.util.spec_from_file_location('demo_aufnahme', script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    from fastapi.testclient import TestClient

    with module.isolated_demo() as (app, db_path, ids, violations):
        with TestClient(app) as client, sqlite3.connect(db_path) as db:
            db.row_factory = sqlite3.Row

            def get(path):
                antwort = client.get('/api' + path)
                assert antwort.status_code == 200, (path, antwort.status_code, antwort.text[:1000])
                return antwort.json()

            def zeilen(sql, params=()):
                return db.execute(sql, params).fetchall()

            assert not zeilen('PRAGMA foreign_key_check')
            buchungen = zeilen('SELECT * FROM bank_transaction')
            assert len(buchungen) >= 150
            assert max(b['date'] for b in buchungen) <= '2026-11-30'
            assert min(b['date'] for b in buchungen) >= '2025-01-01'
            assert len(ids['customer']) in range(12, 16)
            assert len(get('/customers?limit=500')) >= 12
            rechnungen = get('/invoices')
            assert len(rechnungen) >= 30
            assert len(get('/expenses?limit=1000')) >= 80
            assert len(get('/receipts?limit=1000')) >= 80
            assert get('/bookings')
            assert len(get('/breakeven/firm-costs')['items']) >= 6
            assert len(get('/breakeven/priv-costs')['items']) >= 6
            assert get('/belegpruefung/faelle')
            assert get('/belegpruefung/fortschritt')['gesamt'] > 0

            jahressummen = {}
            for jahr, anzahl_monate in ((2025, 12), (2026, 11)):
                cockpit = get(f'/finance-cockpit/summary?year={jahr}')
                assert cockpit['bank_booking_count'] >= 60
                assert cockpit['current_balance_available'] is True
                assert cockpit['total_revenue_brutto'] > 0
                assert cockpit['total_business_expenses_netto'] > 0
                quellen = {q['data_domain']: q for q in cockpit['data_sources']}
                for domain in ('fixed_costs', 'private_fixed_costs', 'receipts'):
                    assert quellen[domain]['import_status'] == 'imported'
                monate = {m['month']: m for m in cockpit['months']}
                assert len(monate) == 12
                for monat in range(1, anzahl_monate + 1):
                    m = monate[monat]
                    assert m['bank_inflow'] > 0 and m['bank_outflow'] > 0, (jahr, monat, m)
                    assert m['revenue_brutto'] > 0 and m['business_expenses_netto'] > 0
                assert len({m['revenue_brutto'] for m in monate.values()}) > 6
                assert len({m['business_expenses_netto'] for m in monate.values()}) > 3
                if jahr == 2026:
                    assert monate[12]['bank_inflow'] == monate[12]['bank_outflow'] == 0
                    assert monate[12]['revenue_brutto'] == 0
                jahressummen[jahr] = cockpit['total_revenue_brutto'] / anzahl_monate
                index = json.loads((module.OUTPUT / 'index.json').read_text())
                datei = module.OUTPUT / index[f'GET /finance-cockpit/summary?year={jahr}']
                aufgezeichnet = json.loads(datei.read_text())
                assert aufgezeichnet['status'] == 200
                for feld in ('bank_booking_count', 'current_balance', 'total_revenue_brutto',
                             'total_business_expenses_netto', 'months'):
                    assert aufgezeichnet['body'][feld] == cockpit[feld], (jahr, feld)

                # Gegenrechnung aus Bankzeilen, nicht aus derselben API-Aggregation.
                bank = [b for b in buchungen if b['year'] == jahr]
                ein = sum(cent(b['amount']) for b in bank if b['direction'] == 'inflow')
                aus = sum(cent(b['amount']) for b in bank if b['direction'] == 'outflow')
                assert cent(cockpit['total_bank_inflow']) == ein
                assert cent(cockpit['total_bank_outflow']) == aus
                saldo = 1200000 + sum(cent(b['amount']) * (1 if b['direction'] == 'inflow' else -1)
                                      for b in buchungen if b['year'] <= jahr)
                assert cent(cockpit['current_balance']) == saldo
                # Umsatz = alle Ausgangsbelege (Shop und manuelle Rechnungen), wie Kz81 und EÜR.
                ausgang = zeilen("SELECT brutto, source FROM belegtransaktion WHERE year=? AND type='income' "
                                 "AND COALESCE(is_cancelled, 0)=0", (jahr,))
                assert {r['source'] for r in ausgang} == {'woocommerce', 'manual'}
                assert cent(cockpit['total_revenue_brutto']) == sum(cent(r['brutto']) for r in ausgang)

                overview = get(f'/overview?year={jahr}')
                assert len(overview['monthly_ist']) == anzahl_monate
                assert sum(m['ist_biz'] > 0 for m in overview['monthly_ist']) == anzahl_monate
                assert get(f'/reports/vat-ledger?year={jahr}')['jurisdictions']
                assert get(f'/tax-report/belegliste?year={jahr}')['belege']
                assert get(f'/tax-report/vorsteuer-belegliste?year={jahr}')['belege']
                assert get(f'/tax-report/datev-abgleich?year={jahr}&month=1')['summary']['total'] > 0
                klassifikation = get(f'/tax-report/classification?year={jahr}')
                assert klassifikation['total'] > 0
                assert klassifikation['ustva']['summen']['vorsteuer_total'] > 0
                zahlungen = get(f'/finance-cockpit/tax-payments?year={jahr}')
                assert any(p['kind'] == 'ust' and p['amount'] > 0 for p in zahlungen['payments'])
                assert any(p['kind'] == 'est' and p['amount'] > 0 for p in zahlungen['payments'])
                for monat in range(1, anzahl_monate + 1):
                    periode = f'{jahr}-{monat:02}'
                    assert get(f'/fahrten/fahrten?monat={periode}')['fahrten']
                    assert get(f'/fahrten/tankbuchungen?monat={periode}')
                    assert get(f'/steuerpaket/preview?zeitraum={periode}')
                protokoll = get(f'/ustva/protokoll?period_year={jahr}&period_kind=monat&period_index=1')
                assert protokoll['transferticket'].startswith('DEMO-')
            assert jahressummen[2026] > jahressummen[2025]

            # Steuersatz je Ausgabenart unabhängig vom Seed festgelegt: Miete und Versicherung
            # ohne USt, alles andere mit 19 %.
            erwartet = {'demo-raum': 0, 'demo-versicherung': 0, 'demo-software': 19, 'demo-telefon': 19,
                        'demo-bildung': 19, 'demo-bewirtung': 19, 'demo-hardware': 19}
            ausgaben = zeilen('SELECT category_id, vat_rate FROM expense WHERE id LIKE ?', ('demo-%',))
            assert ausgaben
            for r in ausgaben:
                assert round(r['vat_rate'] * 100) == erwartet[r['category_id']], r['category_id']

            # Alle Eingangs- und Ausgangsrechnungen, nicht nur eine Stichprobe.
            for r in zeilen('SELECT * FROM belegtransaktion'):
                assert cent(r['netto']) + cent(r['ust_amount']) == cent(r['brutto']), r['id']
                assert cent(Decimal(str(r['netto'])) * Decimal(str(r['ust_rate']))) == cent(r['ust_amount'])
                if r['payment_status'] == 'paid':
                    bank = zeilen('SELECT * FROM bank_transaction WHERE id=?', (r['paid_via_bank_transaction_id'],))
                    assert len(bank) == 1, r['id']
                    assert cent(bank[0]['amount']) == cent(r['brutto']), r['id']
                    assert bank[0]['direction'] == ('inflow' if r['type'] == 'income' else 'outflow')
                if r['type'] == 'income':
                    positionen = zeilen('SELECT * FROM belegtransaktion_position WHERE belegtransaktion_id=?', (r['id'],))
                    assert positionen
                    assert sum(cent(p['total_netto']) for p in positionen) == cent(r['netto'])
                    assert sum(cent(p['total_brutto']) for p in positionen) == cent(r['brutto'])
                    assert sum(cent(Decimal(str(p['quantity'])) * Decimal(str(p['unit_price_netto'])))
                               for p in positionen) == cent(r['netto'])
            for r in zeilen('''SELECT e.amount_netto,e.vat_rate,r.gross_amount,r.vat_amount,b.amount
                               FROM expense e JOIN receipt r ON r.id=e.receipt_id
                               JOIN bank_transaction b ON b.expense_id=e.id'''):
                assert cent(r['amount_netto']) + cent(r['vat_amount']) == cent(r['gross_amount']) == cent(r['amount'])
            rc = zeilen("SELECT * FROM belegtransaktion WHERE tax_rate_id='demo-rc-ausgang'")
            assert rc and all(r['ust_amount'] == 0 and r['billing_land'] == 'NL' for r in rc)
            for t in zeilen('SELECT * FROM tankbuchung'):
                assert t['klassifikation'] == 'privat'
                assert cent(t['betrag']) == cent(zeilen('SELECT amount FROM bank_transaction WHERE id=?',
                                                       (t['bank_transaction_id'],))[0]['amount'])
            for tabelle in ('customer', 'company_profile'):
                for r in zeilen(f'SELECT email FROM {tabelle}'):
                    assert r['email'].endswith('@example.com')
            assert all(r['iban'] == 'DE89370400440532013000'
                       for r in zeilen('SELECT iban FROM finance_account_balance'))
            # Die USt-Zahlungen gegen die Belegsteuer prüfen, nicht gegen den
            # im Seed bereits berechneten Protokollwert.
            for b in buchungen:
                if b['id'].startswith('demo-ust-'):
                    periode = b['id'].removeprefix('demo-ust-')
                    belege = zeilen('SELECT type,ust_amount FROM belegtransaktion WHERE substr(date,1,7)=?', (periode,))
                    erwartet = sum(cent(r['ust_amount']) * (1 if r['type'] == 'income' else -1) for r in belege)
                    assert cent(b['amount']) == erwartet
            assert not violations
            print(json.dumps({'bankbewegungen': len(buchungen), 'rechnungen': len(rechnungen),
                              'kunden': len(ids['customer']), 'belege': len(ids['receipt'])}))


def test_demo_seed_vollständig():
    ergebnis = subprocess.run([sys.executable, '-B', str(Path(__file__).resolve()), '--prüfen'],
                              cwd=ROOT, capture_output=True, text=True, timeout=180)
    assert ergebnis.returncode == 0, ergebnis.stdout + ergebnis.stderr


def test_statische_antworten_sind_vollständig():
    ordner = ROOT / 'apps/web/public/demo-daten'
    index = json.loads((ordner / 'index.json').read_text())
    aufnahme = json.loads((ordner / 'aufnahme.json').read_text())
    assert all(status < 500 for status in aufnahme['fehlerantworten'].values())
    erwartet = set(index.values()) | {'index.json', 'aufnahme.json'}
    assert {p.name for p in ordner.iterdir()} == erwartet
    assert all(not (ordner / name).is_symlink() for name in erwartet)
    assert {name for name in index.values() if name.endswith('.pdf')} == {
        '63b3fc719e34920e4fa545e4.pdf', 'a7991ed91a7e0f19d8939b92.pdf',
    }


def test_geschäftsverlauf_hat_mindestens_zwölf_datenpunkte():
    html = (ROOT / 'apps/web/public/tools/finanz-cockpit-beispiel/_Geschaeftsverlauf_Standalone.html').read_text()
    # CSS und SVG-Layoutwerte sind keine Geldbeträge. Im ausführbaren Code
    # und im sichtbaren Text darf keine große feste Zahl als Datenersatz stehen.
    inhalt = re.sub(r'<style\b[^>]*>.*?</style>', '', html, flags=re.S | re.I)
    inhalt = re.sub(r'\b(?:viewBox|width|height|x|y|x1|x2|y1|y2)="[^"]*"', '', inhalt)
    zahlen = re.findall(r'(?<![\w#])\d+(?:\.\d+)?(?:[eE][+-]?\d+)?(?!\w)', inhalt)
    assert not [zahl for zahl in zahlen if float(zahl) >= 1000]
    assert 'cwData' in html

    ordner = ROOT / 'apps/web/public/demo-daten'
    index = json.loads((ordner / 'index.json').read_text())
    antwort = json.loads((ordner / index['GET /finance-cockpit/summary?year=2025']).read_text())
    assert antwort['status'] == 200
    monate = antwort['body']['months']
    assert sorted(m['month'] for m in monate) == list(range(1, 13))
    assert all(m['bank_inflow'] > 0 for m in monate)


if __name__ == '__main__' and '--prüfen' in sys.argv:
    prüfe_demo()
