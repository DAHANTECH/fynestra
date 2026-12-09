import { describe, expect, it } from 'vitest'
import type { ReceiptItem } from '@/lib/api/types'
import {
  receiptCurrentFilename,
  receiptQueueTitle,
  receiptSourceLabel,
  receiptSuggestedFilename,
} from './receiptReview'

const baseReceipt: ReceiptItem = {
  id: 'r-1',
  vendor_id: null,
  vendor_name: null,
  file_path: '/tmp/receipt-inbox/original-file.PDF',
  mime_type: 'application/pdf',
  invoice_number: 'RE-2026/15',
  document_date: '2026-06-17',
  gross_amount: 119,
  vat_amount: 19,
  status: 'pending',
  notes: null,
  created_at: '2026-06-17 10:30:00',
  upload_context: {
    source: 'receipt_inbox',
    original_path: 'Inbox/Juni/Canva Rechnung.pdf',
  },
  booking_context: {
    booking_id: 'bt-1',
    expense_id: 'exp-1',
    booking_date: '2026-06-16',
    counterparty: 'Canva Pty Ltd',
    purpose: 'Canva Pro',
    amount: -119,
    status: 'matched',
  },
}

describe('receiptReview helpers', () => {
  it('builds a stable suggested filename from real receipt context', () => {
    expect(receiptSuggestedFilename(baseReceipt)).toBe('2026-06-17_eingang_canva-pty-ltd_re-2026-15_119-00.pdf')
  })

  it('derives current filename and readable labels', () => {
    expect(receiptCurrentFilename(baseReceipt)).toBe('original-file.PDF')
    expect(receiptSourceLabel(baseReceipt)).toBe('Bulk-Beleg-Inbox')
    expect(receiptQueueTitle(baseReceipt)).toBe('RE-2026/15')
  })

  it('labels imported drive candidates explicitly', () => {
    const importedReceipt: ReceiptItem = {
      ...baseReceipt,
      upload_context: {
        source: 'google_drive_import',
        original_path: 'Google Drive/Canva Rechnung.pdf',
      },
    }

    expect(receiptSourceLabel(importedReceipt)).toBe('Google-Drive-Import')
  })

  it('falls back to stored filename context when vendor and booking are missing', () => {
    const receipt: ReceiptItem = {
      ...baseReceipt,
      vendor_name: null,
      invoice_number: null,
      document_date: null,
      gross_amount: null,
      booking_context: null,
      upload_context: null,
      file_path: '/tmp/receipt-inbox/Screenshot 2026-06-17.png',
      mime_type: 'image/png',
    }

    expect(receiptSuggestedFilename(receipt)).toBe('2026-06-17_beleg_screenshot-2026-06-17.png')
    expect(receiptSourceLabel(receipt)).toBe('Lokaler Upload')
    expect(receiptQueueTitle(receipt)).toBe('Screenshot 2026-06-17.png')
  })
})
