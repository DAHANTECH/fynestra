import { useEffect, useMemo, useState, type CSSProperties } from 'react'
import { FileText, Globe, Building2, Info, CalendarClock, CheckCircle2, AlertTriangle, ExternalLink, CalendarDays, Table2, List, CalendarRange, ChevronLeft, ChevronRight, type LucideIcon } from 'lucide-react'
import { PageContainer } from '@/components/layout/PageContainer'
import { useAppStore } from '@/app/store/appStore'
import { useCompanyProfileQuery } from '@/lib/api/companyProfile'
import {
  useFilingsQuery, buildFilingIndex, filingKey, nachweisHref,
  filingHasStatus, filingIsDone, filingStatusLabel,
  type Filing, type FilingKind, type FilingPeriod, type FilingPeriodKind,
} from '@/lib/api/taxFiling'
import { MONATE } from '@/lib/period'
import { downloadCsv } from '@/lib/csv'
import { useFristenQuelleQuery } from '@/lib/api/fristenQuelle'
import { buildFristenplan, planAusQuelle, quelleErledigt, type FristEvent, type FristKind, type FristenProfil } from './fristen'
import { toICS, toCSV, icsFilename, csvFilename, downloadIcs } from './fristenExport'

const WOCHENTAGE = ['Sonntag', 'Montag', 'Dienstag', 'Mittwoch', 'Donnerstag', 'Freitag', 'Samstag']
const WEEKDAYS_SHORT = ['Mo', 'Di', 'Mi', 'Do', 'Fr', 'Sa', 'So']
type ViewMode = 'list' | 'calendar'
type CalendarScope = 'month' | 'year'
type LandFilter = 'all' | 'de' | 'at' | 'oss'
type CategoryFilter = 'deUst' | 'deVz' | 'deYear' | 'deSonst' | 'atUva' | 'oss'
type StatusFilter = 'all' | 'open' | 'done' | 'overdue'
type FilterState = Record<CategoryFilter, boolean>
type DeadlineStatus = Exclude<StatusFilter, 'all'>
type StatusFilterState = Record<DeadlineStatus, boolean>

interface KindVisual {
  icon: LucideIcon
  badge: string
  short: string
}

interface GroupVisual {
  label: string
  short: string
  flag: string
  bg: string
  fg: string
}

/** ISO YYYY-MM-DD TZ-sicher (UTC) lesbar formatieren - kein lokaler Datums-Drift. */
function fmtDatum(iso: string): string {
  const [y, m, d] = iso.split('-').map(Number)
  const dt = new Date(Date.UTC(y, m - 1, d))
  return `${WOCHENTAGE[dt.getUTCDay()]}, ${d}. ${MONATE[m - 1]} ${y}`
}

/** Kurzes Datum DD.MM.YYYY (fuer Status-Badges). */
function fmtKurz(iso: string): string {
  const [y, m, d] = iso.split('-')
  return `${d}.${m}.${y}`
}

/** Lokales heutiges Datum als ISO (für vergangen/anstehend). */
/** Änderungszeit der Quelle 'YYYY-MM-DDTHH:MM:SS' -> 'DD.MM.YYYY HH:MM' (reine String-Operation). */
function fmtStand(iso: string): string {
  const [datum, zeit = ''] = iso.split('T')
  const [y, m, d] = datum.split('-')
  return `${d}.${m}.${y}${zeit ? ` ${zeit.slice(0, 5)}` : ''}`
}

function heuteISO(): string {
  const n = new Date()
  return `${n.getFullYear()}-${String(n.getMonth() + 1).padStart(2, '0')}-${String(n.getDate()).padStart(2, '0')}`
}

function monthKey(iso: string): string {
  return iso.slice(0, 7)
}

function dateKey(year: number, month0: number, day: number): string {
  return `${year}-${String(month0 + 1).padStart(2, '0')}-${String(day).padStart(2, '0')}`
}

function firstEventMonth(events: FristEvent[], fallbackYear: number): { year: number; month0: number } {
  if (events.length === 0) return { year: fallbackYear, month0: 0 }
  const [year, month] = events[0].faellig.split('-').map(Number)
  return { year, month0: month - 1 }
}

function buildMonthCells(year: number, month0: number): Array<{ iso: string; day: number; inMonth: boolean }> {
  const first = new Date(Date.UTC(year, month0, 1))
  const daysInMonth = new Date(Date.UTC(year, month0 + 1, 0)).getUTCDate()
  const leading = (first.getUTCDay() + 6) % 7
  const cells: Array<{ iso: string; day: number; inMonth: boolean }> = []

  for (let i = leading; i > 0; i--) {
    const d = new Date(Date.UTC(year, month0, 1 - i))
    cells.push({ iso: dateKey(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate()), day: d.getUTCDate(), inMonth: false })
  }
  for (let day = 1; day <= daysInMonth; day++) {
    cells.push({ iso: dateKey(year, month0, day), day, inMonth: true })
  }
  let nextDay = 1
  while (cells.length % 7 !== 0) {
    const d = new Date(Date.UTC(year, month0 + 1, nextDay))
    cells.push({ iso: dateKey(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate()), day: d.getUTCDate(), inMonth: false })
    nextDay += 1
  }
  return cells
}

const KIND_META: Record<FristKind, KindVisual> = {
  uva: kindVisual(FileText, 'Umsatzsteuer', 'USt-VA'),
  oss: kindVisual(Globe, 'OSS', 'OSS'),
  gewst_vz: kindVisual(Building2, 'Gewerbesteuer', 'GewSt'),
  est_vz: kindVisual(Building2, 'ESt-VZ', 'ESt'),
  erk_est: kindVisual(FileText, 'ESt-Erklärung', 'ESt-Erkl.'),
  erk_ust: kindVisual(FileText, 'USt-Jahr', 'USt-Erkl.'),
  erk_gewst: kindVisual(FileText, 'GewSt-Erklärung', 'GewSt-Erkl.'),
  at_uva: kindVisual(Globe, 'AT UVA', 'AT UVA'),
  at_datenfrist: kindVisual(CalendarClock, 'AT Daten', 'AT Daten'),
  zm: kindVisual(Globe, 'ZM', 'ZM'),
  sonstige: kindVisual(CalendarClock, 'Sonstige Frist', 'Sonst.'),
}

