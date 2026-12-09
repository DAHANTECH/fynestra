import { describe, expect, it } from 'vitest'
import type { IntegrationStatus } from '@/lib/api/integrations'
import type { BookingItem } from '@/lib/api/types'
import { buildDocumentSourceReadiness, formatReadinessMonths } from './sourceReadiness'

const BASE_BOOKING: BookingItem = {
  id: 'bt-fyrst-1',
  date: '2026-01-10',
  counterparty: 'ACME GmbH',
  purpose: 'Hosting',
  amount: -12.34,
  status: 'unmatched',
  source_file: 'FYRST_2026-01.csv',
  vendor_name: null,
  has_expense: false,
  expense_id: null,
  expense_amount_netto: null,
  receipt_id: null,
  receipt_status: null,
  receipt_file_path: null,
  receipt_invoice_number: null,
  receipt_document_date: null,
  receipt_gross_amount: null,
  receipt_vat_amount: null,
}

function integration(
  service: string,
  configured: boolean,
  status: IntegrationStatus['status'],
  fields: IntegrationStatus['fields'] = [],
): IntegrationStatus {
  return {
    service,
    category: 'data',
    label: service,
    fields,
    configured,
    status,
    testable: true,
    last_tested_at: null,
    last_message: null,
  }
}

describe('sourceReadiness', () => {
  it('weist das Bankkonto aus echten Bankbewegungen als Source of Truth aus', () => {
    const sources = buildDocumentSourceReadiness([
      BASE_BOOKING,
      { ...BASE_BOOKING, id: 'bt-fyrst-2', date: '2026-02-02', amount: 100 },
      { ...BASE_BOOKING, id: 'bt-old', date: '2025-12-31', amount: -99 },
    ], [], 2026)
    const fyrst = sources.find((source) => source.id === 'fyrst_csv')

    expect(fyrst).toMatchObject({
      status: 'ready',
      configured: true,
      count: 2,
      months: [1, 2],
    })
    expect(fyrst?.capabilityBadges).toEqual(['manueller Upload', 'Bankbasis', 'Source of Truth'])
    expect(fyrst?.primaryAction).toMatchObject({
      kind: 'fyrst_upload',
      enabled: true,
    })
    expect(fyrst?.volume).toBeCloseTo(112.34)
    expect(fyrst?.coverage).toContain('Jan, Feb')
  })

  it('markiert externe Quellen ehrlich nach echter Anschlussfaehigkeit und Importgrenze', () => {
    const sources = buildDocumentSourceReadiness([], [
      integration('woocommerce', true, 'ok'),
      integration('stripe', true, 'error'),
      integration('paypal', false, 'untested'),
    ], 2026)
    const byId = Object.fromEntries(sources.map((source) => [source.id, source]))

    expect(byId.fyrst_csv).toMatchObject({ status: 'manual_ready' })
    expect(byId.fyrst_csv.primaryAction).toMatchObject({ kind: 'fyrst_upload', enabled: true })
    expect(byId.woocommerce).toMatchObject({
      status: 'configured_no_import',
      configured: true,
      capabilityBadges: ['Credentials', 'Verbindungstest', 'Order-Kontext'],
    })
    expect(byId.woocommerce.primaryAction).toMatchObject({
      kind: 'sync_source',
      enabled: true,
      service: 'woocommerce',
    })
    expect(byId.woocommerce.secondaryAction).toMatchObject({
      kind: 'test_connection',
      service: 'woocommerce',
    })
    expect(byId.woocommerce.coverage).toContain('Datenabruf')
    expect(byId.stripe).toMatchObject({
      status: 'connection_error',
      configured: true,
    })
    expect(byId.stripe.primaryAction).toMatchObject({
      kind: 'sync_source',
      enabled: true,
      service: 'stripe',
    })
    expect(byId.paypal).toMatchObject({
      status: 'needs_credentials',
      configured: false,
    })
    expect(byId.paypal.primaryAction).toMatchObject({
      kind: 'open_settings',
      enabled: true,
      service: 'paypal',
    })
    expect(byId.google_drive).toMatchObject({
      status: 'manual_ready',
      configured: false,
    })
    expect(byId.google_drive.primaryAction).toMatchObject({
      kind: 'scan_drive_inbox',
      enabled: true,
      service: 'google_drive',
    })
    expect(byId.google_drive.secondaryAction).toMatchObject({
      kind: 'open_settings',
      service: 'google_drive',
    })
    expect(byId.google_drive.coverage).toContain('Lokaler Drive-Inbox-Scan nutzt gespeicherte Settings')
  })

  it('formatiert Monatsabdeckung knapp fuer die Readiness-Liste', () => {
    expect(formatReadinessMonths([])).toBe('keine Monate')
    expect(formatReadinessMonths([1, 3, 12])).toBe('Jan, Mär, Dez')
    expect(formatReadinessMonths([1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12])).toBe('alle Monate')
  })

  it('trennt lokalen Drive-Inbox-Pfad von OAuth fuer die direkte Drive-Suche', () => {
    const sources = buildDocumentSourceReadiness([], [
      integration('google_drive', true, 'untested', [
        { key: 'local_receipt_inbox_path', label: 'Lokaler Beleg-Inbox-Ordner', secret: false, filled: true, value: '/Drive/Inbox' },
        { key: 'client_id', label: 'OAuth Client-ID', secret: false, filled: false, value: null },
        { key: 'client_secret', label: 'OAuth Client-Secret', secret: true, filled: false },
      ]),
    ], 2026)
    const drive = sources.find((source) => source.id === 'google_drive')

    expect(drive).toMatchObject({
      status: 'manual_ready',
      configured: true,
      oauthAuthorized: false,
    })
    expect(drive?.coverage).toContain('Lokaler Drive-Inbox-Pfad ist gespeichert')
    expect(drive?.primaryAction).toMatchObject({
      kind: 'scan_drive_inbox',
      enabled: true,
    })
    expect(drive?.secondaryAction).toMatchObject({
      kind: 'start_google_drive_oauth',
      enabled: false,
    })
  })
})
