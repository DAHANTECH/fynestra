"""Der Schreibpfad der Einnahmen-Klärung: ein bearbeitbarer Beleg bekommt einen tax_rate.

⛔ Die harte Grenze ist die tragende Invariante dieser Datei: ein Beleg in einem gegen
Konto 240 abgestimmten Jahr (2023-2025) darf über diesen Pfad NIE geschrieben werden -
unabhängig davon, was das Frontend anzeigt oder sendet. Die Prüfung sitzt serverseitig
in `_lade_bearbeitbaren_beleg`, nicht nur in der UI.
"""
from unittest.mock import AsyncMock, patch

import aiosqlite
import httpx
import pytest

from app.core.database import get_v2_db
from app.main import app
from app.repositories.tax_report_repo import (
    _ausgang_luecke_schreibbare_ids_sql,
    fetch_regime_grenze,
    fetch_tax_rate_kandidaten,
)

from tests.test_ausgang_luecke_belege import _beleg, _db


async def _db_mit_audit() -> aiosqlite.Connection:
    """Dieselbe Basis-Fixture, zusätzlich audit_log (append_audit schreibt dort) und
    realistische DE-generische tax_rate-Zeilen (country IS NULL, wie in Migration 012 -
    die geteilte Fixture seedet nur 'de19' mit country='DE', das andere Tests nicht
    berührt und hier deshalb unangetastet bleibt)."""
    db = await _db()
    await db.executescript(
        """
        CREATE TABLE audit_log (
          id TEXT PRIMARY KEY,
          entity_type TEXT NOT NULL,
          entity_id TEXT NOT NULL,
          action TEXT NOT NULL,
          changed_at TEXT NOT NULL DEFAULT (datetime('now')),
          actor TEXT,
          before_json TEXT,
          after_json TEXT,
          reason TEXT,
          reversal_of TEXT
        );
        INSERT INTO tax_rate (id, label, rate, treatment, country, valid_from, valid_to) VALUES
          ('tr-de-19', 'Inland 19 % USt', 0.19, 'inland_regelsatz', NULL, '2021-01-01', NULL),
          ('tr-de-ausfuhr', 'Steuerfreie Ausfuhr', 0.0, 'steuerfrei', NULL, '2021-01-01', NULL),
          ('tr-oss-at', 'OSS Österreich 20 %', 0.20, 'oss', 'AT', '2021-07-01', NULL),
          ('tr-oss-alt', 'OSS Österreich (ausgelaufen)', 0.19, 'oss', 'AT', '2019-01-01', '2020-12-31');
        """
    )
    await db.commit()
    return db


async def _antwort(db: aiosqlite.Connection, methode: str, pfad: str, json=None):
    app.dependency_overrides[get_v2_db] = lambda: db
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url='http://test') as client:
            return await client.request(methode, pfad, json=json)
    finally:
        app.dependency_overrides.pop(get_v2_db, None)


@pytest.mark.asyncio
async def test_kandidaten_umfassen_de_generisch_plus_landspezifisches_oss():
    db = await _db_mit_audit()
    kandidaten = await fetch_tax_rate_kandidaten(db, 'AT', '2026-05-04')
    ids = {k['id'] for k in kandidaten}
    assert 'tr-de-19' in ids
    assert 'tr-de-ausfuhr' in ids
    assert 'tr-oss-at' in ids
    # Der ausgelaufene OSS-Satz (valid_to 2020-12-31) ist am 2026-Datum nicht gültig.
    assert 'tr-oss-alt' not in ids
    await db.close()


@pytest.mark.asyncio
async def test_kandidaten_ohne_land_nur_de_generisch():
    db = await _db_mit_audit()
    kandidaten = await fetch_tax_rate_kandidaten(db, None, '2026-05-04')
    ids = {k['id'] for k in kandidaten}
    assert ids == {'tr-de-19', 'tr-de-ausfuhr'}
    await db.close()


