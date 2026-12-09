import { csvField, csvNumberField } from '@/lib/csv'
import type { BookingItem, BookingMatchSuggestion, BookingStatus } from '@/lib/api/types'

export type DocumentStatusFilter = '' | BookingStatus
export type DocumentReconciliationFilter = '' | DocumentAmountReconciliationStatus
export type DocumentMatchingReviewFilter = '' | DocumentMatchingReviewStatus
export type DocumentReceiptType = 'rechnungseingang' | 'rechnungsausgang' | 'sonstige' | 'kasse'
export type DocumentReceiptTypeFilter = '' | DocumentReceiptType
export type DocumentUsageCategory = 'betrieblich' | 'privat' | 'sonstige'
export type DocumentUsageCategoryFilter = '' | DocumentUsageCategory
export type DocumentPeriodMode = 'year' | 'quarter' | 'month' | 'custom'
export type DocumentSortDirection = 'asc' | 'desc'
export type DocumentSortKey =
  | 'date'
  | 'counterparty'
  | 'amount'
  | 'status'
  | 'receiptStatus'
  | 'reconciliation'
  | 'vendor'
  | 'source'
  | 'documentType'
  | 'usageCategory'
  | 'matchingReview'
  | 'action'

export interface DocumentFilters {
  search: string
  status: DocumentStatusFilter
  source: string
  reconciliation: DocumentReconciliationFilter
  matchingReview: DocumentMatchingReviewFilter
  documentType: DocumentReceiptTypeFilter
  usageCategory: DocumentUsageCategoryFilter
  period: DocumentPeriodFilter
}

export interface DocumentPeriodFilter {
  mode: DocumentPeriodMode
  year: number
  quarter: number
  month: number
  from: string
  to: string
}

export interface DocumentPeriodRange {
  from: string
  to: string
  label: string
}

export interface DocumentSort {
  key: DocumentSortKey
  direction: DocumentSortDirection
}

export type DocumentRowDetailOverrides = Record<string, boolean>

export interface PageResult<T> {
  items: T[]
  page: number
  pageSize: number
  total: number
  totalPages: number
  from: number
  to: number
}

export interface DocumentSourceSummary {
  source: string
  label: string
  count: number
  amount: number
  latestDate: string
  months: number[]
  unmatchedCount: number
  missingReceiptCount: number
}

export type DocumentAmountReconciliationStatus =
  | 'not_applicable'
  | 'exact'
  | 'fee_gap'
  | 'mismatch'

export interface DocumentAmountReconciliation {
  status: DocumentAmountReconciliationStatus
  label: string
  detail: string
  delta: number | null
  referenceAmount: number | null
  referenceLabel: string | null
  paymentProvider: 'stripe' | 'paypal' | 'woocommerce' | null
}

export type DocumentMatchingReviewStatus =
  | 'safe_suggestion'
  | 'uncertain_suggestion'
  | 'no_suggestion'
  | 'reviewed'

export interface DocumentMatchingReview {
  status: DocumentMatchingReviewStatus
  label: string
  detail: string
  bestConfidence: number | null
}

export type DocumentSuggestionFlowStatus =
  | 'review_required'
  | 'ready_to_link'
  | 'rejected'
  | 'not_linkable'

export interface DocumentSuggestionFlow {
  status: DocumentSuggestionFlowStatus
  reviewLabel: string
  reviewDetail: string
  linkLabel: string
  linkTitle: string
  canConfirm: boolean
  canReject: boolean
  canLink: boolean
}

export interface DocumentMatchingBulkItem {
  bookingId: string
  suggestionId: string
  receiptId: string | null
  confidence: number
}

export interface DocumentMatchingBulkPlan {
  scopeCount: number
  safeConfirm: DocumentMatchingBulkItem[]
  readyToLink: DocumentMatchingBulkItem[]
  uncertainBookingIds: string[]
}

export const DOCUMENT_STATUS_LABEL: Record<BookingStatus, string> = {
  matched: 'Zugeordnet',
  unmatched: 'Offen',
  ignored: 'Ignoriert',
}

export const DOCUMENT_RECEIPT_TYPE_LABEL: Record<DocumentReceiptType, string> = {
  rechnungseingang: 'Rechnungseingang',
  rechnungsausgang: 'Rechnungsausgang',
  sonstige: 'Sonstige',
  kasse: 'Kasse',
}

export const DOCUMENT_RECEIPT_TYPE_OPTIONS: Array<{ value: DocumentReceiptType; label: string }> = [
  { value: 'rechnungseingang', label: DOCUMENT_RECEIPT_TYPE_LABEL.rechnungseingang },
  { value: 'rechnungsausgang', label: DOCUMENT_RECEIPT_TYPE_LABEL.rechnungsausgang },
  { value: 'sonstige', label: DOCUMENT_RECEIPT_TYPE_LABEL.sonstige },
  { value: 'kasse', label: DOCUMENT_RECEIPT_TYPE_LABEL.kasse },
]

export const DOCUMENT_USAGE_CATEGORY_LABEL: Record<DocumentUsageCategory, string> = {
  betrieblich: 'Betrieblich',
  privat: 'Privat',
  sonstige: 'Sonstige',
}

