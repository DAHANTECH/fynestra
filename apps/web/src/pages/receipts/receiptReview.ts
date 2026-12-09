import type { ReceiptItem } from '@/lib/api/types'

function transliterate(value: string): string {
  return value
    .replace(/ä/g, 'ae')
    .replace(/ö/g, 'oe')
    .replace(/ü/g, 'ue')
    .replace(/Ä/g, 'Ae')
    .replace(/Ö/g, 'Oe')
    .replace(/Ü/g, 'Ue')
    .replace(/ß/g, 'ss')
}

function sanitizeSegment(value: string): string {
  const normalized = transliterate(value)
    .replace(/\.[A-Za-z0-9]+$/u, '')
    .replace(/[^A-Za-z0-9]+/gu, '-')
    .replace(/-+/g, '-')
    .replace(/^-|-$/g, '')
  return normalized.toLowerCase()
}

function currentFileName(receipt: ReceiptItem): string | null {
  if (!receipt.file_path) return null
  const parts = receipt.file_path.split(/[\\/]/)
  return parts[parts.length - 1] || null
}

function currentFileExtension(receipt: ReceiptItem): string {
  const filename = currentFileName(receipt)
  const dotIndex = filename?.lastIndexOf('.') ?? -1
  if (!filename || dotIndex <= 0) return ''
  return filename.slice(dotIndex)
}

function fallbackLabel(receipt: ReceiptItem): string | null {
  const originalPath = receipt.upload_context?.original_path
  if (originalPath) {
    const parts = originalPath.split(/[\\/]/)
    return parts[parts.length - 1] || null
  }
  return currentFileName(receipt)
}

function amountSegment(value: number | null | undefined): string | null {
  if (value === null || value === undefined || !Number.isFinite(value)) return null
  return Math.abs(value).toFixed(2).replace('.', '-')
}

export function receiptCurrentFilename(receipt: ReceiptItem): string | null {
  return currentFileName(receipt)
}

export function receiptSuggestedFilename(receipt: ReceiptItem): string | null {
  const extension = currentFileExtension(receipt)
  if (!extension) return null

  const datePart = sanitizeSegment(
    receipt.document_date
      || receipt.booking_context?.booking_date
      || receipt.created_at.slice(0, 10),
  )
  const flowPart = receipt.booking_context
    ? receipt.booking_context.amount < 0 ? 'eingang' : 'ausgang'
    : 'beleg'
  const partySource = receipt.vendor_name
    || receipt.booking_context?.counterparty
    || fallbackLabel(receipt)
    || receipt.id
  const partyPart = sanitizeSegment(partySource) || 'beleg'
  const invoicePart = sanitizeSegment(receipt.invoice_number || '')
  const amountPart = amountSegment(receipt.gross_amount ?? receipt.booking_context?.amount)

  const parts = [datePart || 'undatiert', flowPart, partyPart]
  if (invoicePart) parts.push(invoicePart)
  if (amountPart) parts.push(amountPart)
  return `${parts.join('_')}${extension.toLowerCase()}`
}

export function receiptSourceLabel(receipt: ReceiptItem): string {
  if (receipt.upload_context?.source === 'receipt_inbox') return 'Bulk-Beleg-Inbox'
  if (receipt.upload_context?.source === 'google_drive_import') return 'Google-Drive-Import'
  if (receipt.file_path) return 'Lokaler Upload'
  return 'Manuelle Anlage'
}

export function receiptQueueTitle(receipt: ReceiptItem): string {
  return receipt.vendor_name
    || receipt.invoice_number
    || receipt.booking_context?.counterparty
    || fallbackLabel(receipt)
    || receipt.id
}
