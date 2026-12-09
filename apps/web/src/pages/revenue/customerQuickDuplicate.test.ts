import { describe, expect, it } from 'vitest'
import type { CustomerDuplicateCandidate } from '@/lib/api/customerDuplicates'
import { canSaveQuickDuplicate, getQuickDuplicateCandidate, quickDuplicateIsDirty, type QuickDuplicateEditorState } from './customerQuickDuplicate'

function candidate(overrides: Partial<CustomerDuplicateCandidate> = {}): CustomerDuplicateCandidate {
  return {
    review_key: 'dup-1',
    suggested_primary_customer_id: 'left',
    confidence: 0.91,
    reasons: ['same_email'],
    reason_labels: ['E-Mail identisch'],
    left_customer: {
      id: 'left',
      name: 'Erika Musterfrau',
      display_name: 'Erika',
      email: 'ada@example.test',
      phone: '+491234',
      plz: '10115',
      ort: 'Berlin',
      land: 'DE',
      status: 'active',
      external_source: 'woocommerce_sync',
      external_id: 'wc_1',
      first_order_date: '2026-01-01',
      last_order_date: '2026-02-01',
      order_count: 2,
      revenue_brutto: 100,
      testimonial_status: 'unknown',
      merged_into_customer_id: null,
    },
    right_customer: {
      id: 'right',
      name: 'Erika M.',
      display_name: 'Erika Musterfrau',
      email: 'ada@example.test',
      phone: '+491235',
      plz: '10115',
      ort: 'Berlin',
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

describe('customer quick duplicate', () => {
  it('liefert den ersten kompakten Dublettenfall fuer die Queue', () => {
    expect(getQuickDuplicateCandidate([candidate()])?.review_key).toBe('dup-1')
    expect(getQuickDuplicateCandidate([])).toBeNull()
  })

  it('erkennt Dirty-State und speicherbare Entscheidungen', () => {
    const blank: QuickDuplicateEditorState = { customerId: 'left', reviewKey: 'dup-1', action: null, reason: '' }
    const withAction: QuickDuplicateEditorState = { customerId: 'left', reviewKey: 'dup-1', action: 'merge', reason: '' }
    const withReason: QuickDuplicateEditorState = { customerId: 'left', reviewKey: 'dup-1', action: null, reason: 'prüfen' }

    expect(quickDuplicateIsDirty(blank)).toBe(false)
    expect(quickDuplicateIsDirty(withAction)).toBe(true)
    expect(quickDuplicateIsDirty(withReason)).toBe(true)
    expect(canSaveQuickDuplicate(blank)).toBe(false)
    expect(canSaveQuickDuplicate(withAction)).toBe(true)
  })
})
