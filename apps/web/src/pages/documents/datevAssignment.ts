import { csvField, csvNumberField } from '@/lib/csv'
import { buildXlsx, type XlsxCell } from './xlsxWorkbook'

export type DatevAssignmentStatus =
  | 'zuordnen'
  | 'beleg_da'
  | 'pruefen'
  | 'fehlt'
  | 'bestaetigt'
  | 'erledigt'
  | 'gebucht'
  | 'privat'
  | 'einnahme'
  | 'intern'

export type DatevAssignmentView = 'offen' | 'erledigt' | 'keinbeleg' | 'alle'
export type DatevAssignmentPaymentSource = 'paypal' | 'kreditkarte' | 'stripe'
export type DatevAssignmentFileRole = 'bank' | 'receipts'
export type DatevAssignmentWorklistFocus = 'all' | 'matched' | 'review' | 'missing' | 'amount_delta'
export type DatevAssignmentExportScope = 'visible' | 'all'
export type DatevAssignmentWorklistSortKey =
  | 'bank_row_no'
  | 'booking_date'
  | 'provider_name'
  | 'bank_amount'
  | 'receipt_amount'
  | 'amount_delta'
  | 'datev_search_term'
  | 'confidence'
  | 'status'
export type DatevAssignmentSortDirection = 'asc' | 'desc'

export interface DatevAssignmentStatusDefinition {
  id: DatevAssignmentStatus
  label: string
  view: Exclude<DatevAssignmentView, 'alle'>
  userMeaning: string
}

export interface DatevAssignmentWorklistItem {
  bank_row_key: string
  bank_row_no: number
  booking_date: string | null
  bank_amount: number | null
  counterparty: string
  purpose: string
  status: DatevAssignmentStatus
  confidence: number
  provider_name: string
  datev_search_term: string
  receipt_row_no: number | null
  receipt_amount: number | null
  amount_delta: number | null
  reasons: string[]
  note: string
  run_id?: string
  feedback_status?: string | null
  corrected_invoice_number?: string | null
  feedback_note?: string | null
  feedback_updated_at?: string | null
}

const STATUS_PRIORITY_CLUSTER: DatevAssignmentStatus[] = [
  'fehlt', 'pruefen', 'zuordnen', 'beleg_da',
  'bestaetigt', 'intern', 'einnahme', 'privat', 'erledigt', 'gebucht',
]

function normalizeVendor(name: string): string {
  return name
    .toLowerCase()
    .replace(/\.(com|de|org|net|io|co\.uk)\b/g, '')
    .replace(/\b(gmbh\s*(&|und|\+)?\s*co\.?\s*(ohg|kg)?|ohg|kg|ag|se|inc\.?|llc|ltd\.?|s\.a\.?|b\.v\.?|plc|corp\.?|germany|deutschland|europe|international)\b/g, '')
    .replace(/[^a-z0-9äöüß]/g, '')
    .trim()
}

function vendorSimilarity(a: string, b: string): number {
  const na = normalizeVendor(a)
  const nb = normalizeVendor(b)
  if (!na && !nb) return 1
  if (!na || !nb) return 0
  if (na === nb) return 1
  if (na.length >= 2 && nb.length >= 2 && (na.includes(nb) || nb.includes(na))) return 0.9

  const ba = new Set<string>()
  const bb = new Set<string>()
  for (let i = 0; i < na.length - 1; i++) ba.add(na.slice(i, i + 2))
  for (let i = 0; i < nb.length - 1; i++) bb.add(nb.slice(i, i + 2))
  let inter = 0
  ba.forEach((bigram) => {
    if (bb.has(bigram)) inter++
  })
  const union = ba.size + bb.size - inter
  return union > 0 ? inter / union : 0
}

export interface DatevAssignmentVendorCluster {
  vendor: string
  items: DatevAssignmentWorklistItem[]
  summe: number
  worstStatus: DatevAssignmentStatus
}

