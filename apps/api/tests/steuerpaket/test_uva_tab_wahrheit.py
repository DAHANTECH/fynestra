"""UVA-Tab zeigt je Monat die eingereichte Meldung: Quartal-auf-Monat, Monats-Import aus dem
DATEV-UVA-Formular, KZ 67 im Live-Rechner, eingereichte Monate in der Zahlungshistorie.
Baut auf dem Live-UVA-Fixture auf; alle Beträge sind synthetisch."""
import pytest
from httpx import ASGITransport, AsyncClient

from app.core.database import get_v2_db
from app.main import app
from app.repositories.ustva_authority_repo import fetch_ustva_authority
from app.services.ustva_authority_importer import build_import_plan, parse_ustva_month_text

from test_live_rechner_preview import _setup_live_uva_db


async def _authority(db, *, label, kind, month, quarter, start, end, kz83, source_file):
    await db.execute(
        """INSERT INTO ustva_authority
             (id, period_label, period_year, period_kind, period_month, period_quarter,
              period_start, period_end, source_kind, finality, source_label, source_file,
              source_sha256, filed_at, confidence, owner_verified, kz81_base, kz81_tax,
              kz37_summe_ust, kz66_vorsteuer, kz83_zahllast, provenance_json)
           VALUES (?, ?, 2026, ?, ?, ?, ?, ?, 'ustva_filed', 'final', 'Test-Meldung', ?,
              'sha', '2026-07-10', 'high', 0, 1000.0, 190.0, 190.0, 50.0, ?, '{}')""",
        (f'a-{label}', label, kind, month, quarter, start, end, source_file, kz83),
    )
    await db.commit()


async def _get(db, path):
    async def override():
        yield db

    app.dependency_overrides[get_v2_db] = override
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
            return await client.get(path)
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_monat_einer_quartalsmeldung_zeigt_quartalswerte_mit_kennzeichnung():
    db = await _setup_live_uva_db()
    await _authority(db, label='2026-Q2', kind='quarter', month=None, quarter=2,
                     start='2026-04-01', end='2026-07-01', kz83=140.0, source_file='q2.pdf')
    try:
        response = await _get(db, '/api/steuerpaket/preview?zeitraum=2026-06&monat_aus_quartal=true')
        # Steuerpaket-Seite (ohne Flag) bleibt monatsgenau und vorläufig.
        ohne_flag = await _get(db, '/api/steuerpaket/preview?zeitraum=2026-06')
        # Ohne Flag bleibt die exakte Suche (Bundle-Export darf keine Quartalswerte als Monat nehmen).
        assert await fetch_ustva_authority(db, '2026-06') is None
        assert (await fetch_ustva_authority(db, '2026-06', include_covering_quarter=True)).period_label == '2026-Q2'
    finally:
        await db.close()

    assert response.status_code == 200
    payload = response.json()
    assert payload['truth_status'] == 'final'
    assert payload['authority']['period_label'] == '2026-Q2'
    assert payload['truth_label'] == 'eingereicht als Quartal 2026-Q2 (Quartalswerte)'
    # Quartalsmeldung gegen Monats-Live-Rechnung ist kein Berichtigungsvergleich.
    assert payload['live_comparison'] is None
    assert payload['rechner_cases'][0]['output']['ust_zahllast'] == 140.0
    assert ohne_flag.json()['truth_status'] == 'preliminary'
    assert ohne_flag.json()['authority'] is None


@pytest.mark.asyncio
async def test_monatszeile_gilt_nie_als_quartalsmeldung_und_eigener_monat_gewinnt():
    db = await _setup_live_uva_db()
    # Monatszeile Mai trägt period_quarter=2, darf für Juni aber nicht gefunden werden.
    await _authority(db, label='2026-05', kind='month', month=5, quarter=2,
                     start='2026-05-01', end='2026-06-01', kz83=11.0, source_file='mai.txt')
    try:
        assert await fetch_ustva_authority(db, '2026-06', include_covering_quarter=True) is None
        await _authority(db, label='2026-Q2', kind='quarter', month=None, quarter=2,
                         start='2026-04-01', end='2026-07-01', kz83=140.0, source_file='q2.pdf')
        mai = await fetch_ustva_authority(db, '2026-05', include_covering_quarter=True)
    finally:
        await db.close()
    assert mai.period_label == '2026-05'
    assert mai.kz83_zahllast == 11.0


