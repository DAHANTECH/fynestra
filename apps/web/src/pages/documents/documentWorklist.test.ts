import { describe, expect, it } from 'vitest'
import type { BookingItem } from '@/lib/api/types'
import {
  bookingAmountReconciliation,
  bookingMatchingReview,
  buildDocumentEvidenceCsv,
  defaultDocumentPeriodFilter,
  documentPeriodRange,
  documentEvidenceFilename,
  filterBookings,
  filterBookingsByIds,
  paginateBookings,
  rowDetailsVisible,
  sortBookings,
  summarizeBookings,
  summarizeSources,
  bookingDocumentType,
  bookingDocumentTypeLabel,
  bookingUsageCategory,
  bookingUsageCategoryLabel,
  bookingMatchStatusLabel,
  bookingReceiptStatusLabel,
  focusedBookingForDetail,
  matchingBulkScopeBookings,
  matchingReviewBulkPlan,
  matchSuggestionFlow,
  type DocumentFilters,
} from './documentWorklist'

const BOOKINGS: BookingItem[] = [
  {
    id: 'b-1',
    date: '2026-01-10',
    counterparty: 'Stripe Payments',
    purpose: 'Auszahlung Januar',
    amount: 238.7,
    status: 'matched',
    source_file: 'FYRST_2026-01.csv',
    vendor_name: 'Stripe',
    expense_cost_type: 'BETRIEBSAUSG',
    has_expense: true,
    expense_id: 'exp-stripe-jan',
    expense_amount_netto: 238.7,
    receipt_id: 'rec-stripe-jan',
    receipt_status: 'linked',
    receipt_file_path: '/receipts/stripe-jan.pdf',
    receipt_invoice_number: 'STRIPE-JAN',
    receipt_document_date: '2026-01-10',
    receipt_gross_amount: 238.7,
    receipt_vat_amount: 0,
  },
  {
    id: 'b-2',
    date: '2026-01-12',
    counterparty: 'Privatentnahme',
    purpose: 'Umbuchung',
    amount: -100,
    status: 'ignored',
    source_file: 'FYRST_2026-01.csv',
    vendor_name: null,
    expense_cost_type: null,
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
  },
  {
    id: 'b-3',
    date: '2026-02-02',
    counterparty: 'Hetzner Online',
    purpose: 'Server Februar',
    amount: -42.5,
    status: 'unmatched',
    source_file: 'FYRST_2026-02.csv',
    vendor_name: null,
    expense_cost_type: null,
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
  },
  {
    id: 'b-4',
    date: '2026-02-03',
    counterparty: 'Unvollständiger Match',
    purpose: 'Matched ohne Anbieter',
    amount: -10,
    status: 'matched',
    source_file: 'FYRST_2026-02.csv',
    vendor_name: null,
    expense_cost_type: 'GEMISCHT',
    has_expense: true,
    expense_id: 'exp-incomplete',
    expense_amount_netto: 10,
    receipt_id: null,
    receipt_status: null,
    receipt_file_path: null,
    receipt_invoice_number: null,
    receipt_document_date: null,
    receipt_gross_amount: null,
    receipt_vat_amount: null,
  },
]

function filters(overrides: Partial<DocumentFilters> = {}): DocumentFilters {
  return {
    search: '',
    status: '',
    source: '',
    reconciliation: '',
    matchingReview: '',
    documentType: '',
    usageCategory: '',
    period: defaultDocumentPeriodFilter(2026),
    ...overrides,
  }
}

