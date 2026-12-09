"""Steuer-Klassifikations-Uebersicht (read-only Aggregation ueber belegtransaktion).

Zeigt ehrlich den Fortschritt der tax_rate_id-Zuordnung: was ist klassifiziert
(nach treatment), und was bleibt offen - aufgeschluesselt nach Grund, damit die
Datenluecken sichtbar und bearbeitbar werden. Keine Hochrechnung, keine Schaetzung.

Wichtig: tax_rate_id kodiert die Behandlung eines AUSGANGS-Umsatzes (income).
Vorsteuer (Ausgaben) laeuft ueber category_account_map.ustva_kz (Migration 012),
nicht ueber tax_rate - Ausgaben erscheinen daher unter "offen: Vorsteuer-Pfad".
"""
from __future__ import annotations

from datetime import date, timedelta

import aiosqlite

# ⛔ Die abgestimmten Jahre stehen EINMAL im Herkunfts-Service. Sie hier zu wiederholen
# hiesse, dass eine Jahreszahl an zwei Stellen gepflegt werden muss.
from app.services.woocommerce_shipment_origin import (
    AT_SENDUNG_AB, FIBU_ABGESTIMMTE_JAHRE, sendungsbezug_gilt,
)

# EU-27 ohne DE (OSS-Ziellaender)
EU26 = (
    'AT', 'BE', 'BG', 'HR', 'CY', 'CZ', 'DK', 'EE', 'FI', 'FR', 'GR', 'HU',
    'IE', 'IT', 'LV', 'LT', 'LU', 'MT', 'NL', 'PL', 'PT', 'RO', 'SK', 'SI',
    'ES', 'SE',
)


class PeriodError(ValueError):
    """Ungueltige Periodenangabe (z.B. Quartal 5, Monat 0, oder Quartal UND Monat
    gleichzeitig). Die Route uebersetzt das in HTTP 422."""


def period_window(year: int | None, quarter: int | None = None,
                  month: int | None = None) -> tuple[str, str] | None:
    """Uebersetzt (Jahr, optional Quartal ODER Monat) in ein halb-offenes Datumsfenster
    [von, bis) als ISO-Strings ('YYYY-MM-DD'), passend zum date-Format von belegtransaktion.

    DIE EINE Perioden-Wahrheit: dieses Fenster wird von der Route EINMAL berechnet und
    identisch in alle vier Aggregationen gereicht (kein zweiter Perioden-Code).

    - year None            -> None (kein Filter, all-time = unveraendertes Verhalten)
    - year                 -> ganzes Jahr [YYYY-01-01, (YYYY+1)-01-01)
    - year + quarter (1-4) -> Quartal (Q1=Jan-Mrz, ...)
    - year + month   (1-12)-> Monat [YYYY-MM-01, Folgemonat-01)
    Quartal UND Monat zugleich ist ungueltig (PeriodError). Halb-offen [von, bis), damit
    keine Tagesgrenzen-/Schaltjahr-Arithmetik noetig ist und der Monatswechsel exakt sitzt.
    """
    if year is None:
        return None
    if year < 2000 or year > 2100:
        raise PeriodError(f'Jahr ausserhalb des plausiblen Bereichs: {year}')
    if quarter is not None and month is not None:
        raise PeriodError('Quartal und Monat koennen nicht gleichzeitig gesetzt werden.')

    if quarter is not None:
        if quarter < 1 or quarter > 4:
            raise PeriodError(f'Quartal muss 1-4 sein, war {quarter}')
        start_month = (quarter - 1) * 3 + 1
        von = f'{year:04d}-{start_month:02d}-01'
        end_month = start_month + 3
    elif month is not None:
        if month < 1 or month > 12:
            raise PeriodError(f'Monat muss 1-12 sein, war {month}')
        von = f'{year:04d}-{month:02d}-01'
        end_month = month + 1
    else:
        von = f'{year:04d}-01-01'
        end_month = 13

    if end_month > 12:
        bis = f'{year + 1:04d}-{end_month - 12:02d}-01'
    else:
        bis = f'{year:04d}-{end_month:02d}-01'
    return von, bis


def _period_sql(window: tuple[str, str] | None, col: str = 'b.date') -> tuple[str, tuple]:
    """SQL-Fragment + Parameter fuer das Periodenfenster, einheitlich fuer alle Queries.
    Leeres Fragment bei window=None (all-time). col erlaubt alias-lose Queries (col='date')."""
    if window is None:
        return '', ()
    return f' AND {col} >= ? AND {col} < ?', (window[0], window[1])


async def fetch_tax_classification(db: aiosqlite.Connection,
                                   window: tuple[str, str] | None = None) -> dict:
    db.row_factory = aiosqlite.Row
    eu_ph = ','.join('?' for _ in EU26)
    p_noalias, p_np = _period_sql(window, col='date')   # alias-lose Count-Queries
    p_b, p_bp = _period_sql(window, col='b.date')       # Queries mit Alias b

    # Stornierte Belege (is_cancelled=1, LexOffice voided) gehoeren NICHT in die
    # Steuerbasis - sie werden aus total/classified/open ausgeschlossen und separat
    # transparent ausgewiesen (cancelled), statt still zu verschwinden.
    cancelled = (await (await db.execute(
        'SELECT COUNT(*) AS n FROM belegtransaktion WHERE is_cancelled = 1' + p_noalias, p_np
    )).fetchone())['n']
    total = (await (await db.execute(
        'SELECT COUNT(*) AS n FROM belegtransaktion WHERE is_cancelled = 0' + p_noalias, p_np
    )).fetchone())['n']
    # classified direkt zaehlen (nicht ueber den treatment-JOIN), damit
    # classified + unclassified == total strukturell garantiert ist - unabhaengig
    # davon, ob jede tax_rate_id eine tax_rate-Zeile trifft (FK sichert das zwar).
    classified = (await (await db.execute(
        'SELECT COUNT(*) AS n FROM belegtransaktion WHERE tax_rate_id IS NOT NULL AND is_cancelled = 0'
        + p_noalias, p_np
    )).fetchone())['n']

    # Klassifiziert: nach treatment gruppiert, mit Netto-/USt-Summe + sprechendem Label.
    classified_rows = await (await db.execute(
        """
        SELECT t.treatment AS treatment,
               COUNT(*) AS count,
               COALESCE(SUM(b.netto), 0) AS netto_sum,
               COALESCE(SUM(b.ust_amount), 0) AS ust_sum
        FROM belegtransaktion b
        JOIN tax_rate t ON b.tax_rate_id = t.id
        WHERE b.is_cancelled = 0""" + p_b + """
        GROUP BY t.treatment
        ORDER BY count DESC
        """, p_bp
    )).fetchall()

    treatment_labels = {
        'inland_regelsatz': 'Inland 19 % (Ausgangsumsatz, KZ 81)',
        'inland_ermaessigt': 'Inland 7 % (Ausgangsumsatz, KZ 86)',
        'oss': 'OSS EU-B2C (separate OSS-Meldung via BZSt, keine deutsche UStVA-Steuer)',
        'steuerfrei': 'Steuerfrei (Ausfuhr KZ 43 / i.g. Lieferung KZ 41)',
        'reverse_charge_13b': 'Reverse Charge § 13b',
        'innergem_erwerb': 'Innergemeinschaftlicher Erwerb',
    }
    by_treatment = [
        {
            'treatment': r['treatment'],
            'label': treatment_labels.get(r['treatment'], r['treatment']),
            'count': r['count'],
            'netto_sum': round(r['netto_sum'], 2),
            'ust_sum': round(r['ust_sum'], 2),
        }
        for r in classified_rows
    ]

    # Offen: disjunkte Gruende per CASE. Es sind PRIORITAETS-Buckets (erster zutreffender
    # Zweig gewinnt) - lexoffice-blind wird bewusst zuerst geprueft, weil "keine Steuerdaten"
    # der dominante strukturelle Grund ist und andere Gruende ueberlagert. ELSE faengt den
    # Rest, daher disjunkt UND vollstaendig (Summe == unclassified). Land normalisiert
    # (UPPER/TRIM) gegen Format-Rauschen; "Land fehlt" getrennt von echtem Drittland.
    open_rows = await (await db.execute(
        f"""
        SELECT bucket, COUNT(*) AS count FROM (
            SELECT CASE
                WHEN b.source = 'lexoffice'                       THEN 'lexoffice_blind'
                WHEN b.type = 'expense'                           THEN 'vorsteuer_pfad'
                WHEN b.type = 'sonstige'                          THEN 'typ_unklar'
                WHEN b.type = 'income' AND (c.id IS NULL
                     OR NULLIF(TRIM(c.land), '') IS NULL)         THEN 'income_land_fehlt'
                WHEN b.type = 'income'
                     AND UPPER(TRIM(c.land)) <> 'DE'
                     AND UPPER(TRIM(c.land)) NOT IN ({eu_ph})     THEN 'drittland'
                ELSE 'klaerung_offen'
            END AS bucket
            FROM belegtransaktion b
            LEFT JOIN customer c ON b.customer_id = c.id
            WHERE b.tax_rate_id IS NULL AND b.is_cancelled = 0""" + p_b + """
        )
        GROUP BY bucket
        """,
        (*EU26, *p_bp),
    )).fetchall()

    open_labels = {
        'lexoffice_blind': 'lexoffice-Belege ohne Steuerdaten (nur Brutto)',
        'vorsteuer_pfad': 'Ausgaben - Vorsteuer laeuft ueber Konto-Mapping',
        'typ_unklar': 'Belegtyp noch unklar (vision/sonstige)',
        'income_land_fehlt': 'Einnahmen ohne Kunden-Land (nicht zuordenbar)',
        'drittland': 'Drittland-Umsaetze offen (Steuer ausgewiesen / keine Warenposition / vor Zeitraum)',
        'klaerung_offen': 'Fachliche Klaerung offen (EU-B2B, abw. Satz, 0 %)',
    }
    by_open_reason = [
        {'key': r['bucket'], 'label': open_labels.get(r['bucket'], r['bucket']), 'count': r['count']}
        for r in open_rows
    ]
    by_open_reason.sort(key=lambda x: x['count'], reverse=True)
    unclassified = sum(r['count'] for r in open_rows)

    return {
        'total': total,
        'classified': classified,
        'unclassified': unclassified,
        'cancelled': cancelled,
        'coverage_pct': round(100 * classified / total, 1) if total else 0.0,
        'by_treatment': by_treatment,
        'by_open_reason': by_open_reason,
    }


# Belegquellen mit gebuchter deutscher Umsatzsteuer aus Eingangsrechnungen.
# Der Vorsteuerabzug folgt dem Rechnungsdatum, nicht dem Zahlungsdatum.
# Beide Importquellen können unterschiedliche Belege enthalten; keine ersetzt die andere.
# Geparste und manuelle Werte ohne Belegautorität werden gesondert als unbestimmt gezählt.
VORSTEUER_BELEG_QUELLEN = ('lexoffice', 'datev_import', 'beleg_import')
_VORSTEUER_QUELLE_SQL = "b.source IN ('lexoffice', 'datev_import', 'beleg_import')"


def _ist_vorsteuer_quelle(source: object) -> bool:
    """Spiegel zu _VORSTEUER_QUELLE_SQL für die Python-Auswertung der Belegliste."""
    return source in VORSTEUER_BELEG_QUELLEN


def _land_ist_ausland(land: object) -> bool:
    """Ausländische USt ist keine abziehbare deutsche Vorsteuer.

    Ein LEERES Lieferantenland ist aber keine Auslandsaussage, sondern eine Lücke im
    Lieferantenstamm. Der Beleg trägt trotzdem gebuchte deutsche USt und bleibt abziehbar;
    die Unsicherheit wird gesondert als "nicht bestimmt" ausgewiesen, statt den Abzug
    stillschweigend zu streichen.
    """
    return (land or '').strip().upper() not in ('', 'DE')


async def fetch_unklassifizierte_ausgangsumsaetze(db: aiosqlite.Connection,
                                                  window: tuple[str, str] | None = None) -> dict:
    """Ausgangsumsätze ohne steuerliche Klassifizierung - DIE EINE Definition.

    Ein Ausgangsumsatz ist steuerlich relevant und damit klärungsbedürftig, wenn er
    Umsatzsteuer ausweist, in ein EU-Land ausser Deutschland geht ODER mit Netto ungleich 0
    in ein Drittland beziehungsweise an ein leeres Rechnungsland geht. Die zweite und dritte
    Bedingung sind nötig, weil genau der gefährliche Fall keine Steuer trägt: eine Lieferung
    nach Polen mit 0,00 EUR kann eine steuerfreie ig. Lieferung sein oder eine im Shop
    vergessene OSS-Steuer; eine Ausfuhr in die Schweiz ohne Klassifizierung fehlt mit ihrer
    Bemessung in KZ 43 (etwa eine Ausfuhr in die Schweiz, die Sperre stand trotzdem auf 0). Ohne
    Entscheidung ist beides nicht bestimmt. Nullbeträge ohne Land bleiben draussen, sie
    können in keiner Meldung fehlen.

    Umsätze mit österreichischer Warenherkunft zählen hier nur, wenn der AT-Ledger sie nicht
    führt. Sonst gehören sie in die österreichische UVA (Reihengeschäft), nicht in die
    deutsche Meldung, und würden das deutsche Paket auf einem Vorgang blockieren, der es nichts
    angeht. Ohne Ledgerzeile (Lieferung ab Österreich ins Drittland oder ohne Zielland) fallen
    sie dagegen aus beiden Meldungen und sind nicht bestimmt (Teilmenge 'at_ohne_meldung').

    Ebenfalls nicht bestimmt, auch wenn klassifiziert: ein WooCommerce-Umsatz ab 2026, dessen
    gespeichertes Zielland vom Lieferland der Bestellung im Shop abweicht (Teilmenge
    'zielland_abweichung'). Die Einordnung beruht dann auf einer anderen Lieferung.

    'count'/'brutto' umfassen alle Fälle (Sperre). 'eu_*' ist die OSS-Teilmenge,
    'drittland_*' die Umsätze ins Drittland oder ohne Land, die OHNE ausgewiesene USt nur
    über die dritte Bedingung zählen - Drittland mit USt steckt wie bisher nur in 'count'.
    Beide beziehen sich nur auf die nicht klassifizierten Umsätze ohne AT-Herkunft.

    Gemessen wird auf derselben Grundgesamtheit wie die Kennzahlen selbst: nur REALISIERTE
    Ausgangsumsätze (income_realisierungs_filter). Sonst mischt die Sektion oben realisierte
    und unten alle Umsätze.
    """
    db.row_factory = aiosqlite.Row
    p_b, p_bp = _period_sql(window, col='b.date')
    realisiert = income_realisierungs_filter(
        await _has_order_snapshot(db), has_positions=await _has_position_table(db))
    eu_liste = ', '.join("'" + land + "'" for land in EU26)

    zeilen = await (await db.execute(
        """SELECT b.id AS id, UPPER(TRIM(COALESCE(b.billing_land, ''))) AS land,
                  COALESCE(b.brutto, 0) AS brutto, COALESCE(b.netto, 0) AS netto,
                  COALESCE(b.ust_amount, 0) AS ust
             FROM belegtransaktion b
            WHERE b.is_cancelled = 0 AND b.type = 'income' AND b.tax_rate_id IS NULL
              AND (COALESCE(b.ust_amount, 0) <> 0
                   OR UPPER(TRIM(COALESCE(b.billing_land, ''))) IN (""" + eu_liste + """)
                   OR (UPPER(TRIM(COALESCE(b.billing_land, ''))) NOT IN ('DE', """ + eu_liste + """)
                       AND COALESCE(b.netto, 0) <> 0))
              AND COALESCE(b.shipment_origin, '') <> 'AT'""" + realisiert + p_b, p_bp
    )).fetchall()

    # ⛔ Österreichische Warenherkunft ohne Meldungsweg. Der Ausschluss oben ist nur richtig,
    # solange der AT-Ledger den Umsatz führt (vat_entry, Fall 1 bis 3). Für eine Lieferung ab
    # Österreich ins Drittland (Schweiz) oder ohne Zielland gibt `classify_vat_fall` keinen Fall
    # her, der Ledger bleibt leer, und der Umsatz fiel still aus beiden Meldungen, ohne dass die
    # Sperre anschlug (Plan Versandherkunft, Abschnitt 6). Gemessen wird deshalb die Invariante
    # und keine Länderliste: ein realisierter AT-Umsatz ohne Ausgangszeile im Ledger ist nicht
    # bestimmt, gleich aus welchem Grund sie fehlt.
    # ⛔ Grundgesamtheit ist hier die des Ledgers, nicht die der deutschen Kennzahlen:
    # rebuild_vat_entries realisiert mit Snapshot-Rückfall (bezahlter Beleg ohne Snapshot-Zeile
    # zählt). Mit dem engeren Filter der übrigen Teilmengen fiele ein solcher AT-Beleg ins
    # Drittland wieder still heraus - genau die Lücke, die diese Prüfung schliesst
    # (adversarischer Review P2-1, P1). Umgekehrt zählt nichts, was der Ledger nicht selbst als
    # realisiert führen würde.
    realisiert_ledger = income_realisierungs_filter(
        await _has_order_snapshot(db), has_positions=await _has_position_table(db),
        snapshot_fallback_paid=True)
    at_ohne_meldung = await (await db.execute(
        """SELECT b.id AS id, COALESCE(b.brutto, 0) AS brutto, COALESCE(b.netto, 0) AS netto
             FROM belegtransaktion b
            WHERE b.is_cancelled = 0 AND b.type = 'income' AND b.shipment_origin = 'AT'
              AND COALESCE(b.netto, 0) <> 0
              AND NOT EXISTS (SELECT 1 FROM vat_entry v
                               WHERE v.belegtransaktion_id = b.id AND v.role = 'output')"""
        + realisiert_ledger + p_b, p_bp
    )).fetchall()

    # ⛔ Zielland-Abweichung zum Shop, unabhängig von tax_rate_id. Das gespeicherte Zielland
    # trägt die Steuerbehandlung und wird vom Resync bewusst nicht nachgezogen; weicht es vom
    # heutigen Lieferland ab, beruht auch eine vorhandene Klassifizierung auf einer anderen
    # Lieferung (Januar 2026: Lieferung nach Deutschland mit 19 % USt als Ausfuhr in Kz 43, Plan
    # Versandherkunft, Abschnitt 8). Ohne gelesenes Lieferland keine Aussage. Erst ab 2026, wie
    # `_HERKUNFT_2026_GUARD`: in 2023 bis 2025 stammt das Zielland aus der Rechnungsadresse und
    # steht meist leer, die Jahre sind gemeldet und gegen die FiBu abgestimmt.
    zielland_abweichung = []
    if await _has_snapshot_lieferland(db):
        zielland_abweichung = await (await db.execute(
            """SELECT b.id AS id, COALESCE(b.brutto, 0) AS brutto, COALESCE(b.netto, 0) AS netto
                 FROM belegtransaktion b
                 JOIN customer_order_snapshot s
                   ON s.source = b.source AND s.external_order_id = b.external_id
                WHERE b.is_cancelled = 0 AND b.type = 'income' AND b.source = 'woocommerce'
                  AND b.date >= '2026-01-01'
                  AND (COALESCE(b.netto, 0) <> 0 OR COALESCE(b.ust_amount, 0) <> 0)
                  AND TRIM(COALESCE(s.lieferland, '')) <> ''
                  AND UPPER(TRIM(COALESCE(b.billing_land, ''))) <> UPPER(TRIM(s.lieferland))"""
            + realisiert + p_b, p_bp
        )).fetchall()

    eu = [z for z in zeilen if z['land'] in EU26]
    drittland = [z for z in zeilen
                 if z['land'] not in EU26 and z['land'] != 'DE' and float(z['ust']) == 0]
    # EU ohne ausgewiesene USt: ig. Lieferung oder OSS ist offen. Eigene Teilmenge, weil
    # diese Umsätze keine USt tragen und nicht in der Ausgangslücke der Einnahmen-Klärung stehen.
    eu_ohne_ust = [z for z in eu if float(z['ust']) == 0]
    drittland_ids = {z['id'] for z in drittland}
    eu_ohne_ust_ids = {z['id'] for z in eu_ohne_ust}
    # Je Umsatz genau eine Teilmenge (disjunkt, zusammen alle gezählten). Die Zielland-Abweichung
    # geht vor, weil jede andere Einordnung dieses Belegs auf dem falschen Zielland beruht.
    teilmenge: dict[str, str] = {}
    betrag: dict = {}
    for z in zielland_abweichung:
        teilmenge[z['id']], betrag[z['id']] = 'zielland_abweichung', z
    for z in at_ohne_meldung:
        if z['id'] not in teilmenge:
            teilmenge[z['id']], betrag[z['id']] = 'at_ohne_meldung', z
    for z in zeilen:
        if z['id'] not in teilmenge:
            teilmenge[z['id']], betrag[z['id']] = (
                'drittland' if z['id'] in drittland_ids
                else 'eu_ohne_ust' if z['id'] in eu_ohne_ust_ids else 'mit_ust'), z
    return {
        # Je Umsatz seine Teilmenge, für die Sperrgründe.
        'belege': [
            {'id': beleg_id, 'netto': float(betrag[beleg_id]['netto']), 'teilmenge': art}
            for beleg_id, art in teilmenge.items()
        ],
        'count': len(teilmenge),
        'brutto': round(sum(float(z['brutto']) for z in betrag.values()), 2),
        'eu_count': len(eu),
        'eu_brutto': round(sum(float(z['brutto']) for z in eu), 2),
        'drittland_count': len(drittland),
        'drittland_netto': round(sum(float(z['netto']) for z in drittland), 2),
    }


