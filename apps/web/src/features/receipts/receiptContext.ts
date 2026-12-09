export interface ReceiptBookingContext {
  bookingId: string
  bookingDate: string
  bookingAmount: string
  counterparty: string
}

export interface ReceiptInitialValues {
  document_date?: string
  gross_amount?: string
  notes?: string
}

const ISO_DATE_RE = /^\d{4}-\d{2}-\d{2}$/

export function parseReceiptBookingContext(params: URLSearchParams): ReceiptBookingContext | null {
  const bookingId = params.get('booking_id')?.trim()
  if (!bookingId) return null

  return {
    bookingId,
    bookingDate: params.get('booking_date')?.trim() ?? '',
    bookingAmount: params.get('booking_amount')?.trim() ?? '',
    counterparty: params.get('booking_counterparty')?.trim() ?? '',
  }
}

export function receiptInitialValuesFromBookingContext(context: ReceiptBookingContext): ReceiptInitialValues {
  return {
    document_date: ISO_DATE_RE.test(context.bookingDate) ? context.bookingDate : undefined,
    gross_amount: formatAbsoluteAmount(context.bookingAmount),
    notes: buildBookingContextNotes(context),
  }
}

function formatAbsoluteAmount(raw: string): string | undefined {
  const normalized = raw.trim().replace(/\s/g, '').replace(',', '.')
  if (!normalized) return undefined

  const value = Number(normalized)
  if (!Number.isFinite(value)) return undefined

  return Math.abs(value).toLocaleString('de-DE', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
    useGrouping: false,
  })
}

function buildBookingContextNotes(context: ReceiptBookingContext): string {
  const lines = [
    'Bankkontext aus Belegzentrale',
    `Buchungs-ID: ${context.bookingId}`,
  ]

  if (context.bookingDate) lines.push(`Buchungsdatum: ${context.bookingDate}`)
  if (context.counterparty) lines.push(`Gegenpartei: ${context.counterparty}`)
  if (context.bookingAmount) lines.push(`Bankbetrag: ${context.bookingAmount} EUR`)

  return lines.join('\n')
}
