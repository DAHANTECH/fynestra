import { csvField, csvNumberField } from '@/lib/csv'
import type { BookingItem } from '@/lib/api/types'
import {
  bookingAmountReconciliation,
  bookingActionHint,
  bookingDocumentTypeLabel,
  bookingHasExpense,
  bookingMatchingReview,
  bookingMatchStatusLabel,
  summarizeBookings,
} from './documentWorklist'
import { buildXlsx, type XlsxCell } from './xlsxWorkbook'

export type AdvisorEvidenceScope = 'selected' | 'filtered' | 'year'

export interface AdvisorEvidenceMeta {
  year: number
  scope: AdvisorEvidenceScope
  scopeLabel: string
  generatedAt?: string
}

interface AdvisorEvidenceRow {
  liste: string
  belegtyp: string
  position: string
  referenz: string
  betrag: number
  klassifikation: string
  buchungsstatus: string
  belegstatus: string
  belegdatei: string
  receiptId: string
  nachweisUeber: string
  abgleich: string
  abgleichDetail: string
  matchingPruefstatus: string
  matchingGrundlage: string
  kontodatum: string
  quelle: string
  kommentarFynestra: string
  notizKanzlei: string
  bookingId: string
  expenseId: string
}

const ADVISOR_HEADER = [
  'Liste',
  'Belegtyp',
  'Position',
  'Referenz / RE-/WC-Nr.',
  'Betrag (EUR)',
  'Klassifikation',
  'Buchungsstatus',
  'Belegstatus',
  'Belegdatei',
  'FYNESTRA Receipt-ID',
  'Nachweis über',
  'Abgleich',
  'Abgleichsdetail',
  'Matching-Pruefstatus',
  'Matching-Grundlage',
  'Kontodatum',
  'Quelle',
  'Kommentar FYNESTRA',
  'Notiz Kanzlei',
  'Buchungs-ID',
  'Expense-ID',
]

function evidenceStatus(booking: BookingItem): string {
  if (booking.receipt_id) return 'Beleg in FYNESTRA verknüpft'
  if (bookingHasExpense(booking)) return 'Beleg fehlt'
  if (booking.status === 'ignored') return 'Ignoriert dokumentiert'
  return 'Noch nicht zugeordnet'
}

function evidenceProof(booking: BookingItem): string {
  if (booking.receipt_id) return 'Echter Receipt-Link über bank_transaction -> expense -> receipt'
  if (bookingHasExpense(booking)) return 'Echte Expense vorhanden, Receipt-Link fehlt'
  if (booking.status === 'ignored') return 'Bankbewegung ist als ignoriert dokumentiert'
  return 'Bankbewegung noch ohne Expense-Link'
}

function evidenceClassification(booking: BookingItem): string {
  if (booking.receipt_id) return 'Kontobewegung mit Beleg'
  if (bookingHasExpense(booking)) return 'Kontobewegung mit fehlendem Beleg'
  if (booking.status === 'ignored') return 'Ignoriert dokumentiert'
  return 'Offene Kontobewegung'
}

function receiptFileLabel(booking: BookingItem): string {
  const filePath = booking.receipt_file_path
  if (filePath) {
    const parts = filePath.split(/[\\/]/)
    return parts[parts.length - 1] || filePath
  }
  return ''
}

function invoiceLabel(booking: BookingItem): string {
  return booking.receipt_invoice_number || booking.receipt_id || ''
}

function referenceLabel(booking: BookingItem): string {
  return invoiceLabel(booking) || booking.id
}

function toAdvisorRows(bookings: BookingItem[]): AdvisorEvidenceRow[] {
  return bookings.map((booking) => {
    const reconciliation = bookingAmountReconciliation(booking)
    const matchingReview = bookingMatchingReview(booking)
    return {
      liste: 'Belegzentrale Kontobewegungen',
      belegtyp: bookingDocumentTypeLabel(booking),
      position: booking.counterparty || 'Keine Gegenpartei',
      referenz: referenceLabel(booking),
      betrag: booking.amount,
      klassifikation: evidenceClassification(booking),
      buchungsstatus: bookingMatchStatusLabel(booking),
      belegstatus: evidenceStatus(booking),
      belegdatei: receiptFileLabel(booking),
      receiptId: booking.receipt_id ?? '',
      nachweisUeber: evidenceProof(booking),
      abgleich: reconciliation.label,
      abgleichDetail: reconciliation.detail,
      matchingPruefstatus: matchingReview.label,
      matchingGrundlage: matchingReview.detail,
      kontodatum: booking.date,
      quelle: booking.source_file,
      kommentarFynestra: [
        booking.purpose || '',
        bookingActionHint(booking),
        booking.open_receipt_task_note ? `Belegaufgabe: ${booking.open_receipt_task_note}` : '',
      ].filter(Boolean).join(' | '),
      notizKanzlei: '',
      bookingId: booking.id,
      expenseId: booking.expense_id ?? '',
    }
  })
}

export function advisorEvidenceFilename(
  year: number,
  scope: AdvisorEvidenceScope,
  extension: 'csv' | 'xlsx',
): string {
  return `FYNESTRA_Steuerberater_Belegnachweis_${year}_${scope}.${extension}`
}