export const DOCUMENT_USAGE_CATEGORY_OPTIONS: Array<{ value: DocumentUsageCategory; label: string }> = [
  { value: 'betrieblich', label: DOCUMENT_USAGE_CATEGORY_LABEL.betrieblich },
  { value: 'privat', label: DOCUMENT_USAGE_CATEGORY_LABEL.privat },
  { value: 'sonstige', label: DOCUMENT_USAGE_CATEGORY_LABEL.sonstige },
]

export const DOCUMENT_MATCHING_REVIEW_LABEL: Record<DocumentMatchingReviewStatus, string> = {
  safe_suggestion: 'Sicherer Vorschlag',
  uncertain_suggestion: 'Unsicher',
  no_suggestion: 'Kein Vorschlag',
  reviewed: 'Geprüft',
}

export const DOCUMENT_MATCHING_REVIEW_OPTIONS: Array<{ value: DocumentMatchingReviewStatus; label: string }> = [
  { value: 'safe_suggestion', label: DOCUMENT_MATCHING_REVIEW_LABEL.safe_suggestion },
  { value: 'uncertain_suggestion', label: DOCUMENT_MATCHING_REVIEW_LABEL.uncertain_suggestion },
  { value: 'no_suggestion', label: DOCUMENT_MATCHING_REVIEW_LABEL.no_suggestion },
  { value: 'reviewed', label: DOCUMENT_MATCHING_REVIEW_LABEL.reviewed },
]

export const DOCUMENT_MONTH_OPTIONS: Array<{ value: number; label: string; shortLabel: string }> = [
  { value: 1, label: 'Januar', shortLabel: 'Jan' },
  { value: 2, label: 'Februar', shortLabel: 'Feb' },
  { value: 3, label: 'März', shortLabel: 'Mär' },
  { value: 4, label: 'April', shortLabel: 'Apr' },
  { value: 5, label: 'Mai', shortLabel: 'Mai' },
  { value: 6, label: 'Juni', shortLabel: 'Jun' },
  { value: 7, label: 'Juli', shortLabel: 'Jul' },
  { value: 8, label: 'August', shortLabel: 'Aug' },
  { value: 9, label: 'September', shortLabel: 'Sep' },
  { value: 10, label: 'Oktober', shortLabel: 'Okt' },
  { value: 11, label: 'November', shortLabel: 'Nov' },
  { value: 12, label: 'Dezember', shortLabel: 'Dez' },
]

export function defaultDocumentPeriodFilter(year: number): DocumentPeriodFilter {
  return {
    mode: 'year',
    year,
    quarter: Math.max(1, Math.min(4, Math.ceil((new Date().getMonth() + 1) / 3))),
    month: new Date().getMonth() + 1,
    from: `${year}-01-01`,
    to: `${year}-12-31`,
  }
}

function pad2(value: number): string {
  return String(value).padStart(2, '0')
}

function isoDate(year: number, month: number, day: number): string {
  return `${year}-${pad2(month)}-${pad2(day)}`
}

function lastDayOfMonth(year: number, month: number): number {
  return new Date(Date.UTC(year, month, 0)).getUTCDate()
}

function monthLabel(month: number): string {
  return DOCUMENT_MONTH_OPTIONS.find((option) => option.value === month)?.label ?? `Monat ${month}`
}

function normalizeMonth(month: number): number {
  return Math.max(1, Math.min(12, Number.isFinite(month) ? Math.trunc(month) : 1))
}

function normalizeQuarter(quarter: number): number {
  return Math.max(1, Math.min(4, Number.isFinite(quarter) ? Math.trunc(quarter) : 1))
}

function normalizeDate(value: string, fallback: string): string {
  return /^\d{4}-\d{2}-\d{2}$/.test(value) ? value : fallback
}

function clampDate(value: string, min: string, max: string): string {
  if (value < min) return min
  if (value > max) return max
  return value
}

export function documentPeriodRange(period: DocumentPeriodFilter): DocumentPeriodRange {
  if (period.mode === 'quarter') {
    const quarter = normalizeQuarter(period.quarter)
    const fromMonth = (quarter - 1) * 3 + 1
    const toMonth = fromMonth + 2
    return {
      from: isoDate(period.year, fromMonth, 1),
      to: isoDate(period.year, toMonth, lastDayOfMonth(period.year, toMonth)),
      label: `Q${quarter} ${period.year}`,
    }
  }

  if (period.mode === 'month') {
    const month = normalizeMonth(period.month)
    return {
      from: isoDate(period.year, month, 1),
      to: isoDate(period.year, month, lastDayOfMonth(period.year, month)),
      label: `${monthLabel(month)} ${period.year}`,
    }
  }

  if (period.mode === 'custom') {
    const yearStart = `${period.year}-01-01`
    const yearEnd = `${period.year}-12-31`
    const from = clampDate(normalizeDate(period.from, yearStart), yearStart, yearEnd)
    const to = clampDate(normalizeDate(period.to, yearEnd), yearStart, yearEnd)
    const [safeFrom, safeTo] = from <= to ? [from, to] : [to, from]
    return {
      from: safeFrom,
      to: safeTo,
      label: `${safeFrom} bis ${safeTo}`,
    }
  }

  return {
    from: `${period.year}-01-01`,
    to: `${period.year}-12-31`,
    label: `Jahr ${period.year}`,
  }
}