const CATEGORY_LABELS: Record<CategoryFilter, string> = {
  deUst: '🇩🇪 USt-VA',
  deVz: '🇩🇪 ESt/GewSt',
  deYear: '🇩🇪 Jahreserkl.',
  deSonst: '🇩🇪 Sonstige',
  atUva: '🇦🇹 AT UVA',
  oss: '🇪🇺 OSS',
}

const GROUP_META: Record<CategoryFilter, GroupVisual> = {
  deUst: {
    label: 'DE USt',
    short: 'USt',
    flag: '🇩🇪',
    bg: 'var(--color-primary-50)',
    fg: 'var(--color-accent-text)',
  },
  deVz: {
    label: 'DE Vorausz.',
    short: 'VZ',
    flag: '🇩🇪',
    bg: 'var(--color-bereich-gemischt-bg)',
    fg: 'var(--color-bereich-gemischt-fg)',
  },
  deYear: {
    label: 'DE Jahr',
    short: 'Jahr',
    flag: '🇩🇪',
    bg: 'var(--color-bereich-privat-bg)',
    fg: 'var(--color-bereich-privat-fg)',
  },
  deSonst: {
    label: 'DE Sonstige',
    short: 'Sonst.',
    flag: '🇩🇪',
    bg: 'var(--color-surface-raised)',
    fg: 'var(--color-text-secondary)',
  },
  atUva: {
    label: 'AT UVA',
    short: 'AT',
    flag: '🇦🇹',
    bg: 'var(--color-bereich-firma-bg)',
    fg: 'var(--color-bereich-firma-fg)',
  },
  oss: {
    label: 'OSS',
    short: 'OSS',
    flag: '🇪🇺',
    bg: 'var(--status-linked-bg)',
    fg: 'var(--status-linked-fg)',
  },
}

const CATEGORY_ORDER: CategoryFilter[] = ['deUst', 'deVz', 'deYear', 'deSonst', 'atUva', 'oss']
const FILTER_GROUPS: Record<LandFilter, CategoryFilter[]> = {
  all: CATEGORY_ORDER,
  de: ['deUst', 'deVz', 'deYear', 'deSonst'],
  at: ['atUva'],
  oss: ['oss'],
}

function allFiltersOn(): FilterState {
  return { deUst: true, deVz: true, deYear: true, deSonst: true, atUva: true, oss: true }
}

function allStatusFiltersOn(): StatusFilterState {
  return { open: true, done: true, overdue: true }
}

function allStatusSelected(statusFilters: StatusFilterState): boolean {
  return statusFilters.open && statusFilters.done && statusFilters.overdue
}

function groupIsSelected(categories: FilterState, group: LandFilter): boolean {
  return FILTER_GROUPS[group].every((category) => categories[category] !== false)
}

function toggleFilterGroup(categories: FilterState, group: LandFilter): FilterState {
  const nextValue = !groupIsSelected(categories, group)
  const next = { ...categories }
  for (const category of FILTER_GROUPS[group]) next[category] = nextValue
  return next
}

function kindVisual(icon: LucideIcon, badge: string, short: string): KindVisual {
  return {
    icon,
    badge,
    short,
  }
}

function isStatusPeriodKind(periodKind: FristEvent['periodeArt']): periodKind is FilingPeriodKind {
  return periodKind === 'monat' || periodKind === 'quartal' || periodKind === 'jahr'
}

/** Strukturierte Periode der Frist -> Join-Schluessel + Schreib-Body. */
function fristPeriod(event: FristEvent): FilingPeriod | null {
  // Fristen aus fristen.yaml haben keinen tax_filing-Status: der Status steht in der Datei.
  if (event.quelle) return null
  if (!isStatusPeriodKind(event.periodeArt)) return null
  return {
    country: event.land,
    kind: event.kind as FilingKind,
    periodYear: event.periodeJahr,
    periodKind: event.periodeArt,
    periodIndex: event.periodeIndex,
  }
}

function categoryForEvent(event: FristEvent): CategoryFilter {
  if (event.kind === 'oss') return 'oss'
  if (event.land === 'AT') return 'atUva'
  if (event.kind === 'uva' || event.kind === 'zm') return 'deUst'
  if (event.kind === 'est_vz' || event.kind === 'gewst_vz') return 'deVz'
  if (event.kind === 'sonstige') return 'deSonst'
  return 'deYear'
}

/** Eine Wahrheit je Frist: Quelle-Fristen nach fristen.yaml, Rückfall-Termine nach tax_filing. */
function eventIsDone(event: FristEvent, filingIndex: Map<string, Filing>): boolean {
  return event.quelle ? quelleErledigt(event) : filingIsDone(filingForEvent(event, filingIndex))
}

/** Stabiler React-Schlüssel (Quelle: ID der Datei; Rückfall: Art/Zeitraum/Termin). */
function eventKey(event: FristEvent): string {
  return event.quelle ? `quelle-${event.quelle.id}` : `${event.kind}-${event.zeitraum}-${event.faellig}`
}

function statusForEvent(event: FristEvent, filingIndex: Map<string, Filing>, heute: string): DeadlineStatus {
  if (eventIsDone(event, filingIndex)) return 'done'
  return event.faellig < heute ? 'overdue' : 'open'
}

function filterCategoryEvents(events: FristEvent[], categories: FilterState): FristEvent[] {
  return events.filter((event) => categories[categoryForEvent(event)] !== false)
}

function filterEvents(
  events: FristEvent[],
  categories: FilterState,
  statusFilters: StatusFilterState,
  filingIndex: Map<string, Filing>,
  heute: string,
): FristEvent[] {
  return filterCategoryEvents(events, categories).filter((event) => {
    return statusFilters[statusForEvent(event, filingIndex, heute)] !== false
  })
}

function filingForEvent(event: FristEvent, filingIndex: Map<string, Filing>): Filing | undefined {
  const period = fristPeriod(event)
  return period ? filingIndex.get(filingKey(period)) : undefined
}

function GroupChip({ group, children, dense = false }: { group: GroupVisual; children: string; dense?: boolean }) {
  return (
    <span
      className={`${dense ? 'text-[9px] font-bold px-1 py-0.5' : 'text-[11px] font-medium px-1.5 py-0.5'} rounded-[var(--radius-sm)] shrink-0 inline-flex items-center gap-1`}
      style={{ background: group.bg, color: group.fg, border: '1px solid var(--color-border)' }}
    >
      <span aria-hidden>{group.flag}</span>
      {children}
    </span>
  )
}