def test_monats_uva_text_wird_mit_quelle_und_kz41_gelesen(tmp_path):
    (tmp_path / 'uva_2026-06.txt').write_text(
        'UStVA Juni 2026\tübermittelt am: 10.08.2026\n'  # DATEV: geschütztes Leerzeichen
        'Zeile\t\t\t\tKz.\t\tBem.Grundlage\t\tSteuer\n'
        '13\tSteuerpflichtige Umsätze 19 v.H.\t81\t1.000\t190,00\t\n'
        '19\tInnergemeinschaftl.Lieferungen Abn. mit USt-Id\t41\t2.500\t \t\n'
        '32\tSteuerschuld § 13b Abs. 2 S.1 Nr. 1,2,4 bis 12\t84\t300\t57,00\t\n'
        '37\tSumme Umsatzsteuer\t \t \t247,00\t\n'
        '38\tAbziehbare Vorsteuer\t66\t \t80,00\t\n'
        '41\tVorsteuer aus Leistungen nach § 13b UStG\t67\t \t57,00\t\n'
        '45\tVerbleibender Betrag\t \t \t110,00\t\n'
        '50\tUmsatzsteuer-Vorauszahlung\t83\t \t110,00\t\n',
        encoding='utf-8',
    )
    (tmp_path / 'uva_2026-Q1.txt').write_text('UStVA 1. Quartal 2026', encoding='utf-8')

    row = parse_ustva_month_text(tmp_path / 'uva_2026-06.txt')

    assert (row.period_label, row.period_kind, row.period_month, row.period_quarter) == ('2026-06', 'month', 6, 2)
    assert (row.period_start, row.period_end) == ('2026-06-01', '2026-07-01')
    assert row.filed_at == '2026-08-10'
    assert (row.kz81_base, row.kz81_tax, row.kz37_summe_ust) == (1000.0, 190.0, 247.0)
    assert (row.kz66_vorsteuer, row.kz67, row.kz84_tax, row.kz83_zahllast) == (80.0, 57.0, 57.0, 110.0)
    assert row.source_file == 'uva_2026-06.txt'
    assert '"kz41_base_ohne_spalte": 2500.0' in row.provenance_json
    # Nur Monatsdateien werden importiert; die Quartalsdatei bleibt unberührt.
    assert [r.period_label for r in build_import_plan(tmp_path).rows] == ['2026-06']


def test_monats_uva_text_mit_falscher_kopfzeile_wird_abgelehnt(tmp_path):
    path = tmp_path / 'uva_2026-05.txt'
    path.write_text('UStVA Juni 2026\n50\tUmsatzsteuer-Vorauszahlung\t83\t \t1,00\n', encoding='utf-8')
    with pytest.raises(ValueError, match='Kopfzeile'):
        parse_ustva_month_text(path)


@pytest.mark.asyncio
async def test_offener_monat_liefert_kz67_aus_derselben_aggregation():
    db = await _setup_live_uva_db()
    await db.execute(
        """INSERT INTO tax_rate
             (id, label, treatment, rate, valid_from, ustva_kz_base, ustva_kz_tax, ustva_kz_vorsteuer)
           VALUES ('tr-rc', 'Reverse Charge § 13b', 'reverse_charge_13b', 0.19, '2026-01-01', '84', '85', '67')"""
    )
    await db.execute(
        """INSERT INTO belegtransaktion
             (id, type, vendor_id, customer_id, date, month, year, invoice_number, brutto, netto,
              ust_amount, ust_rate, currency, description, source, tax_rate_id, is_cancelled)
           VALUES ('rc-exp', 'expense', 'ven-de', NULL, '2026-06-15', 6, 2026, 'RC-1', 200.0, 200.0,
              0.0, 0.19, 'EUR', 'Leistung § 13b', 'lexoffice', 'tr-rc', 0)"""
    )
    await db.commit()
    try:
        response = await _get(db, '/api/steuerpaket/preview?zeitraum=2026-06')
    finally:
        await db.close()

    assert response.status_code == 200
    output = response.json()['rechner_cases'][0]['output']
    assert output['vorsteuer_kz67'] == 38.0
    # Gesamt-Vorsteuer = Kz66 + Kz67 + i.g.-Erwerb (Backend-Feld vorsteuer_kz62).
    assert output['vorsteuer'] == round(output['vorsteuer_kz66'] + output['vorsteuer_kz67'] + output['vorsteuer_kz62'], 2)