export function bookingInDocumentPeriod(booking: BookingItem, period: DocumentPeriodFilter): boolean {
  const range = documentPeriodRange(period)
  return booking.date >= range.from && booking.date <= range.to
}

export function bookingHasExpense(booking: BookingItem): boolean {
  return booking.status === 'matched' && booking.has_expense
}

export function bookingMatchStatusLabel(booking: BookingItem): string {
  return DOCUMENT_STATUS_LABEL[booking.status]
}

export function bookingReceiptStatusLabel(booking: BookingItem): string {
  if (booking.receipt_id) return 'Verknüpft'
  if (bookingHasExpense(booking)) return 'Fehlt'
  if (booking.status === 'ignored') return 'Nicht erforderlich'
  return 'Noch nicht prüfbar'
}

function bookingText(booking: BookingItem): string {
  return [
    booking.counterparty,
    booking.purpose,
    booking.source_file,
    booking.vendor_name ?? '',
    booking.receipt_file_path ?? '',
    booking.receipt_invoice_number ?? '',
    booking.receipt_id ?? '',
  ].join(' ').toLowerCase()
}

function hasReceiptToken(booking: BookingItem, pattern: RegExp): boolean {
  return pattern.test([
    booking.receipt_file_path ?? '',
    booking.receipt_invoice_number ?? '',
  ].join(' ').toLowerCase())
}

function looksLikePaymentSettlement(value: string): boolean {
  return /paypal|stripe|payout|auszahlung|remittance|hyperwallet|kontoauszug|zahlungsbericht|payment report|meta-payout|einnahme_meta/.test(value)
}

export function bookingDocumentType(booking: BookingItem): DocumentReceiptType {
  if (booking.receipt_document_type) return booking.receipt_document_type
  const text = bookingText(booking)
  if (/\b(kasse|barzahlung|barbeleg|cash|quittung)\b/.test(text)) return 'kasse'
  if (hasReceiptToken(booking, /(^|[/\\_\-\s])(ar)([/\\_\-\s])|rechnungsausgang|ausgangsrechnung|^rechnung-|stornierung-|gutschrift-/)) {
    return 'rechnungsausgang'
  }
  if (hasReceiptToken(booking, /(^|[/\\_\-\s])(ek|er|eb)([/\\_\-\s])|rechnungseingang|eingangsrechnung|eigenbeleg|honorarnote/)) {
    return 'rechnungseingang'
  }
  if (/woocommerce|woo commerce|shopify|wc[-_ ]?\d|woo[-_ ]?order/.test(text) && !looksLikePaymentSettlement(text)) {
    return 'rechnungsausgang'
  }
  if (/ausfuhrnachweis|zollbeleg|payout|remittance|kontoauszug|zahlungsbericht|nachweis|erklaerung|erklärung/.test(text)) {
    return 'sonstige'
  }
  if (booking.status === 'ignored') return 'sonstige'
  if (!bookingHasExpense(booking) && !booking.receipt_id) return 'sonstige'
  if (bookingHasExpense(booking)) return 'rechnungseingang'
  return 'sonstige'
}

export function bookingDocumentTypeLabel(booking: BookingItem): string {
  return DOCUMENT_RECEIPT_TYPE_LABEL[bookingDocumentType(booking)]
}

export function bookingUsageCategory(booking: BookingItem): DocumentUsageCategory {
  if (booking.status === 'ignored') return 'privat'
  if (booking.expense_cost_type === 'BETRIEBSAUSG') return 'betrieblich'
  if (booking.expense_cost_type === 'PRIVATAUSG') return 'privat'
  return 'sonstige'
}

export function bookingUsageCategoryLabel(booking: BookingItem): string {
  return DOCUMENT_USAGE_CATEGORY_LABEL[bookingUsageCategory(booking)]
}

function roundCurrency(value: number): number {
  return Math.round((value + Number.EPSILON) * 100) / 100
}

function bookingReferenceAmount(booking: BookingItem): { amount: number; label: string } | null {
  if (typeof booking.receipt_gross_amount === 'number') {
    return { amount: roundCurrency(Math.abs(booking.receipt_gross_amount)), label: 'Beleg brutto' }
  }
  if (typeof booking.expense_amount_netto === 'number') {
    return { amount: roundCurrency(Math.abs(booking.expense_amount_netto)), label: 'Expense netto' }
  }
  return null
}

function detectPaymentProvider(booking: BookingItem): DocumentAmountReconciliation['paymentProvider'] {
  const haystack = [
    booking.counterparty,
    booking.purpose,
    booking.source_file,
    booking.vendor_name ?? '',
  ].join(' ').toLowerCase()

  if (haystack.includes('paypal')) return 'paypal'
  if (haystack.includes('stripe')) return 'stripe'
  if (haystack.includes('woocommerce') || haystack.includes('woo commerce')) return 'woocommerce'
  return null
}

function paymentProviderLabel(provider: DocumentAmountReconciliation['paymentProvider']): string | null {
  if (provider === 'paypal') return 'PayPal'
  if (provider === 'stripe') return 'Stripe'
  if (provider === 'woocommerce') return 'WooCommerce'
  return null
}