export function clusterByVendor(items: DatevAssignmentWorklistItem[]): DatevAssignmentVendorCluster[] {
  type IndexedItem = {
    item: DatevAssignmentWorklistItem
    index: number
  }
  const itemsByLabel = new Map<string, IndexedItem[]>()

  items.forEach((item, index) => {
    const rawName = item.provider_name || item.counterparty || '(unbekannt)'
    const itemList = itemsByLabel.get(rawName) ?? []
    itemList.push({ item, index })
    itemsByLabel.set(rawName, itemList)
  })

  const labels = [...itemsByLabel.keys()].sort((left, right) => (
    normalizeVendor(left).localeCompare(normalizeVendor(right), 'de') || left.localeCompare(right, 'de')
  ))
  const parent = new Map(labels.map((label) => [label, label]))

  function find(label: string): string {
    const current = parent.get(label) ?? label
    if (current === label) return current
    const root = find(current)
    parent.set(label, root)
    return root
  }

  function union(left: string, right: string): void {
    const leftRoot = find(left)
    const rightRoot = find(right)
    if (leftRoot !== rightRoot) parent.set(rightRoot, leftRoot)
  }

  for (let left = 0; left < labels.length; left++) {
    for (let right = left + 1; right < labels.length; right++) {
      if (vendorSimilarity(labels[left], labels[right]) >= 0.65) union(labels[left], labels[right])
    }
  }

  const groups = new Map<string, string[]>()
  for (const label of labels) {
    const root = find(label)
    const groupLabels = groups.get(root) ?? []
    groupLabels.push(label)
    groups.set(root, groupLabels)
  }

  return [...groups.values()].map((groupLabels) => {
    const indexedItems = groupLabels
      .flatMap((label) => itemsByLabel.get(label) ?? [])
      .sort((left, right) => left.index - right.index)
    const itemList = indexedItems.map(({ item }) => item)
    const labelCounts = new Map(groupLabels.map((label) => [label, itemsByLabel.get(label)?.length ?? 0]))
    const vendor = [...labelCounts.entries()]
      .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))[0][0]
    const statuses = new Set(itemList.map((item) => item.status))
    const worstStatus = STATUS_PRIORITY_CLUSTER.find((status) => statuses.has(status)) ?? itemList[0].status
    const summe = itemList.reduce((sum, item) => sum + (item.bank_amount ?? 0), 0)
    return { vendor, items: itemList, summe, worstStatus }
  }).sort((left, right) => (
    (items.findIndex((item) => left.items.includes(item)) - items.findIndex((item) => right.items.includes(item)))
    || left.vendor.localeCompare(right.vendor, 'de')
  ))
}

export interface DatevAssignmentWorklistFilters {
  view: DatevAssignmentView
  status: DatevAssignmentStatus | 'all'
  query: string
  focus: DatevAssignmentWorklistFocus
  paymentSource: DatevAssignmentPaymentSource | 'all'
  sortKey: DatevAssignmentWorklistSortKey
  sortDirection: DatevAssignmentSortDirection
}

export interface DatevAssignmentExportMeta {
  year: number
  scope: DatevAssignmentExportScope
  scopeLabel: string
  runTitle?: string | null
  generatedAt?: string
}

interface DatevAssignmentExportRow {
  importlauf: string
  exportumfang: string
  bankzeile: number
  statusId: DatevAssignmentStatus
  status: string
  buchungsdatum: string
  anbieter: string
  verwendungszweck: string
  bankbetrag: number | null
  rechnungsbetrag: number | null
  delta: number | null
  datevSuchbegriff: string
  belegzeile: string
  confidence: number
  nutzerfeedback: string
  korrigierteBelegnummer: string
  feedbackNotiz: string
  hinweise: string
  bankRowKey: string
}

