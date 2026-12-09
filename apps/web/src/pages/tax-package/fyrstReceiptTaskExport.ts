import { csvField, csvNum } from '@/lib/csv'
import type {
  FyrstReceiptTaskListItem,
  FyrstReceiptTaskListResponse,
  FyrstReceiptTaskSort,
  FyrstReceiptTaskStatus,
} from '@/lib/api/taxPackageImports'

const STATUS_LABEL: Record<FyrstReceiptTaskStatus, string> = {
  all: 'Alle Status',
  open: 'Offen',
  resolved: 'Gelöst',
  cancelled: 'Storniert',
}

const SORT_LABEL: Record<FyrstReceiptTaskSort, string> = {
  priority: 'Priorität: offene Aufgaben zuerst, älteste zuerst, Lieferant',
  age_desc: 'Alter absteigend',
  vendor: 'Lieferant A-Z',
}

const TASK_STATUS_LABEL: Record<string, string> = {
  open: 'Offen',
  resolved: 'Gelöst',
  cancelled: 'Storniert',
}

const HEADER = [
  'Priorität',
  'Aufgabe-ID',
  'Status',
  'Alter Tage',
  'Lieferant',
  'Betrag EUR',
  'Buchungsdatum',
  'Expense-ID',
  'Bank-Transaktion-ID',
  'Klärfall-Link',
  'Receipt-Link',
  'Receipt-ID',
  'Receipt-Rechnungsnummer',
  'Storno-Grund',
  'Notiz',
]

function amount(n: number | null | undefined): string {
  return n == null ? '' : csvNum(n)
}

function appBaseUrl(): string {
  if (typeof window === 'undefined') return ''
  return `${window.location.origin}${import.meta.env.BASE_URL}tax-package`
}

const TASK_PAGE_SIZE = 50

function taskContextLink(
  taskId: string,
  year: number,
  status: FyrstReceiptTaskStatus,
  sort: FyrstReceiptTaskSort,
  index: number,
): string {
  const base = appBaseUrl()
  if (!base) return ''
  const params = new URLSearchParams()
  params.set('fyrstTask', taskId)
  params.set('fyrstTaskYear', String(year))
  params.set('fyrstTaskStatus', status)
  params.set('fyrstTaskSort', sort)
  params.set('fyrstTaskOffset', String(Math.floor(index / TASK_PAGE_SIZE) * TASK_PAGE_SIZE))
  return `${base}?${params.toString()}`
}

