import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { apiClient } from './client'

export interface FyrstImportDraftSummary {
  id: string
  filename: string
  file_sha256: string
  target_year: number | null
  format: 'fyrst_raw' | 'fyrst_categorized' | 'datev_kontobewegungen' | 'bank_standard'
  status: 'validated' | 'has_errors' | 'invalid'
  row_count: number
  valid_count: number
  importable_count: number
  duplicate_count: number
  error_count: number
  total_inflow: number
  total_outflow: number
  covered_months: number[]
  missing_months: number[]
  out_of_year_count: number
}

export interface FyrstImportDraftRow {
  id: string
  draft_id: string
  row_no: number
  row_status: 'valid' | 'error'
  duplicate_scope: 'none' | 'existing_booking' | 'existing_draft' | 'batch' | 'out_of_year' | 'not_applicable'
  booking_date: string | null
  year: number | null
  month: number | null
  direction: 'inflow' | 'outflow' | null
  counterparty: string
  purpose: string
  amount: number | null
  import_key: string | null
  error_message: string | null
}

export interface FyrstImportDraftResponse {
  draft: FyrstImportDraftSummary
  preview_rows: FyrstImportDraftRow[]
  note: string
}

export interface FyrstImportDraftCommitResponse {
  draft_id: string
  status: 'committed' | 'partial' | 'noop'
  inserted_count: number
  already_committed_count: number
  skipped_duplicate_count: number
  skipped_not_importable_count: number
  bank_transaction_ids: string[]
  note: string
}

export type FyrstMatchStatus = 'unmatched' | 'matched' | 'ignored'
export type FyrstMatchReviewStatus = FyrstMatchStatus | 'missing_receipt'
export type FyrstReceiptTaskStatus = 'all' | 'open' | 'resolved' | 'cancelled'
export type FyrstReceiptTaskSort = 'priority' | 'age_desc' | 'vendor'

export interface FyrstMatchVendorSuggestion {
  id: string
  name: string
  category_id: string | null
  category_name: string | null
  cost_type: string | null
  score: number
  reasons: string[]
  last_expense_date: string | null
}

export interface FyrstMatchExpenseSuggestion {
  id: string
  vendor_id: string
  vendor_name: string
  category_id: string | null
  category_name: string | null
  amount_netto: number
  vat_rate: number
  date: string
  notes: string | null
  receipt_id: string | null
  score: number
  reasons: string[]
  already_linked: boolean
  source?: 'expense' | 'belegtransaktion'
}

export interface FyrstMatchBelegtransaktionDetail {
  id: string
  vendor_id: string
  vendor_name: string
  brutto: number | null
  netto: number | null
  date: string
  month: number
  year: number
  beleg_path: string | null
  notes: string | null
  payment_status: string
  payment_date: string | null
  invoice_number: string | null
}

export interface FyrstMatchExpenseDetail {
  id: string
  vendor_id: string
  vendor_name: string
  category_id: string | null
  category_name: string | null
  cost_type: string | null
  amount_netto: number
  vat_rate: number
  date: string
  month: number
  year: number
  receipt_id: string | null
  notes: string | null
  import_key: string | null
}

export interface FyrstMatchReceiptDetail {
  id: string
  vendor_id: string | null
  file_path: string | null
  mime_type: string | null
  invoice_number: string | null
  document_date: string | null
  gross_amount: number | null
  vat_amount: number | null
  status: string
  notes: string | null
}

export interface FyrstMatchReceiptTaskDetail {
  id: string
  status: string
  note: string | null
  created_at: string
}

export interface FyrstMatchReviewItem {
  id: string
  date: string
  month: number
  year: number
  direction: 'inflow' | 'outflow' | null
  counterparty: string
  purpose: string
  amount: number
  status: FyrstMatchStatus
  source_file: string
  vendor_id: string | null
  vendor_name: string | null
  expense_id: string | null
  expense_vendor_name: string | null
  reconciliation_status: 'open' | 'ignored' | 'missing_expense' | 'missing_receipt' | 'matched_with_receipt'
  reconciliation_label: string
  receipt_check: 'ok' | 'missing' | 'not_applicable'
  receipt_issue: string | null
  expense_detail: FyrstMatchExpenseDetail | null
  receipt_detail: FyrstMatchReceiptDetail | null
  receipt_task: FyrstMatchReceiptTaskDetail | null
  belegtransaktion_detail?: FyrstMatchBelegtransaktionDetail | null
  vendor_suggestions: FyrstMatchVendorSuggestion[]
  expense_suggestions: FyrstMatchExpenseSuggestion[]
  beleg_suggestions?: FyrstMatchExpenseSuggestion[]
}

