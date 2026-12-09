import { appStorage } from '@/lib/storage'
import { useEffect, useMemo, useRef, useState, type ChangeEvent, type CSSProperties, type DragEvent, type ReactNode, type RefObject } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import {
  AlertCircle,
  Archive,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  ChevronUp,
  ChevronsUpDown,
  CheckCircle2,
  Clock,
  Copy,
  Database,
  Download,
  FileCheck2,
  FileSpreadsheet,
  Plus,
  RefreshCw,
  Save,
  Search,
  Settings,
  Sparkles,
  UploadCloud,
  XCircle,
} from 'lucide-react'
import { FilterBar, type FilterConfig } from '@/components/filters/FilterBar'
import { ROUTES } from '@/app/routes'
import { useAppStore } from '@/app/store/appStore'
import { useBookingYearsQuery, useBookingsQuery, useReviewBookingMatchSuggestion, useRunDocumentMatching } from '@/lib/api/bookings'
import { useCompanyProfileQuery } from '@/lib/api/companyProfile'
import {
  exportDocumentReceiptPackage,
  useCommitDocumentFyrstCsvDraft,
  useCreateDocumentDatevAssignmentWorklistRun,
  useCreateDocumentFyrstCsvDraft,
  useCurrentDocumentDatevAssignmentWorklistQuery,
  useDocumentSourceSyncStatusQuery,
  useDocumentDatevAssignmentRunsQuery,
  useDocumentUploadStatusQuery,
  useLoadDocumentDatevAssignmentWorklistRun,
  usePreviewDocumentDatevAssignmentMatches,
  useScanDocumentGoogleDriveInbox,
  useSyncDocumentSource,
  useUpdateDocumentDatevAssignmentFeedback,
  useUploadDocumentReceiptInbox,
  type DocumentDatevAssignmentFeedbackStatus,
  type DocumentDatevAssignmentMatchPreviewResponse,
  type DocumentDatevAssignmentPersistedWorkItem,
  type DocumentDatevAssignmentWorklistRunResponse,
  type DocumentFyrstImportDraftResponse,
  type DocumentFyrstImportDraftRow,
  type DocumentReceiptInboxRejectedItem,
  type DocumentReceiptInboxUploadResponse,
  type DocumentUploadStatusItem,
} from '@/lib/api/documents'
import { startGoogleDriveOAuth, useIntegrationsQuery, useTestIntegration, type IntegrationStatus } from '@/lib/api/integrations'
import { useCreateReceipt, useLinkReceiptToBooking } from '@/lib/api/receipts'
import { ApiError } from '@/lib/api/client'
import { downloadCsv } from '@/lib/csv'
import type { BookingItem, BookingMatchSuggestion, ReceiptDocumentType } from '@/lib/api/types'
import { ClassificationWorkspace } from '@/pages/classification'
import { ModulFehlerGrenze } from '@/app/modules/ModulFehlerGrenze'
import { useModulAktiv } from '@/app/modules/useModulZustand'
import {
  advisorEvidenceFilename,
  buildAdvisorEvidenceCsv,
  buildAdvisorEvidenceXlsx,
  type AdvisorEvidenceScope,
} from './advisorEvidenceExport'
import { buildAdvisorHandoffClipboardText } from './advisorHandoff'
import {
  DATEV_ASSIGNMENT_EXPORT_COLUMNS,
  DATEV_ASSIGNMENT_VIEWS,
  DATEV_ASSIGNMENT_WORKLIST_FOCUS_LABELS,
  DATEV_ASSIGNMENT_PAYMENT_SOURCE_LABELS,
  buildDatevAssignmentExportCsv,
  buildDatevAssignmentExportXlsx,
  buildDatevAssignmentItemClipboardText,
  buildDatevAssignmentWorklistClipboardText,
  classifyDatevAssignmentFile,
  clusterByVendor,
  datevPaymentTag,
  isDatevAssignmentStatusDone,
  countStatuses,
  datevAssignmentWorklistItems,
  datevAssignmentExportPurpose,
  datevAssignmentExportFilename,
  statusDefinitionsForView,
  type DatevAssignmentSortDirection,
  type DatevAssignmentExportScope,
  type DatevAssignmentStatus,
  type DatevAssignmentFileRole,
  type DatevAssignmentPaymentSource,
  type DatevAssignmentVendorCluster,
  type DatevAssignmentView,
  type DatevAssignmentWorklistItem,
  type DatevAssignmentWorklistFocus,
  type DatevAssignmentWorklistSortKey,
} from './datevAssignment'
import { formatReceiptPackageError, selectionScopeHint } from './exportUx'
import {
  bookingAmountReconciliation,
  bookingActionHint,
  bookingDocumentTypeLabel,
  bookingHasExpense,
  bookingMatchingReview,
  bookingMatchStatusLabel,
  bookingReceiptStatusLabel,
  bookingUsageCategoryLabel,
  bookingInDocumentPeriod,
  defaultDocumentPeriodFilter,
  documentPeriodRange,
  focusedBookingForDetail,
  matchingBulkScopeBookings,
  matchingReviewBulkPlan,
  rowDetailsVisible,
  matchSuggestionFlow,
  DOCUMENT_MONTH_OPTIONS,
  DOCUMENT_MATCHING_REVIEW_OPTIONS,
  DOCUMENT_RECEIPT_TYPE_OPTIONS,
  DOCUMENT_USAGE_CATEGORY_OPTIONS,
  filterBookingsByIds,
  filterBookings,
  paginateBookings,
  sortBookings,
  sourceLabel,
  summarizeBookings,
  summarizeSources,
  type DocumentAmountReconciliation,
  type DocumentSourceSummary,
  type DocumentFilters,
  type DocumentMatchingReviewFilter,
  type DocumentPeriodMode,
  type DocumentReconciliationFilter,
  type DocumentReceiptTypeFilter,
  type DocumentRowDetailOverrides,
  type DocumentSort,
  type DocumentSortKey,
  type DocumentStatusFilter,
  type DocumentUsageCategoryFilter,
} from './documentWorklist'
import {
  extractReceiptInboxFilesFromDataTransfer,
  prepareReceiptInboxSelection,
} from './receiptInboxFiles'
import {
  buildDocumentSourceReadiness,
  type DocumentSourceAction,
  type DocumentSourceReadiness,
  type DocumentSourceStatus,
} from './sourceReadiness'

type DocumentsTab = 'reconcile' | 'upload' | 'datev' | 'classification' | 'export'
type SourceConnectionTestOverride = {
  ok: boolean
  message: string
  testedAt: string
}

const PAGE_SIZE_OPTIONS = [10, 25, 50, 100]

function defaultDocumentFilters(year: number): DocumentFilters {
  return {
    search: '',
    status: '',
    source: '',
    reconciliation: '',
    matchingReview: '',
    documentType: '',
    usageCategory: '',
    period: defaultDocumentPeriodFilter(year),
  }
}

type ReceiptInboxUploadType = ReceiptDocumentType | ''

const RECEIPT_INBOX_UPLOAD_OPTIONS: Array<{
  value: ReceiptInboxUploadType
  label: string
  helper: string
}> = [
  {
    value: '',
    label: 'Alle / automatisch',
    helper: 'Ohne feste Belegart importieren; Matching und Review ordnen später zu.',
  },
  {
    value: 'rechnungseingang',
    label: 'Rechnungseingang',
    helper: 'Lieferantenrechnungen und Kostenbelege vorsortieren.',
  },
  {
    value: 'rechnungsausgang',
    label: 'Rechnungsausgang',
    helper: 'Ausgangsrechnungen, WooCommerce- oder Verkaufsbelege vorsortieren.',
  },
  {
    value: 'sonstige',
    label: 'Sonstige',
    helper: 'Nachweise, Kontoauszüge, Payouts und Sonderbelege vorsortieren.',
  },
  {
    value: 'kasse',
    label: 'Kasse',
    helper: 'Barbelege und Kassenquittungen vorsortieren.',
  },
]

const receiptInboxUploadLabel = (documentType: ReceiptInboxUploadType | null | undefined) => (
  RECEIPT_INBOX_UPLOAD_OPTIONS.find((option) => option.value === (documentType ?? ''))?.label ?? 'Alle / automatisch'
)

function isReceiptInboxUploadType(value: string | null | undefined): value is ReceiptInboxUploadType {
  return RECEIPT_INBOX_UPLOAD_OPTIONS.some((option) => option.value === (value ?? ''))
}

function integrationFieldValue(integrations: IntegrationStatus[], service: string, key: string): string | null {
  return integrations.find((item) => item.service === service)
    ?.fields.find((field) => field.key === key)
    ?.value ?? null
}

const controlStyle: CSSProperties = {
  border: '1px solid var(--color-border)',
  borderRadius: 'var(--radius-md)',
  background: 'var(--color-surface)',
  color: 'var(--color-text-secondary)',
  minHeight: 34,
}

const iconButtonStyle: CSSProperties = {
  ...controlStyle,
  display: 'inline-flex',
  alignItems: 'center',
  justifyContent: 'center',
  gap: 6,
  padding: '0 10px',
  fontSize: 12,
  fontWeight: 600,
  cursor: 'pointer',
  textDecoration: 'none',
}

function dateInputStyle(width: number): CSSProperties {
  return {
    ...controlStyle,
    height: 34,
    padding: '0 8px',
    width,
    color: 'var(--color-text-primary)',
  }
}

function fmtCurrency(value: number): string {
  return value.toLocaleString('de-DE', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + ' €'
}

function fmtOptionalCurrency(value: number | null | undefined): string {
  return typeof value === 'number' ? fmtCurrency(value) : '-'
}

function fmtDate(value: string): string {
  const date = new Date(`${value}T00:00:00`)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleDateString('de-DE', { day: '2-digit', month: '2-digit', year: '2-digit' })
}

function suggestionSourceLabel(suggestion: BookingMatchSuggestion): string {
  if (suggestion.source === 'paypal') return 'PayPal'
  if (suggestion.source === 'stripe') return 'Stripe'
  if (suggestion.source === 'woocommerce') return 'WooCommerce'
  return 'Belegdatenbank'
}

function suggestionOrderLabel(suggestion: BookingMatchSuggestion): string {
  if (!suggestion.order_number && !suggestion.order_external_id && !suggestion.order_id) return '-'
  const order = suggestion.order_number || suggestion.order_external_id || suggestion.order_id
  const amount = suggestion.order_total_brutto != null ? ` · ${fmtCurrency(suggestion.order_total_brutto)}` : ''
  return `#${order}${amount}`
}

function fmtDateTime(value: string): string {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleString('de-DE', {
    day: '2-digit',
    month: '2-digit',
    year: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  })
}

function fmtUploadPeriod(status: DocumentUploadStatusItem | null | undefined): string | null {
  if (!status?.period_start || !status.period_end) return null
  if (status.period_start === status.period_end) return fmtDate(status.period_start)
  return `${fmtDate(status.period_start)}-${fmtDate(status.period_end)}`
}

function uploadStatusCountLabel(status: DocumentUploadStatusItem | null | undefined): string | null {
  if (!status?.last_upload_at) return null
  const parts = [
    status.item_count ? `${status.item_count} geprüft` : null,
    status.created_count ? `${status.created_count} neu` : null,
    status.duplicate_count ? `${status.duplicate_count} Dubletten` : null,
    status.rejected_count ? `${status.rejected_count} verworfen` : null,
  ].filter(Boolean)
  return parts.length > 0 ? parts.join(' · ') : null
}

const MONTH_LABELS_SHORT = ['Jan', 'Feb', 'Mär', 'Apr', 'Mai', 'Jun', 'Jul', 'Aug', 'Sep', 'Okt', 'Nov', 'Dez']

function formatSourcePeriod(source: DocumentSourceSummary): string {
  if (source.months.length === 0) return 'Zeitraum offen'
  const year = source.latestDate.slice(0, 4)
  const months = source.months.slice().sort((a, b) => a - b)
  const consecutive = months.every((month, index) => index === 0 || month === months[index - 1] + 1)
  if (months.length === 1) return `${MONTH_LABELS_SHORT[months[0] - 1] ?? months[0]} ${year}`
  if (consecutive) {
    const first = MONTH_LABELS_SHORT[months[0] - 1] ?? months[0]
    const last = MONTH_LABELS_SHORT[months[months.length - 1] - 1] ?? months[months.length - 1]
    return `${first}-${last} ${year}`
  }
  return `${months.map((month) => MONTH_LABELS_SHORT[month - 1] ?? String(month)).join(', ')} ${year}`
}

function downloadXlsx(filename: string, bytes: Uint8Array): void {
  const buffer = new ArrayBuffer(bytes.byteLength)
  new Uint8Array(buffer).set(bytes)
  const blob = new Blob([buffer], {
    type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
  })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  document.body.appendChild(a)
  a.click()
  document.body.removeChild(a)
  URL.revokeObjectURL(url)
}

function downloadBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  document.body.appendChild(a)
  a.click()
  document.body.removeChild(a)
  URL.revokeObjectURL(url)
}

function bookingTone(booking: BookingItem): { bg: string; color: string } {
  if (booking.status === 'matched') return { bg: 'var(--status-active-bg)', color: 'var(--status-active-fg)' }
  if (booking.status === 'ignored') return { bg: 'var(--color-surface-raised)', color: 'var(--color-text-muted)' }
  return { bg: 'var(--status-paused-bg)', color: 'var(--status-paused-fg)' }
}

function receiptTone(booking: BookingItem): { bg: string; color: string } {
  if (booking.receipt_id) return { bg: 'var(--status-active-bg)', color: 'var(--status-active-fg)' }
  if (bookingHasExpense(booking)) return { bg: 'var(--status-paused-bg)', color: 'var(--status-paused-fg)' }
  return { bg: 'var(--color-surface-raised)', color: 'var(--color-text-muted)' }
}

function reconciliationTone(reconciliation: DocumentAmountReconciliation): { bg: string; color: string } {
  if (reconciliation.status === 'exact') return { bg: 'var(--status-active-bg)', color: 'var(--status-active-fg)' }
  if (reconciliation.status === 'fee_gap') return { bg: 'var(--status-paused-bg)', color: 'var(--status-paused-fg)' }
  if (reconciliation.status === 'mismatch') return { bg: 'var(--color-surface-raised)', color: 'var(--color-text-secondary)' }
  return { bg: 'var(--color-surface-raised)', color: 'var(--color-text-muted)' }
}

function matchingReviewTone(review: ReturnType<typeof bookingMatchingReview>): { bg: string; color: string } {
  if (review.status === 'reviewed') return { bg: 'var(--status-active-bg)', color: 'var(--status-active-fg)' }
  if (review.status === 'safe_suggestion') return { bg: 'var(--status-active-bg)', color: 'var(--status-active-fg)' }
  if (review.status === 'uncertain_suggestion') return { bg: 'var(--status-paused-bg)', color: 'var(--status-paused-fg)' }
  return { bg: 'var(--color-surface-raised)', color: 'var(--color-text-muted)' }
}

function Pill({ children, tone }: { children: ReactNode; tone: { bg: string; color: string } }) {
  return (
    <span
      style={{
        display: 'inline-flex',
        alignItems: 'center',
        minHeight: 22,
        borderRadius: 5,
        padding: '2px 7px',
        background: tone.bg,
        color: tone.color,
        fontSize: 11,
        fontWeight: 600,
        whiteSpace: 'nowrap',
      }}
    >
      {children}
    </span>
  )
}

function PeriodFilterControls({
  period,
  selectedYear,
  yearOptions,
  onYearChange,
  onPeriodChange,
  compact = false,
}: {
  period: DocumentFilters['period']
  selectedYear: number
  yearOptions: number[]
  onYearChange: (year: number) => void
  onPeriodChange: (patch: Partial<DocumentFilters['period']>) => void
  compact?: boolean
}) {
  const controlHeight = compact ? 30 : 34
  const label = compact ? 'Zeit' : 'Zeitraum'
  const yearWidth = compact ? 72 : 82
  const modeWidth = compact ? 104 : 116
  const quarterWidth = compact ? 62 : 78
  const monthWidth = compact ? 96 : 108
  const dateWidth = compact ? 122 : 136
  const compactInputStyle = (width: number): CSSProperties => ({
    ...dateInputStyle(width),
    height: controlHeight,
    minHeight: controlHeight,
    fontSize: compact ? 12 : 13,
  })

  return (
    <div
      className={`flex items-center ${compact ? 'gap-1 flex-nowrap shrink-0' : 'gap-2 flex-wrap'}`}
      aria-label="Zeitraum der Kontobewegungen"
    >
      <span className="text-xs font-semibold" style={{ color: 'var(--color-text-muted)' }}>{label}</span>
      <select
        value={selectedYear}
        onChange={(event) => onYearChange(Number(event.target.value))}
        aria-label="Jahr auswählen"
        style={{ ...compactInputStyle(yearWidth), paddingRight: 22, cursor: 'pointer' }}
      >
        {yearOptions.map((year) => (
          <option key={year} value={year}>{year}</option>
        ))}
      </select>
      <select
        value={period.mode}
        onChange={(event) => onPeriodChange({ mode: event.target.value as DocumentPeriodMode })}
        aria-label="Zeitraumart auswählen"
        style={{ ...compactInputStyle(modeWidth), paddingRight: 22, cursor: 'pointer' }}
      >
        <option value="year">Ganzes Jahr</option>
        <option value="quarter">Quartal</option>
        <option value="month">Monat</option>
        <option value="custom">Eigener Zeitraum</option>
      </select>

      {period.mode === 'quarter' && (
        <select
          value={period.quarter}
          onChange={(event) => onPeriodChange({ quarter: Number(event.target.value) })}
          aria-label="Quartal auswählen"
          style={{ ...compactInputStyle(quarterWidth), paddingRight: 22, cursor: 'pointer' }}
        >
          {[1, 2, 3, 4].map((quarter) => (
            <option key={quarter} value={quarter}>Q{quarter}</option>
          ))}
        </select>
      )}

      {period.mode === 'month' && (
        <select
          value={period.month}
          onChange={(event) => onPeriodChange({ month: Number(event.target.value) })}
          aria-label="Monat auswählen"
          style={{ ...compactInputStyle(monthWidth), paddingRight: 22, cursor: 'pointer' }}
        >
          {DOCUMENT_MONTH_OPTIONS.map((month) => (
            <option key={month.value} value={month.value}>{month.label}</option>
          ))}
        </select>
      )}

      {period.mode === 'custom' && (
        <>
          <input
            type="date"
            value={period.from}
            min={`${period.year}-01-01`}
            max={`${period.year}-12-31`}
            onChange={(event) => onPeriodChange({ from: event.target.value })}
            aria-label="Zeitraum von"
            style={compactInputStyle(dateWidth)}
          />
          <input
            type="date"
            value={period.to}
            min={`${period.year}-01-01`}
            max={`${period.year}-12-31`}
            onChange={(event) => onPeriodChange({ to: event.target.value })}
            aria-label="Zeitraum bis"
            style={compactInputStyle(dateWidth)}
          />
        </>
      )}
    </div>
  )
}

function SortIcon({ active, direction }: { active: boolean; direction: 'asc' | 'desc' }) {
  if (!active) return <ChevronsUpDown size={12} style={{ opacity: 0.35 }} />
  return direction === 'asc' ? <ChevronUp size={12} /> : <ChevronDown size={12} />
}

function SortHeader({
  label,
  sortKey,
  sort,
  onSort,
  align = 'left',
}: {
  label: string
  sortKey: DocumentSortKey
  sort: DocumentSort
  onSort: (key: DocumentSortKey) => void
  align?: 'left' | 'right'
}) {
  const active = sort.key === sortKey

  return (
    <button
      type="button"
      onClick={() => onSort(sortKey)}
      className={`flex items-center gap-1 ${align === 'right' ? 'justify-end' : 'justify-start'}`}
      style={{
        width: '100%',
        border: 'none',
        background: 'transparent',
        color: active ? 'var(--color-text-secondary)' : 'var(--color-text-muted)',
        cursor: 'pointer',
        fontSize: 12,
        fontWeight: 600,
        padding: 0,
        textAlign: align,
      }}
      aria-label={`${label} sortieren, aktuell ${active ? (sort.direction === 'asc' ? 'aufsteigend' : 'absteigend') : 'nicht sortiert'}`}
      aria-pressed={active}
    >
      <span>{label}</span>
      <SortIcon active={active} direction={sort.direction} />
    </button>
  )
}

const SOURCE_STATUS_LABEL: Record<DocumentSourceStatus, string> = {
  ready: 'Daten vorhanden',
  manual_ready: 'Upload bereit',
  needs_credentials: 'Zugang fehlt',
  configured_no_import: 'Konfiguriert',
  connection_error: 'Fehler',
}

function sourceStatusTone(status: DocumentSourceStatus): { bg: string; color: string } {
  if (status === 'ready') return { bg: 'var(--status-active-bg)', color: 'var(--status-active-fg)' }
  if (status === 'manual_ready' || status === 'configured_no_import') {
    return { bg: 'var(--status-paused-bg)', color: 'var(--status-paused-fg)' }
  }
  if (status === 'connection_error') return { bg: 'var(--color-danger-bg, var(--color-surface-raised))', color: 'var(--color-danger)' }
  return { bg: 'var(--color-surface-raised)', color: 'var(--color-text-muted)' }
}

function sourceUploadStatus(
  source: DocumentSourceReadiness,
  uploadStatusBySource: Map<DocumentUploadStatusItem['source'], DocumentUploadStatusItem>,
): DocumentUploadStatusItem | null {
  if (source.id === 'fyrst_csv') return uploadStatusBySource.get('fyrst_csv') ?? null
  if (source.id === 'google_drive') return uploadStatusBySource.get('google_drive_import') ?? null
  return null
}

function sourceConnectionLabel(source: DocumentSourceReadiness): string {
  if (source.id === 'fyrst_csv') return 'Manueller Upload'
  if (!source.configured) return 'Zugang fehlt'
  if (source.testedError) return 'Verbindung fehlerhaft'
  if (source.testedOk) return 'Verbindung erfolgreich'
  return 'Verbindung ungeprüft'
}

function sourceStatusLabel(source: DocumentSourceReadiness): string {
  if (source.id !== 'fyrst_csv' && source.testedOk) return 'Verbunden'
  return SOURCE_STATUS_LABEL[source.status]
}

function sourceConnectionTone(source: DocumentSourceReadiness): { bg: string; color: string } {
  if (source.id === 'fyrst_csv' || source.testedOk) return { bg: 'var(--status-active-bg)', color: 'var(--status-active-fg)' }
  if (source.testedError) return { bg: 'var(--color-danger-bg, var(--color-surface-raised))', color: 'var(--color-danger)' }
  return { bg: 'var(--color-surface-raised)', color: 'var(--color-text-muted)' }
}

function sourceSettingsPath(action: DocumentSourceAction): string {
  return action.service
    ? `/settings?tab=data&source=${encodeURIComponent(action.service)}`
    : '/settings?tab=data'
}

function sourceLastCheckedLabel(source: DocumentSourceReadiness): string {
  if (source.id === 'fyrst_csv') return 'kein Verbindungstest nötig'
  return source.lastTestedAt ? `geprüft ${fmtDateTime(source.lastTestedAt)}` : 'noch nicht geprüft'
}

function sourceLastDataLabel(status: DocumentUploadStatusItem | null): string {
  if (!status?.last_upload_at) return 'noch keine Datenaktualisierung'
  const period = fmtUploadPeriod(status)
  return period
    ? `Daten ${fmtDateTime(status.last_upload_at)} · ${period}`
    : `Daten ${fmtDateTime(status.last_upload_at)}`
}

function sourceLastSyncLabel(source: DocumentSourceReadiness, uploadStatus: DocumentUploadStatusItem | null): string {
  if (uploadStatus?.last_upload_at) return sourceLastDataLabel(uploadStatus)
  if (!source.lastSyncAt) return 'noch keine Datenaktualisierung'
  const prefix = source.lastSyncStatus === 'error'
    ? 'Sync-Fehler'
    : source.lastSyncStatus === 'noop'
      ? 'Sync ohne neue Daten'
      : 'Sync'
  const counts = source.lastSyncItemCount
    ? ` · ${source.lastSyncItemCount} gelesen`
    : ''
  const fees = source.lastSyncFeeCount
    ? ` · ${source.lastSyncFeeCount} mit Gebühren`
    : ''
  return `${prefix} ${fmtDateTime(source.lastSyncAt)}${counts}${fees}`
}

function SourceReadinessList({
  sources,
  uploadStatusBySource,
  onSourceAction,
  onRefreshAll,
  busyActionService,
  isRefreshingAll,
}: {
  sources: DocumentSourceReadiness[]
  uploadStatusBySource: Map<DocumentUploadStatusItem['source'], DocumentUploadStatusItem>
  onSourceAction: (action: DocumentSourceAction) => void
  onRefreshAll: () => void
  busyActionService?: string | null
  isRefreshingAll?: boolean
}) {
  const canRefreshAny = sources.some((source) => (
    source.primaryAction.kind === 'scan_drive_inbox'
    || source.primaryAction.kind === 'test_connection'
    || source.primaryAction.kind === 'sync_source'
  ))

  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <div className="text-sm font-semibold" style={{ color: 'var(--color-text-primary)' }}>Angebundene Quellen</div>
          <div className="text-xs mt-0.5" style={{ color: 'var(--color-text-muted)' }}>
            Verbindung prüfen, lokale Datenstände sehen und verfügbare Quellen aktualisieren.
          </div>
        </div>
        <button
          type="button"
          onClick={onRefreshAll}
          disabled={!canRefreshAny || isRefreshingAll}
          style={{
            ...iconButtonStyle,
            opacity: canRefreshAny && !isRefreshingAll ? 1 : 0.45,
            cursor: canRefreshAny && !isRefreshingAll ? 'pointer' : 'not-allowed',
          }}
          title="Alle verfügbaren Quellen prüfen: Drive-Inbox scannen und konfigurierte Verbindungen testen"
        >
          <RefreshCw size={14} />
          {isRefreshingAll ? 'Prüft...' : 'Alle prüfen'}
        </button>
        <Link
          to="/settings?tab=data"
          style={iconButtonStyle}
          title="Neue Datenanbindung in den Einstellungen einrichten"
        >
          <Plus size={14} />
          Datenanbindung einrichten
        </Link>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-2">
        {sources.map((source) => {
          const primaryBusy = busyActionService === source.primaryAction.service || (isRefreshingAll && source.primaryAction.kind !== 'open_settings')
          const uploadStatus = sourceUploadStatus(source, uploadStatusBySource)
          const tone = sourceStatusTone(source.status)
          const connectionTone = sourceConnectionTone(source)
          const PrimaryIcon = source.primaryAction.kind === 'fyrst_upload'
            ? UploadCloud
            : source.primaryAction.kind === 'open_settings'
              ? Settings
              : RefreshCw
          const ConnectionIcon = source.id === 'fyrst_csv' || source.testedOk
            ? CheckCircle2
            : source.testedError
              ? AlertCircle
              : Database

          return (
            <div
              key={source.id}
              className="rounded-[var(--radius-card)] p-3"
              style={{ background: 'var(--color-surface-raised)', border: '1px solid var(--color-border)' }}
            >
            <div className="flex items-start justify-between gap-2">
              <div className="min-w-0">
                <span className="text-sm font-semibold" style={{ color: 'var(--color-text-primary)' }}>
                  {source.label}
                </span>
                <div className="text-xs mt-1" style={{ color: 'var(--color-text-muted)', lineHeight: 1.35 }}>
                  {source.role}
                </div>
              </div>
              <Pill tone={source.id !== 'fyrst_csv' && source.testedOk ? connectionTone : tone}>
                {sourceStatusLabel(source)}
              </Pill>
            </div>

            <div className="grid gap-1.5 mt-3 text-xs" style={{ color: 'var(--color-text-muted)' }}>
              <span
                className="inline-flex items-center gap-1.5 min-w-0 rounded-full px-2 py-1"
                title={source.lastMessage ?? sourceConnectionLabel(source)}
                style={{
                  background: connectionTone.bg,
                  color: connectionTone.color,
                  width: 'fit-content',
                  maxWidth: '100%',
                }}
              >
                <ConnectionIcon size={13} style={{ color: connectionTone.color }} />
                <span className="truncate">{sourceConnectionLabel(source)}</span>
              </span>
              <span className="inline-flex items-center gap-1.5 min-w-0" title={sourceLastCheckedLabel(source)}>
                <Clock size={13} style={{ color: 'var(--color-text-muted)' }} />
                <span className="truncate">{sourceLastCheckedLabel(source)}</span>
              </span>
              <span className="inline-flex items-center gap-1.5 min-w-0" title={sourceLastSyncLabel(source, uploadStatus)}>
                <Database size={13} style={{ color: 'var(--color-text-muted)' }} />
                <span className="truncate">{sourceLastSyncLabel(source, uploadStatus)}</span>
              </span>
            </div>

            <div className="text-xs mt-2" style={{ color: 'var(--color-text-secondary)', lineHeight: 1.4 }}>
              {source.coverage}
            </div>

            <div className="flex flex-wrap gap-2 mt-3">
                {source.primaryAction.kind === 'open_settings' ? (
                  <Link
                    to={sourceSettingsPath(source.primaryAction)}
                    style={{ ...iconButtonStyle, width: 'fit-content' }}
                    title={source.primaryAction.title}
                  >
                    <PrimaryIcon size={14} />
                    {source.primaryAction.label}
                  </Link>
                ) : (
                  <button
                    type="button"
                    onClick={() => onSourceAction(source.primaryAction)}
                    disabled={!source.primaryAction.enabled || primaryBusy}
                    style={{
                      ...iconButtonStyle,
                      opacity: source.primaryAction.enabled && !primaryBusy ? 1 : 0.45,
                      cursor: source.primaryAction.enabled && !primaryBusy ? 'pointer' : 'not-allowed',
                      width: 'fit-content',
                    }}
                    title={source.primaryAction.title}
                  >
                    <PrimaryIcon size={14} />
                    {primaryBusy && source.primaryAction.kind === 'test_connection' ? 'Testet...' : source.primaryAction.label}
                  </button>
                )}
                {source.secondaryAction && (
                  source.secondaryAction.kind === 'open_settings' ? (
                    <Link
                      to={sourceSettingsPath(source.secondaryAction)}
                      style={{ ...iconButtonStyle, width: 34, padding: 0 }}
                      title={source.secondaryAction.title}
                      aria-label={`${source.label} Einstellungen öffnen`}
                    >
                      <Settings size={14} />
                    </Link>
                  ) : (
                    <button
                      type="button"
                      onClick={() => onSourceAction(source.secondaryAction!)}
                      disabled={!source.secondaryAction.enabled || busyActionService === source.secondaryAction.service || isRefreshingAll}
                      style={{
                        ...iconButtonStyle,
                        opacity: source.secondaryAction.enabled && busyActionService !== source.secondaryAction.service && !isRefreshingAll ? 1 : 0.45,
                        cursor: source.secondaryAction.enabled && busyActionService !== source.secondaryAction.service && !isRefreshingAll ? 'pointer' : 'not-allowed',
                        width: 'fit-content',
                      }}
                      title={source.secondaryAction.title}
                    >
                      <RefreshCw size={14} />
                      {source.secondaryAction.label}
                    </button>
                  )
                )}
            </div>
            <div className="text-xs mt-2" style={{ color: 'var(--color-text-muted)', lineHeight: 1.35 }}>
              {source.nextStep}
            </div>
            </div>
          )
        })}
      </div>
    </div>
  )
}