export const DATEV_ASSIGNMENT_STATUSES: DatevAssignmentStatusDefinition[] = [
  {
    id: 'zuordnen',
    label: 'Zuordnen',
    view: 'offen',
    userMeaning: 'Beleg ist eindeutig genug, um ihn in DATEV manuell zuzuordnen.',
  },
  {
    id: 'beleg_da',
    label: 'Beleg da · prüfen',
    view: 'offen',
    userMeaning: 'Belegkandidat existiert, muss aber fachlich geprüft werden.',
  },
  {
    id: 'pruefen',
    label: 'Prüfen',
    view: 'offen',
    userMeaning: 'Mehrere Hinweise passen oder Daten sind nicht eindeutig.',
  },
  {
    id: 'fehlt',
    label: 'Fehlt',
    view: 'offen',
    userMeaning: 'Kein passender Beleg im DATEV-Belegexport gefunden.',
  },
  {
    id: 'bestaetigt',
    label: 'Bestätigt',
    view: 'offen',
    userMeaning: 'Nutzerfeedback liegt vor, DATEV-Status ist aber noch nicht erledigt.',
  },
  {
    id: 'erledigt',
    label: 'Erledigt',
    view: 'erledigt',
    userMeaning: 'In DATEV geprüft oder als abgearbeitet importiert.',
  },
  {
    id: 'gebucht',
    label: 'Gebucht',
    view: 'erledigt',
    userMeaning: 'Bereits gebucht oder in der Kanzlei-Arbeitsliste erledigt markiert.',
  },
  {
    id: 'privat',
    label: 'Privat',
    view: 'keinbeleg',
    userMeaning: 'Privat klassifizierter Vorgang ohne Belegzuordnung.',
  },
  {
    id: 'einnahme',
    label: 'Einnahme',
    view: 'keinbeleg',
    userMeaning: 'Einnahme oder Zahlungseingang, kein Eingangsbeleg nötig.',
  },
  {
    id: 'intern',
    label: 'Intern',
    view: 'keinbeleg',
    userMeaning: 'Transfer, Storno, Gebührenhinweis oder interner Vorgang.',
  },
]

export const DATEV_ASSIGNMENT_VIEWS: Record<DatevAssignmentView, { label: string; statusIds: DatevAssignmentStatus[] | null }> = {
  offen: {
    label: 'Offen',
    statusIds: ['zuordnen', 'beleg_da', 'pruefen', 'fehlt', 'bestaetigt'],
  },
  erledigt: {
    label: 'Erledigt',
    statusIds: ['erledigt', 'gebucht'],
  },
  keinbeleg: {
    label: 'Kein Beleg nötig',
    statusIds: ['privat', 'einnahme', 'intern'],
  },
  alle: {
    label: 'Alle',
    statusIds: null,
  },
}

// Status, die keine Arbeit mehr erfordern: die Vereinigung der Views "Erledigt" und
// "Kein Beleg noetig". Abgeleitet statt kopiert, damit keine zweite Status-Wahrheit entsteht.
// Ein neu eingefuehrter, nirgends einsortierter Status gilt bewusst als offen (sicherer Default).
const DATEV_ASSIGNMENT_DONE_STATUSES: ReadonlySet<DatevAssignmentStatus> = new Set([
  ...(DATEV_ASSIGNMENT_VIEWS.erledigt.statusIds ?? []),
  ...(DATEV_ASSIGNMENT_VIEWS.keinbeleg.statusIds ?? []),
])

// Eine Position gilt als abgearbeitet, wenn ihr Status keine Arbeit mehr verlangt - unabhaengig
// davon, ob sie jemand zusaetzlich per Checkbox abgehakt hat (`doneState`, localStorage).
export function isDatevAssignmentStatusDone(status: DatevAssignmentStatus): boolean {
  return DATEV_ASSIGNMENT_DONE_STATUSES.has(status)
}

export const DATEV_ASSIGNMENT_PAYMENT_SOURCE_LABELS: Record<DatevAssignmentPaymentSource | 'all', string> = {
  all: 'Alle Zahlungsquellen',
  paypal: 'PayPal',
  kreditkarte: 'Kreditkarte',
  stripe: 'Stripe',
}

// Leitet die Zahlungsquelle aus der Gegenpartei/dem Verwendungszweck ab. Einzige Wahrheit fuer
// Tag-Anzeige und Zahlungsquellen-Filter.
export function datevPaymentTag(item: DatevAssignmentWorklistItem): DatevAssignmentPaymentSource | null {
  const cp = (item.counterparty || '').toLowerCase()
  if (/paypal/i.test(cp)) return 'paypal'
  if (/stripe/i.test(cp)) return 'stripe'
  if (/abrechnung karte/i.test(cp) || /^sp\s+/i.test(item.purpose || '')) return 'kreditkarte'
  return null
}

export const DATEV_ASSIGNMENT_WORKLIST_FOCUS_LABELS: Record<DatevAssignmentWorklistFocus, string> = {
  all: 'Alle Treffer',
  matched: 'Vorschläge',
  review: 'Prüffälle',
  missing: 'Fehlende Belege',
  amount_delta: 'Betragsabweichung',
}