export function bookingAmountReconciliation(booking: BookingItem): DocumentAmountReconciliation {
  const paymentSuggestion = (booking.matching_suggestions ?? [])
    .find((suggestion) => suggestion.kind === 'payment_context' && suggestion.payment_net_amount != null)
  if (paymentSuggestion) {
    const net = paymentSuggestion.payment_net_amount
    if (typeof net !== 'number') return bookingAmountReconciliation({ ...booking, matching_suggestions: [] })
    const provider = paymentSuggestion.payment_source
    const providerLabel = paymentProviderLabel(provider) ?? 'Payment'
    const fee = paymentSuggestion.payment_fee_amount ?? 0
    const gross = paymentSuggestion.payment_gross_amount
    const orderTotal = paymentSuggestion.order_total_brutto
    const orderNumber = paymentSuggestion.order_number ?? paymentSuggestion.order_external_id
    const delta = paymentSuggestion.amount_delta ?? roundCurrency(Math.abs(booking.amount) - Math.abs(net))
    if (Math.abs(fee) > 0.01 && gross != null) {
      const orderPart = orderTotal != null && orderNumber
        ? ` WooCommerce-Order #${orderNumber} passt mit ${orderTotal.toLocaleString('de-DE', { minimumFractionDigits: 2, maximumFractionDigits: 2 })} EUR brutto dazu.`
        : ''
      return {
        status: 'fee_gap',
        label: `${providerLabel}-Fee passt`,
        detail: `${providerLabel}: ${gross.toLocaleString('de-DE', { minimumFractionDigits: 2, maximumFractionDigits: 2 })} EUR brutto minus ${fee.toLocaleString('de-DE', { minimumFractionDigits: 2, maximumFractionDigits: 2 })} EUR Fee ergibt ${net.toLocaleString('de-DE', { minimumFractionDigits: 2, maximumFractionDigits: 2 })} EUR netto.${orderPart}`,
        delta,
        referenceAmount: roundCurrency(Math.abs(orderTotal ?? gross)),
        referenceLabel: orderTotal != null ? 'WooCommerce brutto' : `${providerLabel} brutto`,
        paymentProvider: provider,
      }
    }
    return {
      status: 'exact',
      label: `${providerLabel}-Netto passt`,
      detail: `${providerLabel}-Nettozeile entspricht der Kontobewegung.`,
      delta,
      referenceAmount: roundCurrency(Math.abs(net)),
      referenceLabel: `${providerLabel} netto`,
      paymentProvider: provider,
    }
  }

  const orderSuggestion = (booking.matching_suggestions ?? [])
    .find((suggestion) => suggestion.kind === 'order_context' && suggestion.order_total_brutto != null)
  if (orderSuggestion && typeof orderSuggestion.order_total_brutto === 'number') {
    const orderTotal = orderSuggestion.order_total_brutto
    const orderNumber = orderSuggestion.order_number ?? orderSuggestion.order_external_id ?? orderSuggestion.order_id
    const delta = orderSuggestion.amount_delta ?? roundCurrency(Math.abs(booking.amount) - Math.abs(orderTotal))
    return {
      status: Math.abs(delta) <= 0.01 ? 'exact' : 'mismatch',
      label: Math.abs(delta) <= 0.01 ? 'WooCommerce-Brutto passt' : 'WooCommerce-Brutto abweichend',
      detail: orderNumber
        ? `WooCommerce-Order #${orderNumber} ist als echte bezahlte Bestellung vorhanden.`
        : 'WooCommerce-Order ist als echte bezahlte Bestellung vorhanden.',
      delta,
      referenceAmount: roundCurrency(Math.abs(orderTotal)),
      referenceLabel: 'WooCommerce brutto',
      paymentProvider: 'woocommerce',
    }
  }

  if (!bookingHasExpense(booking)) {
    return {
      status: 'not_applicable',
      label: 'Nicht prüfbar',
      detail: booking.status === 'ignored'
        ? 'Ignorierte Buchung ohne Referenzbetrag'
        : 'Ohne Expense-Link noch kein Betragsabgleich möglich',
      delta: null,
      referenceAmount: null,
      referenceLabel: null,
      paymentProvider: null,
    }
  }

  const reference = bookingReferenceAmount(booking)
  if (!reference) {
    return {
      status: 'not_applicable',
      label: 'Kein Referenzbetrag',
      detail: 'Expense vorhanden, aber weder Belegbrutto noch Expense netto verfügbar',
      delta: null,
      referenceAmount: null,
      referenceLabel: null,
      paymentProvider: null,
    }
  }

  const actualAmount = roundCurrency(Math.abs(booking.amount))
  const delta = roundCurrency(actualAmount - reference.amount)
  if (Math.abs(delta) <= 0.01) {
    const isNetOnlyReference = reference.label === 'Expense netto'
    return {
      status: 'exact',
      label: isNetOnlyReference ? 'Netto passt' : 'Betrag passt',
      detail: isNetOnlyReference
        ? 'Expense netto entspricht der Kontobewegung, Bruttobeleg fehlt noch'
        : `${reference.label} entspricht der Kontobewegung`,
      delta: 0,
      referenceAmount: reference.amount,
      referenceLabel: reference.label,
      paymentProvider: detectPaymentProvider(booking),
    }
  }

  const paymentProvider = detectPaymentProvider(booking)
  const feeTolerance = Math.max(10, roundCurrency(reference.amount * 0.15))
  if (paymentProvider && booking.amount > 0 && delta < -0.01 && Math.abs(delta) <= feeTolerance) {
    const providerLabel = paymentProviderLabel(paymentProvider) ?? 'Payment'
    return {
      status: 'fee_gap',
      label: 'Fee-Hinweis',
      detail: `${providerLabel}-Auszahlung liegt ${Math.abs(delta).toLocaleString('de-DE', { minimumFractionDigits: 2, maximumFractionDigits: 2 })} EUR unter ${reference.label.toLowerCase()}`,
      delta,
      referenceAmount: reference.amount,
      referenceLabel: reference.label,
      paymentProvider,
    }
  }

  return {
    status: 'mismatch',
    label: 'Abweichung',
    detail: `${reference.label} weicht um ${Math.abs(delta).toLocaleString('de-DE', { minimumFractionDigits: 2, maximumFractionDigits: 2 })} EUR ab`,
    delta,
    referenceAmount: reference.amount,
    referenceLabel: reference.label,
    paymentProvider,
  }
}

