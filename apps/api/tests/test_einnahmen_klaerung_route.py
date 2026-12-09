"""Der Endpunkt der Einnahmen-Klärung, gegen die echte ASGI-App.

⛔ Diese Datei gibt es, weil ein Repository-Test den entscheidenden Fehler nicht fangen
konnte: die Umstellung auf "NULL bleibt NULL" im Repository lief grün, während das
Pydantic-Modell der Route weiter `ust: float = 0.0` verlangte. Ein Beleg mit
`ust_amount = NULL` liess damit den ganzen Endpunkt mit 500 antworten - sichtbar erst,
wenn die Antwort wirklich gebaut wird (Codex-Review 26.08.2026, Runde 3, P1).
"""
import aiosqlite
import httpx
import pytest

from app.core.database import get_v2_db
from app.main import app

from tests.test_ausgang_luecke_belege import _beleg, _db


async def _antwort(db: aiosqlite.Connection, pfad: str = '/api/einnahmen-klaerung'):
    app.dependency_overrides[get_v2_db] = lambda: db
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url='http://test') as client:
            return await client.get(pfad)
    finally:
        app.dependency_overrides.pop(get_v2_db, None)


@pytest.mark.asyncio
async def test_ein_beleg_ohne_ust_betrag_laesst_den_endpunkt_antworten():
    """⛔ Der Regressionstest zum 500er.

    `ust_amount` ist nullable, und das Repository reicht die NULL bewusst durch, damit die
    Tabelle nicht "0,00 Euro USt" behauptet. Nimmt das Antwortmodell die NULL nicht an,
    scheitert die ganze Route - nicht nur diese eine Zelle.
    """
    db = await _db()
    await _beleg(db, 'b-ohne-ust', ust=None, satz=0.19)
    antwort = await _antwort(db)
    assert antwort.status_code == 200, antwort.text[:300]
    daten = antwort.json()
    assert len(daten['belege']) == 1
    assert daten['belege'][0]['ust'] is None
    # Die Lage weiss, dass ihre USt-Summe nicht alle Belege abdeckt.
    assert daten['gesamt']['ust_vollstaendig'] is False
    await db.close()


@pytest.mark.asyncio
async def test_die_teilgruppen_runden_wie_das_kanonische_aggregat():
    """⛔ Zwei Kennzahlen über dieselben Belege dürfen nicht auseinanderfallen.

    `fetch_ausgang_luecke` rundet je Klärungsmuster und summiert danach. Summierte die Route
    stattdessen alle Rohzeilen und rundete einmal, ergäben zwei Belege über je 0,004 Euro in
    verschiedenen Buckets gleichzeitig "Offen gesamt 0,00" und "Bearbeitbar 0,01"
    (Codex-Review 26.08.2026, Runde 3, P2).
    """
    db = await _db()
    await _beleg(db, 'b-de', kunde='c-de', netto=0.004, brutto=0.004, ust=0.0,
                 herkunft_zustand='verified_none')
    await _beleg(db, 'b-ch', kunde='c-ch', netto=0.004, brutto=0.004, ust=0.0, satz=0.0,
                 herkunft_zustand='verified_none')
    antwort = await _antwort(db)
    assert antwort.status_code == 200, antwort.text[:300]
    daten = antwort.json()
    assert daten['gesamt']['count'] == 2
    assert daten['bearbeitbar']['count'] == 2
    assert daten['bearbeitbar']['netto'] == daten['gesamt']['netto']
    await db.close()


@pytest.mark.asyncio
async def test_die_muster_kommen_fertig_gerechnet_aus_dem_backend():
    """Damit es genau eine Stelle gibt, an der Geld gerundet wird."""
    db = await _db()
    await _beleg(db, 'b1', kunde='c-de', netto=100.0)
    await _beleg(db, 'b2', kunde='c-ch', netto=500.0, satz=0.0, ust=0.0)
    daten = (await _antwort(db)).json()
    muster = {m['bucket']: m for m in daten['muster']}
    assert muster['de_regelsatz']['netto'] == 100.0
    assert muster['drittland']['netto'] == 500.0
    # Nach Materialität sortiert, damit der Schwerpunkt oben steht.
    assert [m['bucket'] for m in daten['muster']] == ['drittland', 'de_regelsatz']
    await db.close()


