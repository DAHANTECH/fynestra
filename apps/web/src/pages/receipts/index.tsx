import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Building2, Copy, ExternalLink, Folder, Link2, Mail, PencilLine, RefreshCw, Search, UploadCloud } from 'lucide-react'
import { useSearchParams, Link } from 'react-router-dom'
import { PageContainer } from '@/components/layout/PageContainer'
import { FilterBar, type FilterConfig } from '@/components/filters/FilterBar'
import { ReceiptForm } from '@/features/receipts/ReceiptForm'
import { parseReceiptBookingContext, receiptInitialValuesFromBookingContext } from '@/features/receipts/receiptContext'
import { ROUTES } from '@/app/routes'
import { useAppStore } from '@/app/store/appStore'
import { useIntegrationsQuery } from '@/lib/api/integrations'
import { useBookingsQuery } from '@/lib/api/bookings'
import { useVendorsQuery } from '@/lib/api/vendors'
import { useLinkReceiptToBooking, useReceiptSourceImport, useReceiptSourceSearch, useReceiptsQuery, useUpdateReceipt } from '@/lib/api/receipts'
import type {
  EditableReceiptStatus,
  ReceiptDocumentType,
  ReceiptItem,
  ReceiptSourceSearchResult,
  ReceiptSourceSearchService,
  ReceiptUpdate,
} from '@/lib/api/types'
import {
  receiptCurrentFilename,
  receiptQueueTitle,
  receiptSourceLabel,
  receiptSuggestedFilename,
} from './receiptReview'
import { buildReceiptAssignmentSuggestions } from './receiptAssignment'
import { buildReceiptSourceSearchPlans, type ReceiptSourceSearchPlan } from './receiptSourceSearch'

const STATUS_STYLE: Record<EditableReceiptStatus | 'linked', { bg: string; color: string; label: string }> = {
  pending:  { bg: 'var(--status-paused-bg)', color: 'var(--status-paused-fg)', label: 'Ausstehend' },
  verified: { bg: 'var(--status-active-bg)', color: 'var(--status-active-fg)', label: 'Geprüft' },
  linked:   { bg: 'var(--status-linked-bg)', color: 'var(--status-linked-fg)', label: 'Verknüpft' },
}

const DOCUMENT_TYPE_LABEL: Record<ReceiptDocumentType, string> = {
  rechnungseingang: 'Rechnungseingang',
  rechnungsausgang: 'Rechnungsausgang',
  sonstige: 'Sonstige',
  kasse: 'Kasse',
}

const DOCUMENT_TYPE_OPTIONS: Array<{ value: ReceiptDocumentType; label: string }> = [
  { value: 'rechnungseingang', label: DOCUMENT_TYPE_LABEL.rechnungseingang },
  { value: 'rechnungsausgang', label: DOCUMENT_TYPE_LABEL.rechnungsausgang },
  { value: 'sonstige', label: DOCUMENT_TYPE_LABEL.sonstige },
  { value: 'kasse', label: DOCUMENT_TYPE_LABEL.kasse },
]

const FILTER_CONFIG: FilterConfig[] = [
  {
    type: 'select',
    key: 'status',
    label: 'Alle Status',
    options: [
      { value: 'pending', label: 'Ausstehend' },
      { value: 'verified', label: 'Geprüft' },
      { value: 'linked', label: 'Verknüpft' },
    ],
  },
]

const inputStyle: React.CSSProperties = {
  width: '100%',
  padding: '0.45rem 0.65rem',
  border: '1px solid var(--color-border)',
  borderRadius: 'var(--radius-md)',
  background: 'var(--color-surface)',
  color: 'var(--color-text-primary)',
  fontSize: 13,
  boxSizing: 'border-box',
}

interface ReceiptEditorState {
  vendorId: string
  documentType: ReceiptDocumentType | ''
  documentDate: string
  invoiceNumber: string
  grossAmount: string
  vatAmount: string
  notes: string
  status: EditableReceiptStatus
  renameFilename: string
}

function fmtCurrency(value: number | null): string {
  if (value === null) return '-'
  return value.toLocaleString('de-DE', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + ' €'
}

function fmtDate(value: string | null): string {
  if (!value) return '-'
  const date = new Date(`${value}T00:00:00`)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleDateString('de-DE', { day: '2-digit', month: '2-digit', year: 'numeric' })
}

function moneyInputValue(value: number | null): string {
  if (value === null) return ''
  return value.toLocaleString('de-DE', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
    useGrouping: false,
  })
}

function parseMoneyInput(raw: string): number | null {
  const normalized = raw.trim().replace(/\s/g, '').replace(',', '.')
  if (!normalized) return null
  const value = Number(normalized)
  return Number.isFinite(value) ? value : null
}

function editorStateFromReceipt(receipt: ReceiptItem): ReceiptEditorState {
  return {
    vendorId: receipt.vendor_id ?? '',
    documentType: receipt.document_type ?? '',
    documentDate: receipt.document_date ?? '',
    invoiceNumber: receipt.invoice_number ?? '',
    grossAmount: moneyInputValue(receipt.gross_amount),
    vatAmount: moneyInputValue(receipt.vat_amount),
    notes: receipt.notes ?? '',
    status: receipt.status === 'linked' ? 'verified' : receipt.status,
    renameFilename: receiptCurrentFilename(receipt) ?? '',
  }
}

function buildReceiptUpdateBody(receipt: ReceiptItem, editor: ReceiptEditorState): ReceiptUpdate {
  const body: ReceiptUpdate = {}
  const vendorId = editor.vendorId || null
  if (vendorId !== receipt.vendor_id) body.vendor_id = vendorId

  const documentType = editor.documentType || null
  if (documentType !== (receipt.document_type ?? null)) body.document_type = documentType

  const documentDate = editor.documentDate || null
  if (documentDate !== receipt.document_date) body.document_date = documentDate

  const invoiceNumber = editor.invoiceNumber.trim() || null
  if (invoiceNumber !== receipt.invoice_number) body.invoice_number = invoiceNumber

  const grossAmount = parseMoneyInput(editor.grossAmount)
  if (grossAmount !== receipt.gross_amount) body.gross_amount = grossAmount

  const vatAmount = parseMoneyInput(editor.vatAmount)
  if (vatAmount !== receipt.vat_amount) body.vat_amount = vatAmount

  const notes = editor.notes.trim() || null
  if (notes !== receipt.notes) body.notes = notes

  if (receipt.status !== 'linked' && editor.status !== receipt.status) body.status = editor.status

  const currentFilename = receiptCurrentFilename(receipt)
  const renameFilename = editor.renameFilename.trim()
  if (currentFilename && renameFilename && renameFilename !== currentFilename) {
    body.rename_filename = renameFilename
  }

  return body
}

function statusTone(status: ReceiptItem['status']) {
  return STATUS_STYLE[status] ?? STATUS_STYLE.pending
}

function documentTypeLabel(documentType: ReceiptDocumentType | null | undefined): string {
  return documentType ? DOCUMENT_TYPE_LABEL[documentType] : 'Typ offen'
}

function QueueMetric({ label, value, tone }: { label: string; value: number; tone: 'pending' | 'verified' | 'linked' }) {
  const style = STATUS_STYLE[tone]
  return (
    <div
      className="rounded-[var(--radius-card)] px-3 py-3"
      style={{ border: '1px solid var(--color-border)', background: 'var(--color-surface-raised)' }}
    >
      <div className="text-xs font-semibold" style={{ color: style.color }}>{label}</div>
      <div className="text-xl font-semibold mt-1" style={{ color: 'var(--color-text-primary)' }}>
        {value.toLocaleString('de-DE')}
      </div>
    </div>
  )
}