@pytest.mark.asyncio
async def test_zahlungshistorie_zeigt_eingereichten_monat_statt_live_rollup():
    db = await _setup_live_uva_db()
    await db.execute(
        """CREATE TABLE tax_filing (
             id TEXT PRIMARY KEY, idempotenz_key TEXT, country TEXT, kind TEXT,
             period_year INTEGER, period_kind TEXT, period_index INTEGER, status TEXT,
             erledigt_am TEXT, faellig_at_filing TEXT, rule_version TEXT, nachweis_ref TEXT,
             note TEXT, created_at TEXT, updated_at TEXT, eingereicht_am TEXT, bezahlt_am TEXT)"""
    )
    await db.execute(
        """INSERT INTO tax_filing (id, idempotenz_key, country, kind, period_year, period_kind,
             period_index, status, eingereicht_am, bezahlt_am)
           VALUES ('tf6','DE:uva:2026:M6','DE','uva',2026,'monat',6,'bezahlt','2026-08-10','2026-08-12')"""
    )
    await _authority(db, label='2026-06', kind='month', month=6, quarter=2,
                     start='2026-06-01', end='2026-07-01', kz83=-105.0, source_file='juni.txt')
    try:
        response = await _get(db, '/api/steuerpaket/zahlungshistorie?year=2026')
    finally:
        await db.close()

    assert response.status_code == 200
    juni = {e['period_label']: e for e in response.json()['entries']}['2026-06']
    assert (juni['kind'], juni['zahllast'], juni['status']) == ('month', -105.0, 'bezahlt')
    assert juni['bezahlt_am'] == '2026-08-12'


@pytest.mark.asyncio
async def test_zahlungshistorie_zaehlt_monat_im_eingereichten_quartal_nicht_doppelt():
    db = await _setup_live_uva_db()
    await db.execute(
        """CREATE TABLE tax_filing (
             id TEXT PRIMARY KEY, idempotenz_key TEXT, country TEXT, kind TEXT,
             period_year INTEGER, period_kind TEXT, period_index INTEGER, status TEXT,
             erledigt_am TEXT, faellig_at_filing TEXT, rule_version TEXT, nachweis_ref TEXT,
             note TEXT, created_at TEXT, updated_at TEXT, eingereicht_am TEXT, bezahlt_am TEXT)"""
    )
    await _authority(db, label='2026-Q2', kind='quarter', month=None, quarter=2,
                     start='2026-04-01', end='2026-07-01', kz83=140.0, source_file='q2.pdf')
    await _authority(db, label='2026-06', kind='month', month=6, quarter=2,
                     start='2026-06-01', end='2026-07-01', kz83=-105.0, source_file='juni.txt')
    try:
        response = await _get(db, '/api/steuerpaket/zahlungshistorie?year=2026')
    finally:
        await db.close()

    data = response.json()
    labels = [e['period_label'] for e in data['entries']]
    assert '2026-Q2' in labels
    assert '2026-06' not in labels
    assert data['summe_eingereicht'] == 140.0


@pytest.mark.asyncio
async def test_monat_einer_quartalsmeldung_ohne_belege_ist_im_uva_tab_abrufbar():
    db = await _setup_live_uva_db()
    # Fixture hat Belege nur im Juni; Februar hat keine, liegt aber in der Q1-Meldung.
    await _authority(db, label='2026-Q1', kind='quarter', month=None, quarter=1,
                     start='2026-01-01', end='2026-04-01', kz83=500.0, source_file='q1.pdf')
    try:
        mit_flag = await _get(db, '/api/steuerpaket/preview?zeitraum=2026-02&monat_aus_quartal=true')
        ohne_flag = await _get(db, '/api/steuerpaket/preview?zeitraum=2026-02')
    finally:
        await db.close()

    assert mit_flag.status_code == 200
    assert mit_flag.json()['authority']['period_label'] == '2026-Q1'
    assert ohne_flag.status_code == 404


@pytest.mark.asyncio
async def test_meldung_nur_mit_zahllast_bleibt_final_ohne_erfundene_einzelwerte():
    db = await _setup_live_uva_db()
    await db.execute(
        """INSERT INTO ustva_authority
             (id, period_label, period_year, period_kind, period_month, period_quarter,
              period_start, period_end, source_kind, finality, source_label, source_file,
              source_sha256, confidence, owner_verified, kz83_zahllast, provenance_json)
           VALUES ('a-zahlung', '2026-06', 2026, 'month', 6, 2, '2026-06-01', '2026-07-01',
              'ustva_filed', 'final', 'Zahlung laut Kontoauszug', 'fyrst.csv', 'zeile', 'low', 0,
              1234.56, '{"formular_fehlt": true}')"""
    )
    await db.commit()
    try:
        response = await _get(db, '/api/steuerpaket/preview?zeitraum=2026-06&monat_aus_quartal=true')
    finally:
        await db.close()

    payload = response.json()
    assert payload['truth_status'] == 'final'
    assert payload['authority']['kz83_zahllast'] == 1234.56
    assert payload['authority']['kz37_summe_ust'] is None
    assert payload['authority']['kz66_vorsteuer'] is None
    # Die Steuerpaket-Seite zeigt truth_label als Datenquelle: dort muss der Hinweis ebenfalls stehen.
    assert payload['truth_label'] == 'eingereicht/final - nur Zahllast bekannt (Formular fehlt)'