export const DATEV_ASSIGNMENT_EXPORT_COLUMNS = [
  'Importlauf',
  'Exportumfang',
  'Bankzeile',
  'Status',
  'Buchungsdatum',
  'Anbieter / Gegenpartei',
  'Verwendungszweck',
  'Bankbetrag',
  'Rechnungsbetrag',
  'Delta',
  'DATEV-Suchbegriff',
  'Belegzeile',
  'Confidence (%)',
  'Nutzerfeedback',
  'Korrigierte Belegnummer',
  'Feedback-Notiz',
  'Hinweise',
  'Bank-Row-Key',
]

const DATEV_ASSIGNMENT_CLIPBOARD_COLUMNS = [
  'Zeile',
  'Status',
  'DATEV-Suchbegriff',
  'Buchungsdatum',
  'Anbieter',
  'Bankbetrag',
  'Rechnungsbetrag',
  'Delta',
  'Hinweis',
]

function clipboardCell(value: string | number | null | undefined): string {
  if (value === null || value === undefined) return ''
  return String(value).replace(/\s+/g, ' ').trim()
}

function clipboardAmount(value: number | null | undefined): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return ''
  return value.toLocaleString('de-DE', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}

function parseIsoDate(value: string | null | undefined): Date | string {
  if (!value) return ''
  const match = value.match(/^(\d{4})-(\d{2})-(\d{2})$/)
  if (!match) return value
  const year = Number(match[1])
  const month = Number(match[2])
  const day = Number(match[3])
  const date = new Date(Date.UTC(year, month - 1, day))
  if (date.getUTCFullYear() !== year || date.getUTCMonth() !== month - 1 || date.getUTCDate() !== day) {
    return value
  }
  return date
}

function amountCsvField(value: number | null | undefined): string {
  return typeof value === 'number' && Number.isFinite(value) ? csvNumberField(value) : csvField('')
}

function c(value: XlsxCell['value'], style = 6): XlsxCell {
  return { value, style }
}

function amountCell(value: number | null | undefined): XlsxCell {
  return typeof value === 'number' && Number.isFinite(value) ? c(value, 5) : c('')
}

function statusStyle(status: DatevAssignmentStatus): number {
  if (status === 'zuordnen' || status === 'beleg_da' || status === 'bestaetigt' || status === 'erledigt' || status === 'gebucht') return 7
  if (status === 'fehlt' || status === 'pruefen') return 8
  return 6
}

function statusLabel(status: DatevAssignmentStatus): string {
  return DATEV_ASSIGNMENT_STATUSES.find((definition) => definition.id === status)?.label ?? status
}

function exportPeriodLabel(items: DatevAssignmentWorklistItem[]): string {
  const dates = items
    .map((item) => item.booking_date)
    .filter((value): value is string => Boolean(value))
    .sort()
  if (dates.length === 0) return ''
  const first = dates[0]
  const last = dates[dates.length - 1]
  return first === last ? first : `${first} bis ${last}`
}

function exportSummary(items: DatevAssignmentWorklistItem[]) {
  return {
    total: items.length,
    sumBank: items.reduce((sum, item) => sum + (typeof item.bank_amount === 'number' ? item.bank_amount : 0), 0),
    sumReceipts: items.reduce((sum, item) => sum + (typeof item.receipt_amount === 'number' ? item.receipt_amount : 0), 0),
    matched: items.filter((item) => item.status === 'zuordnen' || item.status === 'beleg_da').length,
    review: items.filter((item) => item.status === 'pruefen').length,
    missing: items.filter((item) => item.status === 'fehlt').length,
    noReceiptNeeded: items.filter((item) => item.status === 'privat' || item.status === 'einnahme' || item.status === 'intern').length,
    feedback: items.filter((item) => Boolean(item.feedback_status)).length,
  }
}

function toExportRows(items: DatevAssignmentWorklistItem[], meta: DatevAssignmentExportMeta): DatevAssignmentExportRow[] {
  const runTitle = meta.runTitle || `DATEV-Zuordnung ${meta.year}`
  return items.map((item) => ({
    importlauf: runTitle,
    exportumfang: meta.scopeLabel,
    bankzeile: item.bank_row_no,
    statusId: item.status,
    status: statusLabel(item.status),
    buchungsdatum: item.booking_date ?? '',
    anbieter: item.provider_name || item.counterparty || '',
    verwendungszweck: item.purpose,
    bankbetrag: item.bank_amount,
    rechnungsbetrag: item.receipt_amount,
    delta: item.amount_delta,
    datevSuchbegriff: item.datev_search_term,
    belegzeile: item.receipt_row_no ? String(item.receipt_row_no) : '',
    confidence: item.confidence,
    nutzerfeedback: item.feedback_status ?? '',
    korrigierteBelegnummer: item.corrected_invoice_number ?? '',
    feedbackNotiz: item.feedback_note ?? '',
    hinweise: [item.note, ...item.reasons].filter(Boolean).join(' | '),
    bankRowKey: item.bank_row_key,
  }))
}