function groupSurfaceStyle(group: GroupVisual, options: { active?: boolean } = {}): CSSProperties {
  return {
    background: `color-mix(in srgb, ${group.bg} ${options.active ? '82%' : '58%'}, var(--color-surface))`,
    border: `1px solid color-mix(in srgb, ${group.fg} ${options.active ? '46%' : '30%'}, var(--color-border))`,
  }
}

function FristenStatusSummary({
  totalEvents,
  baseEvents,
  events,
  statusFilters,
  filingIndex,
  heute,
  mitFilingStatus,
  onToggleStatus,
}: {
  totalEvents: FristEvent[]
  baseEvents: FristEvent[]
  events: FristEvent[]
  statusFilters: StatusFilterState
  filingIndex: Map<string, Filing>
  heute: string
  /** Eingereicht/Bezahlt gibt es nur im tax_filing-Rückfall, nicht in fristen.yaml. */
  mitFilingStatus: boolean
  onToggleStatus: (status: StatusFilter) => void
}) {
  const statusCount = (status: DeadlineStatus) => {
    return baseEvents.filter((event) => statusForEvent(event, filingIndex, heute) === status).length
  }
  const offen = statusCount('open')
  const ueberfaellig = statusCount('overdue')
  const bezahlt = events.filter((event) => filingHasStatus(filingForEvent(event, filingIndex), 'bezahlt')).length
  const eingereicht = events.filter((event) => filingHasStatus(filingForEvent(event, filingIndex), 'eingereicht')).length
  const items: Array<{
    label: string
    value: number
    status?: StatusFilter
    active?: boolean
  }> = [
    { label: 'Abgaben/Jahr', value: totalEvents.length },
    { label: 'Ausgewählt', value: events.length },
    { label: 'Alle', value: baseEvents.length, status: 'all', active: allStatusSelected(statusFilters) },
    { label: 'Offen', value: offen, status: 'open', active: statusFilters.open !== false },
    { label: 'Erledigt', value: statusCount('done'), status: 'done', active: statusFilters.done !== false },
    { label: 'Überfällig', value: ueberfaellig, status: 'overdue', active: statusFilters.overdue !== false },
    ...(mitFilingStatus ? [
      { label: 'Eingereicht', value: eingereicht },
      { label: 'Bezahlt', value: bezahlt },
    ] : []),
  ]

  return (
    <section className="grid gap-2 sm:grid-cols-4 xl:grid-cols-8">
      {items.map((item) => {
        const selectable = item.status !== undefined
        const active = item.active === true
        const content = (
          <>
            <div className="flex items-center justify-between gap-2">
              <p className="text-[11px] uppercase tracking-wide font-semibold" style={{ color: 'var(--color-text-muted)' }}>
                {item.label}
              </p>
              {selectable && (
                <span
                  aria-hidden
                  className="h-4 w-4 rounded-full inline-flex items-center justify-center"
                  style={{
                    border: active ? '1px solid var(--color-primary-600)' : '1px solid var(--color-border)',
                    background: active ? 'var(--color-primary-600)' : 'var(--color-surface)',
                  }}
                >
                  <span
                    className="h-1.5 w-1.5 rounded-full"
                    style={{ background: active ? 'var(--color-cta-fg)' : 'transparent' }}
                  />
                </span>
              )}
            </div>
            <p
              className="text-xl font-semibold tabular-nums"
              style={{ color: active || !selectable ? 'var(--color-text-primary)' : 'var(--color-text-muted)' }}
            >
              {item.value}
            </p>
          </>
        )

        if (!selectable) {
          return (
            <div
              key={item.label}
              className="rounded-[var(--radius-md)] p-3"
              style={{ border: '1px solid var(--color-border)', background: 'var(--color-surface)' }}
            >
              {content}
            </div>
          )
        }

        return (
          <button
            key={item.label}
            type="button"
            onClick={() => onToggleStatus(item.status as StatusFilter)}
            role="checkbox"
            aria-checked={active}
            className="rounded-[var(--radius-md)] p-3 text-left cursor-pointer transition-opacity"
            style={{
              border: active ? '1px solid var(--color-primary-600)' : '1px solid var(--color-border)',
              background: active ? 'var(--color-surface-raised)' : 'var(--color-surface)',
              opacity: active ? 1 : 0.48,
            }}
          >
            {content}
          </button>
        )
      })}
    </section>
  )
}