@pytest.mark.asyncio
async def test_die_abgestimmten_jahre_kommen_aus_der_ssot_mit():
    """Sonst führte die Oberfläche eine zweite Jahresliste."""
    from app.services.woocommerce_shipment_origin import FIBU_ABGESTIMMTE_JAHRE

    db = await _db()
    await _beleg(db, 'b1')
    daten = (await _antwort(db)).json()
    assert daten['fibu_jahre'] == sorted(FIBU_ABGESTIMMTE_JAHRE)
    await db.close()


@pytest.mark.asyncio
async def test_der_lage_filter_aendert_die_zeilen_nicht_die_kennzahlen():
    """Die Kopfzahlen bleiben die Gesamtwahrheit, sonst wäre der Filter eine zweite Menge."""
    db = await _db()
    await _beleg(db, 'b-2023', datum='2023-06-01')
    await _beleg(db, 'b-2026', datum='2026-06-01', herkunft_zustand='verified_none')
    alle = (await _antwort(db)).json()
    gefiltert = (await _antwort(db, '/api/einnahmen-klaerung?lage=bearbeitbar')).json()
    assert alle['gesamt'] == gefiltert['gesamt']
    assert len(alle['belege']) == 2
    assert [b['id'] for b in gefiltert['belege']] == ['b-2026']
    await db.close()


@pytest.mark.asyncio
async def test_ein_beleg_ohne_netto_mit_ust_gilt_nicht_als_vollstaendig_erfasst():
    """⛔ Wert und Vollständigkeit müssen aus derselben Menge kommen.

    Das kanonische Aggregat bildet seine USt-Summe nur aus den Muster-Buckets;
    `betrag_unbekannt` bleibt aussen vor. Ein solcher Beleg mit gesetztem USt-Betrag ginge in
    keine Summe ein - stünde die Lage trotzdem als vollständig da, meldete sie 0,00 Euro USt,
    während die Belegzeile daneben 19,00 Euro zeigt (Codex-Review 26.08.2026, Runde 4, P1).
    """
    db = await _db()
    await _beleg(db, 'b-ohne-netto', netto=None, brutto=250.0, ust=19.0, satz=None,
                 herkunft_zustand='verified_none')
    daten = (await _antwort(db)).json()
    assert daten['belege'][0]['bucket'] == 'betrag_unbekannt'
    assert daten['belege'][0]['ust'] == 19.0
    assert daten['gesamt']['ust_vollstaendig'] is False
    assert daten['bearbeitbar']['ust_vollstaendig'] is False
    # Die Muster-Zeile dieses Buckets weist keine USt aus - wie im Aggregat.
    muster = {m['bucket']: m for m in daten['muster']}
    assert muster['betrag_unbekannt']['ust'] is None
    await db.close()


@pytest.mark.asyncio
async def test_die_teilgruppen_ust_rundet_wie_das_kanonische_aggregat():
    """Zwei Buckets mit je 0,004 USt dürfen nicht 0,01 hier und 0,00 dort ergeben."""
    db = await _db()
    await _beleg(db, 'b-de', kunde='c-de', netto=100.0, ust=0.004)
    await _beleg(db, 'b-ch', kunde='c-ch', netto=100.0, ust=0.004, satz=0.0)
    daten = (await _antwort(db)).json()
    assert daten['bearbeitbar']['ust'] == daten['gesamt']['ust']
    await db.close()