# SQL-Spiegel von _land_ist_ausland (negiert): Inland oder Land unbekannt.
_LAND_INLAND_ODER_UNBEKANNT_SQL = "UPPER(TRIM(COALESCE(v.land, ''))) IN ('', 'DE')"
_LAND_AUSLAND_SQL = "UPPER(TRIM(COALESCE(v.land, ''))) NOT IN ('', 'DE')"


async def fetch_vorsteuer_kz66(db: aiosqlite.Connection,
                               window: tuple[str, str] | None = None) -> dict:
    """Abziehbare Vorsteuer (UStVA-Kennziffer 66) aus den vorhandenen, belastbaren Daten.

    Zwei Quellen, beide biz_share-gewichtet (Vorsteuer nur auf den betrieblichen Anteil,
    biz_share=0 = privat = kein Abzug) und ohne stornierte Belege:
      1. Inländische Vorsteuer (KZ 66): Eingangsrechnungen aus VORSTEUER_BELEG_QUELLEN
         (DATEV-Belegexport), ust_amount<>0, Lieferant im Inland ODER ohne belegtes Land.
         ust_amount ist der auf der Rechnung gebuchte Steuerbetrag, keine Schätzung.
      2. Reverse-Charge §13b (KZ 67): gleichzeitiger Vorsteuerabzug der klassifizierten §13b-Belege
         (tax_rate.ustva_kz_vorsteuer='67'). Diese sind netto gebucht (ust_amount=0), der
         abziehbare Betrag ist netto * Satz. Getrennt von KZ 66 ausgewiesen (ELSTER-konform);
         beide gehen in die Gesamt-Vorsteuer/Zahllast ein.

    Bewusst NICHT in KZ 66: ausländische Lieferanten mit gebuchter "deutscher" USt
    (ust_amount<>0, Land gesetzt und ungleich DE). Ein LEERES Land ist keine Auslandsaussage,
    sondern eine Lücke im Lieferantenstamm - solche Belege bleiben abziehbar und werden als
    land_unbekannt gesondert beziffert ("nicht bestimmt"). Echte auslaendische USt ist keine abziehbare deutsche Vorsteuer
    - das sind Datenausreisser/Klaerungsfaelle (z.B. ein CH-Beleg mit grossem ust_amount).
    Sie werden separat und transparent als review_auslands_ust ausgewiesen, nie stillschweigend
    eingerechnet. Keine Hochrechnung, kein Schaetzwert.

    Vorzeichen: ust_amount<>0 (nicht >0), damit eine als negative Ausgabe importierte
    Gutschrift/Korrektur die Vorsteuer MINDERT statt stillschweigend durchzufallen.

    Kategorie-Abgrenzung: explizit als privat gemappte Kategorien (category_account_map mit
    ustva_kz IS NULL) werden ausgeschlossen; unkategorisierte Belege bleiben drin (Abwesenheit
    eines Mappings != privat). Eine kategorie-genaue Vorsteuer-Abgrenzung (teil-/nicht
    abziehbare Kategorien, z.B. Bewirtung) ist erst mit dem Konto-Mapping moeglich - bis dahin
    ist KZ 66 die biz_share-gewichtete Vorsteuer betrieblich genutzter Eingangsrechnungen.
    """
    db.row_factory = aiosqlite.Row
    p_b, p_bp = _period_sql(window, col='b.date')

    inland = await (await db.execute(
        """SELECT COUNT(*) AS cnt, COALESCE(SUM(b.ust_amount * v.biz_share), 0) AS vst,
                  COUNT(CASE WHEN TRIM(COALESCE(v.land, '')) = '' THEN 1 END) AS cnt_land_unbekannt,
                  COALESCE(SUM(CASE WHEN TRIM(COALESCE(v.land, '')) = ''
                                    THEN b.ust_amount * v.biz_share END), 0) AS vst_land_unbekannt
           FROM belegtransaktion b JOIN vendor v ON b.vendor_id = v.id
           LEFT JOIN category_account_map cam
                  ON cam.category_id = v.category_id AND cam.is_default = 1
           WHERE b.is_cancelled = 0 AND """ + _VORSTEUER_QUELLE_SQL + """ AND b.type = 'expense'
             AND b.ust_amount <> 0 AND v.biz_share > 0
             AND """ + _LAND_INLAND_ODER_UNBEKANNT_SQL + """
             -- ⛔ Ein Beleg mit gebuchter USt UND §13b-Satz liefe sonst in beide Töpfe und
             -- würde doppelt abgezogen. §13b hat Vorrang, der Betrag steht dann in KZ 67.
             AND NOT EXISTS (SELECT 1 FROM tax_rate t13
                              WHERE t13.id = b.tax_rate_id AND t13.ustva_kz_vorsteuer = '67')
             AND (cam.category_id IS NULL OR cam.ustva_kz IS NOT NULL)""" + p_b, p_bp
    )).fetchone()

    # Prüfvorbehalt: dieselbe Grundgesamtheit wie 'inland' (Vorsteuerquelle, biz_share>0,
    # kein §13b, keine Privat-Kategorie), zusätzlich needs_review=1. Bewusst NUR gesetztes
    # Inland (Land = DE): ein ausländischer Beleg mit needs_review=1 zählt bereits als
    # review_auslands_ust, ein Beleg mit leerem Land bereits als land_unbekannt - eine
    # Position trägt genau einen Klärungszustand, sonst würde sie doppelt in offen +
    # nicht_bestimmt einzahlen.
    prüfvorbehalt = await (await db.execute(
        """SELECT COUNT(*) AS cnt, COALESCE(SUM(b.ust_amount * v.biz_share), 0) AS vst
           FROM belegtransaktion b JOIN vendor v ON b.vendor_id = v.id
           LEFT JOIN category_account_map cam
                  ON cam.category_id = v.category_id AND cam.is_default = 1
           WHERE b.is_cancelled = 0 AND """ + _VORSTEUER_QUELLE_SQL + """ AND b.type = 'expense'
             AND b.ust_amount <> 0 AND v.biz_share > 0
             AND UPPER(TRIM(COALESCE(v.land, ''))) = 'DE'
             AND COALESCE(b.needs_review, 0) = 1
             AND NOT EXISTS (SELECT 1 FROM tax_rate t13
                              WHERE t13.id = b.tax_rate_id AND t13.ustva_kz_vorsteuer = '67')
             AND (cam.category_id IS NULL OR cam.ustva_kz IS NOT NULL)""" + p_b, p_bp
    )).fetchone()

    # Prüfvorbehalt auf § 13b-Zeilen: sie tragen die Steuerschuld in KZ 46/47 bzw. 84/85
    # (voll, auch bei privater Nutzung) und den Abzug in KZ 67 (biz_share-gewichtet). Gezählt
    # wird deshalb jede nicht stornierte § 13b-Zeile mit needs_review=1, auch mit biz_share 0 -
    # dieselbe Grundgesamtheit wie die Steuerschuld in fetch_ustva_kennzahlen (LEFT JOIN
    # vendor). Bemessung und Steuerschuld voll, abziehbare Vorsteuer getrennt. Disjunkt zum
    # Inlands-Prüfvorbehalt oben, der § 13b-Zeilen ausschliesst - keine Doppelzählung.
    prüfvorbehalt_13b = await (await db.execute(
        """SELECT COUNT(*) AS cnt, COALESCE(SUM(b.netto), 0) AS bemessung,
                  COALESCE(SUM(b.netto * t.rate), 0) AS steuer,
                  COALESCE(SUM(b.netto * t.rate * COALESCE(v.biz_share, 0)), 0) AS vst
           FROM belegtransaktion b
           JOIN tax_rate t ON b.tax_rate_id = t.id
           LEFT JOIN vendor v ON b.vendor_id = v.id
           WHERE b.is_cancelled = 0 AND t.ustva_kz_vorsteuer = '67'
             AND COALESCE(b.needs_review, 0) = 1""" + p_b, p_bp
    )).fetchone()

    rc = await (await db.execute(
        """SELECT COUNT(*) AS cnt, COALESCE(SUM(b.netto * t.rate * v.biz_share), 0) AS vst
           FROM belegtransaktion b
           JOIN vendor v ON b.vendor_id = v.id
           JOIN tax_rate t ON b.tax_rate_id = t.id
           WHERE b.is_cancelled = 0 AND v.biz_share > 0 AND t.ustva_kz_vorsteuer = '67'""" + p_b, p_bp
    )).fetchone()

    review = await (await db.execute(
        """SELECT COUNT(*) AS cnt, COALESCE(SUM(b.ust_amount), 0) AS ust
           FROM belegtransaktion b JOIN vendor v ON b.vendor_id = v.id
           WHERE b.is_cancelled = 0 AND """ + _VORSTEUER_QUELLE_SQL + """ AND b.type = 'expense'
             AND b.ust_amount <> 0 AND """ + _LAND_AUSLAND_SQL + p_b, p_bp
    )).fetchone()

    # ⛔ USt-tragende Ausgaben aus einer Quelle, die KEINE Vorsteuerquelle ist (vision, manual).
    # Sie fallen aus KZ 66 heraus - das kann richtig sein, ist aber nie belegt. Ohne diese Zahl
    # sieht eine Periode, deren Belege komplett in einer Fremdquelle liegen, wie eine Periode
    # ganz ohne Vorsteuer aus. Genau so entstand die Juli-Null.
    fremd = await (await db.execute(
        """SELECT COUNT(*) AS cnt, COALESCE(SUM(b.ust_amount), 0) AS ust
           FROM belegtransaktion b
           WHERE b.is_cancelled = 0 AND b.type = 'expense' AND b.ust_amount <> 0
             AND NOT (""" + _VORSTEUER_QUELLE_SQL + ')' + p_b, p_bp
    )).fetchone()

    # Dubletten zwischen den Quellen würden die Vorsteuer verdoppeln.
    # Rechnungsnummern können fehlen; deshalb gibt es zwei Erkennungswege.
    #   Weg 1: gleiche Rechnungsnummer, gleicher Betrag und höchstens 31 Tage auseinander.
    #          Ohne Abstand verglich Weg 1 den ganzen Bestand ohne Lieferantenabgleich: zwei
    #          Lieferanten mit Nummer 1001 über 119 EUR im Januar 2025 (LexOffice) und Juli
    #          2026 (DATEV) sperrten beide Monate. Vor der Quellenvereinigung lagen Weg-1-Paare
    #          zwangsläufig im selben Monat, 31 Tage ist also nicht strenger als früher.
    #   Weg 2: mindestens eine Seite ohne Nummer (LexOffice liefert immer eine, DATEV oft
    #          keine - "beide leer" fände nie ein LexOffice/DATEV-Paar), gleicher Lieferant,
    #          gleicher Betrag und höchstens fünf Tage auseinander. Echte Folgerechnungen
    #          desselben Lieferanten dürfen nicht allein wegen gleicher Beträge zusammenfallen.
    # Beide Seiten nur aus VORSTEUER_BELEG_QUELLEN: nur dort droht der Doppelabzug in KZ 66.
    # Eine Vision-Zeile läuft gar nicht in KZ 66 und steht bereits als fremdquelle_ust im Befund.
    # Periode: das Paar zählt, wenn mindestens ein Beleg im Fenster liegt. Sonst verschwände
    # ein Paar über die Monatsgrenze (30.06./01.07.) aus beiden Monaten.
    # Laufzeit: dieses ODER über beide Aliase greift erst nach dem Self-Join. Weil jedes Paar
    # höchstens 31 Tage umspannt, liegen beide Belege im um 31 Tage erweiterten Fenster -
    # dieser Vorfilter je Alias greift vor dem Join und ändert kein Ergebnis. Ohne Fenster
    # (all-time) zählen alle Paare, begrenzt nur durch den Datumsabstand.
    dub_fenster, dub_p = '', ()
    if window:
        # Fensterende ist exklusiv: letzter Tag im Fenster + 31 Tage = Ende + 30 Tage.
        rand_von = (date.fromisoformat(window[0]) - timedelta(days=31)).isoformat()
        rand_bis = (date.fromisoformat(window[1]) + timedelta(days=30)).isoformat()
        dub_fenster = (' AND a.date BETWEEN ? AND ? AND b.date BETWEEN ? AND ?'
                       ' AND ((a.date >= ? AND a.date < ?) OR (b.date >= ? AND b.date < ?))')
        dub_p = (rand_von, rand_bis, rand_von, rand_bis) + p_bp + p_bp
    dublette = await (await db.execute(
        """SELECT COUNT(*) AS cnt
           FROM belegtransaktion a JOIN belegtransaktion b ON a.id < b.id
            AND a.source <> b.source
            AND ROUND(a.brutto, 2) = ROUND(b.brutto, 2)
            AND (
                 (TRIM(COALESCE(a.invoice_number, '')) <> ''
                  AND TRIM(COALESCE(a.invoice_number, ''))
                      = TRIM(COALESCE(b.invoice_number, ''))
                  AND ABS(JULIANDAY(a.date) - JULIANDAY(b.date)) <= 31)
              OR ((TRIM(COALESCE(a.invoice_number, '')) = ''
                   OR TRIM(COALESCE(b.invoice_number, '')) = '')
                  AND a.vendor_id IS NOT NULL AND a.vendor_id = b.vendor_id
                  AND ABS(JULIANDAY(a.date) - JULIANDAY(b.date)) <= 5)
            )
           WHERE a.type = 'expense' AND b.type = 'expense'
             AND a.is_cancelled = 0 AND b.is_cancelled = 0
             AND """ + _VORSTEUER_QUELLE_SQL.replace('b.source', 'a.source') + """
             AND """ + _VORSTEUER_QUELLE_SQL
        + dub_fenster, dub_p
    )).fetchone()

    inland_vst = round(inland['vst'], 2)
    rc_vst = round(rc['vst'], 2)
    return {
        # "nicht bestimmt": trägt USt, kommt aber aus keiner Belegquelle mit Belegautorität.
        'fremdquelle_ust': {
            'count': fremd['cnt'],
            'ust_sum': round(fremd['ust'], 2),
        },
        # "offen": derselbe Beleg scheinbar in zwei Quellen - Doppelabzug-Verdacht.
        'quellen_dublette': {'count': dublette['cnt']},
        # "offen": Beleg ist da, Behandlung steht unter Prüfvorbehalt (needs_review=1).
        'prüfvorbehalt': {
            'count': prüfvorbehalt['cnt'],
            'ust_sum': round(prüfvorbehalt['vst'], 2),
        },
        # "offen": § 13b-Zeile unter Prüfvorbehalt; Bemessung und Steuerschuld voll,
        # abziehbare Vorsteuer (KZ 67) getrennt.
        'prüfvorbehalt_13b': {
            'count': prüfvorbehalt_13b['cnt'],
            'bemessung': round(prüfvorbehalt_13b['bemessung'], 2),
            'steuer': round(prüfvorbehalt_13b['steuer'], 2),
            'vst_sum': round(prüfvorbehalt_13b['vst'], 2),
        },
        'inland': {'count': inland['cnt'], 'vst_sum': inland_vst},
        'reverse_charge_13b': {'count': rc['cnt'], 'vst_sum': rc_vst},
        'review_auslands_ust': {'count': review['cnt'], 'ust_sum': round(review['ust'], 2)},
        # "nicht bestimmt": in kz66_total enthalten, aber ohne Lieferantenland belegt. Eigene
        # Zahl, damit die Unsicherheit sichtbar bleibt und nicht als geklärt durchgeht.
        'land_unbekannt': {
            'count': inland['cnt_land_unbekannt'],
            'vst_sum': round(inland['vst_land_unbekannt'], 2),
        },
        'kz66_total': inland_vst,   # KZ 66: nur Vorsteuer aus inlaendischen Rechnungen
        'kz67_total': rc_vst,       # KZ 67: Vorsteuer aus § 13b-Leistungen (getrennt, ELSTER-konform)
    }


