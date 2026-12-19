import { apiUrl } from '@/lib/api/client'
import { istEigeneNummer, useEigeneRechnungenQuery, useStorniereEigeneRechnung, eigeneRechnungPdfUrl, eigeneRechnungXmlUrl } from '@/lib/api/eigeneRechnungen'
import { useState, useEffect, useMemo, useRef, type CSSProperties, type ReactNode } from 'react'
import { AlertTriangle, Ban, Download, Eye, FileCode2, FileText, Pencil, Plus, Printer, Search, Trash2, X } from 'lucide-react'
import { useCancelInvoice, useDeleteInvoice, useInvoicesQuery, useInvoiceDetailQuery, useUpdatePaymentStatus } from '@/lib/api/invoices'
import type { InvoiceDetail, InvoiceRow } from '@/lib/api/invoices'
import { useCompanyProfileQuery } from '@/lib/api/companyProfile'
import { useCustomerQuery } from '@/lib/api/customers'
import { useAppStore } from '@/app/store/appStore'
import {
  fmtEur, fmtDate, STATUS_LABELS, STATUS_COLORS,
  generatePrintHtml, type CompanyProfile, type CustomerForPrint,
} from './invoiceView'
import { InvoiceForm } from './InvoiceForm'

// -----------------------------------------------------------------------
// PrintButton: öffnet sofort ein leeres Fenster (User-Gesture-Kontext),
// lädt Daten via React-Query, schreibt HTML per useEffect wenn bereit.
// -----------------------------------------------------------------------

function PrintButton({
  invoiceId,
  children,
  title = 'Als PDF drucken',
  style,
}: {
  invoiceId: string
  children?: ReactNode
  title?: string
  style?: CSSProperties
}) {
  const [triggered, setTriggered] = useState(false)
  const winRef = useRef<Window | null>(null)

  const { data: detail } = useInvoiceDetailQuery(triggered ? invoiceId : null)
  const { data: profileData } = useCompanyProfileQuery()
  const company = profileData?.profile
  const { data: customerData } = useCustomerQuery(
    triggered && detail ? detail.customer_id : '',
  )

  function handlePrint() {
    // Fenster sofort im Click-Handler öffnen (erhält User-Gesture-Kontext)
    const win = window.open('', '_blank')
    if (!win) {
      // Popup-Blocker aktiv - nicht lautlos scheitern
      alert('Bitte Popups für diese Seite erlauben, um die Druckvorschau zu öffnen.')
      return
    }
    winRef.current = win
    setTriggered(true)
  }

  // useEffect (kein Render-Side-Effect): HTML schreiben wenn alle Daten da
  useEffect(() => {
    if (!triggered || !detail || company === undefined || !customerData) return
    const win = winRef.current
    if (!win || win.closed) { setTriggered(false); return }

    const compProfile: CompanyProfile = {
      company_name: company?.company_name ?? null,
      inhaber:      company?.inhaber ?? null,
      strasse:      company?.strasse ?? null,
      plz:          company?.plz ?? null,
      ort:          company?.ort ?? null,
      land:         company?.land ?? null,
      email:        company?.email ?? null,
      website:      company?.website ?? null,
      iban:         company?.iban ?? null,
      bic:          company?.bic ?? null,
      bank_name:    company?.bank_name ?? null,
      ust_idnr:     company?.ust_idnr ?? null,
      st_nr_de:     company?.st_nr_de ?? null,
    }
    const cust: CustomerForPrint = {
      name:         customerData.name,
      display_name: customerData.display_name,
      strasse:      customerData.strasse,
      plz:          customerData.plz,
      ort:          customerData.ort,
      land:         customerData.land,
      ust_idnr:     customerData.ust_idnr,
    }

    const html = generatePrintHtml(detail, compProfile, cust)
    win.document.write(html)
    win.document.close()
    win.focus()
    setTimeout(() => { if (!win.closed) win.print() }, 400)

    winRef.current = null
    setTriggered(false)
  }, [triggered, detail, company, customerData])

  return (
    <button
      type="button"
      onClick={handlePrint}
      title={title}
      aria-label={title}
      style={{
        ...compactInvoiceActionStyle,
        color: 'var(--color-primary-600)',
        ...style,
        cursor: triggered ? 'wait' : style?.cursor ?? 'pointer',
      }}
    >
      {children ?? <Printer size={13} />}
    </button>
  )
}

// -----------------------------------------------------------------------
// Rechnungsliste
// -----------------------------------------------------------------------

// -----------------------------------------------------------------------
// StatusSelect: Inline-Dropdown fuer payment_status
// -----------------------------------------------------------------------

// Alle backend-erlaubten Werte - unknown als letztes (nicht aktiv gesetzt, aber darstellbar)
const STATUS_OPTIONS = ['open', 'paid', 'overdue', 'unknown'] as const
type PaymentStatusFilter = 'all' | 'open' | 'paid' | 'overdue' | 'unknown'
type InvoiceActionConfirmState =
  | { kind: 'cancel'; invoiceId: string; invoiceNumber: string | null }
  | { kind: 'delete'; invoiceId: string; invoiceNumber: string | null }

