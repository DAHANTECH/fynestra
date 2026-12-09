"""Dual-VAT Ledger mit sendungsbezogener AT-Ausgangsseite ab Q3/2026."""
from __future__ import annotations

EU_NON_AT_DE = (
    'BE', 'BG', 'HR', 'CY', 'CZ', 'DK', 'EE', 'FI', 'FR', 'GR', 'HU', 'IE', 'IT',
    'LV', 'LT', 'LU', 'MT', 'NL', 'PL', 'PT', 'RO', 'SK', 'SI', 'ES', 'SE',
)


def classify_vat_fall(land: str | None, shipment_origin: str | None) -> int | None:
    """Versandherkunft AT und Lieferland: OSS (1), Inland (2), DE (3), Ausfuhr (4).
    None = kein AT-stammender Sonderfall (bestehende DE-Logik bleibt zustaendig)."""
    if shipment_origin != 'AT':
        return None
    c = (land or '').strip().upper()
    if c == 'AT':
        return 2
    if c == 'DE':
        return 3
    if c in EU_NON_AT_DE:
        return 1
    if len(c) == 2 and c.isascii() and c.isalpha():
        return 4  # Ausfuhr ab Österreich
    return None


from decimal import Decimal, ROUND_HALF_UP

_AT_RATE = Decimal('0.20')
_DE_RATE = Decimal('0.19')


def _round2(d: Decimal) -> float:
    return float(d.quantize(Decimal('0.01'), ROUND_HALF_UP))


def _quarter(month: int) -> int:
    return (month - 1) // 3 + 1


def build_output_entries(beleg_id: str, land: str | None, shipment_origin: str | None,
                         netto: float, ziel_land: str | None,
                         year: int, quarter_month: int,
                         oss_rate: float | None = None) -> list[dict]:
    """Liefert die Ausgangs-vat_entry-Dicts (0 oder 1 in Stufe 1, Beleg-Ebene)."""
    fall = classify_vat_fall(land, shipment_origin)
    if fall is None:
        return []
    netto_d = Decimal(str(netto))
    q = _quarter(quarter_month)
    if fall == 4:
        return [dict(beleg_id=beleg_id, jurisdiction='AT', kennzahl='011',
                     bemessung=_round2(netto_d), steuer=0.0, role='output', fall=4,
                     period_year=year, period_quarter=q)]
    if fall == 2:
        return [dict(beleg_id=beleg_id, jurisdiction='AT', kennzahl='022',
                     bemessung=_round2(netto_d), steuer=_round2(netto_d * _AT_RATE),
                     role='output', fall=2, period_year=year, period_quarter=q)]
    if fall == 3:
        return [dict(beleg_id=beleg_id, jurisdiction='DE', kennzahl='81',
                     bemessung=_round2(netto_d), steuer=_round2(netto_d * _DE_RATE),
                     role='output', fall=3, period_year=year, period_quarter=q)]
    # fall == 1: OSS, Zielland-Satz aus tax_rate (vom Aufrufer gereicht). Fehlt der Satz
    # (kein Seed fuer das Land), bleibt steuer=0.0 statt zu raten.
    kz = (ziel_land or land or '').strip().upper()
    steuer = _round2(netto_d * Decimal(str(oss_rate))) if oss_rate is not None else 0.0
    return [dict(beleg_id=beleg_id, jurisdiction='OSS', kennzahl=kz,
                 bemessung=_round2(netto_d), steuer=steuer,
                 role='output', fall=1, period_year=year, period_quarter=q)]


import aiosqlite

from app.repositories.tax_report_repo import _has_order_snapshot, _has_position_table, income_realisierungs_filter
from app.services.woocommerce_shipment_origin import AT_SENDUNG_AB, sendungsbezug_gilt


def _oss_rate_for(oss_by_country: dict, land: str | None, date: str | None) -> float | None:
    """Liefert den OSS-Satz, der am Beleg-Datum gueltig war (valid_from <= date <= valid_to),
    sonst None. Reine Funktion, datumsgenaues Matching je Beleg statt 'heutiger Satz fuer alles'."""
    if not land or not date:
        return None
    for valid_from, valid_to, rate in oss_by_country.get(land, []):
        if (valid_from is None or valid_from <= date) and (valid_to is None or date <= valid_to):
            return rate
    return None


