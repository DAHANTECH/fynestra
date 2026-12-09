"""Die Belegliste der Ausgangslücke beschreibt dieselbe Menge wie das Aggregat.

⛔ Das ist die tragende Invariante dieses Moduls. `fetch_ausgang_luecke` beziffert die Lücke
(und speist damit das UStVA-Gate und den Steuerpaket-Export), `fetch_ausgang_luecke_belege`
führt dieselben Belege einzeln auf. Weichen sie voneinander ab, zeigt die Liste Zeilen, die
die Zahl nicht kennt, oder lässt welche aus - eine zweite Wahrheit über denselben Zustand.

Die Tests prüfen deshalb nicht die Formulierung der Bedingungen, sondern ihre Wirkung: Bucket
für Bucket, Zahl gegen Zahl.
"""
import aiosqlite
import pytest

from app.repositories.tax_report_repo import (
    fetch_ausgang_luecke,
    fetch_ausgang_luecke_belege,
)


async def _db() -> aiosqlite.Connection:
    db = await aiosqlite.connect(':memory:')
    db.row_factory = aiosqlite.Row
    await db.executescript(
        """
        CREATE TABLE customer (
          id TEXT PRIMARY KEY,
          name TEXT,
          land TEXT,
          ust_idnr TEXT
        );
        CREATE TABLE tax_rate (
          id TEXT PRIMARY KEY,
          label TEXT,
          rate REAL,
          treatment TEXT,
          country TEXT,
          valid_from TEXT,
          valid_to TEXT
        );
        CREATE TABLE belegtransaktion (
          id TEXT PRIMARY KEY,
          type TEXT NOT NULL,
          customer_id TEXT,
          date TEXT NOT NULL,
          year INTEGER,
          invoice_number TEXT,
          brutto REAL,
          netto REAL,
          ust_amount REAL,
          ust_rate REAL,
          source TEXT,
          external_id TEXT,
          payment_status TEXT,
          tax_rate_id TEXT,
          needs_review INTEGER NOT NULL DEFAULT 0,
          is_cancelled INTEGER NOT NULL DEFAULT 0,
          shipment_origin TEXT,
          shipment_origin_state TEXT,
          billing_land TEXT
        );
        CREATE TABLE vat_entry (
          id TEXT PRIMARY KEY,
          belegtransaktion_id TEXT NOT NULL,
          role TEXT NOT NULL,
          jurisdiction TEXT,
          kennzahl TEXT
        );
        INSERT INTO tax_rate (id, label, rate, treatment, country, valid_from)
        VALUES ('de19', 'DE 19', 0.19, 'inland_regelsatz', 'DE', '2021-01-01');
        INSERT INTO customer (id, name, land, ust_idnr) VALUES
          ('c-de', 'DE Kunde', 'DE', NULL),
          ('c-at', 'AT Kunde', 'AT', NULL),
          ('c-at-b2b', 'AT Firma', 'AT', 'ATU123'),
          ('c-ch', 'CH Kunde', 'CH', NULL);
        """
    )
    await db.commit()
    return db


async def _beleg(db: aiosqlite.Connection, bid: str, *, kunde: str | None = 'c-de',
                 datum: str = '2026-05-04', netto: float | None = 100.0,
                 brutto: float | None = 119.0, ust: float | None = 19.0,
                 satz: float | None = 0.19, rate: str | None = None,
                 storniert: int = 0, review: int = 0,
                 beleg_land: str | None = None,
                 herkunft_zustand: str | None = None) -> None:
    """`herkunft_zustand` bleibt standardmäßig NULL (wie vor dem Versandherkunft-Guard) -
    Tests, die den manuellen Schreibpfad für 2026er woocommerce-Belege prüfen, müssen
    ausdrücklich einen aufgelösten Zustand ('no_goods'/'verified_none') übergeben, sonst
    lehnt `_HERKUNFT_2026_GUARD` den Beleg als ungeklärte Herkunft ab."""
    await db.execute(
        """
        INSERT INTO belegtransaktion
          (id, type, customer_id, date, year, brutto, netto, ust_amount, ust_rate,
           source, tax_rate_id, needs_review, is_cancelled, billing_land,
           shipment_origin_state)
        VALUES (?, 'income', ?, ?, ?, ?, ?, ?, ?, 'woocommerce', ?, ?, ?, ?, ?)
        """,
        (bid, kunde, datum, int(datum[:4]), brutto, netto, ust, satz, rate, review, storniert,
         beleg_land, herkunft_zustand),
    )
    await db.commit()