export interface FyrstMatchReviewSummary {
  year: number | null
  status: FyrstMatchReviewStatus
  total: number
  unmatched_count: number
  matched_count: number
  ignored_count: number
  missing_receipt_count: number
}

export interface FyrstMatchReviewResponse {
  summary: FyrstMatchReviewSummary
  items: FyrstMatchReviewItem[]
  note: string
}

export interface FyrstMatchActionResponse {
  booking_id: string
  status: FyrstMatchStatus
  vendor_id: string | null
  expense_id: string | null
  belegtransaktion_id?: string | null
  note: string
}

export interface FyrstReceiptTaskActionResponse {
  booking_id: string
  expense_id: string
  task_id: string
  status: string
  note: string
}

export interface FyrstReceiptLinkActionResponse {
  booking_id: string
  expense_id: string
  receipt_id: string
  note: string
}

export interface FyrstReceiptTaskCandidateReceipt {
  id: string
  vendor_id: string | null
  file_path: string | null
  invoice_number: string | null
  document_date: string | null
  gross_amount: number | null
  status: string
}

export interface FyrstReceiptTaskHistoryEntry {
  changed_at: string
  action: string
  status: string | null
  reason: string | null
  receipt_id: string | null
  receipt_invoice_number: string | null
  receipt_file_path: string | null
}

export interface FyrstReceiptTaskListItem {
  id: string
  status: 'open' | 'resolved' | 'cancelled'
  source: string
  bank_transaction_id: string | null
  expense_id: string
  vendor_id: string | null
  vendor_name: string | null
  amount: number
  booking_date: string | null
  created_at: string
  closed_at: string | null
  resolved_at: string | null
  resolved_receipt_id: string | null
  cancel_reason: string | null
  receipt_invoice_number: string | null
  receipt_file_path: string | null
  note: string | null
  age_days: number
  candidate_receipts: FyrstReceiptTaskCandidateReceipt[]
  history: FyrstReceiptTaskHistoryEntry[]
}

export interface FyrstReceiptTaskListSummary {
  year: number | null
  status: FyrstReceiptTaskStatus
  total: number
  open_count: number
  resolved_count: number
  cancelled_count: number
}

export interface FyrstReceiptTaskListResponse {
  summary: FyrstReceiptTaskListSummary
  items: FyrstReceiptTaskListItem[]
  note: string
}

export interface FyrstReceiptTaskStatusActionResponse {
  task_id: string
  status: 'open' | 'resolved' | 'cancelled'
  note: string
}

export interface FyrstReceiptTaskBulkStatusActionResponse {
  requested_count: number
  updated_count: number
  skipped_count: number
  task_ids: string[]
  status: 'cancelled'
  note: string
}

export interface VorsteuerKontierungsentscheidungApplyRequest {
  vendor_id: string
  category_id: string
  expected_previous_category_id: string | null
  expected_datev_konto: string
  reason?: string | null
  confirmed: true
}

export interface VorsteuerKontierungsentscheidungApplyResponse {
  vendor_id: string
  vendor_name: string
  previous_category_id: string | null
  previous_category_name: string | null
  category_id: string
  category_name: string
  datev_konto: string
  datev_konto_name: string
  updated: boolean
  note: string
}

export interface VorsteuerKontierungszielItem {
  category_id: string
  category_name: string
  cost_type: string
  datev_konto: string
  datev_konto_name: string
}

export interface VorsteuerKontierungszielResponse {
  items: VorsteuerKontierungszielItem[]
  note: string
}

async function createFyrstCsvDraft(file: File, year: number): Promise<FyrstImportDraftResponse> {
  const body = new FormData()
  body.append('file', file)
  const res = await apiClient.response(`/tax-package/fyrst-csv/drafts?year=${encodeURIComponent(year)}`, {
    method: 'POST',
    body,
  })
  if (!res.ok) {
    const text = await res.text().catch(() => '')
    let message = text
    try {
      const parsed = JSON.parse(text)
      if (typeof parsed?.detail === 'string') message = parsed.detail
    } catch { /* plain text */ }
    throw new Error(message || 'FYRST-CSV konnte nicht geprüft werden.')
  }
  return res.json()
}