function FristCard({ event, vergangen, naechste, filing }: {
  event: FristEvent
  vergangen: boolean
  naechste: boolean
  filing: Filing | undefined
}) {
  const meta = KIND_META[event.kind]
  const group = GROUP_META[categoryForEvent(event)]
  const Icon = meta.icon
  const ausQuelle = event.quelle !== undefined
  const erledigt = ausQuelle ? quelleErledigt(event) : filingIsDone(filing)
  // Offene, ueberfaellige Frist hervorheben; erledigte gruen; naechste anstehende betont.
  const ueberfaellig = vergangen && !erledigt
  // GoBD-Drift: die zum Markier-Zeitpunkt erfasste Frist weicht von der heute berechneten ab.
  const drift = filing?.faellig_at_filing != null && filing.faellig_at_filing !== event.faellig
  const nachweis = !ausQuelle ? filing?.nachweis_ref ?? null : null
  const nachweisLink = nachweis ? nachweisHref(nachweis) : null

  return (
    <div
      style={{
        display: 'flex', gap: 14, padding: '14px 16px',
        borderRadius: 'var(--radius-card)',
        ...groupSurfaceStyle(group),
        color: 'var(--color-text-secondary)',
        boxShadow: naechste ? 'inset 0 0 0 1px var(--color-primary-600)' : 'none',
        opacity: ueberfaellig ? 0.9 : 1,
      }}
    >
      <Icon size={20} style={{ color: erledigt ? 'var(--color-text-muted)' : 'var(--color-accent-text)', flexShrink: 0, marginTop: 2 }} />
      <div className="flex flex-col gap-1 min-w-0 flex-1">
        <div className="flex items-center gap-2 flex-wrap">
          <span className="text-sm font-semibold" style={{ color: 'var(--color-text-secondary)' }}>
            {event.titel}
          </span>
          <span
            className="sr-only"
          >{meta.short}</span>
          <GroupChip group={group}>{group.label}</GroupChip>
          {event.zeitraum && (
            <span
              className="text-[11px] px-1.5 py-0.5 rounded-[var(--radius-sm)]"
              style={{ background: 'var(--color-surface-raised)', color: 'var(--color-text-muted)', border: '1px solid var(--color-border)' }}
            >
              {event.zeitraum}
            </span>
          )}
          {erledigt && ausQuelle ? (
            <span
              className="text-[11px] px-1.5 py-0.5 rounded-[var(--radius-sm)] font-medium ml-auto inline-flex items-center gap-1"
              style={{ background: 'var(--status-active-bg)', color: 'var(--status-active-fg)', border: '1px solid var(--color-border)' }}
            >
              <CheckCircle2 size={12} />
              Erledigt
            </span>
          ) : erledigt ? (
            <span
              className="text-[11px] px-1.5 py-0.5 rounded-[var(--radius-sm)] font-medium ml-auto inline-flex items-center gap-1"
              style={{ background: 'var(--status-active-bg)', color: 'var(--status-active-fg)', border: '1px solid var(--color-border)' }}
            >
              <CheckCircle2 size={12} />
              {filingStatusLabel(filing!)} {fmtKurz(filing!.bezahlt_am ?? filing!.eingereicht_am ?? filing!.erledigt_am)}
            </span>
          ) : naechste ? (
            <span
              className="text-[11px] px-1.5 py-0.5 rounded-[var(--radius-sm)] font-medium ml-auto"
              style={{ background: 'var(--color-primary-600)', color: 'var(--color-cta-fg)' }}
            >
              naechste Frist
            </span>
          ) : null}
        </div>

        <div className="flex items-baseline gap-2 flex-wrap">
          <CalendarClock size={14} style={{ color: 'var(--color-text-muted)' }} />
          <span className="text-sm font-medium tabular-nums" style={{ color: 'var(--color-text-secondary)' }}>
            {fmtDatum(event.faellig)}
          </span>
          {event.verschoben && (
            <span className="text-[12px]" style={{ color: 'var(--color-text-muted)' }}>
              (verschoben vom {fmtDatum(event.faelligGesetzlich!)} - {event.verschiebungsgrund}, §108 Abs.3 AO)
            </span>
          )}
        </div>

        <div className="flex items-center gap-2 flex-wrap text-[12px]" style={{ color: 'var(--color-text-muted)' }}>
          <span>{event.kanal}</span>
          <span aria-hidden>·</span>
          <span>{event.rechtsgrundlage}</span>
        </div>

        {/* GoBD-Drift-Hinweis: Frist hat sich seit der Markierung geaendert (kein stiller Wechsel). */}
        {drift && (
          <div className="flex items-start gap-1.5 text-[12px] mt-0.5" style={{ color: 'var(--color-warning)' }}>
            <AlertTriangle size={13} style={{ flexShrink: 0, marginTop: 1 }} />
            <span>
              Bei der Markierung galt der {fmtKurz(filing!.faellig_at_filing!)} als Frist - heute wird der{' '}
              {fmtKurz(event.faellig)} berechnet (Regel-/Feiertagsaenderung). Bitte pruefen.
            </span>
          </div>
        )}

        {/* Status nur anzeigen: gepflegt wird er in fristen.yaml. Im Rückfall (Quelle nicht
            lesbar) zeigt die Karte frühere tax_filing-Markierungen nur an und schreibt nichts,
            damit kein Status entsteht, den die übrigen Ansichten nicht kennen. */}
        <div className="flex items-center gap-x-4 gap-y-1.5 mt-1.5 flex-wrap">
          {ausQuelle ? (
            <span className="text-[12px]" style={{ color: 'var(--color-text-muted)' }}>
              Status laut fristen.yaml: {event.quelle!.status}. Gepflegt wird er dort (DATEV-Ablage), FYNESTRA zeigt ihn nur an.
            </span>
          ) : (
            <span className="text-[12px]" style={{ color: 'var(--color-text-muted)' }}>
              {erledigt ? 'Frühere Markierung, nur Anzeige.' : 'Status nicht verfügbar, solange fristen.yaml nicht lesbar ist.'}
            </span>
          )}
          {nachweis && (
            nachweisLink ? (
              <a href={nachweisLink} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-[12px]" style={{ color: 'var(--color-primary-600)' }}>
                Nachweis <ExternalLink size={11} />
              </a>
            ) : (
              <span className="text-[12px]" style={{ color: 'var(--color-text-muted)' }}>Nachweis: {nachweis}</span>
            )
          )}
        </div>
      </div>
    </div>
  )
}

function FristenFilters({
  events,
  categories,
  onToggleGroup,
  onToggleCategory,
}: {
  events: FristEvent[]
  categories: FilterState
  onToggleGroup: (land: LandFilter) => void
  onToggleCategory: (category: CategoryFilter) => void
}) {
  const landOptions: Array<{ id: LandFilter; label: string }> = [
    { id: 'all', label: 'Alle' },
    { id: 'de', label: '🇩🇪 DE' },
    { id: 'at', label: '🇦🇹 AT' },
    { id: 'oss', label: '🇪🇺 OSS' },
  ]

  return (
    <section
      className="rounded-[var(--radius-card)] px-4 py-3 flex flex-col gap-3"
      style={{ border: '1px solid var(--color-border)', background: 'var(--color-surface)' }}
    >
      <div className="flex items-center justify-between gap-3 flex-wrap">
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-wide" style={{ color: 'var(--color-text-muted)' }}>
            Anzeige filtern
          </p>
          <p className="text-[12px]" style={{ color: 'var(--color-text-muted)' }}>
            Länder und Kategorien lassen sich einzeln oder gruppiert ein- und ausblenden.
          </p>
        </div>
        <span className="text-[12px]" style={{ color: 'var(--color-text-muted)' }}>
          {filterCategoryEvents(events, categories).length} von {events.length} Abgaben nach Kategorie ausgewählt
        </span>
      </div>

      <div className="flex items-center gap-2 flex-wrap">
        {landOptions.map((option) => {
          const active = groupIsSelected(categories, option.id)
          return (
            <button
              key={option.id}
              type="button"
              onClick={() => onToggleGroup(option.id)}
              className="text-[12px] px-2.5 py-1 rounded-md cursor-pointer font-medium"
              style={{
                border: active ? '1px solid var(--color-primary-600)' : '1px solid var(--color-border)',
                background: active ? 'var(--color-primary-600)' : 'var(--color-surface)',
                color: active ? 'var(--color-cta-fg)' : 'var(--color-text-muted)',
              }}
            >
              {option.label}
            </button>
          )
        })}
      </div>

      <div className="flex items-center gap-2 flex-wrap">
        {CATEGORY_ORDER.map((category) => {
          const active = categories[category] !== false
          const group = GROUP_META[category]
          return (
            <button
              key={category}
              type="button"
              onClick={() => onToggleCategory(category)}
              className="text-[12px] px-2.5 py-1 rounded-full cursor-pointer inline-flex items-center gap-1.5"
              style={{
                border: '1px solid var(--color-border)',
                background: active ? group.bg : 'transparent',
                color: active ? group.fg : 'var(--color-text-muted)',
                opacity: active ? 1 : 0.58,
              }}
            >
              <span
                aria-hidden
                className="w-1.5 h-1.5 rounded-full"
                style={{ background: active ? group.fg : 'var(--color-text-placeholder)' }}
              />
              {CATEGORY_LABELS[category]}
            </button>
          )
        })}
      </div>
    </section>
  )
}

