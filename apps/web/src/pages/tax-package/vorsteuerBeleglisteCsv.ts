// CSV-Export der Vorsteuer-Belegliste einer Periode (StB-/DATEV-Arbeitsliste, tax-package).
// Das expense-seitige Gegenstueck zu beleglisteCsv.ts (income).
//
// Ehrlichkeitsgrenzen (bewusst):
// - buildVorsteuerBeleglisteCsv leitet ALLES aus der bereits geladenen VorsteuerBeleglisteResponse
//   ab (dieselben Einzelbelege, die das Backend periodengefiltert liefert) - keine zweite Wahrheit,
//   keine Re-Aggregation der KZ-66-Summe. summary.kz66_total entspricht exakt dem Vorsteuer-Wert
//   (KZ 66) von /tax-report/classification.
// - Jeder Beleg traegt seinen ehrlichen Status. review_auslands_ust und privat_ausgeschlossen
//   tragen USt, aber KEINEN Vorsteuerabzug - sie werden NICHT als abziehbar dargestellt und NICHT
//   verschwiegen (sonst Schein-Vollstaendigkeit in die eine oder andere Richtung).
// - Gewichtete und volle Vorsteuer stehen getrennt, damit ein gemischter
//   betrieblicher Nutzungsanteil korrekt sichtbar bleibt.
// - Betrag-unbekannte Felder (netto/brutto/ust null) bleiben leer statt mit 0 erfunden zu werden.
import { csvField, csvNum } from '@/lib/csv'
import type { VorsteuerBeleglisteResponse, VorsteuerBelegItem, Period } from '@/lib/api/taxReport'

/**
 * Export freigeben, sobald die Periode ueberhaupt Vorsteuer-Belege enthaelt. Bewusst KEIN
 * einreichbar-Gate (wie die income-Belegliste): die Liste ist eine Arbeits-/Dokumentationsliste,
 * die offene/nicht-abziehbare Faelle gerade zeigen SOLL.
 */
export function canExportVorsteuerBelegliste(resp: VorsteuerBeleglisteResponse | undefined): boolean {
  return !!resp && resp.summary.total > 0
}

// Betrag-Zelle: leer bei null (unbekannt), sonst DE-Komma-Zahl. Erfindet keine 0.
function betrag(n: number | null): string {
  return n == null ? '' : csvNum(n)
}

// Satz als Prozent (0.19 -> "19,00%"); leer bei null.
function satz(n: number | null): string {
  return n == null ? '' : `${csvNum(n * 100)}%`
}

const HEADER = [
  'Datum', 'Belegart', 'DATEV-Belegtyp', 'Belegnummer', 'Lieferant', 'Land', 'Netto (EUR)',
  'USt gebucht (EUR)', 'Brutto (EUR)', 'Satz', 'biz_share', 'Vorsteuer gewichtet (EUR)',
  'Vorsteuer voll (EUR)', 'Status', 'KZ', 'Konto (SKR04)', 'Konto-Name', 'Gegenkonto (SKR04)',
  'BU-Schluessel', 'Kontierungsstatus', 'Beleg-Pfad', 'Quelle', 'Externe ID', 'Beschreibung',
]

function belegZeile(b: VorsteuerBelegItem): string {
  return [
    csvField(b.date),
    csvField('Eingangsrechnung'),
    csvField('eingangsrechnung'),
    csvField(b.invoice_number),
    csvField(b.vendor_name),
    csvField(b.vendor_land),
    csvField(betrag(b.netto)),
    csvField(betrag(b.ust_amount)),
    csvField(betrag(b.brutto)),
    csvField(satz(b.rate)),
    csvField(csvNum(b.biz_share)),
    csvField(csvNum(b.vorsteuer_gewichtet)),
    csvField(csvNum(b.vorsteuer_voll)),
    csvField(b.status_label),
    csvField(b.kz),
    csvField(b.datev_konto),
    csvField(b.datev_konto_name),
    csvField(b.datev_gegenkonto),
    csvField(b.datev_bu_schluessel),
    csvField(b.datev_kontierungsstatus),
    csvField(b.beleg_path),
    csvField(b.source),
    csvField(b.external_id),
    csvField(b.description),
  ].join(';')
}