@pytest.mark.asyncio
async def test_ein_abweichendes_belegland_wird_ausgewiesen():
    """⛔ Die Liste gruppiert nach dem Kundenstamm - wie das kanonische Aggregat.

    `fetch_belegliste` hält `COALESCE(b.billing_land, c.land)` als Autorität fest. Die
    Bucket-Regel der Ausgangslücke daran anzupassen wäre eine Änderung am UStVA-Gate und am
    Steuerpaket-Export und braucht eine eigene fachliche Freigabe. Bis dahin wird die
    Abweichung sichtbar gemacht, statt eine der beiden Angaben stillschweigend zu bevorzugen
    (Codex-Review 26.08.2026, Runde 4, P2).
    """
    db = await _db()
    await _beleg(db, 'b-abweichend', kunde='c-de', beleg_land='CH')
    await _beleg(db, 'b-gleich', kunde='c-de', beleg_land='DE')
    daten = (await _antwort(db)).json()
    je_id = {b['id']: b for b in daten['belege']}
    assert je_id['b-abweichend']['land'] == 'DE'
    assert je_id['b-abweichend']['beleg_land'] == 'CH'
    assert je_id['b-abweichend']['land_abweichung'] is True
    assert je_id['b-gleich']['land_abweichung'] is False
    # Gruppiert wird weiter nach dem Kundenstamm - sonst wiche die Liste vom Aggregat ab.
    assert je_id['b-abweichend']['bucket'] == 'de_regelsatz'
    await db.close()


@pytest.mark.asyncio
async def test_die_kopfzahlen_stimmen_mit_dem_kanonischen_aggregat_ueberein():
    """⛔ Der Wächter über die strukturelle Änderung.

    `gesamt` wird seit Runde 5 aus derselben Belegliste gebildet wie die Zeilen - zwei
    getrennte Abfragen könnten verschiedene SQLite-Snapshots sehen, sobald während des
    Requests geschrieben wird (Codex-Review 26.08.2026, Runde 5, P2). Dass die Zahlen dabei
    weiter denen des kanonischen Aggregats entsprechen, ist damit keine Zusage mehr, sondern
    prüfbar: `_muster` rundet je Bucket und schliesst `betrag_unbekannt` von der USt aus,
    genau wie `fetch_ausgang_luecke`.
    """
    from app.repositories.tax_report_repo import fetch_ausgang_luecke

    db = await _db()
    await _beleg(db, 'b-de', kunde='c-de', netto=1234.56, ust=234.56)
    await _beleg(db, 'b-ch', kunde='c-ch', netto=987.65, ust=0.0, satz=0.0)
    await _beleg(db, 'b-at', kunde='c-at-b2b', netto=0.004, ust=0.004, satz=0.20)
    await _beleg(db, 'b-ohne-land', kunde=None, netto=42.42, ust=8.06)
    daten = (await _antwort(db)).json()
    aggregat = (await fetch_ausgang_luecke(db))['aktuell']

    assert daten['gesamt']['count'] == aggregat['count']
    assert daten['gesamt']['netto'] == aggregat['netto']
    assert daten['gesamt']['ust'] == aggregat['ust']
    await db.close()


@pytest.mark.asyncio
async def test_eine_historische_lage_ohne_bekannten_betrag_meldet_keine_null():
    """COALESCE(SUM(netto), 0) liefert 0, auch wenn kein Betrag beziffert ist."""
    db = await _db()
    await _beleg(db, 'b-alt', datum='2019-03-01', netto=None, brutto=None, ust=None)
    await _beleg(db, 'b-neu', datum='2026-03-01')
    daten = (await _antwort(db)).json()
    assert daten['historisch']['count'] == 1
    assert daten['historisch']['netto_belege'] == 0
    assert daten['historisch']['netto_vollstaendig'] is False
    await db.close()


