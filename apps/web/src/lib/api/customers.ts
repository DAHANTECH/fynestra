import { useQuery } from '@tanstack/react-query'
import { apiClient } from './client'

export interface CustomerOrderRow {
  id: string
  external_order_id: string | null
  order_number: string | null
  date: string | null
  status: string | null
  paid: boolean
  products: string[]
  total_brutto: number
  currency: string
  product_version?: string | null
}

export interface CustomerTestimonialAnswerRow {
  question: string
  answer: string
  type: string
}

export interface CustomerTestimonialRow {
  id: string
  source: string
  external_response_id: string
  form_id: string
  form_title: string | null
  submitted_at: string | null
  respondent_name: string | null
  rating: number | null
  summary_text: string | null
  answers: CustomerTestimonialAnswerRow[]
}

export interface CustomerReviewHistoryEntryRow {
  id: string
  happened_at: string
  kind: 'sha' | 'duplicate' | string
  action: string
  detail: string
  reason: string | null
  source: string | null
}

export interface CustomerRow {
  id: string
  name: string
  display_name: string | null
  email: string | null
  merged_into_customer_id: string | null
  external_source: string | null
  external_id: string | null
  contact_person: string | null
  phone: string | null
  ust_idnr: string | null
  strasse: string | null
  plz: string | null
  ort: string | null
  land: string | null
  status: 'active' | 'inactive' | 'blocked'
  testimonial_status: 'unknown' | 'requested' | 'received' | 'not_requested'
  notes: string | null
  url: string | null
  first_order_date: string | null
  // Live-Aggregat aus belegtransaktion (type='income')
  order_count: number
  revenue_netto: number
  revenue_brutto: number
  last_order_date: string | null
  products: string[]
  product_types?: Record<string, 'versioned' | 'unversioned' | 'accessory'>
  sha_version: string | null
  sha_version_auto: string | null
  sha_version_override: string | null
  order_history: CustomerOrderRow[]
  testimonials: CustomerTestimonialRow[]
  review_history?: CustomerReviewHistoryEntryRow[]
}

interface CustomerFilters {
  status?: string
  search?: string
  year?: number
  limit?: number
  sort?: string
  direction?: 'asc' | 'desc'
}

export type CustomerUpdate = Partial<Pick<CustomerRow,
  'name' | 'display_name' | 'email' | 'contact_person' | 'phone' | 'ust_idnr' |
  'strasse' | 'plz' | 'ort' | 'land' | 'status' | 'testimonial_status' |
  'sha_version_override' | 'notes' | 'url'
>> & {
  review_reason?: string | null
}

export type CustomerCreate = Pick<CustomerRow, 'name'> & CustomerUpdate

export interface CustomerImportSummary {
  created: number
  updated: number
  skipped: number
  errors: string[]
}

/** Ein Prüffall der Versandherkunft aus dem WooCommerce-Sync. `art`: gemischt, prüffall oder
 *  teilbelege_abweichung; `teilbelege`: der Lauf hat die Aufteilung als Teilbelege angelegt. */
export interface HerkunftPrüffall {
  bestellung: string
  art: string
  verbindlich?: boolean
  teilbelege?: boolean
  /** Warum der Sync diese gemischte Bestellung nie selbst aufteilt (FiBu-Jahr, ohne Zustand, eingeordnet). */
  nicht_aufteilbar?: string | null
  teile: { herkunft: string; netto: number }[]
  gruende: string[]
}

export interface WooCommerceCustomerSyncSummary {
  orders_seen: number
  paid_orders: number
  created: number
  updated: number
  snapshots: number
  skipped_without_email: number
  // ⛔ Die drei Zähler, an denen fachliche Klärung hängt. Sie stehen seit dem 21.08.2026
  // (bzw. 25.08.) in der API-Antwort, fehlten hier aber - die Revenue-Seite zeigte
  // deshalb jeden Lauf als glatten Erfolg, auch wenn er Klärungsfälle hinterliess
  // (Codex-Review 25.08.2026, Runde 8, P2). Optional, weil eine ältere Antwort sie nicht
  // trägt; buildWooCommerceSyncMeldung liest sie dann als 0.
  revenue_ohne_herkunft?: number
  revenue_steuerdrift?: number
  revenue_herkunft_konflikte?: number
  /** Je Ursache, wie oft ein neu angelegter Beleg ohne Versandherkunft blieb. */
  herkunft_gruende?: Record<string, number>
  /** Aufteilungen und Prüffälle der Versandherkunft (Plan Versandherkunft, P2-2 und P2-5). */
  herkunft_prueffaelle?: HerkunftPrüffall[]
  errors: string[]
}

