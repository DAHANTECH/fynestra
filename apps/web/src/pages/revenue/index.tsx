import { useEffect, useMemo, useRef, useState, type CSSProperties, type ReactNode } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useVirtualizer } from '@tanstack/react-virtual'
import { useSearchParams } from 'react-router-dom'
import { AlertTriangle, Check, ChevronDown, ChevronUp, Copy, Eye, FileDown, FileSpreadsheet, Mail, MapPin, Phone, Plus, Printer, RefreshCw, Save, Search, ShoppingBag, SlidersHorizontal, Upload, X } from 'lucide-react'
import { PageContainer } from '@/components/layout/PageContainer'
import { Toast, mkToast, type ToastMsg } from '@/components/ui/Toast'
import { invalidiereSteuerSichten } from '@/lib/api/taxReport'
import { createCustomer, importCustomersCsv, patchCustomer, syncCustomerTestimonials, syncWooCommerceCustomers, useCustomerQuery, useCustomersQuery, useWooCommerceKlaerungsbestandQuery, type CustomerCreate, type CustomerRow, type CustomerUpdate } from '@/lib/api/customers'
import {
  dismissCustomerDuplicate,
  mergeCustomerDuplicate,
  useCustomerDuplicatesQuery,
  type CustomerDuplicateCandidate,
} from '@/lib/api/customerDuplicates'
import { useDismissableLayer } from '@/lib/useDismissableLayer'
import { useAppStore } from '@/app/store/appStore'
import { InvoiceList } from './InvoiceList'
import Kundenansicht from './Kundenansicht'
import { isDemo } from '@/lib/api/client'
import { customerExportRows, downloadCustomersCsv, downloadCustomersExcel, shortProducts, TESTIMONIAL_LABELS } from './customerExport'
import { customerHasShaPurchase, getCustomerShaState } from './customerSha'
import {
  customerPanelFormFromRow,
  customerPanelFormIsDirty,
  duplicateReviewConfirmLabel,
  emptyCustomerCreate,
  shaReviewSaveLabel,
} from './customerPanel'
import {
  adjacentReviewCustomerId,
  customerReviewGuidance,
  compareCustomerReviewSummaries,
  getCustomerReviewSummary,
  matchesCustomerReviewFocus,
  type CustomerReviewFocus,
  type CustomerReviewSummary,
} from './customerReview'
import {
  buildKlaerungsbestandMeldung,
  buildReviewCompletionSummary,
  buildWooCommerceSyncMeldung,
  buildReviewProgress,
  collectReviewFocusCounts,
  resolveActiveReviewQueueCustomerId,
  type ReviewFocusCounts,
} from './customerReviewQueue'
import {
  collectReviewQueueBatchSelection,
  type ReviewQueueBatchDuplicateDecision,
} from './customerReviewBatch'
import { canSaveQuickSha, isSimpleQuickShaCandidate, quickShaFormIsDirty } from './customerQuickSha'
import {
  canSaveQuickDuplicate,
  getQuickDuplicateCandidate,
  quickDuplicateIsDirty,
  type QuickDuplicateEditorState,
} from './customerQuickDuplicate'
import {
  customerHasPurchaseHistory,
  customerSourceBucket,
  customerSourceDetail,
  matchesCustomerSourceFilter,
  matchesPurchaseHistoryFilter,
  type CustomerSourceFilter,
  type PurchaseHistoryFilter,
} from './customerSource'

type MainTab = 'kunden' | 'rechnungen' | 'kundenansicht'
type SortKey = 'name' | 'first_order_date' | 'last_order_date' | 'plz' | 'ort' | 'order_count' | 'revenue_brutto' | 'sha_version' | 'testimonial_status'
type SortDirection = 'asc' | 'desc'
type MatchMode = 'all' | 'any'
type PageSize = '50' | '100' | '200' | '500' | 'all'
type TestimonialFilter = 'all' | 'with' | 'without'

interface CustomerPanelSaveOptions {
  advanceReview?: boolean
  fromCustomerId?: string
  completedFocus?: 'sha' | 'duplicate'
}

interface CustomerReviewNavigation {
  focusLabel: string
  currentIndex: number
  total: number
  remainingAfter: number
  hasPrev: boolean
  hasNext: boolean
  onPrev: () => void
  onNext: () => void
}

interface CustomerSaveRequest {
  body: CustomerUpdate
  advanceReview?: boolean
  afterSave?: () => void
  completedFocus?: 'sha' | 'duplicate'
}

interface PendingPanelAction {
  label: string
  proceed: () => void
}

interface ReviewCompletionFeedback {
  focus: 'sha' | 'duplicate'
  message: string
  detail: string
  note?: string | null
}

type ReviewBatchConfirmState =
  | {
      kind: 'sha'
      customerIds: string[]
      shaVersion: string
      selectedCount: number
      blockedCount: number
    }
  | {
      kind: 'duplicate_keep'
      decisions: ReviewQueueBatchDuplicateDecision[]
      selectedCount: number
      blockedCount: number
    }

interface QuickShaEditorState {
  customerId: string
  initialValue: string
  value: string
}

const STATUS_LABELS: Record<CustomerRow['status'], string> = {
  active: 'Aktiv',
  inactive: 'Inaktiv',
  blocked: 'Gesperrt',
}

const SHA_FILTERS = ['V1', 'V2', 'V3', 'V4', 'V5'] as const
type ProductKpiLabel = string
const CALLING_CODES: Record<string, string> = {
  AT: '43',
  CH: '41',
  DE: '49',
  ES: '34',
  FR: '33',
  GB: '44',
  HU: '36',
  IT: '39',
  LI: '423',
  LU: '352',
  NL: '31',
  PL: '48',
}
const KEEP_LEADING_ZERO_CALLING_CODES = new Set(['39'])

const fieldStyle: CSSProperties = {
  width: '100%',
  fontFamily: 'inherit',
  fontSize: 13,
  padding: '7px 9px',
  borderRadius: 'var(--radius-md)',
  border: '1px solid var(--color-border)',
  background: '#ffffff',
  color: '#181b1a',
  WebkitTextFillColor: '#181b1a',
  caretColor: 'var(--color-primary-600)',
}

function fmtMoney(n: number) {
  return n.toLocaleString('de-DE', { minimumFractionDigits: 0, maximumFractionDigits: 0 }) + ' EUR'
}

function fmtDate(d: string | null) {
  if (!d) return '-'
  const [yr, mo, day] = d.split('-')
  if (!yr || !mo || !day) return d
  return `${day}.${mo}.${yr}`
}

function fmtDateTime(d: string | null) {
  if (!d) return '-'
  const date = fmtDate(d.slice(0, 10))
  const time = d.includes('T') ? d.slice(11, 16) : d.slice(11, 16)
  return time && time.includes(':') ? `${date}, ${time}` : date
}

function normalizePhoneForDial(phone: string | null, country?: string | null) {
  const raw = (phone || '').trim()
  if (!raw) return ''
  const land = (country || '').trim().toUpperCase()
  const countryCode = CALLING_CODES[land]
  const compact = raw.replace(/[^\d+]/g, '')

  if (compact.startsWith('+')) {
    const digits = compact.slice(1).replace(/\D/g, '')
    if (!digits) return ''
    if (countryCode && !KEEP_LEADING_ZERO_CALLING_CODES.has(countryCode) && digits.startsWith(`${countryCode}0`)) {
      return `+${countryCode}${digits.slice(countryCode.length + 1)}`
    }
    return `+${digits}`
  }

  const digits = compact.replace(/\D/g, '')
  if (!digits) return ''
  if (digits.startsWith('00')) {
    return normalizePhoneForDial(`+${digits.slice(2)}`, country)
  }
  if (countryCode) {
    if (!KEEP_LEADING_ZERO_CALLING_CODES.has(countryCode) && digits.startsWith(`${countryCode}0`)) return `+${countryCode}${digits.slice(countryCode.length + 1)}`
    if (digits.startsWith(countryCode) && digits.length > countryCode.length + 4) return `+${digits}`
    return `+${countryCode}${KEEP_LEADING_ZERO_CALLING_CODES.has(countryCode) ? digits : digits.replace(/^0+/, '')}`
  }
  return digits.startsWith('+') ? digits : `+${digits}`
}

function telHref(phone: string | null, country?: string | null) {
  const normalized = normalizePhoneForDial(phone, country)
  return normalized ? `tel:${normalized}` : undefined
}

function googleMapsPostalHref(customer: CustomerRow) {
  const location = [customer.plz, customer.ort, customer.land].filter(Boolean).join(' ')
  return location ? `https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(location)}` : undefined
}

function orderShaVersion(order: CustomerRow['order_history'][number]): string | null {
  return order.paid ? order.product_version ?? null : null
}

function mailHref(email: string | null) {
  return email ? `mailto:${email}` : undefined
}

function canonicalProduct(product: string) {
  return product.trim()
}

function customerProductSet(customer: CustomerRow) {
  const values = new Set<string>()
  ;(customer.order_history ?? [])
    .filter(order => order.paid)
    .forEach(order => order.products.forEach(p => values.add(canonicalProduct(p))))
  return values
}

function customerProductKpiSet(customer: CustomerRow) {
  return customerProductSet(customer)
}

function duplicateCandidatesByCustomerMap(candidates: CustomerDuplicateCandidate[]) {
  const grouped = new Map<string, CustomerDuplicateCandidate[]>()
  candidates.forEach(candidate => {
    grouped.set(candidate.left_customer.id, [...(grouped.get(candidate.left_customer.id) ?? []), candidate])
    grouped.set(candidate.right_customer.id, [...(grouped.get(candidate.right_customer.id) ?? []), candidate])
  })
  return grouped
}

function duplicateOtherCustomer(candidate: CustomerDuplicateCandidate, customerId: string) {
  return candidate.left_customer.id === customerId ? candidate.right_customer : candidate.left_customer
}

function SortButton({ label, sortKey, activeKey, direction, onSort, align = 'left' }: {
  label: string
  sortKey: SortKey
  activeKey: SortKey
  direction: SortDirection
  onSort: (key: SortKey) => void
  align?: 'left' | 'right' | 'center'
}) {
  const active = sortKey === activeKey
  const [hovered, setHovered] = useState(false)
  const showArrows = hovered || active
  return (
    <button
      type="button"
      aria-label={`Nach ${label} sortieren`}
      title={`Nach ${label} sortieren`}
      onClick={() => onSort(sortKey)}
      onMouseEnter={() => setHovered(true)}
      onMouseLeave={() => setHovered(false)}
      onFocus={() => setHovered(true)}
      onBlur={() => setHovered(false)}
      style={{
        width: '100%',
        display: 'inline-flex',
        alignItems: 'center',
        justifyContent: align === 'right' ? 'flex-end' : align === 'center' ? 'center' : 'flex-start',
        gap: 5,
        border: 'none',
        background: 'transparent',
        color: active ? 'var(--color-text-primary)' : 'var(--color-text-muted)',
        font: 'inherit',
        fontSize: 11,
        fontWeight: active ? 700 : 600,
        textTransform: 'uppercase',
        letterSpacing: '0.04em',
        textAlign: align,
        cursor: 'pointer',
        padding: 0,
      }}
    >
      <span>{label}</span>
      <span
        aria-hidden="true"
        style={{
          display: 'inline-flex',
          flexDirection: 'column',
          opacity: showArrows ? 1 : 0,
          transition: 'opacity 120ms ease',
          color: active ? 'var(--color-primary-600)' : 'var(--color-text-muted)',
          transform: 'translateY(-0.5px)',
        }}
      >
        <ChevronUp size={10} strokeWidth={2.8} style={{ opacity: active && direction === 'asc' ? 1 : 0.46, marginBottom: -3 }} />
        <ChevronDown size={10} strokeWidth={2.8} style={{ opacity: active && direction === 'desc' ? 1 : 0.46 }} />
      </span>
    </button>
  )
}

function Badge({ children, tone = 'neutral' }: { children: ReactNode; tone?: 'neutral' | 'good' | 'warn' }) {
  const styles = {
    neutral: { bg: 'var(--color-surface-raised)', fg: 'var(--color-text-muted)' },
    good: { bg: 'var(--status-active-bg)', fg: 'var(--status-active-fg)' },
    warn: { bg: 'var(--status-paused-bg)', fg: 'var(--status-paused-fg)' },
  }[tone]
  return (
    <span style={{ display: 'inline-flex', alignItems: 'center', minHeight: 22, padding: '2px 8px', borderRadius: 999, background: styles.bg, color: styles.fg, fontSize: 12, fontWeight: 600 }}>
      {children}
    </span>
  )
}

function FilterPill({ label, active, count, onClick }: { label: string; active: boolean; count?: number; onClick: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      style={{
        height: 32,
        minWidth: 0,
        padding: '0 9px',
        borderRadius: 'var(--radius-md)',
        border: `1px solid ${active ? 'var(--color-primary-600)' : 'var(--color-border)'}`,
        background: active ? 'color-mix(in srgb, var(--color-primary-600) 12%, transparent)' : 'var(--color-surface-raised)',
        color: active ? 'var(--color-accent-text)' : 'var(--color-text-secondary)',
        fontSize: 12,
        fontWeight: active ? 700 : 500,
        cursor: 'pointer',
        fontFamily: 'inherit',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'space-between',
        gap: 8,
      }}
    >
      <span style={{ minWidth: 0, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{label}</span>
      {typeof count === 'number' && <span style={{ flex: '0 0 auto', color: 'var(--color-text-muted)' }}>{count}</span>}
    </button>
  )
}

function printCustomers(customers: CustomerRow[]) {
  const rows = customerExportRows(customers)
  const headers = ['Name', 'Email', 'Telefon', 'PLZ', 'Ort', 'Produktversion', 'LetzterKauf', 'Einkaeufe', 'Total', 'Feedback']
  const escapeHtml = (value: unknown) => String(value ?? '').replace(/[&<>"']/g, char => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[char] ?? char))
  const html = `<!doctype html><html><head><meta charset="utf-8" /><title>Fynestra Kunden</title><style>body{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;margin:24px;color:#111}h1{font-size:20px;margin:0 0 14px}table{width:100%;border-collapse:collapse;font-size:11px}th{text-align:left;background:#f3f4f6}th,td{border:1px solid #ddd;padding:6px 8px;vertical-align:top}</style></head><body><h1>Fynestra Kunden (${customers.length})</h1><table><thead><tr>${headers.map(h => `<th>${escapeHtml(h)}</th>`).join('')}</tr></thead><tbody>${rows.map(row => `<tr>${headers.map(header => `<td>${escapeHtml(row[header as keyof typeof row])}</td>`).join('')}</tr>`).join('')}</tbody></table><script>window.print()</script></body></html>`
  const win = window.open('', '_blank')
  if (!win) return
  win.document.write(html)
  win.document.close()
}

function AccordionDetails({ customer }: { customer: CustomerRow }) {
  const address = [customer.strasse, [customer.plz, customer.ort].filter(Boolean).join(' '), customer.land].filter(Boolean).join(', ')
  const phoneDial = normalizePhoneForDial(customer.phone, customer.land)
  const shaState = getCustomerShaState(customer)
  return (
    <div style={{ padding: '12px 14px 14px 48px', background: 'var(--color-surface-raised)', borderTop: '1px solid var(--color-border)' }}>
      <div style={{ display: 'grid', gridTemplateColumns: 'minmax(180px, 1fr) minmax(220px, 1.4fr) minmax(240px, 1.6fr)', gap: 14 }}>
        <div style={{ display: 'grid', gap: 7, fontSize: 13 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 7, color: 'var(--color-text-muted)' }}><Mail size={14} />{customer.email || '-'}</div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 7, color: 'var(--color-text-muted)' }}><Phone size={14} />{phoneDial || customer.phone || '-'}</div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 7, color: 'var(--color-text-muted)' }}><MapPin size={14} />{address || '-'}</div>
        </div>
        <div style={{ display: 'grid', gap: 7 }}>
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            <Badge tone={shaState.tone}>{shaState.effectiveVersion || 'Keine Produktversion'}</Badge>
            {shaState.needsReview && <Badge tone="warn">Produktversion prüfen</Badge>}
            <Badge tone={customer.testimonial_status === 'received' ? 'good' : customer.testimonial_status === 'unknown' ? 'neutral' : 'warn'}>{TESTIMONIAL_LABELS[customer.testimonial_status]}</Badge>
          </div>
          <div style={{ fontSize: 12, color: 'var(--color-text-muted)' }}>{customerSourceDetail(customer)}</div>
          <div style={{ fontSize: 12, color: shaState.needsReview ? 'var(--status-paused-fg)' : 'var(--color-text-muted)' }}>{shaState.statusLabel}</div>
          <div style={{ fontSize: 12, color: 'var(--color-text-muted)' }}>{shortProducts(customer.products)}</div>
        </div>
        <div style={{ display: 'grid', gap: 6 }}>
          {(customer.order_history ?? []).slice(0, 4).map(order => (
            <div key={order.id} style={{ display: 'grid', gridTemplateColumns: '88px 1fr 86px', gap: 8, alignItems: 'center', fontSize: 12 }}>
              <span style={{ color: 'var(--color-text-muted)' }}>{fmtDate(order.date)}</span>
              <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                {shortProducts(order.products)}
                {orderShaVersion(order) && <span style={{ marginLeft: 6 }}><Badge tone="good">{orderShaVersion(order)}</Badge></span>}
              </span>
              <span style={{ textAlign: 'right', fontVariantNumeric: 'tabular-nums' }}>{fmtMoney(order.total_brutto)}</span>
            </div>
          ))}
          {(customer.order_history ?? []).length === 0 && <span style={{ fontSize: 12, color: 'var(--color-text-muted)' }}>Keine Bestellhistorie vorhanden.</span>}
        </div>
      </div>
    </div>
  )
}

function OrderHistoryRow({ order }: { order: CustomerRow['order_history'][number] }) {
  const shaVersion = orderShaVersion(order)
  return (
    <div style={{ display: 'grid', gridTemplateColumns: '92px 1fr 86px', gap: 8, padding: '8px 10px', borderBottom: '1px solid var(--color-border)', fontSize: 12 }}>
      <span style={{ color: 'var(--color-text-muted)' }}>{fmtDate(order.date)}</span>
      <span>
        <span style={{ display: 'flex', gap: 6, alignItems: 'center', flexWrap: 'wrap' }}>
          <span>{shortProducts(order.products)}</span>
          {shaVersion && <Badge tone="good">{shaVersion}</Badge>}
        </span>
        <span style={{ color: 'var(--color-text-muted)' }}>#{order.order_number || order.external_order_id} · {order.status || '-'}</span>
      </span>
      <span style={{ textAlign: 'right', fontVariantNumeric: 'tabular-nums' }}>{fmtMoney(order.total_brutto)}</span>
    </div>
  )
}