export function datevAssignmentExportFilename(
  year: number,
  scope: DatevAssignmentExportScope,
  extension: 'csv' | 'xlsx',
): string {
  return `FYNESTRA_DATEV_Zuordnung_${year}_${scope}.${extension}`
}

export function classifyDatevAssignmentFile(filename: string, sampleText: string): DatevAssignmentFileRole | null {
  const sample = sampleText.slice(0, 1000).toLowerCase()
  const name = filename.toLowerCase()

  if (sample.includes('buchungsdatum')) return 'bank'
  if (sample.includes('kontoumsatz') || sample.includes('verwendungszweck')) return 'bank'
  if (sample.includes('belegdatum') || sample.includes('rechnungsbetrag') || sample.includes('belegtyp')) return 'receipts'
  if (sample.includes('geschäftspartner') && sample.includes('beleg')) return 'receipts'

  if (name.includes('kontobeweg') || name.includes('kontoumsa') || name.includes('bank')) return 'bank'
  if (name.includes('beleg') || name.includes('receipt') || name.includes('rechnung')) return 'receipts'

  return null
}

export function statusDefinitionsForView(view: DatevAssignmentView): DatevAssignmentStatusDefinition[] {
  const statusIds = DATEV_ASSIGNMENT_VIEWS[view].statusIds
  if (!statusIds) return DATEV_ASSIGNMENT_STATUSES
  return DATEV_ASSIGNMENT_STATUSES.filter((status) => statusIds.includes(status.id))
}

export function countStatuses(statuses: DatevAssignmentStatus[]): Record<DatevAssignmentStatus, number> {
  const counts = Object.fromEntries(DATEV_ASSIGNMENT_STATUSES.map((status) => [status.id, 0])) as Record<DatevAssignmentStatus, number>
  for (const status of statuses) counts[status] += 1
  return counts
}

function normalizedSearchText(value: string): string {
  return value
    .normalize('NFKD')
    .replace(/\p{Diacritic}/gu, '')
    .toLowerCase()
}

function itemSearchHaystack(item: DatevAssignmentWorklistItem): string {
  return normalizedSearchText([
    item.provider_name,
    item.counterparty,
    item.purpose,
    item.datev_search_term,
    item.note,
    item.reasons.join(' '),
    String(item.bank_row_no),
    item.receipt_row_no ? String(item.receipt_row_no) : '',
  ].join(' '))
}

function matchesWorklistFocus(item: DatevAssignmentWorklistItem, focus: DatevAssignmentWorklistFocus): boolean {
  if (focus === 'all') return true
  if (focus === 'matched') return item.status === 'zuordnen' || item.status === 'beleg_da'
  if (focus === 'review') return item.status === 'pruefen'
  if (focus === 'missing') return item.status === 'fehlt'
  return typeof item.amount_delta === 'number' && Math.abs(item.amount_delta) > 0.01
}

function sortValue(item: DatevAssignmentWorklistItem, key: DatevAssignmentWorklistSortKey): string | number {
  if (key === 'booking_date') return item.booking_date || ''
  if (key === 'provider_name') return item.provider_name || item.counterparty || ''
  if (key === 'bank_amount') return item.bank_amount ?? Number.NEGATIVE_INFINITY
  if (key === 'receipt_amount') return item.receipt_amount ?? Number.NEGATIVE_INFINITY
  if (key === 'amount_delta') return item.amount_delta ?? Number.NEGATIVE_INFINITY
  if (key === 'datev_search_term') return item.datev_search_term || ''
  if (key === 'confidence') return item.confidence
  if (key === 'status') return item.status
  return item.bank_row_no
}