export interface CustomerTestimonialSyncSummary {
  typeform_emails: number
  typeform_snapshots: number
  hubspot_testimonial_emails: number
  combined_testimonial_emails: number
  matched_testimonial_customers: number
  matched_typeform_snapshots: number
  testimonial_updates: number
  errors: Record<string, string>
}

export function useCustomersQuery(filters: CustomerFilters = {}) {
  const params = new URLSearchParams()
  if (filters.status) params.set('status', filters.status)
  if (filters.search) params.set('search', filters.search)
  if (filters.year)   params.set('year', String(filters.year))
  if (filters.limit)  params.set('limit', String(filters.limit))
  if (filters.sort) params.set('sort', filters.sort)
  if (filters.direction) params.set('direction', filters.direction)
  const qs = params.toString()

  return useQuery({
    queryKey: ['customers', filters],
    queryFn: ({ signal }) =>
      apiClient.get<CustomerRow[]>(`/customers${qs ? `?${qs}` : ''}`, signal),
    staleTime: 2 * 60_000,
  })
}

export function useCustomerQuery(id: string, year?: number) {
  return useQuery({
    queryKey: ['customers', id, year],
    queryFn: ({ signal }) =>
      apiClient.get<CustomerRow>(`/customers/${id}${year ? `?year=${year}` : ''}`, signal),
    enabled: !!id,
  })
}

export function patchCustomer(id: string, body: CustomerUpdate) {
  return apiClient.patch<CustomerRow>(`/customers/${id}`, body)
}

export function createCustomer(body: CustomerCreate) {
  return apiClient.post<CustomerRow>('/customers', body)
}

export function syncWooCommerceCustomers() {
  return apiClient.post<WooCommerceCustomerSyncSummary>('/customers/sync-woocommerce', {})
}

/**
 * Der offene Klärungsbestand der WooCommerce-Belege, aus der Datenbank gezählt.
 *
 * ⛔ Nicht zu verwechseln mit den Zählern in `WooCommerceCustomerSyncSummary`. Die melden,
 * was EIN Lauf verändert hat; ein zweiter Sync ohne Änderung im Shop meldet dort 0, obwohl
 * dieselben Belege offen bleiben. Genau deshalb zeigt die Revenue-Seite seit dem 26.08.2026
 * bewusst kein "alles geklärt" - erst diese Zahlen erlauben die Aussage.
 *
 * Jede Lage hat eine `*_unbestimmt`-Zwillingszahl: Belege, über die niemand etwas
 * festgestellt hat. Sie sind weder geklärt noch offen und dürfen in keiner der beiden
 * Richtungen mitgezählt werden.
 */
export interface WooCommerceKlaerungsbestand {
  year: number | null
  gesamt: number
  herkunft_offen: number
  herkunft_fibu_gesperrt: number
  herkunft_unbestimmt: number
  zu_pruefen: number
  steuerdrift: number
  steuerdrift_unbestimmt: number
}

export function useWooCommerceKlaerungsbestandQuery(year?: number) {
  return useQuery({
    queryKey: ['woocommerce-klaerungsbestand', year ?? null],
    queryFn: ({ signal }) =>
      apiClient.get<WooCommerceKlaerungsbestand>(
        `/documents/woocommerce/klaerungsbestand${year ? `?year=${year}` : ''}`, signal),
    staleTime: 2 * 60_000,
  })
}

export function syncCustomerTestimonials() {
  return apiClient.post<CustomerTestimonialSyncSummary>('/customers/sync-testimonials', {})
}

export async function importCustomersCsv(file: File): Promise<CustomerImportSummary> {
  const form = new FormData()
  form.append('file', file)
  const res = await apiClient.response('/customers/import-csv', { method: 'POST', body: form })
  if (!res.ok) {
    const body = await res.text().catch(() => '')
    let message = body
    try {
      const parsed = JSON.parse(body)
      if (typeof parsed?.detail === 'string') message = parsed.detail
    } catch { /* keep raw body */ }
    throw new Error(message || 'CSV-Import fehlgeschlagen.')
  }
  return res.json()
}