# UStVA-Ausgangsseite: sprechende Labels je tax_rate (mit KZ-Bezug). Fallback auf t.label.
_USTVA_LABELS = {
    'tr-de-19':        'Inland 19 % - Lieferungen/Leistungen (KZ 81)',
    'tr-de-07':        'Inland 7 % - Lieferungen/Leistungen (KZ 86)',
    'tr-de-13b-eu':    '§ 13b EU-Leistung - Steuerschuld (KZ 46/47)',
    'tr-de-13b-sonst': '§ 13b uebrige - Steuerschuld (KZ 84/85)',
    'tr-de-ausfuhr':   'Steuerfreie Ausfuhr Drittland (KZ 43)',
    'tr-de-frei-ig':   'Steuerfreie innergem. Lieferung (KZ 41)',
    'tr-de-igerwerb':  'Innergemeinschaftlicher Erwerb (KZ 89/61)',
}

# treatment -> fachliche Kategorie der Ausgangszeile. Steuert, ob die Steuer in die
# Zahllast eingeht (steuerpflichtig/reverse_charge/igerwerb) oder nur nachrichtlich
# als Bemessung erscheint (steuerfrei). OSS wird separat behandelt (nicht hier).
_TREATMENT_KATEGORIE = {
    'inland_regelsatz': 'steuerpflichtig',
    'inland_ermaessigt': 'steuerpflichtig',
    'reverse_charge_13b': 'reverse_charge',
    'innergem_erwerb': 'igerwerb',
    'steuerfrei': 'steuerfrei',
}


async def _has_order_snapshot(db: aiosqlite.Connection) -> bool:
    """True, wenn customer_order_snapshot existiert (Live-DB). Test-Fixtures ohne die
    Tabelle fallen bewusst auf 'kein WC-Status-Filter' zurueck (kein Schema-Zwang)."""
    return (await (await db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='customer_order_snapshot'"
    )).fetchone()) is not None


async def _has_snapshot_lieferland(db: aiosqlite.Connection) -> bool:
    """True, wenn customer_order_snapshot das Lieferland des Shops führt (Migration 103) -
    sonst keine Zielland-Prüfung (Test-Fixtures ohne die Spalte, kein Schema-Zwang)."""
    if not await _has_order_snapshot(db):
        return False
    spalten = await (await db.execute("PRAGMA table_info(customer_order_snapshot)")).fetchall()
    return any(s[1] == 'lieferland' for s in spalten)


async def _has_position_table(db: aiosqlite.Connection) -> bool:
    """True, wenn belegtransaktion_position existiert - sonst kein Mitgliedschafts-Filter
    (Test-Fixtures ohne Positionstabelle fallen bewusst zurueck, kein Schema-Zwang)."""
    return (await (await db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='belegtransaktion_position'"
    )).fetchone()) is not None


# P1 (Codex-Review, Realisierungsfilter-Regression): der Snapshot-basierte Check greift nur,
# wenn eine customer_order_snapshot-Zeile existiert - ältere/rückwirkend befüllte
# WooCommerce-Belege (vor Migration 036 oder über einen anderen Importpfad) haben nie eine
# Snapshot-Zeile und verloren dadurch beim delete-and-rebuild in rebuild_vat_entries ihren
# vat_entry dauerhaft. Dieser Baustein ("war ehemals bezahlt") ist der gemeinsame Fallback für
# genau diesen Fall UND für fetch_at_ledger_berichtigungen (P2-b): dort spiegelt der Snapshot
# bei stornierten Belegen ohnehin nur den AKTUELLEN (poststornierten) Zustand, nie ob der Beleg
# vor der Stornierung je realisiert war - eine Snapshot-Abfrage wäre dort strukturell nutzlos.
def _paid_without_snapshot_predicate(alias: str = 'b') -> str:
    """SQL-Ausdruck (kein führendes AND) - Realisierungs-Fallback über die Beleg-Wahrheit
    selbst (payment_status='paid'), wenn kein customer_order_snapshot verfügbar/aussagekräftig
    ist. Gemeinsam genutzt von income_realisierungs_filter (P1-Fallback) und
    fetch_at_ledger_berichtigungen (P2-b) - eine Quelle, keine Kopie."""
    return f"{alias}.payment_status = 'paid'"


def income_realisierungs_filter(has_orders: bool, alias: str = 'b', has_positions: bool = False,
                                snapshot_fallback_paid: bool = False) -> str:
    """SQL-Fragment (Tabellen-Alias via ``alias``, Default ``b``) - schränkt income-Belege auf
    REALISIERTE Ausgangsumsätze ein. DIE EINE Wahrheit für 'realisierter Ausgangsumsatz', genutzt
    von fetch_ustva_kennzahlen (Kz81-Bemessung) UND _period_profit_inputs (EÜR-Einnahmenbasis) UND
    der Cockpit-Umsatzsumme (fetch_woocommerce_revenue_summary, Alias ``bt``), damit die Zahlen nicht
    divergieren (zwei Einnahmen-Wahrheiten):
      - WooCommerce nur 'completed' + bezahlt (Monolith/Steuerregel); on-hold/processing/
        refunded zählen nicht. Greift nur, wenn customer_order_snapshot existiert.
      - fälschlich als income getypte Vision-Eingangsrechnungs-Scans (EK) raus - kein Verkauf.
    Stornos (is_cancelled) filtert der Aufrufer separat. Das Fragment ist als zusätzliche
    AND-Bedingung sowohl in eine WHERE-Klausel als auch in einen 'WHEN <alias>.type=''income'''-Zweig
    einsetzbar.

    snapshot_fallback_paid=True (P1, Codex-Review): für Belege OHNE customer_order_snapshot-Zeile
    fällt die Realisierung auf _paid_without_snapshot_predicate zurück, statt sie zu verwerfen -
    Backfill-/Altbestand-Schutz für rebuild_vat_entries. Default False: alle anderen Verbraucher
    (fetch_belegliste/Kz81/EÜR/Cockpit-Umsatzsumme) behalten ihr bisheriges, strengeres
    Verhalten (Snapshot-Zeile zwingend erforderlich)."""
    a = alias
    snapshot_fallback = (f"""
              OR (
                  NOT EXISTS (
                      SELECT 1 FROM customer_order_snapshot o2
                      WHERE o2.external_order_id = {a}.external_id AND o2.source = {a}.source
                  )
                  AND {_paid_without_snapshot_predicate(a)}
              )""" if snapshot_fallback_paid else "")
    wc = (f"""
          AND (
              COALESCE({a}.source, '') <> 'woocommerce'
              OR EXISTS (
                  SELECT 1 FROM customer_order_snapshot o
                  WHERE o.external_order_id = {a}.external_id
                    AND o.source = {a}.source
                    AND LOWER(COALESCE(o.status, '')) = 'completed'
                    AND COALESCE(o.paid, 0) = 1
              ){snapshot_fallback}
          )""" if has_orders else "")
    vision = (f"""
          AND NOT ({a}.type = 'income' AND COALESCE({a}.source, '') = 'vision'
                   AND COALESCE({a}.external_id, '') LIKE '%Eingangsrechnungen%')""")
    # Foerdermitgliedschaft = Fremdgeld (0% USt), kein eigener Umsatz -> raus aus Kz81-Basis + Cockpit.
    # NUR WooCommerce-Mitgliedschaften (dort verkauft) und nur mitgliedschafts-ONLY Orders (Mischorders
    # mit echtem Produkt bleiben voll). Nicht-WooCommerce-Belege bleiben immer unberuehrt - sonst koennte
    # eine manuelle Rechnung mit "Mitglied" faelschlich aus Kz81 fallen (Codex P2). Label spezifisch
    # 'mitgliedschaft'. Greift nur, wenn belegtransaktion_position existiert.
    # product_id IS NOT NULL (Codex-Review, wc-versand-position-Slice): woocommerce_customer_sync
    # legt bei Versand-/Gebührenanteilen ohne eigene line_items-Position eine Residuum-Position mit
    # product_id=NULL an. Ohne diesen Ausschluss würde ein reiner Mitgliedschafts-Beleg allein durch
    # einen Versandanteil (Beschreibung "Versand / sonstige Position", enthält nicht "mitgliedschaft")
    # fälschlich als Misch-Order mit echtem Produkt gelten und voll in Kz81/EÜR einfließen.
    membership = (f"""
          AND (
              COALESCE({a}.source, '') <> 'woocommerce'
              OR EXISTS (SELECT 1 FROM belegtransaktion_position pn
                         WHERE pn.belegtransaktion_id = {a}.id
                           AND pn.product_id IS NOT NULL
                           AND LOWER(COALESCE(pn.description, '')) NOT LIKE '%mitgliedschaft%')
              OR NOT EXISTS (SELECT 1 FROM belegtransaktion_position pm
                             WHERE pm.belegtransaktion_id = {a}.id
                               AND pm.product_id IS NOT NULL
                               AND LOWER(COALESCE(pm.description, '')) LIKE '%mitgliedschaft%')
          )""" if has_positions else "")
    return vision + wc + membership


async def fetch_ustva_kennzahlen(db: aiosqlite.Connection, kz66_total: float,
                                 window: tuple[str, str] | None = None,
                                 kz67_total: float = 0.0) -> dict:
    """UStVA-Ausgangsseite (Umsatzsteuer) + Zahllast, read-only aus den klassifizierten Belegen.

    Aggregiert die Ausgangs-Steuer-Seite nach UStVA-Kennziffern und fuehrt sie mit der bereits
    berechneten Vorsteuer (KZ 66, uebergeben als kz66_total) zur Zahllast zusammen. KEINE
    periodische UStVA: Ohne Zeitfenster wird über alle erfassten Jahre kumuliert,
    passend zur KZ-66-Seite. Nur klassifizierte Belege zählen. Keine Hochrechnung.

    Semantik je Kennziffer:
      - Inland 19 % / 7 % (KZ 81/86): steuerpflichtige Ausgangsumsaetze (income), Bemessung = netto,
        Steuer = netto x Satz (UStVA-konform aus der Bemessung berechnet). Die real gebuchte
        ust_amount wird als Plausibilitaetswert (ust_gebucht) transparent mitgefuehrt.
      - § 13b (KZ 46/47 EU, 84/85 uebrige): Unternehmen SCHULDET die Steuer auf den Leistungsbezug -
        Schuld = netto x Satz VOLL (nicht biz_share-gewichtet). Der gleichzeitige Vorsteuerabzug
        liegt biz_share-gewichtet in KZ 67 (fetch_vorsteuer_kz66 -> kz67_total). Bei voller
        betrieblicher Nutzung (biz_share=1) hebt sich das exakt auf; bei biz_share<1 bleibt der
        private Anteil als Zahllast.
      - i.g. Erwerb (KZ 89/61): analog § 13b - Schuld voll (KZ 89), Vorsteuerabzug biz_share-gewichtet
        (KZ 61). Da KZ 61 NICHT in kz66_total enthalten ist, wird der Abzug hier separat berechnet
        und in die Zahllast einbezogen.
      - steuerfrei (KZ 41 i.g. Lieferung / 43 Ausfuhr): nur Bemessung, keine Steuer, nicht in der Zahllast.
      - OSS (KZ 45): EU-B2C ueber die separate BZSt-OSS-Meldung, NICHT Teil der deutschen UStVA-Zahllast.
        Nur nachrichtlich (Bemessung + USt des Bestimmungslands) ausgewiesen.

    Es werden nur Kennziffern mit tatsaechlich vorhandenen Belegen zurueckgegeben (keine leeren
    Fake-Zeilen). Stornierte Belege (is_cancelled=1) sind ausgeschlossen.
    """
    db.row_factory = aiosqlite.Row
    p_b, p_bp = _period_sql(window, col='b.date')

    # Nur realisierte WooCommerce-Umsaetze zaehlen in Kz81 (Monolith/Steuerberatung: 'completed' +
    # Geldeingang) und keine Vision-EK-Scans - via gemeinsamem income_realisierungs_filter, der
    # dieselbe Realisierungsregel auch der EUeR-Einnahmenbasis (_period_profit_inputs) liefert.
    realisiert = income_realisierungs_filter(await _has_order_snapshot(db), has_positions=await _has_position_table(db))

    rows = await (await db.execute(
        """
        SELECT t.id AS id, t.treatment AS treatment, t.rate AS rate,
               t.country AS country,
               t.ustva_kz_base AS kz_base, t.ustva_kz_tax AS kz_tax,
               t.ustva_kz_vorsteuer AS kz_vorsteuer,
               COUNT(*) AS cnt,
               COALESCE(SUM(b.netto), 0) AS bemessung,
               COALESCE(SUM(b.ust_amount), 0) AS ust_gebucht,
               COALESCE(SUM(b.netto * t.rate), 0) AS steuer_voll,
               COALESCE(SUM(b.netto * t.rate * COALESCE(v.biz_share, 0)), 0) AS steuer_bizshare,
               COALESCE(SUM(b.netto * COALESCE(v.biz_share, 0)), 0) AS bemessung_bizshare
        FROM belegtransaktion b
        JOIN tax_rate t ON b.tax_rate_id = t.id
        LEFT JOIN vendor v ON b.vendor_id = v.id
        WHERE b.is_cancelled = 0""" + realisiert + p_b + """
        GROUP BY t.id
        """, p_bp
    )).fetchall()

    ausgang: list[dict] = []
    # OSS wird je Bestimmungsland UND je Steuersatz gemeldet, nicht als eine Summe. Die
    # Gruppierung liegt schon in der Abfrage (GROUP BY t.id, und tax_rate trägt Land + Satz) -
    # die Aufschlüsselung entsteht daher aus denselben Zeilen, nicht aus einer zweiten Abfrage.
    oss = {'count': 0, 'bemessung': 0.0, 'ust_bestimmungsland': 0.0, 'kz': '45',
           'nach_land': []}
    ausgangs_ust = 0.0          # KZ 81/86-Steuer + § 13b-Schuld + i.g.-Erwerb-Schuld
    igerwerb_vorsteuer = 0.0    # KZ 61 (nicht in kz66_total enthalten)

    for r in rows:
        if r['treatment'] == 'oss':
            oss['count'] += r['cnt']
            oss['bemessung'] += r['bemessung']
            oss['ust_bestimmungsland'] += r['ust_gebucht']
            oss['nach_land'].append({
                'land': (r['country'] or '').strip().upper() or None,
                'satz': r['rate'],
                'count': r['cnt'],
                'bemessung': round(r['bemessung'], 2),
                # Gemeldet wird die im Shop tatsächlich ausgewiesene Steuer des
                # Bestimmungslands, nicht Bemessung x Satz - eine Abweichung wäre ein
                # Klärungsfall und darf nicht wegberechnet werden.
                'ust': round(r['ust_gebucht'], 2),
                'ust_rechnerisch': round(r['steuer_voll'], 2),
            })
            continue

        kategorie = _TREATMENT_KATEGORIE.get(r['treatment'], r['treatment'])
        steuer = 0.0 if kategorie == 'steuerfrei' else r['steuer_voll']

        if kategorie in ('steuerpflichtig', 'reverse_charge', 'igerwerb'):
            ausgangs_ust += steuer
        if kategorie == 'igerwerb':
            igerwerb_vorsteuer += r['steuer_bizshare']

        ausgang.append({
            'kz_base': r['kz_base'],
            'kz_tax': r['kz_tax'],
            'label': _USTVA_LABELS.get(r['id'], r['id']),
            'kategorie': kategorie,
            'count': r['cnt'],
            'bemessung': round(r['bemessung'], 2),
            'steuer': round(steuer, 2),
            'ust_gebucht': round(r['ust_gebucht'], 2),
            'in_zahllast': kategorie in ('steuerpflichtig', 'reverse_charge', 'igerwerb'),
            # biz_share-gewichtete Bemessung: Grundlage des Vorsteuerabzugs (Kz67) im ELSTER-Export.
            # Nicht auf Cent runden (70 % von 100,11 = 70,077): gerundet wird erst die Steuer.
            'bemessung_abziehbar': round(r['bemessung_bizshare'], 6),
        })

    # Sortierung nach KZ-Basis (numerisch), damit 41/43/46/47/81/84/86/89 stabil stehen.
    ausgang.sort(key=lambda x: int(x['kz_base']) if x['kz_base'] and x['kz_base'].isdigit() else 999)
    oss['nach_land'].sort(key=lambda x: (x['land'] or 'ZZ', x['satz'] or 0))

    # ⛔ Was in der Periode nach EU-Ausland ging, aber steuerlich nicht klassifiziert ist,
    # gehört sichtbar in die OSS-Sektion - sonst sieht eine unvollständige Meldung
    # vollständig aus. Eine Bestellung ohne Steuerbetrag kann eine
    # innergemeinschaftliche Lieferung an einen Unternehmer sein oder eine fehlende
    # Shop-Steuer; entschieden wird das nicht hier, es wird ausgewiesen.
    # EINE Definition für Sperre und OSS-Sektion (fetch_unklassifizierte_ausgangsumsaetze),
    # damit nicht zwei Stellen unterschiedlich beantworten, was "nicht bestimmt" heisst.
    # Die EU-Liste ist die vorhandene Konstante EU26, keine dritte Definition daneben.
    unklassifiziert = await fetch_unklassifizierte_ausgangsumsaetze(db, window)
    oss['nicht_bestimmt'] = {
        'count': unklassifiziert['eu_count'],
        'brutto': unklassifiziert['eu_brutto'],
        'hinweis': ('EU-Umsätze ohne steuerliche Klassifizierung. Sie sind in den '
                    'OSS-Summen NICHT enthalten und müssen vor der Meldung geklärt werden.'),
    }

    ausgangs_ust = round(ausgangs_ust, 2)
    igerwerb_vorsteuer = round(igerwerb_vorsteuer, 2)
    vorsteuer_total = round(kz66_total + kz67_total + igerwerb_vorsteuer, 2)
    zahllast = round(ausgangs_ust - vorsteuer_total, 2)

    return {
        'ausgang': ausgang,
        'oss': {
            'count': oss['count'],
            'bemessung': round(oss['bemessung'], 2),
            'ust_bestimmungsland': round(oss['ust_bestimmungsland'], 2),
            'kz': '45',
            'nach_land': oss['nach_land'],
            'nicht_bestimmt': oss['nicht_bestimmt'],
        },
        'summen': {
            'ausgangs_ust': ausgangs_ust,
            'vorsteuer_kz66': round(kz66_total, 2),
            'vorsteuer_kz67': round(kz67_total, 2),
            'igerwerb_vorsteuer_kz61': igerwerb_vorsteuer,
            'vorsteuer_total': vorsteuer_total,
            'zahllast': zahllast,
        },
    }


