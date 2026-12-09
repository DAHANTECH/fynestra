import { describe, expect, it } from 'vitest'
import type { CustomerRow } from '@/lib/api/customers'
import {
  customerHasPurchaseHistory,
  customerSourceBucket,
  customerSourceDetail,
  customerSourceLabel,
  matchesCustomerSourceFilter,
  matchesPurchaseHistoryFilter,
} from './customerSource'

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

describe('customer source', () => {
  it('klassifiziert Seed-Kontakte ohne Kaufhistorie separat', () => {
    const seeded = customer({
      external_source: 'partner_seed:kontakte_db',
      external_id: 'seed_1',
      first_order_date: null,
      order_count: 0,
      revenue_netto: 0,
      revenue_brutto: 0,
      last_order_date: null,
      order_history: [],
      products: [],
      sha_version: null,
      sha_version_auto: null,
    })

    expect(customerHasPurchaseHistory(seeded)).toBe(false)
    expect(customerSourceBucket(seeded)).toBe('seed')
    expect(customerSourceLabel(customerSourceBucket(seeded))).toBe('Seed')
    expect(customerSourceDetail(seeded)).toContain('Kontakt-Seed')
    expect(matchesPurchaseHistoryFilter(seeded, 'without')).toBe(true)
  })

  it('erkennt gemischte Kontakte aus Seed plus echten Käufen', () => {
    const mixed = customer({
      external_source: 'partner_seed|woocommerce_sync',
      external_id: 'seed_2',
    })

    expect(customerHasPurchaseHistory(mixed)).toBe(true)
    expect(customerSourceBucket(mixed)).toBe('mixed')
    expect(customerSourceLabel(customerSourceBucket(mixed))).toBe('Seed + Käufe')
    expect(customerSourceDetail(mixed)).toBe('WooCommerce + Kontakt-Seed')
    expect(matchesCustomerSourceFilter(mixed, 'mixed')).toBe(true)
  })

  it('behandelt Käufer ohne Seed als reguläre Käufer', () => {
    const buyer = customer({
      external_source: 'woocommerce_sync',
      external_id: 'wc_3',
    })

    expect(customerSourceBucket(buyer)).toBe('buyer')
    expect(matchesCustomerSourceFilter(buyer, 'buyer')).toBe(true)
    expect(matchesPurchaseHistoryFilter(buyer, 'with')).toBe(true)
  })

  it('trennt manuelle Kontakte ohne Kaufhistorie von Seed-Kontakten', () => {
    const manual = customer({
      external_source: 'manual',
      external_id: 'manual_4',
      first_order_date: null,
      order_count: 0,
      revenue_netto: 0,
      revenue_brutto: 0,
      last_order_date: null,
      order_history: [],
      products: [],
      sha_version: null,
      sha_version_auto: null,
    })

    expect(customerSourceBucket(manual)).toBe('contact')
    expect(customerSourceDetail(manual)).toBe('Manuell')
    expect(matchesCustomerSourceFilter(manual, 'seed')).toBe(false)
  })
})
