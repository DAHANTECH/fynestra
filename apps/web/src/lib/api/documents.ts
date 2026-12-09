import { apiClient } from '@/lib/api/client'
import type { HerkunftPrüffall } from './customers'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import type { ReceiptDocumentType } from './types'

export interface DocumentFyrstImportDraftSummary {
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

export interface DocumentFyrstImportDraftRow {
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

export interface DocumentFyrstImportDraftStorage {
  storage_target: 'drive' | 'local' | null
  storage_status: 'archived' | 'reused' | 'skipped' | 'failed' | 'source' | null
  drive_file_id: string | null
  drive_file_url: string | null
  local_path: string | null
  storage_message: string | null
}

export interface DocumentFyrstImportDraftResponse {
  draft: DocumentFyrstImportDraftSummary
  preview_rows: DocumentFyrstImportDraftRow[]
  storage: DocumentFyrstImportDraftStorage | null
  note: string
}

export interface DocumentFyrstSourceFile {
  ref: string
  name: string
  modified_time: string | null
  size: number | null
}

export interface DocumentFyrstSourceResponse {
  source_type: 'drive' | 'local' | null
  files: DocumentFyrstSourceFile[]
  note: string
}

export interface DocumentFyrstImportDraftCommitResponse {
  draft_id: string
  status: 'committed' | 'partial' | 'noop'
  inserted_count: number
  already_committed_count: number
  skipped_duplicate_count: number
  skipped_not_importable_count: number
  bank_transaction_ids: string[]
  note: string
}

export interface DocumentReceiptPackageRequest {
  booking_ids: string[]
  year: number
  scope: 'selected' | 'filtered' | 'year'
  scope_context?: 'default' | 'import_focus'
}

export interface DocumentReceiptInboxUploadFile {
  file: File
  relative_path: string
}

export interface DocumentReceiptInboxUploadedItem {
  receipt_id: string
  document_type: ReceiptDocumentType | null
  original_filename: string
  original_path: string
  stored_filename: string
  file_path: string
  file_sha256: string
  content_type: 'application/pdf' | 'image/png' | 'image/jpeg' | 'image/webp'
  size_bytes: number
}

export interface DocumentReceiptInboxRejectedItem {
  original_filename: string
  original_path: string
  reason: string
}

export interface DocumentReceiptInboxUploadResponse {
  created: DocumentReceiptInboxUploadedItem[]
  rejected: DocumentReceiptInboxRejectedItem[]
  created_count: number
  rejected_count: number
  duplicate_count: number
  total_count: number
  note: string
}

export interface DocumentUploadStatusItem {
  source: 'fyrst_csv' | 'receipt_inbox' | 'google_drive_import'
  kind: 'fyrst_csv_upload' | 'receipt_inbox_upload' | null
  last_upload_at: string | null
  last_filename: string | null
  file_sha256: string | null
  document_type: ReceiptDocumentType | null
  period_start: string | null
  period_end: string | null
  scan_path: string | null
  item_count: number
  created_count: number
  duplicate_count: number
  rejected_count: number
}

export interface DocumentUploadStatusResponse {
  sources: DocumentUploadStatusItem[]
}

export interface DocumentSourceSyncStatusItem {
  source: 'fyrst_csv' | 'receipt_inbox' | 'google_drive' | 'paypal' | 'stripe' | 'woocommerce' | 'gmail' | 'hubspot'
  action: string | null
  status: 'success' | 'partial' | 'error' | 'noop' | null
  last_synced_at: string | null
  period_start: string | null
  period_end: string | null
  item_count: number
  imported_count: number
  updated_count: number
  duplicate_count: number
  fee_count: number
  error_count: number
  message: string | null
}

export interface DocumentSourceSyncStatusResponse {
  sources: DocumentSourceSyncStatusItem[]
}

export interface DocumentSourceSyncResponse {
  source: 'paypal' | 'stripe' | 'woocommerce'
  status: 'success' | 'partial' | 'error' | 'noop'
  period_start: string | null
  period_end: string | null
  item_count: number
  imported_count: number
  updated_count: number
  duplicate_count: number
  fee_count: number
  error_count: number
  message: string
  /** Nur WooCommerce: Aufteilungen und Prüffälle der Versandherkunft; der Text steht auch in `message`. */
  herkunft_prueffaelle?: HerkunftPrüffall[]
}

export interface DocumentReceiptPackageDownload {
  blob: Blob
  filename: string
  exportedCount: number
  missingCount: number
  unresolvedCount: number
  bookingCount: number
}

export type DocumentDatevAssignmentWorkStatus =
  | 'zuordnen'
  | 'beleg_da'
  | 'pruefen'
  | 'fehlt'
  | 'erledigt'
  | 'gebucht'
  | 'privat'
  | 'einnahme'
  | 'intern'

export interface DocumentDatevAssignmentMatchCandidate {
  receipt_row_key: string
  receipt_row_no: number
  vendor_name: string
  invoice_number: string
  datev_document_id: string
  document_date: string | null
  gross_amount: number | null
  amount_delta: number | null
  score: number
  reasons: string[]
  direction_mismatch: boolean
}

export interface DocumentDatevAssignmentWorkItemPreviewRow {
  bank_row_key: string
  bank_row_no: number
  booking_date: string | null
  bank_amount: number | null
  counterparty: string
  purpose: string
  status: DocumentDatevAssignmentWorkStatus
  confidence: number
  provider_name: string
  datev_search_term: string
  receipt_row_key: string | null
  receipt_row_no: number | null
  receipt_amount: number | null
  amount_delta: number | null
  reasons: string[]
  note: string
  candidates: DocumentDatevAssignmentMatchCandidate[]
}

export interface DocumentDatevAssignmentMatchSummary {
  total_bank_rows: number
  work_item_count: number
  matched_count: number
  review_count: number
  missing_count: number
  no_receipt_needed_count: number
  invalid_bank_row_count: number
  invalid_receipt_row_count: number
}

export interface DocumentDatevAssignmentMatchPreviewResponse {
  summary: DocumentDatevAssignmentMatchSummary
  items: DocumentDatevAssignmentWorkItemPreviewRow[]
  note: string
}

export interface DocumentDatevAssignmentRunSummary {
  id: string
  title: string | null
  status: 'draft' | 'ready' | 'error' | 'archived'
  period_start: string | null
  period_end: string | null
  note: string | null
  source_file_count: number
  bank_row_count: number
  receipt_row_count: number
  work_item_count: number
  feedback_count: number
  created_at: string
  updated_at: string
}

export interface DocumentDatevAssignmentSourceFile {
  id: string
  run_id: string
  role: 'bank' | 'receipts'
  filename: string
  file_sha256: string | null
  size_bytes: number | null
  row_count: number
  status: 'registered' | 'parsed' | 'invalid'
  error_message: string | null
  created_at: string
}

export type DocumentDatevAssignmentFeedbackStatus =
  | 'offen'
  | 'erledigt'
  | 'belegnummer_stimmt'
  | 'belegnummer_falsch'
  | 'beleg_vorhanden'
  | 'beleg_fehlt'

export interface DocumentDatevAssignmentPersistedWorkItem extends DocumentDatevAssignmentWorkItemPreviewRow {
  id: string
  run_id: string
  stored_status: Exclude<DocumentDatevAssignmentWorkStatus, 'beleg_da' | 'gebucht'>
  feedback_status: DocumentDatevAssignmentFeedbackStatus | null
  corrected_invoice_number: string | null
  feedback_note: string | null
  feedback_updated_at: string | null
}

export interface DocumentDatevAssignmentWorklistRunResponse {
  run: DocumentDatevAssignmentRunSummary
  source_files: DocumentDatevAssignmentSourceFile[]
  summary: DocumentDatevAssignmentMatchSummary
  items: DocumentDatevAssignmentPersistedWorkItem[]
  note: string
}

export interface DocumentDatevAssignmentRunListResponse {
  runs: DocumentDatevAssignmentRunSummary[]
}

export interface DocumentDatevAssignmentFeedbackUpdateRequest {
  feedback_status: DocumentDatevAssignmentFeedbackStatus
  corrected_invoice_number?: string | null
  note?: string | null
}

async function fetchDocumentUploadStatus(): Promise<DocumentUploadStatusResponse> {
  const res = await apiClient.response('/documents/upload-status')
  if (!res.ok) {
    throw new Error(await parseError(res, 'Upload-Status konnte nicht geladen werden.'))
  }
  return res.json()
}

async function fetchDocumentSourceSyncStatus(year?: number): Promise<DocumentSourceSyncStatusResponse> {
  const query = typeof year === 'number' ? `?year=${encodeURIComponent(year)}` : ''
  const res = await apiClient.response(`/documents/source-sync-status${query}`)
  if (!res.ok) {
    throw new Error(await parseError(res, 'Quellen-Sync-Status konnte nicht geladen werden.'))
  }
  return res.json()
}

async function parseError(res: Response, fallback: string): Promise<string> {
  const text = await res.text().catch(() => '')
  if (!text) return fallback
  try {
    const parsed = JSON.parse(text)
    if (typeof parsed?.detail === 'string') return parsed.detail
  } catch { /* plain text */ }
  return text
}

async function createDocumentFyrstCsvDraft(file: File, year?: number): Promise<DocumentFyrstImportDraftResponse> {
  const body = new FormData()
  body.append('file', file)
  // Ohne Jahr wird nichts als "außerhalb des Jahres" markiert (Import über mehrere Jahre).
  const query = year === undefined ? '' : `?year=${encodeURIComponent(year)}`
  const res = await apiClient.response(`/documents/fyrst-csv/drafts${query}`, {
    method: 'POST',
    body,
  })

  if (!res.ok) {
    throw new Error(await parseError(res, 'Kontoauszug-CSV konnte nicht geprüft werden.'))
  }

  return res.json()
}

async function commitDocumentFyrstCsvDraft(draftId: string): Promise<DocumentFyrstImportDraftCommitResponse> {
  const res = await apiClient.response(`/documents/fyrst-csv/drafts/${encodeURIComponent(draftId)}/commit`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ confirmed: true }),
  })

  if (!res.ok) {
    throw new Error(await parseError(res, 'Kontoauszug-Entwurf konnte nicht übernommen werden.'))
  }

  return res.json()
}