function FristenCalendarView({
  events,
  selectedYear,
  filingIndex,
  heute,
  naechsteIdx,
}: {
  events: FristEvent[]
  selectedYear: number
  filingIndex: Map<string, Filing>
  heute: string
  naechsteIdx: number
}) {
  const initial = useMemo(() => firstEventMonth(events, selectedYear), [events, selectedYear])
  const [scope, setScope] = useState<CalendarScope>('month')
  const [cursor, setCursor] = useState(initial)
  const [selectedIso, setSelectedIso] = useState(events[0]?.faellig ?? dateKey(selectedYear, 0, 1))

  useEffect(() => {
    setCursor(initial)
    setSelectedIso(events[0]?.faellig ?? dateKey(selectedYear, 0, 1))
  }, [events, initial, selectedYear])

  const eventsByDate = useMemo(() => {
    return events.reduce<Map<string, FristEvent[]>>((acc, event) => {
      const list = acc.get(event.faellig) ?? []
      list.push(event)
      acc.set(event.faellig, list)
      return acc
    }, new Map())
  }, [events])

  const selectedEvents = eventsByDate.get(selectedIso) ?? []
  const monthCells = buildMonthCells(cursor.year, cursor.month0)

  const goPrev = () => {
    if (scope === 'year') {
      setCursor((prev) => ({ ...prev, year: prev.year - 1 }))
      return
    }
    setCursor((prev) => {
      const next = prev.month0 === 0
        ? { year: prev.year - 1, month0: 11 }
        : { year: prev.year, month0: prev.month0 - 1 }
      setSelectedIso(dateKey(next.year, next.month0, 1))
      return next
    })
  }

  const goNext = () => {
    if (scope === 'year') {
      setCursor((prev) => ({ ...prev, year: prev.year + 1 }))
      return
    }
    setCursor((prev) => {
      const next = prev.month0 === 11
        ? { year: prev.year + 1, month0: 0 }
        : { year: prev.year, month0: prev.month0 + 1 }
      setSelectedIso(dateKey(next.year, next.month0, 1))
      return next
    })
  }

  const selectDate = (iso: string, inMonth: boolean) => {
    setSelectedIso(iso)
    if (!inMonth) {
      const [year, month] = iso.split('-').map(Number)
      setCursor({ year, month0: month - 1 })
    }
  }

  const monthEvents = (month0: number) => events.filter((event) => {
    return monthKey(event.faellig) === `${cursor.year}-${String(month0 + 1).padStart(2, '0')}`
  })

  return (
    <section className="flex flex-col gap-3">
      <div className="flex items-center justify-between gap-3 flex-wrap">
        <div>
          <p className="text-[12px]" style={{ color: 'var(--color-text-muted)' }}>
            {scope === 'month' ? 'Monatsansicht' : 'Jahresansicht'}
          </p>
          <h2 className="text-lg font-semibold" style={{ color: 'var(--color-text-primary)' }}>
            {scope === 'month' ? `${MONATE[cursor.month0]} ${cursor.year}` : cursor.year}
          </h2>
        </div>
        <div className="flex items-center gap-2 flex-wrap">
          <div
            className="inline-flex p-1 rounded-md"
            style={{ border: '1px solid var(--color-border)', background: 'var(--color-surface)' }}
          >
            <button
              type="button"
              onClick={() => setScope('month')}
              className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded text-[12px] cursor-pointer"
              style={{
                background: scope === 'month' ? 'var(--color-primary-600)' : 'transparent',
                color: scope === 'month' ? 'var(--color-cta-fg)' : 'var(--color-text-muted)',
              }}
            >
              <CalendarDays size={13} /> Monat
            </button>
            <button
              type="button"
              onClick={() => setScope('year')}
              className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded text-[12px] cursor-pointer"
              style={{
                background: scope === 'year' ? 'var(--color-primary-600)' : 'transparent',
                color: scope === 'year' ? 'var(--color-cta-fg)' : 'var(--color-text-muted)',
              }}
            >
              <CalendarRange size={13} /> Jahr
            </button>
          </div>
          <div
            className="inline-flex rounded-md overflow-hidden"
            style={{ border: '1px solid var(--color-border)' }}
          >
            <button
              type="button"
              onClick={goPrev}
              aria-label="Zurueck"
              className="grid place-items-center w-8 h-8 cursor-pointer"
              style={{ background: 'var(--color-surface)', color: 'var(--color-text-primary)' }}
            >
              <ChevronLeft size={16} />
            </button>
            <button
              type="button"
              onClick={goNext}
              aria-label="Weiter"
              className="grid place-items-center w-8 h-8 cursor-pointer"
              style={{ background: 'var(--color-surface)', color: 'var(--color-text-primary)' }}
            >
              <ChevronRight size={16} />
            </button>
          </div>
        </div>
      </div>

      {scope === 'month' ? (
        <div className="grid gap-3 xl:grid-cols-[minmax(0,1fr)_320px]">
          <div className="min-w-0">
            <div className="grid grid-cols-7 gap-1.5 mb-1.5">
              {WEEKDAYS_SHORT.map((day) => (
                <div key={day} className="text-center text-[11px] font-medium" style={{ color: 'var(--color-text-muted)' }}>
                  {day}
                </div>
              ))}
            </div>
            <div className="grid grid-cols-7 gap-1.5">
              {monthCells.map((cell) => {
                const dayEvents = eventsByDate.get(cell.iso) ?? []
                const active = selectedIso === cell.iso
                const primaryGroup = dayEvents[0] ? GROUP_META[categoryForEvent(dayEvents[0])] : null
                return (
                  <button
                    key={cell.iso}
                    type="button"
                    onClick={() => selectDate(cell.iso, cell.inMonth)}
                    className="min-h-[92px] rounded-md p-2 text-left cursor-pointer flex flex-col gap-1.5 overflow-hidden"
                    style={{
                      ...(primaryGroup ? groupSurfaceStyle(primaryGroup, { active }) : {
                        border: active ? '1px solid var(--color-primary-600)' : '1px solid var(--color-border)',
                        background: active ? 'var(--color-primary-50)' : 'var(--color-surface)',
                      }),
                      opacity: cell.inMonth ? 1 : 0.46,
                      boxShadow: active ? 'inset 0 0 0 1px var(--color-primary-600)' : 'none',
                    }}
                  >
                    <span className="flex items-center justify-between gap-1">
                      <span className="text-[12px] font-semibold" style={{ color: 'var(--color-text-primary)' }}>
                        {cell.day}
                      </span>
                      {dayEvents.length > 0 && (
                        <span
                          className="grid place-items-center min-w-5 h-5 px-1 rounded-full text-[10px] font-semibold"
                          style={{ background: 'var(--color-primary-600)', color: 'var(--color-cta-fg)' }}
                        >
                          {dayEvents.length}
                        </span>
                      )}
                    </span>
                    <span className="flex flex-col gap-1 min-w-0">
                      {dayEvents.slice(0, 2).map((event) => (
                        <GroupChip key={eventKey(event)} group={GROUP_META[categoryForEvent(event)]}>
                          {GROUP_META[categoryForEvent(event)].short}
                        </GroupChip>
                      ))}
                      {dayEvents.length > 2 && (
                        <span className="text-[11px]" style={{ color: 'var(--color-text-muted)' }}>
                          +{dayEvents.length - 2} weitere
                        </span>
                      )}
                    </span>
                  </button>
                )
              })}
            </div>
          </div>

          <aside
            className="rounded-lg p-3 flex flex-col gap-2 xl:sticky xl:top-4"
            style={{ border: '1px solid var(--color-border)', background: 'var(--color-surface)', color: 'var(--color-text-primary)' }}
          >
            <div>
              <p className="text-[12px]" style={{ color: 'var(--color-text-muted)' }}>
                {fmtDatum(selectedIso)}
              </p>
              <h3 className="text-sm font-semibold" style={{ color: 'var(--color-text-primary)' }}>
                {selectedEvents.length} {selectedEvents.length === 1 ? 'Termin' : 'Termine'}
              </h3>
            </div>
            {selectedEvents.length === 0 ? (
              <p className="text-[13px]" style={{ color: 'var(--color-text-muted)' }}>
                Fuer diesen Tag sind keine Steuertermine eingetragen.
              </p>
            ) : (
              selectedEvents.map((event) => {
                const filing = filingForEvent(event, filingIndex)
                const originalIdx = events.findIndex((e) => e === event)
                return (
                  <FristCard
                    key={eventKey(event)}
                    event={event}
                    vergangen={event.faellig < heute}
                    naechste={originalIdx === naechsteIdx}
                    filing={filing}
                  />
                )
              })
            )}
          </aside>
        </div>
      ) : (
        <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
          {MONATE.map((monat, month0) => {
            const list = monthEvents(month0)
            return (
              <button
                key={monat}
                type="button"
                onClick={() => {
                  setScope('month')
                  setCursor({ year: cursor.year, month0 })
                  setSelectedIso(list[0]?.faellig ?? dateKey(cursor.year, month0, 1))
                }}
                className="rounded-lg p-3 text-left flex flex-col gap-2 cursor-pointer"
                style={{ border: '1px solid var(--color-border)', background: 'var(--color-surface)' }}
              >
                <span className="flex items-center justify-between gap-2">
                  <span className="text-sm font-semibold" style={{ color: 'var(--color-text-primary)' }}>{monat}</span>
                  <span className="text-[11px]" style={{ color: 'var(--color-text-muted)' }}>{list.length}</span>
                </span>
                {list.length === 0 ? (
                  <span className="text-[12px]" style={{ color: 'var(--color-text-muted)' }}>Keine Termine</span>
                ) : (
                  <span className="flex flex-col gap-1">
                    {list.slice(0, 3).map((event) => (
                      <span
                        key={eventKey(event)}
                        className="flex gap-2 text-[12px] items-start rounded-[var(--radius-sm)] px-1.5 py-1"
                        style={groupSurfaceStyle(GROUP_META[categoryForEvent(event)])}
                      >
                        <span className="mt-0.5">
                          <GroupChip group={GROUP_META[categoryForEvent(event)]} dense>
                            {GROUP_META[categoryForEvent(event)].short}
                          </GroupChip>
                        </span>
                        <span className="tabular-nums font-medium" style={{ color: 'var(--color-text-primary)' }}>
                          {fmtKurz(event.faellig).slice(0, 5)}
                        </span>
                        <span className="truncate" style={{ color: 'var(--color-text-muted)' }}>
                          {event.titel}
                        </span>
                      </span>
                    ))}
                    {list.length > 3 && (
                      <span className="text-[12px]" style={{ color: 'var(--color-text-muted)' }}>
                        +{list.length - 3} weitere
                      </span>
                    )}
                  </span>
                )}
              </button>
            )
          })}
        </div>
      )}
    </section>
  )
}