@pytest.mark.asyncio
async def test_kandidaten_ch_nur_de_generisch_kein_oss():
    """Drittland: kein EU-Land, also keine OSS-Zeile - nur die DE-generischen."""
    db = await _db_mit_audit()
    kandidaten = await fetch_tax_rate_kandidaten(db, 'CH', '2026-05-04')
    assert {k['id'] for k in kandidaten} == {'tr-de-19', 'tr-de-ausfuhr'}
    await db.close()


@pytest.mark.asyncio
async def test_get_optionen_liefert_kandidaten_fuer_bearbeitbaren_beleg():
    db = await _db_mit_audit()
    await _beleg(db, 'b-2026', kunde='c-de', datum='2026-05-04',
                 herkunft_zustand='verified_none')
    r = await _antwort(db, 'GET', '/api/einnahmen-klaerung/b-2026/tax-rate-optionen')
    assert r.status_code == 200, r.text[:300]
    ids = {o['id'] for o in r.json()}
    assert 'tr-de-19' in ids
    await db.close()


@pytest.mark.asyncio
async def test_klassifizieren_schreibt_tax_rate_und_audit_log():
    db = await _db_mit_audit()
    await _beleg(db, 'b-2026', kunde='c-de', datum='2026-05-04',
                 herkunft_zustand='verified_none')
    r = await _antwort(db, 'POST', '/api/einnahmen-klaerung/b-2026/klassifizieren',
                        json={'tax_rate_id': 'tr-de-19'})
    assert r.status_code == 200, r.text[:300]
    assert r.json()['tax_rate_id'] == 'tr-de-19'

    row = await (await db.execute(
        'SELECT tax_rate_id FROM belegtransaktion WHERE id = ?', ('b-2026',))).fetchone()
    assert row['tax_rate_id'] == 'tr-de-19'

    audit = await (await db.execute(
        "SELECT entity_type, entity_id, action, after_json FROM audit_log "
        "WHERE entity_id = 'b-2026'")).fetchone()
    assert audit is not None
    assert audit['entity_type'] == 'belegtransaktion'
    assert audit['action'] == 'update'
    assert 'tr-de-19' in audit['after_json']
    await db.close()


@pytest.mark.asyncio
async def test_klassifizieren_lehnt_abgestimmtes_jahr_hart_ab():
    """⛔ Die tragende Invariante: kein Schreibzugriff auf 2023-2025, komplett unabhängig
    vom Request-Body. tax_rate_id bleibt NULL."""
    db = await _db_mit_audit()
    await _beleg(db, 'b-2023', kunde='c-de', datum='2023-06-01')
    r = await _antwort(db, 'POST', '/api/einnahmen-klaerung/b-2023/klassifizieren',
                        json={'tax_rate_id': 'tr-de-19'})
    assert r.status_code == 409, r.text[:300]

    row = await (await db.execute(
        'SELECT tax_rate_id FROM belegtransaktion WHERE id = ?', ('b-2023',))).fetchone()
    assert row['tax_rate_id'] is None
    await db.close()


@pytest.mark.asyncio
async def test_klassifizieren_lehnt_bereits_klassifizierten_beleg_ab():
    """⛔ `herkunft_zustand='verified_none'` isoliert den Test: ohne ihn läge der 404 auch am
    ungeklärten Herkunfts-Guard, nicht an der Idempotenz-Prüfung, die dieser Test eigentlich
    belegen soll (Codex-Review 26.08.2026, Runde 7, P2)."""
    db = await _db_mit_audit()
    await _beleg(db, 'b-schon', kunde='c-de', datum='2026-05-04', rate='tr-de-19',
                 herkunft_zustand='verified_none')
    r = await _antwort(db, 'POST', '/api/einnahmen-klaerung/b-schon/klassifizieren',
                        json={'tax_rate_id': 'tr-de-ausfuhr'})
    assert r.status_code == 404, r.text[:300]
    row = await (await db.execute(
        'SELECT tax_rate_id FROM belegtransaktion WHERE id = ?', ('b-schon',))).fetchone()
    assert row['tax_rate_id'] == 'tr-de-19'
    await db.close()