const invoiceGridColumns = '44px minmax(116px, 0.75fr) minmax(220px, 1.7fr) 108px 112px 118px 292px'
const compactInvoiceActionStyle: CSSProperties = {
  display: 'inline-flex',
  alignItems: 'center',
  justifyContent: 'center',
  width: 32,
  height: 32,
  border: '1px solid var(--color-border)',
  borderRadius: 'var(--radius-sm)',
  background: 'var(--color-surface)',
  color: 'var(--color-text-muted)',
  cursor: 'pointer',
  textDecoration: 'none',
  flex: '0 0 auto',
}
const invoiceCheckboxStyle: CSSProperties = {
  width: 15,
  height: 15,
  accentColor: 'var(--color-primary-600)',
  cursor: 'pointer',
}
const invoicePreviewActionStyle: CSSProperties = {
  ...compactInvoiceActionStyle,
  width: 'auto',
  minWidth: 0,
  height: 34,
  gap: 7,
  padding: '0 12px',
  fontSize: 13,
  fontWeight: 700,
  color: 'var(--color-text-primary)',
}

function StatusSelect({ invoiceId, currentStatus }: { invoiceId: string; currentStatus: string }) {
  const updateMut = useUpdatePaymentStatus()
  const [confirmPaid, setConfirmPaid] = useState(false)
  const [paidOn, setPaidOn] = useState('')
  const today = new Date().toLocaleDateString('sv-SE')
  const busy = updateMut.isPending
  const hasError = updateMut.isError

  function handleChange(e: React.ChangeEvent<HTMLSelectElement>) {
    const newStatus = e.target.value
    if (newStatus === currentStatus) return
    if (newStatus === 'paid') {
      setPaidOn(today)
      setConfirmPaid(true)
      return
    }
    updateMut.mutate({ invoiceId, status: newStatus })
  }

  return (
    <div style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}>
      <select
        value={currentStatus}
        onChange={handleChange}
        disabled={busy}
        title="Zahlungsstatus anpassen"
        style={{
          fontSize: 11, fontWeight: 600,
          color: busy ? 'var(--color-text-muted)' : STATUS_COLORS[currentStatus] ?? 'inherit',
          background: 'transparent',
          border: 'none',
          cursor: busy ? 'wait' : 'pointer',
          padding: 0,
          fontFamily: 'inherit',
          appearance: 'auto',
          maxWidth: 96,
        }}
      >
        {STATUS_OPTIONS.map(s => (
          <option key={s} value={s} style={{ color: 'inherit', fontWeight: 600 }}>
            {STATUS_LABELS[s]}
          </option>
        ))}
      </select>
      {updateMut.data?.export_hinweis && (
        <span title={updateMut.data.export_hinweis} style={{ color: 'var(--color-warning)', fontSize: 13, lineHeight: 1, cursor: 'help' }}>!</span>
      )}
      {hasError && (
        <span
          title="Fehler beim Speichern - bitte erneut versuchen"
          style={{ color: 'var(--color-danger)', fontSize: 13, lineHeight: 1, cursor: 'help' }}
        >
          !
        </span>
      )}
      {confirmPaid && (
        <div style={{ position: 'fixed', inset: 0, zIndex: 1000, padding: 16, background: 'var(--color-overlay-scrim)', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
          <form
            role="dialog"
            aria-modal="true"
            aria-label="Rechnung als bezahlt markieren"
            onKeyDown={e => { if (e.key === 'Escape' && !busy) setConfirmPaid(false) }}
            onSubmit={e => {
              e.preventDefault()
              updateMut.mutate({ invoiceId, status: 'paid', paid_on: paidOn }, {
                onSuccess: () => setConfirmPaid(false),
              })
            }}
            style={{ padding: 24, maxWidth: '100%', textAlign: 'left', color: 'var(--color-text-primary)', background: 'var(--color-surface)', border: '1px solid var(--color-border)', borderRadius: 'var(--radius-card)' }}
          >
            <label style={{ display: 'block', marginBottom: 16 }}>
              Bezahlt am
              <input
                type="date"
                autoFocus
                required
                max={today}
                value={paidOn}
                onChange={e => setPaidOn(e.target.value)}
                disabled={busy}
                style={{ display: 'block', marginTop: 8, padding: 8, color: 'var(--color-text-primary)', background: 'var(--color-surface)', border: '1px solid var(--color-border)', borderRadius: 'var(--radius-sm)' }}
              />
            </label>
            {hasError && <p role="alert">Zahlungsdatum konnte nicht gespeichert werden. Bitte prüfen und erneut versuchen.</p>}
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8 }}>
              <button type="button" style={invoicePreviewActionStyle} disabled={busy} onClick={() => setConfirmPaid(false)}>Abbrechen</button>
              <button type="submit" style={invoicePreviewActionStyle} disabled={busy}>Als bezahlt markieren</button>
            </div>
          </form>
        </div>
      )}
    </div>
  )
}

function invoicePdfUrl(invoice: InvoiceRow) {
  return istEigeneNummer(invoice.invoice_number) ? eigeneRechnungPdfUrl(invoice.id) : apiUrl(`/invoices/${invoice.id}/pdf`)
}

function invoiceXmlUrl(invoice: InvoiceRow) {
  return istEigeneNummer(invoice.invoice_number) ? eigeneRechnungXmlUrl(invoice.id) : apiUrl(`/invoices/${invoice.id}/zugferd.xml`)
}

