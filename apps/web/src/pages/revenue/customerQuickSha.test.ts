import { describe, expect, it } from 'vitest'
import type { CustomerRow } from '@/lib/api/customers'
import type { CustomerReviewSummary } from './customerReview'
import { canSaveQuickSha, isSimpleQuickShaCandidate, quickShaFormIsDirty } from './customerQuickSha'

function customer(overrides: Partial<CustomerRow> = {}): CustomerRow {
  return {
    product_types: { 'Beispielprodukt A': 'versioned', 'Beispielprodukt B': 'unversioned' },
    id: 'cust-1',
    name: 'Erika Musterfrau',
    display_name: null,
    email: 'ada@example.test',
    merged_into_customer_id: null,
    external_source: 'woocommerce_sync',
    external_id: 'wc_1',
    contact_person: null,
    phone: '+430000001001',
    ust_idnr: null,
    strasse: 'Main Street 1',
    plz: '1010',
    ort: 'Wien',
    land: 'AT',
    status: 'active',
    testimonial_status: 'unknown',
    notes: '',
    url: null,
    first_order_date: '2026-01-02',
    order_count: 1,
    revenue_netto: 100,
    revenue_brutto: 119,
    last_order_date: '2026-01-02',
    products: ['Beispielprodukt A'],
    sha_version: null,
    sha_version_auto: null,
    sha_version_override: null,
    order_history: [{ id: 'o1', date: '2026-01-02', order_number: '1', external_order_id: '1', status: 'completed', total_brutto: 119, currency: 'EUR', paid: true, products: ['Beispielprodukt A'] }],
    testimonials: [],
    ...overrides,
  }
}

function summary(overrides: Partial<CustomerReviewSummary> = {}): CustomerReviewSummary {
  return {
    customerId: 'cust-1',
    customerName: 'Erika Musterfrau',
    hasDuplicateReview: false,
    hasShaReview: true,
    critical: false,
    open: true,
    duplicateCount: 0,
    maxDuplicateConfidence: 0,
    urgencyScore: 180,
    urgencyLabel: 'Produktversion fehlt',
    detailLabel: 'Prüfen: Produktkauf ohne Version',
    lastRelevantDate: '2026-01-02',
    shaStatusLabel: 'Prüfen: Produktkauf ohne Version',
    ...overrides,
  }
}

describe('customer quick sha', () => {
  it('erkennt einfache Produktversionsfälle fuer den Queue-Inline-Editor', () => {
    expect(isSimpleQuickShaCandidate(customer(), summary())).toBe(true)
    expect(isSimpleQuickShaCandidate(customer(), summary({ hasDuplicateReview: true }))).toBe(false)
    expect(isSimpleQuickShaCandidate(customer({ sha_version_auto: 'V3' }), summary())).toBe(false)
  })

  it('erkennt Dirty-State und speicherbare Inline-Werte', () => {
    expect(quickShaFormIsDirty('', '')).toBe(false)
    expect(quickShaFormIsDirty('', 'V3')).toBe(true)
    expect(canSaveQuickSha('', '')).toBe(false)
    expect(canSaveQuickSha('', 'V4')).toBe(true)
    expect(canSaveQuickSha('V3', 'V3')).toBe(false)
  })
})