@pytest.mark.asyncio
async def test_klassifizieren_lehnt_unzulaessige_tax_rate_id_ab():
    """Ein OSS-Satz eines anderen Landes ist für diesen Beleg keine gültige Option, auch
    wenn die tax_rate-Zeile existiert - die Prüfung sitzt serverseitig, nicht nur im UI-
    Dropdown."""
    db = await _db_mit_audit()
    await db.execute(
        "INSERT INTO tax_rate (id, label, rate, treatment, country, valid_from) "
        "VALUES ('tr-oss-fr', 'OSS Frankreich', 0.20, 'oss', 'FR', '2021-07-01')")
    await db.commit()
    await _beleg(db, 'b-de', kunde='c-de', datum='2026-05-04',
                 herkunft_zustand='verified_none')
    r = await _antwort(db, 'POST', '/api/einnahmen-klaerung/b-de/klassifizieren',
                        json={'tax_rate_id': 'tr-oss-fr'})
    assert r.status_code == 400, r.text[:300]
    await db.close()


@pytest.mark.asyncio
async def test_at_herkunft_wird_gar_nicht_erst_als_bearbeitbar_geladen():
    """⛔ Migration 098 verbietet per Trigger, dass ein Beleg mit shipment_origin='AT' eine
    tax_rate_id trägt (doppelte Steuerwahrheit - der Fall gehört in den AT-Ledger). Ohne
    diesen Ausschluss hätte der Loader den Beleg als bearbeitbar geführt und das UPDATE wäre
    am Trigger mit einem ungefangenen IntegrityError gescheitert (Codex-Review 26.08.2026,
    Runde 2, P2)."""
    db = await _db_mit_audit()
    await _beleg(db, 'b-at-herkunft', kunde='c-de', datum='2026-05-04')
    await db.execute(
        "UPDATE belegtransaktion SET shipment_origin = 'AT' WHERE id = 'b-at-herkunft'")
    await db.commit()
    r = await _antwort(db, 'GET', '/api/einnahmen-klaerung/b-at-herkunft/tax-rate-optionen')
    assert r.status_code == 404, r.text[:300]
    await db.close()


@pytest.mark.asyncio
async def test_klassifizieren_unbekannter_beleg_404():
    db = await _db_mit_audit()
    r = await _antwort(db, 'POST', '/api/einnahmen-klaerung/nicht-da/klassifizieren',
                        json={'tax_rate_id': 'tr-de-19'})
    assert r.status_code == 404, r.text[:300]
    await db.close()


@pytest.mark.asyncio
async def test_kandidaten_schliessen_eingangsseitige_behandlungen_aus():
    """⛔ reverse_charge_13b und innergem_erwerb sind EINGANGSSEITIG (Leistungsbezug/Erwerb,
    Vorsteuerabzug) - ein income-Beleg darf sie nie als Kandidat sehen, auch wenn sie wie
    die Ausgangs-Behandlungen country IS NULL führen (Codex-Review 26.08.2026, P1)."""
    db = await _db_mit_audit()
    await db.execute(
        "INSERT INTO tax_rate (id, label, rate, treatment, country, valid_from) VALUES "
        "('tr-de-13b-eu', '13b EU', 0.19, 'reverse_charge_13b', NULL, '2021-01-01'), "
        "('tr-de-igerwerb', 'ig. Erwerb', 0.19, 'innergem_erwerb', NULL, '2021-01-01')")
    await db.commit()
    kandidaten = await fetch_tax_rate_kandidaten(db, None, '2026-05-04')
    ids = {k['id'] for k in kandidaten}
    assert 'tr-de-13b-eu' not in ids
    assert 'tr-de-igerwerb' not in ids
    await db.close()