async def fetch_oss_by_country(db: aiosqlite.Connection,
                               window: tuple[str, str] | None = None) -> list[dict]:
    """Pro-Land-Aufschlüsselung der OSS-Umsaetze (treatment='oss').

    Liest nur klassifizierte OSS-Belege (tax_rate_id gesetzt, treatment='oss',
    is_cancelled=0). Zielland kommt aus customer.land (UPPER/TRIM normalisiert).
    Belege ohne Land erscheinen als 'UNBEKANNT'. Keine Stornos, keine Schaetzung.
    Sortierung: bemessung_eur DESC.
    """
    db.row_factory = aiosqlite.Row
    p_b, p_bp = _period_sql(window, col='b.date')

    rows = await (await db.execute(
        """
        SELECT COALESCE(NULLIF(UPPER(TRIM(c.land)), ''), 'UNBEKANNT') AS land,
               COALESCE(SUM(b.netto), 0) AS bemessung_eur,
               COALESCE(SUM(b.ust_amount), 0) AS ust_bestimmungsland_eur,
               COUNT(*) AS anzahl_belege
        FROM belegtransaktion b
        JOIN tax_rate t ON b.tax_rate_id = t.id
        LEFT JOIN customer c ON b.customer_id = c.id
        WHERE b.is_cancelled = 0
          AND t.treatment = 'oss'""" + p_b + """
        GROUP BY COALESCE(NULLIF(UPPER(TRIM(c.land)), ''), 'UNBEKANNT')
        ORDER BY bemessung_eur DESC
        """, p_bp
    )).fetchall()

    return [
        {
            'land': row['land'],
            'bemessung_eur': round(float(row['bemessung_eur']), 2),
            'ust_bestimmungsland_eur': round(float(row['ust_bestimmungsland_eur']), 2),
            'anzahl_belege': int(row['anzahl_belege']),
        }
        for row in rows
    ]


# Klaerungs-Muster der offenen Ausgangsumsaetze (income ohne tax_rate_id). Reihenfolge =
# Anzeigepriorität; jeder Beleg faellt in genau einen Bucket (erster Treffer per CASE).
# ⛔ REGEL fuer diese Labels: sie duerfen nur benennen, wonach der CASE oben tatsaechlich
# einordnet - Land und Steuersatz. Alles andere wäre eine Behauptung ueber Belege, die
# niemand geprueft hat. Drei der sechs Labels haben dagegen verstossen (ausgewiesene USt,
# abweichender OSS-Satz, nicht zuordenbar); bis zum Einnahmen-Klaerung-Slice stand das nur im
# Aggregat, seither an jedem einzelnen Beleg.
#
# ⛔ Die Labels beschreiben die MENGE des Buckets, nicht eine Eigenschaft jedes Belegs darin.
# `drittland` ist der ELSE-Zweig des CASE: dort landet jeder Nicht-EU-Beleg, auch einer ohne
# ausgewiesene USt. Der frühere Text "Drittland-Umsaetze mit ausgewiesener USt" behauptete
# eine steuerliche Tatsache, die die Daten für einen Teil der Menge nicht hergeben - bis zum
# Einnahmen-Klaerung-Slice stand er nur im Aggregat, seither auch an jedem einzelnen Beleg
# (Codex-Review 26.08.2026, Runde 7, P2).
_AUSGANG_LUECKE_LABELS = {
    'drittland':    'Drittland-Umsaetze (Klaerung: Ausfuhr vs. steuerpflichtig)',
    # ⛔ Kein "OSS-Satz weicht ab": der Bucket entsteht allein aus dem Kundenland, der
    # SQL-Pfad vergleicht nirgends einen Zielland-Satz. Ein EU-Beleg mit exakt zutreffendem
    # OSS-Satz landet hier ebenso (Codex-Review 26.08.2026, Runde 8, P2).
    'eu':           'EU-Umsaetze (Klaerung: B2B vs. B2C, OSS-Satz pruefen)',
    'de_regelsatz': 'Inland 19 %/7 % - sollte klassifizierbar sein (Daten/Datum pruefen)',
    'de_satz':      'Inland mit Satz <> 19 %/7 % oder ohne Satz (Mischwarenkorb / Fehlbuchung pruefen)',
    'de_0prozent':  'Inland mit 0 % (Kleinunternehmer-Zeitraum / steuerfrei klaeren)',
    # ⛔ Kein "nicht zuordenbar": geprueft wird ausschliesslich das Land im Kundenstamm.
    # Steht am Beleg selbst ein `billing_land`, liegt sehr wohl eine Laenderinformation vor -
    # die Belegliste weist sie daneben aus (Codex-Review 26.08.2026, Runde 8, P2).
    'land_fehlt':   'Ohne Land im Kundenstamm (Zuordnung pruefen)',
}


# ⛔ Die Bedingungen der Ausgangslücke stehen EINMAL hier, weil zwei Sichten dieselbe Menge
# beschreiben müssen: `fetch_ausgang_luecke` zählt sie je Muster, `fetch_ausgang_luecke_belege`
# listet dieselben Belege einzeln auf. Eine kopierte Bedingung wäre eine zweite Wahrheit über
# denselben Zustand - die Belegliste zeigte dann Zeilen, die das Aggregat nicht kennt, oder
# umgekehrt. Ein Test hält die Deckungsgleichheit fest (Beleg für Beleg gegen Bucket-Summe).


def _ausgang_luecke_base_where(p_b: str) -> str:
    """Ein income-Beleg ohne steuerliche Behandlung, der in keinem anderen Ledger geführt wird.

    `NOT EXISTS (output-vat_entry)` ist der Grund, warum AT-Ledger-Fälle hier NICHT als Lücke
    erscheinen: sie sind zugeordnet, nur eben nicht deutsch.
    """
    return (
        "b.tax_rate_id IS NULL AND b.is_cancelled = 0 AND b.type = 'income'"
        " AND NOT EXISTS ("
        "   SELECT 1 FROM vat_entry ve"
        "   WHERE ve.belegtransaktion_id = b.id AND ve.role = 'output'"
        " )" + p_b
    )


# Nullpositionen und EU-B2C ohne USt-IdNr mit 0 % untererfassen keine deutsche
# Ausgangs-USt und zählen deshalb nicht zur aktuellen Klassifikationslücke.
def _ausgang_luecke_aktuell_filter(eu_ph: str) -> str:
    return f"""
              AND b.date >= ?
              AND b.netto IS NOT NULL
              AND (
                COALESCE(b.netto, 0) != 0
                OR COALESCE(b.brutto, 0) != 0
                OR COALESCE(b.ust_amount, 0) != 0
              )
              AND (
                COALESCE(b.ust_amount, 0) != 0
                OR (b.ust_rate IS NOT NULL AND ABS(b.ust_rate) >= 0.0005)
                OR c.id IS NULL
                OR NULLIF(TRIM(c.land), '') IS NULL
                OR (
                  UPPER(TRIM(c.land)) <> 'DE'
                  AND UPPER(TRIM(c.land)) NOT IN ({eu_ph})
                )
                OR (
                  UPPER(TRIM(c.land)) IN ({eu_ph})
                  AND NULLIF(TRIM(COALESCE(c.ust_idnr, '')), '') IS NOT NULL
                )
              )"""


# Belege ohne netto (nur brutto bekannt). Sie in die Muster-Buckets zu mischen liesse die
# Lücke kleiner aussehen, als sie ist - deshalb eigene Lage mit Brutto-Materialität.
def _ausgang_luecke_unbekannt_filter(eu_ph: str) -> str:
    return f"""
              AND b.date >= ?
              AND b.netto IS NULL
              AND COALESCE(b.brutto, 0) != 0
              AND NOT (
                COALESCE(UPPER(TRIM(c.land)) IN ({eu_ph}), 0)
                AND NULLIF(TRIM(COALESCE(c.ust_idnr, '')), '') IS NULL
                AND COALESCE(b.ust_amount, 0) = 0
                AND (b.ust_rate IS NULL OR ABS(b.ust_rate) < 0.0005)
              )"""


# Disjunkte Prioritäts-Buckets (erster Treffer gewinnt), ELSE fängt den Rest.
def _ausgang_luecke_bucket_case(eu_ph: str) -> str:
    return f"""
                CASE
                    WHEN c.id IS NULL OR NULLIF(TRIM(c.land), '') IS NULL  THEN 'land_fehlt'
                    WHEN UPPER(TRIM(c.land)) = 'DE'
                         AND ABS(b.ust_rate) < 0.0005                      THEN 'de_0prozent'
                    WHEN UPPER(TRIM(c.land)) = 'DE'
                         AND (ABS(b.ust_rate - 0.19) < 0.0005
                              OR ABS(b.ust_rate - 0.07) < 0.0005)          THEN 'de_regelsatz'
                    WHEN UPPER(TRIM(c.land)) = 'DE'                        THEN 'de_satz'
                    WHEN UPPER(TRIM(c.land)) IN ({eu_ph})                  THEN 'eu'
                    ELSE 'drittland'
                END"""


async def fetch_ausgang_luecke(db: aiosqlite.Connection,
                               window: tuple[str, str] | None = None) -> dict:
    """Ehrliche Aufschlüsselung der NOCH NICHT in der Zahllast erfassten Ausgangsumsaetze.

    Ausgangsumsaetze sind income-Belege; ihre umsatzsteuerliche Behandlung kommt aus tax_rate_id.
    Belege ohne tax_rate_id sind bewusst NICHT klassifiziert (die deterministischen Backfill-Regeln
    R1/R3/R4 lassen alles Unsichere offen, statt zu raten). Diese Funktion macht transparent, wie
    gross diese Ausgangs-Luecke ist und woran sie liegt - damit die Zahllast nicht faelschlich als
    vollstaendig gelesen wird. Sie SCHREIBT nichts und klassifiziert nichts.

    Wichtig fuer Mehrlaender-Faelle: Belege, die bereits als output-vat_entry einem anderen
    Ledger (z.B. AT) zugeordnet sind, sind keine offene deutsche UStVA-Luecke. EU-B2C-Umsaetze
    ohne deutsche Zahllastwirkung bleiben als offene Belege/OSS-Klaerfaelle sichtbar, sperren
    aber nicht die deutsche UStVA. EU-B2B-Faelle mit USt-IdNr bleiben blockierend, weil sie
    ggf. in der deutschen UStVA/§18b fehlen. Ebenso blockieren bekannte Null-/0-Euro-Ausgangspositionen die
    Einreichbarkeit nicht, weil fuer die deutsche Ausgangs-USt nichts untererfasst ist. Sie
    bleiben in der Belegliste sichtbar, aber nicht im UStVA-Gate.

    Zwei Achsen:
      1. Zeitlich: Belege VOR dem fruehesten in tax_rate hinterlegten Gueltigkeitsdatum
         (MIN(valid_from), aktuell 2021-01-01) koennen mit den vorhandenen Saetzen gar nicht
         klassifiziert werden - es ist ein frueheres, abgeschlossenes Regime (z.B. vor OSS-Start
         2021-07). Sie werden als 'historisch' getrennt ausgewiesen, NICHT als offene Arbeit gezählt.
      2. Fachlich (nur die aktuellen, ab der Regime-Grenze): nach Klaerungs-Muster gruppiert
         (Drittland-USt, EU, Inland abw. Satz, Inland 0 %, Land fehlt) mit Netto- und USt-Materialitaet,
         damit der materielle Schwerpunkt (v.a. die Drittland-USt-Faelle) sichtbar wird.

    Stornierte Belege (is_cancelled=1) sind ausgeschlossen. Keine Hochrechnung, keine Schaetzung.
    """
    db.row_factory = aiosqlite.Row
    eu_ph = ','.join('?' for _ in EU26)
    p_b, p_bp = _period_sql(window, col='b.date')

    # Regime-Grenze datengetrieben: frueher als jeder Satz -> nicht klassifizierbar.
    grenze_row = await (await db.execute('SELECT MIN(valid_from) AS g FROM tax_rate')).fetchone()
    regime_grenze = grenze_row['g'] if grenze_row and grenze_row['g'] else '2021-01-01'

    # base_where enthaelt das Periodenfenster (p_b) - so wirkt der Filter identisch auf
    # historisch, betrag_unbekannt UND die Muster-Buckets (eine Perioden-Wahrheit).
    base_where = _ausgang_luecke_base_where(p_b)

    # ⛔ `netto_belege` ist additiv ergaenzt und aendert keine bestehende Zahl: `COALESCE(SUM(
    # b.netto), 0)` liefert auch dann 0, wenn KEIN einziger Betrag bekannt ist, und dieser
    # Null-Wert ist von einer echten Nullsumme nicht zu unterscheiden. Wer die Zahl anzeigt,
    # muss wissen, ob sie eine Aussage ist (Codex-Review 26.08.2026, Runde 5, P2).
    historisch = await (await db.execute(
        f"""SELECT COUNT(*) AS cnt, COALESCE(SUM(b.netto), 0) AS netto,
                   COUNT(b.netto) AS netto_belege
            FROM belegtransaktion b
            WHERE {base_where} AND b.date < ?""",
        (*p_bp, regime_grenze),
    )).fetchone()

    # Belege ohne netto (z.B. lexoffice-income vor Invoice-Import) haben nur brutto. Sie als
    # netto 0 in die Muster-Buckets zu mischen wuerde die Luecke kleiner aussehen lassen als sie
    # ist - daher SEPARAT als 'Betrag unbekannt' mit Brutto-Materialitaet ausgewiesen (P2).
    unbekannt = await (await db.execute(
        f"""SELECT COUNT(*) AS cnt, COALESCE(SUM(b.brutto), 0) AS brutto
            FROM belegtransaktion b
            LEFT JOIN customer c ON b.customer_id = c.id
            WHERE {base_where}{_ausgang_luecke_unbekannt_filter(eu_ph)}""",
        (*p_bp, regime_grenze, *EU26),
    )).fetchone()

    # Aktuelle Luecke nach Klaerungs-Muster (nur Belege mit bekanntem netto). CASE = disjunkte
    # Prioritaets-Buckets (erster Treffer gewinnt), ELSE faengt den Rest -> Summe == Belege mit
    # netto. Land normalisiert. de_regelsatz (exakt 19/7 %) ist von de_satz getrennt, damit das
    # de_satz-Label stimmt (P2). de_satz ist der DE-catch-all: abweichender Satz UND ust_rate NULL
    # (ABS(NULL-x) ist NULL -> die de_regelsatz-Pruefung trifft nicht) - das Label deckt beides ab.
    muster_rows = await (await db.execute(
        f"""
        SELECT bucket,
               COUNT(*) AS cnt,
               COALESCE(SUM(netto), 0) AS netto,
               COALESCE(SUM(ust), 0) AS ust
        FROM (
            SELECT
                {_ausgang_luecke_bucket_case(eu_ph)} AS bucket,
                b.netto AS netto,
                COALESCE(b.ust_amount, 0) AS ust
            FROM belegtransaktion b
            LEFT JOIN customer c ON b.customer_id = c.id
            WHERE {base_where}{_ausgang_luecke_aktuell_filter(eu_ph)}
        )
        GROUP BY bucket
        """,
        (*EU26, *p_bp, regime_grenze, *EU26, *EU26),
    )).fetchall()

    aktuell = [
        {
            'key': r['bucket'],
            'label': _AUSGANG_LUECKE_LABELS.get(r['bucket'], r['bucket']),
            'count': r['cnt'],
            'netto': round(r['netto'], 2),
            'ust': round(r['ust'], 2),
        }
        for r in muster_rows
    ]
    aktuell.sort(key=lambda x: x['netto'], reverse=True)

    # count = alle aktuellen offenen (inkl. Betrag-unbekannt); netto/ust nur die mit bekanntem
    # netto. Brutto der unbekannten getrennt, damit die Materialitaet ehrlich ist.
    netto_count = sum(x['count'] for x in aktuell)
    aktuell_netto = round(sum(x['netto'] for x in aktuell), 2)
    aktuell_ust = round(sum(x['ust'] for x in aktuell), 2)

    return {
        'regime_grenze': regime_grenze,
        'historisch': {
            'count': historisch['cnt'],
            'netto': round(historisch['netto'], 2),
            'netto_belege': historisch['netto_belege'],
        },
        'aktuell': {
            'count': netto_count + unbekannt['cnt'],
            'netto': aktuell_netto,
            'ust': aktuell_ust,
            'by_muster': aktuell,
            'betrag_unbekannt': {
                'count': unbekannt['cnt'],
                'brutto': round(unbekannt['brutto'], 2),
            },
        },
    }