@pytest.mark.asyncio
async def test_eine_leere_lage_meldet_eine_bekannte_nullsumme():
    """⛔ "Es gibt nichts" ist nicht "es ist nichts bekannt".

    Für ein Periodenfenster ohne offene Belege liefert `fetch_ausgang_luecke` netto und ust
    als 0. Gäbe die Route dort `None` aus, behauptete sie "nicht erhoben" und bräche die
    Wertgleichheit genau im Leerpfad (Codex-Review 26.08.2026, Runde 6, P2).
    """
    from app.repositories.tax_report_repo import fetch_ausgang_luecke

    db = await _db()
    await _beleg(db, 'b-mai', datum='2026-05-04')
    daten = (await _antwort(db, '/api/einnahmen-klaerung?year=2026&month=6')).json()
    aggregat = (await fetch_ausgang_luecke(db, ('2026-06-01', '2026-06-30')))['aktuell']
    assert daten['gesamt']['count'] == 0 == aggregat['count']
    assert daten['gesamt']['netto'] == 0.0 == aggregat['netto']
    assert daten['gesamt']['ust'] == 0.0 == aggregat['ust']
    assert daten['gesamt']['ust_vollstaendig'] is True
    await db.close()


@pytest.mark.asyncio
async def test_ein_belegland_ohne_kundenland_gilt_als_abweichung():
    """Im Bucket `land_fehlt` ist es der einzige vorhandene Klärungshinweis."""
    db = await _db()
    await db.execute("INSERT INTO customer (id, name, land) VALUES ('c-leer', 'Ohne Land', NULL)")
    await db.commit()
    await _beleg(db, 'b-nur-beleg', kunde='c-leer', beleg_land='CH')
    daten = (await _antwort(db)).json()
    beleg = daten['belege'][0]
    assert beleg['bucket'] == 'land_fehlt'
    assert beleg['land'] is None
    assert beleg['beleg_land'] == 'CH'
    assert beleg['land_abweichung'] is True
    await db.close()


@pytest.mark.asyncio
async def test_ein_fehlendes_belegland_bei_gesetztem_kundenland_ist_keine_abweichung():
    """⛔ Der Gegenfall zu oben, und der eigentliche Bestandsdefekt.

    Ein fehlendes Belegland ist keine widersprüchliche Angabe, sondern keine zweite Angabe.
    """
    db = await _db()
    await _beleg(db, 'b-ohne-belegland', kunde='c-de', beleg_land=None)
    daten = (await _antwort(db)).json()
    beleg = daten['belege'][0]
    assert beleg['land'] == 'DE'
    assert beleg['beleg_land'] is None
    assert beleg['land_abweichung'] is False
    await db.close()


@pytest.mark.asyncio
async def test_die_historische_lage_weist_ihre_vollstaendigkeit_luckenlos_aus():
    """Kein Vollständigkeitsfeld bleibt auf dem Default.

    Sonst meldete eine Lage mit `count=1, netto_belege=0` gleichzeitig `count_ohne_netto=0`
    und `ust_vollstaendig=True` - zwei Angaben, die einander widersprechen
    (Codex-Review 26.08.2026, Runde 7, P2).
    """
    db = await _db()
    await _beleg(db, 'b-alt', datum='2019-03-01', netto=None, brutto=None, ust=None)
    await _beleg(db, 'b-neu', datum='2026-03-01')
    hist = (await _antwort(db)).json()['historisch']
    assert hist['count'] == 1
    assert hist['netto_belege'] == 0
    assert hist['count_ohne_netto'] == 1
    assert hist['netto_vollstaendig'] is False
    # Die historische Query erhebt keine USt - das steht als "nicht erhoben" da.
    assert hist['ust'] is None
    assert hist['ust_vollstaendig'] is False
    await db.close()


@pytest.mark.asyncio
async def test_das_drittland_label_behauptet_keine_ausgewiesene_ust():
    """⛔ `drittland` ist der ELSE-Zweig - dort landet auch ein Beleg ohne USt.

    Bis zu diesem Slice stand das Label nur im Aggregat, seither an jedem einzelnen Beleg.
    Eine Steuertatsache zu behaupten, die die Daten für einen Teil der Menge nicht hergeben,
    ist genau das, was diese Seite vermeiden soll (Codex-Review 26.08.2026, Runde 7, P2).
    """
    db = await _db()
    await _beleg(db, 'b-ch-ohne-ust', kunde='c-ch', netto=100.0, ust=0.0, satz=0.0)
    beleg = (await _antwort(db)).json()['belege'][0]
    assert beleg['bucket'] == 'drittland'
    assert beleg['ust'] == 0.0
    assert 'ausgewiesener USt' not in beleg['bucket_label']
    await db.close()