@pytest.mark.asyncio
async def test_kandidaten_lehnen_fehlerhafte_nicht_eu_oss_zeile_defensiv_ab():
    """Das Schema erzwingt keine EU-Beschränkung für treatment='oss' - eine fehlerhaft
    geseedete Zeile mit country='CH' darf trotzdem nie als Kandidat erscheinen
    (Codex-Review 26.08.2026, P2)."""
    db = await _db_mit_audit()
    await db.execute(
        "INSERT INTO tax_rate (id, label, rate, treatment, country, valid_from) "
        "VALUES ('tr-oss-ch-fehler', 'OSS Schweiz (fehlerhaft)', 0.081, 'oss', 'CH', "
        "'2021-01-01')")
    await db.commit()
    kandidaten = await fetch_tax_rate_kandidaten(db, 'CH', '2026-05-04')
    assert 'tr-oss-ch-fehler' not in {k['id'] for k in kandidaten}
    await db.close()


@pytest.mark.asyncio
async def test_get_optionen_lehnt_beleg_ab_den_die_liste_nicht_als_offen_zeigt():
    """⛔ Ein 0-Euro-Beleg (netto=brutto=ust=0) ist laut `_ausgang_luecke_aktuell_filter`
    keine offene Lücke - der Schreibpfad darf ihn deshalb genauso wenig annehmen wie die
    Liste ihn zeigt. Vorher prüfte der Loader nur die Basis-Bedingungen und hätte ihn
    fälschlich als schreibbar geführt (Codex-Review 26.08.2026, P2)."""
    db = await _db_mit_audit()
    await _beleg(db, 'b-null', kunde='c-de', datum='2026-05-04', netto=0.0, brutto=0.0, ust=0.0,
                 herkunft_zustand='verified_none')
    r = await _antwort(db, 'GET', '/api/einnahmen-klaerung/b-null/tax-rate-optionen')
    assert r.status_code == 404, r.text[:300]
    await db.close()


@pytest.mark.asyncio
async def test_klassifizieren_lehnt_ab_wenn_jahr_zwischen_anzeige_und_klick_abgestimmt_wird():
    """⛔ Simuliert den Sync-Race, den Codex als P1 gemeldet hat: das Jahr wechselt zwischen
    der Anzeige (GET-Optionen sieht den Beleg noch als bearbeitbar) und dem Klick
    (POST-Klassifizieren). Die Sperre greift live zum Schreibzeitpunkt, nicht nur zum
    Anzeigezeitpunkt - tax_rate_id bleibt NULL."""
    db = await _db_mit_audit()
    await _beleg(db, 'b-race', kunde='c-de', datum='2026-05-04',
                 herkunft_zustand='verified_none')
    r_optionen = await _antwort(db, 'GET', '/api/einnahmen-klaerung/b-race/tax-rate-optionen')
    assert r_optionen.status_code == 200
    # Zwischen Anzeige und Klick zieht ein Sync den Beleg in ein abgestimmtes Jahr.
    await db.execute(
        "UPDATE belegtransaktion SET date = '2024-05-04', year = 2024 WHERE id = 'b-race'")
    await db.commit()
    r = await _antwort(db, 'POST', '/api/einnahmen-klaerung/b-race/klassifizieren',
                        json={'tax_rate_id': 'tr-de-19'})
    assert r.status_code == 409, r.text[:300]
    row = await (await db.execute(
        'SELECT tax_rate_id FROM belegtransaktion WHERE id = ?', ('b-race',))).fetchone()
    assert row['tax_rate_id'] is None
    await db.close()