/**
 * Baut die Vorsteuer-Belegliste-CSV: Kopfblock (Zeitraum + KZ-66/61-Summen + Status-Summen +
 * Hinweis), Leerzeile, Belegtabelle. Semikolon-getrennt + CRLF (Excel-/DE-freundlich).
 */
export function buildVorsteuerBeleglisteCsv(
  resp: VorsteuerBeleglisteResponse,
  meta: { periodLabel: string },
): string {
  const s = resp.summary
  const lines: string[] = [
    csvField('Vorsteuer-Belegliste (Ausgaben, KZ 66 / KZ 61)'),
    [csvField('Zeitraum'), csvField(meta.periodLabel)].join(';'),
    [csvField('Belege gesamt'), csvField(String(s.total))].join(';'),
    [csvField('Abziehbare Vorsteuer KZ 66 (gewichtet)'), csvField(csvNum(s.kz66_total))].join(';'),
    [csvField('i.g.-Erwerb Vorsteuer KZ 61 (gewichtet)'), csvField(csvNum(s.igerwerb_vorsteuer_kz61))].join(';'),
    '',
    // Status-Zusammenfassung (eine Quelle: summary.by_status aus dem Backend).
    [
      csvField('Status'), csvField('Anzahl'), csvField('Vorsteuer gewichtet (EUR)'),
      csvField('Vorsteuer voll (EUR)'), csvField('USt betroffen (EUR)'),
    ].join(';'),
  ]
  for (const st of s.by_status) {
    lines.push([
      csvField(st.label),
      csvField(String(st.count)),
      csvField(csvNum(st.vorsteuer_gewichtet)),
      csvField(csvNum(st.vorsteuer_voll)),
      csvField(csvNum(st.ust_betroffen)),
    ].join(';'))
  }
  lines.push(
    '',
    csvField('Hinweis: Diese Liste umfasst die Vorsteuerseite (Ausgaben). KZ 66 = abziehbare '
      + 'Vorsteuer (Inland + § 13b-Abzug), KZ 61 = Vorsteuerabzug aus i.g. Erwerb (separat, nicht '
      + 'in KZ 66). Die § 13b-Steuerschuld (KZ 46/47/84/85) liegt auf der Ausgangsseite und ist hier '
      + 'NICHT enthalten. Belegart/DATEV-Belegtyp sind stabile Sortierspalten fuer DATEV-Vorbereitung. '
      + 'Sachkonto kommt nur aus category_account_map/account; Gegenkonto und BU-Schluessel bleiben '
      + 'leer, solange kein Buchungsjournal diese Werte belastbar liefert. '
      + 'review_auslands_ust (ausländische USt) und privat_ausgeschlossen tragen USt, '
      + 'sind aber NICHT abziehbar (Vorsteuer = 0). biz_share-gewichteter und voller Betrag sind '
      + 'getrennt ausgewiesen. Fachliche Endkontrolle (Steuerberatung) empfohlen.'),
    '',
    HEADER.map(csvField).join(';'),
  )

  for (const b of resp.belege) {
    lines.push(belegZeile(b))
  }

  return lines.join('\r\n')
}

/**
 * Dateiname aus dem Perioden-Echo. all-time/Jahr ebenso wie Quartal/Monat (der Endpoint
 * erlaubt alle vier - der nicht-scoped Fall ist 'gesamt', kein Fehler).
 */
export function vorsteuerBeleglisteCsvFilename(period: Period): string {
  const base = '02_Eingangsrechnungen_Vorsteuer'
  if (period.month != null && period.year != null) {
    return `${period.year}-${String(period.month).padStart(2, '0')}_${base}.csv`
  }
  if (period.quarter != null && period.year != null) {
    return `${period.year}-Q${period.quarter}_${base}.csv`
  }
  if (period.year != null) {
    return `${period.year}_${base}.csv`
  }
  return `gesamt_${base}.csv`
}