async function commitFyrstCsvDraft(draftId: string): Promise<FyrstImportDraftCommitResponse> {
  const res = await apiClient.response(`/tax-package/fyrst-csv/drafts/${encodeURIComponent(draftId)}/commit`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ confirmed: true }),
  })
  if (!res.ok) {
    const text = await res.text().catch(() => '')
    let message = text
    try {
      const parsed = JSON.parse(text)
      if (typeof parsed?.detail === 'string') message = parsed.detail
    } catch { /* plain text */ }
    throw new Error(message || 'FYRST-Entwurf konnte nicht uebernommen werden.')
  }
  return res.json()
}

export function useCreateFyrstCsvDraft() {
  return useMutation({
    mutationFn: ({ file, year }: { file: File; year: number }) => createFyrstCsvDraft(file, year),
  })
}

export function useCommitFyrstCsvDraft() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ draftId }: { draftId: string }) => commitFyrstCsvDraft(draftId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['tax-package', 'fyrst-matching'] })
      qc.invalidateQueries({ queryKey: ['overview'] })
      qc.invalidateQueries({ queryKey: ['bookings'] })
      qc.invalidateQueries({ queryKey: ['finance-cockpit'] })
    },
  })
}

export function fetchFyrstMatchingReview(
  year: number,
  status: FyrstMatchReviewStatus,
  limit = 50,
  offset = 0,
  signal?: AbortSignal,
) {
  const params = new URLSearchParams()
  params.set('year', String(year))
  params.set('status', status)
  params.set('limit', String(limit))
  params.set('offset', String(offset))
  return apiClient.get<FyrstMatchReviewResponse>(`/tax-package/fyrst-matching/review?${params.toString()}`, signal)
}

export function useFyrstMatchingReview(year: number, status: FyrstMatchReviewStatus) {
  return useQuery({
    queryKey: ['tax-package', 'fyrst-matching', year, status],
    queryFn: ({ signal }) =>
      fetchFyrstMatchingReview(year, status, 50, 0, signal),
  })
}

export function fetchFyrstReceiptTasks(
  year: number,
  status: FyrstReceiptTaskStatus,
  sort: FyrstReceiptTaskSort = 'priority',
  limit = 50,
  offset = 0,
  signal?: AbortSignal,
) {
  const params = new URLSearchParams()
  params.set('year', String(year))
  params.set('status', status)
  params.set('sort', sort)
  params.set('limit', String(limit))
  params.set('offset', String(offset))
  return apiClient.get<FyrstReceiptTaskListResponse>(`/tax-package/fyrst-receipt-tasks?${params.toString()}`, signal)
}

export function useFyrstReceiptTasks(
  year: number,
  status: FyrstReceiptTaskStatus,
  sort: FyrstReceiptTaskSort = 'priority',
  limit = 50,
  offset = 0,
) {
  return useQuery({
    queryKey: ['tax-package', 'fyrst-receipt-tasks', year, status, sort, limit, offset],
    queryFn: ({ signal }) =>
      fetchFyrstReceiptTasks(year, status, sort, limit, offset, signal),
  })
}

function useFyrstMatchingInvalidation() {
  const qc = useQueryClient()
  return () => {
    return Promise.all([
      qc.invalidateQueries({ queryKey: ['tax-package', 'fyrst-matching'] }),
      qc.invalidateQueries({ queryKey: ['tax-package', 'fyrst-receipt-tasks'] }),
      qc.invalidateQueries({ queryKey: ['overview'] }),
      qc.invalidateQueries({ queryKey: ['bookings'] }),
    ])
  }
}

export function useMatchFyrstBooking() {
  const invalidate = useFyrstMatchingInvalidation()
  return useMutation({
    mutationFn: ({ bookingId, expenseId }: { bookingId: string; expenseId: string }) =>
      apiClient.post<FyrstMatchActionResponse>(
        `/tax-package/fyrst-matching/${encodeURIComponent(bookingId)}/match`,
        { expense_id: expenseId, confirmed: true },
      ),
    onSuccess: invalidate,
  })
}

export function useCreateFyrstReceiptTask() {
  const invalidate = useFyrstMatchingInvalidation()
  return useMutation({
    mutationFn: ({ bookingId, note }: { bookingId: string; note?: string }) =>
      apiClient.post<FyrstReceiptTaskActionResponse>(
        `/tax-package/fyrst-matching/${encodeURIComponent(bookingId)}/receipt-task`,
        { note: note ?? null, confirmed: true },
      ),
    onSuccess: invalidate,
  })
}