@pytest.mark.asyncio
async def test_atomarer_guard_greift_auch_wenn_der_pre_check_veraltete_daten_liefert():
    """⛔ Beweist die ATOMARE Sperre selbst, nicht nur den Pre-Check davor (Codex-Review
    26.08.2026, Runde 2, P2 - der Test oben ändert den DB-Zustand VOR dem Request und bliebe
    auch grün, wenn der atomare `year NOT IN`-Guard im UPDATE wieder entfernt würde, weil
    schon `_lade_bearbeitbaren_beleg` beim erneuten Laden scheitert).

    Hier liefert der (gemockte) Pre-Check bewusst veraltete Daten - ein scheinbar
    bearbeitbarer Beleg in 2026 -, während der ECHTE DB-Zustand bereits ein abgestimmtes
    Jahr trägt. Nur der atomare UPDATE-Guard kann das noch verhindern; würde er entfernt,
    schriebe dieser Test tax_rate_id in einen abgestimmten Beleg."""
    db = await _db_mit_audit()
    await _beleg(db, 'b-stale', kunde='c-de', datum='2026-05-04')
    await db.execute(
        "UPDATE belegtransaktion SET date = '2024-05-04', year = 2024 WHERE id = 'b-stale'")
    await db.commit()

    veralteter_beleg = {'id': 'b-stale', 'datum': '2026-05-04', 'jahr': 2026, 'land': 'DE'}
    with patch(
        'app.api.routes.einnahmen_klaerung.fetch_ausgang_luecke_beleg_fuer_schreiben',
        new=AsyncMock(return_value=veralteter_beleg),
    ):
        r = await _antwort(db, 'POST', '/api/einnahmen-klaerung/b-stale/klassifizieren',
                            json={'tax_rate_id': 'tr-de-19'})
    assert r.status_code == 409, r.text[:300]
    row = await (await db.execute(
        'SELECT tax_rate_id FROM belegtransaktion WHERE id = ?', ('b-stale',))).fetchone()
    assert row['tax_rate_id'] is None
    await db.close()


@pytest.mark.asyncio
async def test_atomarer_guard_akzeptiert_de_generischen_kandidaten_trotz_landwechsel():
    """⛔ Gegenprobe zum Test darunter (Codex-Review 26.08.2026, Runde 3, P3 - Name/Docstring
    behaupteten vorher fälschlich eine Ablehnung, obwohl 200 erwartet und korrekt ist):
    tr-de-19 ist DE-generisch und bleibt für JEDES Kundenland ein gültiger Kandidat - ein
    Landwechsel zwischen Anzeige und Klick darf diesen speziellen Fall NICHT blockieren."""
    db = await _db_mit_audit()
    await db.execute("INSERT INTO customer (id, name, land) VALUES ('c-at2', 'AT Kunde', 'AT')")
    await _beleg(db, 'b-land-race', kunde='c-de', datum='2026-05-04',
                 herkunft_zustand='verified_none')
    await db.execute(
        "UPDATE belegtransaktion SET customer_id = 'c-at2' WHERE id = 'b-land-race'")
    await db.commit()

    veralteter_beleg = {'id': 'b-land-race', 'datum': '2026-05-04', 'jahr': 2026, 'land': 'DE'}
    with patch(
        'app.api.routes.einnahmen_klaerung.fetch_ausgang_luecke_beleg_fuer_schreiben',
        new=AsyncMock(return_value=veralteter_beleg),
    ):
        r = await _antwort(db, 'POST', '/api/einnahmen-klaerung/b-land-race/klassifizieren',
                            json={'tax_rate_id': 'tr-de-19'})
    # tr-de-19 ist DE-generisch und bleibt für JEDES Land ein gültiger Kandidat (die
    # deutsche Inlandsbehandlung ist unabhängig vom Kundenland wählbar) - dieser Fall
    # schreibt also tatsächlich durch. Der Test hält genau das fest, damit ein
    # zukünftiger Fehlversuch, DE-generische Kandidaten landabhängig zu machen, hier
    # auffiele; der eigentliche Race-Schutz für den OSS-Fall steht im Test darunter.
    assert r.status_code == 200, r.text[:300]
    await db.close()