async def _pruefe_deckung(db: aiosqlite.Connection, window=None) -> tuple[dict, list[dict]]:
    """Kernprüfung: Aggregat und Liste beschreiben dieselbe Menge."""
    aggregat = await fetch_ausgang_luecke(db, window)
    belege = await fetch_ausgang_luecke_belege(db, window)

    assert len(belege) == aggregat['aktuell']['count'], (
        f"Liste hat {len(belege)} Zeilen, Aggregat zählt {aggregat['aktuell']['count']}")

    je_bucket: dict[str, list[dict]] = {}
    for beleg in belege:
        je_bucket.setdefault(beleg['bucket'], []).append(beleg)

    for muster in aggregat['aktuell']['by_muster']:
        zeilen = je_bucket.get(muster['key'], [])
        assert len(zeilen) == muster['count'], f"Bucket {muster['key']}: Anzahl weicht ab"
        netto = round(sum(z['netto'] or 0.0 for z in zeilen), 2)
        assert abs(netto - muster['netto']) < 0.005, f"Bucket {muster['key']}: Netto weicht ab"
    return aggregat, belege


@pytest.mark.asyncio
async def test_liste_und_aggregat_beschreiben_dieselbe_menge():
    db = await _db()
    await _beleg(db, 'b-de', kunde='c-de')
    await _beleg(db, 'b-at', kunde='c-at-b2b', satz=0.20, ust=20.0)
    await _beleg(db, 'b-ch', kunde='c-ch', satz=0.0, ust=0.0)
    await _beleg(db, 'b-ohne-land', kunde=None)
    aggregat, belege = await _pruefe_deckung(db)
    assert aggregat['aktuell']['count'] == 4
    assert {b['bucket'] for b in belege} == {'de_regelsatz', 'eu', 'drittland', 'land_fehlt'}
    await db.close()


@pytest.mark.asyncio
async def test_ein_klassifizierter_beleg_steht_in_keiner_der_beiden_sichten():
    db = await _db()
    await _beleg(db, 'b-offen')
    await _beleg(db, 'b-fertig', rate='de19')
    _, belege = await _pruefe_deckung(db)
    assert [b['id'] for b in belege] == ['b-offen']
    await db.close()


@pytest.mark.asyncio
async def test_ein_beleg_im_at_ledger_ist_keine_deutsche_luecke():
    """⛔ `NOT EXISTS (output-vat_entry)` ist der Grund, warum AT-Fälle hier fehlen.

    Sie sind zugeordnet, nur nicht deutsch. Zählte die Liste sie mit, forderte sie Arbeit an
    einem Beleg an, der längst in einem anderen Ledger geführt wird.
    """
    db = await _db()
    await _beleg(db, 'b-at-ledger', kunde='c-at', satz=0.20, ust=20.0)
    await db.execute(
        "INSERT INTO vat_entry (id, belegtransaktion_id, role, jurisdiction, kennzahl)"
        " VALUES ('v1', 'b-at-ledger', 'output', 'AT', '022')")
    await db.commit()
    _, belege = await _pruefe_deckung(db)
    assert belege == []
    await db.close()


@pytest.mark.asyncio
async def test_ein_stornierter_beleg_steht_in_keiner_der_beiden_sichten():
    db = await _db()
    await _beleg(db, 'b-storno', storniert=1)
    _, belege = await _pruefe_deckung(db)
    assert belege == []
    await db.close()


@pytest.mark.asyncio
async def test_eu_b2c_ohne_ust_idnr_und_ohne_ust_zaehlt_in_keiner_sicht():
    """Diese Gruppe untererfasst die deutsche Ausgangs-USt nicht.

    Das Aggregat filtert sie bewusst heraus; die Liste muss das genauso tun, sonst zeigte sie
    Belege, die die Zahl nicht kennt. Aggregat und Liste müssen dieselben Filter nutzen.
    """
    db = await _db()
    await _beleg(db, 'b-eu-b2c', kunde='c-at', satz=0.0, ust=0.0)
    _, belege = await _pruefe_deckung(db)
    assert belege == []
    await db.close()


@pytest.mark.asyncio
async def test_ein_beleg_vor_der_regime_grenze_ist_historisch_und_nicht_in_der_liste():
    """Vor 2021 gibt es keine hinterlegten Sätze - das ist kein Rückstand, sondern ein
    abgeschlossenes Regime. Die Liste zeigt nur die aktuelle Lücke."""
    db = await _db()
    await _beleg(db, 'b-alt', datum='2019-03-01')
    await _beleg(db, 'b-neu', datum='2026-03-01')
    aggregat, belege = await _pruefe_deckung(db)
    assert aggregat['historisch']['count'] == 1
    assert [b['id'] for b in belege] == ['b-neu']
    await db.close()


