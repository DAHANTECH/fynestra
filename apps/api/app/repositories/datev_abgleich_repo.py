"""Read-only Reader fuer den DATEV-Soll-Ist-Abgleich.

Laedt die belegpflichtigen App-Vorfaelle eines Monats (belegtransaktion) sowie die komplette
DATEV-Belegliste (datev_document_export_row, Vollexport - NICHT periodengefiltert, weil
datev_import_source.period_month der Export-Zeitpunkt ist, nicht die Beleg-Periode) und
ruft den reinen Match-Kern. Schreibt nichts (kein Run, keine assignment-Persistenz).
"""

from __future__ import annotations

import aiosqlite

from app.services.datev_root_import import BELEGZEILE_VORRANG_SQL

from app.services.datev_abgleich_matcher import (
    AppBeleg,
    DatevRow,
    AbgleichResult,
    build_datev_abgleich,
)

# Belegpflichtige Klassifikationen. 'sonstige' (z.B. Bankgebuehren) bewusst ausgeklammert -
# dort ist meist kein separater Beleg DATEV-pflichtig.
_BELEGPFLICHTIG = ('rechnungseingang', 'rechnungsausgang')


async def fetch_datev_abgleich(
    db: aiosqlite.Connection, year: int, month: int
) -> AbgleichResult:
    """Gleicht die belegpflichtigen App-Belege des Monats (year/month) gegen die
    DATEV-Belegliste ab. year/month = Steuerpaket-Monatsperiode (belegtransaktion.year/month)."""
    db.row_factory = aiosqlite.Row

    # --- App-Seite: belegpflichtige Belege des Monats ---
    # brutto <> 0: Gutschriften (negativer brutto) sind belegpflichtige Dokumente und muessen
    # mitgeprueft werden (der Matcher gleicht ueber abs() ab). Nur 0/NULL-Betrag bleibt aussen
    # vor (nicht ueber Betrag matchbar, meist unvollstaendige Datensaetze).
    # ⛔ Teilbelege einer Bestellung (Migration 104, eine Rechnung, zwei Herkünfte) sind in DATEV
    # EINE Rechnung. Einzeln bestätigte die gemeinsame Rechnungsnummer jeden Teil ohne Blick auf
    # den Betrag, und ohne Nummer fände kein Teilbetrag die Gesamtsumme. Deshalb gehen sie als
    # Gruppe mit ihrer Summe in den Abgleich. MIN(id) ist das einzige Extremwert-Aggregat: nur
    # dann nimmt SQLite die übrigen Spalten verlässlich aus derselben Zeile (ein zweites MIN/MAX
    # machte die Zeile beliebig, adversarischer Review P2-5, P3).
    placeholders = ','.join('?' for _ in _BELEGPFLICHTIG)
    app_cur = await db.execute(
        f"""
        SELECT MIN(id) AS id, invoice_number, SUM(brutto) AS brutto, SUM(netto) AS netto, date,
               beleg_classification, source, description,
               SUM(CASE WHEN COALESCE(beleg_path, '') <> '' THEN 1 ELSE 0 END) AS belege
        FROM belegtransaktion
        WHERE year = ? AND month = ?
          AND beleg_classification IN ({placeholders})
          AND brutto IS NOT NULL AND brutto <> 0
          AND COALESCE(is_cancelled, 0) = 0
        GROUP BY CASE WHEN teil IS NULL THEN id ELSE source || ':' || external_id END
        ORDER BY date, id
        """,
        (year, month, *_BELEGPFLICHTIG),
    )
    app_rows = await app_cur.fetchall()
    app_belege = [
        AppBeleg(
            id=r['id'],
            invoice_number=r['invoice_number'],
            brutto=r['brutto'],
            netto=r['netto'],
            date=r['date'],
            classification=r['beleg_classification'],
            source=r['source'],
            description=r['description'],
            has_beleg=bool(r['belege']),
        )
        for r in app_rows
    ]

    # --- DATEV-Seite: Belegliste, je DATEV-Beleg EINMAL ---
    # datev_document_export_row haelt eine Zeile je (Beleg x importiertem Snapshot). Da mehrere
    # Belegexporte denselben Bestand enthalten (Vollexport + Teilexporte Rechnungseingang/-ausgang/
    # Alle/...), wuerde dieselbe DATEV-Belegzeile sonst mehrfach in den Match-Index gehen und
    # eindeutige Treffer faelschlich nach 'wahrscheinlich' druecken. beleg_id ist die stabile
    # DATEV-Beleg-Identitaet (pro beleg_id sind amount/datum konsistent) -> dedup darueber.
    # Leere beleg_id (kuenftige Importe) NICHT zusammenfassen: dann nach Zeilen-id gruppieren.
    # Welche Zeile je Beleg gilt, entscheidet BELEGZEILE_VORRANG_SQL (frischester Schnappschuss),
    # nicht die beliebige Zeile, die SQLite bei GROUP BY für nackte Spalten nimmt.
    datev_cur = await db.execute(
        f"""
        SELECT invoice_number, amount, invoice_date FROM (
            SELECT r.invoice_number, r.amount, r.invoice_date,
                   ROW_NUMBER() OVER (beleg ORDER BY {BELEGZEILE_VORRANG_SQL}) AS nr,
                   COUNT(*) OVER beleg AS anzahl
            FROM datev_document_export_row r
            LEFT JOIN datev_import_source s ON s.id = r.source_id
            WINDOW beleg AS (PARTITION BY CASE WHEN r.beleg_id IS NULL OR r.beleg_id = ''
                                               THEN r.id ELSE r.beleg_id END)
        )
        WHERE nr = anzahl
        """
    )
    datev_rows = [
        DatevRow(
            invoice_number=r['invoice_number'],
            amount=r['amount'],
            invoice_date=r['invoice_date'],
        )
        for r in await datev_cur.fetchall()
    ]

    return build_datev_abgleich(app_belege, datev_rows)
