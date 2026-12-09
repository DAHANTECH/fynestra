import { describe, expect, it } from 'vitest'
import type { CustomerRow } from '@/lib/api/customers'
import {
  customerPanelFormFromRow,
  customerPanelFormIsDirty,
  duplicateReviewConfirmLabel,
  shaReviewSaveLabel,
} from './customerPanel'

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
    sha_version: 'V5',
    sha_version_auto: 'V5',
    sha_version_override: null,
    order_history: [],
    testimonials: [],
    ...overrides,
  }
}

describe('customer panel helpers', () => {
  it('erkennt unveraenderte Formulare als sauber', () => {
    const row = customer()
    expect(customerPanelFormIsDirty(row, customerPanelFormFromRow(row))).toBe(false)
  })

  it('erkennt geaenderte Formulare als dirty', () => {
    const row = customer()
    expect(customerPanelFormIsDirty(row, {
      ...customerPanelFormFromRow(row),
      sha_version_override: 'V3',
    })).toBe(true)
  })

  it('bildet klare Abschlusslabels fuer Dubletten und Produktversionsfälle', () => {
    expect(duplicateReviewConfirmLabel({
      action: 'merge',
      currentIsPrimary: true,
      autoAdvanceReview: true,
      hasNext: true,
    })).toBe('Zusammenführen und nächsten öffnen')

    expect(duplicateReviewConfirmLabel({
      action: 'keep',
      currentIsPrimary: false,
      autoAdvanceReview: false,
      hasNext: true,
    })).toBe('Getrennt lassen')

    expect(shaReviewSaveLabel(true)).toBe('Speichern und nächsten Fall öffnen')
    expect(shaReviewSaveLabel(false)).toBe('Speichern und Prüffall abschließen')
  })
})