describe('documentWorklist', () => {
  it('filtert Status, Quelle und Suche kombiniert', () => {
    const result = filterBookings(BOOKINGS, filters({
      search: 'stripe',
      status: 'matched',
      source: 'FYRST_2026-01.csv',
    }))

    expect(result.map((booking) => booking.id)).toEqual(['b-1'])
  })

  it('erkennt fee-sensitive Auszahlungen und filtert danach', () => {
    const feeBooking: BookingItem = {
      ...BOOKINGS[0],
      id: 'b-fee',
      purpose: 'Stripe payout after fees',
      amount: 232.9,
      receipt_gross_amount: 238.7,
    }

    expect(bookingAmountReconciliation(BOOKINGS[0])).toMatchObject({
      status: 'exact',
      label: 'Betrag passt',
      delta: 0,
    })
    expect(bookingAmountReconciliation(feeBooking)).toMatchObject({
      status: 'fee_gap',
      label: 'Fee-Hinweis',
      paymentProvider: 'stripe',
      delta: -5.8,
    })
    expect(bookingAmountReconciliation(BOOKINGS[3])).toMatchObject({
      status: 'exact',
      label: 'Netto passt',
      referenceLabel: 'Expense netto',
    })

    const result = filterBookings([...BOOKINGS, feeBooking], filters({
      status: 'matched',
      reconciliation: 'fee_gap',
    }))

    expect(result.map((booking) => booking.id)).toEqual(['b-fee'])
  })

  it('bevorzugt echten Payment-Source-Kontext vor der lokalen Fee-Heuristik', () => {
    const feeBooking: BookingItem = {
      ...BOOKINGS[0],
      id: 'b-paypal-context',
      counterparty: 'PayPal Europe',
      purpose: 'Auszahlung',
      amount: 96.9,
      receipt_gross_amount: null,
      matching_suggestions: [{
        id: 'payment:paypal:pp-1',
        kind: 'payment_context',
        confidence: 97,
        label: 'PayPal-Netto passt',
        detail: 'Bankbetrag passt zu einer echten PayPal-Nettozeile.',
        source: 'paypal',
        amount_delta: 0,
        payment_source: 'paypal',
        payment_external_id: 'pp-1',
        payment_occurred_at: '2026-01-10T10:00:00Z',
        payment_gross_amount: 100,
        payment_fee_amount: 3.1,
        payment_net_amount: 96.9,
        receipt_id: 'rec-woo-123',
        receipt_invoice_number: 'WC-123',
        receipt_document_date: '2026-01-10',
        receipt_gross_amount: 100,
        receipt_file_path: '/receipts/woo-123.pdf',
        actionable: true,
        order_id: 'wc-order-123',
        order_external_id: '123',
        order_number: '123',
        order_date: '2026-01-10',
        order_status: 'completed',
        order_total_brutto: 100,
        order_currency: 'EUR',
      }],
    }

    expect(bookingAmountReconciliation(feeBooking)).toMatchObject({
      status: 'fee_gap',
      label: 'PayPal-Fee passt',
      paymentProvider: 'paypal',
      referenceAmount: 100,
      referenceLabel: 'WooCommerce brutto',
      delta: 0,
    })
  })

  it('nutzt echten WooCommerce-Order-Kontext als Brutto-Referenz', () => {
    const orderBooking: BookingItem = {
      ...BOOKINGS[0],
      id: 'b-woocommerce-context',
      counterparty: 'WooCommerce Payments',
      purpose: 'Bestellung 456',
      amount: 119,
      receipt_gross_amount: null,
      matching_suggestions: [{
        id: 'order:woocommerce:456',
        kind: 'order_context',
        confidence: 91,
        label: 'WooCommerce-Brutto passt',
        detail: 'Eine echte bezahlte WooCommerce-Bestellung passt betragsseitig zur Kontobewegung.',
        source: 'woocommerce',
        amount_delta: 0,
        payment_source: null,
        payment_external_id: null,
        payment_occurred_at: null,
        payment_gross_amount: null,
        payment_fee_amount: null,
        payment_net_amount: null,
        receipt_id: 'rec-woo-456',
        receipt_invoice_number: 'WC-456',
        receipt_document_date: '2026-01-10',
        receipt_gross_amount: 119,
        receipt_file_path: '/receipts/woo-456.pdf',
        actionable: true,
        order_id: 'wc-order-456',
        order_external_id: '456',
        order_number: '456',
        order_date: '2026-01-10',
        order_status: 'processing',
        order_total_brutto: 119,
        order_currency: 'EUR',
      }],
    }

    expect(bookingAmountReconciliation(orderBooking)).toMatchObject({
      status: 'exact',
      label: 'WooCommerce-Brutto passt',
      paymentProvider: 'woocommerce',
      referenceAmount: 119,
      referenceLabel: 'WooCommerce brutto',
      delta: 0,
    })
  })

  it('klassifiziert Matching-Prüfstatus für sichere, unsichere, geprüfte und fehlende Vorschläge', () => {
    const safeBooking: BookingItem = {
      ...BOOKINGS[3],
      id: 'b-safe',
      matching_suggestions: [{
        id: 'receipt:rec-safe',
        kind: 'receipt_candidate',
        confidence: 92,
        label: 'Belegbetrag passt',
        detail: 'Ein echter unverbundener Beleg passt.',
        source: 'receipt',
        amount_delta: 0,
        payment_source: null,
        payment_external_id: null,
        payment_occurred_at: null,
        payment_gross_amount: null,
        payment_fee_amount: null,
        payment_net_amount: null,
        receipt_id: 'rec-safe',
        receipt_invoice_number: 'SAFE-1',
        receipt_document_date: '2026-02-03',
        receipt_gross_amount: 10,
        receipt_file_path: '/receipts/safe.pdf',
        actionable: true,
        order_id: null,
        order_external_id: null,
        order_number: null,
        order_date: null,
        order_status: null,
        order_total_brutto: null,
        order_currency: null,
      }],
    }
    const reviewedBooking: BookingItem = {
      ...safeBooking,
      id: 'b-reviewed',
      matching_review_status: 'confirmed',
      matching_reviewed_at: '2026-06-16T10:00:00Z',
      matching_suggestions: safeBooking.matching_suggestions?.map((suggestion) => ({
        ...suggestion,
        review_status: 'confirmed',
        review_note: 'passt',
        reviewed_at: '2026-06-16T10:00:00Z',
      })),
    }
    const uncertainBooking: BookingItem = {
      ...safeBooking,
      id: 'b-uncertain',
      matching_suggestions: safeBooking.matching_suggestions?.map((suggestion) => ({
        ...suggestion,
        confidence: 82,
        actionable: false,
      })),
    }

    expect(bookingMatchingReview(safeBooking)).toMatchObject({ status: 'safe_suggestion', label: 'Sicherer Vorschlag', bestConfidence: 92 })
    expect(bookingMatchingReview(reviewedBooking)).toMatchObject({ status: 'reviewed', label: 'Geprüft: bestätigt', detail: 'passt' })
    expect(bookingMatchingReview(uncertainBooking)).toMatchObject({ status: 'uncertain_suggestion', label: 'Unsicher', bestConfidence: 82 })
    expect(bookingMatchingReview(BOOKINGS[3])).toMatchObject({ status: 'no_suggestion', label: 'Kein Vorschlag' })

    expect(filterBookings([safeBooking, reviewedBooking, uncertainBooking, BOOKINGS[3]], filters({
      matchingReview: 'safe_suggestion',
    })).map((booking) => booking.id)).toEqual(['b-safe'])
    expect(filterBookings([safeBooking, reviewedBooking, uncertainBooking, BOOKINGS[3]], filters({
      matchingReview: 'reviewed',
    })).map((booking) => booking.id)).toEqual(['b-reviewed'])

    const staleReviewWithCurrentSuggestion: BookingItem = {
      ...safeBooking,
      id: 'b-stale-review-current-safe',
      matching_review_status: 'rejected',
      matching_reviewed_at: '2026-06-15T10:00:00Z',
    }
    expect(bookingMatchingReview(staleReviewWithCurrentSuggestion)).toMatchObject({
      status: 'safe_suggestion',
      label: 'Sicherer Vorschlag',
    })
  })

  it('führt Matching-Vorschläge als Zwei-Schritt-Flow von Prüfung zu Verknüpfung', () => {
    const suggestion = {
      id: 'receipt:rec-safe',
      kind: 'receipt_candidate' as const,
      confidence: 92,
      label: 'Belegbetrag passt',
      detail: 'Ein echter unverbundener Beleg passt.',
      source: 'receipt' as const,
      amount_delta: 0,
      payment_source: null,
      payment_external_id: null,
      payment_occurred_at: null,
      payment_gross_amount: null,
      payment_fee_amount: null,
      payment_net_amount: null,
      receipt_id: 'rec-safe',
      receipt_invoice_number: 'SAFE-1',
      receipt_document_date: '2026-02-03',
      receipt_gross_amount: 10,
      receipt_file_path: '/receipts/safe.pdf',
      actionable: true,
      order_id: null,
      order_external_id: null,
      order_number: null,
      order_date: null,
      order_status: null,
      order_total_brutto: null,
      order_currency: null,
    }

    expect(matchSuggestionFlow(suggestion)).toMatchObject({
      status: 'review_required',
      canConfirm: true,
      canReject: true,
      canLink: false,
      linkLabel: '2 Nach Bestätigung verknüpfen',
    })
    expect(matchSuggestionFlow({ ...suggestion, review_status: 'confirmed' })).toMatchObject({
      status: 'ready_to_link',
      canConfirm: false,
      canReject: true,
      canLink: true,
      linkLabel: '2 Beleg verknüpfen',
    })
    expect(matchSuggestionFlow({ ...suggestion, review_status: 'rejected' })).toMatchObject({
      status: 'rejected',
      canConfirm: true,
      canReject: false,
      canLink: false,
    })
    expect(matchSuggestionFlow({ ...suggestion, actionable: false, review_status: 'confirmed' })).toMatchObject({
      status: 'not_linkable',
      canLink: false,
      linkLabel: 'Nicht verknüpfbar',
    })
  })

  it('hält die fokussierte Buchung im Detail offen, auch wenn sie aus dem aktuellen Filter fällt', () => {
    expect(focusedBookingForDetail([BOOKINGS[0]], BOOKINGS, 'b-1')?.id).toBe('b-1')
    expect(focusedBookingForDetail([], BOOKINGS, 'b-3')?.id).toBe('b-3')
    expect(focusedBookingForDetail([], BOOKINGS, 'missing')).toBeNull()
    expect(focusedBookingForDetail(BOOKINGS, BOOKINGS, null)).toBeNull()
  })

  it('plant Bulk-Abarbeitung nur fuer sichere bestaetigbare und bestaetigte verknuepfbare Vorschlaege', () => {
    const baseSuggestion = {
      id: 'receipt:rec-safe',
      kind: 'receipt_candidate' as const,
      confidence: 92,
      label: 'Belegbetrag passt',
      detail: 'Ein echter unverbundener Beleg passt.',
      source: 'receipt' as const,
      amount_delta: 0,
      payment_source: null,
      payment_external_id: null,
      payment_occurred_at: null,
      payment_gross_amount: null,
      payment_fee_amount: null,
      payment_net_amount: null,
      receipt_id: 'rec-safe',
      receipt_invoice_number: 'SAFE-1',
      receipt_document_date: '2026-02-03',
      receipt_gross_amount: 10,
      receipt_file_path: '/receipts/safe.pdf',
      actionable: true,
      order_id: null,
      order_external_id: null,
      order_number: null,
      order_date: null,
      order_status: null,
      order_total_brutto: null,
      order_currency: null,
    }
    const plan = matchingReviewBulkPlan([
      {
        ...BOOKINGS[3],
        id: 'b-safe',
        matching_suggestions: [baseSuggestion],
      },
      {
        ...BOOKINGS[3],
        id: 'b-confirmed',
        matching_suggestions: [{ ...baseSuggestion, id: 'receipt:rec-confirmed', receipt_id: 'rec-confirmed', review_status: 'confirmed' }],
      },
      {
        ...BOOKINGS[3],
        id: 'b-uncertain',
        matching_suggestions: [{ ...baseSuggestion, id: 'receipt:rec-uncertain', confidence: 78, actionable: false }],
      },
      {
        ...BOOKINGS[3],
        id: 'b-rejected',
        matching_suggestions: [{ ...baseSuggestion, id: 'receipt:rec-rejected', review_status: 'rejected' }],
      },
    ])

    expect(plan.scopeCount).toBe(4)
    expect(plan.safeConfirm.map((item) => item.bookingId)).toEqual(['b-safe'])
    expect(plan.readyToLink.map((item) => item.bookingId)).toEqual(['b-confirmed'])
    expect(plan.uncertainBookingIds).toEqual(['b-uncertain'])
  })

  it('begrenzt Bulk-Aktionen auf sichtbare Auswahl und ignoriert versteckte Alt-Auswahl', () => {
    expect(matchingBulkScopeBookings(BOOKINGS, new Set()).map((booking) => booking.id)).toEqual(['b-1', 'b-2', 'b-3', 'b-4'])
    expect(matchingBulkScopeBookings([BOOKINGS[0], BOOKINGS[2]], new Set(['b-2', 'b-3'])).map((booking) => booking.id)).toEqual(['b-3'])
    expect(matchingBulkScopeBookings([BOOKINGS[0]], new Set(['b-2']))).toEqual([])
  })

  it('sortiert stabil und paginiert auf gueltige Grenzen', () => {
    const sorted = sortBookings(BOOKINGS, { key: 'amount', direction: 'asc' })
    expect(sorted.map((booking) => booking.id)).toEqual(['b-2', 'b-3', 'b-4', 'b-1'])

    const page = paginateBookings(sorted, 99, 2)
    expect(page.page).toBe(1)
    expect(page.totalPages).toBe(2)
    expect(page.from).toBe(3)
    expect(page.to).toBe(4)
    expect(page.items.map((booking) => booking.id)).toEqual(['b-4', 'b-1'])
  })

  it('sortiert auch Belegstatus, Abgleich und Aktion', () => {
    expect(sortBookings(BOOKINGS, { key: 'receiptStatus', direction: 'asc' }).map((booking) => booking.id)).toEqual([
      'b-4',
      'b-2',
      'b-3',
      'b-1',
    ])
    expect(sortBookings(BOOKINGS, { key: 'reconciliation', direction: 'asc' }).map((booking) => booking.id)).toEqual([
      'b-1',
      'b-4',
      'b-2',
      'b-3',
    ])
    expect(sortBookings(BOOKINGS, { key: 'action', direction: 'asc' }).map((booking) => booking.id)).toEqual([
      'b-4',
      'b-1',
      'b-2',
      'b-3',
    ])
    expect(sortBookings(BOOKINGS, { key: 'usageCategory', direction: 'asc' }).map((booking) => booking.id)).toEqual([
      'b-1',
      'b-2',
      'b-3',
      'b-4',
    ])
    expect(sortBookings(BOOKINGS, { key: 'matchingReview', direction: 'asc' }).map((booking) => booking.id)).toEqual([
      'b-1',
      'b-2',
      'b-3',
      'b-4',
    ])
  })

  it('filtert und labelt betriebliche, private und sonstige Bewegungen', () => {
    expect(bookingUsageCategory(BOOKINGS[0])).toBe('betrieblich')
    expect(bookingUsageCategoryLabel(BOOKINGS[0])).toBe('Betrieblich')
    expect(bookingUsageCategory(BOOKINGS[1])).toBe('privat')
    expect(bookingUsageCategoryLabel(BOOKINGS[1])).toBe('Privat')
    expect(bookingUsageCategory(BOOKINGS[3])).toBe('sonstige')

    expect(filterBookings(BOOKINGS, filters({ usageCategory: 'betrieblich' })).map((booking) => booking.id)).toEqual(['b-1'])
    expect(filterBookings(BOOKINGS, filters({ usageCategory: 'privat' })).map((booking) => booking.id)).toEqual(['b-2'])
    expect(filterBookings(BOOKINGS, filters({ usageCategory: 'sonstige' })).map((booking) => booking.id)).toEqual(['b-3', 'b-4'])
  })

  it('summarisiert Buchungen und Quellen fuer die UI-Kacheln', () => {
    const summary = summarizeBookings(BOOKINGS)
    expect(summary).toMatchObject({
      total: 4,
      matched: 1,
      matchedIncomplete: 1,
      receiptLinked: 1,
      missingReceipt: 1,
      unmatched: 1,
      ignored: 1,
    })
    expect(summary.totalAmount).toBeCloseTo(86.2)
    expect(summary.totalVolume).toBeCloseTo(391.2)

    const sources = summarizeSources(BOOKINGS)
    expect(sources.map((source) => source.source)).toEqual(['FYRST_2026-02.csv', 'FYRST_2026-01.csv'])
    expect(sources[1]).toMatchObject({ count: 2, amount: 138.7, months: [1], unmatchedCount: 0, missingReceiptCount: 0 })
    expect(sources[0]).toMatchObject({ months: [2], unmatchedCount: 1, missingReceiptCount: 1 })
  })

  it('kann die Arbeitsliste auf exakt neu importierte Buchungen fokussieren', () => {
    const focused = filterBookingsByIds(BOOKINGS, new Set(['b-2', 'b-4']))

    expect(focused.map((booking) => booking.id)).toEqual(['b-2', 'b-4'])
    expect(filterBookingsByIds(BOOKINGS, new Set()).map((booking) => booking.id)).toEqual(
      BOOKINGS.map((booking) => booking.id),
    )
  })

  it('klassifiziert Belege nach DATEV-Belegtyp-Logik', () => {
    const outgoingInvoice: BookingItem = {
      ...BOOKINGS[0],
      id: 'b-ar',
      amount: 1699,
      receipt_file_path: '/receipts/20260408_AR_WC1001_Beispielkunde_180_00EUR.pdf',
      receipt_invoice_number: '1001',
      purpose: 'WooCommerce Bestellung 1001',
    }
    const otherProof: BookingItem = {
      ...BOOKINGS[0],
      id: 'b-sonstige',
      amount: 29.98,
      purpose: 'Meta payout remittance',
      receipt_file_path: '/receipts/20260409_Einnahme_Meta-Payout-Remittance_50_00USD.pdf',
    }
    const cashReceipt: BookingItem = {
      ...BOOKINGS[0],
      id: 'b-kasse',
      amount: -12.5,
      purpose: 'Kasse Barbeleg Bürobedarf',
      receipt_file_path: '/receipts/20260201_Kasse_Quittung_Buerobedarf.pdf',
    }
    const genericOrderText: BookingItem = {
      ...BOOKINGS[2],
      id: 'b-amazon-order',
      counterparty: 'Amazon',
      purpose: 'Amazon Bestellung',
      receipt_file_path: null,
      receipt_invoice_number: null,
    }
    const persistedOutgoingType: BookingItem = {
      ...BOOKINGS[0],
      id: 'b-persisted-ar',
      receipt_document_type: 'rechnungsausgang',
      purpose: 'Unklarer Text ohne WooCommerce-Marker',
      receipt_file_path: '/receipts/neutral.pdf',
      receipt_invoice_number: 'NEUTRAL-1',
    }

    expect(bookingDocumentType(BOOKINGS[0])).toBe('rechnungseingang')
    expect(bookingDocumentTypeLabel(BOOKINGS[0])).toBe('Rechnungseingang')
    expect(bookingDocumentType(outgoingInvoice)).toBe('rechnungsausgang')
    expect(bookingDocumentType(persistedOutgoingType)).toBe('rechnungsausgang')
    expect(bookingDocumentType(otherProof)).toBe('sonstige')
    expect(bookingDocumentType(cashReceipt)).toBe('kasse')
    expect(bookingDocumentType(BOOKINGS[2])).toBe('sonstige')
    expect(bookingDocumentType(genericOrderText)).toBe('sonstige')

    const filtered = filterBookings([BOOKINGS[0], outgoingInvoice, otherProof, cashReceipt, genericOrderText], filters({
      documentType: 'rechnungsausgang',
    }))
    expect(filtered.map((booking) => booking.id)).toEqual(['b-ar'])
  })

  it('filtert Kontobewegungen nach Jahr, Quartal, Monat und eigenem Zeitraum', () => {
    expect(filterBookings(BOOKINGS, filters({
      period: { ...defaultDocumentPeriodFilter(2025), year: 2025 },
    }))).toEqual([])

    expect(filterBookings(BOOKINGS, filters({
      period: { ...defaultDocumentPeriodFilter(2026), mode: 'month', month: 1 },
    })).map((booking) => booking.id)).toEqual(['b-1', 'b-2'])

    expect(filterBookings(BOOKINGS, filters({
      period: { ...defaultDocumentPeriodFilter(2026), mode: 'quarter', quarter: 1 },
    })).map((booking) => booking.id)).toEqual(['b-1', 'b-2', 'b-3', 'b-4'])

    expect(filterBookings(BOOKINGS, filters({
      period: {
        ...defaultDocumentPeriodFilter(2026),
        mode: 'custom',
        from: '2026-02-02',
        to: '2026-02-02',
      },
    })).map((booking) => booking.id)).toEqual(['b-3'])

    expect(documentPeriodRange({
      ...defaultDocumentPeriodFilter(2026),
      mode: 'custom',
      from: '2026-02-10',
      to: '2026-02-01',
    })).toMatchObject({
      from: '2026-02-01',
      to: '2026-02-10',
      label: '2026-02-01 bis 2026-02-10',
    })

    expect(documentPeriodRange({
      ...defaultDocumentPeriodFilter(2026),
      mode: 'custom',
      from: '2025-12-01',
      to: '2027-01-31',
    })).toMatchObject({
      from: '2026-01-01',
      to: '2026-12-31',
      label: '2026-01-01 bis 2026-12-31',
    })
  })

  it('steuert Detailzeilen global und pro Kontobewegung', () => {
    expect(rowDetailsVisible('b-1', true, {})).toBe(true)
    expect(rowDetailsVisible('b-1', false, {})).toBe(false)
    expect(rowDetailsVisible('b-1', true, { 'b-1': false })).toBe(false)
    expect(rowDetailsVisible('b-1', false, { 'b-1': true })).toBe(true)
    expect(rowDetailsVisible('b-2', false, { 'b-1': true })).toBe(false)
  })

  it('baut eine steuerberater-taugliche CSV-Arbeitsliste ohne Steuer-Kennziffern', () => {
    const csv = buildDocumentEvidenceCsv(BOOKINGS.slice(0, 2), {
      year: 2026,
      scopeLabel: 'Auswahl',
      generatedAt: '2026-06-16T10:00:00.000Z',
    })

    expect(documentEvidenceFilename(2026, 'selected')).toBe('FYNESTRA_Belegzentrale_Kontobewegungen_2026_selected.csv')
    expect(csv).toContain('FYNESTRA Belegzentrale Kontobewegungen')
    expect(csv).toContain('"Umfang";"Auswahl"')
    expect(csv).toContain('"Positionen";"2"')
    expect(csv).toContain('"Buchungs-ID";"Datum";"Buchungsstatus";"Belegtyp";"Kategorie";"Beleg-ID";"Belegstatus";"Gegenpartei"')
    expect(csv).toContain('"Matching-Pruefstatus";"Matching-Grundlage";"Klaerhinweis"')
    expect(csv).toContain('"b-1";"2026-01-10";"Zugeordnet";"Rechnungseingang";"Betrieblich";"rec-stripe-jan";"Verknüpft";"Stripe Payments"')
    expect(csv).toContain('"b-2";"2026-01-12";"Ignoriert";"Sonstige";"Privat";"";"Nicht erforderlich";"Privatentnahme"')
    expect(csv).toContain('"Beleg verknuepft";"1"')
    expect(csv).toContain('"Beleg fehlt";"0"')
    expect(csv).toContain('"-100,00"')
    expect(csv).not.toContain('"\'-100,00"')
    expect(csv).toContain('keine Steuer-Kennziffern')
  })

  it('trennt unvollstaendige Zuordnung von fehlendem Beleg', () => {
    const booking = BOOKINGS[3]
    const csv = buildDocumentEvidenceCsv([booking], {
      year: 2026,
      scopeLabel: 'Auswahl',
      generatedAt: '2026-06-16T10:00:00.000Z',
    })

    expect(bookingMatchStatusLabel(booking)).toBe('Zugeordnet')
    expect(bookingReceiptStatusLabel(booking)).toBe('Fehlt')
    expect(csv).toContain('"Zugeordnet";"Rechnungseingang";"Sonstige";"";"Fehlt"')
    expect(csv).toContain('"Zugeordnet, Anbieter fehlt"')
    expect(csv).toContain('"Zuordnung unvollstaendig";"1"')
    expect(csv).toContain('"Beleg fehlt";"1"')
    expect(csv).toContain('"Zugeordnet";"0"')
  })

  it('trennt Lieferanten-Match und echten Beleg-Link', () => {
    const missingReceipt = {
      ...BOOKINGS[0],
      id: 'b-missing',
      receipt_id: null,
      receipt_status: null,
    }

    expect(bookingMatchStatusLabel(BOOKINGS[0])).toBe('Zugeordnet')
    expect(bookingReceiptStatusLabel(BOOKINGS[0])).toBe('Verknüpft')
    expect(bookingMatchStatusLabel(missingReceipt)).toBe('Zugeordnet')
    expect(bookingReceiptStatusLabel(missingReceipt)).toBe('Fehlt')
  })
})
