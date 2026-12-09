import type { BookingItem, ReceiptItem } from '@/lib/api/types'

export interface ReceiptAssignmentSuggestion {
  booking: BookingItem
  score: number
  reasons: string[]
}

function normalize(value: string | null | undefined): string {
  return (value || '').toLocaleLowerCase('de-DE')
}

function includesNeedle(haystack: string, needle: string): boolean {
  return needle.length >= 3 && haystack.includes(needle)
}

function amountMatches(receipt: ReceiptItem, booking: BookingItem): boolean {
  if (receipt.gross_amount === null || receipt.gross_amount === undefined) return false
  return Math.abs(Math.abs(booking.amount) - receipt.gross_amount) < 0.01
}

export function buildReceiptAssignmentSuggestions(
  receipt: ReceiptItem,
  bookings: BookingItem[],
  limit = 6,
): ReceiptAssignmentSuggestion[] {
  const eligible = bookings.filter((booking) => booking.status === 'matched' && booking.has_expense && !booking.receipt_id)
  const vendor = normalize(receipt.vendor_name)
  const invoice = normalize(receipt.invoice_number)
  const fileHint = normalize(receipt.upload_context?.original_path || receipt.file_path)
  const receiptMonth = receipt.document_date?.slice(0, 7) || null

  return eligible
    .map((booking) => {
      const haystack = normalize(`${booking.counterparty} ${booking.purpose}`)
      let score = 0
      const reasons: string[] = []

      if (vendor && includesNeedle(haystack, vendor)) {
        score += 4
        reasons.push('Lieferant passt')
      }
      if (invoice && includesNeedle(haystack, invoice)) {
        score += 3
        reasons.push('Rechnungsnummer passt')
      }
      if (fileHint) {
        const fileTokens = fileHint.split(/[^a-z0-9]+/i).filter((token) => token.length >= 4)
        if (fileTokens.some((token) => includesNeedle(haystack, normalize(token)))) {
          score += 2
          reasons.push('Dateiname passt')
        }
      }
      if (amountMatches(receipt, booking)) {
        score += 4
        reasons.push('Betrag passt')
      }
      if (receiptMonth && booking.date.startsWith(receiptMonth)) {
        score += 1
        reasons.push('Monat passt')
      }
      if (booking.open_receipt_task_id) {
        score += 2
        reasons.push('Offene Belegaufgabe')
      }

      return { booking, score, reasons }
    })
    .sort((left, right) => {
      if (right.score !== left.score) return right.score - left.score
      return right.booking.date.localeCompare(left.booking.date)
    })
    .slice(0, limit)
}