@pytest.mark.asyncio
async def test_atomarer_guard_lehnt_veralteten_oss_kandidaten_bei_landwechsel_ab():
    """⛔ Der eigentliche Beweis für Codex' Fall: ein gewählter OSS-Satz eines Landes wird
    ungültig, wenn der Kunde zwischen Anzeige und Klick in ein ANDERES Land wechselt."""
    db = await _db_mit_audit()
    await db.execute("INSERT INTO customer (id, name, land) VALUES ('c-fr', 'FR Kunde', 'FR')")
    await db.execute(
        "INSERT INTO tax_rate (id, label, rate, treatment, country, valid_from) "
        "VALUES ('tr-oss-fr', 'OSS Frankreich', 0.20, 'oss', 'FR', '2021-07-01')")
    await _beleg(db, 'b-oss-race', kunde='c-at', datum='2026-05-04',
                 herkunft_zustand='verified_none')
    # Der Kunde wechselt von AT (bei Anzeige) auf FR (zum Schreibzeitpunkt).
    await db.execute(
        "UPDATE belegtransaktion SET customer_id = 'c-fr' WHERE id = 'b-oss-race'")
    await db.commit()

    veralteter_beleg = {'id': 'b-oss-race', 'datum': '2026-05-04', 'jahr': 2026, 'land': 'AT'}
    with patch(
        'app.api.routes.einnahmen_klaerung.fetch_ausgang_luecke_beleg_fuer_schreiben',
        new=AsyncMock(return_value=veralteter_beleg),
    ):
        r = await _antwort(db, 'POST', '/api/einnahmen-klaerung/b-oss-race/klassifizieren',
                            json={'tax_rate_id': 'tr-oss-at'})
    assert r.status_code == 409, r.text[:300]
    row = await (await db.execute(
        'SELECT tax_rate_id FROM belegtransaktion WHERE id = ?', ('b-oss-race',))).fetchone()
    assert row['tax_rate_id'] is None
    await db.close()


@pytest.mark.asyncio
async def test_atomarer_guard_lehnt_ab_wenn_betraege_zwischen_anzeige_und_klick_auf_null_fallen():
    """⛔ Codex' Reproduktion (26.08.2026, Runde 3, P2): der atomare Guard prüfte vorher nur
    Jahr/Idempotenz/Storno/Ledger/AT-Herkunft/Kandidatengültigkeit - NICHT die volle
    aktuell-/unbekannt-Materialität, die den Beleg überhaupt erst zu einer offenen
    Ausgangslücke macht. Ein Beleg, dessen Beträge zwischen Anzeige und Klick auf 0 fallen,
    wäre trotzdem klassifiziert worden. `ausgang_luecke_schreibbar_exists_sql` re-deriviert
    jetzt dieselbe volle Menge wie der Loader/die Liste, atomar."""
    db = await _db_mit_audit()
    await _beleg(db, 'b-null-race', kunde='c-de', datum='2026-05-04',
                 herkunft_zustand='verified_none')
    await db.execute(
        "UPDATE belegtransaktion SET netto = 0.0, brutto = 0.0, ust_amount = 0.0 "
        "WHERE id = 'b-null-race'")
    await db.commit()

    veralteter_beleg = {'id': 'b-null-race', 'datum': '2026-05-04', 'jahr': 2026, 'land': 'DE'}
    with patch(
        'app.api.routes.einnahmen_klaerung.fetch_ausgang_luecke_beleg_fuer_schreiben',
        new=AsyncMock(return_value=veralteter_beleg),
    ):
        r = await _antwort(db, 'POST', '/api/einnahmen-klaerung/b-null-race/klassifizieren',
                            json={'tax_rate_id': 'tr-de-19'})
    assert r.status_code == 409, r.text[:300]
    row = await (await db.execute(
        'SELECT tax_rate_id FROM belegtransaktion WHERE id = ?', ('b-null-race',))).fetchone()
    assert row['tax_rate_id'] is None
    await db.close()