async def rebuild_vat_entries(db: aiosqlite.Connection,
                              only_beleg_id: str | None = None) -> int:
    """Erzeugt die Ausgangs-vat_entry-Zeilen aus income-Belegen neu (delete-and-rebuild,
    idempotent). Nur Belege mit shipment_origin='AT' liefern AT/OSS/Fall-3-Eintraege;
    der Rest bleibt leer (bestehende DE-Logik unberuehrt). Stufe 1: role='output' only.

    Zielland = COALESCE(billing_land, customer.land) - P1-1 (Codex-Review): billing_land
    trägt das Land DER ORDER (aus billing.country beim Sync); Order-Billing hat Vorrang vor
    dem Kundenstamm-Land, dieselbe Präzedenz wie bei shipment_origin (s.
    woocommerce_customer_sync.py). Ohne diesen COALESCE landete ein DE-Kunde mit AT-Order in
    Fall 3 (Kz.81) statt Fall 2 (Kz.022) - 'billing gewinnt' war sonst nur halb umgesetzt.

    Historischer Belegpfad: nutzt denselben Realisierungsfilter wie fetch_belegliste
    (income_realisierungs_filter) - nur bezahlte/completed WooCommerce-Orders liefern einen
    vat_entry-Eintrag. Ohne diesen Filter zählte Kz.022 auch unbezahlte/processing-Orders,
    während die Rechnungsliste (die denselben Filter bereits nutzt) sie ausließ -
    Zusammenfassung und Liste liefen auseinander.

    P1 (Codex-Re-Review, Folgefund): snapshot_fallback_paid=True, weil der reine
    Snapshot-Check ältere/rückwirkend befüllte WooCommerce-Belege OHNE
    customer_order_snapshot-Zeile sonst dauerhaft aus dem Ledger wirft (delete-and-rebuild
    löscht ihren vat_entry und baut ihn nie wieder auf) - Backfill-/Altbestand-Schutz."""
    # Für Belege mit sendungsbezug_gilt erzeugt _rebuild_at_sendungen die AT-Zeilen aus den
    # Warenbewegungen, unabhängig vom Bestellstatus. Der Belegpfad unten gilt für alle Belege
    # und bleibt für die übrigen unverändert.
    db.row_factory = aiosqlite.Row
    realisiert = income_realisierungs_filter(
        await _has_order_snapshot(db), has_positions=await _has_position_table(db),
        snapshot_fallback_paid=True)
    where = f"b.type='income' AND b.is_cancelled=0 AND b.netto IS NOT NULL{realisiert}"
    params: tuple = ()
    if only_beleg_id is not None:
        where += " AND b.id=?"; params = (only_beleg_id,)
        await db.execute("DELETE FROM vat_entry WHERE belegtransaktion_id=? AND role='output'", (only_beleg_id,))
    else:
        await db.execute("DELETE FROM vat_entry WHERE role='output'")
    # ALLE OSS-Sätze mit Gültigkeitsfenster laden und je Beleg den am Beleg-Datum gültigen
    # reichen - so steht die OSS-Steuer (Fall 1) datumsgenau statt 'heutiger Satz für alles'.
    # Belege vor valid_from (z.B. vor OSS-Start 2021-07-01) bekommen None -> ehrlich steuer 0.0.
    oss_rows = await (await db.execute(
        "SELECT country, rate, valid_from, valid_to FROM tax_rate WHERE treatment='oss'")).fetchall()
    oss_by_country: dict[str, list] = {}
    for r in oss_rows:
        if r['country']:
            oss_by_country.setdefault(r['country'], []).append(
                (r['valid_from'], r['valid_to'], r['rate']))
    rows = await (await db.execute(
        f"""SELECT b.id, b.netto, b.year, b.month, b.date,
                   UPPER(TRIM(COALESCE(b.billing_land, c.land))) AS land, b.shipment_origin
            FROM belegtransaktion b LEFT JOIN customer c ON b.customer_id=c.id
            WHERE {where}""", params)).fetchall()
    sendungstabelle = await (await db.execute(
        "SELECT 1 FROM sqlite_master WHERE name='woocommerce_warenbewegung'")).fetchone()
    n = 0
    for r in rows:
        entries = build_output_entries(
            beleg_id=r['id'], land=r['land'], shipment_origin=r['shipment_origin'],
            netto=r['netto'], ziel_land=r['land'], year=r['year'], quarter_month=r['month'],
            oss_rate=_oss_rate_for(oss_by_country, r['land'], r['date']))
        for e in entries:
            # Ausfuhr (Fall 4) kommt nur über eine belegte Sendung, nie aus dem Belegkopf.
            # ⛔ Die Altbuchung der Belegebene bleibt dagegen auch für Belege ab
            # AT_SENDUNG_AB stehen (Platzhalter): Ohne Sendungsdaten sehen die deutschen
            # Auswertungen und Sperren (Ausgangslücke, Belegliste, Sperre `at_ohne_meldung`)
            # dann exakt dasselbe wie vor der Sendungsperiodisierung. Die AT-Berichte lesen
            # diese Zeile für solche Belege nicht (`fetch_at_rechnungsliste`); sobald die
            # Bewegungen eines Belegs Einträge erzeugen, ersetzen sie den Platzhalter.
            if e['jurisdiction'] == 'AT' and e['fall'] == 4:
                continue
            eid = f"ve_{e['beleg_id']}_{e['role']}_{e['jurisdiction']}_{e['kennzahl']}"
            await db.execute(
                """INSERT OR REPLACE INTO vat_entry
                   (id,belegtransaktion_id,position_id,jurisdiction,kennzahl,bemessung,steuer,
                    role,fall,period_year,period_quarter)
                   VALUES(?,?,NULL,?,?,?,?,?,?,?,?)""",
                (eid, e['beleg_id'], e['jurisdiction'], e['kennzahl'], e['bemessung'],
                 e['steuer'], e['role'], e['fall'], e['period_year'], e['period_quarter']))
            n += 1
    if sendungstabelle:
        n += await _rebuild_at_sendungen(db, only_beleg_id)
    await db.commit()
    return n