function CustomerRowView({ customer, odd, expanded, onToggle, onOpenPanel, selectionMode = false, selected = false, onSelect, reviewSummary }: {
  customer: CustomerRow
  odd: boolean
  expanded: boolean
  onToggle: () => void
  onOpenPanel: () => void
  selectionMode?: boolean
  selected?: boolean
  onSelect?: (checked: boolean) => void
  reviewSummary?: CustomerReviewSummary
}) {
  const shaState = getCustomerShaState(customer)
  const gridColumns = `${selectionMode ? '66px' : '36px'} minmax(170px, 1.35fr) 82px minmax(130px, 1fr) 120px 84px 88px 76px 100px 100px 54px`
  return (
    <div style={{ borderBottom: '1px solid var(--color-border)', background: odd ? 'var(--color-surface-raised)' : 'var(--color-surface)' }}>
      <div
        role="button"
        tabIndex={0}
        aria-expanded={expanded}
        onClick={onToggle}
        onKeyDown={event => {
          if (event.key === 'Enter' || event.key === ' ') {
            event.preventDefault()
            onToggle()
          }
        }}
        style={{ width: '100%', display: 'grid', gridTemplateColumns: gridColumns, alignItems: 'center', minHeight: 52, border: 'none', background: 'transparent', color: 'var(--color-text-primary)', cursor: 'pointer', textAlign: 'left', padding: 0 }}
      >
        <span style={{ display: 'flex', justifyContent: 'center', alignItems: 'center', gap: 6, color: 'var(--color-text-muted)' }}>
          {selectionMode && (
            <input
              type="checkbox"
              checked={!!selected}
              aria-label={`${customer.name} markieren`}
              onClick={event => event.stopPropagation()}
              onChange={event => onSelect?.(event.target.checked)}
              style={{ width: 15, height: 15, accentColor: 'var(--color-primary-600)', cursor: 'pointer' }}
            />
          )}
          {expanded ? <ChevronUp size={16} /> : <ChevronDown size={16} />}
        </span>
        <span style={{ padding: '6px 10px', minWidth: 0 }}>
          <span style={{ display: 'block', fontSize: 13, fontWeight: 650, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{customer.display_name || customer.name}</span>
          <span style={{ display: 'flex', alignItems: 'center', gap: 6, minWidth: 0, flexWrap: 'wrap' }}>
            <span style={{ minWidth: 0, fontSize: 12, color: 'var(--color-text-muted)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{customer.email || '-'}</span>
            {reviewSummary?.critical && <Badge tone="warn">Kritisch</Badge>}
            {reviewSummary?.hasDuplicateReview && !reviewSummary.critical && <Badge tone="warn">Dubletten {reviewSummary.duplicateCount}</Badge>}
            {reviewSummary?.hasShaReview && <Badge tone="warn">Produktversion prüfen</Badge>}
          </span>
        </span>
        <span style={{ padding: '6px 10px', fontSize: 12, color: 'var(--color-text-muted)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', fontVariantNumeric: 'tabular-nums' }}>{customer.plz || '-'}</span>
        <span style={{ padding: '6px 10px', fontSize: 12, color: 'var(--color-text-muted)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{[customer.ort, customer.land].filter(Boolean).join(' ') || '-'}</span>
        <span style={{ padding: '6px 10px', fontSize: 13, color: shaState.needsReview ? 'var(--status-paused-fg)' : 'inherit' }} title={shaState.statusLabel}>{shaState.effectiveVersion || '-'}</span>
        <span style={{ padding: '6px 10px', fontSize: 12 }}>{fmtDate(customer.first_order_date)}</span>
        <span style={{ padding: '6px 10px', fontSize: 12 }}>{fmtDate(customer.last_order_date)}</span>
        <span style={{ padding: '6px 10px', fontSize: 13, textAlign: 'right', fontVariantNumeric: 'tabular-nums' }}>{customer.order_count || '-'}</span>
        <span style={{ padding: '6px 10px', fontSize: 13, textAlign: 'right', fontVariantNumeric: 'tabular-nums' }}>{fmtMoney(customer.revenue_brutto || 0)}</span>
        <span style={{ padding: '6px 10px', display: 'flex', gap: 6, flexWrap: 'wrap' }}>
          <Badge tone={customer.testimonial_status === 'received' ? 'good' : 'neutral'}>{TESTIMONIAL_LABELS[customer.testimonial_status]}</Badge>
        </span>
        <span style={{ padding: '6px 8px', display: 'flex', justifyContent: 'center' }}>
          <button
            type="button"
            aria-label={`Kundendaten von ${customer.name} öffnen`}
            title="Kundendaten öffnen"
            onClick={e => { e.stopPropagation(); onOpenPanel() }}
            style={{ width: 32, height: 32, borderRadius: 'var(--radius-md)', border: '1px solid var(--color-border)', background: 'var(--color-surface)', color: 'var(--color-text-primary)', display: 'inline-flex', alignItems: 'center', justifyContent: 'center', cursor: 'pointer' }}
          >
            <Eye size={16} />
          </button>
        </span>
      </div>
      {expanded && <AccordionDetails customer={customer} />}
    </div>
  )
}

function ContactAction({ href, icon, label, disabled }: { href?: string; icon: ReactNode; label: string; disabled?: boolean }) {
  if (disabled || !href) {
    return <span style={{ display: 'inline-flex', alignItems: 'center', gap: 7, padding: '7px 10px', borderRadius: 'var(--radius-md)', border: '1px solid var(--color-border)', color: 'var(--color-text-muted)', fontSize: 13 }}>{icon}{label}</span>
  }
  const external = href.startsWith('http')
  return (
    <a href={href} target={external ? '_blank' : undefined} rel={external ? 'noreferrer' : undefined} style={{ display: 'inline-flex', alignItems: 'center', gap: 7, padding: '7px 10px', borderRadius: 'var(--radius-md)', border: '1px solid var(--color-border)', color: 'var(--color-primary-600)', fontSize: 13, textDecoration: 'none', fontWeight: 700 }}>
      {icon}{label}
    </a>
  )
}

function ProfileItem({ label, value, href }: { label: string; value?: string | null; href?: string }) {
  const content = value || '-'
  const external = href?.startsWith('http')
  return (
    <div style={{ display: 'grid', gap: 2, minWidth: 0 }}>
      <span style={{ fontSize: 11, color: 'var(--color-text-muted)', textTransform: 'uppercase', letterSpacing: '0.04em' }}>{label}</span>
      {href && value ? (
        <a href={href} target={external ? '_blank' : undefined} rel={external ? 'noreferrer' : undefined} style={{ color: 'var(--color-primary-600)', fontSize: 13, overflowWrap: 'anywhere' }}>{content}</a>
      ) : (
        <span style={{ fontSize: 13, overflowWrap: 'anywhere' }}>{content}</span>
      )}
    </div>
  )
}

function testimonialCopyText(customer: CustomerRow, testimonial: CustomerRow['testimonials'][number]) {
  const lines = [
    customer.display_name || customer.name,
    customer.email || '',
    testimonial.form_title || 'Typeform-Erfahrungsbericht',
    testimonial.submitted_at ? fmtDateTime(testimonial.submitted_at) : '',
    testimonial.rating !== null ? `${testimonial.rating.toLocaleString('de-DE')} Sterne` : '',
    '',
    ...testimonial.answers.flatMap(answer => [answer.question, answer.answer, '']),
  ].filter(line => line !== undefined)
  return lines.join('\n').trim()
}

function TestimonialSection({ customer }: { customer: CustomerRow }) {
  const [copiedId, setCopiedId] = useState<string | null>(null)

  async function copyTestimonial(testimonial: CustomerRow['testimonials'][number]) {
    const text = testimonialCopyText(customer, testimonial)
    await navigator.clipboard.writeText(text)
    setCopiedId(testimonial.id)
    window.setTimeout(() => setCopiedId(prev => prev === testimonial.id ? null : prev), 1600)
  }

  return (
    <section style={{ display: 'grid', gap: 10 }}>
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 10 }}>
        <h3 style={{ margin: 0, fontSize: 13, textTransform: 'uppercase', letterSpacing: '0.04em', color: 'var(--color-text-muted)' }}>Erfahrungsberichte</h3>
        <Badge tone={(customer.testimonials ?? []).length > 0 ? 'good' : 'neutral'}>{(customer.testimonials ?? []).length.toLocaleString('de-DE')}</Badge>
      </div>
      {(customer.testimonials ?? []).length === 0 ? (
        <div style={{ border: '1px solid var(--color-border)', borderRadius: 'var(--radius-card)', padding: 12, fontSize: 12, color: 'var(--color-text-muted)' }}>
          Kein Typeform-Erfahrungsbericht mit dieser E-Mail gefunden.
        </div>
      ) : (
        <div style={{ display: 'grid', gap: 10 }}>
          {(customer.testimonials ?? []).map(testimonial => (
            <div key={testimonial.id} style={{ border: '1px solid var(--color-border)', borderRadius: 'var(--radius-card)', overflow: 'hidden', background: 'var(--color-surface)' }}>
              <div style={{ padding: '10px 12px', borderBottom: '1px solid var(--color-border)', background: 'var(--color-surface-raised)', display: 'grid', gap: 4 }}>
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 10 }}>
                  <strong style={{ fontSize: 13 }}>{testimonial.form_title || 'Typeform'}</strong>
                  <div style={{ display: 'inline-flex', alignItems: 'center', gap: 8 }}>
                    <span style={{ fontSize: 12, color: 'var(--color-text-muted)' }}>{fmtDateTime(testimonial.submitted_at)}</span>
                    <button
                      type="button"
                      onClick={() => copyTestimonial(testimonial)}
                      aria-label="Erfahrungsbericht kopieren"
                      title="Erfahrungsbericht kopieren"
                      style={{
                        minHeight: 30,
                        display: 'inline-flex',
                        alignItems: 'center',
                        justifyContent: 'center',
                        gap: 6,
                        padding: '5px 9px',
                        borderRadius: 'var(--radius-md)',
                        border: '1px solid var(--color-primary-600)',
                        background: copiedId === testimonial.id ? 'var(--status-active-bg)' : 'color-mix(in srgb, var(--color-primary-600) 8%, var(--color-surface))',
                        color: copiedId === testimonial.id ? 'var(--status-active-fg)' : 'var(--color-primary-600)',
                        cursor: 'pointer',
                        fontSize: 12,
                        fontWeight: 750,
                        lineHeight: 1,
                        whiteSpace: 'nowrap',
                      }}
                    >
                      {copiedId === testimonial.id ? <Check size={14} /> : <Copy size={14} />}
                      <span>{copiedId === testimonial.id ? 'Kopiert' : 'Kopieren'}</span>
                    </button>
                  </div>
                </div>
                <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', fontSize: 12, color: 'var(--color-text-muted)' }}>
                  {testimonial.respondent_name && <span>{testimonial.respondent_name}</span>}
                  {testimonial.rating !== null && <span>{testimonial.rating.toLocaleString('de-DE')} Sterne</span>}
                </div>
              </div>
              <div style={{ display: 'grid' }}>
                {testimonial.answers.map((answer, idx) => {
                  const isLink = answer.type === 'file_url' || answer.type === 'url'
                  return (
                    <div key={`${testimonial.id}-${idx}`} style={{ padding: '9px 12px', borderBottom: idx === testimonial.answers.length - 1 ? 'none' : '1px solid var(--color-border)', display: 'grid', gap: 4 }}>
                      <span style={{ fontSize: 11, color: 'var(--color-text-muted)', lineHeight: 1.35 }}>{answer.question}</span>
                      {isLink ? (
                        <a href={answer.answer} target="_blank" rel="noreferrer" style={{ color: 'var(--color-primary-600)', fontSize: 13, overflowWrap: 'anywhere' }}>Datei öffnen</a>
                      ) : (
                        <span style={{ fontSize: 13, lineHeight: 1.45, whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>{answer.answer}</span>
                      )}
                    </div>
                  )
                })}
              </div>
            </div>
          ))}
        </div>
      )}
    </section>
  )
}

function ReviewHistorySection({ customer }: { customer: CustomerRow }) {
  const entries = customer.review_history ?? []

  return (
    <section style={{ display: 'grid', gap: 10 }}>
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 10 }}>
        <h3 style={{ margin: 0, fontSize: 13, textTransform: 'uppercase', letterSpacing: '0.04em', color: 'var(--color-text-muted)' }}>Review-Historie</h3>
        <Badge tone={entries.length > 0 ? 'good' : 'neutral'}>{entries.length.toLocaleString('de-DE')}</Badge>
      </div>
      {entries.length === 0 ? (
        <div style={{ border: '1px solid var(--color-border)', borderRadius: 'var(--radius-card)', padding: 12, fontSize: 12, color: 'var(--color-text-muted)', background: 'var(--color-surface)' }}>
          Noch keine nachvollziehbaren Review-Aktionen für diesen Kontakt.
        </div>
      ) : (
        <div style={{ border: '1px solid var(--color-border)', borderRadius: 'var(--radius-card)', overflow: 'hidden', background: 'var(--color-surface)' }}>
          {entries.map((entry, index) => (
            <div
              key={entry.id}
              style={{
                padding: '10px 12px',
                borderBottom: index === entries.length - 1 ? 'none' : '1px solid var(--color-border)',
                display: 'grid',
                gap: 5,
              }}
            >
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8, flexWrap: 'wrap' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                  <strong style={{ fontSize: 13, color: 'var(--color-text-primary)' }}>{entry.action}</strong>
                  <Badge tone={entry.kind === 'duplicate' ? 'warn' : 'good'}>{entry.kind === 'duplicate' ? 'Dublette' : 'Produktversion'}</Badge>
                  {entry.source && <Badge>{entry.source}</Badge>}
                </div>
                <span style={{ fontSize: 12, color: 'var(--color-text-muted)' }}>{fmtDateTime(entry.happened_at)}</span>
              </div>
              <span style={{ fontSize: 12, color: 'var(--color-text-secondary)' }}>{entry.detail}</span>
              {entry.reason && !['queue_batch_sha', 'queue_quick_sha', 'flyout_sha'].includes(entry.reason) && (
                <span style={{ fontSize: 12, color: 'var(--color-text-muted)' }}>Grund: {entry.reason}</span>
              )}
            </div>
          ))}
        </div>
      )}
    </section>
  )
}

function DuplicateReviewSection({
  customer,
  candidates,
  onSaved,
  autoAdvanceReview = false,
  hasNextReview = false,
  requestTransition,
}: {
  customer: CustomerRow
  candidates: CustomerDuplicateCandidate[]
  onSaved: (customer: CustomerRow, options?: CustomerPanelSaveOptions) => void
  autoAdvanceReview?: boolean
  hasNextReview?: boolean
  requestTransition: (label: string, proceed: () => void) => void
}) {
  const queryClient = useQueryClient()
  const [activeReviewKey, setActiveReviewKey] = useState<string | null>(null)
  const [activeAction, setActiveAction] = useState<'merge' | 'keep' | null>(null)
  const [reason, setReason] = useState('')

  const dismissMutation = useMutation({
    mutationFn: dismissCustomerDuplicate,
    onSuccess: result => {
      setActiveReviewKey(null)
      setActiveAction(null)
      setReason('')
      onSaved(result.primary_customer, {
        advanceReview: autoAdvanceReview,
        fromCustomerId: customer.id,
        completedFocus: 'duplicate',
      })
      queryClient.invalidateQueries({ queryKey: ['customer-duplicates'] })
      queryClient.invalidateQueries({ queryKey: ['customers'] })
    },
  })

  const mergeMutation = useMutation({
    mutationFn: mergeCustomerDuplicate,
    onSuccess: result => {
      setActiveReviewKey(null)
      setActiveAction(null)
      setReason('')
      onSaved(result.primary_customer, {
        advanceReview: autoAdvanceReview,
        fromCustomerId: customer.id,
        completedFocus: 'duplicate',
      })
      queryClient.invalidateQueries({ queryKey: ['customer-duplicates'] })
      queryClient.invalidateQueries({ queryKey: ['customers'] })
      // Zusammenführen hängt die Belege auf den Hauptkunden um.
      invalidiereSteuerSichten(queryClient)
    },
  })

  if (candidates.length === 0) return null
  const isBusy = dismissMutation.isPending || mergeMutation.isPending

  return (
    <section style={{ display: 'grid', gap: 10 }}>
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 10 }}>
        <h3 style={{ margin: 0, fontSize: 13, textTransform: 'uppercase', letterSpacing: '0.04em', color: 'var(--color-text-muted)' }}>Review-Fälle</h3>
        <Badge tone="warn">{candidates.length.toLocaleString('de-DE')}</Badge>
      </div>
      <div style={{ display: 'grid', gap: 10 }}>
        {candidates.map(candidate => {
          const otherCustomer = duplicateOtherCustomer(candidate, customer.id)
          const currentIsPrimary = candidate.suggested_primary_customer_id === customer.id
          const expanded = activeReviewKey === candidate.review_key
          return (
            <div key={candidate.review_key} style={{ border: '1px solid var(--color-border)', borderRadius: 'var(--radius-card)', background: 'var(--color-surface)', padding: 12, display: 'grid', gap: 10 }}>
              <div style={{ display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between', gap: 10 }}>
                <div style={{ display: 'grid', gap: 4 }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                    <strong style={{ fontSize: 13 }}>{otherCustomer.display_name || otherCustomer.name}</strong>
                    <Badge tone={currentIsPrimary ? 'good' : 'warn'}>{currentIsPrimary ? 'Dieser Eintrag bleibt führend' : 'Anderer Eintrag ist führend'}</Badge>
                  </div>
                  <span style={{ fontSize: 12, color: 'var(--color-text-muted)' }}>
                    {[otherCustomer.email, [otherCustomer.plz, otherCustomer.ort].filter(Boolean).join(' '), otherCustomer.land].filter(Boolean).join(' · ') || '-'}
                  </span>
                  <span style={{ fontSize: 12, color: 'var(--color-text-muted)' }}>
                    {candidate.reason_labels.join(', ')} · Score {candidate.confidence}
                  </span>
                </div>
                <AlertTriangle size={16} style={{ color: 'var(--status-paused-fg)', marginTop: 2, flex: '0 0 auto' }} />
              </div>

              <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                <button
                  type="button"
                  onClick={() => {
                    setActiveReviewKey(candidate.review_key)
                    setActiveAction('merge')
                    setReason('')
                  }}
                  disabled={isBusy}
                  style={{ display: 'inline-flex', alignItems: 'center', gap: 6, minHeight: 32, padding: '0 10px', borderRadius: 'var(--radius-md)', border: '1px solid var(--color-primary-600)', background: 'color-mix(in srgb, var(--color-primary-600) 10%, var(--color-surface))', color: 'var(--color-primary-600)', fontSize: 12, fontWeight: 700, cursor: isBusy ? 'wait' : 'pointer' }}
                >
                  <Check size={14} /> {currentIsPrimary ? 'Zusammenführen' : 'In anderen Eintrag führen'}
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setActiveReviewKey(candidate.review_key)
                    setActiveAction('keep')
                    setReason('')
                  }}
                  disabled={isBusy}
                  style={{ display: 'inline-flex', alignItems: 'center', gap: 6, minHeight: 32, padding: '0 10px', borderRadius: 'var(--radius-md)', border: '1px solid var(--color-border)', background: 'var(--color-surface-raised)', color: 'var(--color-text-secondary)', fontSize: 12, fontWeight: 700, cursor: isBusy ? 'wait' : 'pointer' }}
                >
                  <X size={14} /> Getrennt lassen
                </button>
              </div>

              {expanded && (
                <div style={{ display: 'grid', gap: 8, paddingTop: 10, borderTop: '1px solid var(--color-border)' }}>
                  <div style={{ fontSize: 12, color: 'var(--color-text-muted)' }}>
                    {activeAction === 'merge'
                      ? currentIsPrimary
                        ? 'Bestellhistorie, Erfahrungsberichte und Aliase des anderen Eintrags werden diesem Kunden zugeordnet.'
                        : 'Dieser Eintrag wird in den vorgeschlagenen Hauptkontakt übernommen und verschwindet danach aus der aktiven Kundenliste.'
                      : 'Diese Kombination wird als geprüft markiert und künftig nicht mehr als Review-Fall vorgeschlagen.'}
                  </div>
                  <label style={{ fontSize: 12, color: 'var(--color-text-muted)' }}>
                    Grund / Notiz
                    <textarea
                      value={reason}
                      onChange={event => setReason(event.target.value)}
                      rows={3}
                      style={{ ...fieldStyle, resize: 'vertical', marginTop: 4 }}
                    />
                  </label>
                  <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                    <button
                      type="button"
                      disabled={isBusy}
                      onClick={() => {
                        requestTransition(
                          activeAction === 'merge'
                            ? 'Dubletten-Entscheidung übernehmen'
                            : 'Dubletten-Fall als getrennt markieren',
                          () => {
                            if (activeAction === 'merge') {
                              mergeMutation.mutate({
                                primary_customer_id: candidate.suggested_primary_customer_id,
                                secondary_customer_id: candidate.suggested_primary_customer_id === customer.id ? otherCustomer.id : customer.id,
                                reason: reason.trim() || null,
                              })
                              return
                            }
                            dismissMutation.mutate({
                              customer_a_id: customer.id,
                              customer_b_id: otherCustomer.id,
                              reason: reason.trim() || null,
                            })
                          },
                        )
                      }}
                      style={{ display: 'inline-flex', alignItems: 'center', gap: 6, minHeight: 32, padding: '0 10px', borderRadius: 'var(--radius-md)', border: '1px solid var(--color-primary-600)', background: 'var(--color-primary-600)', color: 'var(--color-cta-fg)', fontSize: 12, fontWeight: 700, cursor: isBusy ? 'wait' : 'pointer' }}
                    >
                      <Save size={14} />
                      {duplicateReviewConfirmLabel({
                        action: activeAction ?? 'keep',
                        currentIsPrimary,
                        autoAdvanceReview,
                        hasNext: hasNextReview,
                      })}
                    </button>
                    <button
                      type="button"
                      disabled={isBusy}
                      onClick={() => {
                        setActiveReviewKey(null)
                        setActiveAction(null)
                        setReason('')
                      }}
                      style={{ display: 'inline-flex', alignItems: 'center', gap: 6, minHeight: 32, padding: '0 10px', borderRadius: 'var(--radius-md)', border: '1px solid var(--color-border)', background: 'var(--color-surface)', color: 'var(--color-text-secondary)', fontSize: 12, fontWeight: 700, cursor: isBusy ? 'wait' : 'pointer' }}
                    >
                      Abbrechen
                    </button>
                  </div>
                </div>
              )}
            </div>
          )
        })}
      </div>
    </section>
  )
}

function ReviewWorkSummarySection({
  customer,
  duplicateCandidates,
  reviewSummary,
  reviewNavigation,
  phoneDial,
  mapsHref,
  form,
  set,
  previewShaState,
  onSaveAndAdvance,
  saveAndAdvanceLabel,
  saveDisabled,
}: {
  customer: CustomerRow
  duplicateCandidates: CustomerDuplicateCandidate[]
  reviewSummary: CustomerReviewSummary
  reviewNavigation?: CustomerReviewNavigation | null
  phoneDial: string
  mapsHref?: string
  form: CustomerUpdate
  set: (key: keyof CustomerUpdate, value: string) => void
  previewShaState: ReturnType<typeof getCustomerShaState>
  onSaveAndAdvance: () => void
  saveAndAdvanceLabel: string
  saveDisabled: boolean
}) {
  const guidance = customerReviewGuidance(reviewSummary)
  const otherCustomers = duplicateCandidates
    .map(candidate => duplicateOtherCustomer(candidate, customer.id))
    .slice(0, 2)
  const addressLine = [customer.plz, customer.ort, customer.land].filter(Boolean).join(' ') || '-'

  return (
    <section style={{ display: 'grid', gap: 10 }}>
      <h3 style={{ margin: 0, fontSize: 13, textTransform: 'uppercase', letterSpacing: '0.04em', color: 'var(--color-text-muted)' }}>Arbeitsansicht</h3>
      <div style={{ border: '1px solid var(--color-border)', borderRadius: 'var(--radius-card)', background: 'var(--color-surface)', padding: 12, display: 'grid', gap: 12 }}>
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
          <Badge tone="warn">{reviewSummary.urgencyLabel}</Badge>
          {reviewSummary.hasDuplicateReview && <Badge tone="warn">{reviewSummary.duplicateCount.toLocaleString('de-DE')} Dubletten</Badge>}
          {reviewSummary.hasShaReview && <Badge tone="warn">Produktversion prüfen</Badge>}
          {previewShaState.effectiveVersion && <Badge tone={previewShaState.tone}>{previewShaState.effectiveVersion}</Badge>}
          {reviewNavigation && <Badge>{reviewNavigation.focusLabel}</Badge>}
        </div>

        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(2, minmax(0, 1fr))', gap: 10 }}>
          <ProfileItem label="E-Mail" value={customer.email} href={mailHref(customer.email)} />
          <ProfileItem label="Telefon" value={phoneDial || customer.phone} href={telHref(customer.phone, customer.land)} />
          <ProfileItem label="Standort" value={addressLine} href={mapsHref} />
          <ProfileItem label="Letzter Kauf" value={fmtDate(customer.last_order_date)} />
        </div>

        <div style={{ display: 'grid', gap: 6 }}>
          <span style={{ fontSize: 11, color: 'var(--color-text-muted)', textTransform: 'uppercase', letterSpacing: '0.04em' }}>Ursache</span>
          <div style={{ display: 'grid', gap: 6 }}>
            {reviewSummary.hasDuplicateReview && (
              <div style={{ border: '1px solid var(--color-border)', borderRadius: 'var(--radius-md)', padding: 10, background: 'var(--color-surface-raised)', display: 'grid', gap: 6 }}>
                <span style={{ fontSize: 12, fontWeight: 700, color: 'var(--color-text-primary)' }}>Mögliche Dubletten</span>
                {otherCustomers.map(other => (
                  <div key={other.id} style={{ fontSize: 12, color: 'var(--color-text-secondary)' }}>
                    <strong style={{ color: 'var(--color-text-primary)' }}>{other.display_name || other.name}</strong>
                    {` · ${[other.email, [other.plz, other.ort].filter(Boolean).join(' '), other.land].filter(Boolean).join(' · ')}`}
                  </div>
                ))}
                {duplicateCandidates.length > 2 && (
                  <span style={{ fontSize: 12, color: 'var(--color-text-muted)' }}>
                    +{(duplicateCandidates.length - 2).toLocaleString('de-DE')} weitere verdächtige Kombinationen
                  </span>
                )}
              </div>
            )}
            {reviewSummary.hasShaReview && (
              <div style={{ border: '1px solid var(--color-border)', borderRadius: 'var(--radius-md)', padding: 10, background: 'var(--color-surface-raised)', display: 'grid', gap: 4 }}>
                <span style={{ fontSize: 12, fontWeight: 700, color: 'var(--color-text-primary)' }}>Versionsstatus</span>
                <span style={{ fontSize: 12, color: 'var(--color-text-secondary)' }}>{previewShaState.statusLabel}</span>
              </div>
            )}
          </div>
        </div>

        <div style={{ display: 'grid', gap: 8 }}>
          <div style={{ display: 'grid', gap: 3 }}>
            <span style={{ fontSize: 11, color: 'var(--color-text-muted)', textTransform: 'uppercase', letterSpacing: '0.04em' }}>Empfehlung</span>
            <span style={{ fontSize: 13, color: 'var(--color-text-primary)', lineHeight: 1.45 }}>{guidance.recommendation}</span>
          </div>
          <div style={{ display: 'grid', gap: 3 }}>
            <span style={{ fontSize: 11, color: 'var(--color-text-muted)', textTransform: 'uppercase', letterSpacing: '0.04em' }}>Nächste Aktion</span>
            <span style={{ fontSize: 13, color: 'var(--color-text-primary)', lineHeight: 1.45 }}>{guidance.nextAction}</span>
          </div>
        </div>

        <div style={{ display: 'grid', gridTemplateColumns: 'minmax(0, 1fr) minmax(0, 1fr)', gap: 10 }}>
          <label style={{ fontSize: 12, color: 'var(--color-text-muted)' }}>
            Produktversion
            <select value={form.sha_version_override ?? ''} onChange={e => set('sha_version_override', e.target.value)} style={fieldStyle}>
              <option value="">Automatisch{previewShaState.automaticVersion ? ` (${previewShaState.automaticVersion})` : ' / unbekannt'}</option>
              {SHA_FILTERS.map(version => <option key={version} value={version}>{version}</option>)}
            </select>
          </label>
          <label style={{ fontSize: 12, color: 'var(--color-text-muted)' }}>
            Anzeigename / Firma
            <input value={form.display_name ?? ''} onChange={e => set('display_name', e.target.value)} style={fieldStyle} />
          </label>
        </div>

        {reviewSummary.hasShaReview && (
          <div style={{ display: 'flex', justifyContent: 'flex-end' }}>
            <button
              type="button"
              onClick={onSaveAndAdvance}
              disabled={saveDisabled}
              style={{
                display: 'inline-flex',
                alignItems: 'center',
                gap: 8,
                minHeight: 34,
                padding: '0 12px',
                borderRadius: 'var(--radius-md)',
                border: '1px solid var(--color-primary-600)',
                background: saveDisabled ? 'var(--color-surface-raised)' : 'var(--color-primary-600)',
                color: saveDisabled ? 'var(--color-text-muted)' : 'var(--color-cta-fg)',
                fontSize: 12,
                fontWeight: 700,
                cursor: saveDisabled ? 'default' : 'pointer',
              }}
            >
              <Save size={14} />
              {saveAndAdvanceLabel}
            </button>
          </div>
        )}
      </div>
    </section>
  )
}

function CustomerSidePanel({
  customer,
  duplicateCandidates,
  reviewNavigation,
  onClose,
  onSaved,
}: {
  customer: CustomerRow | null
  duplicateCandidates: CustomerDuplicateCandidate[]
  reviewNavigation?: CustomerReviewNavigation | null
  onClose: () => void
  onSaved: (customer: CustomerRow, options?: CustomerPanelSaveOptions) => void
}) {
  const queryClient = useQueryClient()
  const [form, setForm] = useState<CustomerUpdate>({})
  const [autoAdvanceReview, setAutoAdvanceReview] = useState(true)
  const [pendingAction, setPendingAction] = useState<PendingPanelAction | null>(null)
  const { data: detailedCustomer } = useCustomerQuery(customer?.id ?? '')

  const resolvedCustomer = detailedCustomer ?? customer
  const initialForm = useMemo(() => resolvedCustomer ? customerPanelFormFromRow(resolvedCustomer) : {}, [resolvedCustomer])

  useEffect(() => {
    if (!resolvedCustomer) return
    setForm(initialForm)
    setPendingAction(null)
  }, [resolvedCustomer, initialForm])

  const mutation = useMutation({
    mutationFn: ({ body }: CustomerSaveRequest) => customer ? patchCustomer(customer.id, body) : Promise.reject(new Error('Kein Kunde gewählt')),
    onSuccess: (updated, variables) => {
      setPendingAction(null)
      onSaved(updated, {
        advanceReview: variables.advanceReview ?? (autoAdvanceReview && Boolean(reviewNavigation?.hasNext)),
        fromCustomerId: resolvedCustomer?.id,
        completedFocus: variables.completedFocus,
      })
      queryClient.invalidateQueries({ queryKey: ['customers'] })
      queryClient.invalidateQueries({ queryKey: ['customers', customer?.id] })
      invalidiereSteuerSichten(queryClient)
      variables.afterSave?.()
    },
  })

  if (!customer || !resolvedCustomer) return null
  const panelCustomer = resolvedCustomer
  const set = (key: keyof CustomerUpdate, value: string) => setForm(prev => ({ ...prev, [key]: value }))
  const isDirty = customerPanelFormIsDirty(panelCustomer, form)
  const address = [panelCustomer.strasse, [panelCustomer.plz, panelCustomer.ort].filter(Boolean).join(' '), panelCustomer.land].filter(Boolean).join(', ')
  const phoneDial = normalizePhoneForDial(panelCustomer.phone, panelCustomer.land)
  const shaState = getCustomerShaState(panelCustomer)
  const mapsHref = customerHasShaPurchase(panelCustomer) ? googleMapsPostalHref(panelCustomer) : undefined
  const hasPurchaseHistory = customerHasPurchaseHistory(panelCustomer)
  const reviewSummary = getCustomerReviewSummary(panelCustomer, duplicateCandidates)
  const previewShaState = getCustomerShaState({
    ...panelCustomer,
    sha_version: panelCustomer.sha_version_override ? panelCustomer.sha_version_auto : panelCustomer.sha_version,
    sha_version_override: form.sha_version_override ?? null,
  })
  const hasNextReview = Boolean(reviewNavigation?.hasNext)

  function submitCustomerUpdate(options?: { advanceReview?: boolean; afterSave?: () => void; completedFocus?: 'sha' | 'duplicate' }) {
    const reviewReason = form.sha_version_override !== panelCustomer.sha_version_override
      ? options?.completedFocus === 'sha'
        ? 'queue_quick_sha'
        : 'flyout_sha'
      : undefined
    mutation.mutate({
      body: reviewReason ? { ...form, review_reason: reviewReason } : form,
      advanceReview: options?.advanceReview,
      afterSave: options?.afterSave,
      completedFocus: options?.completedFocus,
    })
  }

  function requestTransition(label: string, proceed: () => void) {
    if (mutation.isPending) return
    if (!isDirty) {
      proceed()
      return
    }
    setPendingAction({ label, proceed })
  }

  return (
    <div style={{ position: 'fixed', inset: 0, zIndex: 2147483647, pointerEvents: 'none' }}>
      <button
        type="button"
        aria-label="Panel schließen"
        onClick={() => requestTransition('Panel schließen', onClose)}
        style={{ position: 'absolute', inset: 0, border: 'none', background: 'color-mix(in srgb, var(--color-text-primary) 18%, transparent)', pointerEvents: 'auto' }}
      />
      <aside style={{ position: 'absolute', right: 0, top: 0, height: '100%', width: 'min(520px, 100vw)', background: 'var(--color-surface-overlay)', borderLeft: '1px solid var(--color-border)', boxShadow: 'var(--shadow-lg)', pointerEvents: 'auto', display: 'flex', flexDirection: 'column' }}>
        <div style={{ padding: '18px 18px 14px', borderBottom: '1px solid var(--color-border)', display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between', gap: 12 }}>
          <div>
            <h2 style={{ margin: 0, fontSize: 18, fontWeight: 750 }}>{panelCustomer.display_name || panelCustomer.name}</h2>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginTop: 6, color: 'var(--color-text-muted)', fontSize: 13 }}>
              <ShoppingBag size={15} />
              <span>{panelCustomer.order_count || 0} Einkäufe</span>
            </div>
            {reviewNavigation && (
              <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginTop: 8, flexWrap: 'wrap' }}>
                <Badge tone="warn">
                  Prüffall {reviewNavigation.currentIndex + 1} von {reviewNavigation.total}
                </Badge>
                <span style={{ fontSize: 12, color: 'var(--color-text-muted)' }}>
                  {reviewNavigation.focusLabel} · noch {reviewNavigation.remainingAfter.toLocaleString('de-DE')} danach
                </span>
              </div>
            )}
          </div>
          <button type="button" onClick={() => requestTransition('Panel schließen', onClose)} title="Schließen" style={{ width: 34, height: 34, display: 'inline-flex', alignItems: 'center', justifyContent: 'center', borderRadius: 'var(--radius-md)', border: '1px solid var(--color-border)', background: 'var(--color-surface)', cursor: 'pointer' }}>
            <X size={17} />
          </button>
        </div>

        <div style={{ flex: 1, overflow: 'auto', padding: 18, display: 'grid', gap: 18 }}>
          {reviewNavigation && (
            <section style={{ display: 'grid', gap: 10 }}>
              <h3 style={{ margin: 0, fontSize: 13, textTransform: 'uppercase', letterSpacing: '0.04em', color: 'var(--color-text-muted)' }}>Prüffall-Navigation</h3>
              <div style={{ border: '1px solid var(--color-border)', borderRadius: 'var(--radius-card)', background: 'var(--color-surface)', padding: 12, display: 'grid', gap: 10 }}>
                <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                  <button
                    type="button"
                    disabled={!reviewNavigation.hasPrev}
                    onClick={() => requestTransition('Zum vorherigen Prüffall wechseln', reviewNavigation.onPrev)}
                    style={{ display: 'inline-flex', alignItems: 'center', gap: 6, minHeight: 32, padding: '0 10px', borderRadius: 'var(--radius-md)', border: '1px solid var(--color-border)', background: 'var(--color-surface-raised)', color: reviewNavigation.hasPrev ? 'var(--color-text-primary)' : 'var(--color-text-muted)', fontSize: 12, fontWeight: 700, cursor: reviewNavigation.hasPrev ? 'pointer' : 'default' }}
                  >
                    <ChevronUp size={14} /> Vorheriger
                  </button>
                  <button
                    type="button"
                    disabled={!reviewNavigation.hasNext}
                    onClick={() => requestTransition('Zum nächsten Prüffall wechseln', reviewNavigation.onNext)}
                    style={{ display: 'inline-flex', alignItems: 'center', gap: 6, minHeight: 32, padding: '0 10px', borderRadius: 'var(--radius-md)', border: '1px solid var(--color-primary-600)', background: reviewNavigation.hasNext ? 'color-mix(in srgb, var(--color-primary-600) 10%, var(--color-surface))' : 'var(--color-surface-raised)', color: reviewNavigation.hasNext ? 'var(--color-primary-600)' : 'var(--color-text-muted)', fontSize: 12, fontWeight: 700, cursor: reviewNavigation.hasNext ? 'pointer' : 'default' }}
                  >
                    <ChevronDown size={14} /> Nächster
                  </button>
                </div>
                <label style={{ display: 'inline-flex', alignItems: 'center', gap: 8, fontSize: 12, color: 'var(--color-text-secondary)', cursor: 'pointer' }}>
                  <input
                    type="checkbox"
                    checked={autoAdvanceReview}
                    onChange={event => setAutoAdvanceReview(event.target.checked)}
                    style={{ width: 15, height: 15, accentColor: 'var(--color-primary-600)', cursor: 'pointer' }}
                  />
                  Nach Speichern oder Review-Entscheidung direkt zum nächsten offenen Prüffall wechseln
                </label>
              </div>
            </section>
          )}

          {reviewSummary.open && (
            <ReviewWorkSummarySection
              customer={panelCustomer}
              duplicateCandidates={duplicateCandidates}
              reviewSummary={reviewSummary}
              reviewNavigation={reviewNavigation}
              phoneDial={phoneDial}
              mapsHref={mapsHref}
              form={form}
              set={set}
              previewShaState={previewShaState}
              onSaveAndAdvance={() => submitCustomerUpdate({ advanceReview: hasNextReview, completedFocus: 'sha' })}
              saveAndAdvanceLabel={shaReviewSaveLabel(hasNextReview)}
              saveDisabled={!isDirty || previewShaState.needsReview || mutation.isPending}
            />
          )}

          <ReviewHistorySection customer={panelCustomer} />

          <section style={{ display: 'grid', gap: 10 }}>
            <h3 style={{ margin: 0, fontSize: 13, textTransform: 'uppercase', letterSpacing: '0.04em', color: 'var(--color-text-muted)' }}>Kaufprofil</h3>
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10 }}>
              <label style={{ fontSize: 12, color: 'var(--color-text-muted)' }}>CRM-Status<select value={form.status ?? 'active'} onChange={e => set('status', e.target.value)} style={fieldStyle}>{Object.entries(STATUS_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
              <label style={{ fontSize: 12, color: 'var(--color-text-muted)' }}>Erfahrungsbericht<select value={form.testimonial_status ?? 'unknown'} onChange={e => set('testimonial_status', e.target.value)} style={fieldStyle}>{Object.entries(TESTIMONIAL_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
              <label style={{ fontSize: 12, color: 'var(--color-text-muted)' }}>Produktversion<select value={form.sha_version_override ?? ''} onChange={e => set('sha_version_override', e.target.value)} style={fieldStyle}>
                <option value="">Automatisch{shaState.automaticVersion ? ` (${shaState.automaticVersion})` : ' / unbekannt'}</option>
                {SHA_FILTERS.map(version => <option key={version} value={version}>{version}</option>)}
              </select></label>
            </div>
            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
              <Badge tone={previewShaState.tone}>{previewShaState.effectiveVersion || 'Keine Produktversion'}</Badge>
              <Badge>{previewShaState.sourceLabel}</Badge>
              {previewShaState.needsReview && <Badge tone="warn">{previewShaState.statusLabel}</Badge>}
              <Badge>{fmtDate(panelCustomer.first_order_date)} bis {fmtDate(panelCustomer.last_order_date)}</Badge>
            </div>
            <div style={{ fontSize: 12, color: 'var(--color-text-muted)' }}>{shortProducts(panelCustomer.products)}</div>
          </section>

          <DuplicateReviewSection
            customer={panelCustomer}
            candidates={duplicateCandidates}
            onSaved={onSaved}
            autoAdvanceReview={autoAdvanceReview && hasNextReview}
            hasNextReview={hasNextReview}
            requestTransition={requestTransition}
          />

          <section style={{ display: 'grid', gap: 10 }}>
            <h3 style={{ margin: 0, fontSize: 13, textTransform: 'uppercase', letterSpacing: '0.04em', color: 'var(--color-text-muted)' }}>Profilinformationen</h3>
            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
              <ContactAction href={mailHref(panelCustomer.email)} icon={<Mail size={15} />} label={panelCustomer.email || 'Keine E-Mail'} disabled={!panelCustomer.email} />
              <ContactAction href={telHref(panelCustomer.phone, panelCustomer.land)} icon={<Phone size={15} />} label={phoneDial || panelCustomer.phone || 'Keine Telefonnummer'} disabled={!panelCustomer.phone} />
              {mapsHref && <ContactAction href={mapsHref} icon={<MapPin size={15} />} label="Standort öffnen" />}
            </div>
            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
              <Badge>{customerSourceDetail(panelCustomer)}</Badge>
              <Badge tone={hasPurchaseHistory ? 'good' : 'neutral'}>{hasPurchaseHistory ? 'Mit Kaufhistorie' : 'Ohne Kaufhistorie'}</Badge>
            </div>
            <div style={{ border: '1px solid var(--color-border)', borderRadius: 'var(--radius-card)', padding: 12, display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12, background: 'var(--color-surface)' }}>
              <ProfileItem label="Name" value={panelCustomer.name} />
              <ProfileItem label="Firma / Anzeige" value={panelCustomer.display_name || panelCustomer.name} />
              <ProfileItem label="Kontaktperson" value={panelCustomer.contact_person} />
              <ProfileItem label="E-Mail" value={panelCustomer.email} href={mailHref(panelCustomer.email)} />
              <ProfileItem label="Telefon" value={phoneDial || panelCustomer.phone} href={telHref(panelCustomer.phone, panelCustomer.land)} />
              <ProfileItem label="Adresse" value={address} />
              {mapsHref && <ProfileItem label="Standort" value={[panelCustomer.plz, panelCustomer.ort, panelCustomer.land].filter(Boolean).join(' ')} href={mapsHref} />}
              <ProfileItem label="Datenquelle" value={customerSourceDetail(panelCustomer)} />
              {panelCustomer.external_id && <ProfileItem label="Quell-ID" value={panelCustomer.external_id} />}
              <ProfileItem label="CRM-Status" value={STATUS_LABELS[panelCustomer.status]} />
              <ProfileItem label="Erfahrungsbericht" value={TESTIMONIAL_LABELS[panelCustomer.testimonial_status]} />
              <ProfileItem label="Produktversion verwendet" value={shaState.effectiveVersion} />
              <ProfileItem label="Produktversion automatisch" value={shaState.automaticVersion} />
              <ProfileItem label="Produktversion manuell" value={shaState.manualVersion} />
              <ProfileItem label="Versionsstatus" value={shaState.statusLabel} />
            </div>
          </section>

          <section style={{ display: 'grid', gap: 10 }}>
            <h3 style={{ margin: 0, fontSize: 13, textTransform: 'uppercase', letterSpacing: '0.04em', color: 'var(--color-text-muted)' }}>Kontakt bearbeiten</h3>
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10 }}>
              <label style={{ fontSize: 12, color: 'var(--color-text-muted)' }}>Name<input value={form.name ?? ''} onChange={e => set('name', e.target.value)} style={fieldStyle} /></label>
              <label style={{ fontSize: 12, color: 'var(--color-text-muted)' }}>Anzeigename / Firma<input value={form.display_name ?? ''} onChange={e => set('display_name', e.target.value)} style={fieldStyle} /></label>
              <label style={{ fontSize: 12, color: 'var(--color-text-muted)' }}>Kontaktperson<input value={form.contact_person ?? ''} onChange={e => set('contact_person', e.target.value)} style={fieldStyle} /></label>
              <label style={{ fontSize: 12, color: 'var(--color-text-muted)' }}>E-Mail<input value={form.email ?? ''} onChange={e => set('email', e.target.value)} style={fieldStyle} /></label>
              <label style={{ fontSize: 12, color: 'var(--color-text-muted)' }}>Telefon<input value={form.phone ?? ''} onChange={e => set('phone', e.target.value)} style={fieldStyle} /></label>
            </div>
          </section>

          <section style={{ display: 'grid', gap: 10 }}>
            <h3 style={{ margin: 0, fontSize: 13, textTransform: 'uppercase', letterSpacing: '0.04em', color: 'var(--color-text-muted)' }}>Adresse</h3>
            <label style={{ fontSize: 12, color: 'var(--color-text-muted)' }}>Straße<input value={form.strasse ?? ''} onChange={e => set('strasse', e.target.value)} style={fieldStyle} /></label>
            <div style={{ display: 'grid', gridTemplateColumns: '110px 1fr 90px', gap: 10 }}>
              <label style={{ fontSize: 12, color: 'var(--color-text-muted)' }}>PLZ<input value={form.plz ?? ''} onChange={e => set('plz', e.target.value)} style={fieldStyle} /></label>
              <label style={{ fontSize: 12, color: 'var(--color-text-muted)' }}>Ort<input value={form.ort ?? ''} onChange={e => set('ort', e.target.value)} style={fieldStyle} /></label>
              <label style={{ fontSize: 12, color: 'var(--color-text-muted)' }}>Land<input value={form.land ?? ''} onChange={e => set('land', e.target.value)} style={fieldStyle} /></label>
            </div>
            <div style={{ fontSize: 12, color: 'var(--color-text-muted)' }}>{address || '-'}</div>
          </section>

          <TestimonialSection customer={panelCustomer} />

          <section style={{ display: 'grid', gap: 10 }}>
            <h3 style={{ margin: 0, fontSize: 13, textTransform: 'uppercase', letterSpacing: '0.04em', color: 'var(--color-text-muted)' }}>Einkäufe</h3>
            <div style={{ border: '1px solid var(--color-border)', borderRadius: 'var(--radius-card)', overflow: 'hidden' }}>
              {(panelCustomer.order_history ?? []).map(order => (
                <OrderHistoryRow key={order.id} order={order} />
              ))}
              {(panelCustomer.order_history ?? []).length === 0 && <div style={{ padding: 12, fontSize: 12, color: 'var(--color-text-muted)' }}>Keine Einkäufe gefunden.</div>}
            </div>
          </section>

          <section style={{ display: 'grid', gap: 10 }}>
            <h3 style={{ margin: 0, fontSize: 13, textTransform: 'uppercase', letterSpacing: '0.04em', color: 'var(--color-text-muted)' }}>Notizen</h3>
            <label style={{ fontSize: 12, color: 'var(--color-text-muted)' }}>USt-IdNr.<input value={form.ust_idnr ?? ''} onChange={e => set('ust_idnr', e.target.value)} style={fieldStyle} /></label>
            <label style={{ fontSize: 12, color: 'var(--color-text-muted)' }}>URL<input value={form.url ?? ''} onChange={e => set('url', e.target.value)} style={fieldStyle} /></label>
            <textarea value={form.notes ?? ''} onChange={e => set('notes', e.target.value)} rows={5} style={{ ...fieldStyle, resize: 'vertical' }} />
          </section>
        </div>

        <div style={{ padding: 14, borderTop: '1px solid var(--color-border)', display: 'grid', gap: 10 }}>
          {pendingAction && (
            <div style={{ border: '1px solid color-mix(in srgb, var(--color-primary-600) 25%, var(--color-border))', borderRadius: 'var(--radius-card)', background: 'color-mix(in srgb, var(--color-primary-600) 7%, var(--color-surface))', padding: 12, display: 'grid', gap: 10 }}>
              <div style={{ display: 'grid', gap: 3 }}>
                <strong style={{ fontSize: 13, color: 'var(--color-text-primary)' }}>Ungespeicherte Änderungen</strong>
                <span style={{ fontSize: 12, color: 'var(--color-text-secondary)' }}>
                  Vor „{pendingAction.label}“ gibt es noch nicht gespeicherte Änderungen im Kundenprofil.
                </span>
              </div>
              <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                <button
                  type="button"
                  disabled={mutation.isPending}
                  onClick={() => {
                    const followUp = pendingAction.proceed
                    submitCustomerUpdate({ advanceReview: false, afterSave: followUp })
                  }}
                  style={{ display: 'inline-flex', alignItems: 'center', gap: 8, minHeight: 34, padding: '0 12px', borderRadius: 'var(--radius-md)', border: '1px solid var(--color-primary-600)', background: 'var(--color-primary-600)', color: 'var(--color-cta-fg)', fontWeight: 700, cursor: mutation.isPending ? 'wait' : 'pointer' }}
                >
                  <Save size={14} /> Speichern und fortfahren
                </button>
                <button
                  type="button"
                  disabled={mutation.isPending}
                  onClick={() => {
                    const followUp = pendingAction.proceed
                    setPendingAction(null)
                    followUp()
                  }}
                  style={{ display: 'inline-flex', alignItems: 'center', gap: 8, minHeight: 34, padding: '0 12px', borderRadius: 'var(--radius-md)', border: '1px solid var(--color-border)', background: 'var(--color-surface)', color: 'var(--color-text-primary)', fontWeight: 700, cursor: mutation.isPending ? 'wait' : 'pointer' }}
                >
                  Ohne Speichern fortfahren
                </button>
                <button
                  type="button"
                  disabled={mutation.isPending}
                  onClick={() => setPendingAction(null)}
                  style={{ display: 'inline-flex', alignItems: 'center', gap: 8, minHeight: 34, padding: '0 12px', borderRadius: 'var(--radius-md)', border: '1px solid var(--color-border)', background: 'var(--color-surface-raised)', color: 'var(--color-text-secondary)', fontWeight: 700, cursor: mutation.isPending ? 'wait' : 'pointer' }}
                >
                  Abbrechen
                </button>
              </div>
            </div>
          )}

          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 12 }}>
            <span style={{ fontSize: 12, color: mutation.isError ? 'var(--color-danger)' : 'var(--color-text-muted)' }}>{mutation.isError ? 'Speichern fehlgeschlagen.' : mutation.isSuccess ? 'Gespeichert.' : isDirty ? 'Ungespeicherte Änderungen.' : ''}</span>
            <button type="button" onClick={() => submitCustomerUpdate()} disabled={mutation.isPending} style={{ display: 'inline-flex', alignItems: 'center', gap: 8, padding: '8px 12px', borderRadius: 'var(--radius-md)', border: '1px solid var(--color-primary-600)', background: 'var(--color-primary-600)', color: 'var(--color-cta-fg)', fontWeight: 700, cursor: mutation.isPending ? 'wait' : 'pointer' }}>
              <Save size={16} />{mutation.isPending ? 'Speichert...' : 'Speichern'}
            </button>
          </div>
        </div>
      </aside>
    </div>
  )
}