@pytest.mark.asyncio
async def test_ungeklaerte_herkunft_2026_wird_gar_nicht_erst_als_bearbeitbar_geladen():
    """⛔ Herkunftsprüfung ab 2026: ist ein
    WooCommerce-Warenumsatz ohne bekannte Herkunft NICHT automatisch klassifizierbar - NULL
    heisst ausdrücklich "unaufgelöst", nicht "nachgewiesen deutsch". Der manuelle Schreibpfad
    hatte diese Regel zunächst nicht übernommen (Codex-Review 26.08.2026, Runde 5, P1): ein
    2026er woocommerce-Beleg ohne shipment_origin UND ohne aufgelösten
    shipment_origin_state wäre trotzdem klassifizierbar gewesen."""
    db = await _db_mit_audit()
    # Default: 2026, source='woocommerce', shipment_origin=NULL, shipment_origin_state=NULL.
    await _beleg(db, 'b-unresolved', kunde='c-de', datum='2026-05-04')
    r = await _antwort(db, 'GET', '/api/einnahmen-klaerung/b-unresolved/tax-rate-optionen')
    assert r.status_code == 404, r.text[:300]

    r2 = await _antwort(db, 'POST', '/api/einnahmen-klaerung/b-unresolved/klassifizieren',
                         json={'tax_rate_id': 'tr-de-19'})
    assert r2.status_code == 404, r2.text[:300]
    row = await (await db.execute(
        'SELECT tax_rate_id FROM belegtransaktion WHERE id = ?', ('b-unresolved',))).fetchone()
    assert row['tax_rate_id'] is None
    await db.close()


@pytest.mark.asyncio
async def test_herkunft_2026_gilt_als_geklaert_bei_no_goods_oder_verified_none():
    """Der Zustand `no_goods`/`verified_none` belegt das leere Feld ausdrücklich. Ein solcher Beleg bleibt
    schreibbar, obwohl `shipment_origin` NULL ist."""
    db = await _db_mit_audit()
    await _beleg(db, 'b-no-goods', kunde='c-de', datum='2026-05-04',
                 herkunft_zustand='no_goods')
    r = await _antwort(db, 'GET', '/api/einnahmen-klaerung/b-no-goods/tax-rate-optionen')
    assert r.status_code == 200, r.text[:300]
    await db.close()


@pytest.mark.asyncio
async def test_herkunft_2026_guard_gilt_nicht_vor_2026():
    """Belege vor 2026 tragen die Herkunfts-Klärungspflicht nicht - dieselbe Grenze wie im
    Backfill-Skript (`b.date < '2026-01-01'`)."""
    db = await _db_mit_audit()
    await _beleg(db, 'b-2022', kunde='c-de', datum='2022-05-04')
    r = await _antwort(db, 'GET', '/api/einnahmen-klaerung/b-2022/tax-rate-optionen')
    assert r.status_code == 200, r.text[:300]
    await db.close()


@pytest.mark.asyncio
async def test_schreibbare_ids_sql_enthaelt_bewusst_keine_jahressperre():
    """⛔ WARNSCHUSS für künftige Aufrufer (adversarialer Review 26.08.2026, P2):
    `_ausgang_luecke_schreibbare_ids_sql` heißt "schreibbar", enthält aber BEWUSST keine
    FIBU_ABGESTIMMTE_JAHRE-Prüfung - beide echten Aufrufer prüfen das Jahr selbst, damit sie
    eine präzise 409-Meldung geben können statt eines generischen 404. Ein Beleg von 2023
    (abgestimmtes Jahr) erscheint deshalb HIER als "schreibbar" - das ist korrekt und
    beabsichtigt. Bricht dieser Test, weil jemand die Jahressperre versehentlich in diese
    Funktion einbaut, MUSS auch geprüft werden, ob die 409-Fehlermeldungen in
    _lade_bearbeitbaren_beleg (einnahmen_klaerung.py) und im atomaren UPDATE-Guard noch
    Sinn ergeben - sie würden dann nie mehr erreicht."""
    db = await _db_mit_audit()
    await _beleg(db, 'b-2023-warnschuss', kunde='c-de', datum='2023-06-01',
                 herkunft_zustand='verified_none')
    regime_grenze = await fetch_regime_grenze(db)
    ids_sql, ids_params = _ausgang_luecke_schreibbare_ids_sql(regime_grenze)
    row = await (await db.execute(
        f"SELECT COUNT(*) AS n FROM ({ids_sql}) s WHERE s.id = ?",
        (*ids_params, 'b-2023-warnschuss'))).fetchone()
    assert row['n'] == 1
    await db.close()