export function bookingMatchingReview(booking: BookingItem): DocumentMatchingReview {
  const suggestions = booking.matching_suggestions ?? []
  const reviewedSuggestion = suggestions.find((suggestion) => suggestion.review_status === 'confirmed' || suggestion.review_status === 'rejected')
  if (reviewedSuggestion) {
    const status = reviewedSuggestion.review_status
    const label = status === 'confirmed' ? 'Geprüft: bestätigt' : 'Geprüft: abgelehnt'
    return {
      status: 'reviewed',
      label,
      detail: reviewedSuggestion?.review_note
        ? reviewedSuggestion.review_note
        : 'Matching-Vorschlag wurde manuell geprüft.',
      bestConfidence: reviewedSuggestion?.confidence ?? null,
    }
  }

  if (suggestions.length === 0) {
    return {
      status: 'no_suggestion',
      label: DOCUMENT_MATCHING_REVIEW_LABEL.no_suggestion,
      detail: bookingHasExpense(booking) && !booking.receipt_id
        ? 'Für diese Kontobewegung gibt es aktuell keinen echten Matching-Vorschlag.'
        : 'Kein offener Matching-Vorschlag erforderlich.',
      bestConfidence: null,
    }
  }

  const bestConfidence = Math.max(...suggestions.map((suggestion) => suggestion.confidence))
  const safe = suggestions.some((suggestion) => suggestion.actionable && suggestion.confidence >= 90)
  if (safe) {
    return {
      status: 'safe_suggestion',
      label: DOCUMENT_MATCHING_REVIEW_LABEL.safe_suggestion,
      detail: 'Mindestens ein verknüpfbarer Vorschlag liegt bei 90 Prozent oder höher.',
      bestConfidence,
    }
  }

  return {
    status: 'uncertain_suggestion',
    label: DOCUMENT_MATCHING_REVIEW_LABEL.uncertain_suggestion,
    detail: 'Vorschläge vorhanden, aber ohne sichere verknüpfbare Empfehlung.',
    bestConfidence,
  }
}

export function matchSuggestionFlow(suggestion: BookingMatchSuggestion): DocumentSuggestionFlow {
  const hasReceipt = Boolean(suggestion.receipt_id)
  const linkable = Boolean(suggestion.actionable && hasReceipt)

  if (suggestion.review_status === 'rejected') {
    return {
      status: 'rejected',
      reviewLabel: '1 geprüft: abgelehnt',
      reviewDetail: 'Der Vorschlag wurde abgelehnt und wird nicht verknüpft.',
      linkLabel: 'Nicht verknüpfen',
      linkTitle: 'Abgelehnte Vorschläge werden nicht verknüpft.',
      canConfirm: true,
      canReject: false,
      canLink: false,
    }
  }

  if (suggestion.review_status === 'confirmed') {
    if (linkable) {
      return {
        status: 'ready_to_link',
        reviewLabel: '1 geprüft: bestätigt',
        reviewDetail: 'Der Vorschlag ist fachlich bestätigt. Jetzt kann der Beleg verknüpft werden.',
        linkLabel: '2 Beleg verknüpfen',
        linkTitle: 'Bestätigten Beleg mit dieser Kontobewegung verknüpfen.',
        canConfirm: false,
        canReject: true,
        canLink: true,
      }
    }
    return {
      status: 'not_linkable',
      reviewLabel: '1 geprüft: bestätigt',
      reviewDetail: 'Der Vorschlag ist bestätigt, aber aktuell nicht direkt verknüpfbar.',
      linkLabel: 'Nicht verknüpfbar',
      linkTitle: hasReceipt
        ? 'Nur offene Expenses ohne Beleg können direkt verknüpft werden.'
        : 'Für diesen Vorschlag gibt es keinen verknüpfbaren Beleg.',
      canConfirm: false,
      canReject: true,
      canLink: false,
    }
  }

  if (linkable) {
    return {
      status: 'review_required',
      reviewLabel: '1 Vorschlag prüfen',
      reviewDetail: 'Erst bestätigen oder ablehnen. Danach wird die Verknüpfung freigegeben.',
      linkLabel: '2 Nach Bestätigung verknüpfen',
      linkTitle: 'Bitte den Vorschlag zuerst bestätigen.',
      canConfirm: true,
      canReject: true,
      canLink: false,
    }
  }

  return {
    status: 'not_linkable',
    reviewLabel: '1 Vorschlag prüfen',
    reviewDetail: hasReceipt
      ? 'Der Vorschlag kann geprüft werden, ist aber nicht direkt verknüpfbar.'
      : 'Der Vorschlag liefert Kontext, aber keinen verknüpfbaren Beleg.',
    linkLabel: 'Nicht verknüpfbar',
    linkTitle: hasReceipt
      ? 'Nur offene Expenses ohne Beleg können direkt verknüpft werden.'
      : 'Für diesen Vorschlag gibt es keinen verknüpfbaren Beleg.',
    canConfirm: true,
    canReject: true,
    canLink: false,
  }
}

