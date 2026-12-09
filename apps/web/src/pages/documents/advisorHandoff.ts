import type { BookingItem } from '@/lib/api/types'
import { summarizeBookings } from './documentWorklist'

export interface AdvisorHandoffMeta {
  year: number
  scopeLabel: string
  csvFilename: string
  xlsxFilename: string
  receiptPackageFilename: string
  datevInboundEmail?: string | null
  datevOutboundEmail?: string | null
  datevOtherEmail?: string | null
}

export function buildAdvisorHandoffClipboardText(
  bookings: BookingItem[],
  meta: AdvisorHandoffMeta,
): string {
  const summary = summarizeBookings(bookings)

  return [
    'FYNESTRA Belegzentrale - Steuerberater-Uebergabe',
    `Jahr: ${meta.year}`,
    `Umfang: ${meta.scopeLabel}`,
    `Kontobewegungen: ${summary.total}`,
    `Beleg verknuepft: ${summary.receiptLinked}`,
    `Beleg fehlt: ${summary.missingReceipt}`,
    `Offen: ${summary.unmatched}`,
    `Ignoriert: ${summary.ignored}`,
    '',
    'Bereitgestellte Dateien:',
    `- Nachweis CSV: ${meta.csvFilename}`,
    `- Nachweis Excel: ${meta.xlsxFilename}`,
    `- Belegpaket ZIP: ${meta.receiptPackageFilename}`,
    '',
    'DATEV-Zieladressen:',
    `- Eingangsrechnungen: ${meta.datevInboundEmail || 'nicht hinterlegt'}`,
    `- Ausgangsrechnungen: ${meta.datevOutboundEmail || 'nicht hinterlegt'}`,
    `- Sonstige Belege: ${meta.datevOtherEmail || 'nicht hinterlegt'}`,
    '',
    'Hinweise:',
    '- Der Nachweis ist eine Arbeits- und Pruefliste aus echten FYNESTRA-Matching- und Belegdaten.',
    '- Das Belegpaket enthaelt nur lokal aufloesbare echte Receipt-Dateien.',
    '- Das Belegpaket enthaelt ausserdem eine manifest.csv mit Exportstatus und Fehlstellen.',
    '- Kein DATEV-Upload, keine Steuererklaerung, keine Steuer-Kennziffern.',
    '- Versand aus FYNESTRA erfolgt aktuell noch manuell; die Zieladressen dienen der Vorbereitung.',
  ].join('\n')
}