function NewCustomerDialog({ open, onClose, onCreated }: { open: boolean; onClose: () => void; onCreated: (customer: CustomerRow) => void }) {
  const [form, setForm] = useState<CustomerCreate>(emptyCustomerCreate)
  const canSave = Boolean(form.name.trim())

  useEffect(() => {
    if (open) setForm(emptyCustomerCreate)
  }, [open])

  const mutation = useMutation({
    mutationFn: createCustomer,
    onSuccess: customer => {
      onCreated(customer)
      onClose()
    },
  })

  if (!open) return null
  const set = (key: keyof CustomerCreate, value: string) => setForm(prev => ({ ...prev, [key]: value }))

  return (
    <div style={{ position: 'fixed', inset: 0, zIndex: 2147483647, display: 'grid', placeItems: 'center', padding: 20 }}>
      <button type="button" aria-label="Dialog schließen" onClick={onClose} style={{ position: 'absolute', inset: 0, border: 'none', background: 'color-mix(in srgb, var(--color-text-primary) 18%, transparent)', cursor: 'pointer' }} />
      <form
        onSubmit={event => {
          event.preventDefault()
          if (canSave) mutation.mutate(form)
        }}
        style={{
          position: 'relative',
          width: 'min(720px, 100%)',
          maxHeight: 'calc(100vh - 40px)',
          overflow: 'auto',
          border: '1px solid var(--color-border)',
          borderRadius: 'var(--radius-card)',
          background: 'var(--color-surface-overlay)',
          boxShadow: 'var(--shadow-lg)',
          display: 'grid',
        }}
      >
        <div style={{ padding: '16px 18px', borderBottom: '1px solid var(--color-border)', display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12 }}>
          <div>
            <h2 style={{ margin: 0, fontSize: 18, fontWeight: 760 }}>Neuen Kunden anlegen</h2>
            <p style={{ margin: '4px 0 0', fontSize: 12, color: 'var(--color-text-muted)' }}>Manueller Kontakt ohne Bestellung. Bestellhistorie wird später automatisch zugeordnet, wenn Quelle und E-Mail passen.</p>
          </div>
          <button type="button" onClick={onClose} title="Schließen" style={{ width: 34, height: 34, display: 'inline-flex', alignItems: 'center', justifyContent: 'center', borderRadius: 'var(--radius-md)', border: '1px solid var(--color-border)', background: 'var(--color-surface)', color: 'var(--color-text-primary)', cursor: 'pointer' }}>
            <X size={17} />
          </button>
        </div>

        <div style={{ padding: 18, display: 'grid', gap: 16 }}>
          <section style={{ display: 'grid', gap: 10 }}>
            <h3 style={{ margin: 0, fontSize: 13, textTransform: 'uppercase', letterSpacing: '0.04em', color: 'var(--color-text-muted)' }}>Kontakt</h3>
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10 }}>
              <label style={{ fontSize: 12, color: 'var(--color-text-muted)' }}>Name *<input autoFocus value={form.name} onChange={e => set('name', e.target.value)} style={fieldStyle} /></label>
              <label style={{ fontSize: 12, color: 'var(--color-text-muted)' }}>Anzeigename / Firma<input value={form.display_name ?? ''} onChange={e => set('display_name', e.target.value)} style={fieldStyle} /></label>
              <label style={{ fontSize: 12, color: 'var(--color-text-muted)' }}>Kontaktperson<input value={form.contact_person ?? ''} onChange={e => set('contact_person', e.target.value)} style={fieldStyle} /></label>
              <label style={{ fontSize: 12, color: 'var(--color-text-muted)' }}>E-Mail<input type="email" value={form.email ?? ''} onChange={e => set('email', e.target.value)} style={fieldStyle} /></label>
              <label style={{ fontSize: 12, color: 'var(--color-text-muted)' }}>Telefon<input value={form.phone ?? ''} onChange={e => set('phone', e.target.value)} style={fieldStyle} /></label>
              <label style={{ fontSize: 12, color: 'var(--color-text-muted)' }}>Website<input value={form.url ?? ''} onChange={e => set('url', e.target.value)} style={fieldStyle} /></label>
            </div>
          </section>

          <section style={{ display: 'grid', gap: 10 }}>
            <h3 style={{ margin: 0, fontSize: 13, textTransform: 'uppercase', letterSpacing: '0.04em', color: 'var(--color-text-muted)' }}>Adresse</h3>
            <label style={{ fontSize: 12, color: 'var(--color-text-muted)' }}>Straße<input value={form.strasse ?? ''} onChange={e => set('strasse', e.target.value)} style={fieldStyle} /></label>
            <div style={{ display: 'grid', gridTemplateColumns: '110px 1fr 100px', gap: 10 }}>
              <label style={{ fontSize: 12, color: 'var(--color-text-muted)' }}>PLZ<input value={form.plz ?? ''} onChange={e => set('plz', e.target.value)} style={fieldStyle} /></label>
              <label style={{ fontSize: 12, color: 'var(--color-text-muted)' }}>Ort<input value={form.ort ?? ''} onChange={e => set('ort', e.target.value)} style={fieldStyle} /></label>
              <label style={{ fontSize: 12, color: 'var(--color-text-muted)' }}>Land<input value={form.land ?? ''} onChange={e => set('land', e.target.value)} style={fieldStyle} /></label>
            </div>
          </section>

          <section style={{ display: 'grid', gap: 10 }}>
            <h3 style={{ margin: 0, fontSize: 13, textTransform: 'uppercase', letterSpacing: '0.04em', color: 'var(--color-text-muted)' }}>Einordnung</h3>
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10 }}>
              <label style={{ fontSize: 12, color: 'var(--color-text-muted)' }}>CRM-Status<select value={form.status ?? 'active'} onChange={e => set('status', e.target.value)} style={fieldStyle}>{Object.entries(STATUS_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
              <label style={{ fontSize: 12, color: 'var(--color-text-muted)' }}>Erfahrungsbericht<select value={form.testimonial_status ?? 'unknown'} onChange={e => set('testimonial_status', e.target.value)} style={fieldStyle}>{Object.entries(TESTIMONIAL_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
            </div>
            <label style={{ fontSize: 12, color: 'var(--color-text-muted)' }}>USt-IdNr.<input value={form.ust_idnr ?? ''} onChange={e => set('ust_idnr', e.target.value)} style={fieldStyle} /></label>
            <label style={{ fontSize: 12, color: 'var(--color-text-muted)' }}>Notizen<textarea value={form.notes ?? ''} onChange={e => set('notes', e.target.value)} rows={4} style={{ ...fieldStyle, resize: 'vertical' }} /></label>
          </section>
        </div>

        <div style={{ padding: 14, borderTop: '1px solid var(--color-border)', display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 12 }}>
          <span style={{ fontSize: 12, color: mutation.isError ? 'var(--color-danger)' : 'var(--color-text-muted)' }}>
            {mutation.isError ? (mutation.error instanceof Error ? mutation.error.message : 'Anlegen fehlgeschlagen.') : ''}
          </span>
          <button type="submit" disabled={!canSave || mutation.isPending} style={{ display: 'inline-flex', alignItems: 'center', gap: 8, padding: '8px 12px', borderRadius: 'var(--radius-md)', border: '1px solid var(--color-primary-600)', background: 'var(--color-primary-600)', color: 'var(--color-cta-fg)', fontWeight: 700, cursor: !canSave || mutation.isPending ? 'default' : 'pointer', opacity: !canSave ? 0.56 : 1 }}>
            <Save size={16} />{mutation.isPending ? 'Legt an...' : 'Kunde anlegen'}
          </button>
        </div>
      </form>
    </div>
  )
}

function KundenstammTab() {
  const queryClient = useQueryClient()
  const { selectedYear, setYear } = useAppStore()
  const [search, setSearch] = useState('')
  const [yearFilter, setYearFilter] = useState<number | undefined>(selectedYear)
  const [sortKey, setSortKey] = useState<SortKey>('last_order_date')
  const [direction, setDirection] = useState<SortDirection>('desc')
  const [expandedId, setExpandedId] = useState<string | null>(null)
  const [panelCustomer, setPanelCustomer] = useState<CustomerRow | null>(null)
  const [newCustomerOpen, setNewCustomerOpen] = useState(false)
  const [pageSize, setPageSize] = useState<PageSize>('100')
  const [countryFilter, setCountryFilter] = useState('')
  const [minRevenue, setMinRevenue] = useState('')
  const [maxRevenue, setMaxRevenue] = useState('')
  const [selectionMode, setSelectionMode] = useState(false)
  const [selectedIds, setSelectedIds] = useState<Set<string>>(() => new Set())
  const fileInputRef = useRef<HTMLInputElement>(null)
  const [productKpiFilters, setProductKpiFilters] = useState<ProductKpiLabel[]>([])
  const [productFilters, setProductFilters] = useState<string[]>([])
  const [shaFilters, setShaFilters] = useState<string[]>([])
  const [productMatchMode, setProductMatchMode] = useState<MatchMode>('all')
  const [testimonialFilter, setTestimonialFilter] = useState<TestimonialFilter>('all')
  const [reviewFocusFilter, setReviewFocusFilter] = useState<CustomerReviewFocus>('all')
  const [sourceFilter, setSourceFilter] = useState<CustomerSourceFilter>('all')
  const [purchaseHistoryFilter, setPurchaseHistoryFilter] = useState<PurchaseHistoryFilter>('all')
  const [filtersOpen, setFiltersOpen] = useState(false)
  const [reviewProgressBaseline, setReviewProgressBaseline] = useState<ReviewFocusCounts | null>(null)
  const [reviewFeedback, setReviewFeedback] = useState<ReviewCompletionFeedback | null>(null)
  const [toast, setToast] = useState<ToastMsg | null>(null)
  const [quickShaEditor, setQuickShaEditor] = useState<QuickShaEditorState | null>(null)
  const [quickDuplicateEditor, setQuickDuplicateEditor] = useState<QuickDuplicateEditorState | null>(null)
  const [queueInlinePendingAction, setQueueInlinePendingAction] = useState<PendingPanelAction | null>(null)
  const [activeQueueCustomerId, setActiveQueueCustomerId] = useState<string | null>(null)
  const [queueBatchMode, setQueueBatchMode] = useState(false)
  const [selectedQueueIds, setSelectedQueueIds] = useState<Set<string>>(() => new Set())
  const [batchShaVersion, setBatchShaVersion] = useState('')
  const [reviewBatchConfirm, setReviewBatchConfirm] = useState<ReviewBatchConfirmState | null>(null)
  const filterMenuRef = useRef<HTMLDivElement>(null)
  const tableScrollRef = useRef<HTMLDivElement>(null)
  const queueItemRefs = useRef(new Map<string, HTMLDivElement | null>())
  const previousReviewQueueIdsRef = useRef<string[]>([])

  useDismissableLayer({
    active: filtersOpen,
    refs: [filterMenuRef],
    onDismiss: () => setFiltersOpen(false),
  })

  useEffect(() => {
    setYearFilter(selectedYear)
  }, [selectedYear])

  const { data: rows = [], isLoading, isError } = useCustomersQuery({
    search: search.trim() || undefined,
    year: yearFilter,
    limit: 5000,
    sort: sortKey,
    direction,
  })
  const { data: duplicateCandidates = [] } = useCustomerDuplicatesQuery(400)

  const revenueMinValue = Number(minRevenue.replace(',', '.'))
  const revenueMaxValue = Number(maxRevenue.replace(',', '.'))
  const revenueMin = minRevenue.trim() && Number.isFinite(revenueMinValue) ? revenueMinValue : undefined
  const revenueMax = maxRevenue.trim() && Number.isFinite(revenueMaxValue) ? revenueMaxValue : undefined

  const countryOptions = useMemo(() => {
    const counts = new Map<string, number>()
    rows.forEach(customer => {
      const country = (customer.land || '').trim().toUpperCase()
      if (country) counts.set(country, (counts.get(country) ?? 0) + 1)
    })
    return Array.from(counts.entries()).sort((a, b) => a[0].localeCompare(b[0], 'de'))
  }, [rows])

  const productOptions = useMemo(() => {
    const counts = new Map<string, number>()
    rows.forEach(customer => customerProductSet(customer).forEach(product => {
      counts.set(product, (counts.get(product) ?? 0) + 1)
    }))
    return Array.from(counts.entries())
      .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0], 'de'))
      .slice(0, 18)
  }, [rows])

  const shaOptions = useMemo(() => {
    const counts = new Map<string, number>()
    rows.forEach(customer => {
      if (customer.sha_version && SHA_FILTERS.includes(customer.sha_version as typeof SHA_FILTERS[number])) {
        counts.set(customer.sha_version, (counts.get(customer.sha_version) ?? 0) + 1)
      }
    })
    return SHA_FILTERS.map(version => [version, counts.get(version) ?? 0] as const)
  }, [rows])

  const sourceOptions = useMemo(() => {
    const counts = new Map<CustomerSourceFilter, number>([['all', rows.length]])
    rows.forEach(customer => {
      const bucket = customerSourceBucket(customer)
      counts.set(bucket, (counts.get(bucket) ?? 0) + 1)
    })
    return [
      ['all', `Alle Typen · ${counts.get('all') ?? 0}`],
      ['buyer', `Mit Kaufhistorie · ${counts.get('buyer') ?? 0}`],
      ['mixed', `Seed + Kaufhistorie · ${counts.get('mixed') ?? 0}`],
      ['seed', `Seed-Kontakte · ${counts.get('seed') ?? 0}`],
      ['contact', `Kontakte ohne Kauf · ${counts.get('contact') ?? 0}`],
    ] as const
  }, [rows])

  const purchaseHistoryOptions = useMemo(() => {
    const withPurchases = rows.filter(customerHasPurchaseHistory).length
    const withoutPurchases = rows.length - withPurchases
    return [
      ['all', `Alle Kaufstände · ${rows.length}`],
      ['with', `Mit Kaufhistorie · ${withPurchases}`],
      ['without', `Ohne Kaufhistorie · ${withoutPurchases}`],
    ] as const
  }, [rows])

  const duplicateCandidatesByCustomer = useMemo(() => duplicateCandidatesByCustomerMap(duplicateCandidates), [duplicateCandidates])
  const reviewSummaries = useMemo(() => {
    const next = new Map<string, CustomerReviewSummary>()
    rows.forEach(customer => {
      next.set(customer.id, getCustomerReviewSummary(customer, duplicateCandidatesByCustomer.get(customer.id) ?? []))
    })
    return next
  }, [duplicateCandidatesByCustomer, rows])
  const reviewScopeKey = useMemo(() => [
    String(yearFilter ?? ''),
    search.trim().toLowerCase(),
    countryFilter,
    sourceFilter,
    purchaseHistoryFilter,
    testimonialFilter,
    productMatchMode,
    [...productFilters].sort().join('|'),
    [...productKpiFilters].sort().join('|'),
    [...shaFilters].sort().join('|'),
    String(revenueMin ?? ''),
    String(revenueMax ?? ''),
  ].join('::'), [
    countryFilter,
    productFilters,
    productKpiFilters,
    productMatchMode,
    purchaseHistoryFilter,
    revenueMax,
    revenueMin,
    search,
    shaFilters,
    sourceFilter,
    testimonialFilter,
    yearFilter,
  ])
  const reviewFocusOptions = useMemo(() => {
    const counts = {
      all: rows.length,
      open: 0,
      duplicate: 0,
      sha: 0,
      critical: 0,
    }
    reviewSummaries.forEach(summary => {
      if (summary.open) counts.open += 1
      if (summary.hasDuplicateReview) counts.duplicate += 1
      if (summary.hasShaReview) counts.sha += 1
      if (summary.critical) counts.critical += 1
    })
    return [
      ['all', `Alle Kunden · ${counts.all}`],
      ['open', `Offene Prüffälle · ${counts.open}`],
      ['duplicate', `Dubletten · ${counts.duplicate}`],
      ['sha', `Versionsprüfung · ${counts.sha}`],
      ['critical', `Kritisch · ${counts.critical}`],
    ] as const
  }, [reviewSummaries, rows.length])

  const baseFilteredRows = useMemo(() => rows.filter(customer => {
    if (countryFilter && (customer.land || '').trim().toUpperCase() !== countryFilter) {
      return false
    }
    if (!matchesCustomerSourceFilter(customer, sourceFilter)) return false
    if (!matchesPurchaseHistoryFilter(customer, purchaseHistoryFilter)) return false
    const revenue = customer.revenue_brutto || 0
    if (typeof revenueMin === 'number' && revenue < revenueMin) return false
    if (typeof revenueMax === 'number' && revenue > revenueMax) return false
    const customerProducts = customerProductSet(customer)
    const customerProductKpis = customerProductKpiSet(customer)
    if (productKpiFilters.length > 0 && !productKpiFilters.some(label => customerProductKpis.has(label))) {
      return false
    }
    if (productFilters.length > 0) {
      const productMatch = productMatchMode === 'all'
        ? productFilters.every(product => customerProducts.has(product))
        : productFilters.some(product => customerProducts.has(product))
      if (!productMatch) return false
    }
    if (shaFilters.length > 0 && (!customer.sha_version || !shaFilters.includes(customer.sha_version))) {
      return false
    }
    if (testimonialFilter === 'with' && customer.testimonial_status !== 'received') return false
    if (testimonialFilter === 'without' && customer.testimonial_status === 'received') return false
    return true
  }), [rows, countryFilter, sourceFilter, purchaseHistoryFilter, revenueMin, revenueMax, productKpiFilters, productFilters, shaFilters, productMatchMode, testimonialFilter])

  const reviewQueue = useMemo(() => {
    const focus = reviewFocusFilter === 'all' ? 'open' : reviewFocusFilter
    return baseFilteredRows
      .map(customer => ({
        customer,
        summary: reviewSummaries.get(customer.id) ?? getCustomerReviewSummary(customer, duplicateCandidatesByCustomer.get(customer.id) ?? []),
      }))
      .filter(item => item.summary.open && matchesCustomerReviewFocus(item.summary, focus))
      .sort((a, b) => compareCustomerReviewSummaries(a.summary, b.summary))
  }, [baseFilteredRows, duplicateCandidatesByCustomer, reviewFocusFilter, reviewSummaries])
  const reviewQueueIds = useMemo(() => reviewQueue.map(item => item.customer.id), [reviewQueue])
  const activeQueueIndex = activeQueueCustomerId ? reviewQueueIds.indexOf(activeQueueCustomerId) : -1
  const visibleReviewQueue = useMemo(() => {
    if (reviewQueue.length <= 5) return reviewQueue
    if (!activeQueueCustomerId) return reviewQueue.slice(0, 5)
    const activeItem = reviewQueue.find(item => item.customer.id === activeQueueCustomerId)
    if (!activeItem) return reviewQueue.slice(0, 5)
    const nextItems = reviewQueue.filter(item => item.customer.id !== activeQueueCustomerId).slice(0, 4)
    return [activeItem, ...nextItems]
  }, [activeQueueCustomerId, reviewQueue])
  const visibleReviewQueueBatchItems = useMemo(() => visibleReviewQueue.map(item => ({
    customer: item.customer,
    summary: item.summary,
    duplicateCandidates: duplicateCandidatesByCustomer.get(item.customer.id) ?? [],
  })), [duplicateCandidatesByCustomer, visibleReviewQueue])
  const reviewBatchSelection = useMemo(
    () => collectReviewQueueBatchSelection(visibleReviewQueueBatchItems, selectedQueueIds),
    [selectedQueueIds, visibleReviewQueueBatchItems],
  )
  const quickShaIsDirty = quickShaEditor ? quickShaFormIsDirty(quickShaEditor.initialValue, quickShaEditor.value) : false
  const quickDuplicateDirty = quickDuplicateIsDirty(quickDuplicateEditor)
  const currentReviewCounts = useMemo(
    () => collectReviewFocusCounts(baseFilteredRows.map(customer => reviewSummaries.get(customer.id) ?? getCustomerReviewSummary(customer, duplicateCandidatesByCustomer.get(customer.id) ?? []))),
    [baseFilteredRows, duplicateCandidatesByCustomer, reviewSummaries],
  )
  const reviewProgressItems = useMemo(
    () => buildReviewProgress(currentReviewCounts, reviewProgressBaseline),
    [currentReviewCounts, reviewProgressBaseline],
  )

  const filteredRows = useMemo(() => {
    const scopedRows = reviewFocusFilter === 'all'
      ? baseFilteredRows
      : baseFilteredRows.filter(customer => {
        const summary = reviewSummaries.get(customer.id)
        return summary ? matchesCustomerReviewFocus(summary, reviewFocusFilter) : false
      })

    if (reviewFocusFilter === 'all') return scopedRows
    return [...scopedRows].sort((left, right) => {
      const leftSummary = reviewSummaries.get(left.id) ?? getCustomerReviewSummary(left, duplicateCandidatesByCustomer.get(left.id) ?? [])
      const rightSummary = reviewSummaries.get(right.id) ?? getCustomerReviewSummary(right, duplicateCandidatesByCustomer.get(right.id) ?? [])
      return compareCustomerReviewSummaries(leftSummary, rightSummary)
    })
  }, [baseFilteredRows, duplicateCandidatesByCustomer, reviewFocusFilter, reviewSummaries])

  const displayedRows = useMemo(() => {
    if (pageSize === 'all') return filteredRows
    return filteredRows.slice(0, Number(pageSize))
  }, [filteredRows, pageSize])

  const productKpiScopeRows = useMemo(() => rows.filter(customer => {
    if (countryFilter && (customer.land || '').trim().toUpperCase() !== countryFilter) return false
    if (!matchesCustomerSourceFilter(customer, sourceFilter)) return false
    if (!matchesPurchaseHistoryFilter(customer, purchaseHistoryFilter)) return false
    const revenue = customer.revenue_brutto || 0
    if (typeof revenueMin === 'number' && revenue < revenueMin) return false
    if (typeof revenueMax === 'number' && revenue > revenueMax) return false
    const customerProducts = customerProductSet(customer)
    if (productFilters.length > 0) {
      const productMatch = productMatchMode === 'all'
        ? productFilters.every(product => customerProducts.has(product))
        : productFilters.some(product => customerProducts.has(product))
      if (!productMatch) return false
    }
    if (shaFilters.length > 0 && (!customer.sha_version || !shaFilters.includes(customer.sha_version))) return false
    if (testimonialFilter === 'with' && customer.testimonial_status !== 'received') return false
    if (testimonialFilter === 'without' && customer.testimonial_status === 'received') return false
    return true
  }), [rows, countryFilter, sourceFilter, purchaseHistoryFilter, revenueMin, revenueMax, productFilters, shaFilters, productMatchMode, testimonialFilter])

  const productKpis = useMemo(() => {
    const counts = new Map<ProductKpiLabel, number>()
    productKpiScopeRows.forEach(customer => customerProductKpiSet(customer).forEach(label => {
      counts.set(label, (counts.get(label) ?? 0) + 1)
    }))
    return Array.from(counts, ([label, val]) => ({ label, val }))
      .sort((a, b) => b.val - a.val || a.label.localeCompare(b.label, 'de'))
  }, [productKpiScopeRows])

  const testimonialKpis = useMemo(() => {
    const scopedRows = rows.filter(customer => {
      if (countryFilter && (customer.land || '').trim().toUpperCase() !== countryFilter) return false
      if (!matchesCustomerSourceFilter(customer, sourceFilter)) return false
      if (!matchesPurchaseHistoryFilter(customer, purchaseHistoryFilter)) return false
      const revenue = customer.revenue_brutto || 0
      if (typeof revenueMin === 'number' && revenue < revenueMin) return false
      if (typeof revenueMax === 'number' && revenue > revenueMax) return false
      const customerProducts = customerProductSet(customer)
      const customerProductKpis = customerProductKpiSet(customer)
      if (productKpiFilters.length > 0 && !productKpiFilters.some(label => customerProductKpis.has(label))) return false
      if (productFilters.length > 0) {
        const productMatch = productMatchMode === 'all'
          ? productFilters.every(product => customerProducts.has(product))
          : productFilters.some(product => customerProducts.has(product))
        if (!productMatch) return false
      }
      if (shaFilters.length > 0 && (!customer.sha_version || !shaFilters.includes(customer.sha_version))) return false
      return true
    })
    const withTestimonials = scopedRows.filter(c => c.testimonial_status === 'received').length
    return {
      all: scopedRows.length,
      with: withTestimonials,
      without: scopedRows.length - withTestimonials,
    }
  }, [rows, countryFilter, sourceFilter, purchaseHistoryFilter, revenueMin, revenueMax, productKpiFilters, productFilters, shaFilters, productMatchMode])

  const totals = useMemo(() => ({
    customers: filteredRows.length,
    testimonials: filteredRows.filter(c => c.testimonial_status === 'received').length,
    duplicateReviews: filteredRows.filter(customer => reviewSummaries.get(customer.id)?.hasDuplicateReview).length,
    shaReviews: filteredRows.filter(customer => reviewSummaries.get(customer.id)?.hasShaReview).length,
    openReviews: filteredRows.filter(customer => reviewSummaries.get(customer.id)?.open).length,
    criticalReviews: filteredRows.filter(customer => reviewSummaries.get(customer.id)?.critical).length,
  }), [filteredRows, reviewSummaries])
  const activeFilterCount =
    productKpiFilters.length +
    productFilters.length +
    shaFilters.length +
    (countryFilter ? 1 : 0) +
    (reviewFocusFilter !== 'all' ? 1 : 0) +
    (sourceFilter !== 'all' ? 1 : 0) +
    (purchaseHistoryFilter !== 'all' ? 1 : 0) +
    (revenueMin !== undefined ? 1 : 0) +
    (revenueMax !== undefined ? 1 : 0) +
    (testimonialFilter !== 'all' ? 1 : 0)
  const selectedRows = useMemo(() => displayedRows.filter(customer => selectedIds.has(customer.id)), [displayedRows, selectedIds])
  const actionRows = selectionMode ? selectedRows : displayedRows
  const panelReviewNavigation = useMemo(() => {
    if (!panelCustomer) return null
    const currentIndex = reviewQueueIds.indexOf(panelCustomer.id)
    if (currentIndex === -1) return null
    const total = reviewQueueIds.length
    const prevId = adjacentReviewCustomerId(reviewQueueIds, panelCustomer.id, -1)
    const nextId = adjacentReviewCustomerId(reviewQueueIds, panelCustomer.id, 1)
    const focusLabel = reviewFocusFilter === 'all'
      ? 'Offene Prüffälle'
      : reviewFocusFilter === 'duplicate'
        ? 'Dubletten'
        : reviewFocusFilter === 'sha'
          ? 'Versionsprüfung'
          : reviewFocusFilter === 'critical'
            ? 'Kritische Prüffälle'
            : 'Offene Prüffälle'

    return {
      focusLabel,
      currentIndex,
      total,
      remainingAfter: Math.max(total - currentIndex - 1, 0),
      hasPrev: Boolean(prevId),
      hasNext: Boolean(nextId),
      onPrev: () => {
        if (!prevId) return
        const target = reviewQueue.find(item => item.customer.id === prevId)?.customer
        if (!target) return
        setActiveQueueCustomerId(target.id)
        setExpandedId(target.id)
        setPanelCustomer(target)
      },
      onNext: () => {
        if (!nextId) return
        const target = reviewQueue.find(item => item.customer.id === nextId)?.customer
        if (!target) return
        setActiveQueueCustomerId(target.id)
        setExpandedId(target.id)
        setPanelCustomer(target)
      },
    } satisfies CustomerReviewNavigation
  }, [panelCustomer, reviewFocusFilter, reviewQueue, reviewQueueIds])
  const rowVirtualizer = useVirtualizer({
    count: displayedRows.length,
    getScrollElement: () => tableScrollRef.current,
    estimateSize: index => displayedRows[index]?.id === expandedId ? 170 : 52,
    overscan: 8,
  })
  const virtualRows = rowVirtualizer.getVirtualItems()

  useEffect(() => {
    rowVirtualizer.measure()
  }, [expandedId, displayedRows.length])

  useEffect(() => {
    setReviewProgressBaseline(currentReviewCounts)
    setReviewFeedback(null)
  }, [reviewScopeKey])

  useEffect(() => {
    setReviewProgressBaseline(prev => {
      if (!prev) return currentReviewCounts
      if (
        prev.open === currentReviewCounts.open &&
        prev.duplicate === currentReviewCounts.duplicate &&
        prev.sha === currentReviewCounts.sha &&
        prev.critical === currentReviewCounts.critical
      ) {
        return prev
      }
      return {
        open: Math.max(prev.open, currentReviewCounts.open),
        duplicate: Math.max(prev.duplicate, currentReviewCounts.duplicate),
        sha: Math.max(prev.sha, currentReviewCounts.sha),
        critical: Math.max(prev.critical, currentReviewCounts.critical),
      }
    })
  }, [currentReviewCounts])

  useEffect(() => {
    if (!reviewFeedback) return
    const timer = window.setTimeout(() => setReviewFeedback(null), 4500)
    return () => window.clearTimeout(timer)
  }, [reviewFeedback])

  useEffect(() => {
    if (!quickShaEditor) return
    if (!reviewQueue.some(item => item.customer.id === quickShaEditor.customerId)) {
      setQuickShaEditor(null)
      setQueueInlinePendingAction(null)
    }
  }, [quickShaEditor, reviewQueue])

  useEffect(() => {
    if (!quickDuplicateEditor) return
    if (!reviewQueue.some(item => getQuickDuplicateCandidate(duplicateCandidatesByCustomer.get(item.customer.id) ?? [])?.review_key === quickDuplicateEditor.reviewKey)) {
      setQuickDuplicateEditor(null)
      setQueueInlinePendingAction(null)
    }
  }, [duplicateCandidatesByCustomer, quickDuplicateEditor, reviewQueue])

  useEffect(() => {
    const previousQueueIds = previousReviewQueueIdsRef.current
    setActiveQueueCustomerId(current => resolveActiveReviewQueueCustomerId({
      queueIds: reviewQueueIds,
      previousQueueIds,
      activeId: current,
    }))
    previousReviewQueueIdsRef.current = reviewQueueIds
  }, [reviewQueueIds])

  useEffect(() => {
    if (!activeQueueCustomerId) return
    const node = queueItemRefs.current.get(activeQueueCustomerId)
    node?.scrollIntoView({ behavior: 'smooth', block: 'nearest' })
  }, [activeQueueCustomerId, visibleReviewQueue])

  useEffect(() => {
    const visibleIds = new Set(visibleReviewQueue.map(item => item.customer.id))
    setSelectedQueueIds(current => {
      const nextIds = [...current].filter(id => visibleIds.has(id))
      if (nextIds.length === current.size && nextIds.every(id => current.has(id))) {
        return current
      }
      return new Set(nextIds)
    })
  }, [visibleReviewQueue])

  useEffect(() => {
    if (queueBatchMode) return
    setSelectedQueueIds(current => current.size === 0 ? current : new Set())
    setReviewBatchConfirm(null)
  }, [queueBatchMode])

  useEffect(() => {
    const visibleIds = new Set(displayedRows.map(customer => customer.id))
    setSelectedIds(current => {
      const nextIds = [...current].filter(id => visibleIds.has(id))
      if (nextIds.length === current.size && nextIds.every(id => current.has(id))) {
        return current
      }
      return new Set(nextIds)
    })
  }, [displayedRows])

  const importMutation = useMutation({
    mutationFn: importCustomersCsv,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['customers'] })
      invalidiereSteuerSichten(queryClient)
      if (fileInputRef.current) fileInputRef.current.value = ''
    },
  })

  // ⛔ Bewusst OHNE Jahresfilter. Der Sync läuft je Jahr, ein offener Beleg aus 2024 bleibt
  // aber offen, während gerade 2026 synchronisiert wird. Nur der jahresübergreifende Bestand
  // trägt die Aussage "nichts offen"; ein auf das Ansichtsjahr gefilterter Bestand meldete
  // erneut eine Null, die für den Rest nichts besagt - derselbe Fehlschluss wie beim
  // Ereigniszähler, nur eine Ebene höher.
  const klaerungsbestandQuery = useWooCommerceKlaerungsbestandQuery()

  const syncMutation = useMutation({
    mutationFn: syncWooCommerceCustomers,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['customers'] })
      // Der Lauf hat den Bestand gerade verändert - ohne dieses Invalidate stünde neben der
      // frischen Lauf-Meldung ein bis zu zwei Minuten alter Bestand (staleTime).
      queryClient.invalidateQueries({ queryKey: ['woocommerce-klaerungsbestand'] })
      invalidiereSteuerSichten(queryClient)
    },
  })

  const testimonialSyncMutation = useMutation({
    mutationFn: syncCustomerTestimonials,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['customers'] })
    },
  })

  const quickShaMutation = useMutation({
    mutationFn: ({ customerId, shaVersion, afterSave }: { customerId: string; shaVersion: string; afterSave?: () => void }) =>
      patchCustomer(customerId, { sha_version_override: shaVersion, review_reason: 'queue_quick_sha' }).then(updated => ({ updated, afterSave })),
    onSuccess: ({ afterSave }) => {
      queryClient.invalidateQueries({ queryKey: ['customers'] })
      setQuickShaEditor(null)
      setQueueInlinePendingAction(null)
      const pendingAfter = Math.max(currentReviewCounts.sha - 1, 0)
      const summary = buildReviewCompletionSummary({
        focus: 'sha',
        pendingAfter,
      })
      setReviewFeedback({
        focus: 'sha',
        message: summary.title,
        detail: summary.detail,
        note: summary.note,
      })
      setToast(mkToast(summary.title))
      afterSave?.()
    },
  })

  const quickDuplicateMutation = useMutation({
    mutationFn: async ({
      candidate,
      customerId,
      action,
      reason,
      afterSave,
    }: {
      candidate: CustomerDuplicateCandidate
      customerId: string
      action: 'merge' | 'keep'
      reason: string
      afterSave?: () => void
    }) => {
      const otherCustomer = duplicateOtherCustomer(candidate, customerId)
      const result = action === 'merge'
        ? await mergeCustomerDuplicate({
            primary_customer_id: candidate.suggested_primary_customer_id,
            secondary_customer_id: candidate.suggested_primary_customer_id === customerId ? otherCustomer.id : customerId,
            reason: reason.trim() || null,
          })
        : await dismissCustomerDuplicate({
            customer_a_id: customerId,
            customer_b_id: otherCustomer.id,
            reason: reason.trim() || null,
          })
      return { result, afterSave }
    },
    onSuccess: ({ afterSave }) => {
      queryClient.invalidateQueries({ queryKey: ['customer-duplicates'] })
      queryClient.invalidateQueries({ queryKey: ['customers'] })
      invalidiereSteuerSichten(queryClient)
      setQuickDuplicateEditor(null)
      setQueueInlinePendingAction(null)
      const pendingAfter = Math.max(currentReviewCounts.duplicate - 1, 0)
      const summary = buildReviewCompletionSummary({
        focus: 'duplicate',
        pendingAfter,
      })
      setReviewFeedback({
        focus: 'duplicate',
        message: summary.title,
        detail: summary.detail,
        note: summary.note,
      })
      setToast(mkToast(summary.title))
      afterSave?.()
    },
  })

  const reviewBatchMutation = useMutation({
    mutationFn: async (payload: ReviewBatchConfirmState) => {
      if (payload.kind === 'sha') {
        await Promise.all(payload.customerIds.map(customerId =>
          patchCustomer(customerId, { sha_version_override: payload.shaVersion, review_reason: 'queue_batch_sha' }),
        ))
        return {
          kind: payload.kind,
          processedCount: payload.customerIds.length,
          blockedCount: payload.blockedCount,
          selectedCount: payload.selectedCount,
          shaVersion: payload.shaVersion,
        } as const
      }

      await Promise.all(payload.decisions.map(({ customer, candidate }) => {
        const otherCustomer = duplicateOtherCustomer(candidate, customer.id)
        return dismissCustomerDuplicate({
          customer_a_id: customer.id,
          customer_b_id: otherCustomer.id,
          reason: 'Sammelmodus: als getrennte Kontakte markiert.',
        })
      }))
      return {
        kind: payload.kind,
        processedCount: payload.decisions.length,
        blockedCount: payload.blockedCount,
        selectedCount: payload.selectedCount,
      } as const
    },
    onSuccess: result => {
      queryClient.invalidateQueries({ queryKey: ['customer-duplicates'] })
      queryClient.invalidateQueries({ queryKey: ['customers'] })
      setQuickShaEditor(null)
      setQuickDuplicateEditor(null)
      setQueueInlinePendingAction(null)
      setSelectedQueueIds(new Set())
      setReviewBatchConfirm(null)
      const focus = result.kind === 'sha' ? 'sha' : 'duplicate'
      const pendingAfter = Math.max(
        (focus === 'sha' ? currentReviewCounts.sha : currentReviewCounts.duplicate) - result.processedCount,
        0,
      )
      const summary = buildReviewCompletionSummary({
        focus,
        pendingAfter,
        processedCount: result.processedCount,
        blockedCount: result.blockedCount,
      })
      setReviewFeedback({
        focus,
        message: summary.title,
        detail: summary.detail,
        note: summary.note,
      })
      setToast(mkToast(summary.title))
    },
  })

  function toggleFilter(value: string, values: string[], setValues: (next: string[]) => void) {
    setValues(values.includes(value) ? values.filter(v => v !== value) : [...values, value])
  }

  function toggleProductKpiFilter(value: ProductKpiLabel) {
    setProductKpiFilters(prev => prev.includes(value) ? prev.filter(v => v !== value) : [...prev, value])
  }

  function resetProductFilters() {
    setProductKpiFilters([])
    setProductFilters([])
    setShaFilters([])
    setCountryFilter('')
    setReviewFocusFilter('all')
    setSourceFilter('all')
    setPurchaseHistoryFilter('all')
    setMinRevenue('')
    setMaxRevenue('')
    setTestimonialFilter('all')
  }

  function toggleAllDisplayed(checked: boolean) {
    setSelectionMode(checked)
    if (checked) setSelectedIds(new Set(displayedRows.map(customer => customer.id)))
    else setSelectedIds(new Set())
  }

  function toggleCustomerSelection(customerId: string, checked: boolean) {
    setSelectedIds(current => {
      const next = new Set(current)
      if (checked) next.add(customerId)
      else next.delete(customerId)
      return next
    })
  }

  function toggleAllVisibleQueue(checked: boolean) {
    if (!queueBatchMode) return
    if (checked) {
      setSelectedQueueIds(new Set(visibleReviewQueue.map(item => item.customer.id)))
      return
    }
    setSelectedQueueIds(new Set())
  }

  function toggleQueueSelection(customerId: string, checked: boolean) {
    setSelectedQueueIds(current => {
      const next = new Set(current)
      if (checked) next.add(customerId)
      else next.delete(customerId)
      return next
    })
  }

  function requestReviewBatchConfirm(kind: 'sha' | 'duplicate_keep') {
    const label = kind === 'sha' ? 'Produktversion gesammelt setzen' : 'Dubletten gesammelt als getrennt markieren'
    requestQueueInlineTransition(label, () => {
      if (kind === 'sha') {
        if (!batchShaVersion) return
        if (reviewBatchSelection.eligibleSha.length === 0) return
        setReviewBatchConfirm({
          kind,
          customerIds: reviewBatchSelection.eligibleSha.map(item => item.customer.id),
          shaVersion: batchShaVersion,
          selectedCount: reviewBatchSelection.selected.length,
          blockedCount: reviewBatchSelection.blocked.length,
        })
        return
      }

      if (reviewBatchSelection.eligibleDuplicateKeep.length === 0) return
      setReviewBatchConfirm({
        kind,
        decisions: reviewBatchSelection.eligibleDuplicateKeep,
        selectedCount: reviewBatchSelection.selected.length,
        blockedCount: reviewBatchSelection.blocked.length,
      })
    })
  }

  function handleImportFile(file: File | undefined) {
    if (!file) return
    importMutation.mutate(file)
  }

  function openQuickShaEditor(customer: CustomerRow) {
    setActiveQueueCustomerId(customer.id)
    const initialValue = customer.sha_version_override ?? ''
    setQuickShaEditor({
      customerId: customer.id,
      initialValue,
      value: initialValue,
    })
    setQuickDuplicateEditor(null)
    setQueueInlinePendingAction(null)
  }

  function openQuickDuplicateEditor(candidate: CustomerDuplicateCandidate, customerId: string) {
    setActiveQueueCustomerId(customerId)
    setQuickDuplicateEditor({
      customerId,
      reviewKey: candidate.review_key,
      action: null,
      reason: '',
    })
    setQuickShaEditor(null)
    setQueueInlinePendingAction(null)
  }

  function requestQueueInlineTransition(label: string, proceed: () => void) {
    if (quickShaMutation.isPending || quickDuplicateMutation.isPending) return
    if (!quickShaIsDirty && !quickDuplicateDirty) {
      proceed()
      return
    }
    setQueueInlinePendingAction({ label, proceed })
  }

  function saveQuickSha(options?: { afterSave?: () => void }) {
    if (!quickShaEditor) return
    if (!canSaveQuickSha(quickShaEditor.initialValue, quickShaEditor.value)) return
    quickShaMutation.mutate({
      customerId: quickShaEditor.customerId,
      shaVersion: quickShaEditor.value,
      afterSave: options?.afterSave,
    })
  }

  function saveQuickDuplicate(
    candidate: CustomerDuplicateCandidate,
    customerId: string,
    options?: { afterSave?: () => void },
  ) {
    if (!quickDuplicateEditor || !canSaveQuickDuplicate(quickDuplicateEditor)) return
    quickDuplicateMutation.mutate({
      candidate,
      customerId,
      action: quickDuplicateEditor.action!,
      reason: quickDuplicateEditor.reason,
      afterSave: options?.afterSave,
    })
  }

  function handlePanelSaved(customer: CustomerRow, options?: CustomerPanelSaveOptions) {
    let nextTarget: CustomerRow | null = null
    if (options?.advanceReview && options.fromCustomerId) {
      const nextId = adjacentReviewCustomerId(reviewQueueIds, options.fromCustomerId, 1)
      if (nextId) {
        nextTarget = reviewQueue.find(item => item.customer.id === nextId)?.customer ?? null
      }
    }

    if (options?.completedFocus) {
      const pendingAfter = Math.max(currentReviewCounts[options.completedFocus] - 1, 0)
      const summary = buildReviewCompletionSummary({
        focus: options.completedFocus,
        pendingAfter,
        nextCustomerName: nextTarget?.display_name || nextTarget?.name || null,
      })
      setReviewFeedback({
        focus: options.completedFocus,
        message: summary.title,
        detail: summary.detail,
        note: summary.note,
      })
      setToast(mkToast(summary.title))
    }

    if (nextTarget) {
      setActiveQueueCustomerId(nextTarget.id)
      setExpandedId(nextTarget.id)
      setPanelCustomer(nextTarget)
      return
    }

    if (options?.advanceReview && options.fromCustomerId) {
      const stillOpenTarget = reviewQueue.find(item => item.customer.id === options.fromCustomerId)?.customer
      if (stillOpenTarget) {
        setActiveQueueCustomerId(stillOpenTarget.id)
        setExpandedId(stillOpenTarget.id)
        setPanelCustomer(stillOpenTarget)
        return
      }
    }
    setActiveQueueCustomerId(customer.id)
    setExpandedId(customer.id)
    setPanelCustomer(customer)
  }

  const showReviewQueue = !isLoading && (reviewQueue.length > 0 || Boolean(reviewFeedback))

  const secondaryBtn: CSSProperties = {
    display: 'inline-flex',
    alignItems: 'center',
    gap: 6,
    background: 'var(--color-surface)',
    color: 'var(--color-text-secondary)',
    border: '1px solid var(--color-border)',
    borderRadius: 'var(--radius-md)',
    height: 34,
    padding: '0 12px',
    fontSize: 13,
    fontFamily: 'inherit',
    cursor: 'pointer',
    whiteSpace: 'nowrap',
  }

  function onSort(key: SortKey) {
    if (key === sortKey) setDirection(prev => prev === 'asc' ? 'desc' : 'asc')
    else {
      setSortKey(key)
      setDirection(key === 'name' || key === 'first_order_date' ? 'asc' : 'desc')
    }
  }

  const header = [
    { label: '', width: '36px' },
    { label: 'Kunde', key: 'name' as SortKey, width: 'minmax(190px, 1.6fr)', align: 'left' as const },
    { label: 'PLZ', key: 'plz' as SortKey, width: '82px' },
    { label: 'Ort', key: 'ort' as SortKey, width: 'minmax(130px, 1fr)' },
    { label: 'Produktversion', key: 'sha_version' as SortKey, width: '120px' },
    { label: 'Erstkauf', key: 'first_order_date' as SortKey, width: '84px' },
    { label: 'Zuletzt', key: 'last_order_date' as SortKey, width: '88px' },
    { label: 'Käufe', key: 'order_count' as SortKey, width: '76px', align: 'right' as const },
    { label: 'Total', key: 'revenue_brutto' as SortKey, width: '100px', align: 'right' as const },
    { label: 'Bericht', key: 'testimonial_status' as SortKey, width: '100px' },
    { label: '', width: '54px' },
  ]
  const tableGridColumns = `${selectionMode ? '66px' : '36px'} minmax(170px, 1.35fr) 82px minmax(130px, 1fr) 120px 84px 88px 76px 100px 100px 54px`

  return (
    <div
      style={{
        height: 'calc(100vh - var(--topbar-height) - 48px)',
        display: 'flex',
        flexDirection: 'column',
        minWidth: 0,
        minHeight: 0,
      }}
    >
      {isError && (
        <div className="rounded-[var(--radius-card)] px-4 py-3 text-sm mb-4"
          style={{ background: 'var(--color-surface)', color: 'var(--color-danger)', border: '1px solid var(--color-border)' }}>
          Backend nicht erreichbar.
        </div>
      )}

      <div className="flex items-center justify-end gap-2 mb-3 flex-wrap no-print">
        <button type="button" onClick={() => fileInputRef.current?.click()} disabled={importMutation.isPending}
          style={{ ...secondaryBtn, color: importMutation.isPending ? 'var(--color-text-muted)' : 'var(--color-text-secondary)', cursor: importMutation.isPending ? 'wait' : 'pointer' }}
          title={importMutation.isPending ? 'Import läuft...' : 'Kunden per CSV importieren'}>
          <Upload size={14} /> Importieren
        </button>
        <button type="button" onClick={() => downloadCustomersCsv(actionRows)} disabled={actionRows.length === 0}
          style={{ ...secondaryBtn, color: actionRows.length === 0 ? 'var(--color-text-muted)' : 'var(--color-text-secondary)', cursor: actionRows.length === 0 ? 'default' : 'pointer' }}
          title="Gefilterte Liste als CSV exportieren">
          <FileDown size={14} /> CSV
        </button>
        <button type="button" onClick={() => downloadCustomersExcel(actionRows)} disabled={actionRows.length === 0}
          style={{ ...secondaryBtn, color: actionRows.length === 0 ? 'var(--color-text-muted)' : 'var(--color-text-secondary)', cursor: actionRows.length === 0 ? 'default' : 'pointer' }}
          title="Gefilterte Liste als Excel-Datei exportieren">
          <FileSpreadsheet size={14} /> Excel
        </button>
        <button type="button" onClick={() => printCustomers(actionRows)} disabled={actionRows.length === 0}
          style={{ ...secondaryBtn, color: actionRows.length === 0 ? 'var(--color-text-muted)' : 'var(--color-text-secondary)', cursor: actionRows.length === 0 ? 'default' : 'pointer' }}
          title="Drucken oder als PDF speichern">
          <Printer size={14} /> Drucken
        </button>
        <button type="button" onClick={() => syncMutation.mutate()} disabled={syncMutation.isPending}
          style={{ ...secondaryBtn, color: syncMutation.isPending ? 'var(--color-text-muted)' : 'var(--color-text-secondary)', cursor: syncMutation.isPending ? 'wait' : 'pointer' }}
          title={syncMutation.isPending ? 'WooCommerce-Kundendaten werden synchronisiert...' : 'Kundendaten mit WooCommerce synchronisieren'}>
          <RefreshCw size={14} style={{ animation: syncMutation.isPending ? 'spin 900ms linear infinite' : undefined }} />
          WooCommerce Sync
        </button>
        <button type="button" onClick={() => testimonialSyncMutation.mutate()} disabled={testimonialSyncMutation.isPending}
          style={{ ...secondaryBtn, color: testimonialSyncMutation.isPending ? 'var(--color-text-muted)' : 'var(--color-text-secondary)', cursor: testimonialSyncMutation.isPending ? 'wait' : 'pointer' }}
          title={testimonialSyncMutation.isPending ? 'Erfahrungsberichte werden mit Typeform und HubSpot abgeglichen...' : 'Erfahrungsberichte mit Typeform und HubSpot aktualisieren'}>
          <RefreshCw size={14} style={{ animation: testimonialSyncMutation.isPending ? 'spin 900ms linear infinite' : undefined }} />
          Typeform aktualisieren
        </button>
        <button type="button" onClick={() => setNewCustomerOpen(true)}
          className="flex items-center gap-1.5"
          style={{ background: 'var(--color-cta-bg)', color: 'var(--color-cta-fg)', border: 'none', borderRadius: 'var(--radius-md)', height: 34, padding: '0 14px', fontSize: 13, fontWeight: 600, cursor: 'pointer' }}
          title="Kunden manuell anlegen">
          <Plus size={14} /> Neuer Kunde
        </button>
        <input ref={fileInputRef} type="file" accept=".csv,text/csv" hidden onChange={e => handleImportFile(e.target.files?.[0])} />
      </div>

      <div className="flex items-center justify-between gap-2 mb-3 flex-wrap no-print" style={{ position: 'relative' }}>
        <div className="flex items-center gap-2 flex-wrap" style={{ minWidth: 0 }}>
          <select value={yearFilter ?? ''} onChange={e => {
            const nextYear = e.target.value ? Number(e.target.value) : undefined
            setYearFilter(nextYear)
            if (nextYear) setYear(nextYear)
          }}
            style={{ fontFamily: 'inherit', fontSize: 13, padding: '0 10px', height: 34, borderRadius: 'var(--radius-md)', border: '1px solid var(--color-border)', background: 'var(--color-surface)', color: 'var(--color-text-primary)', cursor: 'pointer' }}>
            <option value="">Alle Jahre</option>
            {[2026, 2025, 2024, 2023, 2022, 2021].map(y => <option key={y} value={y}>{y}</option>)}
          </select>
          <div style={{ position: 'relative' }}>
            <Search size={14} style={{ position: 'absolute', left: 9, top: '50%', transform: 'translateY(-50%)', color: 'var(--color-text-muted)', pointerEvents: 'none' }} />
            <input type="text" placeholder="Name, E-Mail, PLZ oder Ort..." value={search} onChange={e => setSearch(e.target.value)}
              style={{ fontFamily: 'inherit', fontSize: 13, padding: '0 10px 0 30px', height: 34, borderRadius: 'var(--radius-md)', border: '1px solid var(--color-border)', background: 'var(--color-surface)', color: 'var(--color-text-primary)', width: 'min(320px, 42vw)' }} />
          </div>
        </div>

        {!isLoading && (
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginLeft: 'auto', flexWrap: 'wrap', justifyContent: 'flex-end' }}>
            <div ref={filterMenuRef} style={{ position: 'relative' }}>
              <button
                type="button"
                aria-expanded={filtersOpen}
                aria-controls="customer-product-filter-panel"
                onClick={() => setFiltersOpen(open => !open)}
                style={{
                  minHeight: 34,
                  display: 'inline-flex',
                  alignItems: 'center',
                  gap: 8,
                  padding: '0 10px',
                  borderRadius: 'var(--radius-md)',
                  border: `1px solid ${activeFilterCount ? 'var(--color-primary-600)' : 'var(--color-border)'}`,
                  background: activeFilterCount ? 'color-mix(in srgb, var(--color-primary-600) 9%, var(--color-surface))' : 'var(--color-surface)',
                  color: 'var(--color-text-primary)',
                  fontSize: 13,
                  fontWeight: 650,
                  cursor: 'pointer',
                }}
              >
                <SlidersHorizontal size={15} />
                Filter{activeFilterCount ? ` ${activeFilterCount}` : ''}
                {filtersOpen ? <ChevronUp size={15} /> : <ChevronDown size={15} />}
              </button>

              {filtersOpen && (
                <div
                  id="customer-product-filter-panel"
                  style={{
                    position: 'absolute',
                    right: 0,
                    top: 40,
                    zIndex: 30,
                    width: 360,
                    maxWidth: 'calc(100vw - 32px)',
                    maxHeight: 'min(520px, calc(100vh - 220px))',
                    overflow: 'auto',
                    border: '1px solid var(--color-border)',
                    borderRadius: 'var(--radius-card)',
                    background: 'var(--color-surface)',
                    padding: 12,
                  }}
                >
                  <div className="flex items-center justify-between" style={{ marginBottom: 8 }}>
                    <span style={{ fontSize: 12, fontWeight: 700, color: 'var(--color-text-primary)' }}>Kundenfilter</span>
                    <button type="button" onClick={resetProductFilters}
                      style={{ background: 'none', border: 'none', cursor: 'pointer', fontSize: 12, color: 'var(--color-text-muted)' }}>
                      Leeren
                    </button>
                  </div>

                  <div style={{ display: 'grid', gap: 10 }}>
                    <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 6 }}>
                      <select value={countryFilter} onChange={e => setCountryFilter(e.target.value)}
                        title="Nach Land filtern"
                        style={{ fontFamily: 'inherit', fontSize: 12, padding: '0 9px', height: 32, borderRadius: 'var(--radius-md)', border: '1px solid var(--color-border)', background: 'var(--color-surface-raised)', color: 'var(--color-text-primary)', cursor: 'pointer', minWidth: 0 }}>
                        <option value="">Alle Länder</option>
                        {countryOptions.map(([country, count]) => <option key={country} value={country}>{country} · {count}</option>)}
                      </select>
                      <select value={reviewFocusFilter} onChange={e => setReviewFocusFilter(e.target.value as CustomerReviewFocus)}
                        title="Nach Review-Fokus filtern"
                        style={{ fontFamily: 'inherit', fontSize: 12, padding: '0 9px', height: 32, borderRadius: 'var(--radius-md)', border: '1px solid var(--color-border)', background: 'var(--color-surface-raised)', color: 'var(--color-text-primary)', cursor: 'pointer', minWidth: 0 }}>
                        {reviewFocusOptions.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
                      </select>
                    </div>
                    <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 6 }}>
                      <select value={sourceFilter} onChange={e => setSourceFilter(e.target.value as CustomerSourceFilter)}
                        title="Nach Datentyp filtern"
                        style={{ fontFamily: 'inherit', fontSize: 12, padding: '0 9px', height: 32, borderRadius: 'var(--radius-md)', border: '1px solid var(--color-border)', background: 'var(--color-surface-raised)', color: 'var(--color-text-primary)', cursor: 'pointer', minWidth: 0 }}>
                        {sourceOptions.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
                      </select>
                      <select value={purchaseHistoryFilter} onChange={e => setPurchaseHistoryFilter(e.target.value as PurchaseHistoryFilter)}
                        title="Nach Kaufhistorie filtern"
                        style={{ fontFamily: 'inherit', fontSize: 12, padding: '0 9px', height: 32, borderRadius: 'var(--radius-md)', border: '1px solid var(--color-border)', background: 'var(--color-surface-raised)', color: 'var(--color-text-primary)', cursor: 'pointer', minWidth: 0 }}>
                        {purchaseHistoryOptions.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
                      </select>
                      <select value={testimonialFilter} onChange={e => setTestimonialFilter(e.target.value as TestimonialFilter)}
                        title="Nach Erfahrungsbericht filtern"
                        style={{ fontFamily: 'inherit', fontSize: 12, padding: '0 9px', height: 32, borderRadius: 'var(--radius-md)', border: '1px solid var(--color-border)', background: 'var(--color-surface-raised)', color: 'var(--color-text-primary)', cursor: 'pointer', minWidth: 0 }}>
                        <option value="all">Alle Berichte</option>
                        <option value="with">Mit Bericht</option>
                        <option value="without">Ohne Bericht</option>
                      </select>
                    </div>
                    <div style={{ display: 'grid', gridTemplateColumns: '1fr', gap: 6 }}>
                      <select value={productMatchMode} onChange={e => setProductMatchMode(e.target.value as MatchMode)}
                        title="Produktfilter-Modus"
                        style={{ fontFamily: 'inherit', fontSize: 12, padding: '0 9px', height: 32, borderRadius: 'var(--radius-md)', border: '1px solid var(--color-border)', background: 'var(--color-surface-raised)', color: 'var(--color-text-primary)', cursor: 'pointer', minWidth: 0 }}>
                        <option value="all">Alle gewählten</option>
                        <option value="any">Mindestens eins</option>
                      </select>
                    </div>
                    <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 6 }}>
                      <input
                        inputMode="decimal"
                        placeholder="ab EUR"
                        value={minRevenue}
                        onChange={e => setMinRevenue(e.target.value)}
                        style={{ ...fieldStyle, width: '100%', height: 32, padding: '0 9px', fontSize: 12 }}
                      />
                      <input
                        inputMode="decimal"
                        placeholder="bis EUR"
                        value={maxRevenue}
                        onChange={e => setMaxRevenue(e.target.value)}
                        style={{ ...fieldStyle, width: '100%', height: 32, padding: '0 9px', fontSize: 12 }}
                      />
                    </div>
                    <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 6, paddingTop: 10, borderTop: '1px solid var(--color-border)' }}>
                      {productOptions.map(([product, count]) => (
                        <FilterPill key={product} label={product} count={count} active={productFilters.includes(product)}
                          onClick={() => toggleFilter(product, productFilters, setProductFilters)} />
                      ))}
                    </div>
                    <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 6 }}>
                      {shaOptions.map(([version, count]) => (
                        <FilterPill key={version} label={version} count={count} active={shaFilters.includes(version)}
                          onClick={() => toggleFilter(version, shaFilters, setShaFilters)} />
                      ))}
                    </div>
                  </div>
                </div>
              )}
            </div>
            <select value={pageSize} onChange={e => setPageSize(e.target.value as PageSize)}
              title="Anzahl angezeigter Kunden"
              style={{ fontFamily: 'inherit', fontSize: 13, padding: '0 10px', height: 34, borderRadius: 'var(--radius-md)', border: '1px solid var(--color-border)', background: 'var(--color-surface)', color: 'var(--color-text-primary)', cursor: 'pointer' }}>
              <option value="50">50 anzeigen</option>
              <option value="100">100 anzeigen</option>
              <option value="200">200 anzeigen</option>
              <option value="500">500 anzeigen</option>
              <option value="all">Alle anzeigen</option>
            </select>
            <span style={{ fontSize: 12, color: 'var(--color-text-muted)', whiteSpace: 'nowrap' }}>
              {displayedRows.length.toLocaleString('de-DE')} von {filteredRows.length.toLocaleString('de-DE')}
              {selectedRows.length > 0 ? ` · ${selectedRows.length.toLocaleString('de-DE')} markiert` : ''}
            </span>
          </div>
        )}
      </div>

      {importMutation.isSuccess && (
        <div className="no-print" style={{ marginBottom: 10, fontSize: 12, color: 'var(--status-active-fg)' }}>
          CSV importiert: {importMutation.data.created} neu, {importMutation.data.updated} aktualisiert, {importMutation.data.skipped} übersprungen.
        </div>
      )}
      {importMutation.isError && (
        <div className="no-print" style={{ marginBottom: 10, fontSize: 12, color: 'var(--color-danger)' }}>
          CSV-Import fehlgeschlagen: {importMutation.error instanceof Error ? importMutation.error.message : 'Unbekannter Fehler'}
        </div>
      )}
      {klaerungsbestandQuery.data && (() => {
        const bestand = buildKlaerungsbestandMeldung(klaerungsbestandQuery.data)
        // ⛔ Erfolgsfarbe nur, wenn KEINE Lage offen und KEINE unbestimmt ist - das prüft
        // `alsGeklaert`. Der Bestand ist die einzige Datenquelle, die diese Aussage tragen
        // kann; die Zähler der Sync-Antwort können es nicht (s. buildKlaerungsbestandMeldung).
        return (
          <div className="no-print" style={{ marginBottom: 10, fontSize: 12 }}>
            <div style={{ color: bestand.alsGeklaert ? 'var(--status-active-fg)' : 'var(--color-text-secondary)' }}>
              {bestand.zusammenfassung}
            </div>
            {bestand.zeilen.map(zeile => (
              <div key={zeile} style={{ marginTop: 4, color: 'var(--status-paused-fg)' }}>{zeile}</div>
            ))}
          </div>
        )
      })()}
      {syncMutation.isSuccess && (() => {
        const meldung = buildWooCommerceSyncMeldung(syncMutation.data)
        // ⛔ KEINE Erfolgsfarbe mehr, auch wenn der Lauf nichts meldet. Die Zähler der
        // Antwort sind Ereigniszähler dieses Laufs, keine Bestandsangabe: ein zweiter Sync
        // ohne Änderungen im Shop meldet 0 ohne Herkunft und 0 Steuerdrift, obwohl die
        // Belege des ersten Laufs unverändert offen sind. Grün hiesse dann "alles geklärt"
        // und wäre aus diesen Daten nicht belegbar (Codex-Review 26.08.2026, Runde 4, P1).
        // Die Zusammenfassung bleibt deshalb neutral; nur die Befunde tragen Farbe.
        // `--status-paused-fg` ist die im Projekt etablierte Farbe für "offen" und die
        // einzige Warnfarbe mit Dark-Wert (--color-warning hat keinen).
        return (
          <div className="no-print" style={{ marginBottom: 10, fontSize: 12 }}>
            <div style={{ color: 'var(--color-text-secondary)' }}>
              {meldung.zusammenfassung}
            </div>
            {meldung.befunde.map(befund => (
              <div key={befund} style={{ marginTop: 4, color: 'var(--status-paused-fg)' }}>{befund}</div>
            ))}
          </div>
        )
      })()}
      {syncMutation.isError && (
        <div className="no-print" style={{ marginBottom: 10, fontSize: 12, color: 'var(--color-danger)' }}>
          WooCommerce-Sync fehlgeschlagen: {syncMutation.error instanceof Error ? syncMutation.error.message : 'Unbekannter Fehler'}
        </div>
      )}
      {testimonialSyncMutation.isSuccess && (
        <div className="no-print" style={{ marginBottom: 10, fontSize: 12, color: 'var(--status-active-fg)' }}>
          Erfahrungsberichte aktualisiert: {testimonialSyncMutation.data.matched_testimonial_customers.toLocaleString('de-DE')} Kunden erkannt, {testimonialSyncMutation.data.testimonial_updates.toLocaleString('de-DE')} Status aktualisiert, {testimonialSyncMutation.data.matched_typeform_snapshots.toLocaleString('de-DE')} Typeform-Berichte im Flyout verknüpft.
        </div>
      )}
      {testimonialSyncMutation.isError && (
        <div className="no-print" style={{ marginBottom: 10, fontSize: 12, color: 'var(--color-danger)' }}>
          Typeform-Aktualisierung fehlgeschlagen: {testimonialSyncMutation.error instanceof Error ? testimonialSyncMutation.error.message : 'Unbekannter Fehler'}
        </div>
      )}

      {!isLoading && rows.length > 0 && (
        <div className="flex items-center gap-6 px-4 py-3 mb-3 rounded-[var(--radius-card)] flex-wrap"
          style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)' }}>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 1 }}>
            <span style={{ fontSize: 10.5, color: 'var(--color-text-muted)', textTransform: 'uppercase', letterSpacing: '0.04em' }}>Kunden</span>
            <span style={{ fontSize: 17, fontWeight: 750, fontVariantNumeric: 'tabular-nums' }}>{totals.customers.toLocaleString('de-DE')}</span>
          </div>
          {productKpis.map(kpi => {
            const active = productKpiFilters.includes(kpi.label)
            return (
              <button
                key={kpi.label}
                type="button"
                onClick={() => toggleProductKpiFilter(kpi.label)}
                title={`${kpi.label} Kunden ${active ? 'ausblenden' : 'anzeigen'}`}
                style={{
                  display: 'flex',
                  flexDirection: 'column',
                  gap: 2,
                  minHeight: 44,
                  padding: '4px 6px',
                  border: 'none',
                  borderRadius: 'var(--radius-md)',
                  background: active ? 'color-mix(in srgb, var(--color-primary-600) 10%, var(--color-surface))' : 'transparent',
                  color: 'var(--color-text-primary)',
                  cursor: 'pointer',
                  textAlign: 'left',
                }}
              >
                <span style={{ fontSize: 10.5, color: 'var(--color-text-muted)', textTransform: 'uppercase', letterSpacing: '0.04em' }}>{kpi.label}</span>
                <span style={{ display: 'inline-flex', alignItems: 'center', gap: 7 }}>
                  <input
                    type="checkbox"
                    checked={active}
                    readOnly
                    aria-label={`${kpi.label} filtern`}
                    style={{ width: 14, height: 14, accentColor: 'var(--color-primary-600)', pointerEvents: 'none' }}
                  />
                  <span style={{ fontSize: 17, fontWeight: 750, fontVariantNumeric: 'tabular-nums' }}>{kpi.val.toLocaleString('de-DE')}</span>
                </span>
              </button>
            )
          })}
          <div style={{ display: 'flex', flexDirection: 'column', gap: 3 }}>
            <span style={{ fontSize: 10.5, color: 'var(--color-text-muted)', textTransform: 'uppercase', letterSpacing: '0.04em' }}>Erfahrungsberichte</span>
            <div style={{ display: 'inline-flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
              {([
                ['all', 'Alle', testimonialKpis.all],
                ['with', 'Mit', testimonialKpis.with],
                ['without', 'Ohne', testimonialKpis.without],
              ] as const).map(([value, label, count]) => (
                <button
                  key={value}
                  type="button"
                  onClick={() => setTestimonialFilter(value)}
                  title={value === 'with' ? 'Nur Kunden mit Erfahrungsbericht' : value === 'without' ? 'Nur Kunden ohne Erfahrungsbericht' : 'Alle Kunden unabhängig vom Erfahrungsbericht'}
                  style={{
                    display: 'inline-flex',
                    alignItems: 'center',
                    gap: 5,
                    minHeight: 24,
                    padding: '0 7px',
                    border: '1px solid var(--color-border)',
                    borderRadius: 'var(--radius-md)',
                    background: testimonialFilter === value ? 'color-mix(in srgb, var(--color-primary-600) 10%, var(--color-surface))' : 'var(--color-surface-raised)',
                    color: 'var(--color-text-primary)',
                    fontFamily: 'inherit',
                    fontSize: 11,
                    fontWeight: 750,
                    cursor: 'pointer',
                  }}
                >
                  <input
                    type="checkbox"
                    checked={testimonialFilter === value}
                    readOnly
                    aria-label={`Erfahrungsberichte ${label}`}
                    style={{ width: 13, height: 13, accentColor: 'var(--color-primary-600)', pointerEvents: 'none' }}
                  />
                  {label} <span style={{ fontVariantNumeric: 'tabular-nums' }}>{count.toLocaleString('de-DE')}</span>
                </button>
              ))}
            </div>
          </div>
        </div>
      )}

      {showReviewQueue && (
        <div className="rounded-[var(--radius-card)] px-4 py-3 mb-3"
          style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)' }}>
          <div className="flex items-start justify-between gap-3 flex-wrap">
            <div style={{ display: 'grid', gap: 4 }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                <span style={{ fontSize: 12, fontWeight: 700, color: 'var(--color-text-primary)', textTransform: 'uppercase', letterSpacing: '0.04em' }}>Prüfqueue</span>
                <Badge tone={reviewQueue.length > 0 ? 'warn' : 'good'}>{reviewQueue.length.toLocaleString('de-DE')}</Badge>
              </div>
              <span style={{ fontSize: 12, color: 'var(--color-text-muted)' }}>
                {reviewQueue.length > 0
                  ? 'Offene Datenqualitätsfälle nach Dringlichkeit. Die Tabelle wird im Review-Fokus passend dazu vorsortiert.'
                  : 'Alle aktuell sichtbaren Prüffälle sind abgearbeitet. Die Queue bleibt kurz zur Orientierung sichtbar.'}
              </span>
            </div>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap', justifyContent: 'flex-end' }}>
              {([
                ['all', 'Alle Kunden'],
                ['open', 'Offen'],
                ['duplicate', 'Dubletten'],
                ['sha', 'Produktversion'],
                ['critical', 'Kritisch'],
              ] as const).map(([value, label]) => {
                const active = reviewFocusFilter === value
                const count = value === 'all'
                  ? baseFilteredRows.length
                  : value === 'open'
                    ? reviewQueue.length
                    : baseFilteredRows.filter(customer => {
                      const summary = reviewSummaries.get(customer.id)
                      return summary ? matchesCustomerReviewFocus(summary, value) : false
                    }).length
                return (
                  <button
                    key={value}
                    type="button"
                    onClick={() => requestQueueInlineTransition('Review-Fokus wechseln', () => setReviewFocusFilter(value))}
                    style={{
                      minHeight: 30,
                      display: 'inline-flex',
                      alignItems: 'center',
                      gap: 6,
                      padding: '0 10px',
                      borderRadius: 'var(--radius-md)',
                      border: `1px solid ${active ? 'var(--color-primary-600)' : 'var(--color-border)'}`,
                      background: active ? 'color-mix(in srgb, var(--color-primary-600) 10%, var(--color-surface))' : 'var(--color-surface-raised)',
                      color: active ? 'var(--color-accent-text)' : 'var(--color-text-secondary)',
                      fontSize: 12,
                      fontWeight: active ? 700 : 600,
                      cursor: 'pointer',
                    }}
                  >
                    <span>{label}</span>
                    <span style={{ color: 'var(--color-text-muted)', fontWeight: 600 }}>{count.toLocaleString('de-DE')}</span>
                  </button>
                )
              })}
              {reviewQueue.length > 0 && (
                <button
                  type="button"
                  onClick={() => requestQueueInlineTransition('Nächsten Prüffall öffnen', () => {
                    const next = reviewQueue[0]?.customer
                    if (!next) return
                    setActiveQueueCustomerId(next.id)
                    setExpandedId(next.id)
                    setPanelCustomer(next)
                  })}
                  style={{ display: 'inline-flex', alignItems: 'center', gap: 6, minHeight: 32, padding: '0 12px', borderRadius: 'var(--radius-md)', border: '1px solid var(--color-primary-600)', background: 'var(--color-primary-600)', color: 'var(--color-cta-fg)', fontSize: 12, fontWeight: 700, cursor: 'pointer' }}
                >
                  <AlertTriangle size={14} /> Nächsten öffnen
                </button>
              )}
              <button
                type="button"
                onClick={() => setQueueBatchMode(current => !current)}
                style={{
                  display: 'inline-flex',
                  alignItems: 'center',
                  gap: 6,
                  minHeight: 32,
                  padding: '0 12px',
                  borderRadius: 'var(--radius-md)',
                  border: `1px solid ${queueBatchMode ? 'var(--color-primary-600)' : 'var(--color-border)'}`,
                  background: queueBatchMode ? 'color-mix(in srgb, var(--color-primary-600) 10%, var(--color-surface))' : 'var(--color-surface)',
                  color: queueBatchMode ? 'var(--color-accent-text)' : 'var(--color-text-primary)',
                  fontSize: 12,
                  fontWeight: 700,
                  cursor: 'pointer',
                }}
              >
                <Check size={14} /> {queueBatchMode ? 'Sammelmodus beenden' : 'Sammelmodus'}
              </button>
            </div>
          </div>

          {queueBatchMode && (
            <div style={{ marginTop: 12, border: '1px solid var(--color-border)', borderRadius: 'var(--radius-md)', background: 'var(--color-surface-raised)', padding: 10, display: 'grid', gap: 10 }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap', justifyContent: 'space-between' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
                  <label style={{ display: 'inline-flex', alignItems: 'center', gap: 8, fontSize: 12, color: 'var(--color-text-secondary)' }}>
                    <input
                      type="checkbox"
                      checked={visibleReviewQueue.length > 0 && selectedQueueIds.size === visibleReviewQueue.length}
                      onChange={event => toggleAllVisibleQueue(event.target.checked)}
                      style={{ width: 15, height: 15, accentColor: 'var(--color-primary-600)', cursor: 'pointer' }}
                    />
                    Sichtbare Fälle markieren
                  </label>
                  <Badge tone={reviewBatchSelection.selected.length > 0 ? 'good' : 'neutral'}>
                    {reviewBatchSelection.selected.length.toLocaleString('de-DE')} ausgewählt
                  </Badge>
                  {reviewBatchSelection.blocked.length > 0 && (
                    <Badge tone="warn">{reviewBatchSelection.blocked.length.toLocaleString('de-DE')} riskant/komplex</Badge>
                  )}
                </div>
                <span style={{ fontSize: 12, color: 'var(--color-text-muted)' }}>
                  Gilt nur für die aktuell sichtbaren offenen Prüffälle in dieser Queue-Ansicht.
                </span>
              </div>

              <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center' }}>
                <label style={{ display: 'grid', gap: 4, fontSize: 12, color: 'var(--color-text-muted)', minWidth: 150 }}>
                  Produktversion gesammelt setzen
                  <select
                    value={batchShaVersion}
                    onChange={event => setBatchShaVersion(event.target.value)}
                    style={{ ...fieldStyle, minWidth: 150, height: 32, padding: '0 9px', fontSize: 12 }}
                  >
                    <option value="">Bitte wählen</option>
                    {SHA_FILTERS.map(version => <option key={version} value={version}>{version}</option>)}
                  </select>
                </label>
                <button
                  type="button"
                  disabled={!batchShaVersion || reviewBatchSelection.eligibleSha.length === 0 || reviewBatchMutation.isPending}
                  onClick={() => requestReviewBatchConfirm('sha')}
                  style={{ display: 'inline-flex', alignItems: 'center', gap: 6, minHeight: 32, padding: '0 12px', borderRadius: 'var(--radius-md)', border: '1px solid var(--color-primary-600)', background: 'var(--color-primary-600)', color: 'var(--color-cta-fg)', fontSize: 12, fontWeight: 700, cursor: reviewBatchMutation.isPending ? 'wait' : 'pointer', opacity: !batchShaVersion || reviewBatchSelection.eligibleSha.length === 0 ? 0.56 : 1 }}
                >
                  <Save size={14} /> Produktversion setzen ({reviewBatchSelection.eligibleSha.length.toLocaleString('de-DE')})
                </button>
                <button
                  type="button"
                  disabled={reviewBatchSelection.eligibleDuplicateKeep.length === 0 || reviewBatchMutation.isPending}
                  onClick={() => requestReviewBatchConfirm('duplicate_keep')}
                  style={{ display: 'inline-flex', alignItems: 'center', gap: 6, minHeight: 32, padding: '0 12px', borderRadius: 'var(--radius-md)', border: '1px solid var(--color-border)', background: 'var(--color-surface)', color: 'var(--color-text-primary)', fontSize: 12, fontWeight: 700, cursor: reviewBatchMutation.isPending ? 'wait' : 'pointer', opacity: reviewBatchSelection.eligibleDuplicateKeep.length === 0 ? 0.56 : 1 }}
                >
                  <X size={14} /> Dubletten trennen ({reviewBatchSelection.eligibleDuplicateKeep.length.toLocaleString('de-DE')})
                </button>
              </div>
            </div>
          )}

          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(150px, 1fr))', gap: 8, marginTop: 12 }}>
            {reviewProgressItems.map(item => (
              <div key={item.key} style={{ border: '1px solid var(--color-border)', borderRadius: 'var(--radius-md)', background: 'var(--color-surface-raised)', padding: 10, display: 'grid', gap: 6 }}>
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
                  <span style={{ fontSize: 11, fontWeight: 700, color: 'var(--color-text-primary)', textTransform: 'uppercase', letterSpacing: '0.04em' }}>{item.label}</span>
                  <span style={{ fontSize: 11, color: 'var(--color-text-muted)' }}>{item.done.toLocaleString('de-DE')} / {item.total.toLocaleString('de-DE')}</span>
                </div>
                <div style={{ height: 6, borderRadius: 999, background: 'color-mix(in srgb, var(--color-border) 72%, var(--color-surface))', overflow: 'hidden' }}>
                  <div style={{ width: `${Math.max(0, Math.min(item.ratio * 100, 100))}%`, height: '100%', borderRadius: 999, background: item.open === 0 && item.total > 0 ? 'var(--status-active-fg)' : 'var(--color-primary-600)', transition: 'width 180ms ease' }} />
                </div>
                <span style={{ fontSize: 11, color: 'var(--color-text-muted)' }}>
                  {item.total > 0
                    ? `${item.open.toLocaleString('de-DE')} offen`
                    : 'Noch keine Fälle im aktuellen Filter'}
                </span>
              </div>
            ))}
          </div>

          <div style={{ minHeight: 52, marginTop: 12 }}>
            {reviewFeedback ? (
              <div style={{ border: '1px solid color-mix(in srgb, var(--status-active-fg) 20%, var(--color-border))', borderRadius: 'var(--radius-md)', background: 'color-mix(in srgb, var(--status-active-bg) 70%, var(--color-surface))', padding: '10px 12px', display: 'grid', gap: 4 }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                  <Badge tone="good">{reviewFeedback.focus === 'sha' ? 'Produktversion abgeschlossen' : 'Dubletten abgeschlossen'}</Badge>
                  <strong style={{ fontSize: 13, color: 'var(--color-text-primary)' }}>{reviewFeedback.message}</strong>
                </div>
                <span style={{ fontSize: 12, color: 'var(--color-text-secondary)' }}>{reviewFeedback.detail}</span>
                {reviewFeedback.note ? (
                  <span style={{ fontSize: 12, color: 'var(--color-text-muted)' }}>{reviewFeedback.note}</span>
                ) : null}
              </div>
            ) : null}
          </div>

          {reviewBatchConfirm && (
            <div style={{ marginTop: 12, border: '1px solid color-mix(in srgb, var(--color-primary-600) 24%, var(--color-border))', borderRadius: 'var(--radius-md)', background: 'color-mix(in srgb, var(--color-primary-600) 6%, var(--color-surface))', padding: '10px 12px', display: 'grid', gap: 8 }}>
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8, flexWrap: 'wrap' }}>
                <strong style={{ fontSize: 13, color: 'var(--color-text-primary)' }}>
                  {reviewBatchConfirm.kind === 'sha' ? 'Produktversion-Sammeländerung bestätigen' : 'Dubletten-Sammeländerung bestätigen'}
                </strong>
                <Badge tone="warn">
                  {reviewBatchConfirm.kind === 'sha'
                    ? reviewBatchConfirm.customerIds.length.toLocaleString('de-DE')
                    : reviewBatchConfirm.decisions.length.toLocaleString('de-DE')} wirksam
                </Badge>
              </div>
              <span style={{ fontSize: 12, color: 'var(--color-text-secondary)' }}>
                {reviewBatchConfirm.kind === 'sha'
                  ? `Die ausgewählten einfachen Produktversion-Fälle werden gesammelt auf ${reviewBatchConfirm.shaVersion} gesetzt.`
                  : 'Die ausgewählten einfachen Einzel-Dubletten werden gesammelt als getrennte Kontakte markiert.'}
              </span>
              <span style={{ fontSize: 12, color: 'var(--color-text-muted)' }}>
                Auswahlmodus: nur aktuell sichtbare offene Prüffälle dieser Queue-Ansicht. Ausgewählt: {reviewBatchConfirm.selectedCount.toLocaleString('de-DE')}. Ausgeschlossen: {reviewBatchConfirm.blockedCount.toLocaleString('de-DE')} riskante oder komplexe Fälle.
              </span>
              <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                <button
                  type="button"
                  disabled={reviewBatchMutation.isPending}
                  onClick={() => reviewBatchMutation.mutate(reviewBatchConfirm)}
                  style={{ display: 'inline-flex', alignItems: 'center', gap: 6, minHeight: 32, padding: '0 12px', borderRadius: 'var(--radius-md)', border: '1px solid var(--color-primary-600)', background: 'var(--color-primary-600)', color: 'var(--color-cta-fg)', fontSize: 12, fontWeight: 700, cursor: reviewBatchMutation.isPending ? 'wait' : 'pointer' }}
                >
                  <Save size={14} /> Bestätigen
                </button>
                <button
                  type="button"
                  disabled={reviewBatchMutation.isPending}
                  onClick={() => setReviewBatchConfirm(null)}
                  style={{ display: 'inline-flex', alignItems: 'center', gap: 6, minHeight: 32, padding: '0 12px', borderRadius: 'var(--radius-md)', border: '1px solid var(--color-border)', background: 'var(--color-surface)', color: 'var(--color-text-primary)', fontSize: 12, fontWeight: 700, cursor: reviewBatchMutation.isPending ? 'wait' : 'pointer' }}
                >
                  <X size={14} /> Abbrechen
                </button>
              </div>
              {reviewBatchMutation.isError && (
                <span style={{ fontSize: 12, color: 'var(--color-danger)' }}>
                  Sammeländerung fehlgeschlagen: {reviewBatchMutation.error instanceof Error ? reviewBatchMutation.error.message : 'Unbekannter Fehler'}
                </span>
              )}
            </div>
          )}

          <div style={{ display: 'grid', gap: 8, marginTop: 12 }}>
            {visibleReviewQueue.map((item, index) => {
              const quickDuplicateCandidate = getQuickDuplicateCandidate(duplicateCandidatesByCustomer.get(item.customer.id) ?? [])
              const duplicateOther = quickDuplicateCandidate ? duplicateOtherCustomer(quickDuplicateCandidate, item.customer.id) : null
              const duplicateCurrentIsPrimary = quickDuplicateCandidate?.suggested_primary_customer_id === item.customer.id
              const isActiveQueueItem = activeQueueCustomerId === item.customer.id
              const isSelectedQueueItem = selectedQueueIds.has(item.customer.id)
              const queuePosition = reviewQueueIds.indexOf(item.customer.id)
              const queueLabelNumber = queuePosition >= 0 ? queuePosition + 1 : index + 1

              return (
                <div
                  key={item.customer.id}
                  ref={node => {
                    if (node) queueItemRefs.current.set(item.customer.id, node)
                    else queueItemRefs.current.delete(item.customer.id)
                  }}
                  style={{
                    display: 'grid',
                    gap: 8,
                    padding: '10px 12px',
                    borderRadius: 'var(--radius-md)',
                    background: isActiveQueueItem
                      ? 'color-mix(in srgb, var(--color-primary-600) 8%, var(--color-surface-raised))'
                      : 'var(--color-surface-raised)',
                    border: `1px solid ${
                      isSelectedQueueItem
                        ? 'color-mix(in srgb, var(--color-primary-600) 65%, var(--color-border))'
                        : isActiveQueueItem
                          ? 'color-mix(in srgb, var(--color-primary-600) 55%, var(--color-border))'
                          : 'var(--color-border)'
                    }`,
                    boxShadow: isSelectedQueueItem
                      ? '0 0 0 2px color-mix(in srgb, var(--color-primary-600) 16%, transparent)'
                      : isActiveQueueItem
                        ? '0 0 0 1px color-mix(in srgb, var(--color-primary-600) 18%, transparent)'
                        : 'none',
                    transition: 'background 160ms ease, border-color 160ms ease, box-shadow 160ms ease',
                  }}
                >
                  <div style={{ display: 'grid', gridTemplateColumns: 'minmax(0, 1fr) auto', gap: 10, alignItems: 'center' }}>
                    <div style={{ display: 'grid', gap: 4, minWidth: 0 }}>
                      <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap', minWidth: 0 }}>
                        {queueBatchMode && (
                          <input
                            type="checkbox"
                            checked={isSelectedQueueItem}
                            aria-label={`${item.customer.display_name || item.customer.name} für Sammelmodus markieren`}
                            onChange={event => toggleQueueSelection(item.customer.id, event.target.checked)}
                            style={{ width: 15, height: 15, accentColor: 'var(--color-primary-600)', cursor: 'pointer' }}
                          />
                        )}
                        <strong style={{ fontSize: 13, minWidth: 0, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{queueLabelNumber}. {item.customer.display_name || item.customer.name}</strong>
                        {isActiveQueueItem && <Badge tone="good">In Arbeit</Badge>}
                        {isSelectedQueueItem && <Badge tone="good">Ausgewählt</Badge>}
                        <Badge tone="warn">{item.summary.urgencyLabel}</Badge>
                        {item.summary.hasDuplicateReview && <Badge tone="warn">{item.summary.duplicateCount.toLocaleString('de-DE')} Dubletten</Badge>}
                        {item.summary.hasShaReview && <Badge tone="warn">Produktversion prüfen</Badge>}
                        {isSimpleQuickShaCandidate(item.customer, item.summary) && <Badge tone="good">Schnell setzen</Badge>}
                        {quickDuplicateCandidate && <Badge tone="good">Vergleich direkt</Badge>}
                      </div>
                      <span style={{ fontSize: 12, color: 'var(--color-text-muted)', overflowWrap: 'anywhere' }}>
                        {item.summary.detailLabel}
                        {item.customer.last_order_date ? ` · letzter Kauf ${fmtDate(item.customer.last_order_date)}` : ''}
                      </span>
                    </div>
                    <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', justifyContent: 'flex-end' }}>
                      {quickDuplicateCandidate && (
                        <button
                          type="button"
                          onClick={() => requestQueueInlineTransition(
                            quickDuplicateEditor?.reviewKey === quickDuplicateCandidate.review_key ? 'Dublettenvergleich schließen' : 'Dublettenvergleich öffnen',
                            () => {
                              if (quickDuplicateEditor?.reviewKey === quickDuplicateCandidate.review_key) {
                                setQuickDuplicateEditor(null)
                                setQueueInlinePendingAction(null)
                                return
                              }
                              openQuickDuplicateEditor(quickDuplicateCandidate, item.customer.id)
                            },
                          )}
                          style={{ display: 'inline-flex', alignItems: 'center', gap: 6, minHeight: 32, padding: '0 10px', borderRadius: 'var(--radius-md)', border: '1px solid var(--color-primary-600)', background: quickDuplicateEditor?.reviewKey === quickDuplicateCandidate.review_key ? 'var(--color-primary-600)' : 'color-mix(in srgb, var(--color-primary-600) 10%, var(--color-surface))', color: quickDuplicateEditor?.reviewKey === quickDuplicateCandidate.review_key ? 'var(--color-cta-fg)' : 'var(--color-primary-600)', fontSize: 12, fontWeight: 700, cursor: 'pointer', whiteSpace: 'nowrap' }}
                        >
                          <Check size={14} /> {quickDuplicateEditor?.reviewKey === quickDuplicateCandidate.review_key ? 'Vergleich offen' : 'Vergleichen'}
                        </button>
                      )}
                      {isSimpleQuickShaCandidate(item.customer, item.summary) && (
                        <button
                          type="button"
                          onClick={() => requestQueueInlineTransition(
                            quickShaEditor?.customerId === item.customer.id ? 'Schnellbearbeitung schließen' : 'Produktversion-Schnellbearbeitung öffnen',
                            () => {
                              if (quickShaEditor?.customerId === item.customer.id) {
                                setQuickShaEditor(null)
                                setQueueInlinePendingAction(null)
                                return
                              }
                              openQuickShaEditor(item.customer)
                            },
                          )}
                          style={{ display: 'inline-flex', alignItems: 'center', gap: 6, minHeight: 32, padding: '0 10px', borderRadius: 'var(--radius-md)', border: '1px solid var(--color-primary-600)', background: quickShaEditor?.customerId === item.customer.id ? 'var(--color-primary-600)' : 'color-mix(in srgb, var(--color-primary-600) 10%, var(--color-surface))', color: quickShaEditor?.customerId === item.customer.id ? 'var(--color-cta-fg)' : 'var(--color-primary-600)', fontSize: 12, fontWeight: 700, cursor: 'pointer', whiteSpace: 'nowrap' }}
                        >
                          <Check size={14} /> {quickShaEditor?.customerId === item.customer.id ? 'Editor offen' : 'Version setzen'}
                        </button>
                      )}
                      <button
                        type="button"
                        onClick={() => requestQueueInlineTransition('Kunden-Flyout öffnen', () => {
                          setActiveQueueCustomerId(item.customer.id)
                          setExpandedId(item.customer.id)
                          setPanelCustomer(item.customer)
                        })}
                        style={{ display: 'inline-flex', alignItems: 'center', gap: 6, minHeight: 32, padding: '0 10px', borderRadius: 'var(--radius-md)', border: '1px solid var(--color-border)', background: 'var(--color-surface)', color: 'var(--color-text-primary)', fontSize: 12, fontWeight: 700, cursor: 'pointer', whiteSpace: 'nowrap' }}
                      >
                        <Eye size={14} /> Öffnen
                      </button>
                    </div>
                  </div>

                  {quickDuplicateCandidate && quickDuplicateEditor?.reviewKey === quickDuplicateCandidate.review_key && duplicateOther && (
                    <div style={{ borderTop: '1px solid var(--color-border)', paddingTop: 10, display: 'grid', gap: 10 }}>
                      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10 }}>
                        {[
                          { label: duplicateCurrentIsPrimary ? 'Hauptkontakt' : 'Aktueller Eintrag', person: item.customer, isPrimary: duplicateCurrentIsPrimary },
                          { label: duplicateCurrentIsPrimary ? 'Mögliche Dublette' : 'Vorgeschlagener Hauptkontakt', person: duplicateOther, isPrimary: !duplicateCurrentIsPrimary },
                        ].map(card => (
                          <div key={`${quickDuplicateCandidate.review_key}-${card.person.id}`} style={{ border: '1px solid var(--color-border)', borderRadius: 'var(--radius-md)', background: 'var(--color-surface)', padding: 10, display: 'grid', gap: 6 }}>
                            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8, flexWrap: 'wrap' }}>
                              <strong style={{ fontSize: 12, color: 'var(--color-text-primary)' }}>{card.label}</strong>
                              <Badge tone={card.isPrimary ? 'good' : 'warn'}>{card.isPrimary ? 'Bleibt führend' : 'Prüfen'}</Badge>
                            </div>
                            <span style={{ fontSize: 13, fontWeight: 700, color: 'var(--color-text-primary)' }}>{card.person.display_name || card.person.name}</span>
                            <span style={{ fontSize: 12, color: 'var(--color-text-secondary)' }}>{card.person.email || '-'}</span>
                            <span style={{ fontSize: 12, color: 'var(--color-text-secondary)' }}>{card.person.phone || '-'}</span>
                            <span style={{ fontSize: 12, color: 'var(--color-text-secondary)' }}>{[card.person.plz, card.person.ort, card.person.land].filter(Boolean).join(' ') || '-'}</span>
                            <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                              <Badge>{STATUS_LABELS[card.person.status]}</Badge>
                              <Badge>{fmtDate(card.person.first_order_date)} bis {fmtDate(card.person.last_order_date)}</Badge>
                              <Badge>{(card.person.order_count || 0).toLocaleString('de-DE')} Käufe</Badge>
                            </div>
                            <span style={{ fontSize: 12, color: 'var(--color-text-muted)' }}>Total {fmtMoney(card.person.revenue_brutto || 0)}</span>
                          </div>
                        ))}
                      </div>

                      <div style={{ display: 'grid', gap: 6 }}>
                        <span style={{ fontSize: 12, color: 'var(--color-text-secondary)' }}>
                          {quickDuplicateCandidate.reason_labels.join(', ')} · Score {quickDuplicateCandidate.confidence}
                        </span>
                        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                          <button
                            type="button"
                            onClick={() => setQuickDuplicateEditor(current => current ? { ...current, action: 'merge' } : current)}
                            style={{ display: 'inline-flex', alignItems: 'center', gap: 6, minHeight: 32, padding: '0 10px', borderRadius: 'var(--radius-md)', border: '1px solid var(--color-primary-600)', background: quickDuplicateEditor.action === 'merge' ? 'var(--color-primary-600)' : 'color-mix(in srgb, var(--color-primary-600) 10%, var(--color-surface))', color: quickDuplicateEditor.action === 'merge' ? 'var(--color-cta-fg)' : 'var(--color-primary-600)', fontSize: 12, fontWeight: 700, cursor: 'pointer' }}
                          >
                            <Check size={14} /> {duplicateCurrentIsPrimary ? 'Zusammenführen' : 'In Hauptkontakt übernehmen'}
                          </button>
                          <button
                            type="button"
                            onClick={() => setQuickDuplicateEditor(current => current ? { ...current, action: 'keep' } : current)}
                            style={{ display: 'inline-flex', alignItems: 'center', gap: 6, minHeight: 32, padding: '0 10px', borderRadius: 'var(--radius-md)', border: '1px solid var(--color-border)', background: quickDuplicateEditor.action === 'keep' ? 'var(--color-text-primary)' : 'var(--color-surface)', color: quickDuplicateEditor.action === 'keep' ? 'var(--color-cta-fg)' : 'var(--color-text-secondary)', fontSize: 12, fontWeight: 700, cursor: 'pointer' }}
                          >
                            <X size={14} /> Getrennt lassen
                          </button>
                        </div>
                        {quickDuplicateEditor.action ? (
                          <label style={{ fontSize: 12, color: 'var(--color-text-muted)' }}>
                            Grund / Notiz
                            <textarea
                              value={quickDuplicateEditor.reason}
                              onChange={event => setQuickDuplicateEditor(current => current ? { ...current, reason: event.target.value } : current)}
                              rows={3}
                              style={{ ...fieldStyle, resize: 'vertical', marginTop: 4 }}
                            />
                          </label>
                        ) : (
                          <span style={{ fontSize: 12, color: 'var(--color-text-muted)' }}>
                            Wähle zuerst, ob die Kontakte zusammengeführt oder getrennt bleiben sollen.
                          </span>
                        )}
                      </div>

                      {queueInlinePendingAction && (
                        <div style={{ border: '1px solid color-mix(in srgb, var(--color-primary-600) 25%, var(--color-border))', borderRadius: 'var(--radius-md)', background: 'color-mix(in srgb, var(--color-primary-600) 7%, var(--color-surface))', padding: 10, display: 'grid', gap: 8 }}>
                          <strong style={{ fontSize: 12, color: 'var(--color-text-primary)' }}>Ungespeicherte Inline-Änderungen</strong>
                          <span style={{ fontSize: 12, color: 'var(--color-text-secondary)' }}>
                            Vor „{queueInlinePendingAction.label}“ gibt es noch nicht gespeicherte Inline-Änderungen.
                          </span>
                          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                            <button
                              type="button"
                              disabled={!canSaveQuickDuplicate(quickDuplicateEditor) || quickDuplicateMutation.isPending}
                              onClick={() => {
                                const followUp = queueInlinePendingAction.proceed
                                saveQuickDuplicate(quickDuplicateCandidate, item.customer.id, { afterSave: followUp })
                              }}
                              style={{ display: 'inline-flex', alignItems: 'center', gap: 6, minHeight: 32, padding: '0 10px', borderRadius: 'var(--radius-md)', border: '1px solid var(--color-primary-600)', background: 'var(--color-primary-600)', color: 'var(--color-cta-fg)', fontSize: 12, fontWeight: 700, cursor: quickDuplicateMutation.isPending ? 'wait' : 'pointer', opacity: canSaveQuickDuplicate(quickDuplicateEditor) ? 1 : 0.56 }}
                            >
                              <Save size={14} /> Speichern und fortfahren
                            </button>
                            <button
                              type="button"
                              disabled={quickDuplicateMutation.isPending}
                              onClick={() => {
                                const followUp = queueInlinePendingAction.proceed
                                setQuickDuplicateEditor(null)
                                setQueueInlinePendingAction(null)
                                followUp()
                              }}
                              style={{ display: 'inline-flex', alignItems: 'center', gap: 6, minHeight: 32, padding: '0 10px', borderRadius: 'var(--radius-md)', border: '1px solid var(--color-border)', background: 'var(--color-surface)', color: 'var(--color-text-primary)', fontSize: 12, fontWeight: 700, cursor: quickDuplicateMutation.isPending ? 'wait' : 'pointer' }}
                            >
                              Ohne Speichern fortfahren
                            </button>
                            <button
                              type="button"
                              disabled={quickDuplicateMutation.isPending}
                              onClick={() => setQueueInlinePendingAction(null)}
                              style={{ display: 'inline-flex', alignItems: 'center', gap: 6, minHeight: 32, padding: '0 10px', borderRadius: 'var(--radius-md)', border: '1px solid var(--color-border)', background: 'var(--color-surface-raised)', color: 'var(--color-text-secondary)', fontSize: 12, fontWeight: 700, cursor: quickDuplicateMutation.isPending ? 'wait' : 'pointer' }}
                            >
                              Abbrechen
                            </button>
                          </div>
                        </div>
                      )}

                      <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
                        <span style={{ fontSize: 12, color: quickDuplicateMutation.isError ? 'var(--color-danger)' : 'var(--color-text-muted)' }}>
                          {quickDuplicateMutation.isError ? 'Dubletten-Entscheidung fehlgeschlagen.' : quickDuplicateDirty ? 'Ungespeicherte Inline-Änderungen.' : ''}
                        </span>
                        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                          <button
                            type="button"
                            onClick={() => requestQueueInlineTransition('Dublettenvergleich schließen', () => {
                              setQuickDuplicateEditor(null)
                              setQueueInlinePendingAction(null)
                            })}
                            disabled={quickDuplicateMutation.isPending}
                            style={{ display: 'inline-flex', alignItems: 'center', gap: 6, minHeight: 32, padding: '0 10px', borderRadius: 'var(--radius-md)', border: '1px solid var(--color-border)', background: 'var(--color-surface)', color: 'var(--color-text-secondary)', fontSize: 12, fontWeight: 700, cursor: quickDuplicateMutation.isPending ? 'wait' : 'pointer' }}
                          >
                            <X size={14} /> Schließen
                          </button>
                          <button
                            type="button"
                            onClick={() => saveQuickDuplicate(quickDuplicateCandidate, item.customer.id)}
                            disabled={!canSaveQuickDuplicate(quickDuplicateEditor) || quickDuplicateMutation.isPending}
                            style={{ display: 'inline-flex', alignItems: 'center', gap: 6, minHeight: 32, padding: '0 10px', borderRadius: 'var(--radius-md)', border: '1px solid var(--color-primary-600)', background: 'var(--color-primary-600)', color: 'var(--color-cta-fg)', fontSize: 12, fontWeight: 700, cursor: quickDuplicateMutation.isPending ? 'wait' : 'pointer', opacity: canSaveQuickDuplicate(quickDuplicateEditor) ? 1 : 0.56 }}
                          >
                            <Save size={14} />
                            {duplicateReviewConfirmLabel({
                              action: quickDuplicateEditor.action ?? 'keep',
                              currentIsPrimary: Boolean(duplicateCurrentIsPrimary),
                              autoAdvanceReview: false,
                              hasNext: false,
                            })}
                          </button>
                        </div>
                      </div>
                    </div>
                  )}

                  {quickShaEditor?.customerId === item.customer.id && (
                    <div style={{ borderTop: '1px solid var(--color-border)', paddingTop: 10, display: 'grid', gap: 10 }}>
                      <div style={{ display: 'grid', gridTemplateColumns: 'minmax(180px, 220px) minmax(0, 1fr)', gap: 10, alignItems: 'end' }}>
                        <label style={{ fontSize: 12, color: 'var(--color-text-muted)' }}>
                          Produktversion
                          <select
                            value={quickShaEditor.value}
                            onChange={event => setQuickShaEditor(current => current ? { ...current, value: event.target.value } : current)}
                            style={{ ...fieldStyle, marginTop: 4 }}
                          >
                            <option value="">Bitte wählen</option>
                            {SHA_FILTERS.map(version => <option key={version} value={version}>{version}</option>)}
                          </select>
                        </label>
                        <div style={{ display: 'grid', gap: 4 }}>
                          <span style={{ fontSize: 12, color: 'var(--color-text-secondary)' }}>
                            Trage die bestätigte Version direkt hier nach. Der Prüffall verschwindet nach dem Speichern aus der offenen Produktversion-Queue.
                          </span>
                          <span style={{ fontSize: 12, color: 'var(--color-text-muted)' }}>
                            {shortProducts(item.customer.products)}
                          </span>
                        </div>
                      </div>

                      {queueInlinePendingAction && (
                        <div style={{ border: '1px solid color-mix(in srgb, var(--color-primary-600) 25%, var(--color-border))', borderRadius: 'var(--radius-md)', background: 'color-mix(in srgb, var(--color-primary-600) 7%, var(--color-surface))', padding: 10, display: 'grid', gap: 8 }}>
                          <strong style={{ fontSize: 12, color: 'var(--color-text-primary)' }}>Ungespeicherte Inline-Änderungen</strong>
                          <span style={{ fontSize: 12, color: 'var(--color-text-secondary)' }}>
                            Vor „{queueInlinePendingAction.label}“ gibt es noch nicht gespeicherte Inline-Änderungen.
                          </span>
                          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                            <button
                              type="button"
                              disabled={!canSaveQuickSha(quickShaEditor.initialValue, quickShaEditor.value) || quickShaMutation.isPending}
                              onClick={() => {
                                const followUp = queueInlinePendingAction.proceed
                                saveQuickSha({ afterSave: followUp })
                              }}
                              style={{ display: 'inline-flex', alignItems: 'center', gap: 6, minHeight: 32, padding: '0 10px', borderRadius: 'var(--radius-md)', border: '1px solid var(--color-primary-600)', background: 'var(--color-primary-600)', color: 'var(--color-cta-fg)', fontSize: 12, fontWeight: 700, cursor: quickShaMutation.isPending ? 'wait' : 'pointer', opacity: canSaveQuickSha(quickShaEditor.initialValue, quickShaEditor.value) ? 1 : 0.56 }}
                            >
                              <Save size={14} /> Speichern und fortfahren
                            </button>
                            <button
                              type="button"
                              disabled={quickShaMutation.isPending}
                              onClick={() => {
                                const followUp = queueInlinePendingAction.proceed
                                setQuickShaEditor(null)
                                setQueueInlinePendingAction(null)
                                followUp()
                              }}
                              style={{ display: 'inline-flex', alignItems: 'center', gap: 6, minHeight: 32, padding: '0 10px', borderRadius: 'var(--radius-md)', border: '1px solid var(--color-border)', background: 'var(--color-surface)', color: 'var(--color-text-primary)', fontSize: 12, fontWeight: 700, cursor: quickShaMutation.isPending ? 'wait' : 'pointer' }}
                            >
                              Ohne Speichern fortfahren
                            </button>
                            <button
                              type="button"
                              disabled={quickShaMutation.isPending}
                              onClick={() => setQueueInlinePendingAction(null)}
                              style={{ display: 'inline-flex', alignItems: 'center', gap: 6, minHeight: 32, padding: '0 10px', borderRadius: 'var(--radius-md)', border: '1px solid var(--color-border)', background: 'var(--color-surface-raised)', color: 'var(--color-text-secondary)', fontSize: 12, fontWeight: 700, cursor: quickShaMutation.isPending ? 'wait' : 'pointer' }}
                            >
                              Abbrechen
                            </button>
                          </div>
                        </div>
                      )}

                      <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
                        <span style={{ fontSize: 12, color: quickShaMutation.isError ? 'var(--color-danger)' : 'var(--color-text-muted)' }}>
                          {quickShaMutation.isError ? 'Produktversion-Speichern fehlgeschlagen.' : quickShaIsDirty ? 'Ungespeicherte Inline-Änderungen.' : ''}
                        </span>
                        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                          <button
                            type="button"
                            onClick={() => requestQueueInlineTransition('Schnellbearbeitung schließen', () => {
                              setQuickShaEditor(null)
                              setQueueInlinePendingAction(null)
                            })}
                            disabled={quickShaMutation.isPending}
                            style={{ display: 'inline-flex', alignItems: 'center', gap: 6, minHeight: 32, padding: '0 10px', borderRadius: 'var(--radius-md)', border: '1px solid var(--color-border)', background: 'var(--color-surface)', color: 'var(--color-text-secondary)', fontSize: 12, fontWeight: 700, cursor: quickShaMutation.isPending ? 'wait' : 'pointer' }}
                          >
                            <X size={14} /> Schließen
                          </button>
                          <button
                            type="button"
                            onClick={() => saveQuickSha()}
                            disabled={!canSaveQuickSha(quickShaEditor.initialValue, quickShaEditor.value) || quickShaMutation.isPending}
                            style={{ display: 'inline-flex', alignItems: 'center', gap: 6, minHeight: 32, padding: '0 10px', borderRadius: 'var(--radius-md)', border: '1px solid var(--color-primary-600)', background: 'var(--color-primary-600)', color: 'var(--color-cta-fg)', fontSize: 12, fontWeight: 700, cursor: quickShaMutation.isPending ? 'wait' : 'pointer', opacity: canSaveQuickSha(quickShaEditor.initialValue, quickShaEditor.value) ? 1 : 0.56 }}
                          >
                            <Save size={14} /> Jetzt speichern
                          </button>
                        </div>
                      </div>
                    </div>
                  )}
                </div>
              )
            })}
            {reviewQueue.length === 0 && (
              <div style={{ padding: '10px 12px', borderRadius: 'var(--radius-md)', background: 'var(--color-surface-raised)', border: '1px solid var(--color-border)', fontSize: 12, color: 'var(--color-text-muted)' }}>
                Aktuell gibt es im gewählten Filter keine offenen Prüffälle mehr.
              </div>
            )}
            {reviewQueue.length > 5 && (
              <span style={{ fontSize: 12, color: 'var(--color-text-muted)' }}>
                {activeQueueIndex >= 5
                  ? `Der aktive Prüffall bleibt sichtbar. Zusätzlich stehen ${Math.max(reviewQueue.length - visibleReviewQueue.length, 0).toLocaleString('de-DE')} weitere Fälle direkt in der Tabelle bereit.`
                  : `Weitere ${Math.max(reviewQueue.length - visibleReviewQueue.length, 0).toLocaleString('de-DE')} Prüffälle stehen direkt in der Tabelle bereit.`}
              </span>
            )}
          </div>
        </div>
      )}

      {isLoading ? (
        <div className="rounded-[var(--radius-card)] overflow-hidden" style={{ border: '1px solid var(--color-border)', flex: '1 1 auto', minHeight: 0 }}>
          {[...Array(8)].map((_, i) => (
            <div key={i} style={{ height: 52, borderBottom: '1px solid var(--color-border)', background: i % 2 === 0 ? 'var(--color-surface)' : 'var(--color-surface-raised)' }} />
          ))}
        </div>
      ) : filteredRows.length === 0 ? (
        <div className="rounded-[var(--radius-card)] px-4 py-8 text-center text-sm" style={{ border: '1px solid var(--color-border)', color: 'var(--color-text-muted)', flex: '1 1 auto', display: 'grid', placeItems: 'center' }}>
          Keine Kunden{search ? ` für "${search}"` : ''} mit diesen Filtern gefunden.
        </div>
      ) : (
        <div className="rounded-[var(--radius-card)] overflow-hidden" style={{ border: '1px solid var(--color-border)', flex: '1 1 auto', minHeight: 0, display: 'flex', flexDirection: 'column' }}>
          <div style={{ display: 'grid', gridTemplateColumns: tableGridColumns, background: 'var(--color-surface-raised)', borderBottom: '1px solid var(--color-border)' }}>
            {header.map((col, i) => (
              <div key={`${col.label}-${i}`} style={{ padding: '9px 10px' }}>
                {i === 0 ? (
                  <input
                    type="checkbox"
                    checked={selectionMode}
                    aria-label="Alle angezeigten Kunden markieren"
                    title={selectionMode ? 'Auswahl aufheben' : 'Alle angezeigten Kunden markieren'}
                    onChange={event => toggleAllDisplayed(event.target.checked)}
                    style={{ width: 15, height: 15, accentColor: 'var(--color-primary-600)', cursor: 'pointer' }}
                  />
                ) : 'key' in col && col.key ? (
                  <SortButton label={col.label} sortKey={col.key} activeKey={sortKey} direction={direction} onSort={onSort} align={col.align} />
                ) : (
                  <span style={{ fontSize: 11, fontWeight: 600, color: 'var(--color-text-muted)', textTransform: 'uppercase', letterSpacing: '0.04em' }}>{col.label}</span>
                )}
              </div>
            ))}
          </div>
          <div ref={tableScrollRef} style={{ flex: '1 1 auto', minHeight: 0, overflow: 'auto', contain: 'strict' }}>
            <div style={{ height: rowVirtualizer.getTotalSize(), position: 'relative', width: '100%' }}>
              {virtualRows.map(virtualRow => {
                const customer = displayedRows[virtualRow.index]
                if (!customer) return null
                return (
                  <div
                    key={customer.id}
                    data-index={virtualRow.index}
                    ref={rowVirtualizer.measureElement}
                    style={{
                      position: 'absolute',
                      top: 0,
                      left: 0,
                      width: '100%',
                      transform: `translateY(${virtualRow.start}px)`,
                    }}
                  >
                    <CustomerRowView
                      customer={customer}
                      odd={virtualRow.index % 2 !== 0}
                      expanded={expandedId === customer.id}
                      onToggle={() => setExpandedId(prev => prev === customer.id ? null : customer.id)}
                      onOpenPanel={() => setPanelCustomer(customer)}
                      selectionMode={selectionMode}
                      selected={selectedIds.has(customer.id)}
                      onSelect={checked => toggleCustomerSelection(customer.id, checked)}
                      reviewSummary={reviewSummaries.get(customer.id)}
                    />
                  </div>
                )
              })}
            </div>
          </div>
        </div>
      )}

      <CustomerSidePanel
        customer={panelCustomer}
        duplicateCandidates={panelCustomer ? (duplicateCandidatesByCustomer.get(panelCustomer.id) ?? []) : []}
        reviewNavigation={panelReviewNavigation}
        onClose={() => setPanelCustomer(null)}
        onSaved={handlePanelSaved}
      />
      <NewCustomerDialog
        open={newCustomerOpen}
        onClose={() => setNewCustomerOpen(false)}
        onCreated={customer => {
          queryClient.invalidateQueries({ queryKey: ['customers'] })
          setPanelCustomer(customer)
        }}
      />
      <Toast toast={toast} onDismiss={() => setToast(null)} />
    </div>
  )
}

export default function RevenuePage() {
  const [searchParams] = useSearchParams()
  const tabParam = searchParams.get('tab')
  const tab: MainTab = tabParam === 'rechnungen' || (tabParam === 'kundenansicht' && !isDemo) ? tabParam : 'kunden'

  return (
    <PageContainer title="">
      <div role="tabpanel" id="tabpanel-kunden" aria-labelledby="tab-kunden" hidden={tab !== 'kunden'}>
        {tab === 'kunden' && <KundenstammTab />}
      </div>
      <div role="tabpanel" id="tabpanel-rechnungen" aria-labelledby="tab-rechnungen" hidden={tab !== 'rechnungen'}>
        {tab === 'rechnungen' && <InvoiceList />}
      </div>
      <div role="tabpanel" id="tabpanel-kundenansicht" aria-labelledby="tab-kundenansicht" hidden={tab !== 'kundenansicht'}>
        {tab === 'kundenansicht' && <Kundenansicht />}
      </div>
    </PageContainer>
  )
}