export function focusedBookingForDetail(
  visibleBookings: BookingItem[],
  allBookings: BookingItem[],
  focusedBookingId: string | null,
): BookingItem | null {
  if (!focusedBookingId) return null
  return visibleBookings.find((booking) => booking.id === focusedBookingId)
    ?? allBookings.find((booking) => booking.id === focusedBookingId)
    ?? null
}

function bestSuggestionForBulk(
  booking: BookingItem,
  predicate: (suggestion: BookingMatchSuggestion) => boolean,
): DocumentMatchingBulkItem | null {
  const suggestion = (booking.matching_suggestions ?? [])
    .filter(predicate)
    .sort((left, right) => right.confidence - left.confidence)[0]
  if (!suggestion) return null
  return {
    bookingId: booking.id,
    suggestionId: suggestion.id,
    receiptId: suggestion.receipt_id,
    confidence: suggestion.confidence,
  }
}

export function matchingReviewBulkPlan(bookings: BookingItem[]): DocumentMatchingBulkPlan {
  const safeConfirm: DocumentMatchingBulkItem[] = []
  const readyToLink: DocumentMatchingBulkItem[] = []
  const uncertainBookingIds: string[] = []

  for (const booking of bookings) {
    const safe = bestSuggestionForBulk(booking, (suggestion) => (
      suggestion.confidence >= 90 && matchSuggestionFlow(suggestion).status === 'review_required'
    ))
    if (safe) safeConfirm.push(safe)

    const linkable = bestSuggestionForBulk(booking, (suggestion) => matchSuggestionFlow(suggestion).canLink)
    if (linkable) readyToLink.push(linkable)

    if (bookingMatchingReview(booking).status === 'uncertain_suggestion') {
      uncertainBookingIds.push(booking.id)
    }
  }

  return {
    scopeCount: bookings.length,
    safeConfirm,
    readyToLink,
    uncertainBookingIds,
  }
}

export function matchingBulkScopeBookings(
  visibleBookings: BookingItem[],
  selectedIds: Set<string>,
): BookingItem[] {
  if (selectedIds.size === 0) return visibleBookings
  return visibleBookings.filter((booking) => selectedIds.has(booking.id))
}

export function sourceLabel(sourceFile: string): string {
  const match = sourceFile.match(/(\d{4})-(\d{2})/)
  if (match) {
    const months = ['', 'Jan', 'Feb', 'Mär', 'Apr', 'Mai', 'Jun', 'Jul', 'Aug', 'Sep', 'Okt', 'Nov', 'Dez']
    return `${months[Number(match[2])]} ${match[1]}`
  }

  const withoutExtension = sourceFile.replace(/\.csv$/i, '')
  return withoutExtension.length > 28 ? withoutExtension.slice(0, 25) + '...' : withoutExtension
}

export function bookingActionHint(booking: BookingItem): string {
  if (booking.receipt_id) return `Beleg ${booking.receipt_id} ist mit der Expense verknüpft`
  if (booking.status === 'unmatched') return 'Erst zuordnen oder privat/sonstig klassifizieren'
  if (booking.status === 'ignored') return 'Als ignoriert dokumentiert'
  return booking.vendor_name ? 'Zugeordnet, Beleg fehlt noch' : 'Zugeordnet, Anbieter fehlt'
}

export function rowDetailsVisible(
  bookingId: string,
  detailsExpandedByDefault: boolean,
  overrides: DocumentRowDetailOverrides,
): boolean {
  return overrides[bookingId] ?? detailsExpandedByDefault
}