export function buildAdvisorEvidenceCsv(bookings: BookingItem[], meta: AdvisorEvidenceMeta): string {
  const summary = summarizeBookings(bookings)
  const rows = toAdvisorRows(bookings)
  const lines = [
    csvField('FYNESTRA Steuerberater-Belegnachweis'),
    [csvField('Jahr'), csvField(String(meta.year))].join(';'),
    [csvField('Umfang'), csvField(meta.scopeLabel)].join(';'),
    [csvField('Erzeugt am'), csvField(meta.generatedAt ?? new Date().toISOString())].join(';'),
    [csvField('Positionen'), csvField(String(summary.total))].join(';'),
    [csvField('Summe EUR'), csvNumberField(summary.totalAmount)].join(';'),
    [csvField('Beleg verknuepft'), csvField(String(summary.receiptLinked))].join(';'),
    [csvField('Beleg fehlt'), csvField(String(summary.missingReceipt))].join(';'),
    [csvField('Offen'), csvField(String(summary.unmatched))].join(';'),
    [csvField('Ignoriert'), csvField(String(summary.ignored))].join(';'),
    '',
    csvField('Hinweis: Dieser Nachweis ist eine Arbeitsliste aus echten FYNESTRA-Matching- und Belegdaten. Er ist kein DATEV-Upload, keine Steuererklaerung und erzeugt keine Steuer-Kennziffern.'),
    '',
    ADVISOR_HEADER.map(csvField).join(';'),
  ]

  for (const row of rows) {
    lines.push([
      csvField(row.liste),
      csvField(row.belegtyp),
      csvField(row.position),
      csvField(row.referenz),
      csvNumberField(row.betrag),
      csvField(row.klassifikation),
      csvField(row.buchungsstatus),
      csvField(row.belegstatus),
      csvField(row.belegdatei),
      csvField(row.receiptId),
      csvField(row.nachweisUeber),
      csvField(row.abgleich),
      csvField(row.abgleichDetail),
      csvField(row.matchingPruefstatus),
      csvField(row.matchingGrundlage),
      csvField(row.kontodatum),
      csvField(row.quelle),
      csvField(row.kommentarFynestra),
      csvField(row.notizKanzlei),
      csvField(row.bookingId),
      csvField(row.expenseId),
    ].join(';'))
  }

  return lines.join('\r\n')
}

function parseIsoDate(value: string): Date | string {
  const match = value.match(/^(\d{4})-(\d{2})-(\d{2})$/)
  if (!match) return value
  const year = Number(match[1])
  const month = Number(match[2])
  const day = Number(match[3])
  const date = new Date(Date.UTC(year, month - 1, day))
  if (date.getUTCFullYear() !== year || date.getUTCMonth() !== month - 1 || date.getUTCDate() !== day) {
    return value
  }
  return date
}

function statusStyle(row: AdvisorEvidenceRow): number {
  if (row.receiptId) return 7
  if (row.belegstatus === 'Beleg fehlt') return 8
  return 6
}

function c(value: XlsxCell['value'], style = 6): XlsxCell {
  return { value, style }
}

export function buildAdvisorEvidenceXlsx(bookings: BookingItem[], meta: AdvisorEvidenceMeta): Uint8Array {
  const summary = summarizeBookings(bookings)
  const rows = toAdvisorRows(bookings)
  const generatedAt = meta.generatedAt ?? new Date().toISOString()
  const sheetRows: XlsxCell[][] = [
    [c('FYNESTRA Steuerberater-Belegnachweis', 1)],
    [c('Arbeitsliste aus echten FYNESTRA-Matching- und Belegdaten. Kein DATEV-Upload, keine Steuererklaerung, keine Steuer-Kennziffern.', 2)],
    [],
    [c('Jahr', 3), c(String(meta.year), 6), c('Umfang', 3), c(meta.scopeLabel, 6), c('Erzeugt am', 3), c(generatedAt, 6)],
    [c('Positionen', 3), c(summary.total, 6), c('Summe EUR', 3), c(summary.totalAmount, 5), c('Beleg verknüpft', 3), c(summary.receiptLinked, 6)],
    [c('Beleg fehlt', 3), c(summary.missingReceipt, 6), c('Offen', 3), c(summary.unmatched, 6), c('Ignoriert', 3), c(summary.ignored, 6)],
    [c('Spaltenmodell', 3), c('Liste, Belegtyp, Position, Referenz, Betrag, Klassifikation, Buchungsstatus, Belegstatus, Belegdatei, FYNESTRA Receipt-ID, Nachweis, Kommentar und Kanzlei-Notiz nach Kanzlei-Logik.', 6)],
    [],
    ADVISOR_HEADER.map((header) => c(header, 3)),
  ]

  for (const row of rows) {
    sheetRows.push([
      c(row.liste),
      c(row.belegtyp),
      c(row.position),
      c(row.referenz),
      c(row.betrag, 5),
      c(row.klassifikation),
      c(row.buchungsstatus),
      c(row.belegstatus, statusStyle(row)),
      c(row.belegdatei),
      c(row.receiptId),
      c(row.nachweisUeber),
      c(row.abgleich),
      c(row.abgleichDetail),
      c(row.matchingPruefstatus),
      c(row.matchingGrundlage),
      c(parseIsoDate(row.kontodatum), 4),
      c(row.quelle),
      c(row.kommentarFynestra),
      c(row.notizKanzlei),
      c(row.bookingId),
      c(row.expenseId),
    ])
  }

  return buildXlsx({
    name: 'Belegnachweis',
    rows: sheetRows,
    frozenRows: 9,
    autoFilterRow: 9,
    columnWidths: [28, 20, 30, 24, 14, 28, 18, 30, 30, 24, 44, 18, 34, 24, 36, 12, 22, 52, 28, 24, 24],
  })
}
