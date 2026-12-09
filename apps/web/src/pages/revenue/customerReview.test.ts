import { describe, expect, it } from 'vitest'
import type { CustomerRow } from '@/lib/api/customers'
import type { CustomerDuplicateCandidate } from '@/lib/api/customerDuplicates'
import {
  adjacentReviewCustomerId,
  customerReviewGuidance,
  compareCustomerReviewSummaries,
  getCustomerReviewSummary,
  matchesCustomerReviewFocus,
} from './customerReview'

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

function duplicateCandidate(overrides: Partial<CustomerDuplicateCandidate> = {}): CustomerDuplicateCandidate {
  return {
    review_key: 'dup-1',
    suggested_primary_customer_id: 'cust-1',
    confidence: 0.94,
    reasons: ['email_exact'],
    reason_labels: ['E-Mail identisch'],
    left_customer: {
      id: 'cust-1',
      name: 'Erika Musterfrau',
      display_name: null,
      email: 'ada@example.test',
      phone: null,
      plz: null,
      ort: null,
      land: 'DE',
      status: 'active',
      external_source: 'woocommerce_sync',
      external_id: 'wc_1',
      first_order_date: '2026-01-02',
      last_order_date: '2026-01-02',
      order_count: 1,
      revenue_brutto: 119,
      testimonial_status: 'unknown',
      merged_into_customer_id: null,
    },
    right_customer: {
      id: 'cust-2',
      name: 'Erika M.',
      display_name: null,
      email: 'ada@example.test',
      phone: null,
      plz: null,
      ort: null,
      land: 'DE',
      status: 'active',
      external_source: 'manual',
      external_id: 'manual_1',
      first_order_date: null,
      last_order_date: null,
      order_count: 0,
      revenue_brutto: 0,
      testimonial_status: 'unknown',
      merged_into_customer_id: null,
    },
    ...overrides,
  }
}

describe('customer review', () => {
  it('stuft kombinierte Dubletten- und Produktversion-Fälle als kritisch ein', () => {
    const row = customer({
      sha_version: 'V3',
      sha_version_auto: 'V4',
      sha_version_override: 'V3',
    })

    const summary = getCustomerReviewSummary(row, [duplicateCandidate()])

    expect(summary).toMatchObject({
      open: true,
      critical: true,
      hasDuplicateReview: true,
      hasShaReview: true,
      urgencyLabel: 'Kritisch',
    })
    expect(matchesCustomerReviewFocus(summary, 'critical')).toBe(true)
  })

  it('erkennt reine Produktversion-Prüffälle ohne Dubletten', () => {
    const row = customer({
      sha_version: null,
      sha_version_auto: null,
      sha_version_override: null,
      products: ['Beispielprodukt A'],
      order_history: [{ id: 'ord-1', external_order_id: '1', order_number: '1001', date: '2026-01-02', status: 'completed', paid: true, products: ['Beispielprodukt A'], total_brutto: 100, currency: 'EUR' }],
    })

    const summary = getCustomerReviewSummary(row, [])

    expect(summary).toMatchObject({
      open: true,
      hasDuplicateReview: false,
      hasShaReview: true,
      urgencyLabel: 'Produktversion fehlt',
    })
    expect(matchesCustomerReviewFocus(summary, 'sha')).toBe(true)
    expect(matchesCustomerReviewFocus(summary, 'duplicate')).toBe(false)
  })

  it('sortiert kritische Fälle vor einfachen Prüffällen', () => {
    const critical = getCustomerReviewSummary(customer({
      name: 'Max Mustermann',
      sha_version: 'V3',
      sha_version_auto: 'V4',
      sha_version_override: 'V3',
      last_order_date: '2026-06-01',
    }), [duplicateCandidate()])
    const shaOnly = getCustomerReviewSummary(customer({
      name: 'Musterkunde C',
      sha_version: null,
      sha_version_auto: null,
      sha_version_override: null,
      products: ['Beispielprodukt A'],
      order_history: [{ id: 'ord-2', external_order_id: '2', order_number: '1002', date: '2026-06-02', status: 'completed', paid: true, products: ['Beispielprodukt A'], total_brutto: 100, currency: 'EUR' }],
      last_order_date: '2026-06-02',
    }), [])

    expect(compareCustomerReviewSummaries(critical, shaOnly)).toBeLessThan(0)
  })

  it('liefert den benachbarten Prüffall für serielle Navigation', () => {
    expect(adjacentReviewCustomerId(['a', 'b', 'c'], 'b', 1)).toBe('c')
    expect(adjacentReviewCustomerId(['a', 'b', 'c'], 'b', -1)).toBe('a')
    expect(adjacentReviewCustomerId(['a', 'b', 'c'], 'c', 1)).toBeNull()
  })

  it('liefert konkrete Handlungsempfehlungen für kritische Prüffälle', () => {
    const summary = getCustomerReviewSummary(customer({
      sha_version: 'V3',
      sha_version_auto: 'V4',
      sha_version_override: 'V3',
    }), [duplicateCandidate()])

    expect(customerReviewGuidance(summary)).toMatchObject({
      recommendation: expect.stringContaining('führenden Kontakt'),
      nextAction: expect.stringContaining('Hauptkontakt'),
    })
  })
})
