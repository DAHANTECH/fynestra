import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { apiClient } from './client'

export interface InvoicePosition {
  id: string
  position_nr: number
  description: string
  quantity: number
  unit_price_netto: number
  ust_rate: number
  total_netto: number
  total_brutto: number
}

export interface InvoiceRow {
  id: string
  invoice_number: string | null
  customer_id: string
  customer_name: string
  date: string
  month: number
  year: number
  brutto: number
  netto: number
  ust_amount: number
  ust_rate: number
  payment_status: 'paid' | 'open' | 'overdue' | 'unknown'
  bezahlt_am?: string | null
  description: string | null
  notes: string | null
  is_cancelled: boolean
  created_at: string
  /** Eigene Rechnung mit Stornorechnung (Original oder Gegenbeleg). */
  storno_paar?: boolean
  /** Hinweis, wenn die Übergabe an den Steuerpaket-Generator nach einer Änderung fehlschlug. */
  export_hinweis?: string | null
}

export interface InvoiceDetail extends InvoiceRow {
  positions: InvoicePosition[]
}

export interface PositionInput {
  description: string
  quantity: number
  unit_price_netto: number
  ust_rate: number
}

export interface InvoiceCreateBody {
  customer_id: string
  date: string
  invoice_number?: string
  description?: string
  notes?: string
  positions: PositionInput[]
}

export interface InvoicePaymentOption {
  kind: 'sepa' | 'paypal' | string
  label: string
  subtitle: string
  payload: string | null
  url: string | null
  enabled: boolean
  warning: string | null
}

export interface InvoiceProductOption {
  id: string
  name: string
  sku: string | null
  unit: string
  default_price_netto: number
  ust_rate: number
}

export interface InvoicePaymentOptions {
  invoice_id: string
  invoice_number: string
  amount: number
  currency: string
  options: InvoicePaymentOption[]
}

export interface InvoiceEmailDraftDefaults {
  to_email: string | null
  subject: string
  body: string
  filename: string
  e_invoice_filename: string
}

export interface RevenueMonthSummary {
  month: number
  brutto: number
  netto: number
  ust_amount: number
  orders: number
  quantity: number
}

export interface RevenueProductSummary {
  label: string
  quantity: number
  brutto: number
  netto: number
  orders: number
}

export interface WooCommerceRevenueSummary {
  year: number
  source: 'woocommerce'
  total_brutto: number
  total_netto: number
  total_ust_amount: number
  total_orders: number
  total_quantity: number
  months: RevenueMonthSummary[]
  products: RevenueProductSummary[]
  monthly_products: Record<string, RevenueProductSummary[]>
}

function invalidateInvoiceImpactQueries(qc: ReturnType<typeof useQueryClient>) {
  qc.invalidateQueries({ queryKey: ['invoices'] })
  qc.invalidateQueries({ queryKey: ['customers'] })
  qc.invalidateQueries({ queryKey: ['tax-classification'] })
  qc.invalidateQueries({ queryKey: ['belegliste'] })
  qc.invalidateQueries({ queryKey: ['vat-ledger'] })
  // Manuelle Rechnungen zählen im Cockpit als Umsatz.
  qc.invalidateQueries({ queryKey: ['finance-cockpit'] })
}

export function useInvoicesQuery(opts: { year?: number; customer_id?: string; state?: 'active' | 'cancelled' | 'all' } = {}) {
  const params = new URLSearchParams()
  if (opts.year) params.set('year', String(opts.year))
  if (opts.customer_id) params.set('customer_id', opts.customer_id)
  if (opts.state) params.set('state', opts.state)
  const qs = params.toString()

  return useQuery({
    queryKey: ['invoices', opts],
    queryFn: ({ signal }) =>
      apiClient.get<InvoiceRow[]>(`/invoices${qs ? `?${qs}` : ''}`, signal),
    staleTime: 60_000,
  })
}

export function useInvoiceDetailQuery(id: string | null) {
  return useQuery({
    queryKey: ['invoices', id],
    queryFn: ({ signal }) => apiClient.get<InvoiceDetail>(`/invoices/${id}`, signal),
    enabled: !!id,
    staleTime: 60_000,
  })
}

export function useNextInvoiceNumber(year: number) {
  return useQuery({
    queryKey: ['invoices', 'next-number', year],
    queryFn: ({ signal }) =>
      apiClient.get<{ suggestion: string }>(`/invoices/next-number?year=${year}`, signal),
    staleTime: 0,
  })
}

export function useWooCommerceRevenueSummary(year: number) {
  return useQuery({
    queryKey: ['woocommerce-revenue-summary', year],
    queryFn: ({ signal }) =>
      apiClient.get<WooCommerceRevenueSummary>(`/invoices/woocommerce-summary?year=${year}`, signal),
    staleTime: 60_000,
  })
}

export function useInvoiceProductsQuery() {
  return useQuery({
    queryKey: ['invoices', 'products'],
    queryFn: ({ signal }) =>
      apiClient.get<InvoiceProductOption[]>('/invoices/products', signal),
    staleTime: 10 * 60_000,
  })
}

export function useCreateInvoice() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (body: InvoiceCreateBody) =>
      apiClient.post<InvoiceDetail>('/invoices', body),
    onSuccess: () => {
      invalidateInvoiceImpactQueries(qc)
    },
  })
}

export function useUpdateInvoice() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ invoiceId, body }: { invoiceId: string; body: InvoiceCreateBody }) =>
      apiClient.put<InvoiceDetail>(`/invoices/${invoiceId}`, body),
    onSuccess: () => {
      invalidateInvoiceImpactQueries(qc)
    },
  })
}

export function useUpdatePaymentStatus() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ invoiceId, status, paid_on }: { invoiceId: string; status: string; paid_on?: string }) =>
      apiClient.patch<InvoiceRow>(`/invoices/${invoiceId}/payment-status`, { status, paid_on }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['invoices'] })
      qc.invalidateQueries({ queryKey: ['steuerpaket-preview'] })
    },
  })
}

export function useCancelInvoice() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ invoiceId, reason }: { invoiceId: string; reason?: string }) =>
      apiClient.post<InvoiceRow>(`/invoices/${invoiceId}/cancel`, { reason }),
    onSuccess: () => {
      invalidateInvoiceImpactQueries(qc)
    },
  })
}

export function useDeleteInvoice() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (invoiceId: string) =>
      apiClient.delete<void>(`/invoices/${invoiceId}`),
    onSuccess: () => {
      invalidateInvoiceImpactQueries(qc)
    },
  })
}

export function useInvoicePaymentOptionsQuery(id: string | null) {
  return useQuery({
    queryKey: ['invoices', id, 'payment-options'],
    queryFn: ({ signal }) =>
      apiClient.get<InvoicePaymentOptions>(`/invoices/${id}/payment-options`, signal),
    enabled: !!id,
    staleTime: 60_000,
  })
}

export function useInvoiceEmailDraftDefaultsQuery(id: string | null) {
  return useQuery({
    queryKey: ['invoices', id, 'email-draft-defaults'],
    queryFn: ({ signal }) =>
      apiClient.get<InvoiceEmailDraftDefaults>(`/invoices/${id}/email-draft-defaults`, signal),
    enabled: !!id,
    staleTime: 60_000,
  })
}