_AUSGANG_LUECKE_BETRAG_UNBEKANNT = 'betrag_unbekannt'
_AUSGANG_LUECKE_LABELS_ERGAENZUNG = {
    # ⛔ Kein "nur Brutto bekannt": geprueft wird ausschliesslich, dass `netto` fehlt und ein
    # Bruttobetrag vorliegt. USt-Betrag und Satz koennen sehr wohl bekannt sein, und die
    # Belegzeile zeigt sie dann daneben (Codex-Review 26.08.2026, Runde 9, P2).
    _AUSGANG_LUECKE_BETRAG_UNBEKANNT:
        'Netto fehlt, Bruttobetrag vorhanden (Rechnungsimport pruefen)',
}


async def fetch_ausgang_luecke_belege(
    db: aiosqlite.Connection, window: tuple[str, str] | None = None,
) -> list[dict]:
    """Dieselben Belege, die `fetch_ausgang_luecke` zaehlt - einzeln statt aggregiert.

    Die Einzelbelege machen die aggregierte Ausgangslücke prüfbar und bearbeitbar.

    ⛔ Sie nutzt WOERTLICH dieselben Bedingungen wie die Aggregation - dieselben Fragmente,
    nicht dieselbe Formulierung. Eine Kopie wäre eine zweite Wahrheit ueber denselben
    Zustand: die Liste zeigte Zeilen, die das Aggregat nicht kennt, oder liesse welche aus.
    Ein Test erzwingt die Deckungsgleichheit Bucket fuer Bucket.

    Nur die AKTUELLE Luecke (ab der Regime-Grenze). Die historischen Belege davor sind mit den
    vorhandenen Saetzen gar nicht klassifizierbar und daher keine offene Arbeit - `historisch`
    im Aggregat weist sie getrennt aus, und diese Liste wiederholt das nicht.

    Schreibt nichts, klassifiziert nichts.
    """
    db.row_factory = aiosqlite.Row
    eu_ph = ','.join('?' for _ in EU26)
    p_b, p_bp = _period_sql(window, col='b.date')
    base_where = _ausgang_luecke_base_where(p_b)

    grenze_row = await (await db.execute('SELECT MIN(valid_from) AS g FROM tax_rate')).fetchone()
    regime_grenze = grenze_row['g'] if grenze_row and grenze_row['g'] else '2021-01-01'

    # ⛔ Dieselben Bedingungen wie der Schreibpfad (`_AT_HERKUNFT_AUSSCHLUSS` +
    # `_HERKUNFT_2026_GUARD`, via `_als_case_bedingung` als CASE nutzbar gemacht) - ohne diese
    # Wiederverwendung könnte die Liste "schreibbar" melden, wo der Schreibpfad ablehnt, oder
    # umgekehrt (Codex-Review 26.08.2026, Runde 5, P1).
    herkunft_bedingung = (
        f"{_als_case_bedingung(_AT_HERKUNFT_AUSSCHLUSS)} "
        f"AND {_als_case_bedingung(_HERKUNFT_2026_GUARD)}"
    )
    spalten = f"""
                b.id AS id,
                b.date AS datum,
                b.year AS jahr,
                b.invoice_number AS rechnungsnummer,
                b.source AS quelle,
                b.netto AS netto,
                b.brutto AS brutto,
                b.ust_amount AS ust,
                b.ust_rate AS satz,
                COALESCE(b.needs_review, 0) AS zur_pruefung,
                b.shipment_origin_state AS herkunft_zustand,
                b.shipment_origin AS versandherkunft,
                CASE WHEN {herkunft_bedingung} THEN 1 ELSE 0 END AS herkunft_geklaert,
                c.name AS kunde,
                -- ⛔ `c.land` ist hier das GRUPPIERUNGS-Land: exakt das, was der Bucket-CASE
                -- oben verwendet. Die Anzeige muss zeigen, wonach eingeordnet wurde, sonst
                -- widerspricht die Landspalte dem Muster daneben.
                NULLIF(TRIM(COALESCE(c.land, '')), '') AS land,
                -- ⛔ Das belegbezogene Land kommt getrennt mit. `fetch_belegliste` hält
                -- `COALESCE(b.billing_land, c.land)` als Autorität fest, das kanonische
                -- Ausgangslücken-Aggregat gruppiert aber seit jeher nach dem Kundenstamm.
                -- Die Gruppierung folgt dem Kundenstamm. Das Belegland wird getrennt
                -- angezeigt, damit abweichende Angaben fachlich geprüft werden können.
                NULLIF(TRIM(COALESCE(b.billing_land, '')), '') AS beleg_land"""

    # UNION ALL statt einer Query mit CASE: die beiden Lagen haben verschiedene Filter, und
    # genau die sollen aus den geteilten Fragmenten kommen.
    rows = await (await db.execute(
        f"""
        SELECT {_ausgang_luecke_bucket_case(eu_ph)} AS bucket, {spalten}
          FROM belegtransaktion b
          LEFT JOIN customer c ON b.customer_id = c.id
         WHERE {base_where}{_ausgang_luecke_aktuell_filter(eu_ph)}
        UNION ALL
        SELECT '{_AUSGANG_LUECKE_BETRAG_UNBEKANNT}' AS bucket, {spalten}
          FROM belegtransaktion b
          LEFT JOIN customer c ON b.customer_id = c.id
         WHERE {base_where}{_ausgang_luecke_unbekannt_filter(eu_ph)}
        ORDER BY netto DESC, brutto DESC, datum DESC
        """,
        (*EU26, *p_bp, regime_grenze, *EU26, *EU26, *p_bp, regime_grenze, *EU26),
    )).fetchall()

    labels = {**_AUSGANG_LUECKE_LABELS, **_AUSGANG_LUECKE_LABELS_ERGAENZUNG}
    return [
        {
            'id': r['id'],
            'datum': r['datum'],
            'jahr': r['jahr'],
            'rechnungsnummer': r['rechnungsnummer'],
            'quelle': r['quelle'],
            'kunde': r['kunde'],
            'land': r['land'],
            'beleg_land': r['beleg_land'],
            # True, wenn das Land am Beleg von dem abweicht, nach dem gruppiert wurde -
            # NUR wenn ein Belegland überhaupt vorliegt. Fehlt es, gibt es nichts zu
            # vergleichen und keine Abweichung zu melden.
            # Ein fehlendes Belegland ist keine widersprüchliche zweite Angabe.
            # Fehlt umgekehrt das Kundenland (Bucket `land_fehlt`) und steht am Beleg ein
            # Land, bleibt die Meldung TRUE - dort ist das Belegland der einzige vorhandene
            # Klaerungshinweis, unveraendert seit Codex-Review 26.08.2026, Runde 6, P2.
            'land_abweichung': (
                bool(r['beleg_land'])
                and (r['beleg_land'] or '').upper() != (r['land'] or '').upper()
            ),
            # ⛔ Bewusst UNGERUNDET. `fetch_ausgang_luecke` summiert die Rohwerte je Bucket
            # und rundet erst danach; wer hier je Zeile rundete, bekaeme bei Betraegen mit
            # mehr als zwei Nachkommastellen eine andere Summe als das Aggregat - zwei
            # Netto-Werte von 0,004 ergaeben 0,00 statt 0,01 (Codex-Review 26.08.2026, P2).
            # Gerundet wird erst dort, wo eine Zahl ausgegeben wird.
            'netto': r['netto'],
            'brutto': r['brutto'],
            # ⛔ NULL bleibt NULL. Ein fehlendes `ust_amount` als 0 auszugeben behauptete
            # "auf diesem Beleg ist keine USt ausgewiesen" - eine Aussage, die die nullable
            # Spalte nicht hergibt, und die Tabelle zeigte dauerhaft 0,00 Euro
            # (Codex-Review 26.08.2026, P2).
            'ust': r['ust'],
            'satz': r['satz'],
            'bucket': r['bucket'],
            'bucket_label': labels.get(r['bucket'], r['bucket']),
            'zur_pruefung': bool(r['zur_pruefung']),
            'herkunft_zustand': r['herkunft_zustand'],
            'fibu_abgestimmt': r['jahr'] in FIBU_ABGESTIMMTE_JAHRE,
            # ⛔ `fibu_abgestimmt=False` heisst NICHT automatisch schreibbar: ein Beleg mit
            # shipment_origin='AT' darf laut Migration 098 (Trigger) nie eine tax_rate_id
            # tragen (AT-Ledger statt deutscher UStVA), und ein 2026er WooCommerce-Beleg ohne
            # bekannte Herkunft ist ebenfalls nicht
            # klassifizierbar (`_HERKUNFT_2026_GUARD`). Ohne dieses Flag zeigte die Oberfläche
            # für einen solchen Beleg ein Einordnen-Element, das der Schreibpfad mit 404/409
            # ablehnt (Codex-Review 26.08.2026, Runde 3+5, P2/P1) - `herkunft_geklaert` ist
            # dieselbe SQL-Bedingung wie im Schreibpfad, nicht eine zweite Python-Fassung.
            'schreibbar': (
                r['jahr'] not in FIBU_ABGESTIMMTE_JAHRE and bool(r['herkunft_geklaert'])
            ),
            # ⛔ `nicht_schreibbar` (fibu_abgestimmt=False, schreibbar=False) hat ZWEI
            # verschiedene Ursachen mit verschiedener Behebung: AT-Herkunft gehört strukturell
            # in den AT-Ledger, eine ungeklärte 2026er-Herkunft braucht nur die Warenbewegung
            # aufgelöst. Beide pauschal als "AT-Herkunft" auszuweisen war für die zweite
            # Gruppe schlicht falsch (Codex-Review 26.08.2026, Runde 6, P2).
            'sperrgrund': (
                None if r['jahr'] in FIBU_ABGESTIMMTE_JAHRE or bool(r['herkunft_geklaert'])
                else 'at_herkunft' if r['versandherkunft'] == 'AT'
                else 'herkunft_ungeklaert'
            ),
        }
        for r in rows
    ]


# Behandlungen, die einen AUSGANGSUMSATZ (income) beschreiben können. `reverse_charge_13b`
# und `innergem_erwerb` sind EINGANGSSEITIG (Leistungsbezug/Erwerb, Vorsteuerabzug KZ 46/47/66
# bzw. 89/61) - ein income-Beleg mit einer dieser tax_rate_id würde als Erwerbs-/§13b-
# Eingangsfall in die UStVA einlaufen und die Zahllast falsch berechnen (Codex-Review
# 26.08.2026, P1). `country IS NULL` allein grenzt das NICHT aus, weil beide ebenfalls
# country IS NULL fuehren.
_AUSGANG_TREATMENTS = ('inland_regelsatz', 'inland_ermaessigt', 'steuerfrei')


async def fetch_regime_grenze(db: aiosqlite.Connection) -> str:
    """Früheste in `tax_rate` hinterlegte Gültigkeit - die Regime-Grenze der
    Ausgangslücke (siehe `fetch_ausgang_luecke`). Eigene Funktion, weil sowohl der
    Schreib-Loader als auch der atomare UPDATE-Guard sie brauchen und beide denselben
    Wert sehen müssen."""
    row = await (await db.execute('SELECT MIN(valid_from) AS g FROM tax_rate')).fetchone()
    return row['g'] if row and row['g'] else '2021-01-01'


# ⛔ shipment_origin='AT' ist ausgeschlossen: Migration 098 verbietet per Trigger, dass ein
# Beleg mit österreichischer Warenherkunft eine tax_rate_id trägt (doppelte Steuerwahrheit
# - der Fall gehört in den AT-Ledger, nicht in die deutsche UStVA). Ohne diesen Ausschluss
# hätte der Loader einen solchen Beleg als "bearbeitbar" geliefert, das UPDATE wäre aber
# am Trigger mit einem ungefangenen IntegrityError gescheitert (Codex-Review 26.08.2026,
# Runde 2, P2).
_AT_HERKUNFT_AUSSCHLUSS = " AND (b.shipment_origin IS NULL OR b.shipment_origin <> 'AT')"

# ⛔ Herkunftsprüfung ab 2026: ist ein WooCommerce-
# Warenumsatz ohne bekannte Herkunft NICHT automatisch klassifizierbar - NULL heisst seit
# dem Slice ausdrücklich "unaufgelöst", nicht "nachgewiesen deutsch". Nur wenn die
# Herkunft bekannt ist ODER der
# Zustand das leere Feld ausdrücklich BELEGT (`no_goods`, `verified_none`), gilt der Beleg
# als schreibbar. Der manuelle Schreibpfad respektierte das bisher NICHT - ein 2026er
# WooCommerce-Beleg mit `shipment_origin=NULL` und `shipment_origin_state='unresolved'`
# (oder NULL) wäre über die Klärungsseite klassifizierbar gewesen, obwohl seine Herkunft
# ungeklärt bleibt und derselbe Beleg dadurch aus der Ausgangslücke verschwindet, ohne dass
# die Herkunftsfrage gelöst wurde (Codex-Review 26.08.2026, Runde 5, P1).
_HERKUNFT_2026_GUARD = (
    " AND (b.date < '2026-01-01' OR COALESCE(b.source, '') <> 'woocommerce'"
    " OR b.shipment_origin IS NOT NULL"
    " OR b.shipment_origin_state IN ('no_goods', 'verified_none'))"
)


def _als_case_bedingung(where_fragment: str) -> str:
    """Wandelt ein ' AND (...)'-WHERE-Anhänge-Fragment in einen nackten Boolean-Ausdruck um -
    dieselbe Zeichenkette, nur ohne das Anhänge-Präfix. Damit lassen sich `_AT_HERKUNFT_AUSSCHLUSS`
    und `_HERKUNFT_2026_GUARD` auch als CASE-Bedingung nutzen (fetch_ausgang_luecke_belege
    braucht ein `schreibbar`-Flag PRO ZEILE, nicht als WHERE-Filter) - ohne die Bedingung ein
    zweites Mal in Python nachzubauen, was genau die Drift-Gefahr wäre, die diese Datei sonst
    konsequent vermeidet."""
    return where_fragment.strip().removeprefix('AND ')


