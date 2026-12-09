import { describe, expect, it } from 'vitest'
import type { BookingItem, ReceiptItem } from '@/lib/api/types'
import { buildReceiptAssignmentSuggestions } from './receiptAssignment'

const receipt: ReceiptItem = {
  id: 'rec-1',
  vendor_id: 'ven-acme',
  vendor_name: 'ACME GmbH',
  file_path: '/tmp/receipt-inbox/acme-hosting.pdf',
  mime_type: 'application/pdf',
  invoice_number: 'RE-15',
  document_date: '2026-06-17',
  gross_amount: 119,
  vat_amount: 19,
  status: 'pending',
  notes: null,
  created_at: '2026-06-17 10:00:00',
  upload_context: {
    source: 'google_drive_import',
    original_path: 'Google Drive/ACME Hosting Rechnung.pdf',
    review_receipt_id: 'rec-origin',
  },
  booking_context: null,
}

const bookings: BookingItem[] = [
  {
    id: 'bt-best',
    date: '2026-06-17',
    counterparty: 'ACME GmbH',
    purpose: 'Hosting RE-15',
    amount: -119,
    status: 'matched',
    source_file: 'FYRST_2026-06.csv',
    vendor_name: 'ACME GmbH',
    has_expense: true,
    expense_id: 'exp-best',
    expense_amount_netto: 100,
    receipt_id: null,
    receipt_status: null,
    receipt_file_path: null,
    receipt_invoice_number: null,
    receipt_document_date: null,
    receipt_gross_amount: null,
    receipt_vat_amount: null,
    open_receipt_task_id: 'rt-best',
    open_receipt_task_note: 'Beleg fehlt',
  },
  {
    id: 'bt-skip-linked',
    date: '2026-06-16',
    counterparty: 'ACME GmbH',
    purpose: 'Hosting',
    amount: -119,
    status: 'matched',
    source_file: 'FYRST_2026-06.csv',
    vendor_name: 'ACME GmbH',
    has_expense: true,
    expense_id: 'exp-linked',
    expense_amount_netto: 100,
    receipt_id: 'rec-existing',
    receipt_status: 'linked',
    receipt_file_path: '/tmp/existing.pdf',
    receipt_invoice_number: 'ALT',
    receipt_document_date: '2026-06-16',
    receipt_gross_amount: 119,
    receipt_vat_amount: 19,
    open_receipt_task_id: null,
    open_receipt_task_note: null,
  },
  {
    id: 'bt-other',
    date: '2026-06-01',
    counterparty: 'Other Vendor',
    purpose: 'Something else',
    amount: -42,
    status: 'matched',
    source_file: 'FYRST_2026-06.csv',
    vendor_name: 'Other Vendor',
    has_expense: true,
    expense_id: 'exp-other',
    expense_amount_netto: 35.29,
    receipt_id: null,
    receipt_status: null,
    receipt_file_path: null,
    receipt_invoice_number: null,
    receipt_document_date: null,
    receipt_gross_amount: null,
    receipt_vat_amount: null,
    open_receipt_task_id: null,
    open_receipt_task_note: null,
  },
]

describe('buildReceiptAssignmentSuggestions', () => {
  it('prefers open matched bookings with strongest real evidence', () => {
    const suggestions = buildReceiptAssignmentSuggestions(receipt, bookings)

    expect(suggestions.map((item) => item.booking.id)).toEqual(['bt-best', 'bt-other'])
    expect(suggestions[0]?.reasons).toContain('Lieferant passt')
    expect(suggestions[0]?.reasons).toContain('Rechnungsnummer passt')
    expect(suggestions[0]?.reasons).toContain('Betrag passt')
    expect(suggestions[0]?.reasons).toContain('Offene Belegaufgabe')
  })
})