export function filterBookings(bookings: BookingItem[], filters: DocumentFilters): BookingItem[] {
  const search = filters.search.trim().toLowerCase()
  const periodRange = documentPeriodRange(filters.period)

  return bookings.filter((booking) => {
    if (booking.date < periodRange.from || booking.date > periodRange.to) return false
    if (filters.status && booking.status !== filters.status) return false
    if (filters.source && booking.source_file !== filters.source) return false
    if (filters.reconciliation && bookingAmountReconciliation(booking).status !== filters.reconciliation) return false
    if (filters.matchingReview && bookingMatchingReview(booking).status !== filters.matchingReview) return false
    if (filters.documentType && bookingDocumentType(booking) !== filters.documentType) return false
    if (filters.usageCategory && bookingUsageCategory(booking) !== filters.usageCategory) return false
    if (!search) return true

    const reconciliation = bookingAmountReconciliation(booking)

    return [
      booking.date,
      booking.counterparty,
      booking.purpose,
      booking.vendor_name ?? '',
      booking.source_file,
      booking.receipt_id ?? '',
      booking.receipt_status ?? '',
      bookingMatchStatusLabel(booking),
      bookingReceiptStatusLabel(booking),
      bookingDocumentTypeLabel(booking),
      bookingUsageCategoryLabel(booking),
      reconciliation.label,
      reconciliation.detail,
      bookingMatchingReview(booking).label,
      bookingMatchingReview(booking).detail,
      reconciliation.referenceLabel ?? '',
    ].some((value) => value.toLowerCase().includes(search))
  })
}

function compareText(a: string | null | undefined, b: string | null | undefined): number {
  return (a ?? '').localeCompare(b ?? '', 'de', { sensitivity: 'base', numeric: true })
}

function sortValue(booking: BookingItem, key: DocumentSortKey): string | number {
  switch (key) {
    case 'amount':
      return booking.amount
    case 'status':
      return bookingMatchStatusLabel(booking)
    case 'receiptStatus':
      return bookingReceiptStatusLabel(booking)
    case 'reconciliation': {
      const reconciliation = bookingAmountReconciliation(booking)
      return `${reconciliation.label} ${reconciliation.detail}`
    }
    case 'matchingReview': {
      const review = bookingMatchingReview(booking)
      return `${review.label} ${review.bestConfidence ?? -1}`
    }
    case 'vendor':
      return booking.vendor_name ?? ''
    case 'source':
      return booking.source_file
    case 'documentType':
      return bookingDocumentTypeLabel(booking)
    case 'usageCategory':
      return bookingUsageCategoryLabel(booking)
    case 'action':
      if (bookingHasExpense(booking) && !booking.receipt_id) return 'Beleg erfassen'
      if (booking.receipt_id) return 'Erledigt'
      return 'Nicht verfügbar'
    case 'counterparty':
      return booking.counterparty
    case 'date':
    default:
      return booking.date
  }
}

export function sortBookings(bookings: BookingItem[], sort: DocumentSort): BookingItem[] {
  const direction = sort.direction === 'asc' ? 1 : -1

  return bookings
    .map((booking, index) => ({ booking, index }))
    .sort((left, right) => {
      const a = sortValue(left.booking, sort.key)
      const b = sortValue(right.booking, sort.key)
      const result = typeof a === 'number' && typeof b === 'number'
        ? a - b
        : compareText(String(a), String(b))

      return result === 0 ? left.index - right.index : result * direction
    })
    .map(({ booking }) => booking)
}

export function paginateBookings<T>(items: T[], page: number, pageSize: number): PageResult<T> {
  const safePageSize = Math.max(1, pageSize)
  const totalPages = Math.max(1, Math.ceil(items.length / safePageSize))
  const safePage = Math.min(Math.max(0, page), totalPages - 1)
  const start = safePage * safePageSize
  const pageItems = items.slice(start, start + safePageSize)

  return {
    items: pageItems,
    page: safePage,
    pageSize: safePageSize,
    total: items.length,
    totalPages,
    from: items.length === 0 ? 0 : start + 1,
    to: Math.min(start + safePageSize, items.length),
  }
}

export function filterBookingsByIds(bookings: BookingItem[], ids: Set<string>): BookingItem[] {
  if (ids.size === 0) return bookings
  return bookings.filter((booking) => ids.has(booking.id))
}

export function summarizeBookings(bookings: BookingItem[]) {
  const summary = {
    total: bookings.length,
    totalAmount: 0,
    totalVolume: 0,
    matched: 0,
    matchedIncomplete: 0,
    unmatched: 0,
    ignored: 0,
    matchedAmount: 0,
    matchedVolume: 0,
    matchedIncompleteAmount: 0,
    matchedIncompleteVolume: 0,
    receiptLinked: 0,
    receiptLinkedAmount: 0,
    receiptLinkedVolume: 0,
    missingReceipt: 0,
    missingReceiptAmount: 0,
    missingReceiptVolume: 0,
    unmatchedAmount: 0,
    unmatchedVolume: 0,
    ignoredAmount: 0,
    ignoredVolume: 0,
  }

  for (const booking of bookings) {
    summary.totalAmount += booking.amount
    summary.totalVolume += Math.abs(booking.amount)
    if (booking.receipt_id) {
      summary.receiptLinked += 1
      summary.receiptLinkedAmount += booking.amount
      summary.receiptLinkedVolume += Math.abs(booking.amount)
    } else if (bookingHasExpense(booking)) {
      summary.missingReceipt += 1
      summary.missingReceiptAmount += booking.amount
      summary.missingReceiptVolume += Math.abs(booking.amount)
    }

    if (booking.status === 'matched' && booking.vendor_name) {
      summary.matched += 1
      summary.matchedAmount += booking.amount
      summary.matchedVolume += Math.abs(booking.amount)
    } else if (booking.status === 'matched') {
      summary.matchedIncomplete += 1
      summary.matchedIncompleteAmount += booking.amount
      summary.matchedIncompleteVolume += Math.abs(booking.amount)
    } else if (booking.status === 'unmatched') {
      summary.unmatched += 1
      summary.unmatchedAmount += booking.amount
      summary.unmatchedVolume += Math.abs(booking.amount)
    } else {
      summary.ignored += 1
      summary.ignoredAmount += booking.amount
      summary.ignoredVolume += Math.abs(booking.amount)
    }
  }

  return summary
}

