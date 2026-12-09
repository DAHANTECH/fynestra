import { describe, expect, it } from 'vitest'
import type { IntegrationStatus } from '@/lib/api/integrations'
import type { ReceiptItem } from '@/lib/api/types'
import { buildReceiptSourceSearchPlans } from './receiptSourceSearch'

const integrations: IntegrationStatus[] = [
  {
    service: 'gmail',
    category: 'data',
    label: 'Gmail',
    fields: [],
    configured: true,
    status: 'ok',
    testable: true,
  },
  {
    service: 'google_drive',
    category: 'data',
    label: 'Google Drive',
    fields: [],
    configured: true,
    oauth_authorized: true,
    status: 'untested',
    testable: true,
  },
  {
    service: 'hubspot',
    category: 'data',
    label: 'HubSpot',
    fields: [],
    configured: false,
    status: 'untested',
    testable: true,
  },
]

const receipt: ReceiptItem = {
  id: 'r-1',
  vendor_id: null,
  vendor_name: 'Canva Pty Ltd',
  file_path: '/tmp/receipt-inbox/2026-06-17_canva.pdf',
  mime_type: 'application/pdf',
  invoice_number: 'RE-2026-15',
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

describe('buildReceiptSourceSearchPlans', () => {
  it('creates source-specific queries and connector states from real receipt context', () => {
    const plans = buildReceiptSourceSearchPlans(receipt, integrations)

    expect(plans).toHaveLength(3)
    expect(plans[0]).toMatchObject({
      service: 'gmail',
      connectorStatus: 'ready',
      inAppSearchAvailable: true,
    })
    expect(plans[0].queries[0].query).toContain('has:attachment')
    expect(plans[0].queries[0].openUrl).toContain('mail.google.com')

    expect(plans[1]).toMatchObject({
      service: 'google_drive',
      connectorStatus: 'configured',
      inAppSearchAvailable: true,
    })
    expect(plans[1].queries.some((query) => query.query.includes('RE-2026-15'))).toBe(true)

    expect(plans[2]).toMatchObject({
      service: 'hubspot',
      connectorStatus: 'missing',
      inAppSearchAvailable: false,
    })
    expect(plans[2].queries[0].query).toBe('Canva Pty Ltd')
  })

  it('drops empty query variants and falls back to filename-derived search terms', () => {
    const minimalReceipt: ReceiptItem = {
      ...receipt,
      vendor_name: null,
      invoice_number: null,
      document_date: null,
      gross_amount: null,
      upload_context: null,
      booking_context: null,
      file_path: '/tmp/receipt-inbox/Screenshot 2026-06-17.png',
      mime_type: 'image/png',
    }

    const plans = buildReceiptSourceSearchPlans(minimalReceipt, integrations)
    const drivePlan = plans.find((plan) => plan.service === 'google_drive')

    expect(drivePlan?.queries).toHaveLength(1)
    expect(drivePlan?.queries[0].query).toBe('"Screenshot 2026 06 17"')
  })
})