async function listDocumentFyrstSource(): Promise<DocumentFyrstSourceResponse> {
  const res = await apiClient.response('/documents/fyrst-csv/source')
  if (!res.ok) {
    throw new Error(await parseError(res, 'Quelle konnte nicht gelesen werden.'))
  }
  return res.json()
}

async function importDocumentFyrstSource(ref: string, year: number): Promise<DocumentFyrstImportDraftResponse> {
  const res = await apiClient.response(`/documents/fyrst-csv/source/draft?year=${encodeURIComponent(year)}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ ref, year }),
  })
  if (!res.ok) {
    throw new Error(await parseError(res, 'Kontoauszug aus der Quelle konnte nicht gelesen werden.'))
  }
  return res.json()
}

async function uploadDocumentReceiptInbox(
  files: DocumentReceiptInboxUploadFile[],
  documentType?: ReceiptDocumentType | null,
): Promise<DocumentReceiptInboxUploadResponse> {
  const body = new FormData()
  for (const item of files) {
    body.append('files', item.file, item.file.name)
  }
  body.append('relative_paths_json', JSON.stringify(files.map((item) => item.relative_path)))
  if (documentType) body.append('document_type', documentType)

  const res = await apiClient.response('/documents/receipt-inbox', {
    method: 'POST',
    body,
  })

  if (!res.ok) {
    throw new Error(await parseError(res, 'Beleg-Inbox konnte nicht importiert werden.'))
  }

  return res.json()
}

async function scanDocumentGoogleDriveInbox(
  documentType?: ReceiptDocumentType | null,
): Promise<DocumentReceiptInboxUploadResponse> {
  const params = new URLSearchParams()
  if (documentType) params.set('document_type', documentType)
  const queryString = params.toString()
  const res = await apiClient.response(`/documents/google-drive-inbox/scan${queryString ? `?${queryString}` : ''}`, {
    method: 'POST',
  })

  if (!res.ok) {
    throw new Error(await parseError(res, 'Drive-Inbox konnte nicht gescannt werden.'))
  }

  return res.json()
}

async function syncDocumentSource(
  source: 'paypal' | 'stripe' | 'woocommerce',
  year: number,
): Promise<DocumentSourceSyncResponse> {
  const res = await apiClient.response(`/documents/sources/${encodeURIComponent(source)}/sync?year=${encodeURIComponent(year)}`, {
    method: 'POST',
  })

  if (!res.ok) {
    throw new Error(await parseError(res, `${source}-Sync konnte nicht ausgeführt werden.`))
  }

  return res.json()
}

async function previewDocumentDatevAssignmentMatches(
  bankFile: File,
  receiptsFile: File,
): Promise<DocumentDatevAssignmentMatchPreviewResponse> {
  const body = new FormData()
  body.append('bank_file', bankFile, bankFile.name)
  body.append('receipts_file', receiptsFile, receiptsFile.name)
  const res = await apiClient.response('/documents/datev-assignment/match-preview', {
    method: 'POST',
    body,
  })

  if (!res.ok) {
    throw new Error(await parseError(res, 'DATEV-Arbeitsliste konnte nicht geprüft werden.'))
  }

  return res.json()
}

async function createDocumentDatevAssignmentWorklistRun(
  bankFile: File,
  receiptsFile: File,
  title?: string | null,
): Promise<DocumentDatevAssignmentWorklistRunResponse> {
  const body = new FormData()
  body.append('bank_file', bankFile, bankFile.name)
  body.append('receipts_file', receiptsFile, receiptsFile.name)
  if (title) body.append('title', title)
  const res = await apiClient.response('/documents/datev-assignment/worklist-runs', {
    method: 'POST',
    body,
  })

  if (!res.ok) {
    throw new Error(await parseError(res, 'DATEV-Arbeitsliste konnte nicht gespeichert werden.'))
  }

  return res.json()
}

async function fetchDocumentDatevAssignmentRuns(limit = 10): Promise<DocumentDatevAssignmentRunListResponse> {
  const res = await apiClient.response(`/documents/datev-assignment/import-runs?limit=${encodeURIComponent(limit)}`)
  if (!res.ok) {
    throw new Error(await parseError(res, 'Gespeicherte DATEV-Arbeitslisten konnten nicht geladen werden.'))
  }

  return res.json()
}

async function fetchDocumentDatevAssignmentWorklistRun(runId: string): Promise<DocumentDatevAssignmentWorklistRunResponse> {
  const res = await apiClient.response(`/documents/datev-assignment/worklist-runs/${encodeURIComponent(runId)}`)
  if (!res.ok) {
    throw new Error(await parseError(res, 'DATEV-Arbeitsliste konnte nicht geladen werden.'))
  }

  return res.json()
}

async function fetchCurrentDocumentDatevAssignmentWorklist(): Promise<DocumentDatevAssignmentWorklistRunResponse> {
  const res = await apiClient.response('/documents/datev-assignment/current-worklist')
  if (!res.ok) {
    throw new Error(await parseError(res, 'Aktuelle DATEV-Arbeitsliste konnte nicht geladen werden.'))
  }

  return res.json()
}

async function updateDocumentDatevAssignmentFeedback(
  workItemId: string,
  request: DocumentDatevAssignmentFeedbackUpdateRequest,
): Promise<DocumentDatevAssignmentPersistedWorkItem> {
  const res = await apiClient.response(`/documents/datev-assignment/work-items/${encodeURIComponent(workItemId)}/feedback`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  })

  if (!res.ok) {
    throw new Error(await parseError(res, 'DATEV-Feedback konnte nicht gespeichert werden.'))
  }

  return res.json()
}

function parseFilename(disposition: string | null): string {
  if (!disposition) return 'FYNESTRA_Belegpaket.zip'
  const match = disposition.match(/filename="([^"]+)"/i)
  return match?.[1] || 'FYNESTRA_Belegpaket.zip'
}

export async function exportDocumentReceiptPackage(
  request: DocumentReceiptPackageRequest,
): Promise<DocumentReceiptPackageDownload> {
  const res = await apiClient.response('/documents/receipt-package', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  })

  if (!res.ok) {
    throw new Error(await parseError(res, 'Belegpaket konnte nicht exportiert werden.'))
  }

  return {
    blob: await res.blob(),
    filename: parseFilename(res.headers.get('content-disposition')),
    exportedCount: Number(res.headers.get('x-fynestra-exported-receipts') || 0),
    missingCount: Number(res.headers.get('x-fynestra-missing-receipts') || 0),
    unresolvedCount: Number(res.headers.get('x-fynestra-unresolved-receipts') || 0),
    bookingCount: Number(res.headers.get('x-fynestra-booking-count') || request.booking_ids.length),
  }
}

export function useCreateDocumentFyrstCsvDraft() {
  const qc = useQueryClient()

  return useMutation({
    mutationFn: ({ file, year }: { file: File; year?: number }) => createDocumentFyrstCsvDraft(file, year),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['document-upload-status'] })
    },
  })
}

export function useDocumentFyrstSource(enabled: boolean) {
  return useQuery({
    queryKey: ['document-fyrst-source'],
    queryFn: listDocumentFyrstSource,
    enabled,
    staleTime: 30_000,
  })
}

export function useImportDocumentFyrstSource() {
  const qc = useQueryClient()

  return useMutation({
    mutationFn: ({ ref, year }: { ref: string; year: number }) => importDocumentFyrstSource(ref, year),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['document-upload-status'] })
    },
  })
}

// Block D (Lesen): neuesten FYRST-Auszug aus der konfigurierten Drive-/lokalen Quelle uebernehmen
// (List ist serverseitig modified_time-absteigend sortiert -> files[0] = neueste). Liefert denselben
// Draft wie der Upload, sodass die Aktualisieren-Panel-Logik die Draft->Commit-Kette teilt.
async function importLatestFyrstFromDrive(year: number): Promise<DocumentFyrstImportDraftResponse> {
  const source = await listDocumentFyrstSource()
  const latest = source.files[0]
  if (!latest) {
    throw new Error(
      source.source_type === 'drive'
        ? 'Keine FYRST-CSV im Drive-Ordner gefunden.'
        : source.source_type === 'local'
          ? 'Keine FYRST-CSV im lokalen Ordner gefunden.'
          : 'Kein FYRST-Quellordner konfiguriert. Bitte in den Integrationen hinterlegen.',
    )
  }
  return importDocumentFyrstSource(latest.ref, year)
}

export function useImportLatestFyrstFromDrive() {
  const qc = useQueryClient()

  return useMutation({
    mutationFn: ({ year }: { year: number }) => importLatestFyrstFromDrive(year),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['document-upload-status'] })
    },
  })
}

export function useUploadDocumentReceiptInbox() {
  const qc = useQueryClient()

  return useMutation({
    mutationFn: ({ files, documentType }: { files: DocumentReceiptInboxUploadFile[]; documentType?: ReceiptDocumentType | null }) => (
      uploadDocumentReceiptInbox(files, documentType)
    ),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['receipts'] })
      qc.invalidateQueries({ queryKey: ['document-upload-status'] })
      qc.invalidateQueries({ queryKey: ['document-source-sync-status'] })
    },
  })
}

export function useScanDocumentGoogleDriveInbox() {
  const qc = useQueryClient()

  return useMutation({
    mutationFn: ({ documentType }: { documentType?: ReceiptDocumentType | null }) => (
      scanDocumentGoogleDriveInbox(documentType)
    ),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['receipts'] })
      qc.invalidateQueries({ queryKey: ['document-upload-status'] })
      qc.invalidateQueries({ queryKey: ['document-source-sync-status'] })
    },
  })
}

async function scanDriveInboxApi(documentType?: ReceiptDocumentType | null): Promise<DocumentReceiptInboxUploadResponse> {
  const params = new URLSearchParams()
  if (documentType) params.set('document_type', documentType)
  const qs = params.toString()
  const res = await apiClient.response(`/documents/google-drive-inbox/scan-api${qs ? `?${qs}` : ''}`, { method: 'POST' })
  if (!res.ok) {
    throw new Error(await parseError(res, 'Belege-Inbox konnte nicht gescannt werden.'))
  }
  return res.json()
}

export function useScanDriveInboxApi() {
  const qc = useQueryClient()

  return useMutation({
    mutationFn: ({ documentType }: { documentType?: ReceiptDocumentType | null } = {}) => scanDriveInboxApi(documentType),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['receipts'] })
      qc.invalidateQueries({ queryKey: ['document-upload-status'] })
      qc.invalidateQueries({ queryKey: ['document-source-sync-status'] })
      qc.invalidateQueries({ queryKey: ['tax-package-source-readiness'] })
    },
  })
}

export function useCommitDocumentFyrstCsvDraft() {
  const qc = useQueryClient()

  return useMutation({
    mutationFn: ({ draftId }: { draftId: string }) => commitDocumentFyrstCsvDraft(draftId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['bookings'] })
      qc.invalidateQueries({ queryKey: ['bookings-years'] })
      qc.invalidateQueries({ queryKey: ['finance-cockpit'] })
      qc.invalidateQueries({ queryKey: ['overview'] })
      qc.invalidateQueries({ queryKey: ['document-upload-status'] })
      qc.invalidateQueries({ queryKey: ['tax-package-source-readiness'] })
      qc.invalidateQueries({ queryKey: ['steuerpaket-preview'] })
    },
  })
}

export function useSyncDocumentSource() {
  const qc = useQueryClient()

  return useMutation({
    mutationFn: ({ source, year }: { source: 'paypal' | 'stripe' | 'woocommerce'; year: number }) => (
      syncDocumentSource(source, year)
    ),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['document-source-sync-status'] })
      qc.invalidateQueries({ queryKey: ['bookings'] })
      qc.invalidateQueries({ queryKey: ['overview'] })
      qc.invalidateQueries({ queryKey: ['woocommerce-revenue-summary'] })
      qc.invalidateQueries({ queryKey: ['tax-classification'] })
      qc.invalidateQueries({ queryKey: ['tax-package-source-readiness'] })
      qc.invalidateQueries({ queryKey: ['steuerpaket-preview'] })
    },
  })
}

export function usePreviewDocumentDatevAssignmentMatches() {
  return useMutation({
    mutationFn: ({ bankFile, receiptsFile }: { bankFile: File; receiptsFile: File }) => (
      previewDocumentDatevAssignmentMatches(bankFile, receiptsFile)
    ),
  })
}

export function useCreateDocumentDatevAssignmentWorklistRun() {
  const qc = useQueryClient()

  return useMutation({
    mutationFn: ({ bankFile, receiptsFile, title }: { bankFile: File; receiptsFile: File; title?: string | null }) => (
      createDocumentDatevAssignmentWorklistRun(bankFile, receiptsFile, title)
    ),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['document-datev-assignment-worklists'] })
    },
  })
}

export function useDocumentDatevAssignmentRunsQuery(limit = 10) {
  return useQuery({
    queryKey: ['document-datev-assignment-worklists', limit],
    queryFn: () => fetchDocumentDatevAssignmentRuns(limit),
  })
}

export function useLoadDocumentDatevAssignmentWorklistRun() {
  const qc = useQueryClient()

  return useMutation({
    mutationFn: ({ runId }: { runId: string }) => fetchDocumentDatevAssignmentWorklistRun(runId),
    onSuccess: (worklist) => {
      qc.setQueryData(['document-datev-assignment-worklist', worklist.run.id], worklist)
      qc.invalidateQueries({ queryKey: ['document-datev-assignment-worklists'] })
    },
  })
}

export function useCurrentDocumentDatevAssignmentWorklistQuery() {
  return useQuery({
    queryKey: ['document-datev-assignment-current-worklist'],
    queryFn: fetchCurrentDocumentDatevAssignmentWorklist,
    retry: false,
  })
}

export function useUpdateDocumentDatevAssignmentFeedback() {
  const qc = useQueryClient()

  return useMutation({
    mutationFn: ({ workItemId, request }: { workItemId: string; request: DocumentDatevAssignmentFeedbackUpdateRequest }) => (
      updateDocumentDatevAssignmentFeedback(workItemId, request)
    ),
    onSuccess: (item) => {
      qc.invalidateQueries({ queryKey: ['document-datev-assignment-worklists'] })
      qc.invalidateQueries({ queryKey: ['document-datev-assignment-worklist', item.run_id] })
    },
  })
}

// --- Gmail-Beleg-Scan (Option C) ---
export interface GmailScanRequest {
  mode: 'monat' | 'quartal' | 'jahr' | 'zeitraum' | 'retrospektiv'
  year?: number
  quarter?: number
  month?: number
  von?: string
  bis?: string
}

export interface GmailScanHit {
  gmail_message_id: string
  attachment_idx: number
  attachment_name: string
  betreff: string
  absender: string
  mail_datum: string | null
  rechnungsdatum: string | null
  betrag: number | null
  beleg_typ: string | null
  vorschlag_dateiname: string | null
  status: 'neu' | 'dublette' | 'manuell'
}

export interface GmailScanResponse {
  hits: GmailScanHit[]
  truncated: boolean
  pdf_text_verfuegbar: boolean
  counts: { gesamt: number; neu: number; dublette: number; manuell: number }
}

async function postGmailScan(req: GmailScanRequest): Promise<GmailScanResponse> {
  const res = await apiClient.response('/documents/gmail-scan', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(req),
  })
  if (!res.ok) {
    throw new Error(await parseError(res, 'Gmail-Scan konnte nicht ausgeführt werden.'))
  }
  return res.json()
}

export function useGmailScan() {
  return useMutation({
    mutationFn: (req: GmailScanRequest) => postGmailScan(req),
  })
}

// --- Gmail-Beleg-Uebernahme (Import in die Belege-Inbox) ---
export interface GmailImportItem {
  gmail_message_id: string
  attachment_idx: number
  ziel_dateiname: string
  beleg_typ?: string | null
  rechnungsdatum?: string | null
}

export interface GmailImportResultItem {
  gmail_message_id: string
  attachment_idx: number
  status: 'importiert' | 'dublette' | 'duplicate_candidate' | 'nicht_referenzierbar' | 'fehler'
  ziel_dateiname: string | null
  file_url: string | null
  detail: string | null
}

export interface GmailImportResponse {
  results: GmailImportResultItem[]
  counts: {
    gesamt: number
    importiert: number
    dublette: number
    duplicate_candidate: number
    nicht_referenzierbar: number
    fehler: number
  }
}

async function postGmailImport(items: GmailImportItem[]): Promise<GmailImportResponse> {
  const res = await apiClient.response('/documents/gmail-import', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ items }),
  })
  if (!res.ok) {
    throw new Error(await parseError(res, 'Übernahme in die Belege-Inbox fehlgeschlagen.'))
  }
  return res.json()
}

export function useGmailImport() {
  return useMutation({
    mutationFn: (items: GmailImportItem[]) => postGmailImport(items),
  })
}

export function useDocumentUploadStatusQuery() {
  return useQuery({
    queryKey: ['document-upload-status'],
    queryFn: fetchDocumentUploadStatus,
    staleTime: 30_000,
  })
}

export function useDocumentSourceSyncStatusQuery(year?: number) {
  return useQuery({
    queryKey: ['document-source-sync-status', year ?? null],
    queryFn: () => fetchDocumentSourceSyncStatus(year),
    staleTime: 30_000,
  })
}