def _ausgang_luecke_schreibbare_ids_sql(regime_grenze: str) -> tuple[str, tuple]:
    """SQL-Fragment 'ids der AKTUELLEN, schreibbaren Ausgangslücke' (ohne die konkrete
    beleg_id - der Aufrufer haengt `b.id = ?`/`id IN (...)` an) + seine Parameter.

    ⛔ EINE Definition, ZWEI Verwender: `fetch_ausgang_luecke_beleg_fuer_schreiben` (Read
    vor dem Anzeigen/Prüfen) und der atomare UPDATE-Guard in der Route (Read-Zeitpunkt =
    Schreib-Zeitpunkt, per `id IN (...)`-Subquery). Eine kopierte Bedingung hier wäre die
    zweite Wahrheit, die genau die Race-Condition wieder aufreißt, die der atomare Guard
    schließen soll: der Loader prüfte vorher NUR `_ausgang_luecke_base_where`, während die
    eigentliche Liste zusätzlich Regime-Grenze und aktuell-/unbekannt-Filter verlangt - ein
    Beleg, den die Liste nicht mehr als offen führt (0-Euro-Position, EU-B2C ohne USt-IdNr
    mit 0 %, inzwischen historisch), wäre sonst weiterhin schreibbar gewesen (Codex-Review
    26.08.2026, Runde 3, P2).

    ⛔⛔ ENTHÄLT TROTZ DES NAMENS NICHT die FIBU_ABGESTIMMTE_JAHRE-Sperre (2023-2025).
    Bewusst so: beide Aufrufer brauchen dort eine PRÄZISE Fehlermeldung ("Jahr X ist
    abgestimmt"), keine generische "Beleg nicht gefunden" - deshalb prüfen sie das Jahr
    SELBST, zusätzlich zu dieser Funktion (`_lade_bearbeitbaren_beleg` in
    einnahmen_klaerung.py als eigener Vergleich, das atomare UPDATE als eigenes
    `year NOT IN (...)`). Ein KÜNFTIGER Aufrufer, der sich auf den Namen verlässt und die
    Jahresprüfung für "schon eingebaut" hält, würde die tragende Invariante der ganzen Datei
    lautlos wieder aufreißen - `test_schreibbare_ids_sql_enthaelt_bewusst_keine_jahressperre`
    in test_einnahmen_klaerung_klassifizieren.py hält genau das als Warnschuss fest
    (adversarialer Review 26.08.2026, P2).
    """
    eu_ph = ','.join('?' for _ in EU26)
    base_where = _ausgang_luecke_base_where('')
    zusatz = _AT_HERKUNFT_AUSSCHLUSS + _HERKUNFT_2026_GUARD
    sql = f"""
        SELECT b.id FROM belegtransaktion b LEFT JOIN customer c ON b.customer_id = c.id
         WHERE {base_where}{_ausgang_luecke_aktuell_filter(eu_ph)}{zusatz}
        UNION ALL
        SELECT b.id FROM belegtransaktion b LEFT JOIN customer c ON b.customer_id = c.id
         WHERE {base_where}{_ausgang_luecke_unbekannt_filter(eu_ph)}{zusatz}
        """
    params = (regime_grenze, *EU26, *EU26, regime_grenze, *EU26)
    return sql, params


async def fetch_ausgang_luecke_beleg_fuer_schreiben(
    db: aiosqlite.Connection, beleg_id: str,
) -> dict | None:
    """Lädt EINEN Beleg der AKTUELLEN, schreibbaren Ausgangslücke - siehe
    `_ausgang_luecke_schreibbare_ids_sql` für die geteilte Definition dieser Menge."""
    db.row_factory = aiosqlite.Row
    regime_grenze = await fetch_regime_grenze(db)
    ids_sql, ids_params = _ausgang_luecke_schreibbare_ids_sql(regime_grenze)
    row = await (await db.execute(
        f"""SELECT b.id AS id, b.date AS datum, b.year AS jahr,
                   NULLIF(TRIM(COALESCE(c.land, '')), '') AS land
              FROM belegtransaktion b
              LEFT JOIN customer c ON b.customer_id = c.id
             WHERE b.id = ? AND b.id IN ({ids_sql})""",
        (beleg_id, *ids_params),
    )).fetchone()
    return dict(row) if row else None


def ausgang_luecke_schreibbar_exists_sql(regime_grenze: str) -> tuple[str, tuple]:
    """Atomare Fassung von `_ausgang_luecke_schreibbare_ids_sql` fürs UPDATE - ein
    `EXISTS`-Fragment, korreliert auf `belegtransaktion.id` (die äußere UPDATE-Zeile).

    ⛔ Ruft `_ausgang_luecke_schreibbare_ids_sql` WÖRTLICH auf, statt ihre Fragmente ein
    zweites Mal zusammenzusetzen - eine parallele Zusammensetzung könnte auseinanderlaufen,
    obwohl beide Stellen dasselbe behaupten (Codex-Review 26.08.2026, Runde 4, Beobachtung).
    `regime_grenze` bindet der Aufrufer über `fetch_regime_grenze`.
    """
    ids_sql, ids_params = _ausgang_luecke_schreibbare_ids_sql(regime_grenze)
    sql = f"EXISTS (SELECT 1 FROM ({ids_sql}) schreibbare_ids WHERE schreibbare_ids.id = belegtransaktion.id)"
    return sql, ids_params


# ⛔ Das Kernkriterium "ist diese tax_rate ein gültiger Ausgangs-Kandidat für dieses Land"
# steht EINMAL hier, weil zwei Stellen es brauchen: `fetch_tax_rate_kandidaten` (Land als
# Parameter, für die Anzeige) und die atomare UPDATE-Bedingung der Route (Land als
# korrelierter Subselect auf den AKTUELLEN Kundenstamm, für den Schreibschutz). Eine
# kopierte Bedingung könnte auseinanderlaufen - die Liste zeigte dann eine Option, die das
# Schreiben ablehnt, oder umgekehrt (Codex-Review 26.08.2026, Runde 2, P1).
def _tax_rate_kandidat_bedingung(
    ausgang_ph: str, eu_ph: str, land_ausdruck: str, praefix: str = '',
) -> str:
    c, t = f'{praefix}country', f'{praefix}treatment'
    return f"""(
             ({c} IS NULL AND {t} IN ({ausgang_ph}))
             OR ({t} = 'oss' AND {c} = {land_ausdruck} AND {c} IN ({eu_ph}))
           )"""


async def fetch_tax_rate_kandidaten(
    db: aiosqlite.Connection, land: str | None, datum: str,
) -> list[dict]:
    """Zulässige tax_rate-Kandidaten für die manuelle Einordnung eines Ausgangsumsatzes.

    Die DE-generischen AUSGANGS-Behandlungen (country IS NULL, treatment in
    `_AUSGANG_TREATMENTS`: Inland 19 %/7 %, steuerfreie ig. Lieferung, steuerfreie Ausfuhr)
    sind IMMER Kandidaten - die deutsche Behandlung ist unabhängig vom Kundenland möglich.
    Zusätzlich, falls `land` ein EU-Land (EU26) ist, der OSS-Satz GENAU dieses Landes. Beide
    nur, wenn am `datum` gültig. Eingangsseitige Behandlungen (Reverse Charge § 13b,
    ig. Erwerb) sind AUSGESCHLOSSEN, auch wenn sie ebenfalls country IS NULL führen
    (Codex-Review 26.08.2026, P1) - ein income-Beleg mit einer solchen tax_rate_id wäre ein
    Ausgangsumsatz mit Eingangs-Steuersemantik.

    Grenzt nur ein, WELCHE Kombinationen überhaupt in Frage kommen (dieselbe country-/
    treatment-Spalte, die tax_rate seit Migration 012 führt) - geraten wird nichts, die Wahl
    trifft weiter ein Mensch. Diese Anzeige-Liste ist NICHT mehr die alleinige Schreibprüfung
    (siehe `tax_rate_kandidat_exists_sql`) - zwischen Anzeige und Klick können sich Land oder
    Datum ändern, die Schreibprüfung re-deriviert deshalb frisch (Codex-Review 26.08.2026,
    Runde 2, P1). `country IN EU26` auf dem OSS-Zweig ist eine defensive Zweitprüfung - eine
    fehlerhaft geseedete Nicht-EU-OSS-Zeile (Schema erzwingt das nicht) darf trotzdem nie
    erscheinen (Codex-Review 26.08.2026, P2).
    """
    db.row_factory = aiosqlite.Row
    ausgang_ph = ','.join('?' for _ in _AUSGANG_TREATMENTS)
    eu_ph = ','.join('?' for _ in EU26)
    rows = await (await db.execute(
        f"""
        SELECT id, label, rate, treatment, country
          FROM tax_rate
         WHERE valid_from <= ?
           AND COALESCE(valid_to, '9999-12-31') >= ?
           AND {_tax_rate_kandidat_bedingung(ausgang_ph, eu_ph, '?')}
         ORDER BY country IS NOT NULL, label
        """,
        (datum, datum, *_AUSGANG_TREATMENTS,
         (land or '').strip().upper() or None, *EU26),
    )).fetchall()
    return [
        {'id': r['id'], 'label': r['label'], 'rate': r['rate'],
         'treatment': r['treatment'], 'country': r['country']}
        for r in rows
    ]


def tax_rate_kandidat_exists_sql() -> tuple[str, tuple]:
    """Atomare EXISTS-Bedingung fürs UPDATE: ist die tax_rate_id (Platzhalter an erster
    Stelle) für GENAU DIESEN Beleg ein gültiger Kandidat - re-deriviert aus dem AKTUELLEN
    Stand zum Schreibzeitpunkt (`belegtransaktion.date`, aktueller Kundenstamm über
    `belegtransaktion.customer_id`), nicht aus dem beim Laden gelesenen. Schliesst die
    TOCTOU-Lücke, wenn Land oder Datum zwischen Anzeige und Klick wechseln (Codex-Review
    26.08.2026, Runde 2, P1) - dieselbe Bedingung wie `fetch_tax_rate_kandidaten`, geteilt
    über `_tax_rate_kandidat_bedingung`.

    Gibt (SQL-Fragment, Parameter-Tuple OHNE die tax_rate_id) zurück - die tax_rate_id bindet
    der Aufrufer an der Stelle, wo `?` an erster Position im Fragment steht.
    """
    ausgang_ph = ','.join('?' for _ in _AUSGANG_TREATMENTS)
    eu_ph = ','.join('?' for _ in EU26)
    land_ausdruck = (
        "(SELECT UPPER(TRIM(c.land)) FROM customer c WHERE c.id = belegtransaktion.customer_id)"
    )
    bedingung = _tax_rate_kandidat_bedingung(ausgang_ph, eu_ph, land_ausdruck, praefix='t.')
    sql = f"""EXISTS (
        SELECT 1 FROM tax_rate t
         WHERE t.id = ?
           AND t.valid_from <= belegtransaktion.date
           AND COALESCE(t.valid_to, '9999-12-31') >= belegtransaktion.date
           AND {bedingung}
    )"""
    return sql, (*_AUSGANG_TREATMENTS, *EU26)


# Sprechende Status-Labels der Belegliste (Status-Spalte). de_ustva = klassifiziert,
# geht in die dt. UStVA; oss = EU-B2C, separate BZSt-OSS-Meldung (nachrichtlich); at_ledger =
# im AT-Ledger gefuehrt (vat_entry), NICHT in der dt. UStVA; offen = (noch) nicht klassifiziert,
# bewusst NICHT geraten.
_BELEGLISTE_STATUS_LABELS = {
    'de_ustva':  'Deutsche UStVA',
    'oss':       'OSS EU-B2C (nachrichtlich, separate BZSt-Meldung)',
    'at_ledger': 'AT-Ledger (nachrichtlich, nicht in der dt. UStVA)',
    'offen':     'Nicht klassifiziert (offene Klaerung)',
}
_BELEGLISTE_STATUS_ORDER = ('de_ustva', 'oss', 'at_ledger', 'offen')


async def fetch_belegliste(db: aiosqlite.Connection,
                           window: tuple[str, str] | None = None) -> dict:
    """Einzelbeleg-Liste der Ausgangsumsaetze (income) einer Periode - die Beleg-Ebene
    UNTER den Aggregaten von /tax-report/classification. Drill-down, keine zweite Wahrheit:
    dieselbe Tabelle (belegtransaktion), derselbe tax_rate-Join, dasselbe Periodenfenster und
    derselbe Storno-Ausschluss wie die UStVA-Vorschau - die KZ je Beleg ist exakt die, die
    oben aggregiert wird.

    Jeder Beleg traegt einen ehrlichen Status (keine Schein-Vollstaendigkeit, kein Raten):
      - 'de_ustva'  : klassifiziert (tax_rate_id gesetzt), geht in die deutsche UStVA. Die KZ
                      kommt aus tax_rate.ustva_kz_base; in_zahllast aus _TREATMENT_KATEGORIE
                      (steuerpflichtig/reverse_charge/igerwerb), steuerfrei (KZ 41/43) nicht.
      - 'oss'       : treatment='oss' -> EU-B2C ueber die separate BZSt-OSS-Meldung (KZ 45),
                      NICHT Teil der deutschen Zahllast. Nur nachrichtlich.
      - 'at_ledger' : NICHT in der dt. UStVA klassifiziert (tax_rate_id NULL), aber im
                      AT-Ledger gefuehrt (output-Eintrag in vat_entry). Quelle ist derselbe
                      vat_entry-Bestand, den /reports/vat-ledger ausweist - keine neue
                      Klassifikation. Die Jurisdiktion wird aus vat_entry uebernommen (nicht
                      auf 'AT' hartcodiert).
      - 'offen'     : tax_rate_id NULL und kein Ledger-Eintrag -> bewusst NICHT klassifiziert
                      (die konservativen Backfill-Regeln lassen Unsicheres offen). Wird ehrlich
                      gelistet, der Betrag NICHT geraten.

    Belege ohne netto (lexoffice-income vor Invoice-Import) behalten netto/brutto = None (Betrag
    unbekannt) - in den Summen mit 0 gewichtet, damit nichts erfunden wird. Stornierte Belege
    (is_cancelled=1) sind ausgeschlossen. Keine Hochrechnung, keine Schaetzung.

    customer_land = COALESCE(b.billing_land, c.land) - P2-c (Codex-Re-Review): zeigt das
    Transaktionsland DIESER Order (Rechnungsadresse), nicht nur den Kundenstamm - sonst stünde
    im Konfliktfall (Kundenstamm DE, Order-Billing AT) fälschlich 'DE' neben einem Kz.022-Beleg.
    Für alle Belege ohne billing_land (Default, alter Bestand) unverändert = c.land.
    """
    db.row_factory = aiosqlite.Row
    p_b, p_bp = _period_sql(window, col='b.date')
    realisiert = income_realisierungs_filter(
        await _has_order_snapshot(db),
        has_positions=await _has_position_table(db),
    )

    # ledger_jurisdiction per korreliertem Subselect (LIMIT 1) statt JOIN -> kein Fan-out,
    # falls ein Beleg jemals mehrere output-vat_entry-Zeilen tragen sollte.
    rows = await (await db.execute(
        """
        SELECT b.id AS id, b.date AS date, b.invoice_number AS invoice_number,
               c.name AS customer_name, COALESCE(b.billing_land, c.land) AS customer_land,
               b.netto AS netto, b.ust_amount AS ust_amount, b.brutto AS brutto,
               b.tax_rate_id AS tax_rate_id, t.treatment AS treatment,
               t.ustva_kz_base AS kz,
               b.beleg_path AS beleg_path, b.external_id AS external_id,
               b.source AS source, b.shipment_origin AS shipment_origin,
               b.description AS description,
               (SELECT ve.jurisdiction FROM vat_entry ve
                 WHERE ve.belegtransaktion_id = b.id AND ve.role = 'output'
                 LIMIT 1) AS ledger_jurisdiction
        FROM belegtransaktion b
        LEFT JOIN customer c ON b.customer_id = c.id
        LEFT JOIN tax_rate t ON b.tax_rate_id = t.id
        WHERE b.type = 'income' AND b.is_cancelled = 0""" + realisiert + p_b + """
        ORDER BY b.date, b.id
        """, p_bp
    )).fetchall()

    belege: list[dict] = []
    # Summen je Status (count + Netto/USt), aus denselben Zeilen abgeleitet (eine Quelle).
    agg: dict[str, dict] = {
        s: {'count': 0, 'netto': 0.0, 'ust': 0.0} for s in _BELEGLISTE_STATUS_ORDER
    }

    for r in rows:
        treatment = r['treatment']
        if treatment == 'oss':
            status = 'oss'
        elif r['tax_rate_id'] is not None:
            status = 'de_ustva'
        elif r['ledger_jurisdiction'] is not None:
            status = 'at_ledger'
        else:
            status = 'offen'

        kategorie = _TREATMENT_KATEGORIE.get(treatment) if status == 'de_ustva' else None
        in_zahllast = kategorie in ('steuerpflichtig', 'reverse_charge', 'igerwerb')

        netto = r['netto']
        ust = r['ust_amount']
        a = agg[status]
        a['count'] += 1
        a['netto'] += netto or 0.0
        a['ust'] += ust or 0.0

        belege.append({
            'id': r['id'],
            'date': r['date'],
            'invoice_number': r['invoice_number'],
            'customer_name': r['customer_name'],
            'customer_land': r['customer_land'],
            'netto': round(netto, 2) if netto is not None else None,
            'ust_amount': round(ust, 2) if ust is not None else None,
            'brutto': round(r['brutto'], 2) if r['brutto'] is not None else None,
            'treatment': treatment,
            'kz': r['kz'],
            'kategorie': kategorie,
            'in_zahllast': in_zahllast,
            'status': status,
            'status_label': _BELEGLISTE_STATUS_LABELS[status],
            'datev_konto': None,
            'datev_konto_name': None,
            'datev_gegenkonto': None,
            'datev_bu_schluessel': None,
            'datev_kontierungsstatus': 'Erlöskonto/Gegenkonto nicht aus Steuerpaket ableitbar',
            'ledger_jurisdiction': r['ledger_jurisdiction'] if status == 'at_ledger' else None,
            'beleg_path': r['beleg_path'],
            'external_id': r['external_id'],
            'source': r['source'],
            'shipment_origin': r['shipment_origin'],
            'description': r['description'],
        })

    by_status = [
        {
            'status': s,
            'label': _BELEGLISTE_STATUS_LABELS[s],
            'count': agg[s]['count'],
            'netto': round(agg[s]['netto'], 2),
            'ust': round(agg[s]['ust'], 2),
        }
        for s in _BELEGLISTE_STATUS_ORDER
        if agg[s]['count'] > 0
    ]

    return {
        'belege': belege,
        'summary': {
            'total': len(belege),
            'by_status': by_status,
        },
    }