function connectorTone(status: ReceiptSourceSearchPlan['connectorStatus']) {
  if (status === 'ready') return { bg: 'var(--status-active-bg)', color: 'var(--status-active-fg)' }
  if (status === 'error') return { bg: 'var(--color-surface)', color: 'var(--color-danger)' }
  if (status === 'configured') return { bg: 'var(--status-paused-bg)', color: 'var(--status-paused-fg)' }
  return { bg: 'var(--color-surface-raised)', color: 'var(--color-text-muted)' }
}

function sourceIcon(service: ReceiptSourceSearchPlan['service']) {
  if (service === 'gmail') return <Mail size={15} />
  if (service === 'hubspot') return <Building2 size={15} />
  return <Folder size={15} />
}

export default function ReceiptsPage() {
  const { selectedYear } = useAppStore()
  const [searchParams] = useSearchParams()
  const initialStatus = searchParams.get('status')
  const requestedReceiptId = searchParams.get('receipt_id')?.trim() || null
  const shouldAutoSearch = searchParams.get('auto_source_search') === '1'
  const includeUndated = searchParams.get('include_undated') === '1'
  const [filters, setFilters] = useState<Record<string, string>>(() => (
    initialStatus ? { status: initialStatus } : ({} as Record<string, string>)
  ))
  const [selectedReceiptId, setSelectedReceiptId] = useState<string | null>(null)
  const [editor, setEditor] = useState<ReceiptEditorState | null>(null)
  const [feedback, setFeedback] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [showForm, setShowForm] = useState(false)
  const [sourceSearchResults, setSourceSearchResults] = useState<Partial<Record<ReceiptSourceSearchService, ReceiptSourceSearchResult>>>({})
  const [sourceSearchErrors, setSourceSearchErrors] = useState<Partial<Record<ReceiptSourceSearchService, string>>>({})
  const [activeSourceSearch, setActiveSourceSearch] = useState<ReceiptSourceSearchService | null>(null)
  const selectedReceiptRef = useRef<string | null>(null)
  const autoSearchReceiptRef = useRef<string | null>(null)
  const sourceSearchSectionRef = useRef<HTMLDivElement | null>(null)

  const { data: vendors = [] } = useVendorsQuery({})
  const { data: integrations = [] } = useIntegrationsQuery()
  const { data: bookingPool = [] } = useBookingsQuery({ year: selectedYear, status: 'matched' })
  const updateReceipt = useUpdateReceipt()
  const linkReceiptToBooking = useLinkReceiptToBooking()
  const sourceSearch = useReceiptSourceSearch()
  const sourceImport = useReceiptSourceImport()
  const { data = [], isLoading, isError, refetch, isFetching } = useReceiptsQuery({
    status: (filters.status as ReceiptItem['status'] | '') || '',
    year: selectedYear,
    includeUndated,
  })

  const bookingSearch = searchParams.toString()
  const bookingContext = useMemo(
    () => parseReceiptBookingContext(new URLSearchParams(bookingSearch)),
    [bookingSearch],
  )
  const bookingInitialValues = useMemo(
    () => bookingContext ? receiptInitialValuesFromBookingContext(bookingContext) : undefined,
    [bookingContext],
  )

  const orderedReceipts = useMemo(() => {
    return [...data].sort((a, b) => {
      const statusWeight = { pending: 0, verified: 1, linked: 2 } as const
      const byStatus = statusWeight[a.status] - statusWeight[b.status]
      if (byStatus !== 0) return byStatus
      const aDate = a.document_date || a.booking_context?.booking_date || a.created_at
      const bDate = b.document_date || b.booking_context?.booking_date || b.created_at
      return bDate.localeCompare(aDate)
    })
  }, [data])

  const queueCounts = useMemo(() => ({
    pending: orderedReceipts.filter((item) => item.status === 'pending').length,
    verified: orderedReceipts.filter((item) => item.status === 'verified').length,
    linked: orderedReceipts.filter((item) => item.status === 'linked').length,
  }), [orderedReceipts])

  const selectedReceipt = useMemo(
    () => orderedReceipts.find((receipt) => receipt.id === selectedReceiptId) ?? null,
    [orderedReceipts, selectedReceiptId],
  )

  useEffect(() => {
    if (bookingContext) setShowForm(true)
  }, [bookingContext])

  useEffect(() => {
    if (initialStatus) {
      setFilters((prev) => (prev.status === initialStatus ? prev : { ...prev, status: initialStatus }))
    }
  }, [initialStatus])

  useEffect(() => {
    if (requestedReceiptId && orderedReceipts.some((receipt) => receipt.id === requestedReceiptId)) {
      setSelectedReceiptId((current) => current === requestedReceiptId ? current : requestedReceiptId)
      return
    }
    if (orderedReceipts.length === 0) {
      setSelectedReceiptId(null)
      return
    }
    if (selectedReceiptId && orderedReceipts.some((receipt) => receipt.id === selectedReceiptId)) {
      return
    }
    const nextSelection = orderedReceipts.find((receipt) => receipt.status === 'pending') ?? orderedReceipts[0]
    setSelectedReceiptId(nextSelection.id)
  }, [orderedReceipts, requestedReceiptId, selectedReceiptId])

  useEffect(() => {
    if (!selectedReceipt) {
      setEditor(null)
      selectedReceiptRef.current = null
      setSourceSearchResults({})
      setSourceSearchErrors({})
      setActiveSourceSearch(null)
      return
    }
    selectedReceiptRef.current = selectedReceipt.id
    setEditor(editorStateFromReceipt(selectedReceipt))
    setFeedback(null)
    setError(null)
    setSourceSearchResults({})
    setSourceSearchErrors({})
    setActiveSourceSearch(null)
  }, [selectedReceipt])

  const handleRefresh = useCallback(() => {
    setFeedback(null)
    setError(null)
    refetch()
  }, [refetch])

  const handleSave = useCallback(async () => {
    if (!selectedReceipt || !editor || updateReceipt.isPending) return
    const body = buildReceiptUpdateBody(selectedReceipt, editor)
    if (Object.keys(body).length === 0) {
      setFeedback('Keine Änderungen zum Speichern.')
      setError(null)
      return
    }

    setFeedback(null)
    setError(null)
    try {
      const updated = await updateReceipt.mutateAsync({ receiptId: selectedReceipt.id, body })
      setSelectedReceiptId(updated.id)
      setEditor(editorStateFromReceipt(updated))
      setFeedback('Beleg-Review gespeichert.')
    } catch (saveError) {
      setError(saveError instanceof Error ? saveError.message : 'Beleg konnte nicht gespeichert werden.')
    }
  }, [editor, selectedReceipt, updateReceipt])

  const suggestedFilename = selectedReceipt ? receiptSuggestedFilename(selectedReceipt) : null
  const sourceSearchPlans = useMemo(
    () => selectedReceipt ? buildReceiptSourceSearchPlans(selectedReceipt, integrations) : [],
    [integrations, selectedReceipt],
  )
  const assignmentSuggestions = useMemo(
    () => selectedReceipt ? buildReceiptAssignmentSuggestions(selectedReceipt, bookingPool) : [],
    [bookingPool, selectedReceipt],
  )
  const eligibleBookingCount = useMemo(
    () => bookingPool.filter((booking) => booking.status === 'matched' && booking.has_expense && !booking.receipt_id).length,
    [bookingPool],
  )
  const sourceSearchFlowActive = Boolean(shouldAutoSearch && selectedReceipt && requestedReceiptId === selectedReceipt.id)
  const autoSearchServices = useMemo(
    () => sourceSearchPlans
      .filter((plan) => plan.inAppSearchAvailable)
      .map((plan) => plan.service as ReceiptSourceSearchService),
    [sourceSearchPlans],
  )
  const loadedSourceSearchCount = useMemo(
    () => sourceSearchPlans.filter((plan) => Boolean(sourceSearchResults[plan.service as ReceiptSourceSearchService])).length,
    [sourceSearchPlans, sourceSearchResults],
  )

  const handleCopySourceQuery = useCallback(async (query: string) => {
    if (!navigator.clipboard?.writeText) {
      setError('Zwischenablage ist in diesem Browser nicht verfügbar.')
      return
    }
    try {
      await navigator.clipboard.writeText(query)
      setFeedback('Suchbegriff in die Zwischenablage kopiert.')
      setError(null)
    } catch {
      setError('Suchbegriff konnte nicht kopiert werden.')
    }
  }, [])

  const handleOpenSourceUrl = useCallback((url: string) => {
    window.open(url, '_blank', 'noopener,noreferrer')
  }, [])

  const handleRunSourceSearch = useCallback(async (service: ReceiptSourceSearchService) => {
    if (!selectedReceipt) return
    const receiptId = selectedReceipt.id
    setSourceSearchResults((prev) => {
      const next = { ...prev }
      delete next[service]
      return next
    })
    setSourceSearchErrors((prev) => ({ ...prev, [service]: '' }))
    setActiveSourceSearch(service)
    try {
      const result = await sourceSearch.mutateAsync({ receiptId, service })
      if (selectedReceiptRef.current !== receiptId) return
      setSourceSearchResults((prev) => ({ ...prev, [service]: result }))
      setSourceSearchErrors((prev) => ({ ...prev, [service]: '' }))
    } catch (err) {
      if (selectedReceiptRef.current !== receiptId) return
      const message = err instanceof Error ? err.message : 'Trefferliste konnte nicht geladen werden.'
      setSourceSearchResults((prev) => {
        const next = { ...prev }
        delete next[service]
        return next
      })
      setSourceSearchErrors((prev) => ({ ...prev, [service]: message }))
    } finally {
      if (selectedReceiptRef.current === receiptId) {
        setActiveSourceSearch((current) => (current === service ? null : current))
      }
    }
  }, [selectedReceipt, sourceSearch])

  useEffect(() => {
    if (!shouldAutoSearch || !selectedReceipt) return
    if (autoSearchReceiptRef.current === selectedReceipt.id) return

    autoSearchReceiptRef.current = selectedReceipt.id

    if (autoSearchServices.length === 0) {
      setFeedback('Beleg ist angelegt. Verbinde Gmail oder Google Drive, um hier direkt Treffer zu laden.')
      return
    }

    void Promise.all(autoSearchServices.map(async (service) => {
      try {
        await handleRunSourceSearch(service)
      } catch {
        // Fehler landen bereits im lokalen Suchzustand.
      }
    }))
  }, [autoSearchServices, handleRunSourceSearch, selectedReceipt, shouldAutoSearch])

  useEffect(() => {
    if (!sourceSearchFlowActive || !sourceSearchSectionRef.current) return
    sourceSearchSectionRef.current.scrollIntoView({ block: 'start', behavior: 'smooth' })
  }, [loadedSourceSearchCount, sourceSearchFlowActive])

  const handleImportSourceHit = useCallback(async (service: 'google_drive' | 'gmail', hitId: string) => {
    if (!selectedReceipt) return
    setFeedback(null)
    setError(null)
    try {
      const result = await sourceImport.mutateAsync({
        receiptId: selectedReceipt.id,
        service,
        hitId,
      })
      setFeedback(result.note)
      setSourceSearchResults((prev) => {
        const next = { ...prev }
        delete next[service]
        return next
      })
      await refetch()
    } catch (importError) {
      setError(importError instanceof Error ? importError.message : 'Treffer konnte nicht importiert werden.')
    }
  }, [refetch, selectedReceipt, sourceImport])

  const handleLinkBooking = useCallback(async (bookingId: string) => {
    if (!selectedReceipt) return
    setFeedback(null)
    setError(null)
    try {
      const result = await linkReceiptToBooking.mutateAsync({
        receiptId: selectedReceipt.id,
        bookingId,
      })
      setSelectedReceiptId(result.receipt.id)
      setFeedback(result.note)
      await refetch()
    } catch (linkError) {
      setError(linkError instanceof Error ? linkError.message : 'Beleg konnte nicht verknüpft werden.')
    }
  }, [linkReceiptToBooking, refetch, selectedReceipt])

  return (
    <PageContainer
      title="Belege"
      description={includeUndated
        ? `Beleg-Review-Queue ${selectedYear} inklusive undatierter Inbox-Belege`
        : `Beleg-Review-Queue ${selectedYear} für pending, geprüfte und verknüpfte Belege`}
      actions={
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={handleRefresh}
            style={{
              height: 36,
              padding: '0 12px',
              border: '1px solid var(--color-border)',
              borderRadius: 'var(--radius-md)',
              background: 'var(--color-surface)',
              color: 'var(--color-text-secondary)',
              cursor: 'pointer',
              display: 'inline-flex',
              alignItems: 'center',
              gap: 6,
            }}
          >
            <RefreshCw size={14} className={isFetching ? 'animate-spin' : ''} />
            Aktualisieren
          </button>
          <button
            onClick={() => setShowForm(true)}
            style={{ height: 36, padding: '0 14px', background: 'var(--color-cta-bg)', color: 'var(--color-cta-fg)', border: 'none', borderRadius: 6, cursor: 'pointer', fontSize: 14, fontWeight: 600 }}
          >
            + Neuer Beleg
          </button>
        </div>
      }
    >
      {isError && (
        <div
          className="rounded-[var(--radius-card)] px-4 py-3 text-sm mb-4"
          style={{ background: 'var(--color-surface)', color: 'var(--color-danger)', border: '1px solid var(--color-border)' }}
        >
          Backend nicht erreichbar.
        </div>
      )}

      <div className="flex flex-col gap-4">
        {sourceSearchFlowActive && selectedReceipt?.booking_context && (
          <div
            className="rounded-[var(--radius-card)] px-4 py-4"
            style={{ background: 'var(--status-active-bg)', border: '1px solid var(--color-border)' }}
          >
            <div className="flex flex-col md:flex-row md:items-start md:justify-between gap-3">
              <div>
                <div className="text-sm font-semibold" style={{ color: 'var(--status-active-fg)' }}>
                  Quellensuche aus der Belegzentrale
                </div>
                <div className="text-sm mt-1" style={{ color: 'var(--color-text-primary)' }}>
                  {selectedReceipt.booking_context.counterparty} · {fmtCurrency(selectedReceipt.booking_context.amount)}
                </div>
                <div className="text-xs mt-1" style={{ color: 'var(--color-text-secondary)' }}>
                  Pending-Beleg ist angelegt. Suche jetzt direkt in Gmail und Google Drive nach passenden Nachweisen.
                </div>
              </div>
              <div className="flex flex-wrap gap-2">
                <Link
                  to={ROUTES.documents}
                  style={{
                    height: 32,
                    padding: '0 10px',
                    border: '1px solid var(--color-border)',
                    borderRadius: 'var(--radius-md)',
                    background: 'var(--color-surface)',
                    color: 'var(--color-text-secondary)',
                    textDecoration: 'none',
                    display: 'inline-flex',
                    alignItems: 'center',
                    gap: 6,
                    fontSize: 12,
                    fontWeight: 600,
                  }}
                >
                  Zur Belegzentrale
                </Link>
                <button
                  type="button"
                  onClick={() => sourceSearchSectionRef.current?.scrollIntoView({ block: 'start', behavior: 'smooth' })}
                  style={{
                    height: 32,
                    padding: '0 10px',
                    border: '1px solid var(--color-border)',
                    borderRadius: 'var(--radius-md)',
                    background: 'var(--color-surface)',
                    color: 'var(--color-text-secondary)',
                    display: 'inline-flex',
                    alignItems: 'center',
                    gap: 6,
                    fontSize: 12,
                    fontWeight: 600,
                    cursor: 'pointer',
                  }}
                >
                  <Search size={13} />
                  Zur Quellensuche
                </button>
              </div>
            </div>
          </div>
        )}

        <FilterBar
          filters={FILTER_CONFIG}
          values={filters}
          onChange={(key, value) => setFilters((prev) => ({ ...prev, [key]: value }))}
        />

        <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
          <QueueMetric label="Ausstehend" value={queueCounts.pending} tone="pending" />
          <QueueMetric label="Geprüft" value={queueCounts.verified} tone="verified" />
          <QueueMetric label="Verknüpft" value={queueCounts.linked} tone="linked" />
        </div>

        <div className="grid grid-cols-1 xl:grid-cols-[minmax(0,0.95fr)_minmax(360px,0.85fr)] gap-4 items-start">
          <section
            className="rounded-[var(--radius-card)] overflow-hidden"
            style={{ border: '1px solid var(--color-border)', background: 'var(--color-surface)' }}
          >
            <div
              className="px-4 py-3 flex items-center justify-between gap-3"
              style={{ borderBottom: '1px solid var(--color-border)', background: 'var(--color-surface-raised)' }}
            >
              <div>
                <div className="text-sm font-semibold" style={{ color: 'var(--color-text-primary)' }}>Review-Queue</div>
                <div className="text-xs" style={{ color: 'var(--color-text-muted)' }}>
                  {orderedReceipts.length.toLocaleString('de-DE')} Belege im aktuellen Scope
                </div>
              </div>
              <Link
                to={ROUTES.documents}
                className="text-xs font-medium"
                style={{ color: 'var(--color-accent-text)', textDecoration: 'none' }}
              >
                Zur Belegzentrale
              </Link>
            </div>

            {!isLoading && orderedReceipts.length === 0 ? (
              <div className="flex flex-col items-center justify-center gap-3 py-16" style={{ color: 'var(--color-text-muted)' }}>
                <Folder size={32} style={{ opacity: 0.4 }} />
                <p className="text-sm font-medium" style={{ color: 'var(--color-text-secondary)' }}>
                  Keine Belege für diese Filter
                </p>
                <p className="text-xs text-center" style={{ maxWidth: 340 }}>
                  Lade Belege über die Bulk-Beleg-Inbox hoch oder lege einen Einzelbeleg manuell an.
                </p>
              </div>
            ) : (
              <div className="divide-y" style={{ borderColor: 'var(--color-border)' }}>
                {orderedReceipts.map((receipt) => {
                  const active = receipt.id === selectedReceiptId
                  const tone = statusTone(receipt.status)
                  const title = receiptQueueTitle(receipt)
                  const currentFilename = receiptCurrentFilename(receipt)
                  return (
                    <button
                      key={receipt.id}
                      type="button"
                      onClick={() => setSelectedReceiptId(receipt.id)}
                      className="w-full text-left px-4 py-3"
                      style={{
                        background: active ? 'var(--status-active-bg)' : 'transparent',
                        cursor: 'pointer',
                      }}
                    >
                      <div className="flex items-start justify-between gap-3">
                        <div className="min-w-0">
                          <div className="text-sm font-semibold truncate" style={{ color: 'var(--color-text-primary)' }}>
                            {title}
                          </div>
                          <div className="text-xs mt-1" style={{ color: 'var(--color-text-muted)' }}>
                            {receiptSourceLabel(receipt)}
                            {currentFilename ? ` · ${currentFilename}` : ''}
                          </div>
                          <div className="text-xs mt-1" style={{ color: 'var(--color-text-secondary)' }}>
                            {documentTypeLabel(receipt.document_type)}
                            {' · '}
                            {fmtDate(receipt.document_date || receipt.booking_context?.booking_date || null)}
                            {' · '}
                            {fmtCurrency(receipt.gross_amount ?? Math.abs(receipt.booking_context?.amount ?? 0))}
                            {receipt.booking_context?.counterparty ? ` · ${receipt.booking_context.counterparty}` : ''}
                          </div>
                        </div>
                        <span
                          style={{
                            fontSize: 11,
                            fontWeight: 600,
                            padding: '2px 7px',
                            borderRadius: 5,
                            background: tone.bg,
                            color: tone.color,
                            whiteSpace: 'nowrap',
                          }}
                        >
                          {tone.label}
                        </span>
                      </div>
                    </button>
                  )
                })}
              </div>
            )}
          </section>

          <section
            className="rounded-[var(--radius-card)] p-4"
            style={{ border: '1px solid var(--color-border)', background: 'var(--color-surface)' }}
          >
            {!selectedReceipt || !editor ? (
              <div className="py-8 text-sm" style={{ color: 'var(--color-text-muted)' }}>
                Wähle links einen Beleg aus, um Herkunft, Dateiname und Zuordnungs-Kontext zu prüfen.
              </div>
            ) : (
              <div className="flex flex-col gap-4">
                <div>
                  <div className="flex items-start justify-between gap-3">
                    <div>
                      <div className="text-sm font-semibold" style={{ color: 'var(--color-text-primary)' }}>
                        {receiptQueueTitle(selectedReceipt)}
                      </div>
                      <div className="text-xs mt-1" style={{ color: 'var(--color-text-muted)' }}>
                        {selectedReceipt.id} · {receiptSourceLabel(selectedReceipt)}
                      </div>
                    </div>
                    <span
                      style={{
                        fontSize: 11,
                        fontWeight: 600,
                        padding: '2px 7px',
                        borderRadius: 5,
                        background: statusTone(selectedReceipt.status).bg,
                        color: statusTone(selectedReceipt.status).color,
                      }}
                    >
                      {statusTone(selectedReceipt.status).label}
                    </span>
                  </div>
                </div>

                <div
                  ref={sourceSearchSectionRef}
                  className="rounded-[var(--radius-card)] p-3"
                  style={{
                    background: sourceSearchFlowActive ? 'var(--status-active-bg)' : 'var(--color-surface-raised)',
                    border: '1px solid var(--color-border)',
                  }}
                >
                  <div className="flex items-center justify-between gap-3">
                    <div className="flex items-center gap-2 text-sm font-semibold" style={{ color: 'var(--color-text-primary)' }}>
                      <ExternalLink size={15} />
                      Quellensuche
                    </div>
                    {sourceSearchFlowActive && (
                      <span
                        style={{
                          fontSize: 11,
                          fontWeight: 600,
                          padding: '2px 7px',
                          borderRadius: 5,
                          background: 'var(--color-surface)',
                          color: 'var(--status-active-fg)',
                          whiteSpace: 'nowrap',
                        }}
                      >
                        Suchmodus
                      </span>
                    )}
                  </div>
                  <div className="text-xs mt-2" style={{ color: 'var(--color-text-muted)' }}>
                    Öffnet die Originalquelle im Browser mit vorbefüllten Suchbegriffen. FYNESTRA schreibt dabei nichts in Gmail, Drive oder HubSpot zurück.
                  </div>
                  {sourceSearchFlowActive && (
                    <div
                      className="rounded-[var(--radius-card)] p-3 mt-3"
                      style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)' }}
                    >
                      <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                        <InfoPair label="Buchungs-ID" value={selectedReceipt.booking_context?.booking_id ?? selectedReceipt.id} mono />
                        <InfoPair label="Suchbereit" value={`${autoSearchServices.length} Quellen`} />
                        <InfoPair label="Geladene Trefferlisten" value={`${loadedSourceSearchCount}`} />
                      </div>
                    </div>
                  )}

                  <div className="grid grid-cols-1 gap-3 mt-3">
                    {sourceSearchPlans.map((plan) => {
                      const tone = connectorTone(plan.connectorStatus)
                      return (
                        <div
                          key={plan.service}
                          className="rounded-[var(--radius-card)] p-3"
                          style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)' }}
                        >
                          <div className="flex items-start justify-between gap-3">
                            <div>
                              <div className="flex items-center gap-2 text-sm font-semibold" style={{ color: 'var(--color-text-primary)' }}>
                                {sourceIcon(plan.service)}
                                {plan.label}
                              </div>
                              <div className="text-xs mt-1" style={{ color: 'var(--color-text-muted)' }}>
                                {plan.helperText}
                              </div>
                              <div className="text-xs mt-2" style={{ color: 'var(--color-text-muted)' }}>
                                {plan.inAppSearchLabel}
                              </div>
                            </div>
                            <div className="flex flex-col items-end gap-2">
                              <span
                                style={{
                                  fontSize: 11,
                                  fontWeight: 600,
                                  padding: '2px 7px',
                                  borderRadius: 5,
                                  background: tone.bg,
                                  color: tone.color,
                                  whiteSpace: 'nowrap',
                                }}
                              >
                                {plan.connectorLabel}
                              </span>
                              {plan.inAppSearchAvailable && (
                                <button
                                  type="button"
                                  onClick={() => handleRunSourceSearch(plan.service as ReceiptSourceSearchService)}
                                  disabled={activeSourceSearch === plan.service}
                                  style={{
                                    height: 30,
                                    padding: '0 10px',
                                    border: '1px solid var(--color-border)',
                                    borderRadius: 'var(--radius-md)',
                                    background: activeSourceSearch === plan.service ? 'var(--color-surface-raised)' : 'var(--color-surface)',
                                    color: 'var(--color-text-secondary)',
                                    cursor: activeSourceSearch === plan.service ? 'default' : 'pointer',
                                    display: 'inline-flex',
                                    alignItems: 'center',
                                    gap: 6,
                                    fontSize: 12,
                                    fontWeight: 600,
                                  }}
                                >
                                  <Search size={13} />
                                  {activeSourceSearch === plan.service ? 'Suche läuft...' : 'Treffer laden'}
                                </button>
                              )}
                            </div>
                          </div>

                          <div className="grid grid-cols-1 gap-2 mt-3">
                            {plan.queries.map((query) => (
                              <div
                                key={`${plan.service}-${query.id}`}
                                className="rounded-[var(--radius-card)] p-2"
                                style={{ background: 'var(--color-surface-raised)', border: '1px solid var(--color-border)' }}
                              >
                                <div className="text-xs font-semibold" style={{ color: 'var(--color-text-muted)' }}>{query.label}</div>
                                <div
                                  className="text-sm mt-1 break-all"
                                  style={{ color: 'var(--color-text-primary)', fontFamily: 'var(--font-mono, ui-monospace, monospace)' }}
                                >
                                  {query.query}
                                </div>
                                <div className="flex flex-wrap gap-2 mt-2">
                                  <button
                                    type="button"
                                    onClick={() => handleCopySourceQuery(query.query)}
                                    style={{
                                      height: 30,
                                      padding: '0 10px',
                                      border: '1px solid var(--color-border)',
                                      borderRadius: 'var(--radius-md)',
                                      background: 'var(--color-surface)',
                                      color: 'var(--color-text-secondary)',
                                      cursor: 'pointer',
                                      display: 'inline-flex',
                                      alignItems: 'center',
                                      gap: 6,
                                      fontSize: 12,
                                      fontWeight: 600,
                                    }}
                                  >
                                    <Copy size={13} />
                                    Kopieren
                                  </button>
                                  {query.openUrl ? (
                                    <button
                                      type="button"
                                      onClick={() => {
                                        if (query.openUrl) handleOpenSourceUrl(query.openUrl)
                                      }}
                                      style={{
                                        height: 30,
                                        padding: '0 10px',
                                        border: '1px solid var(--color-border)',
                                        borderRadius: 'var(--radius-md)',
                                        background: 'var(--color-surface)',
                                        color: 'var(--color-text-secondary)',
                                        cursor: 'pointer',
                                        display: 'inline-flex',
                                        alignItems: 'center',
                                        gap: 6,
                                        fontSize: 12,
                                        fontWeight: 600,
                                      }}
                                    >
                                      <ExternalLink size={13} />
                                      Suche öffnen
                                    </button>
                                  ) : (
                                    <button
                                      type="button"
                                      onClick={() => handleOpenSourceUrl(plan.launchHomeUrl)}
                                      style={{
                                        height: 30,
                                        padding: '0 10px',
                                        border: '1px solid var(--color-border)',
                                        borderRadius: 'var(--radius-md)',
                                        background: 'var(--color-surface)',
                                        color: 'var(--color-text-secondary)',
                                        cursor: 'pointer',
                                        display: 'inline-flex',
                                        alignItems: 'center',
                                        gap: 6,
                                        fontSize: 12,
                                        fontWeight: 600,
                                      }}
                                    >
                                      <ExternalLink size={13} />
                                      Quelle öffnen
                                    </button>
                                  )}
                                </div>
                              </div>
                            ))}
                          </div>

                          {sourceSearchErrors[plan.service as ReceiptSourceSearchService] && (
                            <div
                              className="rounded-[var(--radius-card)] p-2 mt-3 text-xs"
                              style={{ background: 'var(--color-surface-raised)', border: '1px solid var(--color-border)', color: 'var(--color-danger)' }}
                            >
                              {sourceSearchErrors[plan.service as ReceiptSourceSearchService]}
                            </div>
                          )}

                          {!plan.inAppSearchAvailable && (
                            <div
                              className="rounded-[var(--radius-card)] p-2 mt-3 text-xs"
                              style={{ background: 'var(--color-surface-raised)', border: '1px solid var(--color-border)', color: 'var(--color-text-muted)' }}
                            >
                              In-App-Trefferliste ist fuer diese Quelle in diesem Slice noch nicht aktiv.
                            </div>
                          )}

                          {sourceSearchResults[plan.service as ReceiptSourceSearchService] && (
                            <div
                              className="rounded-[var(--radius-card)] p-3 mt-3"
                              style={{ background: 'var(--color-surface-raised)', border: '1px solid var(--color-border)' }}
                            >
                              <div className="text-sm font-semibold" style={{ color: 'var(--color-text-primary)' }}>
                                {sourceSearchResults[plan.service as ReceiptSourceSearchService]?.scope_label}
                              </div>
                              <div className="flex flex-wrap gap-2 mt-2">
                                {sourceSearchResults[plan.service as ReceiptSourceSearchService]?.scope_terms.map((term) => (
                                  <span
                                    key={term}
                                    style={{
                                      fontSize: 11,
                                      fontWeight: 600,
                                      padding: '2px 7px',
                                      borderRadius: 5,
                                      background: 'var(--color-surface)',
                                      color: 'var(--color-text-muted)',
                                      border: '1px solid var(--color-border)',
                                    }}
                                  >
                                    {term}
                                  </span>
                                ))}
                              </div>
                              {sourceSearchResults[plan.service as ReceiptSourceSearchService]?.warning && (
                                <div className="text-xs mt-2" style={{ color: 'var(--color-text-muted)' }}>
                                  {sourceSearchResults[plan.service as ReceiptSourceSearchService]?.warning}
                                </div>
                              )}

                              {sourceSearchResults[plan.service as ReceiptSourceSearchService]?.hits.length === 0 ? (
                                <div className="text-xs mt-3" style={{ color: 'var(--color-text-muted)' }}>
                                  Keine Trefferkandidaten gefunden.
                                </div>
                              ) : (
                                <div className="grid grid-cols-1 gap-2 mt-3">
                                  {sourceSearchResults[plan.service as ReceiptSourceSearchService]?.hits.map((hit) => (
                                    <div
                                      key={hit.id}
                                      className="rounded-[var(--radius-card)] p-2"
                                      style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)' }}
                                    >
                                      <div className="flex items-start justify-between gap-3">
                                        <div>
                                          <div className="text-sm font-semibold" style={{ color: 'var(--color-text-primary)' }}>
                                            {hit.title}
                                          </div>
                                          {hit.subtitle && (
                                            <div className="text-xs mt-1" style={{ color: 'var(--color-text-muted)' }}>
                                              {hit.subtitle}
                                            </div>
                                          )}
                                        </div>
                                        {hit.open_url && (
                                          <button
                                            type="button"
                                            onClick={() => handleOpenSourceUrl(hit.open_url!)}
                                            style={{
                                              height: 28,
                                              padding: '0 9px',
                                              border: '1px solid var(--color-border)',
                                              borderRadius: 'var(--radius-md)',
                                              background: 'var(--color-surface-raised)',
                                              color: 'var(--color-text-secondary)',
                                              cursor: 'pointer',
                                              display: 'inline-flex',
                                              alignItems: 'center',
                                              gap: 6,
                                              fontSize: 12,
                                              fontWeight: 600,
                                              flexShrink: 0,
                                            }}
                                          >
                                            <ExternalLink size={12} />
                                            Öffnen
                                          </button>
                                        )}
                                      </div>

                                      <div className="flex flex-wrap gap-2 mt-2">
                                        <span
                                          style={{
                                            fontSize: 11,
                                            fontWeight: 600,
                                            padding: '2px 7px',
                                            borderRadius: 5,
                                            background: 'var(--color-surface-raised)',
                                            color: 'var(--color-text-muted)',
                                            border: '1px solid var(--color-border)',
                                          }}
                                        >
                                          Treffer über {hit.matched_on}
                                        </span>
                                        {hit.occurred_at && (
                                          <span
                                            style={{
                                              fontSize: 11,
                                              fontWeight: 600,
                                              padding: '2px 7px',
                                              borderRadius: 5,
                                              background: 'var(--color-surface-raised)',
                                              color: 'var(--color-text-muted)',
                                              border: '1px solid var(--color-border)',
                                            }}
                                          >
                                            {fmtDate(hit.occurred_at)}
                                          </span>
                                        )}
                                        {hit.mime_type && (
                                          <span
                                            style={{
                                              fontSize: 11,
                                              fontWeight: 600,
                                              padding: '2px 7px',
                                              borderRadius: 5,
                                              background: 'var(--color-surface-raised)',
                                              color: 'var(--color-text-muted)',
                                              border: '1px solid var(--color-border)',
                                            }}
                                          >
                                            {hit.mime_type}
                                          </span>
                                        )}
                                        {hit.import_supported ? (
                                          <button
                                            type="button"
                                            onClick={() => handleImportSourceHit(plan.service as 'google_drive' | 'gmail', hit.id)}
                                            disabled={sourceImport.isPending}
                                            style={{
                                              height: 28,
                                              padding: '0 9px',
                                              border: '1px solid var(--color-border)',
                                              borderRadius: 'var(--radius-md)',
                                              background: sourceImport.isPending ? 'var(--color-surface-raised)' : 'var(--color-surface-raised)',
                                              color: 'var(--color-text-secondary)',
                                              cursor: sourceImport.isPending ? 'default' : 'pointer',
                                              display: 'inline-flex',
                                              alignItems: 'center',
                                              gap: 6,
                                              fontSize: 12,
                                              fontWeight: 600,
                                            }}
                                          >
                                            <UploadCloud size={12} />
                                            {sourceImport.isPending ? 'Import läuft...' : 'In Inbox importieren'}
                                          </button>
                                        ) : hit.import_reason ? (
                                          <span
                                            style={{
                                              fontSize: 11,
                                              fontWeight: 600,
                                              padding: '2px 7px',
                                              borderRadius: 5,
                                              background: 'var(--color-surface-raised)',
                                              color: 'var(--color-text-muted)',
                                              border: '1px solid var(--color-border)',
                                            }}
                                          >
                                            {hit.import_reason}
                                          </span>
                                        ) : null}
                                      </div>
                                    </div>
                                  ))}
                                </div>
                              )}
                            </div>
                          )}
                        </div>
                      )
                    })}
                  </div>
                </div>

                <div
                  className="rounded-[var(--radius-card)] p-3"
                  style={{ background: 'var(--color-surface-raised)', border: '1px solid var(--color-border)' }}
                >
                  <div className="flex items-center gap-2 text-sm font-semibold" style={{ color: 'var(--color-text-primary)' }}>
                    <UploadCloud size={15} />
                    Import-Kontext
                  </div>
                  <div className="grid grid-cols-1 gap-3 mt-3">
                    <InfoPair label="Quelle" value={receiptSourceLabel(selectedReceipt)} />
                    <InfoPair label="Gespeicherte Datei" value={selectedReceipt.file_path ?? '-'} mono />
                    <InfoPair label="Originalpfad" value={selectedReceipt.upload_context?.original_path ?? '-'} mono />
                    <label style={{ fontSize: 13 }}>
                      <span style={{ display: 'block', fontWeight: 500, marginBottom: 4 }}>Dateiname</span>
                      <input
                        type="text"
                        value={editor.renameFilename}
                        onChange={(event) => setEditor((prev) => prev ? { ...prev, renameFilename: event.target.value } : prev)}
                        style={inputStyle}
                        placeholder="Rechnungsname.pdf"
                        disabled={!selectedReceipt.file_path || updateReceipt.isPending}
                      />
                    </label>
                    {suggestedFilename && (
                      <div className="rounded-[var(--radius-card)] px-3 py-2" style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)' }}>
                        <div className="text-xs font-semibold" style={{ color: 'var(--color-text-muted)' }}>Vorgeschlagenes Namensschema</div>
                        <div className="text-sm mt-1 break-all" style={{ color: 'var(--color-text-primary)' }}>{suggestedFilename}</div>
                        <button
                          type="button"
                          onClick={() => setEditor((prev) => prev ? { ...prev, renameFilename: suggestedFilename } : prev)}
                          disabled={updateReceipt.isPending}
                          className="mt-2"
                          style={{
                            height: 32,
                            padding: '0 10px',
                            border: '1px solid var(--color-border)',
                            borderRadius: 'var(--radius-md)',
                            background: 'var(--color-surface-raised)',
                            color: 'var(--color-text-secondary)',
                            cursor: updateReceipt.isPending ? 'wait' : 'pointer',
                            display: 'inline-flex',
                            alignItems: 'center',
                            gap: 6,
                          }}
                        >
                          <PencilLine size={14} />
                          Vorschlag übernehmen
                        </button>
                      </div>
                    )}
                  </div>
                </div>

                <div
                  className="rounded-[var(--radius-card)] p-3"
                  style={{ background: 'var(--color-surface-raised)', border: '1px solid var(--color-border)' }}
                >
                  <div className="flex items-center gap-2 text-sm font-semibold" style={{ color: 'var(--color-text-primary)' }}>
                    <Link2 size={15} />
                    Receipt-Kontext
                  </div>
                  {selectedReceipt.booking_context ? (
                    <div className="grid grid-cols-1 gap-3 mt-3">
                      <InfoPair label="Buchungs-ID" value={selectedReceipt.booking_context.booking_id} mono />
                      <InfoPair label="Kontobewegung" value={`${fmtDate(selectedReceipt.booking_context.booking_date)} · ${selectedReceipt.booking_context.counterparty}`} />
                      <InfoPair label="Verwendungszweck" value={selectedReceipt.booking_context.purpose || '-'} />
                      <InfoPair label="Bankbetrag" value={fmtCurrency(selectedReceipt.booking_context.amount)} />
                    </div>
                  ) : (
                    <div className="text-sm mt-3" style={{ color: 'var(--color-text-muted)' }}>
                      Dieser Beleg ist noch keiner bestehenden Kontobewegung zugeordnet.
                    </div>
                  )}
                </div>

                <div
                  className="rounded-[var(--radius-card)] p-3"
                  style={{ background: 'var(--color-surface-raised)', border: '1px solid var(--color-border)' }}
                >
                  <div className="text-sm font-semibold" style={{ color: 'var(--color-text-primary)' }}>
                    Weiterverarbeiten
                  </div>
                  <div className="grid grid-cols-1 gap-3 mt-3">
                    {selectedReceipt.upload_context?.review_receipt_id && (
                      <div className="rounded-[var(--radius-card)] p-3" style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)' }}>
                        <div className="text-xs font-semibold" style={{ color: 'var(--color-text-muted)' }}>Ursprung der Belegsuche</div>
                        <div className="text-sm mt-1" style={{ color: 'var(--color-text-primary)' }}>
                          Importiert aus der Belegsuche von Receipt {selectedReceipt.upload_context.review_receipt_id}.
                        </div>
                        <button
                          type="button"
                          onClick={() => setSelectedReceiptId(selectedReceipt.upload_context?.review_receipt_id ?? null)}
                          className="mt-2"
                          style={{
                            height: 32,
                            padding: '0 10px',
                            border: '1px solid var(--color-border)',
                            borderRadius: 'var(--radius-md)',
                            background: 'var(--color-surface-raised)',
                            color: 'var(--color-text-secondary)',
                            cursor: 'pointer',
                            display: 'inline-flex',
                            alignItems: 'center',
                            gap: 6,
                          }}
                        >
                          <ExternalLink size={14} />
                          Ursprungsbeleg öffnen
                        </button>
                      </div>
                    )}

                    {selectedReceipt.status === 'linked' ? (
                      <div className="text-sm" style={{ color: 'var(--color-text-muted)' }}>
                        Dieser Beleg ist bereits verknüpft. Eine neue Zuordnung wird hier bewusst nicht mehr angeboten.
                      </div>
                    ) : (
                      <div className="rounded-[var(--radius-card)] p-3" style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)' }}>
                        <div className="flex items-start justify-between gap-3">
                          <div>
                            <div className="text-sm font-semibold" style={{ color: 'var(--color-text-primary)' }}>
                              Offene Kontobewegung auswählen
                            </div>
                            <div className="text-xs mt-1" style={{ color: 'var(--color-text-muted)' }}>
                              Es werden nur echte matched-Buchungen mit vorhandener Expense, aber noch ohne Receipt-Link angeboten.
                            </div>
                          </div>
                          <span className="text-xs font-semibold" style={{ color: 'var(--color-text-muted)' }}>
                            {eligibleBookingCount.toLocaleString('de-DE')} offen
                          </span>
                        </div>

                        <div className="grid grid-cols-1 gap-2 mt-3">
                          {assignmentSuggestions.length === 0 ? (
                            <div className="text-sm" style={{ color: 'var(--color-text-muted)' }}>
                              Noch keine sinnvolle Zuordnung aus dem aktuellen Jahres-Scope gefunden.
                            </div>
                          ) : (
                            assignmentSuggestions.map(({ booking, reasons, score }) => (
                              <button
                                key={booking.id}
                                type="button"
                                onClick={() => handleLinkBooking(booking.id)}
                                disabled={linkReceiptToBooking.isPending}
                                className="w-full text-left rounded-[var(--radius-card)] p-3"
                                style={{
                                  background: 'var(--color-surface-raised)',
                                  border: '1px solid var(--color-border)',
                                  cursor: linkReceiptToBooking.isPending ? 'wait' : 'pointer',
                                }}
                              >
                                <div className="flex items-start justify-between gap-3">
                                  <div className="min-w-0">
                                    <div className="text-sm font-semibold truncate" style={{ color: 'var(--color-text-primary)' }}>
                                      {booking.counterparty || 'Kontobewegung'}
                                    </div>
                                    <div className="text-xs mt-1" style={{ color: 'var(--color-text-secondary)' }}>
                                      {fmtDate(booking.date)} · {fmtCurrency(booking.amount)} · {booking.id}
                                    </div>
                                    <div className="text-xs mt-1" style={{ color: 'var(--color-text-muted)' }}>
                                      {booking.purpose || 'Kein Verwendungszweck'}
                                    </div>
                                    <div className="text-xs mt-2" style={{ color: 'var(--color-text-muted)' }}>
                                      {reasons.length > 0 ? reasons.join(' · ') : 'Offene matched-Kontobewegung'}
                                    </div>
                                    {booking.open_receipt_task_id && (
                                      <div className="text-xs mt-1" style={{ color: 'var(--color-text-secondary)' }}>
                                        Offene Belegaufgabe: {booking.open_receipt_task_id}
                                        {booking.open_receipt_task_note ? ` · ${booking.open_receipt_task_note}` : ''}
                                      </div>
                                    )}
                                  </div>
                                  <span
                                    style={{
                                      fontSize: 11,
                                      fontWeight: 600,
                                      padding: '2px 7px',
                                      borderRadius: 5,
                                      background: 'var(--status-paused-bg)',
                                      color: 'var(--status-paused-fg)',
                                      whiteSpace: 'nowrap',
                                    }}
                                  >
                                    Score {score}
                                  </span>
                                </div>
                              </button>
                            ))
                          )}
                        </div>
                      </div>
                    )}
                  </div>
                </div>

                <div
                  className="rounded-[var(--radius-card)] p-3"
                  style={{ background: 'var(--color-surface-raised)', border: '1px solid var(--color-border)' }}
                >
                  <div className="text-sm font-semibold" style={{ color: 'var(--color-text-primary)' }}>
                    Belegdaten pflegen
                  </div>

                  <div className="grid grid-cols-1 gap-3 mt-3">
                    <label style={{ fontSize: 13 }}>
                      <span style={{ display: 'block', fontWeight: 500, marginBottom: 4 }}>Status</span>
                      <select
                        value={selectedReceipt.status === 'linked' ? 'verified' : editor.status}
                        onChange={(event) => setEditor((prev) => prev ? { ...prev, status: event.target.value as EditableReceiptStatus } : prev)}
                        style={inputStyle}
                        disabled={selectedReceipt.status === 'linked' || updateReceipt.isPending}
                      >
                        <option value="pending">Ausstehend</option>
                        <option value="verified">Geprüft</option>
                      </select>
                    </label>

                    <label style={{ fontSize: 13 }}>
                      <span style={{ display: 'block', fontWeight: 500, marginBottom: 4 }}>Lieferant</span>
                      <select
                        value={editor.vendorId}
                        onChange={(event) => setEditor((prev) => prev ? { ...prev, vendorId: event.target.value } : prev)}
                        style={inputStyle}
                        disabled={updateReceipt.isPending}
                      >
                        <option value="">- kein Lieferant -</option>
                        {vendors.filter((vendor) => vendor.status === 'active').map((vendor) => (
                          <option key={vendor.id} value={vendor.id}>{vendor.name}</option>
                        ))}
                      </select>
                    </label>

                    <label style={{ fontSize: 13 }}>
                      <span style={{ display: 'block', fontWeight: 500, marginBottom: 4 }}>Belegtyp</span>
                      <select
                        value={editor.documentType}
                        onChange={(event) => setEditor((prev) => prev ? { ...prev, documentType: event.target.value as ReceiptDocumentType | '' } : prev)}
                        style={inputStyle}
                        disabled={updateReceipt.isPending}
                      >
                        <option value="">Noch nicht gesetzt</option>
                        {DOCUMENT_TYPE_OPTIONS.map((option) => (
                          <option key={option.value} value={option.value}>{option.label}</option>
                        ))}
                      </select>
                    </label>

                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                      <label style={{ fontSize: 13 }}>
                        <span style={{ display: 'block', fontWeight: 500, marginBottom: 4 }}>Belegdatum</span>
                        <input
                          type="date"
                          value={editor.documentDate}
                          onChange={(event) => setEditor((prev) => prev ? { ...prev, documentDate: event.target.value } : prev)}
                          style={inputStyle}
                          disabled={updateReceipt.isPending}
                        />
                      </label>
                      <label style={{ fontSize: 13 }}>
                        <span style={{ display: 'block', fontWeight: 500, marginBottom: 4 }}>Rechnungs-Nr.</span>
                        <input
                          type="text"
                          value={editor.invoiceNumber}
                          onChange={(event) => setEditor((prev) => prev ? { ...prev, invoiceNumber: event.target.value } : prev)}
                          style={inputStyle}
                          placeholder="RE-2026-001"
                          disabled={updateReceipt.isPending}
                        />
                      </label>
                    </div>

                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                      <label style={{ fontSize: 13 }}>
                        <span style={{ display: 'block', fontWeight: 500, marginBottom: 4 }}>Brutto (€)</span>
                        <input
                          type="text"
                          value={editor.grossAmount}
                          onChange={(event) => setEditor((prev) => prev ? { ...prev, grossAmount: event.target.value } : prev)}
                          style={inputStyle}
                          placeholder="119,00"
                          disabled={updateReceipt.isPending}
                        />
                      </label>
                      <label style={{ fontSize: 13 }}>
                        <span style={{ display: 'block', fontWeight: 500, marginBottom: 4 }}>MwSt (€)</span>
                        <input
                          type="text"
                          value={editor.vatAmount}
                          onChange={(event) => setEditor((prev) => prev ? { ...prev, vatAmount: event.target.value } : prev)}
                          style={inputStyle}
                          placeholder="19,00"
                          disabled={updateReceipt.isPending}
                        />
                      </label>
                    </div>

                    <label style={{ fontSize: 13 }}>
                      <span style={{ display: 'block', fontWeight: 500, marginBottom: 4 }}>Notizen</span>
                      <textarea
                        value={editor.notes}
                        onChange={(event) => setEditor((prev) => prev ? { ...prev, notes: event.target.value } : prev)}
                        rows={4}
                        style={{ ...inputStyle, resize: 'vertical' }}
                        placeholder="Interner Review-Kontext oder Belegnotiz"
                        disabled={updateReceipt.isPending}
                      />
                    </label>
                  </div>
                </div>

                {error && <div className="text-sm" style={{ color: 'var(--color-danger)' }}>{error}</div>}
                {feedback && <div className="text-sm" style={{ color: 'var(--status-active-fg)' }}>{feedback}</div>}

                <div className="flex items-center justify-end gap-2">
                  <button
                    type="button"
                    onClick={() => selectedReceipt && setEditor(editorStateFromReceipt(selectedReceipt))}
                    disabled={updateReceipt.isPending}
                    style={{
                      height: 36,
                      padding: '0 12px',
                      border: '1px solid var(--color-border)',
                      borderRadius: 'var(--radius-md)',
                      background: 'var(--color-surface)',
                      color: 'var(--color-text-secondary)',
                      cursor: updateReceipt.isPending ? 'wait' : 'pointer',
                    }}
                  >
                    Zurücksetzen
                  </button>
                  <button
                    type="button"
                    onClick={handleSave}
                    disabled={updateReceipt.isPending}
                    style={{
                      height: 36,
                      padding: '0 14px',
                      border: 'none',
                      borderRadius: 6,
                      background: 'var(--color-cta-bg)',
                      color: 'var(--color-cta-fg)',
                      cursor: updateReceipt.isPending ? 'wait' : 'pointer',
                      fontWeight: 600,
                    }}
                  >
                    {updateReceipt.isPending ? 'Speichert...' : 'Beleg speichern'}
                  </button>
                </div>
              </div>
            )}
          </section>
        </div>
      </div>

      {showForm && (
        <ReceiptForm
          key={bookingContext?.bookingId ?? 'new-receipt'}
          vendors={vendors}
          initialValues={bookingInitialValues}
          bookingContext={bookingContext}
          onSaved={(receipt) => {
            setShowForm(false)
            setSelectedReceiptId(receipt.id)
            handleRefresh()
          }}
          onClose={() => setShowForm(false)}
        />
      )}
    </PageContainer>
  )
}

function InfoPair({ label, value, mono = false }: { label: string; value: string; mono?: boolean }) {
  return (
    <div>
      <div className="text-xs font-semibold" style={{ color: 'var(--color-text-muted)' }}>{label}</div>
      <div
        className="text-sm mt-1 break-all"
        style={{ color: 'var(--color-text-primary)', fontFamily: mono ? 'var(--font-mono, ui-monospace, monospace)' : undefined }}
      >
        {value}
      </div>
    </div>
  )
}
