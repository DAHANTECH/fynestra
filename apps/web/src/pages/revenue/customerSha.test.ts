import { describe, expect, it } from 'vitest'
import type { CustomerRow } from '@/lib/api/customers'
import {
  customerHasShaPurchase,
  customerHasVersionedProductPurchase,
  effectiveCustomerShaVersion,
  getCustomerShaState,
} from './customerSha'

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
    phone: null,
    ust_idnr: null,
    strasse: null,
    plz: null,
    ort: null,
    land: 'DE',
    status: 'active',
    testimonial_status: 'unknown',
    notes: null,
    url: null,
    first_order_date: '2026-01-02',
    order_count: 1,
    revenue_netto: 100,
    revenue_brutto: 119,
    last_order_date: '2026-01-02',
    products: ['Beispielprodukt A'],
    sha_version: 'V5',
    sha_version_auto: 'V5',
    sha_version_override: null,
    order_history: [],
    testimonials: [],
    ...overrides,
  }
}

describe('customer sha', () => {
  it('verwendet die manuelle Version als effektive Version', () => {
    const row = customer({ sha_version: 'V3', sha_version_auto: 'V4', sha_version_override: 'V3' })

    expect(effectiveCustomerShaVersion(row)).toBe('V3')
    expect(getCustomerShaState(row)).toMatchObject({
      effectiveVersion: 'V3',
      automaticVersion: 'V4',
      manualVersion: 'V3',
      hasConflict: true,
      needsReview: true,
    })
  })

  it('markiert eine automatisch erkannte Version ohne Widerspruch als plausibel', () => {
    const row = customer({ sha_version: 'V3', sha_version_auto: 'V3', sha_version_override: null })

    expect(getCustomerShaState(row)).toMatchObject({
      effectiveVersion: 'V3',
      automaticVersion: 'V3',
      manualVersion: null,
      needsReview: false,
      sourceLabel: 'Automatisch erkannt',
      statusLabel: 'Plausibel',
    })
  })

  it('markiert Produktkäufe ohne ableitbare Version als Prüffall', () => {
    const row = customer({
      sha_version: null,
      sha_version_auto: null,
      sha_version_override: null,
      products: ['Beispielprodukt A'],
      order_history: [{ id: 'ord-1', external_order_id: '1', order_number: '1001', date: null, status: 'completed', paid: true, products: ['Beispielprodukt A'], total_brutto: 100, currency: 'EUR' }],
    })

    expect(customerHasShaPurchase(row)).toBe(true)
    expect(getCustomerShaState(row)).toMatchObject({
      effectiveVersion: null,
      needsReview: true,
      missingButExpected: true,
      statusLabel: 'Prüfen: Produktkauf ohne Version',
    })
  })

  it('unterscheidet zwischen allgemeinem Produktkauf und versionspflichtigem Beispielprodukt A-Kauf', () => {
    const row = customer({
      products: ['Beispielprodukt B'],
      sha_version: null,
      sha_version_auto: null,
      sha_version_override: null,
      order_history: [{ id: 'ord-2', external_order_id: '2', order_number: '1002', date: '2025-10-01', status: 'completed', paid: true, products: ['Beispielprodukt B'], total_brutto: 100, currency: 'EUR' }],
    })

    expect(customerHasShaPurchase(row)).toBe(true)
    expect(customerHasVersionedProductPurchase(row)).toBe(false)
    expect(getCustomerShaState(row)).toMatchObject({
      hasShaPurchase: true,
      hasVersionedProductPurchase: false,
      needsReview: false,
      missingButExpected: false,
      statusLabel: 'Produkt erkannt',
    })
  })
})