@pytest.mark.asyncio
async def test_der_ust_wert_folgt_dem_aggregat_auch_wenn_kein_betrag_bekannt_ist():
    """⛔ Der zulässige All-NULL-Pfad.

    `fetch_ausgang_luecke` COALESCEt ein fehlendes `ust_amount` auf 0 und liefert dann 0.0.
    Gäbe die Route hier `None` aus, liefen Kopfzahl und kanonisches Aggregat genau in diesem
    Pfad auseinander (Codex-Review 26.08.2026, Runde 9, P2). Vor einer Nullbehauptung schützt
    `ust_vollstaendig`, nicht der fehlende Wert - die Seite gibt die Zahl dann gar nicht aus.
    """
    from app.repositories.tax_report_repo import fetch_ausgang_luecke

    db = await _db()
    await _beleg(db, 'b1', kunde='c-de', netto=100.0, ust=None)
    await _beleg(db, 'b2', kunde='c-ch', netto=200.0, ust=None, satz=0.0)
    daten = (await _antwort(db)).json()
    aggregat = (await fetch_ausgang_luecke(db))['aktuell']
    assert daten['gesamt']['ust'] == aggregat['ust'] == 0.0
    assert daten['gesamt']['ust_vollstaendig'] is False
    await db.close()


@pytest.mark.asyncio
async def test_at_herkunft_ist_nicht_bearbeitbar_sondern_eigene_lage():
    """⛔ `fibu_abgestimmt=False` heisst nicht automatisch `schreibbar=True`: ein Beleg mit
    österreichischer Warenherkunft darf laut Migration 098 nie eine deutsche tax_rate_id
    tragen. Die erste Fassung dieses Tests kodifizierte noch, dass ein solcher Beleg trotzdem
    in `bearbeitbar` mitgezählt wird - das behauptete Arbeit, die der Schreibpfad ablehnt
    (Codex-Review 26.08.2026, Runde 4, P2). `bearbeitbar` filtert jetzt zusätzlich auf
    `schreibbar`; die dritte Gruppe `nicht_schreibbar` nimmt den Beleg auf, sichtbar statt
    kommentarlos zu verschwinden."""
    db = await _db()
    await _beleg(db, 'b-at', kunde='c-de', datum='2026-05-04')
    await db.execute("UPDATE belegtransaktion SET shipment_origin = 'AT' WHERE id = 'b-at'")
    await _beleg(db, 'b-normal', kunde='c-de', datum='2026-05-04',
                 herkunft_zustand='verified_none')
    await db.commit()
    daten = (await _antwort(db)).json()
    je_id = {b['id']: b for b in daten['belege']}
    assert je_id['b-at']['fibu_abgestimmt'] is False
    assert je_id['b-at']['schreibbar'] is False
    assert je_id['b-at']['sperrgrund'] == 'at_herkunft'
    assert je_id['b-normal']['schreibbar'] is True
    assert je_id['b-normal']['sperrgrund'] is None

    bearbeitbar = (await _antwort(db, '/api/einnahmen-klaerung?lage=bearbeitbar')).json()
    nicht_schreibbar = (
        await _antwort(db, '/api/einnahmen-klaerung?lage=nicht_schreibbar')).json()
    assert [b['id'] for b in bearbeitbar['belege']] == ['b-normal']
    assert [b['id'] for b in nicht_schreibbar['belege']] == ['b-at']
    # Kopfzahlen summieren wieder vollständig zu gesamt (bearbeitbar + nicht_schreibbar +
    # fibu_abgestimmt), ohne den AT-Beleg zu verlieren.
    assert (
        bearbeitbar['gesamt']['count']
        == bearbeitbar['bearbeitbar']['count'] + bearbeitbar['nicht_schreibbar']['count']
        + bearbeitbar['fibu_abgestimmt']['count']
    )
    await db.close()