export function useLinkFyrstReceipt() {
  const invalidate = useFyrstMatchingInvalidation()
  return useMutation({
    mutationFn: ({ bookingId, receiptId }: { bookingId: string; receiptId: string }) =>
      apiClient.post<FyrstReceiptLinkActionResponse>(
        `/tax-package/fyrst-matching/${encodeURIComponent(bookingId)}/link-receipt`,
        { receipt_id: receiptId, confirmed: true },
      ),
    onSuccess: invalidate,
  })
}

export function useCancelFyrstReceiptTask() {
  const invalidate = useFyrstMatchingInvalidation()
  return useMutation({
    mutationFn: ({ taskId, reason }: { taskId: string; reason?: string }) =>
      apiClient.post<FyrstReceiptTaskStatusActionResponse>(
        `/tax-package/fyrst-receipt-tasks/${encodeURIComponent(taskId)}/cancel`,
        { reason: reason ?? null, confirmed: true },
      ),
    onSuccess: invalidate,
  })
}

export function useBulkCancelFyrstReceiptTasks() {
  const invalidate = useFyrstMatchingInvalidation()
  return useMutation({
    mutationFn: ({ taskIds, reason }: { taskIds: string[]; reason?: string }) =>
      apiClient.post<FyrstReceiptTaskBulkStatusActionResponse>(
        '/tax-package/fyrst-receipt-tasks/bulk-cancel',
        { task_ids: taskIds, reason: reason ?? null, confirmed: true },
      ),
    onSuccess: invalidate,
  })
}

export function useReopenFyrstReceiptTask() {
  const invalidate = useFyrstMatchingInvalidation()
  return useMutation({
    mutationFn: ({ taskId, reason }: { taskId: string; reason?: string }) =>
      apiClient.post<FyrstReceiptTaskStatusActionResponse>(
        `/tax-package/fyrst-receipt-tasks/${encodeURIComponent(taskId)}/reopen`,
        { reason: reason ?? null, confirmed: true },
      ),
    onSuccess: invalidate,
  })
}

export function useIgnoreFyrstBooking() {
  const invalidate = useFyrstMatchingInvalidation()
  return useMutation({
    mutationFn: ({ bookingId, reason }: { bookingId: string; reason?: string }) =>
      apiClient.post<FyrstMatchActionResponse>(
        `/tax-package/fyrst-matching/${encodeURIComponent(bookingId)}/ignore`,
        { reason: reason ?? null, confirmed: true },
      ),
    onSuccess: invalidate,
  })
}

export function useUndoFyrstBookingMatch() {
  const invalidate = useFyrstMatchingInvalidation()
  return useMutation({
    mutationFn: ({ bookingId }: { bookingId: string }) =>
      apiClient.post<FyrstMatchActionResponse>(
        `/tax-package/fyrst-matching/${encodeURIComponent(bookingId)}/undo`,
        { confirmed: true },
      ),
    onSuccess: invalidate,
  })
}

export function useApplyVorsteuerKontierungsentscheidung() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (body: VorsteuerKontierungsentscheidungApplyRequest) =>
      apiClient.post<VorsteuerKontierungsentscheidungApplyResponse>(
        '/tax-package/vorsteuer-kontierungsentscheidung/apply',
        body,
      ),
    onSuccess: () => Promise.all([
      qc.invalidateQueries({ queryKey: ['vorsteuer-belegliste'] }),
      qc.invalidateQueries({ queryKey: ['tax-classification'] }),
      qc.invalidateQueries({ queryKey: ['tax-package', 'fyrst-matching'] }),
      qc.invalidateQueries({ queryKey: ['tax-package', 'fyrst-receipt-tasks'] }),
      qc.invalidateQueries({ queryKey: ['overview'] }),
      qc.invalidateQueries({ queryKey: ['vendors'] }),
    ]),
  })
}

export function useVorsteuerKontierungsziele() {
  return useQuery({
    queryKey: ['tax-package', 'vorsteuer-kontierungsziele'],
    queryFn: ({ signal }) =>
      apiClient.get<VorsteuerKontierungszielResponse>('/tax-package/vorsteuer-kontierungsziele', signal),
  })
}