export function datevAssignmentWorklistItems(
  items: DatevAssignmentWorklistItem[],
  filters: DatevAssignmentWorklistFilters,
): DatevAssignmentWorklistItem[] {
  const statusIds = DATEV_ASSIGNMENT_VIEWS[filters.view].statusIds
  const queryTerms = normalizedSearchText(filters.query)
    .split(/\s+/)
    .map((term) => term.trim())
    .filter(Boolean)

  const filtered = items.filter((item) => {
    if (statusIds && !statusIds.includes(item.status)) return false
    if (filters.status !== 'all' && item.status !== filters.status) return false
    if (!matchesWorklistFocus(item, filters.focus)) return false
    if (filters.paymentSource !== 'all' && datevPaymentTag(item) !== filters.paymentSource) return false
    if (queryTerms.length > 0) {
      const haystack = itemSearchHaystack(item)
      if (!queryTerms.every((term) => haystack.includes(term))) return false
    }
    return true
  })

  const direction = filters.sortDirection === 'asc' ? 1 : -1
  return [...filtered].sort((left, right) => {
    const leftValue = sortValue(left, filters.sortKey)
    const rightValue = sortValue(right, filters.sortKey)
    if (typeof leftValue === 'number' && typeof rightValue === 'number') {
      if (leftValue !== rightValue) return (leftValue - rightValue) * direction
    } else {
      const compared = String(leftValue).localeCompare(String(rightValue), 'de')
      if (compared !== 0) return compared * direction
    }
    return (left.bank_row_no - right.bank_row_no) || left.bank_row_key.localeCompare(right.bank_row_key)
  })
}

export function datevAssignmentExportPurpose(): string {
  return 'Arbeitsliste für manuelle DATEV-Belegzuordnung, kein DATEV-Buchungsstapel und keine Steuererklärung.'
}

export function buildDatevAssignmentItemClipboardText(item: DatevAssignmentWorklistItem): string {
  return [
    'DATEV-Zuordnung Arbeitsposition',
    datevAssignmentExportPurpose(),
    '',
    `Zeile: ${item.bank_row_no}`,
    `Status: ${item.status}`,
    `DATEV-Suchbegriff: ${item.datev_search_term || '-'}`,
    `Buchungsdatum: ${item.booking_date || '-'}`,
    `Anbieter: ${item.provider_name || item.counterparty || '-'}`,
    `Bankbetrag: ${clipboardAmount(item.bank_amount) || '-'}`,
    `Rechnungsbetrag: ${clipboardAmount(item.receipt_amount) || '-'}`,
    `Delta: ${clipboardAmount(item.amount_delta) || '-'}`,
    `Hinweis: ${item.note || '-'}`,
  ].join('\n')
}

export function buildDatevAssignmentWorklistClipboardText(
  items: DatevAssignmentWorklistItem[],
  context: { title: string; scopeLabel: string },
): string {
  const rows = items.map((item) => [
    item.bank_row_no,
    item.status,
    item.datev_search_term,
    item.booking_date,
    item.provider_name || item.counterparty,
    clipboardAmount(item.bank_amount),
    clipboardAmount(item.receipt_amount),
    clipboardAmount(item.amount_delta),
    item.note,
  ].map(clipboardCell).join('\t'))

  return [
    context.title,
    context.scopeLabel,
    datevAssignmentExportPurpose(),
    '',
    DATEV_ASSIGNMENT_CLIPBOARD_COLUMNS.join('\t'),
    ...rows,
  ].join('\n')
}