# Status-Labels der Vorsteuer-Belegliste (expense-Seite). Abgeleitet aus derselben Logik wie
# fetch_vorsteuer_kz66 - KEINE zweite Wahrheit zu KZ 66. vorsteuer_inland + reverse_charge_13b
# bilden zusammen exakt kz66_total; igerwerb_kz61 ist der separate KZ-61-Abzug (nicht in KZ 66);
# review_auslands_ust + privat_ausgeschlossen tragen USt, aber KEINEN Vorsteuerabzug (transparent
# ausgewiesen, nicht verschwiegen, nicht geraten).
_VORSTEUER_STATUS_LABELS = {
    'vorsteuer_inland':      'Inlands-Vorsteuer (KZ 66)',
    'reverse_charge_13b':    'Reverse Charge § 13b - Vorsteuerabzug (KZ 66)',
    'igerwerb_kz61':         'Innergem. Erwerb - Vorsteuerabzug (KZ 61)',
    'review_auslands_ust':   'Auslaendische/ungeklaerte USt - NICHT abziehbar (Klaerung)',
    'privat_ausgeschlossen': 'Privat / nicht abziehbar (kein Vorsteuerabzug)',
}
_VORSTEUER_STATUS_ORDER = (
    'vorsteuer_inland', 'reverse_charge_13b', 'igerwerb_kz61',
    'review_auslands_ust', 'privat_ausgeschlossen',
)


async def fetch_vorsteuer_belegliste(db: aiosqlite.Connection,
                                     window: tuple[str, str] | None = None) -> dict:
    """Einzelbeleg-Liste der abziehbaren Vorsteuer (KZ 66 / KZ 61) einer Periode - das
    expense-seitige Gegenstueck zur income-Belegliste (fetch_belegliste). Drill-down UNTER
    der Vorsteuer-Zusammenfassung von /tax-report/classification, KEINE zweite Wahrheit:
    dieselben Toepfe, dieselbe biz_share-Gewichtung, dasselbe Periodenfenster und derselbe
    Storno-Ausschluss wie fetch_vorsteuer_kz66. Die Summe der gewichteten Betraege von
    vorsteuer_inland ist exakt kz66_total, reverse_charge_13b exakt kz67_total des
    classification-Endpoints. Die Töpfe sind disjunkt: ein Beleg mit gebuchter USt UND
    §13b-Satz zählt nur als §13b (KZ 67), sonst liefe er doppelt.

    Belegumfang = Vorsteuer-Universum (Owner-Wahl): abziehbare Belege PLUS die USt-tragenden
    Ausschluss-/Klaerungsfaelle - NICHT alle Ausgaben (brutto-only ohne Vorsteuer sind kein
    Vorsteuer-Beleg). Jeder Beleg traegt einen ehrlichen, disjunkten Status:
      - 'vorsteuer_inland'      : Eingangsrechnung aus VORSTEUER_BELEG_QUELLEN mit gebuchter
                                  deutscher USt (ust_amount<>0), Lieferant im Inland oder ohne
                                  belegtes Land, biz_share>0, Kategorie nicht als privat gemappt.
                                  Vorsteuer = ust_amount; gewichtet = ust_amount * biz_share. KZ 66.
      - 'reverse_charge_13b'    : klassifizierte §13b-Belege (tax_rate.ustva_kz_vorsteuer='66'),
                                  netto gebucht (ust_amount=0). Vorsteuer = netto*rate; gewichtet
                                  = netto*rate*biz_share. KZ 66. (Steuerschuld KZ 46/47/84/85
                                  liegt auf der Ausgangsseite - siehe fetch_ustva_kennzahlen.)
      - 'igerwerb_kz61'         : i.g. Erwerb (treatment='innergem_erwerb'). Abzug = netto*rate;
                                  gewichtet = netto*rate*biz_share. KZ 61 (NICHT in kz66_total).
      - 'review_auslands_ust'   : Ausgabe mit gebuchter USt von Lieferant mit gesetztem
                                  Nicht-DE-Land -
                                  echte auslaendische USt ist keine abziehbare deutsche Vorsteuer
                                  (Klaerung). Vorsteuer = 0; ust_amount transparent ausgewiesen.
      - 'privat_ausgeschlossen' : USt-tragende Ausgabe ohne Vorsteuerabzug, weil biz_share=0
                                  (privat) ODER Kategorie als privat gemappt (cam.ustva_kz NULL).
                                  Vorsteuer = 0; ust_amount transparent ausgewiesen.

    Gewichteter Betrag = voller Betrag * biz_share. Gemischte betriebliche
    Nutzungsanteile werden damit ausdrücklich berücksichtigt.
    Stornierte Belege (is_cancelled=1) sind ausgeschlossen. Keine Hochrechnung, keine Schaetzung.
    """
    db.row_factory = aiosqlite.Row
    p_b, p_bp = _period_sql(window, col='b.date')

    # Vorsteuer-Universum: Ausgaben, die (G1) gebuchte USt tragen ODER (G2) §13b ODER
    # (G3) i.g. Erwerb sind. cam (is_default=1) liefert die Kategorie-privat-Abgrenzung.
    rows = await (await db.execute(
        """
        SELECT b.id AS id, b.date AS date, b.invoice_number AS invoice_number,
               v.id AS vendor_id, v.name AS vendor_name, v.land AS vendor_land,
               v.biz_share AS biz_share, v.category_id AS category_id,
               c.name AS category_name, c.cost_type AS cost_type,
               b.netto AS netto, b.ust_amount AS ust_amount, b.brutto AS brutto,
               b.ust_rate AS ust_rate, b.tax_rate_id AS tax_rate_id,
               t.treatment AS treatment, t.rate AS tax_rate,
               t.ustva_kz_vorsteuer AS kz_vorsteuer,
               b.beleg_path AS beleg_path, b.external_id AS external_id,
               b.source AS source, b.description AS description,
               cam.id AS cam_id, cam.ustva_kz AS cam_ustva_kz,
               a.account_number AS datev_konto, a.name AS datev_konto_name
        FROM belegtransaktion b
        LEFT JOIN vendor v ON b.vendor_id = v.id
        LEFT JOIN category c ON c.id = v.category_id
        LEFT JOIN tax_rate t ON b.tax_rate_id = t.id
        LEFT JOIN category_account_map cam
               ON cam.category_id = v.category_id AND cam.is_default = 1
        LEFT JOIN account a ON a.id = cam.account_id AND a.skr_variant = 'SKR04'
        WHERE b.is_cancelled = 0 AND b.type = 'expense' AND (
                  (""" + _VORSTEUER_QUELLE_SQL + """ AND b.ust_amount <> 0)
               OR t.ustva_kz_vorsteuer IN ('66', '67')
               OR t.treatment = 'innergem_erwerb'
              )""" + p_b + """
        ORDER BY b.date, b.id
        """, p_bp
    )).fetchall()

    belege: list[dict] = []
    agg: dict[str, dict] = {
        s: {'count': 0, 'vorsteuer_gewichtet': 0.0, 'vorsteuer_voll': 0.0, 'ust_betroffen': 0.0}
        for s in _VORSTEUER_STATUS_ORDER
    }

    for r in rows:
        biz = r['biz_share'] if r['biz_share'] is not None else 0.0
        land_ausland = _land_ist_ausland(r['vendor_land'])
        land_unbekannt = (r['vendor_land'] or '').strip() == ''
        cat_private = r['cam_id'] is not None and r['cam_ustva_kz'] is None
        is_13b = r['kz_vorsteuer'] == '67'
        is_ige = r['treatment'] == 'innergem_erwerb'
        has_booked_ust = _ist_vorsteuer_quelle(r['source']) and r['ust_amount'] not in (None, 0)

        # Disjunkte Prioritaetskette - exakt die Topf-Zugehoerigkeit aus fetch_vorsteuer_kz66.
        # 13b/igerwerb sind netto gebucht (ust_amount=0, disjunkt von has_booked_ust);
        # has_booked_ust zerfaellt in Inland (DE, biz>0, nicht privat) / Auslands-Review
        # (land<>DE) / privat (DE, biz=0 oder Kategorie-privat).
        vst_voll = 0.0
        vst_gew = 0.0
        kz: str | None = None
        if is_13b:
            vst_voll = (r['netto'] or 0.0) * (r['tax_rate'] or 0.0)
            if biz > 0:
                status = 'reverse_charge_13b'
                vst_gew = vst_voll * biz
                # KZ 67, nicht 66. Das Aggregat führt dieselben Beträge als kz67_total;
                # zwei Bezeichnungen für denselben Topf sind eine zweite Wahrheit.
                kz = '67'
            else:
                status = 'privat_ausgeschlossen'
                vst_voll = 0.0
        elif is_ige:
            vst_voll = (r['netto'] or 0.0) * (r['tax_rate'] or 0.0)
            if biz > 0:
                status = 'igerwerb_kz61'
                vst_gew = vst_voll * biz
                kz = '61'
            else:
                status = 'privat_ausgeschlossen'
                vst_voll = 0.0
        elif has_booked_ust:
            if land_ausland:
                status = 'review_auslands_ust'
            elif biz > 0 and not cat_private:
                status = 'vorsteuer_inland'
                vst_voll = r['ust_amount']
                vst_gew = r['ust_amount'] * biz
                kz = '66'
            else:
                status = 'privat_ausgeschlossen'
        else:
            # Durch die WHERE-Klausel unerreichbar (eine der drei OR-Bedingungen trifft immer);
            # defensiv als nicht-abziehbar gefuehrt statt still verworfen.
            status = 'privat_ausgeschlossen'

        rate = r['tax_rate'] if (is_13b or is_ige) else r['ust_rate']

        a = agg[status]
        a['count'] += 1
        a['vorsteuer_gewichtet'] += vst_gew
        a['vorsteuer_voll'] += vst_voll
        a['ust_betroffen'] += r['ust_amount'] or 0.0

        belege.append({
            'id': r['id'],
            'date': r['date'],
            'invoice_number': r['invoice_number'],
            'vendor_id': r['vendor_id'],
            'vendor_name': r['vendor_name'],
            'vendor_land': r['vendor_land'],
            'category_id': r['category_id'],
            'category_name': r['category_name'],
            'cost_type': r['cost_type'],
            'netto': round(r['netto'], 2) if r['netto'] is not None else None,
            'ust_amount': round(r['ust_amount'], 2) if r['ust_amount'] is not None else None,
            'brutto': round(r['brutto'], 2) if r['brutto'] is not None else None,
            'rate': rate,
            'biz_share': biz,
            'vorsteuer_gewichtet': round(vst_gew, 2),
            'vorsteuer_voll': round(vst_voll, 2),
            # "nicht bestimmt": abziehbar, aber ohne belegtes Lieferantenland. Der Beleg zählt,
            # die Unsicherheit bleibt am Beleg sichtbar.
            'lieferantenland_unbekannt': land_unbekannt,
            'status': status,
            'status_label': _VORSTEUER_STATUS_LABELS[status],
            'kz': kz,
            'datev_konto': r['datev_konto'],
            'datev_konto_name': r['datev_konto_name'],
            'datev_gegenkonto': None,
            'datev_bu_schluessel': None,
            'datev_kontierungsstatus': (
                'Sachkonto aus SKR04-Kategorie-Mapping'
                if r['datev_konto'] is not None
                else 'Kein SKR04-Kategorie-Konto-Mapping'
            ),
            'mapping_status': (
                'kategorie_fehlt'
                if r['category_id'] is None
                else 'mapping_vorhanden'
                if r['datev_konto'] is not None
                else 'kategorie_ohne_skr04_mapping'
            ),
            'beleg_path': r['beleg_path'],
            'external_id': r['external_id'],
            'source': r['source'],
            'description': r['description'],
        })

    by_status = [
        {
            'status': s,
            'label': _VORSTEUER_STATUS_LABELS[s],
            'count': agg[s]['count'],
            'vorsteuer_gewichtet': round(agg[s]['vorsteuer_gewichtet'], 2),
            'vorsteuer_voll': round(agg[s]['vorsteuer_voll'], 2),
            'ust_betroffen': round(agg[s]['ust_betroffen'], 2),
        }
        for s in _VORSTEUER_STATUS_ORDER
        if agg[s]['count'] > 0
    ]

    # Anker zur Konsistenz mit /tax-report/classification (eine Wahrheit):
    # kz66_total = gewichtete Vorsteuer der abziehbaren Inlands- + §13b-Belege;
    # igerwerb_vorsteuer_kz61 = gewichteter KZ-61-Abzug (separat, nicht in KZ 66).
    # WICHTIG: dieselbe Rundungs-Reihenfolge wie fetch_vorsteuer_kz66 - jeder Topf wird
    # EINZELN auf 2 Dezimalen gerundet, dann summiert (nicht roh summieren + einmal runden).
    # Sonst kann bei gemischtem biz_share mit krummen Cent ein 0,01-Drift entstehen, der die
    # Gleichheit kz66_total == classification.vorsteuer.kz66_total bricht.
    kz66_total = round(
        round(agg['vorsteuer_inland']['vorsteuer_gewichtet'], 2)
        + round(agg['reverse_charge_13b']['vorsteuer_gewichtet'], 2), 2)
    igerwerb_kz61 = round(agg['igerwerb_kz61']['vorsteuer_gewichtet'], 2)

    return {
        'belege': belege,
        'summary': {
            'total': len(belege),
            'by_status': by_status,
            'kz66_total': kz66_total,
            'igerwerb_vorsteuer_kz61': igerwerb_kz61,
        },
    }


# Belegpflichtige Klassen fuer die Beleg-Ablage ins Steuerpaket (F1). Quelle der Wahrheit ist
# belegtransaktion.beleg_classification - NICHT die tote receipt-Tabelle.
_BELEG_FILE_KLASSEN = ('rechnungseingang', 'rechnungsausgang', 'sonstige')


async def fetch_period_beleg_files(db: aiosqlite.Connection,
                                   window: tuple[str, str] | None = None) -> list[dict]:
    """Belegpflichtige Belege (Rechnungseingang/-ausgang/sonstige) einer Periode samt
    hinterlegtem Dateipfad - Grundlage fuer die klassifizierte Beleg-Ablage ins Steuerpaket
    (F1). KEINE zweite Wahrheit: dieselbe Tabelle (belegtransaktion), derselbe Storno-Ausschluss
    (is_cancelled=0) und dasselbe Periodenfenster wie die UStVA-Vorschau. Die Klassifikation
    kommt direkt aus b.beleg_classification (nicht aus der toten receipt-Tabelle). beleg_path
    KANN NULL sein (dann liegt kein Beleg vor) - das wird ehrlich mitgeliefert, damit die Ablage
    ihre Unvollstaendigkeit ausweisen kann, statt sie zu verschleiern."""
    db.row_factory = aiosqlite.Row
    p_b, p_bp = _period_sql(window, col='b.date')
    realisiert = income_realisierungs_filter(
        await _has_order_snapshot(db),
        has_positions=await _has_position_table(db),
    )
    placeholders = ','.join('?' for _ in _BELEG_FILE_KLASSEN)
    rows = await (await db.execute(
        f"""
        SELECT b.id AS id, b.date AS date,
               b.beleg_classification AS beleg_classification,
               b.beleg_path AS beleg_path, b.invoice_number AS invoice_number,
               b.description AS description,
               b.brutto AS brutto, b.source AS source,
               COALESCE(v.name, c.name) AS partner_name
        FROM belegtransaktion b
        LEFT JOIN vendor v ON b.vendor_id = v.id
        LEFT JOIN customer c ON b.customer_id = c.id
        WHERE b.beleg_classification IN ({placeholders}) AND b.is_cancelled = 0
          AND (b.type <> 'income' OR (1 = 1""" + realisiert + """))""" + p_b + """
        ORDER BY b.beleg_classification, b.date, b.id
        """, (*_BELEG_FILE_KLASSEN, *p_bp)
    )).fetchall()
    return [
        {
            'id': r['id'],
            'date': r['date'],
            'beleg_classification': r['beleg_classification'],
            'beleg_path': (r['beleg_path'] or '').strip() or None,
            'invoice_number': r['invoice_number'],
            'description': r['description'],
            'brutto': round(r['brutto'], 2) if r['brutto'] is not None else None,
            'partner_name': r['partner_name'],
            'source': r['source'],
        }
        for r in rows
    ]


async def fetch_vat_ledger_view(db: aiosqlite.Connection,
                                window: tuple[str, str] | None = None) -> dict:
    """Mehrlaender-Ausgangssicht aus vat_entry. ADDITIV - aendert die bestehende deutsche
    UStVA nicht. AT ist 'nur Abgleich' (Vorsteuerseite fehlt, Stufe 2). Periodengefiltert
    ueber belegtransaktion.date (gleiche Perioden-Wahrheit wie die uebrigen reports)."""
    db.row_factory = aiosqlite.Row
    p_sql, p_params = _period_sql(window, col='b.date')
    rows = await (await db.execute(
        f"""SELECT v.jurisdiction, COUNT(*) AS cnt, ROUND(SUM(v.bemessung),2) AS bemessung,
                   ROUND(SUM(v.steuer),2) AS steuer
            FROM vat_entry v JOIN belegtransaktion b ON v.belegtransaktion_id = b.id
            WHERE v.role='output'{p_sql}
            GROUP BY v.jurisdiction""", p_params)).fetchall()
    jur = [{'jurisdiction': r['jurisdiction'], 'count': r['cnt'],
            'bemessung': r['bemessung'], 'steuer': r['steuer'],
            'einreichbar': r['jurisdiction'] == 'DE'} for r in rows]
    return {
        'jurisdictions': jur,
        'hinweis': ('AT/OSS = nur Ausgangsseite (Abgleich, NICHT einreichbar) - '
                    'AT-Vorsteuer folgt in Stufe 2.'),
    }


