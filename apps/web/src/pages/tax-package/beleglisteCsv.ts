// CSV-Export der Belegliste einer Periode (StB-/DATEV-Arbeitsliste, tax-package).
//
// Ehrlichkeitsgrenzen (bewusst):
// - buildBeleglisteCsv leitet ALLES aus der bereits geladenen BeleglisteResponse ab
//   (dieselben Einzelbelege, die das Backend periodengefiltert liefert) - keine zweite
//   Wahrheit, keine Re-Aggregation der KZ-Zusammenfassung.
// - Jeder Beleg traegt seinen ehrlichen Status (de_ustva/oss/at_ledger/offen). AT-Ledger,
//   OSS (nachrichtlich) und offene Klaerungsfaelle werden NICHT verschwiegen und NICHT als
//   dt. UStVA dargestellt - sonst Schein-Vollstaendigkeit.
// - Betrag-unbekannte Belege (netto/brutto null) bleiben leer statt mit 0 erfunden zu werden.
import { csvField, csvNum } from '@/lib/csv'
import type { BeleglisteResponse, BelegItem, Period } from '@/lib/api/taxReport'

/**
 * Export freigeben, sobald die Periode ueberhaupt Belege enthaelt. Bewusst KEIN
 * einreichbar-Gate (anders als der UStVA-Export): die Belegliste ist eine Arbeits-/
 * Dokumentationsliste, die offene und nachrichtliche Faelle gerade zeigen SOLL.
 */
export function canExportBelegliste(resp: BeleglisteResponse | undefined): boolean {
  return !!resp && resp.summary.total > 0
}

// Betrag-Zelle: leer bei null (Betrag unbekannt), sonst DE-Komma-Zahl. Erfindet keine 0.
function betrag(n: number | null): string {
  return n == null ? '' : csvNum(n)
}

const HEADER = [
  'Datum', 'Belegart', 'DATEV-Belegtyp', 'Belegnummer', 'Kunde', 'Land', 'Netto (EUR)',
  'USt (EUR)', 'Brutto (EUR)', 'KZ', 'Behandlung', 'Status', 'Ledger', 'In Zahllast',
  'Konto (SKR04)', 'Konto-Name', 'Gegenkonto (SKR04)', 'BU-Schluessel', 'Kontierungsstatus',
  'Beleg-Pfad', 'Quelle', 'Externe ID', 'Versandland', 'Beschreibung',
]

function beleZeile(b: BelegItem): string {
  return [
    csvField(b.date),
    csvField('Ausgangsrechnung'),
    csvField('ausgangsrechnung'),
    csvField(b.invoice_number),
    csvField(b.customer_name),
    csvField(b.customer_land),
    csvField(betrag(b.netto)),
    csvField(betrag(b.ust_amount)),
    csvField(betrag(b.brutto)),
    csvField(b.kz),
    csvField(b.treatment),
    csvField(b.status_label),
    csvField(b.ledger_jurisdiction),
    csvField(b.in_zahllast ? 'Ja' : 'Nein'),
    csvField(b.datev_konto),
    csvField(b.datev_konto_name),
    csvField(b.datev_gegenkonto),
    csvField(b.datev_bu_schluessel),
    csvField(b.datev_kontierungsstatus),
    csvField(b.beleg_path),
    csvField(b.source),
    csvField(b.external_id),
    csvField(b.shipment_origin),
    csvField(b.description),
  ].join(';')
}

/**
 * Baut die Belegliste-CSV: Kopfblock (Zeitraum + Status-Summen + Hinweis), Leerzeile,
 * Belegtabelle. Semikolon-getrennt + CRLF (Excel-/DE-freundlich), Zahlen mit Komma.
 */
export function buildBeleglisteCsv(
  resp: BeleglisteResponse,
  meta: { periodLabel: string },
): string {
  const lines: string[] = [
    csvField('Belegliste Ausgangsumsaetze (income)'),
    [csvField('Zeitraum'), csvField(meta.periodLabel)].join(';'),
    [csvField('Belege gesamt'), csvField(String(resp.summary.total))].join(';'),
    '',
    // Status-Zusammenfassung (eine Quelle: summary.by_status aus dem Backend).
    [csvField('Status'), csvField('Anzahl'), csvField('Netto (EUR)'), csvField('USt (EUR)')].join(';'),
  ]
  for (const s of resp.summary.by_status) {
    lines.push([
      csvField(s.label),
      csvField(String(s.count)),
      csvField(csvNum(s.netto)),
      csvField(csvNum(s.ust)),
    ].join(';'))
  }
  lines.push(
    '',
    csvField('Hinweis: Diese Liste umfasst die Ausgangsseite (income); § 13b-Leistungsbezug '
      + 'und abziehbare Vorsteuer (Ausgaben, KZ 46/47/66/84/85) sind hier NICHT enthalten. '
      + 'Belegart/DATEV-Belegtyp sind stabile Sortierspalten fuer DATEV-Vorbereitung. '
      + 'Konto/Gegenkonto/BU-Schluessel werden nur aus belastbaren Quellen befuellt; '
      + 'fehlende Werte sind bewusst leer statt geraten. '
      + 'Status de_ustva = deutsche UStVA. OSS (KZ 45) und AT-Ledger sind nachrichtlich und '
      + 'NICHT Teil der deutschen Zahllast; offene Belege sind noch nicht klassifiziert '
      + '(nicht geraten). Fachliche Endkontrolle (Steuerberatung) empfohlen.'),
    '',
    HEADER.map(csvField).join(';'),
  )

  for (const b of resp.belege) {
    lines.push(beleZeile(b))
  }

  return lines.join('\r\n')
}

/**
 * Dateiname aus dem Perioden-Echo. all-time/Jahr ebenso wie Quartal/Monat (der Endpoint
 * erlaubt alle vier - der nicht-scoped Fall ist hier kein Fehler, sondern 'gesamt').
 */
export function beleglisteCsvFilename(period: Period): string {
  const base = '01_Ausgangsrechnungen_Belegliste'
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