function InvoicePreviewModal({ invoice, onClose }: { invoice: InvoiceRow; onClose: () => void }) {
  const pdfUrl = invoicePdfUrl(invoice)
  const xmlUrl = invoiceXmlUrl(invoice)
  const invoiceLabel = invoice.invoice_number ?? 'ohne Rechnungsnummer'

  useEffect(() => {
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', handleKeyDown)
    return () => window.removeEventListener('keydown', handleKeyDown)
  }, [onClose])

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label={`Rechnung ${invoiceLabel} Vorschau`}
      onClick={event => { if (event.target === event.currentTarget) onClose() }}
      style={{
        position: 'fixed',
        inset: 0,
        zIndex: 1150,
        background: 'var(--color-overlay-scrim)',
        display: 'grid',
        placeItems: 'center',
        padding: 20,
      }}
    >
      <div
        style={{
          width: 'min(1120px, 96vw)',
          height: 'min(860px, 92vh)',
          borderRadius: 'var(--radius-card)',
          background: 'var(--color-surface)',
          border: '1px solid var(--color-border)',
          boxShadow: 'var(--shadow-card)',
          overflow: 'hidden',
          display: 'flex',
          flexDirection: 'column',
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 14, padding: '14px 16px', borderBottom: '1px solid var(--color-border)', background: 'var(--color-surface-raised)' }}>
          <div style={{ minWidth: 0 }}>
            <div style={{ fontSize: 14, fontWeight: 800, color: 'var(--color-text-primary)' }}>
              Rechnung {invoiceLabel}
            </div>
            <div style={{ marginTop: 2, fontSize: 12, color: 'var(--color-text-secondary)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
              {invoice.customer_name} · {fmtDate(invoice.date)} · {fmtEur(invoice.brutto)}
            </div>
          </div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap', justifyContent: 'flex-end' }}>
            {istEigeneNummer(invoice.invoice_number) ? <a href={pdfUrl} target="_blank" rel="noreferrer" style={invoicePreviewActionStyle}><Printer size={15} /> Drucken</a> : <PrintButton
              invoiceId={invoice.id}
              title="Rechnung drucken"
              style={invoicePreviewActionStyle}
            >
              <Printer size={15} /> Drucken
            </PrintButton>}
            <a
              href={pdfUrl}
              download
              title="PDF speichern"
              aria-label="PDF speichern"
              style={invoicePreviewActionStyle}
            >
              <Download size={15} /> PDF
            </a>
            <a
              href={xmlUrl}
              download
              title="E-Rechnung als ZUGFeRD/Factur-X XML speichern"
              aria-label="E-Rechnung speichern"
              style={invoicePreviewActionStyle}
            >
              <FileCode2 size={15} /> E-Rechnung
            </a>
            <button
              type="button"
              onClick={onClose}
              title="Vorschau schließen"
              aria-label="Vorschau schließen"
              style={{
                ...compactInvoiceActionStyle,
                width: 34,
                height: 34,
              }}
            >
              <X size={16} />
            </button>
          </div>
        </div>
        <iframe
          title={`Rechnung ${invoiceLabel}`}
          src={pdfUrl}
          style={{
            width: '100%',
            flex: 1,
            border: 0,
            background: 'var(--color-surface-raised)',
          }}
        />
      </div>
    </div>
  )
}

// -----------------------------------------------------------------------
// Rechnungsliste
// -----------------------------------------------------------------------

export function InvoiceList() {
  const { selectedYear, setYear } = useAppStore()
  const [yearFilter, setYearFilter] = useState<number | undefined>(selectedYear)
  const [stateFilter, setStateFilter] = useState<'active' | 'cancelled' | 'all'>('active')
  const [paymentFilter, setPaymentFilter] = useState<PaymentStatusFilter>('all')
  const [search, setSearch] = useState('')
  const [editInvoiceId, setEditInvoiceId] = useState<string | null>(null)
  const [createOpen, setCreateOpen] = useState(false)
  const [previewInvoice, setPreviewInvoice] = useState<InvoiceRow | null>(null)
  const [pendingAction, setPendingAction] = useState<InvoiceActionConfirmState | null>(null)
  const [selectedInvoiceIds, setSelectedInvoiceIds] = useState<Set<string>>(() => new Set())
  const [bulkDeleting, setBulkDeleting] = useState(false)
  const selectAllRef = useRef<HTMLInputElement | null>(null)
  const cancelMut = useCancelInvoice()
  const stornoMut = useStorniereEigeneRechnung()
  const { data: eigeneRechnungen = [] } = useEigeneRechnungenQuery()
  // Stornorechnungen und bereits stornierte eigene Rechnungen bekommen keinen Storno-Knopf.
  const nichtStornierbar = useMemo(() => new Set(
    eigeneRechnungen.filter(r => r.art === 'storno' || r.storniert_durch).map(r => r.id),
  ), [eigeneRechnungen])
  const [actionError, setActionError] = useState<string | null>(null)
  const [stornoHinweis, setStornoHinweis] = useState<string | null>(null)
  const actionLock = useRef(false)
  const deleteMut = useDeleteInvoice()

  useEffect(() => {
    setYearFilter(selectedYear)
  }, [selectedYear])

  const { data: invoices = [], isLoading, isError } = useInvoicesQuery({ year: yearFilter, state: stateFilter })
  const visibleInvoices = useMemo(() => {
    const term = search.trim().toLowerCase()
    const statusFiltered = paymentFilter === 'all'
      ? invoices
      : invoices.filter(invoice => !invoice.is_cancelled && invoice.payment_status === paymentFilter)
    if (!term) return statusFiltered
    return statusFiltered.filter(invoice => [
      invoice.invoice_number,
      invoice.customer_name,
      invoice.description,
      invoice.date,
      STATUS_LABELS[invoice.payment_status] ?? invoice.payment_status,
      invoice.is_cancelled ? 'storniert' : '',
    ].some(value => String(value ?? '').toLowerCase().includes(term)))
  }, [invoices, paymentFilter, search])
  const selectedInvoices = useMemo(
    () => visibleInvoices.filter(invoice => selectedInvoiceIds.has(invoice.id)),
    [selectedInvoiceIds, visibleInvoices],
  )
  const visibleInvoiceIds = useMemo(() => visibleInvoices.map(invoice => invoice.id), [visibleInvoices])
  const allVisibleSelected = visibleInvoiceIds.length > 0 && visibleInvoiceIds.every(id => selectedInvoiceIds.has(id))
  const someVisibleSelected = visibleInvoiceIds.some(id => selectedInvoiceIds.has(id))

  useEffect(() => {
    const visibleIds = new Set(visibleInvoiceIds)
    setSelectedInvoiceIds(prev => {
      const next = new Set([...prev].filter(id => visibleIds.has(id)))
      return next.size === prev.size ? prev : next
    })
  }, [visibleInvoiceIds])

  useEffect(() => {
    if (selectAllRef.current) {
      selectAllRef.current.indeterminate = someVisibleSelected && !allVisibleSelected
    }
  }, [allVisibleSelected, someVisibleSelected])

  // Detail nur laden wenn Edit-Button geklickt (enthält Positionen)
  const { data: editDetail } = useInvoiceDetailQuery(editInvoiceId)
  const showEditForm = editInvoiceId !== null && editDetail !== undefined

  const totals = {
    brutto: visibleInvoices.filter(r => !r.is_cancelled).reduce((s, r) => s + r.brutto, 0),
    offen:  visibleInvoices.filter(r => !r.is_cancelled && (r.payment_status === 'open' || r.payment_status === 'overdue'))
                    .reduce((s, r) => s + r.brutto, 0),
  }

  async function confirmCancelInvoice(invoiceId: string) {
    if (actionLock.current) return
    actionLock.current = true
    setActionError(null)
    try {
      if (istEigeneNummer(pendingAction?.invoiceNumber)) {
        const result = await stornoMut.mutateAsync(invoiceId)
        setStornoHinweis(result.hinweis)
      } else {
        await cancelMut.mutateAsync({ invoiceId, reason: 'Manuell im Finanzdashboard storniert.' })
      }
      if (editInvoiceId === invoiceId) setEditInvoiceId(null)
      setPendingAction(null)
    } catch (error) {
      setActionError(error instanceof Error ? error.message : 'Storno konnte nicht erstellt werden.')
    } finally { actionLock.current = false }
  }

  async function confirmDeleteInvoice(invoiceId: string) {
    if (istEigeneNummer(invoices.find(invoice => invoice.id === invoiceId)?.invoice_number)) return
    await deleteMut.mutateAsync(invoiceId)
    if (editInvoiceId === invoiceId) setEditInvoiceId(null)
    setSelectedInvoiceIds(prev => {
      if (!prev.has(invoiceId)) return prev
      const next = new Set(prev)
      next.delete(invoiceId)
      return next
    })
    setPendingAction(null)
  }

  function toggleInvoiceSelection(invoiceId: string, checked: boolean) {
    setSelectedInvoiceIds(prev => {
      const next = new Set(prev)
      if (checked) next.add(invoiceId)
      else next.delete(invoiceId)
      return next
    })
  }

  function toggleVisibleSelection(checked: boolean) {
    setSelectedInvoiceIds(prev => {
      const next = new Set(prev)
      visibleInvoiceIds.forEach(id => {
        if (checked) next.add(id)
        else next.delete(id)
      })
      return next
    })
  }

  function invoiceFileStem(invoice: InvoiceRow) {
    return (invoice.invoice_number || `rechnung-${invoice.id}`).replace(/[^\w.-]+/g, '_')
  }

  function triggerDownload(url: string, filename: string) {
    const link = document.createElement('a')
    link.href = url
    link.download = filename
    document.body.appendChild(link)
    link.click()
    link.remove()
  }

  function downloadSelectedInvoices(kind: 'pdf' | 'einvoice') {
    selectedInvoices.forEach(invoice => {
      if (kind === 'pdf') {
        triggerDownload(invoicePdfUrl(invoice), `${invoiceFileStem(invoice)}.pdf`)
      } else {
        triggerDownload(invoiceXmlUrl(invoice), `${invoiceFileStem(invoice)}-erechnung.xml`)
      }
    })
  }

  function printSelectedInvoices() {
    selectedInvoices.forEach(invoice => {
      window.open(invoicePdfUrl(invoice), '_blank', 'noopener,noreferrer')
    })
  }

  async function deleteSelectedInvoices() {
    if (selectedInvoices.length === 0 || selectedInvoices.some(invoice => istEigeneNummer(invoice.invoice_number))) return
    const confirmed = window.confirm(`${selectedInvoices.length} Rechnung(en) endgültig löschen? Dieser Schritt kann nicht rückgängig gemacht werden.`)
    if (!confirmed) return
    setBulkDeleting(true)
    try {
      for (const invoice of selectedInvoices) {
        await deleteMut.mutateAsync(invoice.id)
      }
      setSelectedInvoiceIds(new Set())
    } catch {
      alert('Mindestens eine Rechnung konnte nicht gelöscht werden. Bitte die Auswahl prüfen und erneut versuchen.')
    } finally {
      setBulkDeleting(false)
    }
  }

  return (
    <div>
      {stornoHinweis && <p style={{ color: 'var(--color-warning)' }}>{stornoHinweis}</p>}
      {/* Toolbar */}
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8, marginBottom: 12, flexWrap: 'wrap' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
          <select value={yearFilter ?? ''} onChange={e => {
            const nextYear = e.target.value ? Number(e.target.value) : undefined
            setYearFilter(nextYear)
            if (nextYear) setYear(nextYear)
          }}
            style={{ fontFamily: 'inherit', fontSize: 13, padding: '0 10px', height: 34, borderRadius: 'var(--radius-md)', border: '1px solid var(--color-border)', background: 'var(--color-surface)', color: 'var(--color-text-primary)', cursor: 'pointer' }}>
            <option value="">Alle Jahre</option>
            {[2026, 2025, 2024, 2023].map(y => <option key={y} value={y}>{y}</option>)}
          </select>
          <div style={{ position: 'relative', width: 'min(340px, 42vw)' }}>
            <Search size={15} style={{ position: 'absolute', left: 11, top: 9, color: 'var(--color-text-muted)', pointerEvents: 'none' }} />
            <input
              value={search}
              onChange={e => setSearch(e.target.value)}
              placeholder="Rechnung, Kunde oder Status..."
              style={{ width: '100%', height: 34, padding: '0 12px 0 34px', borderRadius: 'var(--radius-md)', border: '1px solid var(--color-border)', background: 'var(--color-surface)', color: 'var(--color-text-primary)', fontFamily: 'inherit', fontSize: 13 }}
            />
          </div>
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap', justifyContent: 'flex-end' }}>
          <div style={{ display: 'inline-flex', gap: 2, padding: 2, borderRadius: 'var(--radius-md)', border: '1px solid var(--color-border)', background: 'var(--color-surface)' }}>
            {([
              ['active', 'Aktiv'],
              ['all', 'Alle'],
              ['cancelled', 'Storniert'],
            ] as const).map(([value, label]) => (
              <button key={value} type="button" onClick={() => setStateFilter(value)}
                style={{
                  border: 'none', cursor: 'pointer', padding: '0 10px', height: 28, borderRadius: 'var(--radius-sm)',
                  background: stateFilter === value ? 'var(--color-primary-600)' : 'transparent',
                  color: stateFilter === value ? 'var(--color-cta-fg)' : 'var(--color-text-secondary)',
                  fontFamily: 'inherit', fontSize: 12, fontWeight: 600,
                }}>
                {label}
              </button>
            ))}
          </div>
          <div style={{ display: 'inline-flex', gap: 2, padding: 2, borderRadius: 'var(--radius-md)', border: '1px solid var(--color-border)', background: 'var(--color-surface)' }}>
            {([
              ['all', 'Alle'],
              ['open', 'Offen'],
              ['paid', 'Bezahlt'],
              ['overdue', 'Überfällig'],
            ] as const).map(([value, label]) => (
              <button key={value} type="button" onClick={() => setPaymentFilter(value)}
                style={{
                  border: 'none', cursor: 'pointer', padding: '0 10px', height: 28, borderRadius: 'var(--radius-sm)',
                  background: paymentFilter === value ? 'var(--color-primary-600)' : 'transparent',
                  color: paymentFilter === value ? 'var(--color-cta-fg)' : 'var(--color-text-secondary)',
                  fontFamily: 'inherit', fontSize: 12, fontWeight: 600,
                }}>
                {label}
              </button>
            ))}
          </div>
          <button type="button" onClick={() => setCreateOpen(true)}
            style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 13, fontWeight: 600, height: 34, padding: '0 14px', borderRadius: 'var(--radius-md)', border: 'none', background: 'var(--color-primary-600)', color: 'var(--color-cta-fg)', cursor: 'pointer' }}>
            <Plus size={15} /> Rechnung erstellen
          </button>
        </div>
      </div>

      {isError && (
        <div style={{ fontSize: 13, color: 'var(--color-danger)', padding: '10px 14px', marginBottom: 12, background: 'var(--color-surface)', border: '1px solid var(--color-border)', borderRadius: 'var(--radius-card)' }}>
          Backend nicht erreichbar.
        </div>
      )}

      {selectedInvoices.length > 0 && (
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 10, flexWrap: 'wrap', padding: '9px 12px', marginBottom: 12, borderRadius: 'var(--radius-card)', border: '1px solid var(--color-primary-300, var(--color-border))', background: 'var(--color-primary-50, var(--color-surface-raised))', boxShadow: 'var(--shadow-card)' }}>
          <div style={{ display: 'inline-flex', alignItems: 'center', gap: 8, minHeight: 30 }}>
            <span style={{ display: 'inline-flex', alignItems: 'center', minHeight: 26, padding: '0 10px', borderRadius: 999, background: 'var(--color-primary-600)', color: 'var(--color-cta-fg)', fontSize: 12, fontWeight: 800 }}>
              {selectedInvoices.length} ausgewählt
            </span>
            <button type="button" onClick={() => setSelectedInvoiceIds(new Set())}
              style={{ border: 'none', background: 'transparent', color: 'var(--color-text-secondary)', fontSize: 12, fontWeight: 700, cursor: 'pointer' }}>
              Auswahl aufheben
            </button>
          </div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
            <button type="button" onClick={printSelectedInvoices}
              style={invoicePreviewActionStyle}>
              <Printer size={15} /> Drucken
            </button>
            <button type="button" onClick={() => downloadSelectedInvoices('pdf')}
              style={invoicePreviewActionStyle}>
              <Download size={15} /> PDF
            </button>
            <button type="button" onClick={() => downloadSelectedInvoices('einvoice')}
              style={invoicePreviewActionStyle}>
              <FileCode2 size={15} /> E-Rechnung
            </button>
            <button type="button" onClick={() => void deleteSelectedInvoices()} title={selectedInvoices.some(invoice => istEigeneNummer(invoice.invoice_number)) ? 'Eigene Rechnungen können nur storniert werden.' : undefined} disabled={bulkDeleting || deleteMut.isPending || selectedInvoices.some(invoice => istEigeneNummer(invoice.invoice_number))}
              style={{ ...invoicePreviewActionStyle, color: 'var(--color-danger)', cursor: bulkDeleting || deleteMut.isPending ? 'wait' : 'pointer' }}>
              <Trash2 size={15} /> Löschen
            </button>
          </div>
        </div>
      )}

      {/* KPI-Zusammenfassung */}
      {!isLoading && visibleInvoices.length > 0 && (
        <div style={{ display: 'flex', gap: 24, padding: '10px 16px', marginBottom: 12, background: 'var(--color-surface)', border: '1px solid var(--color-border)', borderRadius: 'var(--radius-card)' }}>
          {[
            { label: `Rechnungen${yearFilter ? ` ${yearFilter}` : ''}`, val: visibleInvoices.length.toString() },
            { label: 'Gesamt brutto', val: fmtEur(totals.brutto) },
            { label: 'Davon offen', val: fmtEur(totals.offen) },
          ].map(k => (
            <div key={k.label} style={{ display: 'flex', flexDirection: 'column', gap: 1 }}>
              <span style={{ fontSize: 10.5, color: 'var(--color-text-muted)', textTransform: 'uppercase', letterSpacing: '0.04em' }}>{k.label}</span>
              <span style={{ fontSize: 17, fontWeight: 700, fontVariantNumeric: 'tabular-nums' }}>{k.val}</span>
            </div>
          ))}
        </div>
      )}

      {/* Tabelle */}
      {isLoading ? (
        <div style={{ border: '1px solid var(--color-border)', borderRadius: 'var(--radius-card)', overflow: 'hidden' }}>
          {[...Array(4)].map((_, i) => (
            <div key={i} style={{ height: 44, borderBottom: '1px solid var(--color-border)', background: i % 2 === 0 ? 'var(--color-surface)' : 'var(--color-surface-raised)', display: 'flex', gap: 12, padding: '0 14px', alignItems: 'center' }}>
              {[120, 100, 140, 90, 80, 70].map((w, j) => <div key={j} className="rounded animate-pulse" style={{ height: 12, width: w, background: 'var(--color-border)' }} />)}
            </div>
          ))}
        </div>
      ) : visibleInvoices.length === 0 ? (
        <div style={{ textAlign: 'center', padding: '40px 20px', border: '1px solid var(--color-border)', borderRadius: 'var(--radius-card)', color: 'var(--color-text-muted)' }}>
          <FileText size={32} style={{ marginBottom: 12, opacity: 0.4 }} />
          <div style={{ fontSize: 14, fontWeight: 600, marginBottom: 6 }}>{invoices.length === 0 ? 'Noch keine Ausgangsrechnungen' : 'Keine Rechnungen gefunden'}</div>
          <div style={{ fontSize: 12 }}>{invoices.length === 0 ? 'Über "Rechnung erstellen" startest du den Rechnungsworkflow mit Vorschau, PDF und E-Mail-Entwurf.' : 'Passe Suche, Jahr oder Status an, um wieder Treffer zu sehen.'}</div>
        </div>
      ) : (
        <div style={{ border: '1px solid var(--color-border)', borderRadius: 'var(--radius-card)', overflowX: 'auto', overflowY: 'hidden' }}>
          {/* Header */}
          <div style={{ minWidth: 1054, display: 'grid', gridTemplateColumns: invoiceGridColumns, background: 'var(--color-surface-raised)', borderBottom: '1px solid var(--color-border)' }}>
            <div style={{ padding: '8px 12px', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
              <input
                ref={selectAllRef}
                type="checkbox"
                checked={allVisibleSelected}
                onChange={event => toggleVisibleSelection(event.target.checked)}
                aria-label="Alle sichtbaren Rechnungen auswählen"
                style={invoiceCheckboxStyle}
              />
            </div>
            {['Rechnung-Nr.', 'Kunde', 'Datum', 'Status', 'Brutto', ''].map((h, i) => (
              <div key={i} style={{ padding: '8px 12px', fontSize: 11, fontWeight: 600, color: 'var(--color-text-muted)', textTransform: 'uppercase', letterSpacing: '0.05em', textAlign: i >= 3 ? 'right' : 'left' }}>{h}</div>
            ))}
          </div>
          {/* Zeilen */}
          <div style={{ maxHeight: 520, overflowY: 'auto', minWidth: 1054 }}>
            {visibleInvoices.map((inv, i) => (
              <div key={inv.id}
                style={{ display: 'grid', gridTemplateColumns: invoiceGridColumns, alignItems: 'center', borderBottom: '1px solid var(--color-border)', background: selectedInvoiceIds.has(inv.id) ? 'var(--color-primary-50, var(--color-surface-raised))' : i % 2 !== 0 ? 'var(--color-surface-raised)' : 'var(--color-surface)', minHeight: 46 }}>
                <div style={{ padding: '6px 12px', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
                  <input
                    type="checkbox"
                    checked={selectedInvoiceIds.has(inv.id)}
                    onChange={event => toggleInvoiceSelection(inv.id, event.target.checked)}
                    aria-label={`Rechnung ${inv.invoice_number ?? inv.id} auswählen`}
                    style={invoiceCheckboxStyle}
                  />
                </div>
                <div style={{ padding: '6px 12px', fontSize: 13, fontWeight: 600, fontVariantNumeric: 'tabular-nums' }}>
                  {inv.invoice_number ?? <span style={{ color: 'var(--color-text-muted)' }}>-</span>}
                  {(inv.is_cancelled || inv.storno_paar) && <span style={{ display: 'block', marginTop: 2, color: 'var(--color-danger)', fontSize: 10, fontWeight: 700 }}>STORNIERT</span>}
                </div>
                <div style={{ padding: '6px 12px', fontSize: 13, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                  {inv.customer_name}
                  {inv.description && <span style={{ fontSize: 11, color: 'var(--color-text-muted)', display: 'block' }}>{inv.description}</span>}
                </div>
                <div style={{ padding: '6px 12px', fontSize: 12, color: 'var(--color-text-muted)' }}>{fmtDate(inv.date)}
                  {inv.bezahlt_am && <span style={{ display: 'block', marginTop: 2, fontSize: 11 }}>Bezahlt am {fmtDate(inv.bezahlt_am)}</span>}
                </div>
                <div style={{ padding: '6px 12px', textAlign: 'right' }}>
                  {inv.is_cancelled ? (
                    <span style={{ color: 'var(--color-danger)', fontSize: 11, fontWeight: 700 }}>Storniert</span>
                  ) : (
                    <StatusSelect invoiceId={inv.id} currentStatus={inv.payment_status} />
                  )}
                </div>
                <div style={{ padding: '6px 12px', fontSize: 13, fontWeight: 600, textAlign: 'right', fontVariantNumeric: 'tabular-nums' }}>
                  {fmtEur(inv.brutto)}
                </div>
                <div style={{ padding: '6px 10px', display: 'flex', justifyContent: 'flex-end', gap: 6, flexWrap: 'nowrap', minWidth: 0 }}>
                  <button
                    type="button"
                    onClick={() => setPreviewInvoice(inv)}
                    title="Rechnung im Popup öffnen"
                    aria-label="Rechnung im Popup öffnen"
                    style={{
                      ...compactInvoiceActionStyle,
                      color: 'var(--color-primary-600)',
                    }}
                  >
                    <Eye size={13} />
                  </button>
                  <a
                    href={invoicePdfUrl(inv)}
                    target="_blank"
                    rel="noreferrer"
                    title="PDF öffnen"
                    aria-label="PDF öffnen"
                    style={{
                      ...compactInvoiceActionStyle,
                    }}
                  >
                    <Download size={13} />
                  </a>
                  {!istEigeneNummer(inv.invoice_number) && <button
                    type="button"
                    onClick={() => setEditInvoiceId(inv.id)}
                    title="Rechnung bearbeiten"
                    aria-label="Rechnung bearbeiten"
                    disabled={inv.is_cancelled || (editInvoiceId === inv.id && !editDetail)}
                    style={{
                      ...compactInvoiceActionStyle,
                      color: inv.is_cancelled ? 'var(--color-border)' : 'var(--color-text-muted)',
                      cursor: inv.is_cancelled || (editInvoiceId === inv.id && !editDetail) ? 'default' : 'pointer',
                    }}
                  >
                    <Pencil size={13} />
                  </button>}
                  {!inv.is_cancelled && !istEigeneNummer(inv.invoice_number) && <PrintButton invoiceId={inv.id} />}
                  {!inv.is_cancelled && (
                    <a
                      href={invoiceXmlUrl(inv)}
                      download
                      title="E-Rechnung als ZUGFeRD/Factur-X XML herunterladen"
                      aria-label="E-Rechnung XML herunterladen"
                      style={{
                        ...compactInvoiceActionStyle,
                      }}
                    >
                      <FileCode2 size={13} />
                    </a>
                  )}
                  {!inv.is_cancelled && !nichtStornierbar.has(inv.id) && (
                    <button
                      type="button"
                      onClick={() => { setActionError(null); setStornoHinweis(null); setPendingAction({ kind: 'cancel', invoiceId: inv.id, invoiceNumber: inv.invoice_number }) }}
                      title={istEigeneNummer(inv.invoice_number) ? 'Stornorechnung' : 'Rechnung stornieren'}
                      aria-label={istEigeneNummer(inv.invoice_number) ? 'Stornorechnung' : 'Rechnung stornieren'}
                      disabled={cancelMut.isPending || stornoMut.isPending}
                      style={{
                        ...compactInvoiceActionStyle,
                        color: 'var(--color-danger)',
                        cursor: cancelMut.isPending ? 'wait' : 'pointer',
                      }}
                    >
                      <Ban size={13} />
                    </button>
                  )}
                  {!istEigeneNummer(inv.invoice_number) && <button
                    type="button"
                    onClick={() => setPendingAction({ kind: 'delete', invoiceId: inv.id, invoiceNumber: inv.invoice_number })}
                    title="Rechnung komplett löschen"
                    aria-label="Rechnung komplett löschen"
                    disabled={deleteMut.isPending}
                    style={{
                      ...compactInvoiceActionStyle,
                      color: 'var(--color-danger)',
                      cursor: deleteMut.isPending ? 'wait' : 'pointer',
                    }}
                  >
                    <Trash2 size={13} />
                  </button>}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {showEditForm && (
        <InvoiceForm
          editInvoice={editDetail as InvoiceDetail}
          onClose={() => setEditInvoiceId(null)}
          onCreated={() => setEditInvoiceId(null)}
        />
      )}

      {createOpen && (
        <InvoiceForm
          onClose={() => setCreateOpen(false)}
          onCreated={() => setCreateOpen(false)}
        />
      )}

      {previewInvoice && (
        <InvoicePreviewModal
          invoice={previewInvoice}
          onClose={() => setPreviewInvoice(null)}
        />
      )}

      {pendingAction ? (
        <div
          style={{ position: 'fixed', inset: 0, zIndex: 1100, background: 'var(--color-overlay-scrim)', display: 'grid', placeItems: 'center', padding: 20 }}
          onClick={event => { if (event.target === event.currentTarget) setPendingAction(null) }}
        >
          <div style={{ width: 'min(520px, 100%)', borderRadius: 'var(--radius-card)', background: 'var(--color-surface)', border: '1px solid var(--color-border)', boxShadow: 'var(--shadow-card)', overflow: 'hidden' }}>
            <div style={{ display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between', gap: 12, padding: '16px 18px', borderBottom: '1px solid var(--color-border)' }}>
              <div style={{ display: 'grid', gap: 4 }}>
                <div style={{ display: 'inline-flex', alignItems: 'center', gap: 8 }}>
                  <AlertTriangle size={16} style={{ color: pendingAction.kind === 'delete' ? 'var(--color-danger)' : 'var(--color-warning)' }} />
                  <strong style={{ fontSize: 14, color: 'var(--color-text-primary)' }}>
                    {pendingAction.kind === 'delete' ? 'Rechnung endgültig löschen' : istEigeneNummer(pendingAction.invoiceNumber) ? 'Stornorechnung erstellen' : 'Rechnung stornieren'}
                  </strong>
                </div>
                <span style={{ fontSize: 12, color: 'var(--color-text-secondary)' }}>
                  {pendingAction.invoiceNumber ? `Rechnung ${pendingAction.invoiceNumber}` : 'Ausgewählte Rechnung'}
                </span>
              </div>
              <button type="button" onClick={() => setPendingAction(null)} style={{ display: 'inline-flex', alignItems: 'center', justifyContent: 'center', width: 30, height: 30, borderRadius: 'var(--radius-md)', border: '1px solid var(--color-border)', background: 'var(--color-surface)', color: 'var(--color-text-muted)', cursor: 'pointer' }}>
                <X size={15} />
              </button>
            </div>
            <div style={{ padding: '16px 18px', display: 'grid', gap: 12 }}>
              {actionError && <p role="alert" style={{ color: 'var(--color-danger)' }}>{actionError}</p>}
              <p style={{ margin: 0, fontSize: 13, color: 'var(--color-text-primary)', lineHeight: 1.5 }}>
                {pendingAction.kind === 'delete'
                  ? 'Diese Aktion entfernt die Rechnung vollständig aus dem System. PDF, Positionen und Ableitungen stehen danach nicht mehr zur Verfügung.'
                  : istEigeneNummer(pendingAction.invoiceNumber) ? 'Eine eigene Stornorechnung mit neuer Nummer hebt die ursprüngliche Rechnung auf.' : 'Die Rechnung bleibt nachvollziehbar gespeichert, wird aber aus aktiven Summen entfernt und als storniert markiert.'}
              </p>
              <div style={{ fontSize: 12, color: 'var(--color-text-secondary)', padding: '10px 12px', borderRadius: 'var(--radius-md)', border: '1px solid var(--color-border)', background: 'var(--color-surface-raised)' }}>
                {pendingAction.kind === 'delete'
                  ? 'Nur manuelle Rechnungen können hier gelöscht werden. Dieser Schritt ist nicht rückgängig zu machen.'
                  : istEigeneNummer(pendingAction.invoiceNumber) ? 'Die ursprüngliche Rechnung und ihre archivierten Dateien bleiben erhalten.' : 'Storno ist reversibel nachvollziehbar, Bearbeiten und Statuspflege sind danach jedoch nicht mehr aktiv.'}
              </div>
            </div>
            <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8, padding: '14px 18px', borderTop: '1px solid var(--color-border)', background: 'var(--color-surface-raised)' }}>
              <button
                type="button"
                onClick={() => setPendingAction(null)}
                style={{ minHeight: 34, padding: '0 14px', borderRadius: 'var(--radius-md)', border: '1px solid var(--color-border)', background: 'var(--color-surface)', color: 'var(--color-text-primary)', fontSize: 13, fontWeight: 600, cursor: 'pointer' }}
              >
                Abbrechen
              </button>
              <button
                type="button"
                onClick={() => {
                  if (pendingAction.kind === 'delete') void confirmDeleteInvoice(pendingAction.invoiceId)
                  else void confirmCancelInvoice(pendingAction.invoiceId)
                }}
                disabled={cancelMut.isPending || deleteMut.isPending || stornoMut.isPending}
                style={{ minHeight: 34, padding: '0 14px', borderRadius: 'var(--radius-md)', border: 'none', background: pendingAction.kind === 'delete' ? 'var(--color-danger)' : 'var(--color-warning)', color: 'var(--color-cta-fg)', fontSize: 13, fontWeight: 700, cursor: cancelMut.isPending || deleteMut.isPending ? 'wait' : 'pointer' }}
              >
                {pendingAction.kind === 'delete'
                  ? (deleteMut.isPending ? 'Löscht...' : 'Endgültig löschen')
                  : (cancelMut.isPending || stornoMut.isPending ? 'Storniert...' : istEigeneNummer(pendingAction.invoiceNumber) ? 'Stornorechnung erstellen' : 'Storno bestätigen')}
              </button>
            </div>
          </div>
        </div>
      ) : null}
    </div>
  )
}