export function buildDatevAssignmentExportCsv(items: DatevAssignmentWorklistItem[], meta: DatevAssignmentExportMeta): string {
  const rows = toExportRows(items, meta)
  const summary = exportSummary(items)
  const generatedAt = meta.generatedAt ?? new Date().toISOString()
  const lines = [
    csvField('FYNESTRA DATEV-Zuordnung Arbeitsliste'),
    [csvField('Jahr'), csvField(String(meta.year))].join(';'),
    [csvField('Umfang'), csvField(meta.scopeLabel)].join(';'),
    [csvField('Zeitraum'), csvField(exportPeriodLabel(items))].join(';'),
    [csvField('Erzeugt am'), csvField(generatedAt)].join(';'),
    [csvField('Positionen'), csvField(String(summary.total))].join(';'),
    [csvField('Summe Bankbetrag EUR'), csvNumberField(summary.sumBank)].join(';'),
    [csvField('Summe Rechnungsbetrag EUR'), csvNumberField(summary.sumReceipts)].join(';'),
    [csvField('Vorschläge'), csvField(String(summary.matched))].join(';'),
    [csvField('Prüffälle'), csvField(String(summary.review))].join(';'),
    [csvField('Fehlende Belege'), csvField(String(summary.missing))].join(';'),
    [csvField('Kein Beleg nötig'), csvField(String(summary.noReceiptNeeded))].join(';'),
    [csvField('Feedback erfasst'), csvField(String(summary.feedback))].join(';'),
    '',
    csvField(`Hinweis: ${datevAssignmentExportPurpose()} Der Export erzeugt keine Buchungen, Belege oder Steuer-Kennziffern.`),
    '',
    DATEV_ASSIGNMENT_EXPORT_COLUMNS.map(csvField).join(';'),
  ]

  for (const row of rows) {
    lines.push([
      csvField(row.importlauf),
      csvField(row.exportumfang),
      csvField(String(row.bankzeile)),
      csvField(row.status),
      csvField(row.buchungsdatum),
      csvField(row.anbieter),
      csvField(row.verwendungszweck),
      amountCsvField(row.bankbetrag),
      amountCsvField(row.rechnungsbetrag),
      amountCsvField(row.delta),
      csvField(row.datevSuchbegriff),
      csvField(row.belegzeile),
      csvField(String(row.confidence)),
      csvField(row.nutzerfeedback),
      csvField(row.korrigierteBelegnummer),
      csvField(row.feedbackNotiz),
      csvField(row.hinweise),
      csvField(row.bankRowKey),
    ].join(';'))
  }

  return lines.join('\r\n')
}

export function buildDatevAssignmentExportXlsx(items: DatevAssignmentWorklistItem[], meta: DatevAssignmentExportMeta): Uint8Array {
  const rows = toExportRows(items, meta)
  const summary = exportSummary(items)
  const generatedAt = meta.generatedAt ?? new Date().toISOString()
  const sheetRows: XlsxCell[][] = [
    [c('FYNESTRA DATEV-Zuordnung Arbeitsliste', 1)],
    [c(`${datevAssignmentExportPurpose()} Der Export erzeugt keine Buchungen, Belege oder Steuer-Kennziffern.`, 2)],
    [],
    [c('Jahr', 3), c(String(meta.year), 6), c('Umfang', 3), c(meta.scopeLabel, 6), c('Zeitraum', 3), c(exportPeriodLabel(items), 6)],
    [c('Erzeugt am', 3), c(generatedAt, 6), c('Positionen', 3), c(summary.total, 6), c('Feedback erfasst', 3), c(summary.feedback, 6)],
    [c('Summe Bankbetrag EUR', 3), c(summary.sumBank, 5), c('Summe Rechnungsbetrag EUR', 3), c(summary.sumReceipts, 5), c('Fehlende Belege', 3), c(summary.missing, 6)],
    [c('Vorschläge', 3), c(summary.matched, 6), c('Prüffälle', 3), c(summary.review, 6), c('Kein Beleg nötig', 3), c(summary.noReceiptNeeded, 6)],
    [],
    DATEV_ASSIGNMENT_EXPORT_COLUMNS.map((column) => c(column, 3)),
  ]

  for (const row of rows) {
    sheetRows.push([
      c(row.importlauf),
      c(row.exportumfang),
      c(row.bankzeile),
      c(row.status, statusStyle(row.statusId)),
      c(parseIsoDate(row.buchungsdatum), 4),
      c(row.anbieter),
      c(row.verwendungszweck),
      amountCell(row.bankbetrag),
      amountCell(row.rechnungsbetrag),
      amountCell(row.delta),
      c(row.datevSuchbegriff),
      c(row.belegzeile),
      c(row.confidence),
      c(row.nutzerfeedback),
      c(row.korrigierteBelegnummer),
      c(row.feedbackNotiz),
      c(row.hinweise),
      c(row.bankRowKey),
    ])
  }

  return buildXlsx({
    name: 'DATEV-Zuordnung',
    rows: sheetRows,
    frozenRows: 9,
    autoFilterRow: 9,
    columnWidths: [26, 24, 10, 16, 13, 28, 46, 14, 16, 12, 24, 12, 13, 18, 24, 30, 48, 28],
  })
}