export default function Page() {
  const selectedYear = useAppStore((s) => s.selectedYear)
  const { data, isLoading, isError, error } = useCompanyProfileQuery()
  // Einzige Fristenquelle: fristen.yaml. Nur wenn sie nicht lesbar ist, greift der
  // markierte Rückfall auf die aus den Stammdaten berechneten Termine (+ tax_filing).
  const quelleQuery = useFristenQuelleQuery()
  // Nach einem fehlgeschlagenen Refetch behält react-query die letzten Daten: dann bleibt
  // die Quelle maßgeblich (mit Hinweis), statt Rückfall-Banner über Quelldaten zu legen.
  const ausQuelle = quelleQuery.data !== undefined
  const rueckfall = !ausQuelle && quelleQuery.isError
  const filingsQuery = useFilingsQuery(selectedYear)
  const [viewMode, setViewMode] = useState<ViewMode>('list')
  const [categoryFilters, setCategoryFilters] = useState<FilterState>(() => allFiltersOn())
  const [statusFilters, setStatusFilters] = useState<StatusFilterState>(() => allStatusFiltersOn())

  const plan = useMemo(
    () => quelleQuery.data
      ? planAusQuelle(quelleQuery.data, selectedYear)
      : buildFristenplan((data?.profile ?? null) as FristenProfil | null, selectedYear),
    [quelleQuery.data, data, selectedYear],
  )
  // Im Rückfall braucht die Seite die Stammdaten; mit Quelle nicht.
  const laedt = quelleQuery.isPending || (rueckfall && isLoading)
  const stammdatenFehler = rueckfall && isError
  const filingIndex = useMemo(
    () => buildFilingIndex(filingsQuery.data?.filings ?? []),
    [filingsQuery.data],
  )

  // Naechste anstehende Frist = erste OFFENE mit Faelligkeit >= heute (Events sind sortiert).
  const heute = heuteISO()
  const categoryEvents = useMemo(
    () => filterCategoryEvents(plan.events, categoryFilters),
    [plan.events, categoryFilters],
  )
  const visibleEvents = useMemo(
    () => filterEvents(plan.events, categoryFilters, statusFilters, filingIndex, heute),
    [plan.events, categoryFilters, statusFilters, filingIndex, heute],
  )
  const naechsteIdx = visibleEvents.findIndex(
    (e) => {
      if (e.faellig < heute) return false
      return !eventIsDone(e, filingIndex)
    },
  )

  // Status-Resolver fuer den Export: reuse des bestehenden filingIndex + filingKey +
  // fristPeriod (keine zweite Join-Logik). Genau die angezeigten Fristen (visibleEvents,
  // selectedYear) werden exportiert - read-only, ohne neue Berechnung.
  const filingFor = (e: FristEvent): Filing | undefined => {
    return filingForEvent(e, filingIndex)
  }
  // Export erst freigeben, wenn der Abgabe-Status WIRKLICH geladen ist. Solange
  // useFilingsQuery laedt (oder fehlschlaegt), ist filingIndex leer - ein Export wuerde
  // erledigte Fristen faelschlich als "offen" ausweisen (CSV) bzw. das (erledigt)-Suffix
  // (ICS) weglassen und damit eine dauerhaft falsche Datei erzeugen (Datenwahrheit).
  // Mit Quelle steht der Status bereits in den Events (kein tax_filing-Join nötig).
  const exportReady = ausQuelle || (rueckfall && filingsQuery.isSuccess)
  function handleExportIcs() {
    if (!exportReady) return
    downloadIcs(icsFilename(selectedYear), toICS(visibleEvents, { filingFor }))
  }
  function handleExportCsv() {
    if (!exportReady) return
    downloadCsv(csvFilename(selectedYear), toCSV(visibleEvents, { filingFor }))
  }

  function handleLandFilter(land: LandFilter) {
    setCategoryFilters((prev) => toggleFilterGroup(prev, land))
  }

  function handleToggleCategory(category: CategoryFilter) {
    setCategoryFilters((prev) => ({ ...prev, [category]: !prev[category] }))
  }

  function handleToggleStatus(status: StatusFilter) {
    setStatusFilters((prev) => {
      if (status === 'all') {
        const next = !allStatusSelected(prev)
        return { open: next, done: next, overdue: next }
      }
      return { ...prev, [status]: !prev[status] }
    })
  }

  return (
    <PageContainer
      title="Steuerkalender"
      description={ausQuelle
        ? `Fristen ${selectedYear} aus der einzigen Fristenquelle fristen.yaml (Jahr über die Topbar umschaltbar)`
        : `Abgabefristen ${selectedYear} - aus den Firmen-Stammdaten abgeleitet (Jahr ueber die Topbar umschaltbar)`}
    >
      {laedt && (
        <p className="text-sm" style={{ color: 'var(--color-text-muted)' }}>Lade Fristenquelle...</p>
      )}
      {stammdatenFehler && (
        <p className="text-sm" style={{ color: 'var(--color-danger)' }}>Fehler: {(error as Error)?.message}</p>
      )}

      {!laedt && !stammdatenFehler && (
        <div className="flex flex-col gap-6 max-w-[1180px]">
          {ausQuelle && quelleQuery.data ? (
            <div
              className="flex gap-2.5 p-3 rounded text-[13px]"
              style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)', color: 'var(--color-text-muted)' }}
            >
              <Info size={16} style={{ flexShrink: 0, marginTop: 1 }} />
              <span>
                <strong style={{ color: 'var(--color-text-primary)' }}>Termine und Status</strong> stammen aus der
                einzigen Fristenquelle <strong style={{ color: 'var(--color-text-primary)' }}>fristen.yaml</strong>{' '}
                (DATEV-Ablage, Stand {fmtStand(quelleQuery.data.stand)}). Gepflegt wird dort; FYNESTRA zeigt nur an und
                reicht nichts selbst ein.
                {quelleQuery.isError && (
                  <span style={{ color: 'var(--color-danger)' }}>
                    {' '}Aktualisierung fehlgeschlagen ({(quelleQuery.error as Error | null)?.message}), angezeigt wird der zuletzt gelesene Stand.
                  </span>
                )}
              </span>
            </div>
          ) : (
          <>
          <div
            className="flex gap-2.5 p-3 rounded text-[13px]"
            style={{ background: 'var(--color-surface)', border: '1px solid var(--color-danger)', color: 'var(--color-text-primary)' }}
          >
            <AlertTriangle size={16} style={{ flexShrink: 0, marginTop: 1, color: 'var(--color-danger)' }} />
            <span>
              <strong>Rückfall:</strong> Die Fristenquelle fristen.yaml ist nicht lesbar
              ({(quelleQuery.error as Error | null)?.message ?? 'unbekannter Fehler'}). Angezeigt werden die aus den
              Stammdaten berechneten Termine, nicht die gepflegte Fristenliste.
            </span>
          </div>
          {/* Ehrlicher Rahmen: Termine berechnet, Status manuell gepflegt. */}
          <div
            className="flex gap-2.5 p-3 rounded text-[13px]"
            style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)', color: 'var(--color-text-muted)' }}
          >
            <Info size={16} style={{ flexShrink: 0, marginTop: 1 }} />
            <span>
              Die <strong style={{ color: 'var(--color-text-primary)' }}>Termine</strong> werden berechnet. Einen{' '}
              <strong style={{ color: 'var(--color-text-primary)' }}>Abgabe-/Zahlungs-Status</strong> setzt FYNESTRA
              auch im Rückfall nicht: gepflegt wird er nur in fristen.yaml. Sichtbar sind lediglich frühere
              Markierungen. FYNESTRA reicht nicht selbst ein - die Abgabe erfolgt über die Steuerberaterin bzw. die
              jeweiligen Portale.
            </span>
          </div>
          </>
          )}

          {rueckfall && filingsQuery.isError && (
            <p className="text-[13px]" style={{ color: 'var(--color-danger)' }}>
              Frühere Markierungen konnten nicht geladen werden.
            </p>
          )}

          {plan.hinweise.length > 0 && (
            <ul className="flex flex-col gap-1 text-[13px]" style={{ color: 'var(--color-text-muted)' }}>
              {plan.hinweise.map((h, i) => (
                <li key={i}>{h}</li>
              ))}
            </ul>
          )}

          {plan.events.length > 0 && (
            <FristenFilters
              events={plan.events}
              categories={categoryFilters}
              onToggleGroup={handleLandFilter}
              onToggleCategory={handleToggleCategory}
            />
          )}

          {plan.events.length > 0 && (
            <FristenStatusSummary
              totalEvents={plan.events}
              baseEvents={categoryEvents}
              events={visibleEvents}
              statusFilters={statusFilters}
              filingIndex={filingIndex}
              heute={heute}
              mitFilingStatus={!ausQuelle}
              onToggleStatus={handleToggleStatus}
            />
          )}

          {plan.events.length > 0 && (
            // Dezenter Export der aktuell angezeigten Jahres-Fristen (read-only): iCal
            // fuer den Kalender, CSV fuer Tabelle/StB. Exportiert exakt visibleEvents.
            <div className="flex items-center gap-2 flex-wrap -mb-2">
              <div className="flex items-center gap-2 flex-wrap">
                <span className="text-[12px]" style={{ color: 'var(--color-text-muted)' }}>
                  Ausgewählte Abgaben {selectedYear} exportieren:
                </span>
                <button
                  type="button"
                  onClick={handleExportIcs}
                  disabled={!exportReady}
                  className="text-[12px] px-2.5 py-1 rounded-md cursor-pointer inline-flex items-center gap-1.5 disabled:opacity-50 disabled:cursor-not-allowed"
                  style={{ border: '1px solid var(--color-border)', background: 'var(--color-surface)', color: 'var(--color-text-primary)' }}
                >
                  <CalendarDays size={13} /> Kalender (.ics)
                </button>
                <button
                  type="button"
                  onClick={handleExportCsv}
                  disabled={!exportReady}
                  className="text-[12px] px-2.5 py-1 rounded-md cursor-pointer inline-flex items-center gap-1.5 disabled:opacity-50 disabled:cursor-not-allowed"
                  style={{ border: '1px solid var(--color-border)', background: 'var(--color-surface)', color: 'var(--color-text-primary)' }}
                >
                  <Table2 size={13} /> Tabelle (.csv)
                </button>
                <div
                  className="inline-flex p-1 rounded-md"
                  style={{ border: '1px solid var(--color-border)', background: 'var(--color-surface)' }}
                >
                  <button
                    type="button"
                    onClick={() => setViewMode('list')}
                    className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded text-[12px] cursor-pointer"
                    style={{
                      background: viewMode === 'list' ? 'var(--color-primary-600)' : 'transparent',
                      color: viewMode === 'list' ? 'var(--color-cta-fg)' : 'var(--color-text-muted)',
                    }}
                  >
                    <List size={13} /> Liste
                  </button>
                  <button
                    type="button"
                    onClick={() => setViewMode('calendar')}
                    className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded text-[12px] cursor-pointer"
                    style={{
                      background: viewMode === 'calendar' ? 'var(--color-primary-600)' : 'transparent',
                      color: viewMode === 'calendar' ? 'var(--color-cta-fg)' : 'var(--color-text-muted)',
                    }}
                  >
                    <CalendarDays size={13} /> Kalender
                  </button>
                </div>
                {rueckfall && filingsQuery.isLoading && (
                  <span className="text-[11px]" style={{ color: 'var(--color-text-muted)' }}>
                    (Status wird geladen...)
                  </span>
                )}
              </div>
            </div>
          )}

          {plan.events.length > 0 ? (
            visibleEvents.length === 0 ? (
              <p className="text-sm" style={{ color: 'var(--color-text-muted)' }}>
                Keine Termine fuer die aktuelle Filterauswahl.
              </p>
            ) : (
            viewMode === 'calendar' ? (
              <FristenCalendarView
                events={visibleEvents}
                selectedYear={selectedYear}
                filingIndex={filingIndex}
                heute={heute}
                naechsteIdx={naechsteIdx}
              />
            ) : (
              <div className="flex flex-col gap-2.5 max-w-[820px]">
                {visibleEvents.map((e, i) => {
                  const filing = filingForEvent(e, filingIndex)
                  return (
                    <FristCard
                      key={eventKey(e)}
                      event={e}
                      vergangen={e.faellig < heute}
                      naechste={i === naechsteIdx}
                      filing={filing}
                    />
                  )
                })}
              </div>
            )
            )
          ) : (
            plan.hinweise.length === 0 && (
              <p className="text-sm" style={{ color: 'var(--color-text-muted)' }}>
                {ausQuelle
                  ? `Für ${selectedYear} enthält fristen.yaml keine Fristen.`
                  : `Fuer ${selectedYear} sind aus den Stammdaten keine laufenden Fristen abzuleiten.`}
              </p>
            )
          )}

          {/* Transparente "folgt"-Sektion: bewusst nicht berechnete Pflichten. */}
          {plan.folgt.length > 0 && (
            <section className="flex flex-col gap-2 pt-2">
              <h2 className="text-sm font-semibold" style={{ color: 'var(--color-text-primary)' }}>
                Nicht im Kalender (folgt / ueber Steuerberaterin)
              </h2>
              <ul className="list-disc pl-5 flex flex-col gap-1 text-[13px]" style={{ color: 'var(--color-text-muted)' }}>
                {plan.folgt.map((f, i) => (
                  <li key={i}>{f}</li>
                ))}
              </ul>
            </section>
          )}
        </div>
      )}
    </PageContainer>
  )
}
