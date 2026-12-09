import { describe, expect, it } from 'vitest'
import type { CustomerRow } from '@/lib/api/customers'
import type { CustomerDuplicateCandidate } from '@/lib/api/customerDuplicates'
import type { CustomerReviewSummary } from './customerReview'
import { canBatchKeepDuplicateSeparate, collectReviewQueueBatchSelection, type ReviewQueueBatchItem } from './customerReviewBatch'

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
    first_order_date: '2026-01-01',
    order_count: 1,
    revenue_netto: 100,
    revenue_brutto: 119,
    last_order_date: '2026-01-02',
    products: ['Beispielprodukt A'],
    sha_version: null,
    sha_version_auto: null,
    sha_version_override: null,
    order_history: [],
    testimonials: [],
    ...overrides,
  }
}

function summary(overrides: Partial<CustomerReviewSummary> = {}): CustomerReviewSummary {
  return {
    customerId: 'cust-1',
    customerName: 'Erika Musterfrau',
    hasDuplicateReview: false,
    hasShaReview: false,
    critical: false,
    open: false,
    duplicateCount: 0,
    maxDuplicateConfidence: 0,
    urgencyScore: 0,
    urgencyLabel: 'Kein Prüffall',
    detailLabel: 'Keine offenen Datenqualitätsfälle',
    lastRelevantDate: '2026-01-02',
    shaStatusLabel: 'Kein zugeordnetes Produkt erkannt',
    ...overrides,
  }
}

function duplicateCandidate(overrides: Partial<CustomerDuplicateCandidate> = {}): CustomerDuplicateCandidate {
  return {
    review_key: 'dup-1',
    suggested_primary_customer_id: 'cust-1',
    confidence: 0.92,
    reasons: ['same_email'],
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
      first_order_date: '2026-01-01',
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
      external_source: 'contact_seed',
      external_id: 'seed_1',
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

function item(overrides: Partial<ReviewQueueBatchItem> = {}): ReviewQueueBatchItem {
  const baseCustomer = customer()
  return {
    customer: baseCustomer,
    summary: summary(),
    duplicateCandidates: [],
    ...overrides,
  }
}

describe('customer review batch helpers', () => {
  it('erlaubt Sammel-Dubletten nur fuer einfache Einzelpaare', () => {
    expect(canBatchKeepDuplicateSeparate(item({
      summary: summary({ hasDuplicateReview: true, duplicateCount: 1, open: true }),
      duplicateCandidates: [duplicateCandidate()],
    }))).toBe(true)

    expect(canBatchKeepDuplicateSeparate(item({
      summary: summary({ hasDuplicateReview: true, duplicateCount: 2, open: true }),
      duplicateCandidates: [duplicateCandidate()],
    }))).toBe(false)

    expect(canBatchKeepDuplicateSeparate(item({
      summary: summary({ hasDuplicateReview: true, critical: true, duplicateCount: 1, open: true }),
      duplicateCandidates: [duplicateCandidate()],
    }))).toBe(false)
  })

  it('trennt Produktversion-, Dubletten- und blockierte Auswahl sauber', () => {
    const shaItem = item({
      customer: customer({ id: 'sha-1', products: ['Beispielprodukt A'] }),
      summary: summary({
        customerId: 'sha-1',
        customerName: 'Produktversion',
        hasShaReview: true,
        open: true,
        urgencyLabel: 'Produktversion fehlt',
        shaStatusLabel: 'Prüfen: Produktkauf ohne Version',
      }),
    })
    const duplicateItem = item({
      customer: customer({ id: 'dup-1', products: [] }),
      summary: summary({
        customerId: 'dup-1',
        customerName: 'Dup',
        hasDuplicateReview: true,
        duplicateCount: 1,
        open: true,
        urgencyLabel: 'Dubletten prüfen',
      }),
      duplicateCandidates: [duplicateCandidate({
        review_key: 'dup-1',
        left_customer: { ...duplicateCandidate().left_customer, id: 'dup-1' },
      })],
    })
    const blockedItem = item({
      customer: customer({ id: 'blocked-1', products: ['Beispielprodukt A'] }),
      summary: summary({
        customerId: 'blocked-1',
        customerName: 'Blocked',
        hasDuplicateReview: true,
        hasShaReview: true,
        duplicateCount: 1,
        critical: true,
        open: true,
        urgencyLabel: 'Kritisch',
      }),
      duplicateCandidates: [duplicateCandidate({
        review_key: 'dup-2',
        left_customer: { ...duplicateCandidate().left_customer, id: 'blocked-1' },
      })],
    })

    const result = collectReviewQueueBatchSelection(
      [shaItem, duplicateItem, blockedItem],
      new Set(['sha-1', 'dup-1', 'blocked-1']),
    )

    expect(result.selected).toHaveLength(3)
    expect(result.eligibleSha.map(entry => entry.customer.id)).toEqual(['sha-1'])
    expect(result.eligibleDuplicateKeep.map(entry => entry.customer.id)).toEqual(['dup-1'])
    expect(result.blocked.map(entry => entry.customer.id)).toEqual(['blocked-1'])
  })
})