@pytest.mark.asyncio
async def test_ungeklaerte_herkunft_traegt_den_richtigen_sperrgrund():
    """⛔ 'at_herkunft' und 'herkunft_ungeklaert' sind verschiedene Ursachen mit
    verschiedener Behebung - ein Beleg ohne bekannte Warenherkunft (aber NICHT AT) darf nicht
    denselben Sperrgrund tragen wie ein AT-Beleg (Codex-Review 26.08.2026, Runde 6, P2)."""
    db = await _db()
    # Default: 2026, woocommerce, shipment_origin=NULL, shipment_origin_state=NULL.
    await _beleg(db, 'b-ungeklaert', kunde='c-de', datum='2026-05-04')
    daten = (await _antwort(db)).json()
    beleg = daten['belege'][0]
    assert beleg['schreibbar'] is False
    assert beleg['sperrgrund'] == 'herkunft_ungeklaert'
    await db.close()


@pytest.mark.asyncio
async def test_ein_noch_nicht_bezahlter_umsatz_ist_als_nicht_sperrend_gekennzeichnet():
    """Die Liste zeigt die ganze Ausgangslücke, die Paketsperre nur realisierte Umsätze. Beim
    Sprung aus dem UVA-Tab zeigt die Seite je Zeile, ob die Sperre sie zählt - gemessen an der
    Liste der Sperre selbst. Die Ausgangslücke (Zeilen und Kopfzahlen) bleibt unverändert."""
    db = await _db()
    await db.execute('CREATE TABLE customer_order_snapshot (external_order_id TEXT, source TEXT, '
                     'status TEXT, paid INTEGER)')
    await _beleg(db, 'b-bezahlt', datum='2026-05-04')
    await _beleg(db, 'b-unbezahlt', datum='2026-05-05')
    await db.executescript(
        "UPDATE belegtransaktion SET external_id = '1' WHERE id = 'b-bezahlt';"
        "UPDATE belegtransaktion SET external_id = '2' WHERE id = 'b-unbezahlt';"
        "INSERT INTO customer_order_snapshot VALUES ('1', 'woocommerce', 'completed', 1),"
        " ('2', 'woocommerce', 'processing', 0);")
    for pfad in ('/api/einnahmen-klaerung', '/api/einnahmen-klaerung?year=2026&month=5'):
        daten = (await _antwort(db, pfad)).json()
        je_id = {b['id']: b for b in daten['belege']}
        assert set(je_id) == {'b-bezahlt', 'b-unbezahlt'}
        assert je_id['b-bezahlt']['in_sperre'] is True
        assert je_id['b-unbezahlt']['in_sperre'] is False
        assert daten['gesamt']['count'] == 2
    # Ausserhalb des Fensters zählt die Sperre den Beleg nicht, und die Liste zeigt ihn nicht.
    juni = (await _antwort(db, '/api/einnahmen-klaerung?year=2026&month=6')).json()
    assert juni['belege'] == []
    await db.close()


@pytest.mark.asyncio
async def test_ein_umsatz_mit_at_herkunft_ohne_meldungsweg_zaehlt_fuer_die_sperre():
    """Die Sperre zählt einen realisierten AT-Umsatz ohne Ausgangszeile im AT-Ledger als
    'ohne Meldungsweg'. Die Einnahmen-Klärung führt ihn als nicht klassifizierbar - und darf ihn
    nicht als 'zählt nicht für die Paketsperre' kennzeichnen. Gemessen wird an derselben Liste
    wie die Sperre, nicht an einer eigenen Kopie der Bedingung."""
    db = await _db()
    await _beleg(db, 'b-at', kunde='c-de', datum='2026-05-04')
    await db.execute("UPDATE belegtransaktion SET shipment_origin = 'AT' WHERE id = 'b-at'")
    await db.commit()
    daten = (await _antwort(db, '/api/einnahmen-klaerung?year=2026&month=5')).json()
    beleg = {b['id']: b for b in daten['belege']}['b-at']
    assert beleg['sperrgrund'] == 'at_herkunft'
    assert beleg['in_sperre'] is True
    await db.close()