function DraftMetric({ label, value }: { label: string; value: string | number }) {
  return (
    <div>
      <div className="text-xs" style={{ color: 'var(--color-text-muted)' }}>{label}</div>
      <div className="text-sm font-semibold" style={{ color: 'var(--color-text-primary)' }}>{value}</div>
    </div>
  )
}

function draftIssueLabel(row: DocumentFyrstImportDraftRow): string {
  if (row.error_message) return row.error_message
  if (row.duplicate_scope === 'batch') return 'Doppelt in Datei'
  if (row.duplicate_scope === 'existing_booking') return 'Bereits vorhanden'
  if (row.duplicate_scope === 'out_of_year') return 'Anderes Jahr'
  if (row.duplicate_scope !== 'none') return row.duplicate_scope
  return 'Importierbar'
}

function FyrstDraftPreview({
  draft,
  isCommitting,
  onCommit,
}: {
  draft: DocumentFyrstImportDraftResponse
  isCommitting: boolean
  onCommit: () => void
}) {
  const canCommit = draft.draft.importable_count > 0 && !isCommitting
  const rows = draft.preview_rows.slice(0, 5)

  return (
    <div className="mt-3 pt-3" style={{ borderTop: '1px solid var(--color-border)' }}>
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2">
        <div>
          <div className="text-sm font-semibold" style={{ color: 'var(--color-text-primary)' }}>
            Entwurf: {draft.draft.filename}
          </div>
          <div className="text-xs mt-1" style={{ color: 'var(--color-text-muted)' }}>{draft.note}</div>
        </div>
        <button
          type="button"
          onClick={onCommit}
          disabled={!canCommit}
          style={{ ...iconButtonStyle, opacity: canCommit ? 1 : 0.45, cursor: canCommit ? 'pointer' : 'not-allowed' }}
          title="Importierbare Zeilen als offene Bankbewegungen übernehmen"
        >
          {isCommitting ? <RefreshCw size={14} /> : <FileCheck2 size={14} />}
          {isCommitting ? 'Übernimmt...' : 'Übernehmen'}
        </button>
      </div>

      <div className="grid grid-cols-2 md:grid-cols-5 gap-3 mt-3">
        <DraftMetric label="Zeilen" value={draft.draft.row_count} />
        <DraftMetric label="Importierbar" value={draft.draft.importable_count} />
        <DraftMetric label="Dubletten" value={draft.draft.duplicate_count} />
        <DraftMetric label="Fehler" value={draft.draft.error_count} />
        <DraftMetric label="Volumen" value={fmtCurrency(Math.abs(draft.draft.total_inflow) + Math.abs(draft.draft.total_outflow))} />
      </div>

      {draft.draft.out_of_year_count > 0 && (
        <div className="text-xs mt-2" style={{ color: 'var(--status-paused-fg)' }}>
          {draft.draft.out_of_year_count} Zeilen liegen außerhalb des gewählten Jahres {draft.draft.target_year}.
        </div>
      )}

      <div className="overflow-x-auto mt-3">
        <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12, minWidth: 620 }}>
          <thead>
            <tr style={{ color: 'var(--color-text-muted)', borderBottom: '1px solid var(--color-border)' }}>
              <th style={{ textAlign: 'left', padding: '6px 4px' }}>Datum</th>
              <th style={{ textAlign: 'left', padding: '6px 4px' }}>Gegenpartei</th>
              <th style={{ textAlign: 'right', padding: '6px 4px' }}>Betrag</th>
              <th style={{ textAlign: 'left', padding: '6px 4px' }}>Status</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.id} style={{ borderBottom: '1px solid var(--color-border)' }}>
                <td style={{ padding: '6px 4px', color: 'var(--color-text-muted)', whiteSpace: 'nowrap' }}>
                  {row.booking_date ? fmtDate(row.booking_date) : '-'}
                </td>
                <td style={{ padding: '6px 4px', color: 'var(--color-text-primary)' }}>{row.counterparty || '-'}</td>
                <td style={{ padding: '6px 4px', textAlign: 'right', fontVariantNumeric: 'tabular-nums', color: 'var(--color-text-primary)' }}>
                  {typeof row.amount === 'number' ? fmtCurrency(row.amount) : '-'}
                </td>
                <td style={{ padding: '6px 4px', color: row.duplicate_scope === 'none' && row.row_status === 'valid' ? 'var(--status-active-fg)' : 'var(--color-text-muted)' }}>
                  {draftIssueLabel(row)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}

function FyrstImportPanel({
  draft,
  error,
  feedback,
  status,
  isDragging,
  isImporting,
  isCommitting,
  fileInputRef,
  onChooseFile,
  onFileChange,
  onDragOver,
  onDragLeave,
  onDrop,
  onCommit,
}: {
  draft: DocumentFyrstImportDraftResponse | null
  error: string | null
  feedback: string | null
  status: DocumentUploadStatusItem | null
  isDragging: boolean
  isImporting: boolean
  isCommitting: boolean
  fileInputRef: RefObject<HTMLInputElement>
  onChooseFile: () => void
  onFileChange: (event: ChangeEvent<HTMLInputElement>) => void
  onDragOver: (event: DragEvent<HTMLDivElement>) => void
  onDragLeave: (event: DragEvent<HTMLDivElement>) => void
  onDrop: (event: DragEvent<HTMLDivElement>) => void
  onCommit: () => void
}) {
  const lastUploadLabel = status?.last_upload_at ? fmtDateTime(status.last_upload_at) : 'noch kein Upload'
  const periodLabel = fmtUploadPeriod(status)
  const countLabel = uploadStatusCountLabel(status)

  return (
    <div>
      <div className="flex flex-col gap-1 mb-2">
        <div className="flex flex-wrap items-center gap-2">
          <UploadCloud size={16} style={{ color: 'var(--color-text-muted)' }} />
          <span className="text-sm font-semibold" style={{ color: 'var(--color-text-primary)' }}>Bankkonto</span>
          <span className="text-xs" style={{ color: 'var(--color-text-muted)' }}>
            Letzter Upload: {lastUploadLabel}
          </span>
        </div>
        {(status?.last_filename || periodLabel || countLabel) && (
          <span className="text-xs" style={{ color: 'var(--color-text-muted)' }}>
            {[status?.last_filename, periodLabel, countLabel].filter(Boolean).join(' · ')}
          </span>
        )}
      </div>
      <div
        className="flex flex-wrap gap-0 mb-0"
        style={{ borderBottom: '1px solid var(--color-border)' }}
        role="tablist"
        aria-label="Kontoauszug-Upload"
      >
        <button
          type="button"
          role="tab"
          aria-selected={true}
          disabled={isImporting}
          onClick={onChooseFile}
          className="px-3 py-2 text-left"
          style={{
            minHeight: 38,
            background: 'var(--color-surface)',
            border: '1px solid var(--color-border)',
            borderBottomColor: 'var(--color-surface)',
            borderRadius: 'var(--radius-md) var(--radius-md) 0 0',
            color: 'var(--color-text-primary)',
            cursor: isImporting ? 'wait' : 'pointer',
            opacity: isImporting ? 0.62 : 1,
            marginBottom: -1,
            fontSize: 13,
            fontWeight: 700,
          }}
        >
          Kontoauszug CSV
        </button>
      </div>
      <div
        role="button"
        tabIndex={0}
        onClick={onChooseFile}
        onKeyDown={(event) => {
          if (event.key === 'Enter' || event.key === ' ') onChooseFile()
        }}
        onDragOver={onDragOver}
        onDragLeave={onDragLeave}
        onDrop={onDrop}
        className="p-4"
        style={{
          minHeight: 250,
          border: `2px dashed ${isDragging ? 'var(--color-accent-text)' : 'var(--color-border)'}`,
          borderTop: 'none',
          borderRadius: '0 0 var(--radius-card) var(--radius-card)',
          background: isDragging ? 'var(--status-active-bg)' : 'var(--color-surface-raised)',
          cursor: isImporting ? 'wait' : 'pointer',
          display: 'grid',
          placeItems: 'center',
        }}
        aria-label="Kontoauszug-CSV per Drag and Drop hochladen"
      >
        <input
          ref={fileInputRef}
          type="file"
          accept=".csv,text/csv"
          onChange={onFileChange}
          style={{ display: 'none' }}
        />
        <div className="flex flex-col items-center gap-3 text-center max-w-[360px]">
          <div
            className="grid place-items-center rounded-full"
            style={{ width: 76, height: 76, background: 'var(--color-surface)', border: '1px solid var(--color-border)' }}
            aria-hidden="true"
          >
            <UploadCloud size={28} style={{ color: 'var(--color-accent-text)' }} />
          </div>
          <div>
            <span className="text-base font-semibold" style={{ color: 'var(--color-text-primary)' }}>
              {isImporting ? 'CSV wird geprüft...' : 'Kontoauszug CSV hier ablegen'}
            </span>
            <span className="text-sm ml-1" style={{ color: 'var(--color-text-muted)' }}>
              oder
            </span>
          </div>
          <button
            type="button"
            onClick={(event) => { event.stopPropagation(); if (!isImporting) onChooseFile() }}
            disabled={isImporting}
            style={{
              ...iconButtonStyle,
              minHeight: 38,
              padding: '0 14px',
              background: 'var(--color-accent-text)',
              color: 'var(--color-surface)',
              opacity: isImporting ? 0.45 : 1,
              cursor: isImporting ? 'wait' : 'pointer',
            }}
          >
            <UploadCloud size={14} />
            CSV auswählen
          </button>
          <div className="text-xs" style={{ color: 'var(--color-text-muted)', lineHeight: 1.45 }}>
            Der Upload erzeugt zuerst einen Import-Entwurf mit Dubletten- und Monatsprüfung.
          </div>
        </div>
      </div>

      {error && (
        <div className="text-xs mt-2" style={{ color: 'var(--color-danger)' }}>
          {error}
        </div>
      )}
      {feedback && (
        <div className="text-xs mt-2" style={{ color: 'var(--status-active-fg)' }}>
          {feedback}
        </div>
      )}
      {draft && <FyrstDraftPreview draft={draft} isCommitting={isCommitting} onCommit={onCommit} />}
    </div>
  )
}

type ReceiptInboxPanelResult = DocumentReceiptInboxUploadResponse