@pytest.mark.asyncio
async def test_die_abgestimmten_jahre_sind_am_beleg_markiert():
    """⛔ Die Markierung kommt aus FIBU_ABGESTIMMTE_JAHRE, nicht aus einer zweiten Jahresliste.

    Ohne sie könnte die Seite nicht zwischen "offen und bearbeitbar" und "offen, aber gegen
    Konto 240 abgestimmt" unterscheiden - und würde 174.345 Euro als abzuarbeitende Arbeit
    ausweisen, die niemand anfassen darf.
    """
    db = await _db()
    await _beleg(db, 'b-2023', datum='2023-06-01')
    await _beleg(db, 'b-2026', datum='2026-06-01')
    _, belege = await _pruefe_deckung(db)
    markiert = {b['id']: b['fibu_abgestimmt'] for b in belege}
    assert markiert == {'b-2023': True, 'b-2026': False}
    await db.close()


@pytest.mark.asyncio
async def test_ein_pruefmarker_wird_am_beleg_durchgereicht():
    db = await _db()
    await _beleg(db, 'b-review', review=1)
    _, belege = await _pruefe_deckung(db)
    assert belege[0]['zur_pruefung'] is True
    await db.close()


@pytest.mark.asyncio
async def test_ein_beleg_ohne_netto_erscheint_als_eigene_lage():
    """Ihn mit netto 0 in die Muster zu mischen liesse die Lücke kleiner aussehen."""
    db = await _db()
    await _beleg(db, 'b-ohne-netto', netto=None, brutto=250.0, ust=0.0, satz=None)
    aggregat, belege = await _pruefe_deckung(db)
    assert aggregat['aktuell']['betrag_unbekannt']['count'] == 1
    assert [b['bucket'] for b in belege] == ['betrag_unbekannt']
    assert belege[0]['netto'] is None
    assert belege[0]['brutto'] == 250.0
    await db.close()


@pytest.mark.asyncio
async def test_das_periodenfenster_wirkt_auf_beide_sichten_gleich():
    db = await _db()
    await _beleg(db, 'b-mai', datum='2026-05-04')
    await _beleg(db, 'b-juni', datum='2026-06-04')
    _, belege = await _pruefe_deckung(db, ('2026-06-01', '2026-06-30'))
    assert [b['id'] for b in belege] == ['b-juni']
    await db.close()


@pytest.mark.asyncio
async def test_die_belegliste_rundet_nicht_je_zeile():
    """⛔ Sonst weicht ihre Summe von der des Aggregats ab.

    `fetch_ausgang_luecke` summiert die Rohwerte je Bucket und rundet danach. Rundete die
    Liste je Beleg, ergäben zwei Netto-Werte von 0,004 dort 0,00 und hier 0,01 - dieselben
    Zeilen, verschiedene Summen (Codex-Review 26.08.2026, P2).
    """
    db = await _db()
    await _beleg(db, 'b1', netto=0.004, brutto=0.004, ust=0.0, satz=0.19)
    await _beleg(db, 'b2', netto=0.004, brutto=0.004, ust=0.0, satz=0.19)
    aggregat, belege = await _pruefe_deckung(db)
    # Die Rohwerte kommen unverändert an ...
    assert [b['netto'] for b in belege] == [0.004, 0.004]
    # ... und die Summe stimmt mit der des Aggregats überein.
    muster = {m['key']: m['netto'] for m in aggregat['aktuell']['by_muster']}
    assert muster['de_regelsatz'] == 0.01
    assert round(sum(b['netto'] for b in belege), 2) == 0.01
    await db.close()


@pytest.mark.asyncio
async def test_kein_bucket_label_behauptet_etwas_ungeprueftes():
    """⛔ Die Regel statt der Instanz.

    Der CASE ordnet ausschliesslich nach Land und Steuersatz ein. Drei der sechs Labels haben
    darüber hinaus etwas behauptet - eine ausgewiesene USt im Drittland-Bucket, einen
    abweichenden OSS-Satz im EU-Bucket, Unzuordenbarkeit bei fehlendem Kundenland -, und
    keines davon prüft der SQL-Pfad. Bis zu diesem Slice stand das nur im Aggregat, seither an
    jedem einzelnen Beleg (Codex-Review 26.08.2026, Runden 7 und 8).

    Dieser Test prüft die Regel, nicht die drei Instanzen: kein Label darf eine Tatsache
    behaupten, die die Einordnung nicht hergibt.
    """
    from app.repositories.tax_report_repo import (
        _AUSGANG_LUECKE_LABELS,
        _AUSGANG_LUECKE_LABELS_ERGAENZUNG,
    )

    verboten = (
        'ausgewiesener ust',      # der Bucket kennt den USt-Betrag nicht
        'weicht ab',              # kein Satz wird mit einem Sollwert verglichen
        'nicht zuordenbar',       # ein Belegland kann trotzdem vorliegen
    )
    alle = {**_AUSGANG_LUECKE_LABELS, **_AUSGANG_LUECKE_LABELS_ERGAENZUNG}
    for bucket, label in alle.items():
        for phrase in verboten:
            assert phrase not in label.lower(), (
                f'Label von {bucket} behauptet "{phrase}", was die Einordnung nicht prüft: '
                f'{label}')