function receiptLink(filePath: string | null | undefined): string {
  if (!filePath) return ''
  if (/^https?:\/\//i.test(filePath)) return filePath
  return filePath
}

function taskPriorityLabel(status: string, ageDays: number): string {
  if (status === 'open') {
    if (ageDays >= 30) return 'Hoch'
    if (ageDays >= 14) return 'Mittel'
    return 'Normal'
  }
  return 'Archiv'
}

function latestHistory(task: FyrstReceiptTaskListItem) {
  return task.history.length > 0 ? task.history[task.history.length - 1] : null
}

export interface FyrstReceiptTaskAdvisorPreviewRow {
  vendor: string
  tasks: FyrstReceiptTaskListItem[]
  tasksCount: number
  total: number
  oldestAge: number
  latestAction: string | null
  latestStatus: string | null
  latestReason: string | null
  nextTaskId: string | null
  nextBookingDate: string | null
}

export interface FyrstAdvisorExportReceiptSummary {
  exportedAt: string
  filename: string
  selectionMode: string
  vendorCount: number
  taskCount: number
}

export function buildFyrstAdvisorExportReceiptCopyText(summary: FyrstAdvisorExportReceiptSummary): string {
  return [
    'FYRST Steuerberater-Export-Quittung',
    `Datei: ${summary.filename}`,
    `Exportiert am: ${summary.exportedAt}`,
    `Auswahlmodus: ${summary.selectionMode}`,
    `Lieferanten: ${summary.vendorCount}`,
    `Aufgaben: ${summary.taskCount}`,
    'Schreibzugriff: keiner',
    'Hinweis: lokal kopiert, kein Server-Write, kein Audit-Log, keine Beleg- oder Steuer-KZ-Erzeugung.',
  ].join('\n')
}

export function fyrstReceiptTaskExportFilename(
  year: number,
  status: FyrstReceiptTaskStatus,
  sort: FyrstReceiptTaskSort,
): string {
  return `FYRST_Beleg-Aufgaben_${year}_${status}_${sort}.csv`
}

export function fyrstReceiptTaskFollowupFilename(
  year: number,
  status: FyrstReceiptTaskStatus,
  sort: FyrstReceiptTaskSort,
): string {
  return `FYRST_Nachfassliste_Beleg-Aufgaben_${year}_${status}_${sort}.csv`
}

export function fyrstReceiptTaskAdvisorHandoffFilename(
  year: number,
  status: FyrstReceiptTaskStatus,
  sort: FyrstReceiptTaskSort,
): string {
  return `FYRST_Steuerberater-Uebergabe_Beleg-Aufgaben_${year}_${status}_${sort}.csv`
}

export function buildFyrstReceiptTaskExportCsv(
  resp: FyrstReceiptTaskListResponse,
  meta: { year: number; status: FyrstReceiptTaskStatus; sort: FyrstReceiptTaskSort; startIndex?: number },
): string {
  const startIndex = meta.startIndex ?? 0
  const lines: string[] = [
    csvField('FYRST Beleg-Aufgaben Arbeitsliste'),
    [csvField('Jahr'), csvField(String(meta.year))].join(';'),
    [csvField('Filter'), csvField(STATUS_LABEL[meta.status])].join(';'),
    [csvField('Sortierung'), csvField(SORT_LABEL[meta.sort])].join(';'),
    [csvField('Aufgaben gesamt'), csvField(String(resp.summary.total))].join(';'),
    [csvField('Offen'), csvField(String(resp.summary.open_count))].join(';'),
    [csvField('Gelöst'), csvField(String(resp.summary.resolved_count))].join(';'),
    [csvField('Storniert'), csvField(String(resp.summary.cancelled_count))].join(';'),
    '',
    csvField('Hinweis: Diese Arbeitsliste dient der Belegprüfung fuer FYRST-Klaerfaelle. Sie erzeugt keine Belege und leitet keine Steuer-Kennziffern ab. Steuerliche Ableitung erfolgt erst nach echter Belegprüfung.'),
    '',
    HEADER.map(csvField).join(';'),
  ]

  resp.items.forEach((task, index) => {
    const absoluteIndex = startIndex + index
    lines.push([
      csvField(taskPriorityLabel(task.status, task.age_days)),
      csvField(task.id),
      csvField(TASK_STATUS_LABEL[task.status] ?? task.status),
      csvField(String(task.age_days)),
      csvField(task.vendor_name ?? task.vendor_id),
      csvField(amount(task.amount)),
      csvField(task.booking_date),
      csvField(task.expense_id),
      csvField(task.bank_transaction_id),
      csvField(taskContextLink(task.id, meta.year, meta.status, meta.sort, absoluteIndex)),
      csvField(receiptLink(task.receipt_file_path)),
      csvField(task.resolved_receipt_id),
      csvField(task.receipt_invoice_number),
      csvField(task.cancel_reason),
      csvField(task.note),
    ].join(';'))
  })

  return lines.join('\r\n')
}

function groupedTasks(items: FyrstReceiptTaskListItem[], startIndex: number, sort: FyrstReceiptTaskSort) {
  const groups = new Map<string, Array<{ task: FyrstReceiptTaskListItem; index: number }>>()
  items.forEach((task, index) => {
    const key = task.vendor_name ?? task.vendor_id ?? 'Ohne Lieferant'
    const items = groups.get(key) ?? []
    items.push({ task, index: startIndex + index })
    groups.set(key, items)
  })

  return [...groups.entries()].sort((a, b) => {
    if (sort === 'vendor') return a[0].localeCompare(b[0])
    const ageDiff = Math.max(...b[1].map(item => item.task.age_days)) - Math.max(...a[1].map(item => item.task.age_days))
    if (ageDiff !== 0) return ageDiff
    return a[0].localeCompare(b[0])
  })
}

export function buildFyrstReceiptTaskAdvisorPreviewRows(
  tasks: FyrstReceiptTaskListItem[],
  sort: FyrstReceiptTaskSort,
): FyrstReceiptTaskAdvisorPreviewRow[] {
  return groupedTasks(tasks, 0, sort).map(([vendor, items]) => {
    const sortedTasks = [...items]
      .map(item => item.task)
      .sort((a, b) => b.age_days - a.age_days || a.id.localeCompare(b.id))
    const latest = sortedTasks
      .map(task => latestHistory(task))
      .filter((entry): entry is NonNullable<ReturnType<typeof latestHistory>> => entry != null)
      .sort((a, b) => b.changed_at.localeCompare(a.changed_at))[0] ?? null

    return {
      vendor,
      tasks: sortedTasks,
      tasksCount: sortedTasks.length,
      total: sortedTasks.reduce((sum, task) => sum + task.amount, 0),
      oldestAge: Math.max(...sortedTasks.map(task => task.age_days)),
      latestAction: latest?.action ?? null,
      latestStatus: latest?.status ? (TASK_STATUS_LABEL[latest.status] ?? latest.status) : null,
      latestReason: latest?.reason ?? null,
      nextTaskId: sortedTasks[0]?.id ?? null,
      nextBookingDate: sortedTasks[0]?.booking_date ?? null,
    }
  })
}

export function buildFyrstReceiptTaskFollowupCsv(
  resp: FyrstReceiptTaskListResponse,
  meta: { year: number; status: FyrstReceiptTaskStatus; sort: FyrstReceiptTaskSort; startIndex?: number },
): string {
  const startIndex = meta.startIndex ?? 0
  const lines: string[] = [
    csvField('FYRST Nachfassliste Beleg-Aufgaben'),
    [csvField('Jahr'), csvField(String(meta.year))].join(';'),
    [csvField('Filter'), csvField(STATUS_LABEL[meta.status])].join(';'),
    [csvField('Sortierung'), csvField(SORT_LABEL[meta.sort])].join(';'),
    [csvField('Auswahl'), csvField(`${resp.items.length} Aufgaben`)].join(';'),
    '',
    csvField('Hinweis: Diese Nachfassliste ist eine operative Arbeitsliste fuer offene Belegklaerung. Sie erzeugt keine Belege und keine Steuer-Kennziffern.'),
    '',
    [
      'Lieferant',
      'Aufgaben',
      'Summe EUR',
      'Aelteste Aufgabe Tage',
      'Aufgabe-ID',
      'Buchungsdatum',
      'Betrag EUR',
      'Notiz',
      'Letzte Aktion',
      'Letzter Status',
      'Letzter Grund',
      'Klärfall-Link',
    ].map(csvField).join(';'),
  ]

  for (const [vendor, items] of groupedTasks(resp.items, startIndex, meta.sort)) {
    const total = items.reduce((sum, item) => sum + item.task.amount, 0)
    const oldest = Math.max(...items.map(item => item.task.age_days))
    items
      .sort((a, b) => b.task.age_days - a.task.age_days || a.task.id.localeCompare(b.task.id))
      .forEach((item, groupIndex) => {
        const last = latestHistory(item.task)
        lines.push([
          csvField(vendor),
          csvField(groupIndex === 0 ? String(items.length) : ''),
          csvField(groupIndex === 0 ? amount(total) : ''),
          csvField(groupIndex === 0 ? String(oldest) : ''),
          csvField(item.task.id),
          csvField(item.task.booking_date),
          csvField(amount(item.task.amount)),
          csvField(item.task.note),
          csvField(last?.action),
          csvField(last?.status ? (TASK_STATUS_LABEL[last.status] ?? last.status) : ''),
          csvField(last?.reason),
          csvField(taskContextLink(item.task.id, meta.year, meta.status, meta.sort, item.index)),
        ].join(';'))
      })
  }

  return lines.join('\r\n')
}

export function buildFyrstReceiptTaskAdvisorHandoffCsv(
  resp: FyrstReceiptTaskListResponse,
  meta: { year: number; status: FyrstReceiptTaskStatus; sort: FyrstReceiptTaskSort; startIndex?: number },
): string {
  const startIndex = meta.startIndex ?? 0
  const lines: string[] = [
    csvField('FYRST Steuerberater-Übergabe Beleg-Aufgaben'),
    [csvField('Jahr'), csvField(String(meta.year))].join(';'),
    [csvField('Filter'), csvField(STATUS_LABEL[meta.status])].join(';'),
    [csvField('Sortierung'), csvField(SORT_LABEL[meta.sort])].join(';'),
    [csvField('Umfang'), csvField(`${resp.items.length} offene Aufgaben`)].join(';'),
    '',
    csvField('Hinweis: Diese Übergabe ist eine kompakte, read-only Zusammenfassung fuer offene FYRST-Belegklaerung. Sie erzeugt keine Belege und keine Steuer-Kennziffern.'),
    '',
    [
      'Lieferant',
      'Offene Aufgaben',
      'Summe EUR',
      'Aelteste Aufgabe Tage',
      'Letzte Aktion',
      'Letzter Status',
      'Letzter Grund',
      'Aufgabe-ID',
      'Buchungsdatum',
      'Betrag EUR',
      'Klärfall-Link',
    ].map(csvField).join(';'),
  ]

  for (const [vendor, items] of groupedTasks(resp.items, startIndex, meta.sort)) {
    const sortedItems = [...items].sort((a, b) => b.task.age_days - a.task.age_days || a.task.id.localeCompare(b.task.id))
    const total = sortedItems.reduce((sum, item) => sum + item.task.amount, 0)
    const oldest = Math.max(...sortedItems.map(item => item.task.age_days))
    sortedItems.forEach((item, groupIndex) => {
      const last = latestHistory(item.task)
      const handoffStatus = last?.status
        ? (TASK_STATUS_LABEL[last.status] ?? last.status)
        : ''
      lines.push([
        csvField(vendor),
        csvField(groupIndex === 0 ? String(sortedItems.length) : ''),
        csvField(groupIndex === 0 ? amount(total) : ''),
        csvField(groupIndex === 0 ? String(oldest) : ''),
        csvField(last?.action),
        csvField(handoffStatus),
        csvField(last?.reason),
        csvField(item.task.id),
        csvField(item.task.booking_date),
        csvField(amount(item.task.amount)),
        csvField(taskContextLink(item.task.id, meta.year, meta.status, meta.sort, item.index)),
      ].join(';'))
    })
  }

  return lines.join('\r\n')
}