function ReceiptInboxPanel({
  result,
  error,
  feedback,
  isDragging,
  isUploading,
  isScanningDrive,
  documentType,
  receiptStatus,
  driveStatus,
  fileInputRef,
  directoryInputRef,
  onDocumentTypeChange,
  onChooseFiles,
  onChooseDirectory,
  onScanDriveInbox,
  onFileChange,
  onDirectoryChange,
  onDragOver,
  onDragLeave,
  onDrop,
  onDropForDocumentType,
}: {
  result: ReceiptInboxPanelResult | null
  error: string | null
  feedback: string | null
  isDragging: boolean
  isUploading: boolean
  isScanningDrive: boolean
  documentType: ReceiptInboxUploadType
  receiptStatus: DocumentUploadStatusItem | null
  driveStatus: DocumentUploadStatusItem | null
  fileInputRef: RefObject<HTMLInputElement>
  directoryInputRef: RefObject<HTMLInputElement>
  onDocumentTypeChange: (documentType: ReceiptInboxUploadType) => void
  onChooseFiles: () => void
  onChooseDirectory: () => void
  onScanDriveInbox: () => void
  onFileChange: (event: ChangeEvent<HTMLInputElement>) => void
  onDirectoryChange: (event: ChangeEvent<HTMLInputElement>) => void
  onDragOver: (event: DragEvent<HTMLElement>) => void
  onDragLeave: (event: DragEvent<HTMLElement>) => void
  onDrop: (event: DragEvent<HTMLElement>) => void
  onDropForDocumentType: (documentType: ReceiptInboxUploadType, event: DragEvent<HTMLElement>) => void
}) {
  const previewCreated = result?.created.slice(0, 4) ?? []
  const previewRejected = result?.rejected.slice(0, 4) ?? []
  const selectedOption = RECEIPT_INBOX_UPLOAD_OPTIONS.find((option) => option.value === documentType)
    ?? RECEIPT_INBOX_UPLOAD_OPTIONS[0]
  const dropTargetLabel = documentType ? selectedOption.label : 'Belege'
  const receiptLastUploadLabel = receiptStatus?.last_upload_at ? fmtDateTime(receiptStatus.last_upload_at) : 'noch kein Upload'
  const driveLastUploadLabel = driveStatus?.last_upload_at ? fmtDateTime(driveStatus.last_upload_at) : 'noch nicht gescannt'
  const receiptCountLabel = uploadStatusCountLabel(receiptStatus)
  const driveCountLabel = uploadStatusCountLabel(driveStatus)
  const uploadBusy = isUploading || isScanningDrive

  return (
    <div>
      <div className="flex flex-col gap-1 mb-2">
        <div className="flex flex-wrap items-center gap-2">
          <FileCheck2 size={16} style={{ color: 'var(--color-text-muted)' }} />
          <span className="text-sm font-semibold" style={{ color: 'var(--color-text-primary)' }}>Belege hochladen</span>
          <span className="text-xs" style={{ color: 'var(--color-text-muted)' }}>
            Upload: {receiptLastUploadLabel}
          </span>
          <span className="text-xs" style={{ color: 'var(--color-text-muted)' }}>
            Drive: {driveLastUploadLabel}
          </span>
        </div>
        <span className="text-xs" style={{ color: 'var(--color-text-muted)' }}>
          {[receiptCountLabel, driveCountLabel, driveStatus?.scan_path ? `Ordner: ${driveStatus.scan_path}` : null]
            .filter(Boolean)
            .join(' · ') || 'Dublettenprüfung: serverseitig gegen Inbox und Drive-Importe'}
        </span>
      </div>

      <div
        className="flex flex-wrap gap-0 mb-0"
        style={{ borderBottom: '1px solid var(--color-border)' }}
        role="tablist"
        aria-label="Belegart für Upload"
      >
        {RECEIPT_INBOX_UPLOAD_OPTIONS.map((option) => {
          const active = option.value === documentType
          return (
            <button
              key={option.value || 'auto'}
              type="button"
              role="tab"
              disabled={uploadBusy}
              onClick={() => {
                if (!uploadBusy) onDocumentTypeChange(option.value)
              }}
              onDragOver={onDragOver}
              onDragLeave={onDragLeave}
              onDrop={(event) => onDropForDocumentType(option.value, event)}
              className="px-3 py-2 text-left"
              style={{
                minHeight: 38,
                background: active ? 'var(--color-surface)' : 'var(--color-surface-raised)',
                border: '1px solid var(--color-border)',
                borderBottomColor: active ? 'var(--color-surface)' : 'var(--color-border)',
                borderRadius: 'var(--radius-md) var(--radius-md) 0 0',
                color: 'var(--color-text-primary)',
                cursor: uploadBusy ? 'wait' : 'pointer',
                opacity: uploadBusy ? 0.62 : 1,
                marginBottom: -1,
                fontSize: 13,
                fontWeight: active ? 700 : 600,
              }}
              aria-pressed={active}
              aria-selected={active}
            >
              {option.value ? option.label : 'Alle'}
            </button>
          )
        })}
      </div>

      <div
        role="button"
        tabIndex={0}
        onClick={() => {
          if (!uploadBusy) onChooseFiles()
        }}
        onKeyDown={(event) => {
          if (!uploadBusy && (event.key === 'Enter' || event.key === ' ')) onChooseFiles()
        }}
        onDragOver={onDragOver}
        onDragLeave={onDragLeave}
        onDrop={onDrop}
        className="p-4"
        style={{
          minHeight: 250,
          border: `2px dashed ${isDragging ? 'var(--color-accent-text)' : 'var(--color-border)'}`,
          borderTop: 'none',
          borderRadius: '0 0 var(--radius-card) var(--radius-card)',
          background: isDragging ? 'var(--status-active-bg)' : 'var(--color-surface-raised)',
          cursor: uploadBusy ? 'wait' : 'pointer',
          display: 'grid',
          placeItems: 'center',
        }}
        aria-label="Belege per Drag and Drop hochladen"
        aria-disabled={uploadBusy}
      >
        <input
          ref={fileInputRef}
          type="file"
          accept=".pdf,image/png,image/jpeg,image/webp"
          multiple
          onChange={onFileChange}
          style={{ display: 'none' }}
        />
        <input
          ref={directoryInputRef}
          type="file"
          accept=".pdf,image/png,image/jpeg,image/webp"
          multiple
          onChange={onDirectoryChange}
          style={{ display: 'none' }}
        />
        <div className="flex flex-col items-center gap-3 text-center max-w-[560px]">
          <div
            className="grid place-items-center rounded-full"
            style={{ width: 76, height: 76, background: 'var(--color-surface)', border: '1px solid var(--color-border)' }}
            aria-hidden="true"
          >
            <UploadCloud size={28} style={{ color: 'var(--color-accent-text)' }} />
          </div>
          <div>
            <span className="text-base font-semibold" style={{ color: 'var(--color-text-primary)' }}>
              {isScanningDrive ? 'Drive-Inbox wird gescannt...' : isUploading ? 'Belege werden importiert...' : `${dropTargetLabel} hier ablegen`}
            </span>
            <span className="text-sm ml-1" style={{ color: 'var(--color-text-muted)' }}>
              oder
            </span>
          </div>
          <div className="flex flex-wrap justify-center gap-2">
            <button
              type="button"
              onClick={(event) => { event.stopPropagation(); if (!uploadBusy) onChooseFiles() }}
              disabled={uploadBusy}
              style={{
                ...iconButtonStyle,
                minHeight: 38,
                padding: '0 14px',
                background: 'var(--color-accent-text)',
                color: 'var(--color-surface)',
                opacity: uploadBusy ? 0.45 : 1,
                cursor: uploadBusy ? 'wait' : 'pointer',
              }}
            >
              <UploadCloud size={14} />
              Dateien auswählen
            </button>
            <button
              type="button"
              onClick={(event) => { event.stopPropagation(); if (!uploadBusy) onChooseDirectory() }}
              disabled={uploadBusy}
              style={{ ...iconButtonStyle, minHeight: 38, opacity: uploadBusy ? 0.45 : 1, cursor: uploadBusy ? 'wait' : 'pointer' }}
            >
              <Archive size={14} />
              Ordner auswählen
            </button>
            <button
              type="button"
              onClick={(event) => { event.stopPropagation(); if (!uploadBusy) onScanDriveInbox() }}
              disabled={uploadBusy}
              style={{ ...iconButtonStyle, minHeight: 38, opacity: uploadBusy ? 0.45 : 1, cursor: uploadBusy ? 'wait' : 'pointer' }}
            >
              <RefreshCw size={14} />
              Drive-Inbox scannen
            </button>
            <Link to="/settings?tab=data&source=google_drive" onClick={(event) => event.stopPropagation()} style={{ ...iconButtonStyle, minHeight: 38 }}>
              <Database size={14} />
              Drive einstellen
            </Link>
          </div>
          <div className="text-xs" style={{ color: 'var(--color-text-muted)', lineHeight: 1.45 }}>
            PDF, PNG, JPG, WEBP · Screenshots werden als pending-Belege übernommen.
          </div>
        </div>
      </div>

      {error && (
        <div className="text-xs mt-2" style={{ color: 'var(--color-danger)' }}>
          {error}
        </div>
      )}
      {feedback && (
        <div className="text-xs mt-2" style={{ color: 'var(--status-active-fg)' }}>
          {feedback}
        </div>
      )}

      {result && (
        <div
          className="rounded-[var(--radius-card)] p-3 mt-3"
          style={{ background: 'var(--color-surface-raised)', border: '1px solid var(--color-border)' }}
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="text-sm font-semibold" style={{ color: 'var(--color-text-primary)' }}>
              {result.created_count} importiert · {result.duplicate_count} Dubletten · {result.rejected_count} verworfen
            </div>
            <Link to={ROUTES.receipts({ status: 'pending', include_undated: 1 })} style={iconButtonStyle}>
              <FileCheck2 size={14} />
              Pending-Belege
            </Link>
          </div>

          {previewCreated.length > 0 && (
            <div className="mt-3">
              <div className="text-xs font-semibold" style={{ color: 'var(--color-text-muted)' }}>Importiert</div>
              <div className="mt-2 flex flex-col gap-2">
                {previewCreated.map((item) => (
                  <div key={item.receipt_id} className="flex flex-col gap-0.5">
                    <span className="text-sm" style={{ color: 'var(--color-text-primary)' }}>{item.original_path}</span>
                    <span className="text-xs" style={{ color: 'var(--color-text-muted)' }}>
                      pending · {item.stored_filename} · {receiptInboxUploadLabel(item.document_type)}
                    </span>
                  </div>
                ))}
              </div>
            </div>
          )}

          {previewRejected.length > 0 && (
            <div className="mt-3">
              <div className="text-xs font-semibold" style={{ color: 'var(--color-text-muted)' }}>Verworfen</div>
              <div className="mt-2 flex flex-col gap-2">
                {previewRejected.map((item, index) => (
                  <div key={`${item.original_path}-${index}`} className="flex flex-col gap-0.5">
                    <span className="text-sm" style={{ color: 'var(--color-text-primary)' }}>{item.original_path}</span>
                    <span className="text-xs" style={{ color: 'var(--color-danger)' }}>{item.reason}</span>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  )
}

function SourceHistoryGrid({
  sources,
  activeSource,
  onShowSource,
}: {
  sources: DocumentSourceSummary[]
  activeSource: string
  onShowSource: (source: string) => void
}) {
  return (
    <div className="flex flex-col gap-1.5 pr-1" style={{ maxHeight: 285, overflowY: 'auto' }}>
      {sources.map((source) => {
        const active = activeSource === source.source
        return (
          <button
            key={source.source}
            type="button"
            onClick={() => onShowSource(source.source)}
            className="rounded-[var(--radius-md)] px-2.5 py-2 text-left"
            style={{
              background: active ? 'var(--status-active-bg)' : 'var(--color-surface-raised)',
              border: `1px solid ${active ? 'var(--status-active-fg)' : 'var(--color-border)'}`,
              cursor: 'pointer',
            }}
            title={source.source}
          >
            <div className="flex items-center justify-between gap-2">
              <div className="text-sm font-semibold" style={{ color: 'var(--color-text-primary)' }}>
                {source.label}
              </div>
              {active && (
                <span className="text-xs font-semibold" style={{ color: 'var(--status-active-fg)' }}>aktiv</span>
              )}
            </div>
            <div className="text-xs mt-0.5" style={{ color: 'var(--color-text-muted)' }}>
              {formatSourcePeriod(source)} · Stand bis {fmtDate(source.latestDate)}
            </div>
            <div className="text-xs mt-0.5" style={{ color: source.unmatchedCount || source.missingReceiptCount ? 'var(--status-paused-fg)' : 'var(--status-active-fg)' }}>
              {source.unmatchedCount || source.missingReceiptCount
                ? `${source.unmatchedCount} offen · ${source.missingReceiptCount} Beleg fehlt`
                : 'vollständig'}
            </div>
          </button>
        )
      })}
    </div>
  )
}

function LoadingRows({ cols }: { cols: number }) {
  return (
    <>
      {Array.from({ length: 8 }).map((_, rowIndex) => (
        <tr key={rowIndex} style={{ borderBottom: '1px solid var(--color-border)' }}>
          {Array.from({ length: cols }).map((__, colIndex) => (
            <td key={colIndex} style={{ padding: '11px 12px' }}>
              <div
                className="rounded animate-pulse h-4"
                style={{
                  background: 'var(--color-border)',
                  width: colIndex === 4 ? '84%' : colIndex === 0 ? 16 : '58%',
                }}
              />
            </td>
          ))}
        </tr>
      ))}
    </>
  )
}

function DocumentsTable({
  rows,
  sort,
  onSort,
  isLoading,
  selectedIds,
  detailsExpandedByDefault,
  rowDetailOverrides,
  focusedRowId,
  onToggleRow,
  onToggleRowDetails,
  onToggleAllRowDetails,
  onToggleSelectionMode,
  onFocusRow,
  onAutoSourceSearch,
  autoSourceSearchBookingId,
}: {
  rows: BookingItem[]
  sort: DocumentSort
  onSort: (key: DocumentSortKey) => void
  isLoading: boolean
  selectedIds: Set<string>
  detailsExpandedByDefault: boolean
  rowDetailOverrides: DocumentRowDetailOverrides
  focusedRowId: string | null
  onToggleRow: (id: string) => void
  onToggleRowDetails: (id: string, nextVisible: boolean) => void
  onToggleAllRowDetails: () => void
  onToggleSelectionMode: (checked: boolean) => void
  onFocusRow: (id: string) => void
  onAutoSourceSearch: (booking: BookingItem) => void
  autoSourceSearchBookingId: string | null
}) {
  const visibleIds = rows.map((row) => row.id)
  const selectionModeActive = selectedIds.size > 0
  const allVisibleSelected = visibleIds.length > 0 && visibleIds.every((id) => selectedIds.has(id))
  const headerCheckboxClearsSelection = allVisibleSelected || (selectionModeActive && visibleIds.length === 0)
  const headerCheckboxLabel = headerCheckboxClearsSelection ? 'Auswahl abwählen' : 'Sichtbare Kontobewegungen auswählen'
  const ariaSort = (key: DocumentSortKey) => (
    sort.key === key ? (sort.direction === 'asc' ? 'ascending' : 'descending') : 'none'
  )
  const receiptHref = (booking: BookingItem) => ROUTES.receipts({
    booking_id: booking.id,
    booking_date: booking.date,
    booking_amount: booking.amount,
    booking_counterparty: booking.counterparty,
  })

  return (
    <div
      className="rounded-[var(--radius-card)] overflow-hidden"
      style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)' }}
    >
      <div className="overflow-x-auto">
        <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 13, minWidth: 1390 }}>
          <thead>
            <tr style={{ borderBottom: '2px solid var(--color-border)', background: 'var(--color-surface-raised)' }}>
              <th aria-sort={ariaSort('date')} style={{ padding: '10px 12px', width: 122, textAlign: 'left' }}>
                <div className="flex items-center gap-2 min-w-0">
                  <input
                    type="checkbox"
                    checked={allVisibleSelected}
                    ref={(el) => { if (el) el.indeterminate = selectionModeActive && !allVisibleSelected }}
                    onChange={(event) => onToggleSelectionMode(event.target.checked)}
                    aria-label={headerCheckboxLabel}
                    disabled={isLoading || (rows.length === 0 && selectedIds.size === 0)}
                    title={headerCheckboxLabel}
                  />
                  <div className="min-w-0 flex-1">
                    <SortHeader label="Datum" sortKey="date" sort={sort} onSort={onSort} />
                  </div>
                </div>
              </th>
              <th aria-sort={ariaSort('status')} style={{ padding: '10px 12px', width: 112, textAlign: 'left' }}>
                <SortHeader label="Buchung" sortKey="status" sort={sort} onSort={onSort} />
              </th>
              <th aria-sort={ariaSort('documentType')} style={{ padding: '10px 12px', width: 150, textAlign: 'left' }}>
                <SortHeader label="Belegart" sortKey="documentType" sort={sort} onSort={onSort} />
              </th>
              <th aria-sort={ariaSort('usageCategory')} style={{ padding: '10px 12px', width: 120, textAlign: 'left' }}>
                <SortHeader label="Kategorie" sortKey="usageCategory" sort={sort} onSort={onSort} />
              </th>
              <th aria-sort={ariaSort('counterparty')} style={{ padding: '10px 12px', textAlign: 'left' }}>
                <div className="flex items-center gap-1 min-w-0">
                  <div className="min-w-0 flex-1">
                    <SortHeader label="Kontobewegung" sortKey="counterparty" sort={sort} onSort={onSort} />
                  </div>
                  <button
                    type="button"
                    onClick={onToggleAllRowDetails}
                    aria-label={detailsExpandedByDefault ? 'Alle Abrechnungsdetails ausblenden' : 'Alle Abrechnungsdetails anzeigen'}
                    title={detailsExpandedByDefault ? 'Abrechnungsdetails ausblenden' : 'Abrechnungsdetails anzeigen'}
                    style={{
                      ...iconButtonStyle,
                      width: 26,
                      minHeight: 26,
                      padding: 0,
                      color: 'var(--color-text-muted)',
                    }}
                  >
                    {detailsExpandedByDefault ? <ChevronUp size={13} /> : <ChevronDown size={13} />}
                  </button>
                </div>
              </th>
              <th aria-sort={ariaSort('amount')} style={{ padding: '10px 12px', width: 118, textAlign: 'right' }}>
                <SortHeader label="Betrag" sortKey="amount" sort={sort} onSort={onSort} align="right" />
              </th>
              <th aria-sort={ariaSort('vendor')} style={{ padding: '10px 12px', width: 148, textAlign: 'left' }}>
                <SortHeader label="Zuordnung" sortKey="vendor" sort={sort} onSort={onSort} />
              </th>
              <th aria-sort={ariaSort('source')} style={{ padding: '10px 12px', width: 110, textAlign: 'left' }}>
                <SortHeader label="Quelle" sortKey="source" sort={sort} onSort={onSort} />
              </th>
              <th aria-sort={ariaSort('receiptStatus')} style={{ padding: '10px 12px', width: 132, textAlign: 'left' }}>
                <SortHeader label="Belegstatus" sortKey="receiptStatus" sort={sort} onSort={onSort} />
              </th>
              <th aria-sort={ariaSort('reconciliation')} style={{ padding: '10px 12px', width: 180, textAlign: 'left' }}>
                <SortHeader label="Abgleich" sortKey="reconciliation" sort={sort} onSort={onSort} />
              </th>
              <th aria-sort={ariaSort('matchingReview')} style={{ padding: '10px 12px', width: 150, textAlign: 'left' }}>
                <SortHeader label="Prüfung" sortKey="matchingReview" sort={sort} onSort={onSort} />
              </th>
              <th aria-sort={ariaSort('action')} style={{ padding: '10px 12px', width: 142, textAlign: 'left' }}>
                <SortHeader label="Aktion" sortKey="action" sort={sort} onSort={onSort} />
              </th>
            </tr>
          </thead>
          <tbody>
            {isLoading ? (
              <LoadingRows cols={12} />
            ) : rows.length === 0 ? (
              <tr>
                <td colSpan={12} style={{ padding: '44px 24px', textAlign: 'center', color: 'var(--color-text-muted)' }}>
                  Keine Kontobewegungen für diese Filter.
                </td>
              </tr>
            ) : (
              rows.map((booking) => {
                const reconciliation = bookingAmountReconciliation(booking)
                const matchingReview = bookingMatchingReview(booking)
                const isFocused = focusedRowId === booking.id
                const detailsVisible = rowDetailsVisible(booking.id, detailsExpandedByDefault, rowDetailOverrides)
                return (
                  <tr
                    key={booking.id}
                    onClick={() => onFocusRow(booking.id)}
                    style={{
                      borderBottom: '1px solid var(--color-border)',
                      background: isFocused ? 'var(--color-surface-raised)' : 'transparent',
                      cursor: 'pointer',
                    }}
                  >
                    <td style={{ padding: '10px 12px', color: 'var(--color-text-muted)', fontVariantNumeric: 'tabular-nums', whiteSpace: 'nowrap' }}>
                      <div className="flex items-center gap-2">
                        <button
                          type="button"
                          onClick={(event) => {
                            event.stopPropagation()
                            onToggleRowDetails(booking.id, !detailsVisible)
                          }}
                          aria-label={detailsVisible ? 'Details dieser Kontobewegung ausblenden' : 'Details dieser Kontobewegung anzeigen'}
                          title={detailsVisible ? 'Details ausblenden' : 'Details anzeigen'}
                          style={{ ...iconButtonStyle, width: 26, minHeight: 26, padding: 0 }}
                        >
                          {detailsVisible ? <ChevronUp size={13} /> : <ChevronDown size={13} />}
                        </button>
                        {selectionModeActive && (
                          <input
                            type="checkbox"
                            checked={selectedIds.has(booking.id)}
                            onClick={(event) => event.stopPropagation()}
                            onChange={() => onToggleRow(booking.id)}
                            aria-label={`${booking.counterparty || 'Kontobewegung'} auswählen`}
                          />
                        )}
                        <span>{fmtDate(booking.date)}</span>
                      </div>
                    </td>
                    <td style={{ padding: '10px 12px' }}>
                      <Pill tone={bookingTone(booking)}>{bookingMatchStatusLabel(booking)}</Pill>
                    </td>
                    <td style={{ padding: '10px 12px' }}>
                      <Pill tone={{ bg: 'var(--color-surface-raised)', color: 'var(--color-text-secondary)' }}>
                        {bookingDocumentTypeLabel(booking)}
                      </Pill>
                    </td>
                    <td style={{ padding: '10px 12px' }}>
                      <Pill tone={{ bg: 'var(--color-surface-raised)', color: 'var(--color-text-secondary)' }}>
                        {bookingUsageCategoryLabel(booking)}
                      </Pill>
                    </td>
                    <td style={{ padding: '10px 12px', minWidth: 280 }}>
                      <div className="font-medium" style={{ color: 'var(--color-text-primary)' }}>
                        {booking.counterparty || 'Keine Gegenpartei'}
                      </div>
                      {detailsVisible && (
                        <>
                          <div
                            className="mt-1"
                            title={booking.purpose}
                            style={{ color: 'var(--color-text-muted)', fontSize: 12, lineHeight: 1.35, maxWidth: 420 }}
                          >
                            {booking.purpose || 'Kein Verwendungszweck'}
                          </div>
                          <div className="mt-1 text-xs" style={{ color: 'var(--color-text-muted)' }}>
                            {bookingActionHint(booking)}
                          </div>
                        </>
                      )}
                    </td>
                    <td style={{ padding: '10px 12px', textAlign: 'right', fontVariantNumeric: 'tabular-nums', fontWeight: 700, whiteSpace: 'nowrap', color: 'var(--color-text-primary)' }}>
                      {fmtCurrency(booking.amount)}
                    </td>
                    <td style={{ padding: '10px 12px', color: booking.vendor_name ? 'var(--color-text-secondary)' : 'var(--color-text-muted)', whiteSpace: 'nowrap' }}>
                      {booking.vendor_name ?? 'Noch offen'}
                    </td>
                    <td style={{ padding: '10px 12px', color: 'var(--color-text-muted)', fontSize: 12, whiteSpace: 'nowrap' }} title={booking.source_file}>
                      {sourceLabel(booking.source_file)}
                    </td>
                    <td style={{ padding: '10px 12px' }}>
                      <Pill tone={receiptTone(booking)}>{bookingReceiptStatusLabel(booking)}</Pill>
                    </td>
                    <td style={{ padding: '10px 12px' }}>
                      <div className="flex flex-col gap-1">
                        <Pill tone={reconciliationTone(reconciliation)}>{reconciliation.label}</Pill>
                        {detailsVisible && (
                          <span className="text-xs" style={{ color: 'var(--color-text-muted)', lineHeight: 1.35 }}>
                            {reconciliation.detail}
                          </span>
                        )}
                      </div>
                    </td>
                    <td style={{ padding: '10px 12px' }}>
                      <div className="flex flex-col gap-1">
                        <Pill tone={matchingReviewTone(matchingReview)}>{matchingReview.label}</Pill>
                        {detailsVisible && (
                          <span className="text-xs" style={{ color: 'var(--color-text-muted)', lineHeight: 1.35 }}>
                            {matchingReview.detail}
                          </span>
                        )}
                      </div>
                    </td>
                    <td style={{ padding: '10px 12px' }}>
                      {bookingHasExpense(booking) && !booking.receipt_id ? (
                        <div className="flex items-center gap-1">
                          <Link
                            to={receiptHref(booking)}
                            onClick={(event) => event.stopPropagation()}
                            aria-label={`${booking.counterparty || 'Kontobewegung'} manuell erfassen`}
                            title="Beleg manuell erfassen"
                            style={iconButtonStyle}
                          >
                            <UploadCloud size={14} />
                            Manuell
                          </Link>
                          <button
                            type="button"
                            disabled={autoSourceSearchBookingId === booking.id}
                            onClick={(event) => {
                              event.stopPropagation()
                              onAutoSourceSearch(booking)
                            }}
                            aria-label="Automatisch in Quellen suchen"
                            title="Pending-Beleg anlegen und direkte Quellensuche öffnen"
                            style={{
                              ...iconButtonStyle,
                              width: 34,
                              padding: 0,
                              opacity: autoSourceSearchBookingId === booking.id ? 0.55 : 1,
                              cursor: autoSourceSearchBookingId === booking.id ? 'wait' : 'pointer',
                            }}
                          >
                            <Search size={14} />
                          </button>
                        </div>
                      ) : (
                        <span className="text-xs" style={{ color: 'var(--color-text-muted)' }}>
                          {booking.receipt_id ? 'Erledigt' : 'Nicht verfügbar'}
                        </span>
                      )}
                    </td>
                  </tr>
                )
              })
            )}
          </tbody>
        </table>
      </div>
    </div>
  )
}

type DatevAssignmentLocalFile = {
  role: DatevAssignmentFileRole
  name: string
  file: File
}

const datevAssignmentFileRoleLabel: Record<DatevAssignmentFileRole, string> = {
  bank: 'DATEV-Kontobewegungen',
  receipts: 'DATEV-Belege',
}

const datevAssignmentViewOrder: DatevAssignmentView[] = ['offen', 'erledigt', 'keinbeleg', 'alle']
const datevAssignmentFeedbackLabels: Record<DocumentDatevAssignmentFeedbackStatus, string> = {
  offen: 'Offen',
  erledigt: 'Erledigt',
  belegnummer_stimmt: 'Belegnr. stimmt',
  belegnummer_falsch: 'Belegnr. falsch',
  beleg_vorhanden: 'Beleg vorhanden',
  beleg_fehlt: 'Beleg fehlt',
}

function formatDatevAssignmentAmount(value: number | null | undefined): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—'
  return new Intl.NumberFormat('de-DE', { style: 'currency', currency: 'EUR' }).format(value)
}

function datevStatusTone(status: DatevAssignmentStatus): { bg: string; color: string } {
  switch (status) {
    case 'fehlt': return { bg: '#fbeceb', color: '#c0392b' }
    case 'pruefen': return { bg: '#f7f0df', color: '#9a6a00' }
    case 'zuordnen': return { bg: '#eaf4ec', color: '#1a7f37' }
    case 'beleg_da': return { bg: '#ecf1fd', color: '#1a56c4' }
    default: return { bg: '#f2f4f6', color: '#737a86' }
  }
}

// Eine Position gilt als abgearbeitet, wenn ihr Status keine Arbeit mehr verlangt ODER sie
// jemand manuell abgehakt hat. Einzige Wahrheit fuer Cluster-Kopfzeile, Zeilenfarbe und Checkbox -
// eine Kopfzeile darf nicht gruen sein, waehrend ihre Zeilen offen aussehen.
function datevItemDone(item: DatevAssignmentWorklistItem, doneState: Record<string, boolean>): boolean {
  return isDatevAssignmentStatusDone(item.status) || !!doneState[item.bank_row_key]
}

function datevGmailSearchUrl(item: DatevAssignmentWorklistItem): string {
  const raw = (item.provider_name || item.counterparty || '')
    .replace(/^SP\s+/i, '')
    .split('//')[0]
    .trim()
  return `https://mail.google.com/mail/u/0/#search/${encodeURIComponent(raw)}`
}

type ChipState = 'neutral' | 'ok' | 'bad'

function nextChipState(current: ChipState): ChipState {
  return current === 'neutral' ? 'ok' : current === 'ok' ? 'bad' : 'neutral'
}

function formatDatevAssignmentDate(value: string | null | undefined): string {
  if (!value) return '—'
  const date = new Date(`${value}T00:00:00`)
  if (Number.isNaN(date.getTime())) return value
  return new Intl.DateTimeFormat('de-DE', { day: '2-digit', month: '2-digit', year: '2-digit' }).format(date)
}

function datevAssignmentPreviewRequestKey(selectionGeneration: number, bankFile: File, receiptsFile: File): string {
  const filePairKey = [bankFile, receiptsFile]
    .map((file) => `${file.name}:${file.size}:${file.lastModified}`)
    .join('|')
  return `${selectionGeneration}|${filePairKey}`
}

function DatevAssignmentPanel({ selectedYear }: { selectedYear: number }) {
  const fileInputRef = useRef<HTMLInputElement | null>(null)
  const fileSelectionGenerationRef = useRef(0)
  const fileSelectionPendingRef = useRef(false)
  const worklistOperationGenerationRef = useRef(0)
  const previewRequestKeyRef = useRef<string | null>(null)
  const validFilePairKeyRef = useRef<string | null>(null)
  const suppressCurrentWorklistHydrationRef = useRef(false)
  const [files, setFiles] = useState<Partial<Record<DatevAssignmentFileRole, DatevAssignmentLocalFile>>>({})
  const [isDragging, setIsDragging] = useState(false)
  const [isClassifyingFiles, setIsClassifyingFiles] = useState(false)
  const [feedback, setFeedback] = useState<string | null>(null)
  const [activeView, setActiveView] = useState<DatevAssignmentView>('offen')
  const [worklistQuery, setWorklistQuery] = useState('')
  const [worklistStatus, setWorklistStatus] = useState<DatevAssignmentStatus | 'all'>('all')
  const [worklistFocus, setWorklistFocus] = useState<DatevAssignmentWorklistFocus>('all')
  const [worklistPaymentSource, setWorklistPaymentSource] = useState<DatevAssignmentPaymentSource | 'all'>('all')
  const [worklistSort, setWorklistSort] = useState<{ key: DatevAssignmentWorklistSortKey; direction: DatevAssignmentSortDirection }>({
    key: 'bank_row_no',
    direction: 'asc',
  })
  const [worklistPageSize, setWorklistPageSize] = useState(25)
  const [worklistPage, setWorklistPage] = useState(0)
  const [matchPreview, setMatchPreview] = useState<DocumentDatevAssignmentMatchPreviewResponse | null>(null)
  const [savedWorklist, setSavedWorklist] = useState<DocumentDatevAssignmentWorklistRunResponse | null>(null)
  const [feedbackDrafts, setFeedbackDrafts] = useState<Record<string, { feedback_status: DocumentDatevAssignmentFeedbackStatus; note: string; corrected_invoice_number: string }>>({})
  const [collapsedClusters, setCollapsedClusters] = useState<Set<string>>(() => new Set())
  const [doneState, setDoneState] = useState<Record<string, boolean>>(() => {
    if (typeof window === 'undefined') return {}
    try { return JSON.parse(appStorage.getItem('datev_done') ?? '{}') } catch { return {} }
  })
  const [chipStates, setChipStates] = useState<Record<string, ChipState>>(() => {
    if (typeof window === 'undefined') return {}
    try { return JSON.parse(appStorage.getItem('datev_chips') ?? '{}') } catch { return {} }
  })
  const isCurrentDatevWorklist = savedWorklist?.run.id.startsWith('datev-current-') ?? false
  const [matchError, setMatchError] = useState<string | null>(null)
  const previewMatches = usePreviewDocumentDatevAssignmentMatches()
  const saveWorklist = useCreateDocumentDatevAssignmentWorklistRun()
  const currentWorklistQuery = useCurrentDocumentDatevAssignmentWorklistQuery()
  const savedRunsQuery = useDocumentDatevAssignmentRunsQuery(10)
  const loadWorklist = useLoadDocumentDatevAssignmentWorklistRun()
  const updateFeedback = useUpdateDocumentDatevAssignmentFeedback()
  const activeStatuses = statusDefinitionsForView(activeView)
  const allStatusDefinitions = useMemo(() => statusDefinitionsForView('alle'), [])
  const statusLabels = useMemo(() => {
    const entries = allStatusDefinitions.map((status) => [status.id, status.label])
    return Object.fromEntries(entries) as Record<DatevAssignmentStatus, string>
  }, [allStatusDefinitions])
  const statusFilterOptions = activeView === 'alle' ? allStatusDefinitions : activeStatuses
  const statusCounts = useMemo(() => (
    countStatuses((matchPreview?.items ?? []).map((item) => item.status as DatevAssignmentStatus))
  ), [matchPreview])
  const visibleItems = useMemo(() => datevAssignmentWorklistItems(matchPreview?.items ?? [], {
    view: activeView,
    status: worklistStatus,
    query: worklistQuery,
    focus: worklistFocus,
    paymentSource: worklistPaymentSource,
    sortKey: worklistSort.key,
    sortDirection: worklistSort.direction,
  }), [activeView, matchPreview, worklistFocus, worklistPaymentSource, worklistQuery, worklistSort.direction, worklistSort.key, worklistStatus])
  const persistedItemsByBankKey = useMemo(() => {
    if (isCurrentDatevWorklist) return {}
    const entries = (savedWorklist?.items ?? []).map((item) => [item.bank_row_key, item])
    return Object.fromEntries(entries) as Record<string, DocumentDatevAssignmentPersistedWorkItem>
  }, [isCurrentDatevWorklist, savedWorklist])
  const worklistPageCount = Math.max(1, Math.ceil(visibleItems.length / worklistPageSize))
  const safeWorklistPage = Math.min(worklistPage, worklistPageCount - 1)
  const visibleClusters = useMemo(() => clusterByVendor(visibleItems), [visibleItems])
  const allVisibleClustersCollapsed = visibleClusters.length > 0 && visibleClusters.every((cluster) => collapsedClusters.has(cluster.vendor))
  const uploadComplete = Boolean(files.bank && files.receipts)

  function toggleCluster(vendor: string) {
    setCollapsedClusters((current) => {
      const next = new Set(current)
      if (next.has(vendor)) next.delete(vendor)
      else next.add(vendor)
      return next
    })
  }

  function toggleDone(key: string) {
    setDoneState((current) => {
      const next = { ...current, [key]: !current[key] }
      if (typeof window !== 'undefined') appStorage.setItem('datev_done', JSON.stringify(next))
      return next
    })
  }

  function cycleChip(key: string) {
    setChipStates((current) => {
      const next = { ...current, [key]: nextChipState(current[key] ?? 'neutral') }
      if (typeof window !== 'undefined') appStorage.setItem('datev_chips', JSON.stringify(next))
      return next
    })
  }

  useEffect(() => {
    setWorklistPage(0)
  }, [activeView, worklistFocus, worklistPageSize, worklistPaymentSource, worklistQuery, worklistSort.direction, worklistSort.key, worklistStatus])

  useEffect(() => {
    setWorklistPage((current) => Math.min(current, worklistPageCount - 1))
  }, [worklistPageCount])

  useEffect(() => {
    if (!currentWorklistQuery.data) return
    if (suppressCurrentWorklistHydrationRef.current) return
    if (matchPreview || savedWorklist || Object.keys(files).length > 0) return
    const current = currentWorklistQuery.data
    setSavedWorklist(current)
    setMatchPreview({
      summary: current.summary,
      items: current.items,
      note: current.note,
    })
    setFeedback(`${current.items.length} Positionen aus der aktuellen DATEV-Arbeitsliste geladen.`)
  }, [currentWorklistQuery.data, files, matchPreview, savedWorklist])

  async function handleFiles(fileList: File[]) {
    suppressCurrentWorklistHydrationRef.current = true
    const selectionGeneration = fileSelectionGenerationRef.current + 1
    fileSelectionGenerationRef.current = selectionGeneration
    fileSelectionPendingRef.current = true
    worklistOperationGenerationRef.current += 1
    previewRequestKeyRef.current = null
    validFilePairKeyRef.current = null
    setIsClassifyingFiles(true)
    setMatchPreview(null)
    setSavedWorklist(null)
    setFeedbackDrafts({})
    setMatchError(null)
    const nextFiles: Partial<Record<DatevAssignmentFileRole, DatevAssignmentLocalFile>> = { ...files }
    const rejected: string[] = []

    for (const file of fileList) {
      const sample = await file.slice(0, 4096).text().catch(() => '')
      const role = classifyDatevAssignmentFile(file.name, sample)
      if (!role) {
        rejected.push(file.name)
        continue
      }
      nextFiles[role] = { role, name: file.name, file }
    }

    if (fileSelectionGenerationRef.current !== selectionGeneration) return
    fileSelectionPendingRef.current = false
    setIsClassifyingFiles(false)
    if (nextFiles.bank?.file && nextFiles.receipts?.file) {
      validFilePairKeyRef.current = datevAssignmentPreviewRequestKey(selectionGeneration, nextFiles.bank.file, nextFiles.receipts.file)
    }
    setFiles(nextFiles)
    if (rejected.length > 0) {
      setFeedback(`Nicht als DATEV-Kontobewegung oder DATEV-Belegexport erkannt: ${rejected.join(', ')}`)
    } else if (nextFiles.bank && nextFiles.receipts) {
      setFeedback('Beide DATEV-Dateirollen erkannt. Arbeitsliste kann jetzt serverseitig geprüft werden.')
    } else {
      setFeedback('Eine DATEV-Dateirolle erkannt. Für die Arbeitsliste werden Kontobewegungen und Belege benötigt.')
    }
  }

  function handleDrop(event: DragEvent<HTMLDivElement>) {
    event.preventDefault()
    setIsDragging(false)
    const droppedFiles = Array.from(event.dataTransfer.files)
    if (droppedFiles.length > 0) void handleFiles(droppedFiles)
  }

  async function handlePreviewMatches() {
    if (!files.bank?.file || !files.receipts?.file) return
    if (fileSelectionPendingRef.current) return
    if (saveWorklist.isPending) return
    const requestKey = datevAssignmentPreviewRequestKey(fileSelectionGenerationRef.current, files.bank.file, files.receipts.file)
    if (validFilePairKeyRef.current !== requestKey) return
    const operationGeneration = worklistOperationGenerationRef.current + 1
    worklistOperationGenerationRef.current = operationGeneration
    previewRequestKeyRef.current = requestKey
    setMatchError(null)
    setFeedback(null)
    try {
      const preview = await previewMatches.mutateAsync({
        bankFile: files.bank.file,
        receiptsFile: files.receipts.file,
      })
      if (previewRequestKeyRef.current !== requestKey || worklistOperationGenerationRef.current !== operationGeneration) return
      setMatchPreview(preview)
      setSavedWorklist(null)
      setFeedbackDrafts({})
      setFeedback(`${preview.summary.work_item_count} DATEV-Arbeitslistenpositionen geprüft. Es wurden keine Buchungen oder Belege erzeugt.`)
    } catch (error) {
      if (previewRequestKeyRef.current !== requestKey || worklistOperationGenerationRef.current !== operationGeneration) return
      setMatchPreview(null)
      setMatchError(error instanceof Error ? error.message : 'DATEV-Arbeitsliste konnte nicht geprüft werden.')
    }
  }

  async function handleSaveWorklistRun() {
    if (!files.bank?.file || !files.receipts?.file) return
    if (fileSelectionPendingRef.current) return
    if (previewMatches.isPending) return
    const requestKey = datevAssignmentPreviewRequestKey(fileSelectionGenerationRef.current, files.bank.file, files.receipts.file)
    if (validFilePairKeyRef.current !== requestKey) return
    const operationGeneration = worklistOperationGenerationRef.current + 1
    worklistOperationGenerationRef.current = operationGeneration
    previewRequestKeyRef.current = requestKey
    setMatchError(null)
    setFeedback(null)
    try {
      const saved = await saveWorklist.mutateAsync({
        bankFile: files.bank.file,
        receiptsFile: files.receipts.file,
        title: `DATEV-Zuordnung ${selectedYear}`,
      })
      if (previewRequestKeyRef.current !== requestKey || worklistOperationGenerationRef.current !== operationGeneration) return
      setSavedWorklist(saved)
      setFeedbackDrafts({})
      setMatchPreview({
        summary: saved.summary,
        items: saved.items,
        note: saved.note,
      })
      setFeedback(`${saved.items.length} DATEV-Arbeitslistenpositionen gespeichert. Feedback kann jetzt je Position gesichert werden.`)
    } catch (error) {
      if (previewRequestKeyRef.current !== requestKey || worklistOperationGenerationRef.current !== operationGeneration) return
      setMatchError(error instanceof Error ? error.message : 'DATEV-Arbeitsliste konnte nicht gespeichert werden.')
    }
  }

  function feedbackDraftFor(item: DocumentDatevAssignmentPersistedWorkItem) {
    return feedbackDrafts[item.id] ?? {
      feedback_status: item.feedback_status ?? 'offen',
      note: item.feedback_note ?? '',
      corrected_invoice_number: item.corrected_invoice_number ?? '',
    }
  }

  function updateFeedbackDraft(
    item: DocumentDatevAssignmentPersistedWorkItem,
    patch: Partial<{ feedback_status: DocumentDatevAssignmentFeedbackStatus; note: string; corrected_invoice_number: string }>,
  ) {
    setFeedbackDrafts((current) => ({
      ...current,
      [item.id]: {
        ...feedbackDraftFor(item),
        ...patch,
      },
    }))
  }

  async function handleSaveFeedback(item: DocumentDatevAssignmentPersistedWorkItem) {
    const draft = feedbackDraftFor(item)
    setMatchError(null)
    try {
      const updated = await updateFeedback.mutateAsync({
        workItemId: item.id,
        request: {
          feedback_status: draft.feedback_status,
          corrected_invoice_number: draft.corrected_invoice_number || null,
          note: draft.note || null,
        },
      })
      setSavedWorklist((current) => current ? {
        ...current,
        items: current.items.map((entry) => entry.id === updated.id ? updated : entry),
        run: {
          ...current.run,
          feedback_count: current.run.feedback_count + (item.feedback_status ? 0 : 1),
        },
      } : current)
      setMatchPreview((current) => current ? {
        ...current,
        items: current.items.map((entry) => entry.bank_row_key === updated.bank_row_key ? {
          ...entry,
          ...updated,
          reasons: entry.reasons,
          candidates: entry.candidates,
        } : entry),
      } : current)
      setFeedbackDrafts((current) => {
        const next = { ...current }
        delete next[item.id]
        return next
      })
      setFeedback('DATEV-Feedback gespeichert. Es wurde nur die Arbeitsliste aktualisiert.')
    } catch (error) {
      setMatchError(error instanceof Error ? error.message : 'DATEV-Feedback konnte nicht gespeichert werden.')
    }
  }

  async function handleLoadSavedWorklist(runId: string) {
    suppressCurrentWorklistHydrationRef.current = true
    setMatchError(null)
    setFeedback(null)
    try {
      const loaded = await loadWorklist.mutateAsync({ runId })
      setSavedWorklist(loaded)
      setFeedbackDrafts({})
      setMatchPreview({
        summary: loaded.summary,
        items: loaded.items,
        note: loaded.note,
      })
      setFeedback(`${loaded.items.length} gespeicherte DATEV-Arbeitslistenpositionen geladen.`)
    } catch (error) {
      setMatchError(error instanceof Error ? error.message : 'DATEV-Arbeitsliste konnte nicht geladen werden.')
    }
  }

  async function handleLoadCurrentWorklist() {
    suppressCurrentWorklistHydrationRef.current = true
    const operationGeneration = worklistOperationGenerationRef.current + 1
    worklistOperationGenerationRef.current = operationGeneration
    fileSelectionGenerationRef.current += 1
    fileSelectionPendingRef.current = false
    previewRequestKeyRef.current = null
    validFilePairKeyRef.current = null
    setIsClassifyingFiles(false)
    setFiles({})
    setSavedWorklist(null)
    setMatchPreview(null)
    setFeedbackDrafts({})
    setMatchError(null)
    setFeedback(null)
    try {
      const result = await currentWorklistQuery.refetch()
      if (worklistOperationGenerationRef.current !== operationGeneration) return
      if (result.isError) {
        setMatchError(result.error instanceof Error ? result.error.message : 'Aktuelle DATEV-Arbeitsliste konnte nicht geladen werden.')
        return
      }
      if (!result.data) {
        setMatchError('Aktuelle DATEV-Arbeitsliste konnte nicht geladen werden.')
        return
      }
      const current = result.data
      setSavedWorklist(current)
      setMatchPreview({
        summary: current.summary,
        items: current.items,
        note: current.note,
      })
      suppressCurrentWorklistHydrationRef.current = false
      setFeedback(`${current.items.length} Positionen aus der aktuellen DATEV-Arbeitsliste geladen.`)
    } catch (error) {
      setMatchError(error instanceof Error ? error.message : 'Aktuelle DATEV-Arbeitsliste konnte nicht geladen werden.')
    }
  }

  async function handleCopyDatevText(text: string, successMessage: string) {
    if (!navigator.clipboard?.writeText) {
      setMatchError('Clipboard-Zugriff ist in diesem Browser nicht verfügbar.')
      return
    }
    setMatchError(null)
    try {
      await navigator.clipboard.writeText(text)
      setFeedback(successMessage)
    } catch {
      setMatchError('DATEV-Arbeitslistentext konnte nicht kopiert werden.')
    }
  }

  function handleViewChange(view: DatevAssignmentView) {
    setActiveView(view)
    setWorklistStatus('all')
    setWorklistFocus('all')
  }

  function handleWorklistSort(key: DatevAssignmentWorklistSortKey) {
    setWorklistSort((current) => ({
      key,
      direction: current.key === key && current.direction === 'asc' ? 'desc' : 'asc',
    }))
  }

  function viewCount(view: DatevAssignmentView): number {
    const statusIds = DATEV_ASSIGNMENT_VIEWS[view].statusIds
    if (!statusIds) return matchPreview?.items.length ?? 0
    return statusIds.reduce((sum, status) => sum + statusCounts[status], 0)
  }

  function datevExportRows(scope: DatevAssignmentExportScope): DatevAssignmentWorklistItem[] {
    return scope === 'visible' ? visibleItems : (matchPreview?.items ?? []) as DatevAssignmentWorklistItem[]
  }

  function datevExportScopeLabel(scope: DatevAssignmentExportScope, count: number): string {
    if (scope === 'visible') {
      return `${count} sichtbare Positionen · ${DATEV_ASSIGNMENT_VIEWS[activeView].label}`
    }
    return `${count} Positionen aus der gesamten DATEV-Arbeitsliste`
  }

  function handleDatevAssignmentCsvExport(scope: DatevAssignmentExportScope) {
    const rows = datevExportRows(scope)
    if (rows.length === 0) return
    const scopeLabel = datevExportScopeLabel(scope, rows.length)
    downloadCsv(
      datevAssignmentExportFilename(selectedYear, scope, 'csv'),
      buildDatevAssignmentExportCsv(rows, {
        year: selectedYear,
        scope,
        scopeLabel,
        runTitle: savedWorklist?.run.title,
      }),
    )
    setFeedback(`${rows.length} DATEV-Arbeitslistenpositionen als CSV exportiert.`)
  }

  function handleDatevAssignmentXlsxExport(scope: DatevAssignmentExportScope) {
    const rows = datevExportRows(scope)
    if (rows.length === 0) return
    const scopeLabel = datevExportScopeLabel(scope, rows.length)
    downloadXlsx(
      datevAssignmentExportFilename(selectedYear, scope, 'xlsx'),
      buildDatevAssignmentExportXlsx(rows, {
        year: selectedYear,
        scope,
        scopeLabel,
        runTitle: savedWorklist?.run.title,
      }),
    )
    setFeedback(`${rows.length} DATEV-Arbeitslistenpositionen als Excel exportiert.`)
  }

  const datevMetricCards = [
    { label: 'Kontobewegungen', value: matchPreview?.summary.total_bank_rows ?? 0 },
    { label: 'Belege im Export', value: savedWorklist?.run.receipt_row_count ?? 0 },
    { label: 'Vorschläge', value: matchPreview?.summary.matched_count ?? 0 },
    { label: 'Prüfen', value: matchPreview?.summary.review_count ?? 0 },
    { label: 'Fehlende Belege', value: matchPreview?.summary.missing_count ?? 0 },
    { label: 'Kein Beleg nötig', value: matchPreview?.summary.no_receipt_needed_count ?? 0 },
  ]

  return (
    <section className="flex flex-col gap-3">
      <section
        className="rounded-[var(--radius-card)] p-3"
        style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)' }}
      >
        <div className="flex flex-col lg:flex-row lg:items-start lg:justify-between gap-4">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <FileSpreadsheet size={16} style={{ color: 'var(--color-accent-text)' }} />
              <h2 className="text-base font-semibold" style={{ color: 'var(--color-text-primary)' }}>
                DATEV-Beleg-Matching
              </h2>
              <Pill tone={{ bg: 'var(--status-paused-bg)', color: 'var(--status-paused-fg)' }}>
                Arbeitsliste, keine Buchung
              </Pill>
            </div>
            <p className="text-xs mt-1 max-w-3xl" style={{ color: 'var(--color-text-secondary)', lineHeight: 1.45 }}>
              DATEV-Kontobewegungen und DATEV-Belege hochladen, automatisch matchen und als Arbeitsliste für die Kanzlei exportieren.
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              onClick={() => void handleLoadCurrentWorklist()}
              disabled={currentWorklistQuery.isFetching}
              style={{ ...iconButtonStyle, color: 'var(--color-accent-text)', opacity: currentWorklistQuery.isFetching ? 0.55 : 1 }}
            >
              {currentWorklistQuery.isFetching ? <RefreshCw size={14} className="animate-spin" /> : <Database size={14} />}
              Aktuelle Arbeitsliste laden
            </button>
            <button
              type="button"
              onClick={() => fileInputRef.current?.click()}
              style={iconButtonStyle}
            >
              <UploadCloud size={14} />
              DATEV-CSV wählen
            </button>
            <button
              type="button"
              disabled={!uploadComplete || isClassifyingFiles || previewMatches.isPending || saveWorklist.isPending}
              onClick={handleSaveWorklistRun}
              title={uploadComplete ? 'DATEV-Matching starten und Arbeitsliste speichern.' : 'Kontobewegungen und Belege als CSV auswählen.'}
              style={{
                ...iconButtonStyle,
                background: uploadComplete ? 'var(--color-accent-text)' : 'var(--color-surface)',
                color: uploadComplete ? 'var(--color-surface)' : 'var(--color-text-secondary)',
                opacity: uploadComplete && !isClassifyingFiles && !previewMatches.isPending && !saveWorklist.isPending ? 1 : 0.45,
                cursor: uploadComplete && !isClassifyingFiles && !previewMatches.isPending && !saveWorklist.isPending ? 'pointer' : 'not-allowed',
              }}
            >
              {saveWorklist.isPending || isClassifyingFiles ? <RefreshCw size={14} className="animate-spin" /> : <CheckCircle2 size={14} />}
              {isClassifyingFiles ? 'Lese...' : saveWorklist.isPending ? 'Matche...' : 'Matching starten'}
            </button>
            <button
              type="button"
              disabled={!uploadComplete || isClassifyingFiles || previewMatches.isPending || saveWorklist.isPending}
              onClick={handlePreviewMatches}
              title={uploadComplete ? 'DATEV-Dateien prüfen, ohne Arbeitsliste zu speichern.' : 'Kontobewegungen und Belege als CSV auswählen.'}
              style={{ ...iconButtonStyle, opacity: uploadComplete && !isClassifyingFiles && !previewMatches.isPending && !saveWorklist.isPending ? 1 : 0.45, cursor: uploadComplete && !isClassifyingFiles && !previewMatches.isPending && !saveWorklist.isPending ? 'pointer' : 'not-allowed' }}
            >
              {previewMatches.isPending ? <RefreshCw size={14} className="animate-spin" /> : <Search size={14} />}
              Nur prüfen
            </button>
          </div>
        </div>

        <input
          ref={fileInputRef}
          type="file"
          accept=".csv,text/csv"
          multiple
          hidden
          onChange={(event) => {
            const pickedFiles = Array.from(event.target.files ?? [])
            event.target.value = ''
            if (pickedFiles.length > 0) void handleFiles(pickedFiles)
          }}
        />

        <div
          role="button"
          tabIndex={0}
          onClick={() => fileInputRef.current?.click()}
          onKeyDown={(event) => {
            if (event.key === 'Enter' || event.key === ' ') fileInputRef.current?.click()
          }}
          onDragOver={(event) => {
            event.preventDefault()
            setIsDragging(true)
          }}
          onDragLeave={() => setIsDragging(false)}
          onDrop={handleDrop}
          className="mt-3 rounded-[var(--radius-card)] p-4"
          style={{
            border: `1px dashed ${isDragging ? 'var(--color-accent-text)' : 'var(--color-border)'}`,
            background: isDragging ? 'var(--color-surface-raised)' : 'var(--color-bg)',
            cursor: 'pointer',
          }}
        >
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            {(['bank', 'receipts'] as DatevAssignmentFileRole[]).map((role) => {
              const file = files[role]
              return (
                <div
                  key={role}
                  className="rounded-[var(--radius-card)] px-3 py-2"
                  style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)' }}
                >
                  <div className="flex items-center justify-between gap-3">
                    <div>
                      <div className="text-xs font-semibold" style={{ color: 'var(--color-text-primary)' }}>
                        {datevAssignmentFileRoleLabel[role]}
                      </div>
                      <div className="text-xs mt-1 truncate" style={{ color: file ? 'var(--status-active-fg)' : 'var(--color-text-muted)' }}>
                        {file ? file.name : 'CSV hier ablegen oder auswählen'}
                      </div>
                    </div>
                    {file ? (
                      <CheckCircle2 size={15} style={{ color: 'var(--status-active-fg)' }} />
                    ) : (
                      <UploadCloud size={15} style={{ color: 'var(--color-text-muted)' }} />
                    )}
                  </div>
                </div>
              )
            })}
          </div>
          <div className="text-xs mt-3" style={{ color: 'var(--color-text-muted)' }}>
            Ziehe beide DATEV-CSV-Dateien hier hinein: Kontobewegungen und Belegexport. Fynestra erkennt die Rolle automatisch.
          </div>
        </div>

        <div className="grid grid-cols-2 md:grid-cols-3 xl:grid-cols-6 gap-2 mt-3">
          {datevMetricCards.map((metric) => (
            <div
              key={metric.label}
              className="rounded-[var(--radius-card)] px-3 py-2"
              style={{ background: 'var(--color-bg)', border: '1px solid var(--color-border)' }}
            >
              <div className="text-lg font-semibold" style={{ color: 'var(--color-text-primary)' }}>
                {metric.value}
              </div>
              <div className="text-[11px]" style={{ color: 'var(--color-text-muted)' }}>
                {metric.label}
              </div>
            </div>
          ))}
        </div>

        {(feedback || matchError || uploadComplete || savedWorklist || currentWorklistQuery.isError) && (
          <div
            className="rounded-[var(--radius-card)] px-3 py-2 text-sm mt-3 flex items-center gap-2"
            style={{
              background: matchError || currentWorklistQuery.isError ? 'color-mix(in srgb, var(--color-danger) 10%, var(--color-surface))' : uploadComplete ? 'var(--status-active-bg)' : 'var(--color-surface-raised)',
              border: '1px solid var(--color-border)',
              color: matchError || currentWorklistQuery.isError ? 'var(--color-danger)' : uploadComplete ? 'var(--status-active-fg)' : 'var(--color-text-secondary)',
            }}
          >
            {matchError || currentWorklistQuery.isError ? <AlertCircle size={15} /> : uploadComplete ? <CheckCircle2 size={15} /> : <AlertCircle size={15} />}
            <span>
              {matchError ?? feedback ?? (currentWorklistQuery.isError ? 'Aktuelle DATEV-Arbeitsliste konnte nicht geladen werden.' : savedWorklist ? `Geladener Lauf ${savedWorklist.run.title || savedWorklist.run.id}` : 'Beide DATEV-Dateirollen erkannt.')}
            </span>
          </div>
        )}
      </section>

      <section className="grid grid-cols-1 gap-3">
        <div
          className="rounded-[var(--radius-card)] overflow-hidden"
          style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)' }}
        >
          <div className="flex flex-col gap-2 p-3 border-b" style={{ borderColor: 'var(--color-border)' }}>
            <div>
              <div className="text-sm font-semibold" style={{ color: 'var(--color-text-primary)' }}>
                Arbeitsliste
              </div>
              <div className="text-xs mt-0.5" style={{ color: 'var(--color-text-muted)' }}>
                Jahr {selectedYear} · {matchPreview ? `${matchPreview.summary.work_item_count} Positionen · ${visibleItems.length} sichtbar` : 'noch keine geprüfte Preview'}
              </div>
            </div>
            <div className="flex flex-wrap items-center gap-1.5">
              {datevAssignmentViewOrder.map((view) => {
                const active = activeView === view
                return (
                  <button
                    key={view}
                    type="button"
                    onClick={() => handleViewChange(view)}
                    style={{
                      ...iconButtonStyle,
                      minHeight: 30,
                      padding: '0 9px',
                      background: active ? 'var(--color-accent-text)' : 'var(--color-surface)',
                      color: active ? 'var(--color-surface)' : 'var(--color-text-secondary)',
                    }}
                  >
                    {DATEV_ASSIGNMENT_VIEWS[view].label} {viewCount(view)}
                  </button>
                )
              })}
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <label className="flex items-center gap-1.5 min-w-[220px] flex-1 max-w-md px-2 py-1.5 rounded-[var(--radius-control)]" style={{ border: '1px solid var(--color-border)', background: 'var(--color-bg)' }}>
                <Search size={14} style={{ color: 'var(--color-text-muted)' }} />
                <input
                  value={worklistQuery}
                  onChange={(event) => setWorklistQuery(event.target.value)}
                  placeholder="Suche Anbieter, Zweck, DATEV-Begriff"
                  className="w-full bg-transparent outline-none text-xs"
                  style={{ color: 'var(--color-text-primary)' }}
                />
              </label>
              <select
                value={worklistStatus}
                onChange={(event) => setWorklistStatus(event.target.value as DatevAssignmentStatus | 'all')}
                className="text-xs rounded-[var(--radius-control)] px-2 py-1.5"
                style={{ border: '1px solid var(--color-border)', background: 'var(--color-bg)', color: 'var(--color-text-primary)' }}
              >
                <option value="all">Alle Status</option>
                {statusFilterOptions.map((status) => (
                  <option key={status.id} value={status.id}>{status.label} ({statusCounts[status.id]})</option>
                ))}
              </select>
              <select
                value={worklistFocus}
                onChange={(event) => setWorklistFocus(event.target.value as DatevAssignmentWorklistFocus)}
                className="text-xs rounded-[var(--radius-control)] px-2 py-1.5"
                style={{ border: '1px solid var(--color-border)', background: 'var(--color-bg)', color: 'var(--color-text-primary)' }}
              >
                {Object.entries(DATEV_ASSIGNMENT_WORKLIST_FOCUS_LABELS).map(([focus, label]) => (
                  <option key={focus} value={focus}>{label}</option>
                ))}
              </select>
              <select
                value={worklistPaymentSource}
                onChange={(event) => setWorklistPaymentSource(event.target.value as DatevAssignmentPaymentSource | 'all')}
                className="text-xs rounded-[var(--radius-control)] px-2 py-1.5"
                style={{ border: '1px solid var(--color-border)', background: 'var(--color-bg)', color: 'var(--color-text-primary)' }}
                aria-label="Zahlungsquelle filtern"
              >
                {Object.entries(DATEV_ASSIGNMENT_PAYMENT_SOURCE_LABELS).map(([source, label]) => (
                  <option key={source} value={source}>{label}</option>
                ))}
              </select>
              <select
                value={worklistPageSize}
                onChange={(event) => setWorklistPageSize(Number(event.target.value))}
                className="text-xs rounded-[var(--radius-control)] px-2 py-1.5"
                style={{ border: '1px solid var(--color-border)', background: 'var(--color-bg)', color: 'var(--color-text-primary)' }}
              >
                {[25, 50, 100].map((size) => <option key={size} value={size}>{size}/Seite</option>)}
              </select>
              <button
                type="button"
                disabled={visibleItems.length === 0}
                onClick={() => void handleCopyDatevText(
                  buildDatevAssignmentWorklistClipboardText(visibleItems, {
                    title: `DATEV-Zuordnung ${selectedYear}`,
                    scopeLabel: `${visibleItems.length} sichtbare Positionen`,
                  }),
                  `${visibleItems.length} sichtbare DATEV-Positionen kopiert.`,
                )}
                title="Sichtbare Arbeitsliste als tab-getrennten Copy-Block kopieren"
                style={{
                  ...iconButtonStyle,
                  minHeight: 30,
                  padding: '0 8px',
                  opacity: visibleItems.length === 0 ? 0.45 : 1,
                  cursor: visibleItems.length === 0 ? 'not-allowed' : 'pointer',
                }}
              >
                <Copy size={13} />
                Sichtbare kopieren
              </button>
              <span className="text-xs ml-auto" style={{ color: 'var(--color-text-muted)' }}>
                {visibleItems.length} Treffer
              </span>
              <button
                type="button"
                disabled={visibleClusters.length === 0}
                onClick={() => {
                  setCollapsedClusters((current) => {
                    const next = new Set(current)
                    for (const cluster of visibleClusters) {
                      if (allVisibleClustersCollapsed) next.delete(cluster.vendor)
                      else next.add(cluster.vendor)
                    }
                    return next
                  })
                }}
                style={{
                  ...iconButtonStyle,
                  minHeight: 28,
                  padding: '0 8px',
                  fontSize: 12,
                  whiteSpace: 'nowrap',
                  opacity: visibleClusters.length === 0 ? 0.45 : 1,
                  cursor: visibleClusters.length === 0 ? 'not-allowed' : 'pointer',
                }}
              >
                {allVisibleClustersCollapsed
                  ? 'Alle aufklappen'
                  : 'Alle einklappen'}
              </button>
            </div>
          </div>
          <div className="overflow-x-auto">
            <table style={{ width: '100%', borderCollapse: 'collapse', minWidth: 980 }}>
              <thead>
                <tr style={{ background: 'var(--color-surface-raised)' }}>
                  <th style={{ width: 30, padding: '9px 8px', borderBottom: '1px solid var(--color-border)' }} />
                  {[
                    ['Status', 'status'],
                    ['Datum', 'booking_date'],
                    ['Anbieter', 'provider_name'],
                    ['Bankbetrag', 'bank_amount'],
                    ['Rechnung', 'receipt_amount'],
                    ['DATEV-Suche', 'datev_search_term'],
                    ['Feedback', 'confidence'],
                  ].map(([header, sortKey]) => (
                    <th
                      key={header}
                      style={{ padding: '9px 12px', textAlign: 'left', fontSize: 11, color: 'var(--color-text-muted)', borderBottom: '1px solid var(--color-border)' }}
                    >
                      <button
                        type="button"
                        onClick={() => handleWorklistSort(sortKey as DatevAssignmentWorklistSortKey)}
                        className="inline-flex items-center gap-1 uppercase"
                        style={{ color: 'inherit' }}
                      >
                        {header}
                        <ChevronsUpDown size={12} style={{ opacity: worklistSort.key === sortKey ? 1 : 0.45 }} />
                      </button>
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {visibleClusters.length > 0 ? (
                  visibleClusters.flatMap((cluster: DatevAssignmentVendorCluster) => {
                    const collapsed = collapsedClusters.has(cluster.vendor)
                    const allDone = cluster.items.length > 0 && cluster.items.every((item) => datevItemDone(item, doneState))
                    const clusterRows = [
                      <tr key={`cluster-${cluster.vendor}`}>
                        <td colSpan={8} style={{ padding: 0, borderBottom: '1px solid #e6e9ee', background: allDone ? '#e6f5e9' : 'transparent' }}>
                          <button
                            type="button"
                            onClick={() => toggleCluster(cluster.vendor)}
                            style={{
                              width: '100%',
                              display: 'flex',
                              alignItems: 'baseline',
                              gap: 10,
                              padding: '6px 8px',
                              cursor: 'pointer',
                              background: 'transparent',
                              border: 0,
                              color: 'var(--color-text-primary)',
                              textAlign: 'left',
                            }}
                          >
                            <span style={{ fontSize: 9, color: '#9aa1ad', display: 'inline-block', width: 9 }}>
                              {collapsed ? '▶' : '▼'}
                            </span>
                            <span style={{ fontWeight: 600, fontSize: 13 }}>
                              {cluster.vendor}{allDone && <span style={{ color: '#1a7f37' }}> ✓</span>}
                            </span>
                            <span style={{ fontSize: 11.5, color: '#6b7280', marginLeft: 'auto', whiteSpace: 'nowrap' }}>
                              {cluster.items.length} Pos. · {formatDatevAssignmentAmount(cluster.summe)} ·{' '}
                              <Pill tone={datevStatusTone(cluster.worstStatus)}>
                                {statusLabels[cluster.worstStatus] ?? cluster.worstStatus}
                              </Pill>
                            </span>
                          </button>
                        </td>
                      </tr>,
                    ]
                    if (collapsed) return clusterRows
                    return clusterRows.concat(cluster.items.map((item) => {
                      const persistedItem = persistedItemsByBankKey[item.bank_row_key]
                      const draft = persistedItem ? feedbackDraftFor(persistedItem) : null
                      const tag = datevPaymentTag(item)
                      const tagStyles: Record<NonNullable<ReturnType<typeof datevPaymentTag>>, { bg: string; color: string; label: string }> = {
                        paypal: { bg: '#e8f0fb', color: '#003087', label: 'PayPal' },
                        kreditkarte: { bg: '#fff3e0', color: '#b26a00', label: 'Kreditkarte' },
                        stripe: { bg: '#f3e8ff', color: '#6b21a8', label: 'Stripe' },
                      }
                      const chipState = chipStates[item.bank_row_key] ?? 'neutral'
                      // Statusseitig erledigt: die Checkbox zeigt es an, laesst sich aber nicht
                      // enthaken - `toggleDone` schreibt nur den localStorage-Haken, der Status
                      // bliebe erledigt und der Klick waere wirkungslos.
                      const statusDone = isDatevAssignmentStatusDone(item.status)
                      const itemDone = datevItemDone(item, doneState)
                      return (
                        <tr key={item.bank_row_key} style={{ background: itemDone ? '#f3faf4' : 'transparent' }}>
                          <td style={{ width: 30, padding: '10px 8px', borderBottom: '1px solid var(--color-border)', verticalAlign: 'top' }}>
                            <input
                              type="checkbox"
                              checked={itemDone}
                              disabled={statusDone}
                              onChange={() => toggleDone(item.bank_row_key)}
                              style={{ accentColor: '#1a7f37', width: 16, height: 16, cursor: statusDone ? 'default' : 'pointer' }}
                              aria-label={`DATEV-Zeile ${item.bank_row_no} erledigt`}
                              title={statusDone ? `Status "${statusLabels[item.status] ?? item.status}" - nichts mehr abzuhaken` : undefined}
                            />
                          </td>
                          <td style={{ padding: '10px 12px', borderBottom: '1px solid var(--color-border)', verticalAlign: 'top' }}>
                            <Pill tone={datevStatusTone(item.status)}>
                              {statusLabels[item.status] ?? item.status}
                            </Pill>
                            <div className="text-[11px] mt-1" style={{ color: 'var(--color-text-muted)' }}>
                              {item.confidence}% · Zeile {item.bank_row_no}
                            </div>
                          </td>
                          <td style={{ padding: '10px 12px', borderBottom: '1px solid var(--color-border)', color: 'var(--color-text-secondary)', verticalAlign: 'top' }}>
                            {formatDatevAssignmentDate(item.booking_date)}
                          </td>
                          <td style={{ padding: '10px 12px', borderBottom: '1px solid var(--color-border)', verticalAlign: 'top' }}>
                            <div className="font-semibold truncate" style={{ color: 'var(--color-text-primary)', maxWidth: 230 }}>
                              {item.provider_name || item.counterparty || 'Unbekannt'}
                              {tag && (
                                <span
                                  style={{
                                    display: 'inline-block',
                                    fontSize: 9.5,
                                    padding: '1px 5px',
                                    borderRadius: 4,
                                    fontWeight: 600,
                                    whiteSpace: 'nowrap',
                                    background: tagStyles[tag].bg,
                                    color: tagStyles[tag].color,
                                    marginLeft: 5,
                                  }}
                                >
                                  {tagStyles[tag].label}
                                </span>
                              )}
                            </div>
                            <div className="text-xs truncate mt-1" style={{ color: 'var(--color-text-muted)', maxWidth: 280 }}>
                              {item.purpose || 'Kein Verwendungszweck'}
                            </div>
                            {item.status === 'fehlt' && (
                              <a
                                href={datevGmailSearchUrl(item)}
                                target="_blank"
                                rel="noreferrer"
                                style={{
                                  display: 'inline-block',
                                  fontSize: 10.5,
                                  color: '#1a56c4',
                                  textDecoration: 'none',
                                  marginTop: 4,
                                  whiteSpace: 'nowrap',
                                  padding: '2px 7px',
                                  border: '1px solid #1a56c4',
                                  borderRadius: 5,
                                }}
                              >
                                ✉ Gmail durchsuchen
                              </a>
                            )}
                          </td>
                          <td style={{ padding: '10px 12px', borderBottom: '1px solid var(--color-border)', color: (item.bank_amount ?? 0) >= 0 ? '#1a7f37' : '#c0392b', verticalAlign: 'top', whiteSpace: 'nowrap' }}>
                            {formatDatevAssignmentAmount(item.bank_amount)}
                          </td>
                          <td style={{ padding: '10px 12px', borderBottom: '1px solid var(--color-border)', color: 'var(--color-text-secondary)', verticalAlign: 'top', whiteSpace: 'nowrap' }}>
                            {formatDatevAssignmentAmount(item.receipt_amount)}
                            {item.amount_delta !== null && (
                              <div className="text-[11px] mt-1" style={{ color: 'var(--color-text-muted)' }}>
                                Delta {formatDatevAssignmentAmount(item.amount_delta)}
                              </div>
                            )}
                          </td>
                          <td style={{ padding: '10px 12px', borderBottom: '1px solid var(--color-border)', color: 'var(--color-text-primary)', verticalAlign: 'top' }}>
                            <div className="flex items-center gap-1.5">
                              {item.datev_search_term ? (
                                <button
                                  type="button"
                                  onClick={() => cycleChip(item.bank_row_key)}
                                  title="Klick: stimmt (grün) → falsch (rot) → neutral"
                                  style={{
                                    fontFamily: 'ui-monospace, monospace',
                                    fontWeight: 600,
                                    fontSize: 12.5,
                                    padding: '3px 10px',
                                    borderRadius: 6,
                                    cursor: 'pointer',
                                    border: chipState === 'ok' ? '1px solid #1a7f37' : chipState === 'bad' ? '1px solid #c0392b' : '1px solid #e6e9ee',
                                    background: chipState === 'ok' ? '#eaf4ec' : chipState === 'bad' ? '#fbeceb' : '#fff',
                                    color: chipState === 'ok' ? '#1a7f37' : chipState === 'bad' ? '#c0392b' : 'var(--color-text-primary)',
                                    textDecoration: chipState === 'bad' ? 'line-through' : 'none',
                                  }}
                                >
                                  {item.datev_search_term}
                                </button>
                              ) : (
                                <span style={{ fontSize: 11, color: '#9aa1ad', fontStyle: 'italic' }}>
                                  keine Nr - Beleg suchen
                                </span>
                              )}
                              {item.datev_search_term && (
                                <button
                                  type="button"
                                  onClick={() => void handleCopyDatevText(item.datev_search_term, 'DATEV-Suchbegriff kopiert.')}
                                  title="DATEV-Suchbegriff kopieren"
                                  aria-label="DATEV-Suchbegriff kopieren"
                                  style={{ ...iconButtonStyle, minHeight: 24, width: 26, padding: 0 }}
                                >
                                  <Copy size={12} />
                                </button>
                              )}
                            </div>
                            {item.receipt_row_no && (
                              <div className="text-[11px] mt-1" style={{ color: 'var(--color-text-muted)' }}>
                                Belegzeile {item.receipt_row_no}
                              </div>
                            )}
                          </td>
                          <td style={{ padding: '10px 12px', borderBottom: '1px solid var(--color-border)', color: 'var(--color-text-secondary)', verticalAlign: 'top' }}>
                            <div className="text-xs" style={{ maxWidth: 260, lineHeight: 1.35 }}>{item.note}</div>
                            {item.reasons.length > 0 && (
                              <div className="text-[11px] mt-1" style={{ color: 'var(--color-text-muted)' }}>
                                {item.reasons.join(' · ')}
                              </div>
                            )}
                            <button
                              type="button"
                              onClick={() => void handleCopyDatevText(
                                buildDatevAssignmentItemClipboardText(item),
                                `DATEV-Position Zeile ${item.bank_row_no} kopiert.`,
                              )}
                              title="Arbeitsposition für manuelle DATEV-Klärung kopieren"
                              style={{ ...iconButtonStyle, minHeight: 24, padding: '0 7px', fontSize: 11, marginTop: 6 }}
                            >
                              <Copy size={12} />
                              Position kopieren
                            </button>
                            {persistedItem && draft ? (
                              <div className="flex flex-col gap-1.5 mt-2" style={{ maxWidth: 280 }}>
                                <select
                                  value={draft.feedback_status}
                                  onChange={(event) => updateFeedbackDraft(persistedItem, { feedback_status: event.target.value as DocumentDatevAssignmentFeedbackStatus })}
                                  className="text-[11px] rounded-[var(--radius-control)] px-2 py-1"
                                  style={{ border: '1px solid var(--color-border)', background: 'var(--color-bg)', color: 'var(--color-text-primary)' }}
                                >
                                  {Object.entries(datevAssignmentFeedbackLabels).map(([status, label]) => (
                                    <option key={status} value={status}>{label}</option>
                                  ))}
                                </select>
                                <input
                                  value={draft.corrected_invoice_number}
                                  onChange={(event) => updateFeedbackDraft(persistedItem, { corrected_invoice_number: event.target.value })}
                                  placeholder="korr. Belegnummer"
                                  className="text-[11px] rounded-[var(--radius-control)] px-2 py-1"
                                  style={{ border: '1px solid var(--color-border)', background: 'var(--color-bg)', color: 'var(--color-text-primary)' }}
                                />
                                <input
                                  value={draft.note}
                                  onChange={(event) => updateFeedbackDraft(persistedItem, { note: event.target.value })}
                                  placeholder="Notiz"
                                  className="text-[11px] rounded-[var(--radius-control)] px-2 py-1"
                                  style={{ border: '1px solid var(--color-border)', background: 'var(--color-bg)', color: 'var(--color-text-primary)' }}
                                />
                                <button
                                  type="button"
                                  disabled={updateFeedback.isPending}
                                  onClick={() => handleSaveFeedback(persistedItem)}
                                  style={{ ...iconButtonStyle, minHeight: 26, padding: '0 8px', fontSize: 11, justifyContent: 'center', opacity: updateFeedback.isPending ? 0.55 : 1 }}
                                >
                                  {updateFeedback.isPending ? <RefreshCw size={12} className="animate-spin" /> : <Save size={12} />}
                                  Feedback speichern
                                </button>
                              </div>
                            ) : (
                              <div className="text-[11px] mt-2" style={{ color: 'var(--color-text-muted)' }}>
                                {isCurrentDatevWorklist
                                  ? 'Aktuelle importierte Arbeitsliste: kopieren und prüfen, ohne FYNESTRA-Feedback zu speichern.'
                                  : 'Preview: zum Feedback zuerst speichern.'}
                              </div>
                            )}
                          </td>
                        </tr>
                      )
                    }))
                  })
                ) : (
                  <tr>
                    <td colSpan={8} style={{ padding: '34px 12px', textAlign: 'center', color: 'var(--color-text-muted)' }}>
                      <div className="font-semibold mb-1" style={{ color: 'var(--color-text-secondary)' }}>
                        {matchPreview ? 'Keine Positionen in dieser Ansicht' : 'Noch keine DATEV-Arbeitsliste'}
                      </div>
                      <div className="text-xs">
                        {matchPreview
                          ? 'Wechsle die Statusansicht oder prüfe die hochgeladenen DATEV-Dateien.'
                          : 'Wähle DATEV-Kontobewegungen und DATEV-Belege aus und starte die Arbeitslisten-Prüfung.'}
                      </div>
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
          {matchPreview && (
            <div className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 border-t" style={{ borderColor: 'var(--color-border)' }}>
              <span className="text-xs" style={{ color: 'var(--color-text-muted)' }}>
                {visibleItems.length === 0
                  ? '0 Positionen'
                  : `${safeWorklistPage * worklistPageSize + 1}-${Math.min((safeWorklistPage + 1) * worklistPageSize, visibleItems.length)} von ${visibleItems.length}`}
              </span>
              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  disabled={safeWorklistPage === 0}
                  onClick={() => setWorklistPage((current) => Math.max(0, current - 1))}
                  style={{ ...iconButtonStyle, minHeight: 28, padding: '0 8px', opacity: safeWorklistPage === 0 ? 0.45 : 1 }}
                >
                  <ChevronLeft size={14} />
                  Zurück
                </button>
                <span className="text-xs px-2" style={{ color: 'var(--color-text-secondary)' }}>
                  Seite {safeWorklistPage + 1}/{worklistPageCount}
                </span>
                <button
                  type="button"
                  disabled={safeWorklistPage >= worklistPageCount - 1}
                  onClick={() => setWorklistPage((current) => Math.min(worklistPageCount - 1, current + 1))}
                  style={{ ...iconButtonStyle, minHeight: 28, padding: '0 8px', opacity: safeWorklistPage >= worklistPageCount - 1 ? 0.45 : 1 }}
                >
                  Weiter
                  <ChevronRight size={14} />
                </button>
              </div>
            </div>
          )}
        </div>

        <div className="flex flex-col gap-3">
          <section
            className="rounded-[var(--radius-card)] p-3"
            style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)' }}
          >
            <div className="flex items-center justify-between gap-2">
              <div className="text-sm font-semibold" style={{ color: 'var(--color-text-primary)' }}>
                Gespeicherte Arbeitslisten
              </div>
              {savedRunsQuery.isFetching && (
                <RefreshCw size={13} className="animate-spin" style={{ color: 'var(--color-text-muted)' }} />
              )}
            </div>
            <div className="flex flex-col gap-1.5 mt-3">
              {(savedRunsQuery.data?.runs ?? []).filter((run) => run.work_item_count > 0).slice(0, 5).map((run) => {
                const active = savedWorklist?.run.id === run.id
                return (
                  <button
                    key={run.id}
                    type="button"
                    onClick={() => void handleLoadSavedWorklist(run.id)}
                    disabled={loadWorklist.isPending}
                    style={{
                      ...iconButtonStyle,
                      minHeight: 34,
                      padding: '6px 8px',
                      alignItems: 'flex-start',
                      justifyContent: 'space-between',
                      background: active ? 'var(--color-surface-raised)' : 'var(--color-bg)',
                      opacity: loadWorklist.isPending ? 0.6 : 1,
                    }}
                  >
                    <span className="flex flex-col items-start min-w-0">
                      <span className="text-xs font-semibold truncate" style={{ color: 'var(--color-text-primary)', maxWidth: 220 }}>
                        {run.title || 'DATEV-Arbeitsliste'}
                      </span>
                      <span className="text-[11px]" style={{ color: 'var(--color-text-muted)' }}>
                        {formatDatevAssignmentDate(run.created_at.slice(0, 10))} · {run.work_item_count} Positionen · {run.feedback_count} Feedback
                      </span>
                    </span>
                    <FileSpreadsheet size={13} style={{ color: 'var(--color-text-muted)', flexShrink: 0 }} />
                  </button>
                )
              })}
              {!savedRunsQuery.isFetching && (savedRunsQuery.data?.runs ?? []).filter((run) => run.work_item_count > 0).length === 0 && (
                <div className="text-xs" style={{ color: 'var(--color-text-muted)', lineHeight: 1.4 }}>
                  Noch keine gespeicherte DATEV-Arbeitsliste.
                </div>
              )}
              {savedRunsQuery.isError && (
                <div className="text-xs" style={{ color: 'var(--color-danger)', lineHeight: 1.4 }}>
                  Gespeicherte Arbeitslisten konnten nicht geladen werden.
                </div>
              )}
            </div>
          </section>

          <section
            className="rounded-[var(--radius-card)] p-3"
            style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)' }}
          >
            <div className="text-sm font-semibold" style={{ color: 'var(--color-text-primary)' }}>
              Statusmodell
            </div>
            <div className="flex flex-col gap-2 mt-3">
              {activeStatuses.map((status) => (
                <div key={status.id} className="flex items-start gap-2">
                  <Pill tone={{ bg: 'var(--color-surface-raised)', color: 'var(--color-text-secondary)' }}>
                    {status.label}
                  </Pill>
                  <span className="text-xs" style={{ color: 'var(--color-text-muted)', lineHeight: 1.35 }}>
                    {status.userMeaning}
                  </span>
                </div>
              ))}
            </div>
          </section>

          <section
            className="rounded-[var(--radius-card)] p-3"
            style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)' }}
          >
            <div className="flex items-center gap-2">
              <Download size={15} style={{ color: 'var(--color-text-muted)' }} />
              <div className="text-sm font-semibold" style={{ color: 'var(--color-text-primary)' }}>
                Export-Ziel
              </div>
            </div>
            <p className="text-xs mt-2" style={{ color: 'var(--color-text-secondary)', lineHeight: 1.45 }}>
              {datevAssignmentExportPurpose()}
            </p>
            <div className="flex flex-wrap gap-1.5 mt-3">
              {DATEV_ASSIGNMENT_EXPORT_COLUMNS.slice(0, 8).map((column) => (
                <Pill key={column} tone={{ bg: 'var(--color-surface-raised)', color: 'var(--color-text-muted)' }}>
                  {column}
                </Pill>
              ))}
            </div>
            <div className="grid grid-cols-2 gap-1.5 mt-3">
              <button
                type="button"
                disabled={visibleItems.length === 0}
                onClick={() => handleDatevAssignmentCsvExport('visible')}
                title="Aktuell sichtbare DATEV-Arbeitsliste als CSV exportieren"
                style={{ ...iconButtonStyle, minHeight: 30, padding: '0 8px', justifyContent: 'center', opacity: visibleItems.length === 0 ? 0.45 : 1 }}
              >
                <Download size={13} />
                Sichtbar CSV
              </button>
              <button
                type="button"
                disabled={visibleItems.length === 0}
                onClick={() => handleDatevAssignmentXlsxExport('visible')}
                title="Aktuell sichtbare DATEV-Arbeitsliste als Excel exportieren"
                style={{ ...iconButtonStyle, minHeight: 30, padding: '0 8px', justifyContent: 'center', opacity: visibleItems.length === 0 ? 0.45 : 1 }}
              >
                <FileSpreadsheet size={13} />
                Sichtbar Excel
              </button>
              <button
                type="button"
                disabled={(matchPreview?.items.length ?? 0) === 0}
                onClick={() => handleDatevAssignmentCsvExport('all')}
                title="Gesamte DATEV-Arbeitsliste als CSV exportieren"
                style={{ ...iconButtonStyle, minHeight: 30, padding: '0 8px', justifyContent: 'center', opacity: (matchPreview?.items.length ?? 0) === 0 ? 0.45 : 1 }}
              >
                <Download size={13} />
                Gesamt CSV
              </button>
              <button
                type="button"
                disabled={(matchPreview?.items.length ?? 0) === 0}
                onClick={() => handleDatevAssignmentXlsxExport('all')}
                title="Gesamte DATEV-Arbeitsliste als Excel exportieren"
                style={{ ...iconButtonStyle, minHeight: 30, padding: '0 8px', justifyContent: 'center', opacity: (matchPreview?.items.length ?? 0) === 0 ? 0.45 : 1 }}
              >
                <FileSpreadsheet size={13} />
                Gesamt Excel
              </button>
            </div>
          </section>

          <section
            className="rounded-[var(--radius-card)] p-3"
            style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)' }}
          >
            <div className="text-sm font-semibold" style={{ color: 'var(--color-text-primary)' }}>
              Preview-Prüfung
            </div>
            <div className="text-xs mt-2" style={{ color: 'var(--color-text-muted)', lineHeight: 1.45 }}>
              {matchPreview
                ? `${matchPreview.summary.matched_count} Vorschläge · ${matchPreview.summary.review_count} Prüffälle · ${matchPreview.summary.missing_count} fehlende Belege · ${matchPreview.summary.no_receipt_needed_count} ohne Belegpflicht.`
                : 'Noch nicht geprüft. Die Preview erzeugt nur Arbeitslisten-Vorschläge und schreibt keine Buchungen, Belege oder Steuer-Kennziffern.'}
            </div>
            {matchPreview && (
              <div className="text-[11px] mt-2" style={{ color: 'var(--color-text-muted)', lineHeight: 1.4 }}>
                {matchPreview.note}
              </div>
            )}
          </section>
        </div>
      </section>
    </section>
  )
}

export default function DocumentsPage() {
  const { selectedYear, setYear } = useAppStore()
  const navigate = useNavigate()
  const { data: companyProfileData } = useCompanyProfileQuery()
  const fyrstFileInputRef = useRef<HTMLInputElement | null>(null)
  const receiptFileInputRef = useRef<HTMLInputElement | null>(null)
  const receiptDirectoryInputRef = useRef<HTMLInputElement | null>(null)
  const [filters, setFilters] = useState<DocumentFilters>(() => defaultDocumentFilters(selectedYear))
  const [sort, setSort] = useState<DocumentSort>({ key: 'date', direction: 'desc' })
  const [pageSize, setPageSize] = useState(25)
  const [page, setPage] = useState(0)
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set())
  const [detailsExpandedByDefault, setDetailsExpandedByDefault] = useState(true)
  const [rowDetailOverrides, setRowDetailOverrides] = useState<DocumentRowDetailOverrides>({})
  const [fyrstDraft, setFyrstDraft] = useState<DocumentFyrstImportDraftResponse | null>(null)
  const [fyrstError, setFyrstError] = useState<string | null>(null)
  const [fyrstFeedback, setFyrstFeedback] = useState<string | null>(null)
  const [fyrstDragging, setFyrstDragging] = useState(false)
  const [importFocusIds, setImportFocusIds] = useState<Set<string>>(new Set())
  const [lastImportedSource, setLastImportedSource] = useState<string | null>(null)
  const [worklistFocusLabel, setWorklistFocusLabel] = useState<string | null>(null)
  const [showImportFocusOnly, setShowImportFocusOnly] = useState(false)
  const [receiptPackageFeedback, setReceiptPackageFeedback] = useState<string | null>(null)
  const [receiptPackageError, setReceiptPackageError] = useState<string | null>(null)
  const [isExportingReceiptPackage, setIsExportingReceiptPackage] = useState(false)
  const [handoffCopyState, setHandoffCopyState] = useState<'idle' | 'success' | 'error'>('idle')
  const [receiptInboxDragging, setReceiptInboxDragging] = useState(false)
  const [receiptInboxDocumentType, setReceiptInboxDocumentType] = useState<ReceiptInboxUploadType>('')
  const [receiptInboxResult, setReceiptInboxResult] = useState<ReceiptInboxPanelResult | null>(null)
  const [receiptInboxError, setReceiptInboxError] = useState<string | null>(null)
  const [receiptInboxFeedback, setReceiptInboxFeedback] = useState<string | null>(null)
  const [sourceActionFeedback, setSourceActionFeedback] = useState<string | null>(null)
  const [sourceActionError, setSourceActionError] = useState<string | null>(null)
  const [sourceActionBusy, setSourceActionBusy] = useState<string | null>(null)
  const [sourceConnectionTestOverrides, setSourceConnectionTestOverrides] = useState<Record<string, SourceConnectionTestOverride>>({})
  const [isRefreshingSources, setIsRefreshingSources] = useState(false)
  const [showSourcesShelf, setShowSourcesShelf] = useState(false)
  const [openFyrstPickerAfterImportMount, setOpenFyrstPickerAfterImportMount] = useState(false)
  const [openReceiptPickerAfterUploadMount, setOpenReceiptPickerAfterUploadMount] = useState(false)
  const [autoSourceSearchBookingId, setAutoSourceSearchBookingId] = useState<string | null>(null)
  const [matchingRunFeedback, setMatchingRunFeedback] = useState<string | null>(null)
  const [matchingRunError, setMatchingRunError] = useState<string | null>(null)
  const [matchingBulkAction, setMatchingBulkAction] = useState<'confirm' | 'link' | null>(null)
  const [activeTab, setActiveTab] = useState<DocumentsTab>('datev')
  const [focusedBookingId, setFocusedBookingId] = useState<string | null>(null)
  const receiptUploadDefaultAppliedRef = useRef(false)

  const { data: bookings = [], isLoading, isError, isPlaceholderData } = useBookingsQuery({ year: selectedYear })
  const { data: bookingYears } = useBookingYearsQuery()
  const { data: uploadStatus } = useDocumentUploadStatusQuery()
  const { data: sourceSyncStatus } = useDocumentSourceSyncStatusQuery(selectedYear)
  const { data: integrations = [] } = useIntegrationsQuery()
  const testIntegration = useTestIntegration()
  const syncDocumentSource = useSyncDocumentSource()
  const createReceipt = useCreateReceipt()
  const linkReceiptToBooking = useLinkReceiptToBooking()
  const reviewBookingMatch = useReviewBookingMatchSuggestion()
  const runDocumentMatching = useRunDocumentMatching()
  const createFyrstDraft = useCreateDocumentFyrstCsvDraft()
  const commitFyrstDraft = useCommitDocumentFyrstCsvDraft()
  const uploadReceiptInbox = useUploadDocumentReceiptInbox()
  const scanDriveInbox = useScanDocumentGoogleDriveInbox()
  const isBusy = isLoading || isPlaceholderData
  const yearOptions = useMemo(() => {
    const years = new Set(bookingYears?.years ?? [])
    years.add(bookingYears?.fallback_year ?? selectedYear)
    return Array.from(years).sort((a, b) => b - a)
  }, [bookingYears, selectedYear])
  const uploadStatusBySource = useMemo(() => {
    const bySource = new Map<DocumentUploadStatusItem['source'], DocumentUploadStatusItem>()
    for (const item of uploadStatus?.sources ?? []) bySource.set(item.source, item)
    return bySource
  }, [uploadStatus])
  const fyrstUploadStatus = uploadStatusBySource.get('fyrst_csv') ?? null
  const receiptInboxUploadStatus = uploadStatusBySource.get('receipt_inbox') ?? null
  const driveInboxUploadStatus = uploadStatusBySource.get('google_drive_import') ?? null
  const receiptUploadDefaultType = useMemo<ReceiptInboxUploadType | null>(() => {
    const value = integrationFieldValue(integrations, 'receipt_upload', 'default_document_type')
    if (value == null) return null
    const normalized = value.trim().toLowerCase()
    return isReceiptInboxUploadType(normalized) ? normalized : null
  }, [integrations])

  useEffect(() => {
    if (!yearOptions.length) return
    if (!yearOptions.includes(selectedYear)) setYear(yearOptions[0])
  }, [selectedYear, setYear, yearOptions])

  useEffect(() => {
    const input = receiptDirectoryInputRef.current
    if (!input) return
    input.setAttribute('webkitdirectory', '')
    input.setAttribute('directory', '')
  }, [])

  useEffect(() => {
    if (receiptUploadDefaultAppliedRef.current || receiptUploadDefaultType == null) return
    receiptUploadDefaultAppliedRef.current = true
    setReceiptInboxDocumentType(receiptUploadDefaultType)
  }, [receiptUploadDefaultType])

  useEffect(() => {
    setFilters(defaultDocumentFilters(selectedYear))
    setPage(0)
    setSelectedIds(new Set())
    setFyrstDraft(null)
    setFyrstError(null)
    setFyrstFeedback(null)
    setImportFocusIds(new Set())
    setLastImportedSource(null)
    setWorklistFocusLabel(null)
    setShowImportFocusOnly(false)
    setReceiptPackageFeedback(null)
    setReceiptPackageError(null)
    setIsExportingReceiptPackage(false)
    setReceiptInboxDragging(false)
    receiptUploadDefaultAppliedRef.current = receiptUploadDefaultType != null
    setReceiptInboxDocumentType(receiptUploadDefaultType ?? '')
    setReceiptInboxResult(null)
    setReceiptInboxError(null)
    setReceiptInboxFeedback(null)
    setSourceActionFeedback(null)
    setSourceActionError(null)
    setSourceActionBusy(null)
    setSourceConnectionTestOverrides({})
    setIsRefreshingSources(false)
    setShowSourcesShelf(false)
    setOpenFyrstPickerAfterImportMount(false)
    setOpenReceiptPickerAfterUploadMount(false)
    setAutoSourceSearchBookingId(null)
    setMatchingRunFeedback(null)
    setMatchingRunError(null)
    setMatchingBulkAction(null)
    setFocusedBookingId(null)
  }, [selectedYear])

  const activeBookings = isPlaceholderData ? [] : bookings
  const periodRange = useMemo(() => documentPeriodRange(filters.period), [filters.period])
  const periodBookings = useMemo(
    () => activeBookings.filter((booking) => bookingInDocumentPeriod(booking, filters.period)),
    [activeBookings, filters.period],
  )
  const periodLabel = filters.period.mode === 'custom'
    ? `Zeitraum ${periodRange.label}`
    : periodRange.label
  const summary = useMemo(() => summarizeBookings(periodBookings), [periodBookings])
  const sources = useMemo(() => summarizeSources(periodBookings), [periodBookings])
  const sourceReadiness = useMemo(
    () => buildDocumentSourceReadiness(activeBookings, integrations, selectedYear, sourceSyncStatus?.sources ?? []).map((source) => {
      const override = sourceConnectionTestOverrides[source.id]
      if (!override) return source
      const status: DocumentSourceStatus = override.ok
        ? source.status === 'connection_error' ? 'configured_no_import' : source.status
        : 'connection_error'
      return {
        ...source,
        status,
        testedOk: override.ok,
        testedError: !override.ok,
        lastTestedAt: override.testedAt,
        lastMessage: override.message,
        coverage: override.ok ? source.coverage : override.message,
      }
    }),
    [activeBookings, integrations, selectedYear, sourceConnectionTestOverrides, sourceSyncStatus],
  )
  const filtered = useMemo(() => filterBookings(activeBookings, filters), [activeBookings, filters])
  const focusedRows = useMemo(() => filterBookingsByIds(filtered, importFocusIds), [filtered, importFocusIds])
  const visibleRows = showImportFocusOnly ? focusedRows : filtered
  const sorted = useMemo(() => sortBookings(visibleRows, sort), [visibleRows, sort])
  const pageResult = useMemo(() => paginateBookings(sorted, page, pageSize), [sorted, page, pageSize])
  const filterValues = useMemo<Record<string, string>>(() => ({
    search: filters.search,
    status: filters.status,
    source: filters.source,
    reconciliation: filters.reconciliation,
    matchingReview: filters.matchingReview,
    documentType: filters.documentType,
    usageCategory: filters.usageCategory,
  }), [filters])
  const selectedRows = useMemo(
    () => activeBookings.filter((booking) => selectedIds.has(booking.id)),
    [activeBookings, selectedIds],
  )
  const visibleSelectedRows = useMemo(
    () => sorted.filter((booking) => selectedIds.has(booking.id)),
    [selectedIds, sorted],
  )
  const selectedOnPageCount = useMemo(
    () => pageResult.items.filter((booking) => selectedIds.has(booking.id)).length,
    [pageResult.items, selectedIds],
  )
  const matchingBulkScopeRows = useMemo(
    () => matchingBulkScopeBookings(sorted, selectedIds),
    [sorted, selectedIds],
  )
  const matchingBulkPlan = useMemo(
    () => matchingReviewBulkPlan(matchingBulkScopeRows),
    [matchingBulkScopeRows],
  )
  const hiddenSelectedCount = Math.max(0, selectedIds.size - matchingBulkScopeRows.length)
  const matchingBulkScopeLabel = selectedIds.size > 0
    ? `${matchingBulkScopeRows.length} sichtbare Auswahl${hiddenSelectedCount > 0 ? `, ${hiddenSelectedCount} ausgeblendet` : ''}`
    : `${sorted.length} im aktuellen Filter`
  const matchingBulkBusy = matchingBulkAction !== null || reviewBookingMatch.isPending || linkReceiptToBooking.isPending
  const exportRows = selectedRows.length > 0 ? selectedRows : sorted
  const exportSummary = useMemo(() => summarizeBookings(exportRows), [exportRows])
  const focusedSummary = useMemo(() => summarizeBookings(focusedRows), [focusedRows])
  const hasActivePeriodFilter = filters.period.mode !== 'year'
  const hasActiveFilters = Boolean(
    filters.search.trim()
    || filters.status
    || filters.source
    || filters.reconciliation
    || filters.matchingReview
    || filters.documentType
    || filters.usageCategory
    || hasActivePeriodFilter
    || showImportFocusOnly,
  )
  const exportScope: AdvisorEvidenceScope = selectedRows.length > 0
    ? 'selected'
    : hasActiveFilters
      ? 'filtered'
      : 'year'
  const exportScopeLabel = selectedRows.length > 0
    ? `${selectedRows.length} ausgewählte Kontobewegungen`
    : showImportFocusOnly
      ? `${sorted.length} ${worklistFocusLabel ? worklistFocusLabel.toLowerCase() : 'neu importierte Kontobewegungen'}`
    : hasActiveFilters
      ? `${sorted.length} gefilterte Kontobewegungen in ${periodLabel}`
      : `${sorted.length} Kontobewegungen in ${periodLabel}`
  const exportSelectionHint = selectedRows.length > 0 && visibleSelectedRows.length !== selectedRows.length
    ? `${selectedRows.length} ausgewählt, davon ${visibleSelectedRows.length} im aktuellen Filter sichtbar`
    : selectionScopeHint(selectedRows.length, selectedOnPageCount)
  const firstOpenBooking = useMemo(
    () => sorted.find((booking) => booking.status === 'unmatched' || (bookingHasExpense(booking) && !booking.receipt_id)) ?? sorted[0] ?? null,
    [sorted],
  )
  const focusedBooking = focusedBookingForDetail(sorted, bookings, focusedBookingId)
  const selectedDetailBooking = focusedBooking
  const selectedDetailReconciliation = selectedDetailBooking ? bookingAmountReconciliation(selectedDetailBooking) : null
  const compactSourceOrder: DocumentSourceReadiness['id'][] = ['fyrst_csv', 'paypal', 'stripe', 'google_drive']
  const compactSources = compactSourceOrder
    .map((sourceId) => sourceReadiness.find((source) => source.id === sourceId))
    .filter((source): source is DocumentSourceReadiness => Boolean(source))

  useEffect(() => {
    setSelectedIds((prev) => {
      const currentIds = new Set(bookings.map((booking) => booking.id))
      const next = new Set(Array.from(prev).filter((id) => currentIds.has(id)))
      return next.size === prev.size ? prev : next
    })
  }, [bookings])

  useEffect(() => {
    if (!focusedBookingId) return
    const exists = bookings.some((booking) => booking.id === focusedBookingId)
    if (!exists) setFocusedBookingId(null)
  }, [bookings, focusedBookingId])

  useEffect(() => {
    if (activeTab !== 'reconcile' || !selectedDetailBooking) return
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setFocusedBookingId(null)
    }
    const previousOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    window.addEventListener('keydown', handleKeyDown)
    return () => {
      document.body.style.overflow = previousOverflow
      window.removeEventListener('keydown', handleKeyDown)
    }
  }, [activeTab, selectedDetailBooking])

  useEffect(() => {
    if (!openFyrstPickerAfterImportMount || activeTab !== 'upload') return
    const input = fyrstFileInputRef.current
    if (!input) return
    setOpenFyrstPickerAfterImportMount(false)
    input.click()
  }, [activeTab, openFyrstPickerAfterImportMount])

  useEffect(() => {
    if (!openReceiptPickerAfterUploadMount || activeTab !== 'upload') return
    const input = receiptFileInputRef.current
    if (!input) return
    setOpenReceiptPickerAfterUploadMount(false)
    input.click()
  }, [activeTab, openReceiptPickerAfterUploadMount])

  useEffect(() => {
    setImportFocusIds((prev) => {
      if (prev.size === 0) return prev
      const currentIds = new Set(bookings.map((booking) => booking.id))
      const next = new Set(Array.from(prev).filter((id) => currentIds.has(id)))
      return next.size === prev.size ? prev : next
    })
  }, [bookings])

  useEffect(() => {
    if (page !== pageResult.page) setPage(pageResult.page)
  }, [page, pageResult.page])

  const filterConfig = useMemo<FilterConfig[]>(() => [
    {
      type: 'select',
      key: 'status',
      label: 'Status',
      options: [
        { value: 'unmatched', label: 'Offen' },
        { value: 'matched', label: 'Zugeordnet' },
        { value: 'ignored', label: 'Ignoriert' },
      ],
    },
    {
      type: 'select',
      key: 'documentType',
      label: 'Belegart',
      options: DOCUMENT_RECEIPT_TYPE_OPTIONS,
    },
    {
      type: 'select',
      key: 'source',
      label: 'Quelle',
      options: sources.map((source) => ({ value: source.source, label: source.label })),
    },
  ], [sources])

  const tableFilterConfig = useMemo<FilterConfig[]>(() => [
    {
      type: 'select',
      key: 'reconciliation',
      label: 'Abgleich',
      options: [
        { value: 'exact', label: 'Referenz passt' },
        { value: 'fee_gap', label: 'Fee-Hinweis' },
        { value: 'mismatch', label: 'Abweichung' },
        { value: 'not_applicable', label: 'Nicht prüfbar' },
      ],
    },
    {
      type: 'select',
      key: 'matchingReview',
      label: 'Prüfung',
      options: DOCUMENT_MATCHING_REVIEW_OPTIONS,
    },
    {
      type: 'select',
      key: 'usageCategory',
      label: 'Kategorie',
      options: DOCUMENT_USAGE_CATEGORY_OPTIONS,
    },
  ], [])

  const handleFilterChange = (key: string, value: string) => {
    setFilters((prev) => {
      if (key === 'status') return { ...prev, status: value as DocumentStatusFilter }
      if (key === 'source') return { ...prev, source: value }
      if (key === 'reconciliation') return { ...prev, reconciliation: value as DocumentReconciliationFilter }
      if (key === 'matchingReview') return { ...prev, matchingReview: value as DocumentMatchingReviewFilter }
      if (key === 'documentType') return { ...prev, documentType: value as DocumentReceiptTypeFilter }
      if (key === 'usageCategory') return { ...prev, usageCategory: value as DocumentUsageCategoryFilter }
      return { ...prev, search: value }
    })
    setPage(0)
  }

  const handlePeriodChange = (patch: Partial<DocumentFilters['period']>) => {
    setFilters((prev) => ({ ...prev, period: { ...prev.period, ...patch } }))
    setPage(0)
  }

  const handlePeriodYearChange = (year: number) => {
    setFilters(defaultDocumentFilters(year))
    setYear(year)
    setPage(0)
    setSelectedIds(new Set())
    setShowImportFocusOnly(false)
    setImportFocusIds(new Set())
    setLastImportedSource(null)
    setWorklistFocusLabel(null)
  }

  const focusMissingReceipts = () => {
    const missingIds = activeBookings
      .filter((booking) => bookingHasExpense(booking) && !booking.receipt_id)
      .map((booking) => booking.id)
    setImportFocusIds(new Set(missingIds))
    setLastImportedSource(null)
    setWorklistFocusLabel('Fehlende Belege')
    setShowImportFocusOnly(missingIds.length > 0)
    setFilters((prev) => ({ ...prev, status: '', reconciliation: '' }))
    setPage(0)
    setActiveTab('reconcile')
  }

  const showSource = (source: string) => {
    setFilters((prev) => ({ ...prev, source }))
    setWorklistFocusLabel(null)
    setShowImportFocusOnly(false)
    setPage(0)
  }

  const handleSort = (key: DocumentSortKey) => {
    setSort((prev) => (
      prev.key === key
        ? { key, direction: prev.direction === 'asc' ? 'desc' : 'asc' }
        : { key, direction: key === 'date' ? 'desc' : 'asc' }
    ))
    setPage(0)
  }

  const handleSourceAction = async (action: DocumentSourceAction) => {
    setSourceActionFeedback(null)
    setSourceActionError(null)

    if (action.kind === 'fyrst_upload') {
      setOpenFyrstPickerAfterImportMount(true)
      setActiveTab('upload')
      return
    }

    if (action.kind === 'open_settings') {
      navigate(sourceSettingsPath(action))
      return
    }

    if (action.kind === 'scan_drive_inbox') {
      setActiveTab('upload')
      handleDriveInboxScan()
      return
    }

    if (action.kind === 'sync_source') {
      if (action.service !== 'paypal' && action.service !== 'stripe' && action.service !== 'woocommerce') return
      setSourceActionBusy(action.service)
      try {
        const result = await syncDocumentSource.mutateAsync({ source: action.service, year: selectedYear })
        if (result.status === 'error') {
          setSourceActionError(result.message)
        } else {
          setSourceActionFeedback(result.message)
        }
      } catch (error) {
        setSourceActionError(error instanceof ApiError ? error.message : 'Quellen-Sync fehlgeschlagen.')
      } finally {
        setSourceActionBusy(null)
      }
      return
    }

    if (!action.enabled || !action.service) {
      return
    }

    setSourceActionBusy(action.service)
    try {
      if (action.kind === 'test_connection') {
        const result = await testIntegration.mutateAsync(action.service)
        setSourceConnectionTestOverrides((prev) => ({
          ...prev,
          [action.service!]: {
            ok: result.ok,
            message: result.message,
            testedAt: new Date().toISOString(),
          },
        }))
        if (result.ok) {
          setSourceActionFeedback(`${action.service}: ${result.message}`)
        } else {
          setSourceActionError(`${action.service}: ${result.message || 'Verbindungstest fehlgeschlagen.'}`)
        }
      } else if (action.kind === 'start_google_drive_oauth') {
        await startGoogleDriveOAuth()
      }
    } catch (error) {
      setSourceActionError(error instanceof ApiError ? error.message : 'Quellenaktion fehlgeschlagen.')
    } finally {
      setSourceActionBusy(null)
    }
  }

  const handleAutoSourceSearch = async (booking: BookingItem) => {
    if (!bookingHasExpense(booking) || booking.receipt_id || autoSourceSearchBookingId) return

    setReceiptPackageFeedback(null)
    setReceiptPackageError(null)
    setSourceActionFeedback(null)
    setSourceActionError(null)
    setAutoSourceSearchBookingId(booking.id)

    try {
      const receipt = await createReceipt.mutateAsync({
        booking_id: booking.id,
      })
      navigate(ROUTES.receipts({
        status: 'pending',
        include_undated: 1,
        receipt_id: receipt.id,
        auto_source_search: 1,
      }))
    } catch (error) {
      setSourceActionError(error instanceof ApiError ? error.message : 'Quellensuche konnte nicht vorbereitet werden.')
    } finally {
      setAutoSourceSearchBookingId(null)
    }
  }

  const handleLinkSuggestedReceipt = async (booking: BookingItem, suggestion: BookingMatchSuggestion) => {
    const flow = matchSuggestionFlow(suggestion)
    if (!suggestion.receipt_id || !flow.canLink || linkReceiptToBooking.isPending) return
    setSourceActionFeedback(null)
    setSourceActionError(null)
    try {
      await linkReceiptToBooking.mutateAsync({
        bookingId: booking.id,
        receiptId: suggestion.receipt_id,
      })
      setSourceActionFeedback('Beleg wurde mit der Kontobewegung verknüpft.')
    } catch (error) {
      setSourceActionError(error instanceof ApiError ? error.message : 'Beleg konnte nicht verknüpft werden.')
    }
  }

  const handleReviewSuggestion = async (
    booking: BookingItem,
    suggestion: BookingMatchSuggestion,
    status: 'confirmed' | 'rejected',
  ) => {
    if (reviewBookingMatch.isPending) return
    setSourceActionFeedback(null)
    setSourceActionError(null)
    try {
      const result = await reviewBookingMatch.mutateAsync({
        bookingId: booking.id,
        body: {
          suggestion_id: suggestion.id,
          status,
        },
      })
      const flow = matchSuggestionFlow({ ...suggestion, review_status: status })
      setSourceActionFeedback(status === 'confirmed' && flow.canLink
        ? 'Vorschlag bestätigt. Schritt 2: Beleg verknüpfen.'
        : result.note)
    } catch (error) {
      setSourceActionError(error instanceof ApiError ? error.message : 'Matching-Prüfung konnte nicht gespeichert werden.')
    }
  }

  const handleBulkConfirmSafeSuggestions = async () => {
    if (matchingBulkBusy || matchingBulkPlan.safeConfirm.length === 0) return
    setSourceActionFeedback(null)
    setSourceActionError(null)
    setMatchingBulkAction('confirm')
    let successCount = 0
    let errorCount = 0
    try {
      for (const item of matchingBulkPlan.safeConfirm) {
        try {
          await reviewBookingMatch.mutateAsync({
            bookingId: item.bookingId,
            body: {
              suggestion_id: item.suggestionId,
              status: 'confirmed',
            },
          })
          successCount += 1
        } catch {
          errorCount += 1
        }
      }
      if (errorCount > 0) {
        setSourceActionError(`${successCount} sichere Matching-Vorschläge bestätigt, ${errorCount} konnten nicht bestätigt werden.`)
      } else if (successCount > 0) {
        setSourceActionFeedback(`${successCount} sichere Matching-Vorschläge bestätigt. Bestätigte Treffer können jetzt verknüpft werden.`)
      }
    } finally {
      setMatchingBulkAction(null)
    }
  }

  const handleBulkLinkConfirmedSuggestions = async () => {
    if (matchingBulkBusy || matchingBulkPlan.readyToLink.length === 0) return
    setSourceActionFeedback(null)
    setSourceActionError(null)
    setMatchingBulkAction('link')
    let successCount = 0
    let errorCount = 0
    try {
      for (const item of matchingBulkPlan.readyToLink) {
        if (!item.receiptId) {
          errorCount += 1
          continue
        }
        try {
          await linkReceiptToBooking.mutateAsync({
            bookingId: item.bookingId,
            receiptId: item.receiptId,
          })
          successCount += 1
        } catch {
          errorCount += 1
        }
      }
      if (errorCount > 0) {
        setSourceActionError(`${successCount} bestätigte Belege verknüpft, ${errorCount} konnten nicht verknüpft werden.`)
      } else if (successCount > 0) {
        setSourceActionFeedback(`${successCount} bestätigte Belege verknüpft.`)
      }
    } finally {
      setMatchingBulkAction(null)
    }
  }

  const handleFocusUncertainSuggestions = () => {
    setFilters((prev) => ({ ...prev, matchingReview: 'uncertain_suggestion' }))
    setSelectedIds(new Set())
    setShowImportFocusOnly(false)
    setPage(0)
    setActiveTab('reconcile')
    setFocusedBookingId(matchingBulkPlan.uncertainBookingIds[0] ?? null)
  }

  const handleRunDocumentMatching = async () => {
    if (runDocumentMatching.isPending) return
    setMatchingRunFeedback(null)
    setMatchingRunError(null)
    setSourceActionFeedback(null)
    setSourceActionError(null)
    try {
      const result = await runDocumentMatching.mutateAsync({ year: selectedYear })
      if (result.status === 'error') {
        setMatchingRunError(result.message)
      } else {
        setMatchingRunFeedback(result.message)
      }
      setActiveTab('reconcile')
      setPage(0)
    } catch (error) {
      setMatchingRunError(error instanceof ApiError ? error.message : 'Matching-Lauf konnte nicht gestartet werden.')
    }
  }

  const toggleRow = (id: string) => {
    setSelectedIds((prev) => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }

  const toggleAllRowDetails = () => {
    setDetailsExpandedByDefault((prev) => !prev)
    setRowDetailOverrides({})
  }

  const toggleRowDetails = (id: string, nextVisible: boolean) => {
    setRowDetailOverrides((prev) => ({ ...prev, [id]: nextVisible }))
  }

  const toggleSelectionMode = (checked: boolean) => {
    const visibleIds = pageResult.items.map((booking) => booking.id)
    if (!checked || visibleIds.length === 0) {
      setSelectedIds(new Set())
      return
    }
    setSelectedIds((prev) => {
      const next = new Set(prev)
      for (const id of visibleIds) {
        next.add(id)
      }
      return next
    })
  }

  const handleFyrstFile = (file: File | null | undefined) => {
    if (!file) return
    setFyrstDraft(null)
    setFyrstFeedback(null)
    setFyrstError(null)
    createFyrstDraft.mutate(
      { file, year: selectedYear },
      {
        onSuccess: (result) => {
          setFyrstDraft(result)
          setFyrstFeedback(null)
          setActiveTab('upload')
        },
        onError: (error) => {
          setFyrstError(error instanceof Error ? error.message : 'Kontoauszug-CSV konnte nicht geprüft werden.')
        },
      },
    )
  }

  const handleFyrstFileChange = (event: ChangeEvent<HTMLInputElement>) => {
    handleFyrstFile(event.target.files?.[0])
    event.target.value = ''
  }

  const handleFyrstDragOver = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault()
    if (!createFyrstDraft.isPending) setFyrstDragging(true)
  }

  const handleFyrstDragLeave = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault()
    setFyrstDragging(false)
  }

  const handleFyrstDrop = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault()
    setFyrstDragging(false)
    handleFyrstFile(event.dataTransfer.files?.[0])
  }

  const mergeReceiptInboxRejections = (
    clientRejected: DocumentReceiptInboxRejectedItem[],
    serverResult: DocumentReceiptInboxUploadResponse,
    totalCount: number,
  ): ReceiptInboxPanelResult => {
    const clientDuplicateCount = clientRejected.filter((item) => item.reason.includes('Doppelte Datei')).length
    return {
      ...serverResult,
      rejected: [...clientRejected, ...serverResult.rejected],
      rejected_count: clientRejected.length + serverResult.rejected_count,
      duplicate_count: clientDuplicateCount + serverResult.duplicate_count,
      total_count: totalCount,
    }
  }

  const handleReceiptInboxSelection = async (
    files: Awaited<ReturnType<typeof extractReceiptInboxFilesFromDataTransfer>>,
    documentType: ReceiptInboxUploadType = receiptInboxDocumentType,
  ) => {
    if (uploadReceiptInbox.isPending || scanDriveInbox.isPending) return
    const prepared = prepareReceiptInboxSelection(files)
    const targetLabel = receiptInboxUploadLabel(documentType)
    setReceiptInboxError(null)
    setReceiptInboxFeedback(null)
    setReceiptInboxResult(null)

    if (prepared.totalCount === 0) {
      setReceiptInboxError('Keine Dateien erkannt.')
      return
    }

    if (prepared.accepted.length === 0) {
      setReceiptInboxError('Keine unterstützten Belegdateien in der Auswahl.')
      setReceiptInboxResult({
        created: [],
        rejected: prepared.rejected,
        created_count: 0,
        rejected_count: prepared.rejected.length,
        duplicate_count: 0,
        total_count: prepared.totalCount,
        note: 'Keine gültigen Dateien importiert.',
      })
      return
    }

    uploadReceiptInbox.mutate(
      {
        files: prepared.accepted.map((item) => ({
          file: item.file,
          relative_path: item.original_path,
        })),
        documentType: documentType || null,
      },
      {
        onSuccess: (result) => {
          const merged = mergeReceiptInboxRejections(prepared.rejected, result, prepared.totalCount)
          setReceiptInboxResult(merged)
          setReceiptInboxFeedback(
            `${merged.created_count} Belege in die Inbox übernommen · ${merged.duplicate_count} Dubletten · ${merged.rejected_count} verworfen · ${targetLabel}`,
          )
        },
        onError: (error) => {
          setReceiptInboxError(error instanceof Error ? error.message : 'Beleg-Inbox konnte nicht importiert werden.')
          setReceiptInboxResult({
            created: [],
            rejected: prepared.rejected,
            created_count: 0,
            rejected_count: prepared.rejected.length,
            duplicate_count: 0,
            total_count: prepared.totalCount,
            note: 'Import fehlgeschlagen.',
          })
        },
      },
    )
  }

  const handleReceiptInboxFileChange = (event: ChangeEvent<HTMLInputElement>) => {
    if (uploadReceiptInbox.isPending || scanDriveInbox.isPending) {
      event.target.value = ''
      return
    }
    const files = Array.from(event.target.files || []).map((file) => ({
      file,
      relativePath: file.webkitRelativePath || file.name,
    }))
    void handleReceiptInboxSelection(files)
    event.target.value = ''
  }

  const handleReceiptInboxDirectoryChange = (event: ChangeEvent<HTMLInputElement>) => {
    if (uploadReceiptInbox.isPending || scanDriveInbox.isPending) {
      event.target.value = ''
      return
    }
    const files = Array.from(event.target.files || []).map((file) => ({
      file,
      relativePath: file.webkitRelativePath || file.name,
    }))
    void handleReceiptInboxSelection(files)
    event.target.value = ''
  }

  const handleReceiptInboxDragOver = (event: DragEvent<HTMLElement>) => {
    event.preventDefault()
    if (!uploadReceiptInbox.isPending && !scanDriveInbox.isPending) setReceiptInboxDragging(true)
  }

  const handleReceiptInboxDragLeave = (event: DragEvent<HTMLElement>) => {
    event.preventDefault()
    setReceiptInboxDragging(false)
  }

  const handleReceiptInboxDrop = (event: DragEvent<HTMLElement>) => {
    event.preventDefault()
    setReceiptInboxDragging(false)
    if (uploadReceiptInbox.isPending || scanDriveInbox.isPending) return
    void (async () => {
      const files = await extractReceiptInboxFilesFromDataTransfer(event.dataTransfer)
      await handleReceiptInboxSelection(files)
    })()
  }

  const handleReceiptInboxDropForDocumentType = (
    documentType: ReceiptInboxUploadType,
    event: DragEvent<HTMLElement>,
  ) => {
    event.preventDefault()
    setReceiptInboxDragging(false)
    if (uploadReceiptInbox.isPending || scanDriveInbox.isPending) return
    setReceiptInboxDocumentType(documentType)
    void (async () => {
      const files = await extractReceiptInboxFilesFromDataTransfer(event.dataTransfer)
      await handleReceiptInboxSelection(files, documentType)
    })()
  }

  const handleDriveInboxScan = () => {
    if (uploadReceiptInbox.isPending || scanDriveInbox.isPending) return
    const targetLabel = receiptInboxUploadLabel(receiptInboxDocumentType)
    setReceiptInboxError(null)
    setReceiptInboxFeedback(null)
    setReceiptInboxResult(null)
    scanDriveInbox.mutate(
      { documentType: receiptInboxDocumentType || null },
      {
        onSuccess: (result) => {
          setReceiptInboxResult(result)
          setReceiptInboxFeedback(
            `${result.created_count} Belege aus Drive übernommen · ${result.duplicate_count} Dubletten · ${result.rejected_count} verworfen · ${targetLabel}`,
          )
        },
        onError: (error) => {
          setReceiptInboxError(error instanceof Error ? error.message : 'Drive-Inbox konnte nicht gescannt werden.')
          setReceiptInboxResult({
            created: [],
            rejected: [],
            created_count: 0,
            rejected_count: 0,
            duplicate_count: 0,
            total_count: 0,
            note: 'Drive-Inbox-Scan fehlgeschlagen.',
          })
        },
      },
    )
  }

  const handleRefreshAllSources = async () => {
    if (isRefreshingSources || uploadReceiptInbox.isPending || scanDriveInbox.isPending) return
    const refreshable = sourceReadiness.filter((source) => (
      source.primaryAction.kind === 'scan_drive_inbox'
      || source.primaryAction.kind === 'sync_source'
      || (source.primaryAction.kind === 'test_connection' && source.primaryAction.enabled && source.primaryAction.service)
    ))
    if (refreshable.length === 0) return

    setIsRefreshingSources(true)
    setSourceActionBusy('all')
    setSourceActionFeedback(null)
    setSourceActionError(null)
    setReceiptInboxError(null)

    let okCount = 0
    const errors: string[] = []
    const targetLabel = receiptInboxUploadLabel(receiptInboxDocumentType)

    try {
      for (const source of refreshable) {
        if (source.primaryAction.kind === 'scan_drive_inbox') {
          try {
            const result = await scanDriveInbox.mutateAsync({ documentType: receiptInboxDocumentType || null })
            setReceiptInboxError(null)
            setReceiptInboxResult(result)
            setReceiptInboxFeedback(
              `${result.created_count} Belege aus Drive übernommen · ${result.duplicate_count} Dubletten · ${result.rejected_count} verworfen · ${targetLabel}`,
            )
            okCount += 1
          } catch (error) {
            errors.push(`${source.label}: ${error instanceof Error ? error.message : 'Drive-Inbox konnte nicht gescannt werden.'}`)
          }
          continue
        }

        if (source.primaryAction.kind === 'sync_source') {
          const service = source.primaryAction.service
          if (service !== 'paypal' && service !== 'stripe' && service !== 'woocommerce') continue
          try {
            const result = await syncDocumentSource.mutateAsync({ source: service, year: selectedYear })
            if (result.status === 'error') {
              errors.push(`${source.label}: ${result.message}`)
            } else {
              okCount += 1
            }
          } catch (error) {
            errors.push(`${source.label}: ${error instanceof ApiError ? error.message : 'Sync fehlgeschlagen.'}`)
          }
          continue
        }

        if (source.primaryAction.kind === 'test_connection' && source.primaryAction.service) {
          try {
            const result = await testIntegration.mutateAsync(source.primaryAction.service)
            setSourceConnectionTestOverrides((prev) => ({
              ...prev,
              [source.primaryAction.service!]: {
                ok: result.ok,
                message: result.message,
                testedAt: new Date().toISOString(),
              },
            }))
            if (result.ok) {
              okCount += 1
            } else {
              errors.push(`${source.label}: ${result.message || 'Verbindungstest fehlgeschlagen.'}`)
            }
          } catch (error) {
            errors.push(`${source.label}: ${error instanceof ApiError ? error.message : 'Verbindungstest fehlgeschlagen.'}`)
          }
        }
      }

      setSourceActionFeedback(`${okCount} Quellen geprüft${errors.length > 0 ? ` · ${errors.length} mit Hinweis` : ''}.`)
      setSourceActionError(errors.length > 0 ? errors.join(' · ') : null)
    } finally {
      setSourceActionBusy(null)
      setIsRefreshingSources(false)
    }
  }

  const handleFyrstCommit = () => {
    if (!fyrstDraft) return
    const importedSource = fyrstDraft.draft.filename
    setFyrstFeedback(null)
    setFyrstError(null)
    commitFyrstDraft.mutate(
      { draftId: fyrstDraft.draft.id },
      {
        onSuccess: (result) => {
          setFyrstDraft(null)
          setFyrstFeedback(result.note)
          setLastImportedSource(importedSource)
          setWorklistFocusLabel(null)
          setImportFocusIds(new Set(result.bank_transaction_ids))
          setShowImportFocusOnly(result.bank_transaction_ids.length > 0)
          setFilters((prev) => ({
            ...prev,
            period: defaultDocumentPeriodFilter(selectedYear),
            source: importedSource,
            status: 'unmatched',
          }))
          setPage(0)
          setActiveTab('reconcile')
        },
        onError: (error) => {
          setFyrstError(error instanceof Error ? error.message : 'Kontoauszug-Entwurf konnte nicht übernommen werden.')
        },
      },
    )
  }

  const handleCsvExport = () => {
    if (exportRows.length === 0 || isBusy) return

    downloadCsv(
      advisorEvidenceFilename(selectedYear, exportScope, 'csv'),
      buildAdvisorEvidenceCsv(exportRows, { year: selectedYear, scope: exportScope, scopeLabel: exportScopeLabel }),
    )
  }

  const handleExcelExport = () => {
    if (exportRows.length === 0 || isBusy) return

    downloadXlsx(
      advisorEvidenceFilename(selectedYear, exportScope, 'xlsx'),
      buildAdvisorEvidenceXlsx(exportRows, { year: selectedYear, scope: exportScope, scopeLabel: exportScopeLabel }),
    )
  }

  const handleReceiptPackageExport = async () => {
    if (exportRows.length === 0 || isBusy || isExportingReceiptPackage) return

    setReceiptPackageFeedback(null)
    setReceiptPackageError(null)
    setIsExportingReceiptPackage(true)
    try {
      const result = await exportDocumentReceiptPackage({
        booking_ids: exportRows.map((booking) => booking.id),
        year: selectedYear,
        scope: exportScope,
        scope_context: showImportFocusOnly && selectedRows.length === 0 ? 'import_focus' : 'default',
      })
      downloadBlob(result.blob, result.filename)
      setReceiptPackageFeedback(
        `${result.exportedCount} Belege exportiert · ${result.missingCount} ohne Datei · ${result.unresolvedCount} nicht auflösbar`,
      )
    } catch (error) {
      setReceiptPackageError(
        error instanceof Error
          ? formatReceiptPackageError(error.message)
          : 'Belegpaket konnte nicht exportiert werden.',
      )
    } finally {
      setIsExportingReceiptPackage(false)
    }
  }

  const canExport = exportRows.length > 0 && !isBusy
  const advisorCsvFilename = advisorEvidenceFilename(selectedYear, exportScope, 'csv')
  const advisorXlsxFilename = advisorEvidenceFilename(selectedYear, exportScope, 'xlsx')
  const receiptPackageFilename = `FYNESTRA_Belegpaket_${selectedYear}_${exportScope}.zip`
  const datevInboundEmail = companyProfileData?.profile?.datev_email_eingangsrechnung as string | null | undefined
  const datevOutboundEmail = companyProfileData?.profile?.datev_email_ausgangsrechnung as string | null | undefined
  const datevOtherEmail = companyProfileData?.profile?.datev_email_sonstige as string | null | undefined
  const datevEmailCount = [datevInboundEmail, datevOutboundEmail, datevOtherEmail].filter(Boolean).length

  const handleCopyHandoffText = async () => {
    if (!canExport || !navigator.clipboard?.writeText) {
      setHandoffCopyState('error')
      return
    }
    try {
      await navigator.clipboard.writeText(buildAdvisorHandoffClipboardText(exportRows, {
        year: selectedYear,
        scopeLabel: exportScopeLabel,
        csvFilename: advisorCsvFilename,
        xlsxFilename: advisorXlsxFilename,
        receiptPackageFilename,
        datevInboundEmail,
        datevOutboundEmail,
        datevOtherEmail,
      }))
      setHandoffCopyState('success')
    } catch {
      setHandoffCopyState('error')
    }
  }

  const focusToolbarAction = (
    <>
      {(filters.source || showImportFocusOnly) && (
        <button
          type="button"
          onClick={() => {
            setFilters((prev) => ({ ...prev, source: '', status: prev.status }))
            setShowImportFocusOnly(false)
            setImportFocusIds(new Set())
            setLastImportedSource(null)
            setWorklistFocusLabel(null)
            setPage(0)
          }}
          style={{ ...iconButtonStyle, minHeight: 30, padding: '0 8px' }}
          title="Quellenfokus aufheben"
        >
          <XCircle size={14} />
          Fokus aufheben
        </button>
      )}
    </>
  )

  const pageSizeAction = (
    <>
      <label className="flex items-center gap-1 text-xs shrink-0" style={{ color: 'var(--color-text-muted)' }}>
        Anzahl
        <select
          value={pageSize}
          onChange={(event) => {
            setPageSize(Number(event.target.value))
            setPage(0)
          }}
          style={{ ...controlStyle, height: 30, minHeight: 30, padding: '0 22px 0 7px', cursor: 'pointer', fontSize: 12 }}
          aria-label="Angezeigte Anzahl"
        >
          {PAGE_SIZE_OPTIONS.map((option) => (
            <option key={option} value={option}>{option}</option>
          ))}
        </select>
      </label>
    </>
  )

  return (
    <div className="flex flex-col gap-3 max-w-none">
      <div className="flex flex-col gap-2">
        <div
          className="rounded-[var(--radius-card)] px-3 py-2 flex flex-col xl:flex-row xl:items-center xl:justify-between gap-3"
          style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)' }}
        >
          <div className="flex flex-wrap items-center gap-2 min-w-0">
            <h1 className="text-xl font-bold mr-1" style={{ color: 'var(--color-text-primary)' }}>
              Belege
            </h1>
            <span className="text-xs" style={{ color: 'var(--color-text-muted)' }}>{periodLabel}</span>
            <span className="inline-flex items-baseline gap-1 rounded-full px-2 py-1" style={{ background: 'var(--color-surface-raised)', border: '1px solid var(--color-border)' }}>
              <strong style={{ color: 'var(--color-text-primary)' }}>{summary.total}</strong>
              <span className="text-xs" style={{ color: 'var(--color-text-muted)' }}>Bewegungen</span>
            </span>
            <span className="inline-flex items-baseline gap-1 rounded-full px-2 py-1" style={{ background: 'var(--status-active-bg)', border: '1px solid var(--color-border)' }}>
              <strong style={{ color: 'var(--color-text-primary)' }}>{summary.receiptLinked}</strong>
              <span className="text-xs" style={{ color: 'var(--status-active-fg)' }}>Belege</span>
            </span>
            <span className="inline-flex items-baseline gap-1 rounded-full px-2 py-1" style={{ background: 'var(--status-paused-bg)', border: '1px solid var(--color-border)' }}>
              <strong style={{ color: 'var(--color-text-primary)' }}>{summary.missingReceipt}</strong>
              <span className="text-xs" style={{ color: 'var(--status-paused-fg)' }}>fehlen</span>
            </span>
            <span className="inline-flex items-baseline gap-1 rounded-full px-2 py-1" style={{ background: 'var(--color-surface-raised)', border: '1px solid var(--color-border)' }}>
              <strong style={{ color: 'var(--color-text-primary)' }}>{summary.unmatched}</strong>
              <span className="text-xs" style={{ color: 'var(--color-text-muted)' }}>offen</span>
            </span>
          </div>
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              onClick={() => {
                setOpenFyrstPickerAfterImportMount(true)
                setActiveTab('upload')
              }}
              style={{ ...iconButtonStyle, color: 'var(--color-accent-text)' }}
            >
              <UploadCloud size={14} />
              Kontoauszug hochladen
            </button>
            <button
              type="button"
              onClick={() => {
                setOpenReceiptPickerAfterUploadMount(true)
                setActiveTab('upload')
              }}
              style={iconButtonStyle}
            >
              <Archive size={14} />
              Belege hochladen
            </button>
            <button
              type="button"
              disabled={!firstOpenBooking}
              onClick={() => {
                if (!firstOpenBooking) return
                setActiveTab('reconcile')
                setFocusedBookingId(firstOpenBooking.id)
              }}
              style={{
                ...iconButtonStyle,
                color: 'var(--color-accent-text)',
                opacity: firstOpenBooking ? 1 : 0.45,
                cursor: firstOpenBooking ? 'pointer' : 'not-allowed',
              }}
            >
              <Clock size={14} />
              Offener Fall
            </button>
            <button
              type="button"
              onClick={() => void handleRunDocumentMatching()}
              disabled={runDocumentMatching.isPending}
              style={{
                ...iconButtonStyle,
                opacity: runDocumentMatching.isPending ? 0.55 : 1,
                cursor: runDocumentMatching.isPending ? 'wait' : 'pointer',
              }}
              title="Bankbewegungen, Belege, PayPal, Stripe und WooCommerce neu gegen echte Daten prüfen. Es wird nichts automatisch verknüpft."
            >
              <RefreshCw size={14} />
              {runDocumentMatching.isPending ? 'Matching läuft...' : 'Matching aktualisieren'}
            </button>
            <button type="button" onClick={focusMissingReceipts} style={iconButtonStyle}>
              Nur fehlende
            </button>
            <button type="button" onClick={() => setActiveTab('datev')} style={{ ...iconButtonStyle, color: 'var(--color-accent-text)' }}>
              <FileSpreadsheet size={14} />
              DATEV Matching
            </button>
            <button type="button" onClick={() => setActiveTab('export')} style={iconButtonStyle}>
              <Download size={14} />
              Export
            </button>
          </div>
        </div>

        <section className="grid gap-2" aria-label="Belege Arbeitskopf">
          <div
            className="rounded-[var(--radius-card)] px-3 py-2 grid grid-cols-1 xl:grid-cols-[minmax(0,1fr)_auto] gap-3 items-center"
            style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)' }}
          >
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-xs font-bold uppercase" style={{ color: 'var(--color-text-muted)' }}>Quellen</span>
              {compactSources.map((source) => {
                const tone = sourceStatusTone(source.status)
                const actionBusy = source.id === 'google_drive'
                  ? scanDriveInbox.isPending
                  : Boolean(source.primaryAction.service && sourceActionBusy === source.primaryAction.service)
                const actionEnabled = source.id === 'google_drive'
                  ? !scanDriveInbox.isPending && !uploadReceiptInbox.isPending
                  : source.primaryAction.enabled && !actionBusy
                const actionTitle = source.id === 'google_drive'
                  ? 'Lokalen Google-Drive-Inbox-Ordner scannen'
                  : source.primaryAction.title
                return (
                  <span key={source.id} className="inline-flex items-center gap-1">
                    <button
                      type="button"
                      onClick={() => {
                        if (source.id === 'fyrst_csv') {
                          setActiveTab('upload')
                        } else {
                          setShowSourcesShelf(true)
                        }
                      }}
                      className="inline-flex items-center gap-2 rounded-full px-3"
                      style={{
                        minHeight: 30,
                        border: '1px solid var(--color-border)',
                        background: source.id === 'fyrst_csv' ? 'var(--status-active-bg)' : 'var(--color-surface-raised)',
                        color: 'var(--color-text-primary)',
                        cursor: 'pointer',
                        fontSize: 12,
                        fontWeight: 700,
                      }}
                      title={source.coverage}
                    >
                      <span
                        aria-hidden="true"
                        className="rounded-full"
                        style={{ width: 8, height: 8, background: tone.color }}
                      />
                      {source.label.replace(' / Bankkonto', '')}
                      <span className="text-xs font-semibold" style={{ color: tone.color }}>
                        {source.status === 'ready'
                          ? 'aktuell'
                          : source.configured || source.status === 'manual_ready'
                            ? source.count > 0 ? String(source.count) : 'bereit'
                            : 'fehlt'}
                      </span>
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        if (source.id === 'google_drive') {
                          setActiveTab('upload')
                          handleDriveInboxScan()
                          return
                        }
                        handleSourceAction(source.primaryAction)
                      }}
                      disabled={!actionEnabled}
                      aria-label={`${source.label} aktualisieren`}
                      title={actionTitle}
                      style={{
                        ...iconButtonStyle,
                        width: 30,
                        minHeight: 30,
                        padding: 0,
                        borderRadius: 999,
                        color: tone.color,
                        opacity: actionEnabled ? 1 : 0.45,
                        cursor: actionEnabled ? 'pointer' : 'not-allowed',
                      }}
                    >
                      <RefreshCw size={13} />
                    </button>
                  </span>
                )
              })}
            </div>
            <div className="flex items-center gap-2 justify-end">
              <Link
                to="/settings?tab=data"
                style={iconButtonStyle}
                title="Neue Datenanbindung einrichten"
              >
                <Plus size={14} />
                Datenanbindung einrichten
              </Link>
              <button type="button" onClick={() => setShowSourcesShelf((value) => !value)} style={iconButtonStyle}>
                {showSourcesShelf ? 'Quellen einklappen' : 'Mehr Quellen'}
              </button>
            </div>
          </div>
        </section>

        {showSourcesShelf && (
          <section
            className="rounded-[var(--radius-card)] p-3"
            style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)' }}
          >
            {(sourceActionFeedback || sourceActionError) && (
              <div
                className="rounded-[var(--radius-card)] px-3 py-2 text-sm mb-3"
                style={{
                  background: 'var(--color-surface-raised)',
                  border: '1px solid var(--color-border)',
                  color: sourceActionError ? 'var(--color-danger)' : 'var(--color-text-secondary)',
                }}
              >
                {sourceActionError ?? sourceActionFeedback}
              </div>
            )}
            <SourceReadinessList
              sources={sourceReadiness}
              uploadStatusBySource={uploadStatusBySource}
              onSourceAction={handleSourceAction}
              onRefreshAll={handleRefreshAllSources}
              busyActionService={sourceActionBusy}
              isRefreshingAll={isRefreshingSources}
            />
          </section>
        )}

        {isError && (
          <div
            className="rounded-[var(--radius-card)] px-4 py-3 text-sm flex items-center gap-2"
            style={{ background: 'var(--color-surface)', color: 'var(--color-danger)', border: '1px solid var(--color-border)' }}
          >
            <AlertCircle size={16} />
            Backend nicht erreichbar. Läuft <code>apps/api</code> auf Port 8001?
          </div>
        )}

        {(matchingRunFeedback || matchingRunError) && (
          <div
            className="rounded-[var(--radius-card)] px-3 py-2 text-sm flex items-center gap-2"
            style={{
              background: 'var(--color-surface)',
              border: '1px solid var(--color-border)',
              color: matchingRunError ? 'var(--color-danger)' : 'var(--color-text-secondary)',
            }}
          >
            {matchingRunError ? <AlertCircle size={15} /> : <CheckCircle2 size={15} />}
            <span>{matchingRunError ?? matchingRunFeedback}</span>
          </div>
        )}

        {(lastImportedSource || importFocusIds.size > 0) && (
          <section
            className="rounded-[var(--radius-card)] p-4"
            style={{ background: 'var(--status-active-bg)', border: '1px solid var(--color-border)' }}
          >
            <div className="flex flex-col lg:flex-row lg:items-center lg:justify-between gap-3">
              <div>
                <div className="flex items-center gap-2">
                  <Sparkles size={16} style={{ color: 'var(--status-active-fg)' }} />
                  <span className="text-sm font-semibold" style={{ color: 'var(--color-text-primary)' }}>
                    {worklistFocusLabel ?? 'Neu importierte Kontobewegungen'}
                  </span>
                </div>
                <div className="text-xs mt-1" style={{ color: 'var(--color-text-secondary)' }}>
                  {lastImportedSource ? `${sourceLabel(lastImportedSource)} · ` : ''}
                  {focusedSummary.total} Bewegungen · {focusedSummary.unmatched} offen · {focusedSummary.missingReceipt} mit fehlendem Beleg
                </div>
              </div>
              <div className="flex flex-wrap gap-2">
                <button
                  type="button"
                  onClick={() => {
                    setShowImportFocusOnly(true)
                    setPage(0)
                  }}
                  disabled={importFocusIds.size === 0}
                  style={{ ...iconButtonStyle, opacity: importFocusIds.size > 0 ? 1 : 0.45, cursor: importFocusIds.size > 0 ? 'pointer' : 'not-allowed' }}
                >
                  <Clock size={14} />
                  {worklistFocusLabel ? 'Fokus anzeigen' : 'Nur neu importierte'}
                </button>
                {lastImportedSource && (
                  <button
                    type="button"
                    onClick={() => showSource(lastImportedSource)}
                    style={iconButtonStyle}
                  >
                    <Archive size={14} />
                    Kontoauszug anzeigen
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => {
                    setShowImportFocusOnly(false)
                    setImportFocusIds(new Set())
                    setLastImportedSource(null)
                    setWorklistFocusLabel(null)
                  }}
                  style={iconButtonStyle}
                >
                  <XCircle size={14} />
                  Fokus schließen
                </button>
              </div>
            </div>
          </section>
        )}

        <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex flex-wrap items-center gap-2">
            {[
              { id: 'datev' as const, label: 'DATEV Matching' },
              { id: 'reconcile' as const, label: 'Kontobewegungen' },
              { id: 'upload' as const, label: 'Upload & Inbox' },
              { id: 'classification' as const, label: 'Klärung' },
              { id: 'export' as const, label: 'Export' },
            ].map((tab) => {
              const active = activeTab === tab.id
              return (
                <button
                  key={tab.id}
                  type="button"
                  onClick={() => setActiveTab(tab.id)}
                  style={{
                    ...iconButtonStyle,
                    background: active ? 'var(--color-accent-text)' : 'var(--color-surface)',
                    color: active ? 'var(--color-surface)' : 'var(--color-text-secondary)',
                    fontWeight: 700,
                  }}
                >
                  {tab.label}
                </button>
              )
            })}
          </div>
          {activeTab === 'reconcile' && (
            <div className="relative w-full sm:w-auto">
              <Search
                size={13}
                className="absolute left-2.5 top-1/2 -translate-y-1/2 pointer-events-none"
                style={{ color: 'var(--color-text-muted)' }}
              />
              <input
                type="text"
                aria-label="Kontobewegungen suchen"
                placeholder="Suche"
                value={filters.search}
                onChange={(event) => handleFilterChange('search', event.target.value)}
                style={{
                  ...controlStyle,
                  height: 34,
                  minHeight: 34,
                  width: 'min(100%, 260px)',
                  paddingLeft: 28,
                  paddingRight: 10,
                }}
              />
            </div>
          )}
        </div>

        {activeTab === 'datev' && (
          <DatevAssignmentPanel selectedYear={selectedYear} />
        )}

        {activeTab === 'upload' && (
          <section className="flex flex-col gap-3">
            <section
              className="rounded-[var(--radius-card)] p-3"
              style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)' }}
            >
              <div className="grid grid-cols-1 xl:grid-cols-[minmax(0,1fr)_380px] gap-5">
                <ReceiptInboxPanel
                  result={receiptInboxResult}
                  error={receiptInboxError}
                  feedback={receiptInboxFeedback}
                  isDragging={receiptInboxDragging}
                  isUploading={uploadReceiptInbox.isPending}
                  isScanningDrive={scanDriveInbox.isPending}
                  documentType={receiptInboxDocumentType}
                  receiptStatus={receiptInboxUploadStatus}
                  driveStatus={driveInboxUploadStatus}
                  fileInputRef={receiptFileInputRef}
                  directoryInputRef={receiptDirectoryInputRef}
                  onDocumentTypeChange={setReceiptInboxDocumentType}
                  onChooseFiles={() => receiptFileInputRef.current?.click()}
                  onChooseDirectory={() => receiptDirectoryInputRef.current?.click()}
                  onScanDriveInbox={handleDriveInboxScan}
                  onFileChange={handleReceiptInboxFileChange}
                  onDirectoryChange={handleReceiptInboxDirectoryChange}
                  onDragOver={handleReceiptInboxDragOver}
                  onDragLeave={handleReceiptInboxDragLeave}
                  onDrop={handleReceiptInboxDrop}
                  onDropForDocumentType={handleReceiptInboxDropForDocumentType}
                />
                <div className="flex flex-col gap-3">
                  <FyrstImportPanel
                    draft={fyrstDraft}
                    error={fyrstError}
                    feedback={fyrstFeedback}
                    status={fyrstUploadStatus}
                    isDragging={fyrstDragging}
                    isImporting={createFyrstDraft.isPending}
                    isCommitting={commitFyrstDraft.isPending}
                    fileInputRef={fyrstFileInputRef}
                    onChooseFile={() => fyrstFileInputRef.current?.click()}
                    onFileChange={handleFyrstFileChange}
                    onDragOver={handleFyrstDragOver}
                    onDragLeave={handleFyrstDragLeave}
                    onDrop={handleFyrstDrop}
                    onCommit={handleFyrstCommit}
                  />
                  {sources.length > 0 && (
                    <section
                      className="rounded-[var(--radius-card)] p-2.5"
                      style={{ background: 'var(--color-surface-raised)', border: '1px solid var(--color-border)' }}
                    >
                      <div className="flex items-center justify-between gap-2 mb-2">
                        <span className="text-xs font-bold uppercase" style={{ color: 'var(--color-text-muted)' }}>
                          Vorhandene Kontoauszüge
                        </span>
                        <button type="button" onClick={() => setActiveTab('reconcile')} style={{ ...iconButtonStyle, minHeight: 28, padding: '0 8px' }}>
                          Tabelle
                        </button>
                      </div>
                      <SourceHistoryGrid sources={sources} activeSource={filters.source} onShowSource={showSource} />
                    </section>
                  )}
                </div>
              </div>
            </section>
          </section>
        )}

        {activeTab === 'classification' && (
          <section className="flex flex-col gap-3">
            <div
              className="rounded-[var(--radius-card)] px-3 py-2"
              style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)' }}
            >
              <div className="flex flex-col gap-1 sm:flex-row sm:items-center sm:justify-between">
                <div>
                  <div className="text-sm font-semibold" style={{ color: 'var(--color-text-primary)' }}>
                    Belegklärung
                  </div>
                  <div className="text-xs mt-0.5" style={{ color: 'var(--color-text-muted)' }}>
                    Offene Lieferantenfälle direkt hier klären, ohne einen zweiten Menüpunkt zu verlassen.
                  </div>
                </div>
                <Link to={ROUTES.classification} style={{ ...iconButtonStyle, minHeight: 30, padding: '0 10px' }}>
                  In eigener Ansicht öffnen
                </Link>
              </div>
            </div>
            {/* Eigene Fehlergrenze: bricht die eingebettete Klärung, gehört der
                Fehler zu 'classification' und nicht zu diesem Modul. Ohne sie
                würde die Routen-Grenze 'documents' melden und abschalten. */}
            {useModulAktiv('classification') ? (
              <ModulFehlerGrenze modulId="classification" modulLabel="Belegklärung">
                <ClassificationWorkspace />
              </ModulFehlerGrenze>
            ) : (
              <p className="text-sm" style={{ color: 'var(--color-text-muted)' }}>
                Die Belegklärung ist in dieser Instanz abgeschaltet. Unter Einstellungen,
                Reiter Module, lässt sie sich wieder einschalten.
              </p>
            )}
          </section>
        )}

        {activeTab === 'reconcile' && (
          <section className="flex flex-col gap-3">
              <div
                className="rounded-[var(--radius-card)] px-2 py-1.5 overflow-x-auto"
                style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)' }}
              >
                <div className="flex items-center justify-between gap-3 flex-nowrap min-w-max">
                  <div className="flex items-center gap-1.5 flex-nowrap">
                    <PeriodFilterControls
                      period={filters.period}
                      selectedYear={selectedYear}
                      yearOptions={yearOptions}
                      onYearChange={handlePeriodYearChange}
                      onPeriodChange={handlePeriodChange}
                      compact
                    />
                    <FilterBar
                      filters={filterConfig}
                      values={filterValues}
                      onChange={handleFilterChange}
                      actions={focusToolbarAction}
                      compact
                      searchWidth={132}
                      selectWidth={108}
                    />
                  </div>
                  <div className="shrink-0">
                    <FilterBar
                      filters={tableFilterConfig}
                      values={filterValues}
                      onChange={handleFilterChange}
                      actions={pageSizeAction}
                      compact
                      selectWidth={108}
                    />
                  </div>
                </div>
              </div>

              {(sourceActionFeedback || sourceActionError) && (
                <div
                  className="rounded-[var(--radius-card)] px-3 py-2 text-sm flex items-center gap-2"
                  style={{
                    background: 'var(--color-surface)',
                    border: '1px solid var(--color-border)',
                    color: sourceActionError ? 'var(--color-danger)' : 'var(--color-text-secondary)',
                  }}
                >
                  {sourceActionError ? <AlertCircle size={15} /> : <CheckCircle2 size={15} />}
                  <span>{sourceActionError ?? sourceActionFeedback}</span>
                </div>
              )}

              <div
                className="rounded-[var(--radius-card)] px-3 py-2 overflow-x-auto"
                style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)' }}
              >
                <div className="flex items-center justify-between gap-3 min-w-max">
                  <div className="flex items-center gap-2">
                    <Pill tone={{ bg: 'var(--color-surface-raised)', color: 'var(--color-text-secondary)' }}>
                      Review-Inbox
                    </Pill>
                    <span className="text-xs" style={{ color: 'var(--color-text-muted)' }}>
                      {matchingBulkScopeLabel}
                    </span>
                    <span className="text-xs" style={{ color: 'var(--color-text-muted)' }}>
                      {matchingBulkPlan.safeConfirm.length} sicher · {matchingBulkPlan.readyToLink.length} verknüpfbar · {matchingBulkPlan.uncertainBookingIds.length} unsicher
                    </span>
                  </div>
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      onClick={() => void handleBulkConfirmSafeSuggestions()}
                      disabled={matchingBulkBusy || matchingBulkPlan.safeConfirm.length === 0}
                      style={{
                        ...iconButtonStyle,
                        opacity: !matchingBulkBusy && matchingBulkPlan.safeConfirm.length > 0 ? 1 : 0.45,
                        cursor: matchingBulkBusy ? 'wait' : matchingBulkPlan.safeConfirm.length > 0 ? 'pointer' : 'not-allowed',
                      }}
                      title="Alle sicheren, noch ungeprüften Vorschläge im aktuellen Scope bestätigen."
                    >
                      <CheckCircle2 size={14} />
                      {matchingBulkAction === 'confirm' ? 'Bestätige...' : `Sichere bestätigen (${matchingBulkPlan.safeConfirm.length})`}
                    </button>
                    <button
                      type="button"
                      onClick={() => void handleBulkLinkConfirmedSuggestions()}
                      disabled={matchingBulkBusy || matchingBulkPlan.readyToLink.length === 0}
                      style={{
                        ...iconButtonStyle,
                        color: matchingBulkPlan.readyToLink.length > 0 ? 'var(--color-accent-text)' : 'var(--color-text-muted)',
                        opacity: !matchingBulkBusy && matchingBulkPlan.readyToLink.length > 0 ? 1 : 0.45,
                        cursor: matchingBulkBusy ? 'wait' : matchingBulkPlan.readyToLink.length > 0 ? 'pointer' : 'not-allowed',
                      }}
                      title="Alle bestätigten, verknüpfbaren Belege im aktuellen Scope mit der Kontobewegung verknüpfen."
                    >
                      <Archive size={14} />
                      {matchingBulkAction === 'link' ? 'Verknüpfe...' : `Bestätigte verknüpfen (${matchingBulkPlan.readyToLink.length})`}
                    </button>
                    <button
                      type="button"
                      onClick={handleFocusUncertainSuggestions}
                      disabled={matchingBulkBusy || matchingBulkPlan.uncertainBookingIds.length === 0}
                      style={{
                        ...iconButtonStyle,
                        opacity: !matchingBulkBusy && matchingBulkPlan.uncertainBookingIds.length > 0 ? 1 : 0.45,
                        cursor: matchingBulkBusy ? 'wait' : matchingBulkPlan.uncertainBookingIds.length > 0 ? 'pointer' : 'not-allowed',
                      }}
                      title="Unsichere Vorschläge filtern und den ersten Fall im Fly-in öffnen."
                    >
                      <AlertCircle size={14} />
                      Unsichere prüfen ({matchingBulkPlan.uncertainBookingIds.length})
                    </button>
                  </div>
                </div>
              </div>

              <DocumentsTable
                rows={pageResult.items}
                sort={sort}
                onSort={handleSort}
                isLoading={isBusy}
                selectedIds={selectedIds}
                detailsExpandedByDefault={detailsExpandedByDefault}
                rowDetailOverrides={rowDetailOverrides}
                focusedRowId={focusedBookingId}
                onToggleRow={toggleRow}
                onToggleRowDetails={toggleRowDetails}
                onToggleAllRowDetails={toggleAllRowDetails}
                onToggleSelectionMode={toggleSelectionMode}
                onFocusRow={setFocusedBookingId}
                onAutoSourceSearch={handleAutoSourceSearch}
                autoSourceSearchBookingId={autoSourceSearchBookingId}
              />

              {!isBusy && (
                <div
                  className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3 px-3 py-2 rounded-[var(--radius-card)]"
                  style={{ background: 'var(--color-surface-raised)', border: '1px solid var(--color-border)' }}
                >
                  <div className="flex flex-col gap-1">
                    <span className="text-xs" style={{ color: 'var(--color-text-muted)' }}>
                      {pageResult.from}-{pageResult.to} von {pageResult.total}
                    </span>
                    <span className="text-xs" style={{ color: 'var(--color-text-muted)' }}>
                      Klick auf eine Zeile = Fly-in rechts, Kopf-Checkbox = Auswahl für Export und Nachweis.
                    </span>
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      onClick={() => setPage((value) => Math.max(0, value - 1))}
                      disabled={pageResult.page === 0}
                      aria-label="Vorherige Seite"
                      style={{ ...iconButtonStyle, width: 34, padding: 0, opacity: pageResult.page === 0 ? 0.45 : 1, cursor: pageResult.page === 0 ? 'not-allowed' : 'pointer' }}
                    >
                      <ChevronLeft size={14} />
                    </button>
                    <span className="text-xs" style={{ color: 'var(--color-text-muted)', minWidth: 82, textAlign: 'center' }}>
                      Seite {pageResult.page + 1} / {pageResult.totalPages}
                    </span>
                    <button
                      type="button"
                      onClick={() => setPage((value) => Math.min(pageResult.totalPages - 1, value + 1))}
                      disabled={pageResult.page >= pageResult.totalPages - 1}
                      aria-label="Nächste Seite"
                      style={{ ...iconButtonStyle, width: 34, padding: 0, opacity: pageResult.page >= pageResult.totalPages - 1 ? 0.45 : 1, cursor: pageResult.page >= pageResult.totalPages - 1 ? 'not-allowed' : 'pointer' }}
                    >
                      <ChevronRight size={14} />
                    </button>
                    <button type="button" onClick={() => setActiveTab('export')} style={iconButtonStyle}>
                      Auswahl exportieren
                    </button>
                  </div>
                </div>
              )}
          </section>
        )}

        {activeTab === 'reconcile' && selectedDetailBooking && (
          <div
            className="fixed inset-0 z-40 flex justify-end"
            style={{ background: 'rgba(15, 23, 42, 0.34)' }}
            onClick={() => setFocusedBookingId(null)}
          >
            <aside
              className="h-full w-full max-w-[1180px] overflow-y-auto shadow-2xl"
              style={{ background: 'var(--color-surface)', borderLeft: '1px solid var(--color-border)' }}
              onClick={(event) => event.stopPropagation()}
            >
              <div
                className="sticky top-0 z-10 px-4 py-4"
                style={{ background: 'var(--color-surface)', borderBottom: '1px solid var(--color-border)' }}
              >
                <div className="flex items-start justify-between gap-3">
                  <div>
                    <div className="text-sm font-semibold" style={{ color: 'var(--color-text-primary)' }}>
                      {selectedDetailBooking.counterparty || 'Kontobewegung'}
                    </div>
                    <div className="text-xs mt-1" style={{ color: 'var(--color-text-muted)' }}>
                      Buchung und Beleg nebeneinander prüfen, bevor du den Match bestätigst.
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={() => setFocusedBookingId(null)}
                    style={{ ...iconButtonStyle, width: 34, padding: 0 }}
                    aria-label="Fly-in schließen"
                  >
                    <XCircle size={16} />
                  </button>
                </div>
                <div className="flex flex-wrap gap-2 mt-4">
                  <Pill tone={bookingTone(selectedDetailBooking)}>{bookingMatchStatusLabel(selectedDetailBooking)}</Pill>
                  <Pill tone={{ bg: 'var(--color-surface-raised)', color: 'var(--color-text-secondary)' }}>
                    {bookingUsageCategoryLabel(selectedDetailBooking)}
                  </Pill>
                  <Pill tone={receiptTone(selectedDetailBooking)}>{bookingReceiptStatusLabel(selectedDetailBooking)}</Pill>
                  {selectedDetailReconciliation && (
                    <Pill tone={reconciliationTone(selectedDetailReconciliation)}>{selectedDetailReconciliation.label}</Pill>
                  )}
                </div>
                <div className="hidden sm:flex flex-wrap gap-2 mt-4">
                  <Link
                    to={ROUTES.receipts({
                      booking_id: selectedDetailBooking.id,
                      booking_date: selectedDetailBooking.date,
                      booking_amount: selectedDetailBooking.amount,
                      booking_counterparty: selectedDetailBooking.counterparty,
                    })}
                    style={{ ...iconButtonStyle, color: 'var(--color-accent-text)' }}
                  >
                    Beleg öffnen
                  </Link>
                  <button
                    type="button"
                    onClick={() => {
                      setFocusedBookingId(null)
                      focusMissingReceipts()
                    }}
                    style={iconButtonStyle}
                  >
                    Fehlende filtern
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setFocusedBookingId(null)
                      setActiveTab('export')
                    }}
                    style={iconButtonStyle}
                  >
                    Export
                  </button>
                </div>
              </div>

              <div className="p-4 pb-28 sm:pb-24">
                {(sourceActionFeedback || sourceActionError) && (
                  <div
                    className="rounded-[var(--radius-card)] px-3 py-2 text-sm mb-3"
                    style={{
                      background: 'var(--color-surface-raised)',
                      border: '1px solid var(--color-border)',
                      color: sourceActionError ? 'var(--color-danger)' : 'var(--color-text-secondary)',
                    }}
                  >
                    {sourceActionError ?? sourceActionFeedback}
                  </div>
                )}
                <div className="grid grid-cols-1 xl:grid-cols-[minmax(0,0.9fr)_minmax(0,1.15fr)] gap-4">
                  <section
                    className="rounded-[var(--radius-card)] overflow-hidden"
                    style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)' }}
                  >
                    <div className="px-4 py-3" style={{ background: 'var(--color-surface-raised)', borderBottom: '1px solid var(--color-border)' }}>
                      <div className="text-sm font-semibold" style={{ color: 'var(--color-text-primary)' }}>Kontobewegung</div>
                      <div className="text-xs mt-1" style={{ color: 'var(--color-text-muted)' }}>
                        Bankseite, Betrag und Status aus der echten Arbeitsliste.
                      </div>
                    </div>
                    <div className="p-4 grid gap-3 text-sm">
                      <div className="rounded-[var(--radius-card)] p-3" style={{ background: 'var(--color-surface-raised)', border: '1px solid var(--color-border)' }}>
                        <div className="text-xs font-semibold" style={{ color: 'var(--color-text-muted)' }}>Nächster Schritt</div>
                        <div className="text-sm mt-2" style={{ color: 'var(--color-text-primary)' }}>{bookingActionHint(selectedDetailBooking)}</div>
                      </div>

                      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                        <div className="rounded-[var(--radius-card)] p-3" style={{ background: 'var(--color-surface-raised)', border: '1px solid var(--color-border)' }}>
                          <div className="text-xs font-semibold" style={{ color: 'var(--color-text-muted)' }}>Datum</div>
                          <div className="mt-1" style={{ color: 'var(--color-text-primary)' }}>{fmtDate(selectedDetailBooking.date)}</div>
                        </div>
                        <div className="rounded-[var(--radius-card)] p-3" style={{ background: 'var(--color-surface-raised)', border: '1px solid var(--color-border)' }}>
                          <div className="text-xs font-semibold" style={{ color: 'var(--color-text-muted)' }}>Betrag</div>
                          <div className="mt-1 font-semibold" style={{ color: 'var(--color-text-primary)' }}>{fmtCurrency(selectedDetailBooking.amount)}</div>
                        </div>
                        <div className="rounded-[var(--radius-card)] p-3" style={{ background: 'var(--color-surface-raised)', border: '1px solid var(--color-border)' }}>
                          <div className="text-xs font-semibold" style={{ color: 'var(--color-text-muted)' }}>Gegenpartei</div>
                          <div className="mt-1" style={{ color: 'var(--color-text-primary)' }}>{selectedDetailBooking.counterparty || 'Keine Gegenpartei'}</div>
                        </div>
                        <div className="rounded-[var(--radius-card)] p-3" style={{ background: 'var(--color-surface-raised)', border: '1px solid var(--color-border)' }}>
                          <div className="text-xs font-semibold" style={{ color: 'var(--color-text-muted)' }}>Quelle</div>
                          <div className="mt-1" style={{ color: 'var(--color-text-primary)' }}>{sourceLabel(selectedDetailBooking.source_file)}</div>
                        </div>
                        <div className="rounded-[var(--radius-card)] p-3" style={{ background: 'var(--color-surface-raised)', border: '1px solid var(--color-border)' }}>
                          <div className="text-xs font-semibold" style={{ color: 'var(--color-text-muted)' }}>Kategorie</div>
                          <div className="mt-1" style={{ color: 'var(--color-text-primary)' }}>{bookingUsageCategoryLabel(selectedDetailBooking)}</div>
                        </div>
                      </div>

                      <div className="rounded-[var(--radius-card)] p-3" style={{ background: 'var(--color-surface-raised)', border: '1px solid var(--color-border)' }}>
                        <div className="text-xs font-semibold" style={{ color: 'var(--color-text-muted)' }}>Verwendungszweck</div>
                        <div className="text-sm mt-2" style={{ color: 'var(--color-text-primary)', lineHeight: 1.45 }}>
                          {selectedDetailBooking.purpose || 'Kein Verwendungszweck'}
                        </div>
                      </div>

                      {selectedDetailReconciliation && (
                        <div className="rounded-[var(--radius-card)] p-3" style={{ background: 'var(--color-surface-raised)', border: '1px solid var(--color-border)' }}>
                          <div className="text-xs font-semibold" style={{ color: 'var(--color-text-muted)' }}>Abgleich</div>
                          <div className="mt-2">
                            <Pill tone={reconciliationTone(selectedDetailReconciliation)}>{selectedDetailReconciliation.label}</Pill>
                          </div>
                          <div className="text-xs mt-2" style={{ color: 'var(--color-text-secondary)', lineHeight: 1.45 }}>
                            {selectedDetailReconciliation.detail}
                          </div>
                        </div>
                      )}

                      {(selectedDetailBooking.matching_suggestions ?? []).length > 0 && (
                        <div className="rounded-[var(--radius-card)] p-3" style={{ background: 'var(--color-surface-raised)', border: '1px solid var(--color-border)' }}>
                          <div className="flex items-center justify-between gap-2">
                            <div className="text-xs font-semibold" style={{ color: 'var(--color-text-muted)' }}>Matching-Vorschläge</div>
                            <Pill tone={{ bg: 'var(--color-surface)', color: 'var(--color-text-secondary)' }}>
                              {(selectedDetailBooking.matching_suggestions ?? []).length} echt
                            </Pill>
                          </div>
                          <div className="grid gap-2 mt-3">
                            {(selectedDetailBooking.matching_suggestions ?? []).map((suggestion) => {
                              const flow = matchSuggestionFlow(suggestion)
                              const reviewBusy = reviewBookingMatch.isPending
                              const linkBusy = linkReceiptToBooking.isPending
                              return (
                                <div
                                  key={suggestion.id}
                                  className="rounded-[var(--radius-card)] p-3"
                                  style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)' }}
                                >
                                <div className="flex flex-wrap items-center justify-between gap-2">
                                  <div className="flex items-center gap-2 min-w-0">
                                    <Pill tone={{ bg: 'var(--status-active-bg)', color: 'var(--status-active-fg)' }}>
                                      {suggestion.confidence} %
                                    </Pill>
                                    <div className="font-semibold truncate" style={{ color: 'var(--color-text-primary)' }}>
                                      {suggestion.label}
                                    </div>
                                  </div>
                                  <span className="text-xs" style={{ color: 'var(--color-text-muted)' }}>
                                    {suggestionSourceLabel(suggestion)}
                                  </span>
                                </div>
                                {suggestion.review_status && (
                                  <div className="mt-2">
                                    <Pill tone={suggestion.review_status === 'confirmed'
                                      ? { bg: 'var(--status-active-bg)', color: 'var(--status-active-fg)' }
                                      : { bg: 'var(--color-surface-raised)', color: 'var(--color-text-secondary)' }}
                                    >
                                      {suggestion.review_status === 'confirmed' ? 'Manuell bestätigt' : 'Manuell abgelehnt'}
                                    </Pill>
                                    {suggestion.review_note && (
                                      <div className="text-xs mt-1" style={{ color: 'var(--color-text-muted)', lineHeight: 1.35 }}>
                                        {suggestion.review_note}
                                      </div>
                                    )}
                                  </div>
                                )}
                                <div className="text-xs mt-2" style={{ color: 'var(--color-text-secondary)', lineHeight: 1.45 }}>
                                  {suggestion.detail}
                                </div>
                                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 mt-3">
                                  <div
                                    className="rounded-[var(--radius-card)] p-2"
                                    style={{ background: flow.status === 'rejected' ? 'var(--color-surface-raised)' : 'var(--status-active-bg)', border: '1px solid var(--color-border)' }}
                                  >
                                    <div className="flex items-center gap-1.5 text-xs font-semibold" style={{ color: flow.status === 'rejected' ? 'var(--color-text-secondary)' : 'var(--status-active-fg)' }}>
                                      {flow.status === 'rejected' ? <XCircle size={13} /> : <CheckCircle2 size={13} />}
                                      {flow.reviewLabel}
                                    </div>
                                    <div className="text-xs mt-1" style={{ color: 'var(--color-text-secondary)', lineHeight: 1.35 }}>
                                      {flow.reviewDetail}
                                    </div>
                                  </div>
                                  <div
                                    className="rounded-[var(--radius-card)] p-2"
                                    style={{ background: flow.canLink ? 'var(--status-active-bg)' : 'var(--color-surface-raised)', border: '1px solid var(--color-border)' }}
                                  >
                                    <div className="flex items-center gap-1.5 text-xs font-semibold" style={{ color: flow.canLink ? 'var(--status-active-fg)' : 'var(--color-text-muted)' }}>
                                      <Archive size={13} />
                                      {flow.linkLabel}
                                    </div>
                                    <div className="text-xs mt-1" style={{ color: 'var(--color-text-secondary)', lineHeight: 1.35 }}>
                                      {flow.linkTitle}
                                    </div>
                                  </div>
                                </div>
                                <div className="grid grid-cols-2 sm:grid-cols-5 gap-2 mt-3 text-xs">
                                  <div>
                                    <div style={{ color: 'var(--color-text-muted)' }}>Brutto</div>
                                    <div style={{ color: 'var(--color-text-primary)' }}>{fmtOptionalCurrency(suggestion.payment_gross_amount ?? suggestion.order_total_brutto ?? suggestion.receipt_gross_amount)}</div>
                                  </div>
                                  <div>
                                    <div style={{ color: 'var(--color-text-muted)' }}>Fee</div>
                                    <div style={{ color: 'var(--color-text-primary)' }}>{fmtOptionalCurrency(suggestion.payment_fee_amount)}</div>
                                  </div>
                                  <div>
                                    <div style={{ color: 'var(--color-text-muted)' }}>Netto</div>
                                    <div style={{ color: 'var(--color-text-primary)' }}>{fmtOptionalCurrency(suggestion.payment_net_amount)}</div>
                                  </div>
                                  <div>
                                    <div style={{ color: 'var(--color-text-muted)' }}>Order</div>
                                    <div style={{ color: 'var(--color-text-primary)' }}>{suggestionOrderLabel(suggestion)}</div>
                                  </div>
                                  <div>
                                    <div style={{ color: 'var(--color-text-muted)' }}>Beleg</div>
                                    <div style={{ color: 'var(--color-text-primary)' }}>{suggestion.receipt_invoice_number || suggestion.receipt_id || '-'}</div>
                                  </div>
                                </div>
                                <div className="mt-3 flex flex-wrap gap-2">
                                  {suggestion.receipt_id && (
                                    <Link
                                      to={ROUTES.receipts({ receipt_id: suggestion.receipt_id, include_undated: 1 })}
                                      style={iconButtonStyle}
                                    >
                                      Beleg prüfen
                                    </Link>
                                  )}
                                  <button
                                    type="button"
                                    onClick={() => void handleReviewSuggestion(selectedDetailBooking, suggestion, 'confirmed')}
                                    disabled={!flow.canConfirm || reviewBusy}
                                    style={{
                                      ...iconButtonStyle,
                                      opacity: flow.canConfirm && !reviewBusy ? 1 : 0.45,
                                      cursor: reviewBusy ? 'wait' : flow.canConfirm ? 'pointer' : 'not-allowed',
                                    }}
                                    title="Vorschlag als fachlich geprüft und passend markieren. Das verknüpft keinen Beleg automatisch."
                                  >
                                    <CheckCircle2 size={14} />
                                    {flow.status === 'ready_to_link' || (flow.status === 'not_linkable' && suggestion.review_status === 'confirmed')
                                      ? 'Bestätigt'
                                      : flow.status === 'rejected'
                                        ? 'Doch bestätigen'
                                        : 'Bestätigen'}
                                  </button>
                                  <button
                                    type="button"
                                    onClick={() => void handleReviewSuggestion(selectedDetailBooking, suggestion, 'rejected')}
                                    disabled={!flow.canReject || reviewBusy}
                                    style={{
                                      ...iconButtonStyle,
                                      opacity: flow.canReject && !reviewBusy ? 1 : 0.45,
                                      cursor: reviewBusy ? 'wait' : flow.canReject ? 'pointer' : 'not-allowed',
                                    }}
                                    title="Vorschlag ablehnen und als geprüft dokumentieren."
                                  >
                                    <XCircle size={14} />
                                    {flow.status === 'rejected' ? 'Abgelehnt' : 'Ablehnen'}
                                  </button>
                                  <button
                                    type="button"
                                    onClick={() => void handleLinkSuggestedReceipt(selectedDetailBooking, suggestion)}
                                    disabled={!flow.canLink || linkBusy}
                                    style={{
                                      ...iconButtonStyle,
                                      color: flow.canLink ? 'var(--color-accent-text)' : 'var(--color-text-muted)',
                                      opacity: flow.canLink && !linkBusy ? 1 : 0.45,
                                      cursor: linkBusy ? 'wait' : flow.canLink ? 'pointer' : 'not-allowed',
                                    }}
                                    title={flow.linkTitle}
                                  >
                                    <Archive size={14} />
                                    {linkBusy && flow.canLink ? 'Verknüpfe...' : flow.linkLabel}
                                  </button>
                                </div>
                              </div>
                              )
                            })}
                          </div>
                        </div>
                      )}
                    </div>
                  </section>

                  <section
                    className="rounded-[var(--radius-card)] overflow-hidden"
                    style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)' }}
                  >
                    <div className="px-4 py-3 flex flex-col sm:flex-row sm:items-start sm:justify-between gap-3" style={{ background: 'var(--color-surface-raised)', borderBottom: '1px solid var(--color-border)' }}>
                      <div>
                        <div className="text-sm font-semibold" style={{ color: 'var(--color-text-primary)' }}>Beleg / Kandidat</div>
                        <div className="text-xs mt-1" style={{ color: 'var(--color-text-muted)' }}>
                          Belegseite direkt neben der Buchung prüfen.
                        </div>
                      </div>
                      <Pill tone={receiptTone(selectedDetailBooking)}>{bookingReceiptStatusLabel(selectedDetailBooking)}</Pill>
                    </div>

                    <div className="p-4 grid gap-3">
                      <div
                        className="rounded-[var(--radius-card)] p-4 min-h-[360px] grid place-items-center"
                        style={{ background: 'var(--color-surface-raised)', border: '1px solid var(--color-border)' }}
                      >
                        <div
                          className="w-full max-w-[520px] rounded-[8px] p-5"
                          style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)', boxShadow: '0 12px 32px rgba(15, 23, 42, 0.08)' }}
                        >
                          <div className="text-xs font-semibold" style={{ color: 'var(--color-text-muted)' }}>
                            {selectedDetailBooking.receipt_file_path ? 'Verknüpfte Belegdatei' : 'Noch kein verknüpfter Beleg'}
                          </div>
                          <div className="text-lg font-bold mt-2" style={{ color: 'var(--color-text-primary)' }}>
                            {selectedDetailBooking.receipt_invoice_number || selectedDetailBooking.receipt_id || selectedDetailBooking.open_receipt_task_note || 'Beleg suchen oder hochladen'}
                          </div>
                          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 mt-4 text-sm">
                            <div>
                              <div className="text-xs font-semibold" style={{ color: 'var(--color-text-muted)' }}>Belegdatum</div>
                              <div className="mt-1" style={{ color: 'var(--color-text-primary)' }}>
                                {selectedDetailBooking.receipt_document_date ? fmtDate(selectedDetailBooking.receipt_document_date) : '-'}
                              </div>
                            </div>
                            <div>
                              <div className="text-xs font-semibold" style={{ color: 'var(--color-text-muted)' }}>Belegbetrag</div>
                              <div className="mt-1" style={{ color: 'var(--color-text-primary)' }}>
                                {selectedDetailBooking.receipt_gross_amount != null ? fmtCurrency(selectedDetailBooking.receipt_gross_amount) : '-'}
                              </div>
                            </div>
                            <div>
                              <div className="text-xs font-semibold" style={{ color: 'var(--color-text-muted)' }}>USt/Vorsteuer</div>
                              <div className="mt-1" style={{ color: 'var(--color-text-primary)' }}>
                                {selectedDetailBooking.receipt_vat_amount != null ? fmtCurrency(selectedDetailBooking.receipt_vat_amount) : '-'}
                              </div>
                            </div>
                            <div>
                              <div className="text-xs font-semibold" style={{ color: 'var(--color-text-muted)' }}>Receipt-ID</div>
                              <div className="mt-1" style={{ color: 'var(--color-text-primary)' }}>
                                {selectedDetailBooking.receipt_id || '-'}
                              </div>
                            </div>
                          </div>
                          <div className="text-xs mt-4" style={{ color: 'var(--color-text-muted)', lineHeight: 1.45 }}>
                            {selectedDetailBooking.receipt_file_path || 'Hier landet später die echte PDF-/Bildvorschau. Bis dahin bleibt der Receipt-Link die Datenwahrheit.'}
                          </div>
                        </div>
                      </div>

                      <div className="flex flex-wrap gap-2">
                        <Link
                          to={ROUTES.receipts({
                            booking_id: selectedDetailBooking.id,
                            booking_date: selectedDetailBooking.date,
                            booking_amount: selectedDetailBooking.amount,
                            booking_counterparty: selectedDetailBooking.counterparty,
                          })}
                          style={{ ...iconButtonStyle, color: 'var(--color-accent-text)' }}
                        >
                          Beleg öffnen / hochladen
                        </Link>
                        <button
                          type="button"
                          onClick={() => void handleAutoSourceSearch(selectedDetailBooking)}
                          disabled={!bookingHasExpense(selectedDetailBooking) || Boolean(selectedDetailBooking.receipt_id) || autoSourceSearchBookingId === selectedDetailBooking.id}
                          style={{
                            ...iconButtonStyle,
                            opacity: bookingHasExpense(selectedDetailBooking) && !selectedDetailBooking.receipt_id && autoSourceSearchBookingId !== selectedDetailBooking.id ? 1 : 0.45,
                            cursor: bookingHasExpense(selectedDetailBooking) && !selectedDetailBooking.receipt_id && autoSourceSearchBookingId !== selectedDetailBooking.id ? 'pointer' : 'not-allowed',
                          }}
                        >
                          In Quellen suchen
                        </button>
                        <button
                          type="button"
                          onClick={() => {
                            setFocusedBookingId(null)
                            setActiveTab('export')
                          }}
                          style={iconButtonStyle}
                        >
                          In Nachweis exportieren
                        </button>
                      </div>
                    </div>
                  </section>
                </div>
              </div>

              <div
                className="sm:hidden sticky bottom-0 px-4 py-3"
                style={{ background: 'var(--color-surface)', borderTop: '1px solid var(--color-border)' }}
              >
                <div className="grid grid-cols-1 gap-2">
                  <Link
                    to={ROUTES.receipts({
                      booking_id: selectedDetailBooking.id,
                      booking_date: selectedDetailBooking.date,
                      booking_amount: selectedDetailBooking.amount,
                      booking_counterparty: selectedDetailBooking.counterparty,
                    })}
                    style={{ ...iconButtonStyle, justifyContent: 'center', color: 'var(--color-accent-text)', width: '100%' }}
                  >
                    Beleg öffnen
                  </Link>
                  <div className="grid grid-cols-2 gap-2">
                    <button
                      type="button"
                      onClick={() => {
                        setFocusedBookingId(null)
                        focusMissingReceipts()
                      }}
                      style={{ ...iconButtonStyle, justifyContent: 'center', width: '100%' }}
                    >
                      Fehlende
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        setFocusedBookingId(null)
                        setActiveTab('export')
                      }}
                      style={{ ...iconButtonStyle, justifyContent: 'center', width: '100%' }}
                    >
                      Export
                    </button>
                  </div>
                </div>
              </div>
            </aside>
          </div>
        )}

        {activeTab === 'export' && (
          <section className="flex flex-col gap-3">
          {(receiptPackageFeedback || receiptPackageError) && (
            <div
              className="rounded-[var(--radius-card)] px-3 py-2 text-sm"
              style={{
                background: 'var(--color-surface-raised)',
                border: '1px solid var(--color-border)',
                color: receiptPackageError ? 'var(--color-danger)' : 'var(--color-text-secondary)',
              }}
            >
              {receiptPackageError ?? receiptPackageFeedback}
            </div>
          )}

          <section
            className="rounded-[var(--radius-card)] p-4"
            style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)' }}
          >
            <div className="grid grid-cols-1 md:grid-cols-3 gap-3 mb-4">
              <div className="rounded-[var(--radius-card)] p-3" style={{ background: 'var(--color-surface-raised)', border: '1px solid var(--color-border)' }}>
                <div className="text-xs font-semibold" style={{ color: 'var(--color-text-muted)' }}>Exportumfang</div>
                <div className="text-sm mt-1" style={{ color: 'var(--color-text-primary)' }}>{exportScopeLabel}</div>
              </div>
              <div className="rounded-[var(--radius-card)] p-3" style={{ background: exportSummary.missingReceipt > 0 ? 'var(--status-paused-bg)' : 'var(--status-active-bg)', border: '1px solid var(--color-border)' }}>
                <div className="text-xs font-semibold" style={{ color: exportSummary.missingReceipt > 0 ? 'var(--status-paused-fg)' : 'var(--status-active-fg)' }}>Belegstatus im Export</div>
                <div className="text-sm mt-1" style={{ color: 'var(--color-text-primary)' }}>
                  {exportSummary.receiptLinked} verknüpft · {exportSummary.missingReceipt} fehlend
                </div>
              </div>
              <div className="rounded-[var(--radius-card)] p-3" style={{ background: 'var(--color-surface-raised)', border: '1px solid var(--color-border)' }}>
                <div className="text-xs font-semibold" style={{ color: 'var(--color-text-muted)' }}>DATEV-Ziele</div>
                <div className="text-sm mt-1" style={{ color: 'var(--color-text-primary)' }}>
                  {datevEmailCount > 0 ? `${datevEmailCount} Zieladressen hinterlegt` : 'noch manuell'}
                </div>
              </div>
            </div>

            <div className="flex flex-col lg:flex-row lg:items-start lg:justify-between gap-4">
              <div>
                <div className="flex items-center gap-2">
                  <FileCheck2 size={16} style={{ color: 'var(--color-text-muted)' }} />
                  <span className="text-sm font-semibold" style={{ color: 'var(--color-text-primary)' }}>
                    Kanzlei-Nachweis als geordnete Tabelle
                  </span>
                </div>
                <p className="text-xs mt-1" style={{ color: 'var(--color-text-muted)' }}>
                  {exportScopeLabel} · Excel/CSV enthalten Liste, Belegtyp, Position, Referenz, Betrag, Klassifikation, Buchungsstatus, Belegstatus, Belegdatei, Nachweis und Kanzlei-Notiz.
                </p>
              </div>
              <div className="flex flex-wrap gap-2">
                <button
                  type="button"
                  onClick={handleCsvExport}
                  disabled={!canExport}
                  title="Steuerberater-Nachweis als CSV exportieren"
                  style={{ ...iconButtonStyle, opacity: canExport ? 1 : 0.45, cursor: canExport ? 'pointer' : 'not-allowed' }}
                >
                  <Download size={14} />
                  CSV
                </button>
                <button
                  type="button"
                  onClick={handleExcelExport}
                  disabled={!canExport}
                  title="Steuerberater-Nachweis als Excel-Datei exportieren"
                  style={{ ...iconButtonStyle, opacity: canExport ? 1 : 0.45, cursor: canExport ? 'pointer' : 'not-allowed' }}
                >
                  <FileSpreadsheet size={14} />
                  Excel
                </button>
                <button
                  type="button"
                  onClick={handleReceiptPackageExport}
                  disabled={!canExport || isExportingReceiptPackage}
                  title="Zugeordnete echte Receipt-Dateien als ZIP exportieren"
                  style={{
                    ...iconButtonStyle,
                    opacity: canExport && !isExportingReceiptPackage ? 1 : 0.45,
                    cursor: canExport && !isExportingReceiptPackage ? 'pointer' : 'not-allowed',
                  }}
                >
                  <Archive size={14} />
                  {isExportingReceiptPackage ? 'Belegpaket...' : 'Belegpaket'}
                </button>
                <button
                  type="button"
                  onClick={() => void handleCopyHandoffText()}
                  disabled={!canExport}
                  title="Manuellen Übergabetext in die Zwischenablage kopieren"
                  style={{ ...iconButtonStyle, opacity: canExport ? 1 : 0.45, cursor: canExport ? 'pointer' : 'not-allowed' }}
                >
                  <Copy size={14} />
                  {handoffCopyState === 'success' ? 'Kopiert' : 'Übergabetext'}
                </button>
              </div>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-4 gap-3 mt-4">
              <div className="rounded-[var(--radius-card)] px-3 py-3" style={{ background: 'var(--color-surface-raised)', border: '1px solid var(--color-border)' }}>
                <div className="text-xs font-semibold" style={{ color: 'var(--color-text-muted)' }}>Umfang</div>
                <div className="text-sm mt-1" style={{ color: 'var(--color-text-primary)' }}>{exportScopeLabel}</div>
              </div>
              <div className="rounded-[var(--radius-card)] px-3 py-3" style={{ background: 'var(--color-surface-raised)', border: '1px solid var(--color-border)' }}>
                <div className="text-xs font-semibold" style={{ color: 'var(--color-text-muted)' }}>Nachweis-Dateien</div>
                <div className="text-sm mt-1" style={{ color: 'var(--color-text-primary)' }}>CSV + Excel</div>
                <div className="text-xs mt-1" style={{ color: 'var(--color-text-muted)' }}>{advisorCsvFilename}</div>
              </div>
              <div className="rounded-[var(--radius-card)] px-3 py-3" style={{ background: 'var(--color-surface-raised)', border: '1px solid var(--color-border)' }}>
                <div className="text-xs font-semibold" style={{ color: 'var(--color-text-muted)' }}>Belegpaket</div>
                <div className="text-sm mt-1" style={{ color: 'var(--color-text-primary)' }}>
                  {exportSummary.receiptLinked.toLocaleString('de-DE')} verknüpfte Belege im Export
                </div>
                <div className="text-xs mt-1" style={{ color: 'var(--color-text-muted)' }}>{receiptPackageFilename}</div>
              </div>
              <div className="rounded-[var(--radius-card)] px-3 py-3" style={{ background: 'var(--color-surface-raised)', border: '1px solid var(--color-border)' }}>
                <div className="text-xs font-semibold" style={{ color: 'var(--color-text-muted)' }}>DATEV-Versand</div>
                <div className="text-sm mt-1" style={{ color: 'var(--color-text-primary)' }}>
                  {datevEmailCount > 0 ? `${datevEmailCount} Zieladressen hinterlegt` : 'Aktuell manuell'}
                </div>
                <div className="text-xs mt-1" style={{ color: 'var(--color-text-muted)' }}>
                  Versand aus FYNESTRA erfolgt noch manuell; Zieladressen werden hier nur vorbereitet.
                </div>
              </div>
            </div>

            <div className="rounded-[var(--radius-card)] px-3 py-3 mt-4" style={{ background: 'var(--color-surface-raised)', border: '1px solid var(--color-border)' }}>
              <div className="grid grid-cols-1 md:grid-cols-3 gap-3 mb-4">
                <div className="rounded-[var(--radius-card)] p-3" style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)' }}>
                  <div className="text-xs font-semibold" style={{ color: 'var(--color-text-muted)' }}>1. Prüfen</div>
                  <div className="text-xs mt-2" style={{ color: 'var(--color-text-secondary)', lineHeight: 1.45 }}>
                    Scope, offene Aufgaben und Belegstatus bewusst prüfen, bevor du exportierst.
                  </div>
                </div>
                <div className="rounded-[var(--radius-card)] p-3" style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)' }}>
                  <div className="text-xs font-semibold" style={{ color: 'var(--color-text-muted)' }}>2. Pakete erzeugen</div>
                  <div className="text-xs mt-2" style={{ color: 'var(--color-text-secondary)', lineHeight: 1.45 }}>
                    CSV und Excel sind Arbeitsnachweise. Das ZIP enthält nur echte lokal auflösbare Receipt-Dateien plus Manifest.
                  </div>
                </div>
                <div className="rounded-[var(--radius-card)] p-3" style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)' }}>
                  <div className="text-xs font-semibold" style={{ color: 'var(--color-text-muted)' }}>3. Übergeben</div>
                  <div className="text-xs mt-2" style={{ color: 'var(--color-text-secondary)', lineHeight: 1.45 }}>
                    Übergabetext kopieren und mit den DATEV-Zieladressen oder manuell weiterverwenden.
                  </div>
                </div>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-3 gap-3 mb-3">
                <div>
                  <div className="text-xs font-semibold" style={{ color: 'var(--color-text-muted)' }}>Eingangsrechnungen</div>
                  <div className="text-sm mt-1" style={{ color: 'var(--color-text-primary)' }}>{datevInboundEmail || 'Nicht hinterlegt'}</div>
                </div>
                <div>
                  <div className="text-xs font-semibold" style={{ color: 'var(--color-text-muted)' }}>Ausgangsrechnungen</div>
                  <div className="text-sm mt-1" style={{ color: 'var(--color-text-primary)' }}>{datevOutboundEmail || 'Nicht hinterlegt'}</div>
                </div>
                <div>
                  <div className="text-xs font-semibold" style={{ color: 'var(--color-text-muted)' }}>Sonstige Belege</div>
                  <div className="text-sm mt-1" style={{ color: 'var(--color-text-primary)' }}>{datevOtherEmail || 'Nicht hinterlegt'}</div>
                </div>
              </div>
              <div className="text-xs font-semibold" style={{ color: 'var(--color-text-muted)' }}>Ablauf</div>
              <div className="text-sm mt-1" style={{ color: 'var(--color-text-primary)' }}>
                1. Scope wählen oder markieren. 2. Nachweis als CSV/Excel exportieren. 3. Belegpaket als ZIP exportieren. 4. Übergabetext kopieren und manuell mit den DATEV-Zieladressen weiterverwenden.
              </div>
              {exportSelectionHint && (
                <div className="text-xs mt-2" style={{ color: 'var(--color-text-secondary)', lineHeight: 1.4 }}>
                  {exportSelectionHint}
                </div>
              )}
              {handoffCopyState !== 'idle' && (
                <div className="text-xs mt-2" style={{ color: handoffCopyState === 'success' ? 'var(--status-active-fg)' : 'var(--color-danger)' }}>
                  {handoffCopyState === 'success'
                    ? 'Übergabetext in die Zwischenablage kopiert.'
                    : 'Zwischenablage in diesem Browser nicht verfügbar.'}
                </div>
              )}
            </div>
          </section>
          </section>
        )}
      </div>
    </div>
  )
}