# AT-UVA-Kennzahlen (Golden-Master-Layout) für die AT-Steuer-Zusammenfassung. Kz.060
# (Vorsteuer) ist bewusst NICHT Teil dieser Abfrage - vat_entry führt bislang nur die
# Ausgangsseite (Stufe 1); die Vorsteuerseite ergänzt das Golden-Master-Skript/die
# Steuerberatung (Stufe 2, s. docs/ai/steuer-datenquellen-ssot.md).
_AT_UVA_KENNZAHL_LABELS = (
    ('022', 'Ausgangs-USt 20%'),
    ('017', 'Innergemeinschaftliche Lieferungen'),
    ('011', 'Ausfuhrlieferungen'),
)


async def fetch_at_rechnungsliste(db: aiosqlite.Connection,
                                 window: tuple[str, str] | None = None) -> list[dict]:
    """Gemeinsame AT-Ausgangsbasis für Rechnungsliste und Kennzahlen.

    Belege ohne Sendungsbezug (`sendungsbezug_gilt`) behalten ihre fakturierte USt und ihre
    Altbuchung, auch wenn für sie Sendungen importiert sind. Belege mit Sendungsbezug
    verwenden die Warenbewegungen und das Versanddatum und führen fakturierte und Soll-Steuer
    getrennt; ihre Altbuchung der Belegebene zählt hier nie (sie dient nur den deutschen
    Auswertungen). Fehlen die Sendungsdaten, zählt der Beleg nirgends und steht in
    `fetch_at_sendungs_prueffaelle`.
    """
    from app.services.vat_ledger import AT_BERICHTIGUNGSHINWEIS

    legacy = (await fetch_belegliste(db, window))['belege']
    tabelle = await (await db.execute(
        "SELECT 1 FROM sqlite_master WHERE name='woocommerce_warenbewegung'")).fetchone()
    belege = [dict(b, steuer_soll=b['ust_amount'], pruefhinweis='') for b in legacy
              if b['status'] == 'at_ledger' and b['ledger_jurisdiction'] == 'AT'
              and not (tabelle and b['source'] == 'woocommerce' and sendungsbezug_gilt(b['date']))]
    if not tabelle:
        return belege
    p_sql, params = _period_sql(window, col='w.date_sent')
    rows = await (await db.execute(
        """SELECT b.id, b.date, b.invoice_number, c.name AS customer_name,
                  w.lieferland AS customer_land, v.bemessung AS netto,
                  w.steuer_cent / 100.0 AS ust_amount, v.steuer AS steuer_soll,
                  w.fehlende_ust_netto_cent, v.kennzahl, w.sendung_id, w.date_sent,
                  w.item_ids, b.source, b.external_id, b.beleg_path, c.ust_idnr AS customer_uid,
                  'AT' AS ledger_jurisdiction, 'at_ledger' AS status
           FROM woocommerce_warenbewegung w
           JOIN vat_entry v ON v.id='ve_' || w.id AND v.role='output' AND v.jurisdiction='AT'
           JOIN belegtransaktion b ON b.id=w.belegtransaktion_id
           LEFT JOIN customer c ON c.id=b.customer_id
           WHERE b.is_cancelled=0""" + p_sql + ' ORDER BY w.date_sent, b.invoice_number',
        params)).fetchall()
    for r in rows:
        if not sendungsbezug_gilt(r['date']):
            continue
        item = dict(r)
        item['pruefhinweis'] = (AT_BERICHTIGUNGSHINWEIS
                               if r['kennzahl'] == '022' and r['fehlende_ust_netto_cent'] else '')
        belege.append(item)
    return belege


async def fetch_at_sendungs_prueffaelle(db: aiosqlite.Connection,
                                      window: tuple[str, str] | None = None) -> list[dict]:
    """Offene AT-Positionen: sie zählen in keiner Kennzahl und müssen sichtbar bleiben.

    Drei Quellen, alle nur für Belege mit Sendungsbezug (`sendungsbezug_gilt`):
    1. Bewegungen ohne Ledger-Eintrag und mit Herkunft AT oder unbekannt (Sendungsdatum fehlt,
       Prüfhinweis offen, Versand vor dem Stichtag). Bewegungen ab DE gehören nicht in die
       österreichische Liste, außer sie widersprechen einem Beleg mit Herkunft AT.
       AT-Herkunft mit Ziel EU oder Deutschland führt der Altpfad (Fall 1 und 3).
    2. AT-Belege ganz ohne importierte Bewegungen (Sendungsdaten nicht importiert).
    Ohne Versanddatum, oder bei Versand vor dem Stichtag, gilt das Belegdatum für das Fenster.
    """
    from app.services.vat_ledger import classify_vat_fall

    vorhanden = await (await db.execute(
        "SELECT 1 FROM sqlite_master WHERE name='woocommerce_warenbewegung'")).fetchone()
    if not vorhanden:
        return []
    p_sql, params = _period_sql(
        window, col=f"CASE WHEN w.date_sent >= '{AT_SENDUNG_AB}' THEN w.date_sent ELSE b.date END")
    rows = await (await db.execute(
        """SELECT b.invoice_number, b.date AS belegdatum, w.sendung_id, w.item_ids, w.pruefhinweis,
                  w.date_sent, w.herkunft, w.lieferland, w.netto_cent, w.steuer_cent,
                  b.netto AS beleg_netto, b.ust_amount AS beleg_ust
           FROM woocommerce_warenbewegung w
           JOIN belegtransaktion b ON b.id=w.belegtransaktion_id
           WHERE b.is_cancelled=0
             AND (COALESCE(w.herkunft, '') <> 'DE'
                  OR (w.pruefhinweis <> '' AND COALESCE(b.shipment_origin, '') = 'AT'))
             AND NOT EXISTS (SELECT 1 FROM vat_entry v WHERE v.id='ve_' || w.id)
        """ + p_sql, params)).fetchall()
    ergebnis = []
    for r in rows:
        if not sendungsbezug_gilt(r['belegdatum']):
            continue
        if classify_vat_fall(r['lieferland'], r['herkunft']) in (1, 3):
            continue
        hinweis = r['pruefhinweis']
        if not hinweis and r['date_sent'] and r['date_sent'] < AT_SENDUNG_AB:
            hinweis = 'Versand vor Q3/2026, Beleg ab Q3/2026: Zuordnung zum Quartal klären'
        ergebnis.append(dict(
            invoice_number=r['invoice_number'], sendung_id=r['sendung_id'],
            item_ids=r['item_ids'],
            # Betrag der offenen Bewegung, nicht des ganzen Belegs (Teilsendungen).
            # Nur bekannte Nullbeträge; ein unbekannter Betrag (NULL) hält die Zahllast offen.
            # und nur, wenn auch der ganze Beleg null ist (sonst z. B. Versandkosten nicht zugeordnet).
            ohne_betrag=(r['netto_cent'] == 0 and r['steuer_cent'] == 0
                         and r['beleg_netto'] == 0 and (r['beleg_ust'] or 0) == 0),
            pruefhinweis=hinweis or 'Steuerliche Einordnung der Sendung offen'))
    # AT-Belege, für die der Sendungsimport gar nichts geliefert hat.
    b_sql, b_params = _period_sql(window, col='b.date')
    ohne = await (await db.execute(
        """SELECT b.invoice_number, b.date AS belegdatum, b.netto, b.ust_amount,
                  UPPER(TRIM(COALESCE(b.billing_land, c.land))) AS land
           FROM belegtransaktion b LEFT JOIN customer c ON c.id=b.customer_id
           WHERE b.is_cancelled=0 AND b.type='income' AND b.source='woocommerce'
             AND b.shipment_origin='AT' AND COALESCE(b.netto, 0) <> 0
             AND NOT EXISTS (SELECT 1 FROM woocommerce_warenbewegung w
                              WHERE w.belegtransaktion_id=b.id)"""
        + b_sql + ' ORDER BY b.date, b.invoice_number', b_params)).fetchall()
    for r in ohne:
        if sendungsbezug_gilt(r['belegdatum']) and classify_vat_fall(r['land'], 'AT') in (2, 4):
            ergebnis.append(dict(
                invoice_number=r['invoice_number'], sendung_id=None, item_ids='',
                ohne_betrag=False,   # COALESCE(b.netto, 0) <> 0 oben: nie ein Nullbeleg
                pruefhinweis='Sendungsdaten nicht importiert; zählt in keiner AT-Kennzahl'))
    return ergebnis


async def fetch_at_uva_kennzahlen(db: aiosqlite.Connection,
                                  window: tuple[str, str] | None = None) -> dict:
    """AT-UVA-Kennzahlen der Ausgangsseite, gruppiert nach Kennzahl - additiv zu
    fetch_vat_ledger_view (das nur nach Jurisdiktion gruppiert, nicht nach Kz). Kennzahlen ohne
    Eintrag in der Periode kommen mit 0 zurück (ehrlicher Nullwert, keine erfundene Zahl).

    Fenster, die nach AT_SENDUNG_AB enden (oder fehlen), summieren dieselben Zeilen wie
    `fetch_at_rechnungsliste` (Belege ohne Sendungsbezug aus dem Altweg, Belege mit
    Sendungsbezug aus den Warenbewegungen): `steuer` bleibt die fakturierte USt, `steuer_soll`
    enthält den Berichtigungsbedarf. Fenster davor behalten Quelle und Rundung des Altwegs;
    dort klassifiziert vat_ledger.classify_vat_fall AT-Belege nur nach Kz.022, Kz.017/011
    haben im Altweg keinen Klassifikationspfad.

    Die Steuer ist die Summe der je Rechnung fakturierten Umsatzsteuer
    (belegtransaktion.ust_amount). Eine Neuberechnung aus Netto und Steuersatz kann
    bei einzeln gerundeten Positionen abweichen. Zusammenfassung und Rechnungsliste
    verwenden deshalb dieselben fakturierten Beträge.
    """
    db.row_factory = aiosqlite.Row
    if window is None or window[1] > AT_SENDUNG_AB:
        from decimal import Decimal

        belege = await fetch_at_rechnungsliste(db, window)
        kennzahlen = []
        for kz, label in (('000', 'Gesamtumsatz'), *_AT_UVA_KENNZAHL_LABELS):
            eigene = [b for b in belege if kz == '000' or b.get('kennzahl', '022') == kz]
            kennzahlen.append(dict(
                kennzahl=kz, label=label, count=len({b['id'] for b in eigene}),
                bemessung=float(sum((Decimal(str(b['netto'])) for b in eigene), Decimal(0))),
                steuer=float(sum((Decimal(str(b['ust_amount'])) for b in eigene), Decimal(0))),
                steuer_soll=float(sum((Decimal(str(b['steuer_soll'])) for b in eigene), Decimal(0)))))
        # Erfasste Vorsteuer, keine Behauptung über die Vollständigkeit des Imports.
        p_sql, params = _period_sql(window, col='b.date')
        vorsteuer = await (await db.execute(
            "SELECT COALESCE(ROUND(SUM(v.steuer),2),0) FROM vat_entry v"
            " JOIN belegtransaktion b ON b.id=v.belegtransaktion_id"
            " WHERE v.jurisdiction='AT' AND v.role='input' AND v.kennzahl='060'" + p_sql,
            params)).fetchone()
        kennzahlen.append(dict(kennzahl='060', label='Vorsteuer (erfasster Bestand)',
                               count=0, bemessung=0.0, steuer=vorsteuer[0], steuer_soll=vorsteuer[0]))
        return {'kennzahlen': kennzahlen}
    p_sql, p_params = _period_sql(window, col='b.date')
    rows = await (await db.execute(
        f"""SELECT v.kennzahl, COUNT(*) AS cnt, ROUND(SUM(v.bemessung),2) AS bemessung,
                   ROUND(SUM(b.ust_amount),2) AS steuer
            FROM vat_entry v JOIN belegtransaktion b ON v.belegtransaktion_id = b.id
            WHERE v.role='output' AND v.jurisdiction='AT'{p_sql}
            GROUP BY v.kennzahl""", p_params)).fetchall()
    by_kz = {r['kennzahl']: r for r in rows}
    kennzahlen = [
        {
            'kennzahl': kz,
            'label': label,
            'count': int(by_kz[kz]['cnt']) if kz in by_kz else 0,
            'bemessung': float(by_kz[kz]['bemessung']) if kz in by_kz else 0.0,
            'steuer': float(by_kz[kz]['steuer']) if kz in by_kz else 0.0,
        }
        for kz, label in _AT_UVA_KENNZAHL_LABELS
    ]
    return {'kennzahlen': kennzahlen}


async def fetch_at_ledger_berichtigungen(db: aiosqlite.Connection,
                                         window: tuple[str, str] | None = None) -> list[dict]:
    """Stornierte AT-Ledger-Belege (is_cancelled=1) einer Periode - eigene, gekennzeichnete
    Berichtigungs-Sektion in der AT-Rechnungsliste statt stiller Saldierung
    (belegtransaktion.is_cancelled ist das bestehende Storno-/Korrektur-Konzept, s.
    woocommerce_customer_sync.upsert_woocommerce_order_transactions).

    Gleiche Quelle wie die Rechnungsliste (fetch_belegliste + ledger_jurisdiction=='AT', s.
    tax_package_bundle_repo._build_monolith_quarterly_at_bundle): dort filtert das über den
    vat_entry-Output-Eintrag mit jurisdiction='AT' (Fall 2). rebuild_vat_entries schließt
    is_cancelled=1 aber explizit aus der Neuaufbau-Selektion aus - stornierte Belege haben also
    NIE einen vat_entry-Eintrag und können nicht darüber gefiltert werden. Deshalb wird die
    Fall-2-Klassifikation (shipment_origin='AT' UND Kundenland='AT', s. vat_ledger.classify_vat_fall)
    hier direkt auf belegtransaktion nachgebildet, statt über vat_entry zu gehen - fachlich
    dieselbe Menge, nur an der einzig möglichen Quelle für stornierte Belege ermittelt.

    P2-a (Codex-Re-Review): Zielland wie beim Rebuild COALESCE(billing_land, c.land) - sonst
    fällt der Konfliktfall (Kundenstamm DE, Order-Billing AT) bei einer Stornierung aus dieser
    Liste, obwohl er in der Rechnungsliste (P1-1) korrekt als AT geführt wird.

    P2-b (Codex-Re-Review): nur Belege, die VOR der Stornierung bereits realisiert waren, gelten
    als Berichtigung - ein Beleg, der nie über 'processing' hinauskam (nie in Kz.022 realisiert),
    ist keine Korrektur einer gemeldeten Zahllast, sondern schlicht kein Umsatz. Weder
    customer_order_snapshot NOCH payment_status sind hier verwendbar: beide spiegeln nach der
    Stornierung nur noch den aktuellen (poststornierten) Zustand
    (upsert_woocommerce_order_transactions setzt bei cancelled/refunded payment_status stets auf
    'unknown'), nie den Realisierungsstand davor.

    P1 Runde 4 (Codex-Re-Review, Folgefund zu P2-b): deshalb belegtransaktion.realisiert_am statt
    payment_status='paid' - ein dauerhafter One-Way-Marker, der beim ersten beobachteten
    payment_status='paid' gesetzt und danach NIE zurückgesetzt wird, auch nicht durch die
    Stornierung selbst (s. woocommerce_customer_sync.upsert_woocommerce_order_transactions).
    Für einen NICHT stornierten Beleg ist realisiert_am IS NOT NULL <-> payment_status='paid'
    dieselbe Grenze (realisiert_am wird im selben UPDATE gesetzt, das payment_status='paid'
    schreibt) - der P1-Rebuild-Fallback (_paid_without_snapshot_predicate) bleibt dort deshalb
    unverändert bei payment_status='paid'. Erst bei einer Stornierung laufen beide auseinander:
    payment_status wird auf 'unknown' zurückgesetzt, realisiert_am bleibt stehen - genau der
    historische Nachweis, den diese Abfrage braucht.

    Bekannte Grenze: Stornos VOR Einführung des Markers (Migration 095) haben realisiert_am=NULL
    und erscheinen deshalb nicht als Berichtigung - aus dem bisherigen Sync-Datenstand nicht
    rekonstruierbar, bewusst akzeptierte Grenze."""
    db.row_factory = aiosqlite.Row
    p_sql, p_params = _period_sql(window, col='b.date')
    rows = await (await db.execute(
        f"""SELECT b.date AS date, b.invoice_number AS invoice_number, c.name AS customer_name,
                   COALESCE(b.billing_land, c.land) AS customer_land, b.netto AS netto,
                   b.ust_amount AS ust_amount, b.source AS source, b.external_id AS external_id
            FROM belegtransaktion b LEFT JOIN customer c ON b.customer_id = c.id
            WHERE b.type='income' AND b.is_cancelled=1 AND b.shipment_origin='AT'
              AND UPPER(TRIM(COALESCE(b.billing_land, c.land)))='AT'
              AND b.realisiert_am IS NOT NULL{p_sql}
            ORDER BY b.date, b.id""", p_params)).fetchall()
    return [dict(r) for r in rows]