export function summarizeSources(bookings: BookingItem[]) {
  const bySource = new Map<string, DocumentSourceSummary>()

  for (const booking of bookings) {
    const existing = bySource.get(booking.source_file)
    if (existing) {
      existing.count += 1
      existing.amount += booking.amount
      if (booking.date > existing.latestDate) existing.latestDate = booking.date
      const month = Number(booking.date.slice(5, 7))
      if (month >= 1 && month <= 12 && !existing.months.includes(month)) existing.months.push(month)
      if (booking.status === 'unmatched') existing.unmatchedCount += 1
      if (bookingHasExpense(booking) && !booking.receipt_id) existing.missingReceiptCount += 1
    } else {
      const month = Number(booking.date.slice(5, 7))
      bySource.set(booking.source_file, {
        source: booking.source_file,
        label: sourceLabel(booking.source_file),
        count: 1,
        amount: booking.amount,
        latestDate: booking.date,
        months: month >= 1 && month <= 12 ? [month] : [],
        unmatchedCount: booking.status === 'unmatched' ? 1 : 0,
        missingReceiptCount: bookingHasExpense(booking) && !booking.receipt_id ? 1 : 0,
      })
    }
  }

  return Array.from(bySource.values())
    .map((source) => ({ ...source, months: source.months.slice().sort((a, b) => a - b) }))
    .sort((a, b) => compareText(b.latestDate, a.latestDate))
}

const EXPORT_HEADER = [
  'Buchungs-ID',
  'Datum',
  'Buchungsstatus',
  'Belegtyp',
  'Kategorie',
  'Beleg-ID',
  'Belegstatus',
  'Gegenpartei',
  'Verwendungszweck',
  'Betrag (EUR)',
  'Zugeordnet zu',
  'Quelle',
  'Matching-Pruefstatus',
  'Matching-Grundlage',
  'Klaerhinweis',
]

export function documentEvidenceFilename(year: number, scope: 'selected' | 'filtered'): string {
  return `FYNESTRA_Belegzentrale_Kontobewegungen_${year}_${scope}.csv`
}

export function buildDocumentEvidenceCsv(
  bookings: BookingItem[],
  meta: { year: number; scopeLabel: string; generatedAt?: string },
): string {
  const summary = summarizeBookings(bookings)
  const lines = [
    csvField('FYNESTRA Belegzentrale Kontobewegungen'),
    [csvField('Jahr'), csvField(String(meta.year))].join(';'),
    [csvField('Umfang'), csvField(meta.scopeLabel)].join(';'),
    [csvField('Erzeugt am'), csvField(meta.generatedAt ?? new Date().toISOString())].join(';'),
    [csvField('Positionen'), csvField(String(summary.total))].join(';'),
    [csvField('Summe EUR'), csvNumberField(summary.totalAmount)].join(';'),
    [csvField('Zugeordnet'), csvField(String(summary.matched))].join(';'),
    [csvField('Zuordnung unvollstaendig'), csvField(String(summary.matchedIncomplete))].join(';'),
    [csvField('Beleg verknuepft'), csvField(String(summary.receiptLinked))].join(';'),
    [csvField('Beleg fehlt'), csvField(String(summary.missingReceipt))].join(';'),
    [csvField('Offen'), csvField(String(summary.unmatched))].join(';'),
    [csvField('Ignoriert'), csvField(String(summary.ignored))].join(';'),
    '',
    csvField('Hinweis: Diese CSV ist eine Arbeits- und Nachweisliste aus den importierten Kontobewegungen. Sie erzeugt keine Steuer-Kennziffern und ersetzt nicht die fachliche Endkontrolle.'),
    '',
    EXPORT_HEADER.map(csvField).join(';'),
  ]

  for (const booking of bookings) {
    lines.push([
      csvField(booking.id),
      csvField(booking.date),
      csvField(bookingMatchStatusLabel(booking)),
      csvField(bookingDocumentTypeLabel(booking)),
      csvField(bookingUsageCategoryLabel(booking)),
      csvField(booking.receipt_id),
      csvField(bookingReceiptStatusLabel(booking)),
      csvField(booking.counterparty),
      csvField(booking.purpose),
      csvNumberField(booking.amount),
      csvField(booking.vendor_name),
      csvField(booking.source_file),
      csvField(bookingMatchingReview(booking).label),
      csvField(bookingMatchingReview(booking).detail),
      csvField(bookingActionHint(booking)),
    ].join(';'))
  }

  return lines.join('\r\n')
}