AT_BERICHTIGUNGSHINWEIS = (
    'Rechnung ohne USt ausgestellt, Berichtigung nötig (österreichische Inlandslieferung; '
    '§ 27 Abs. 4 UStG 1994: Kunde behält USt ein und führt sie ab)'
)


async def _rebuild_at_sendungen(db: aiosqlite.Connection, only_beleg_id: str | None) -> int:
    """Sendungsledger: fakturierte Steuer bleibt erhalten, fehlende USt wird separat Soll.

    Eine offene Bewegung hat keinen Ledger-Eintrag. Insbesondere ersetzt weder
    completed noch das Rechnungsdatum ein fehlendes Versanddatum. Nur Belege, für die
    `sendungsbezug_gilt` zutrifft, folgen der Sendung; alle anderen bleiben beim Altweg.
    """
    sql = """SELECT w.*, b.date AS belegdatum FROM woocommerce_warenbewegung w
             JOIN belegtransaktion b ON b.id=w.belegtransaktion_id
             WHERE b.is_cancelled=0 AND COALESCE(b.needs_review,0)=0 AND w.herkunft='AT'
               AND w.date_sent IS NOT NULL
               AND w.netto_cent IS NOT NULL AND w.steuer_cent IS NOT NULL
               AND w.pruefhinweis=''"""
    params = ()
    if only_beleg_id is not None:
        sql += ' AND b.id=?'
        params = (only_beleg_id,)
    rows = await (await db.execute(sql, params)).fetchall()
    count = 0
    mit_bewegung: set[str] = set()
    for r in rows:
        if not sendungsbezug_gilt(r['belegdatum']):
            continue
        # Ein Versand vor dem Stichtag würde ein bereits gemeldetes Quartal verändern: kein
        # Eintrag, die Bewegung bleibt in der Liste der offenen Sendungen sichtbar.
        if r['date_sent'] < AT_SENDUNG_AB:
            continue
        fall = classify_vat_fall(r['lieferland'], r['herkunft'])
        if fall not in (2, 4):
            continue
        # Fakturierte Ausfuhrsteuer ist ein Klärungsfall, keine stille Steuerbefreiung.
        if fall == 4 and r['steuer_cent'] != 0:
            continue
        soll = Decimal(r['steuer_cent']) / 100
        if fall == 2:
            soll += (Decimal(r['fehlende_ust_netto_cent'] or 0) / 100 * _AT_RATE).quantize(
                Decimal('0.01'), ROUND_HALF_UP)
        await db.execute(
            """INSERT INTO vat_entry
               (id, belegtransaktion_id, position_id, jurisdiction, kennzahl, bemessung,
                steuer, role, fall, period_year, period_quarter)
               VALUES (?, ?, NULL, 'AT', ?, ?, ?, 'output', ?, ?, ?)""",
            ('ve_' + r['id'], r['belegtransaktion_id'], '022' if fall == 2 else '011',
             r['netto_cent'] / 100, float(soll), fall, int(r['date_sent'][:4]),
             _quarter(int(r['date_sent'][5:7]))))
        mit_bewegung.add(r['belegtransaktion_id'])
        count += 1
    # Der Platzhalter der Belegebene (s. rebuild_vat_entries) weicht den Bewegungen.
    for beleg_id in mit_bewegung:
        cur = await db.execute("DELETE FROM vat_entry WHERE id=?", (f've_{beleg_id}_output_AT_022',))
        count -= cur.rowcount
    return count
