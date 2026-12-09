import type { SteuerpaketAuthority, SteuerpaketPeriodOption, SteuerpaketPreview } from '@/lib/api/steuerpaket'
import type { UvaCorrectionHint, UvaKennzahlen, UvaLineResult, UvaSelectionId, UvaSelectionResult } from './types'
import { uvaLineDefinitions } from './uvaData'

const roundCurrency = (value: number) => Number(value.toFixed(2))

const MONATE = ['Januar', 'Februar', 'März', 'April', 'Mai', 'Juni', 'Juli', 'August', 'September', 'Oktober', 'November', 'Dezember']

// Endmonat (1-12) einer Periode: Quartal -> letzter Monat, Monat -> der Monat selbst.
function periodEndMonth(id: UvaSelectionId): number {
  const part = id.split('-')[1] ?? ''
  return part.startsWith('Q') ? Number(part.slice(1)) * 3 : Number(part)
}

// Sprechendes Label: '2026-01' -> 'Januar 2026', '2026-Q1' -> 'Q1 2026'. Eine Wahrheit fuer alle
// Perioden-Anzeigen (Auswahl, Detail-Header, Historie), statt mehrfach hartkodierter Maps.
export function periodLabel(id: UvaSelectionId): string {
  const [year, part] = id.split('-')
  if (!part) return id
  if (part.startsWith('Q')) return `Q${part.slice(1)} ${year}`
  const m = Number(part)
  return m >= 1 && m <= 12 ? `${MONATE[m - 1]} ${year}` : id
}

// UStVA-Abgabefrist: 10. des Folgemonats nach Periodenende, mit aktiver Dauerfristverlaengerung
// (+1 Monat) -> 10. des uebernaechsten Monats. Generisch fuer Monat UND Quartal.
export function filingDueLabel(id: UvaSelectionId): string {
  const year = Number(id.split('-')[0])
  const end = periodEndMonth(id)
  if (!Number.isFinite(year) || !(end >= 1 && end <= 12)) return 'Frist siehe ELSTER'
  let dueMonth = end + 2
  let dueYear = year
  if (dueMonth > 12) {
    dueMonth -= 12
    dueYear += 1
  }
  return `Frist 10.${String(dueMonth).padStart(2, '0')}.${dueYear} (mit Dauerfristverlaengerung)`
}

// Liest einen numerischen Wert aus dem rechner_case-Output (Record<string, unknown>).
function rechnerValue(output: Record<string, unknown> | undefined, key: string): number {
  const value = output?.[key]
  return typeof value === 'number' && Number.isFinite(value) ? value : 0
}

const authValue = (value: number | null | undefined): number =>
  typeof value === 'number' && Number.isFinite(value) ? value : 0

interface UvaValues {
  netRevenue: number
  outputTax: number
  kz66: number
  kz62: number
  kz67: number
  kz61: number
  inputTax: number
  payable: number
}

// Leitet die UStVA-Kennzahlen aus dem Steuerpaket-Preview ab - identisches authority-vs-live-
// Muster wie die /steuerpaket-Seite (eine Wahrheit):
//   eingereicht (final) -> ustva_authority (gemeldete, ggf. bezahlte Zahlen)
//   vorlaeufig          -> rechner_cases[0].output (Live-Rollup)
// outputTax ist die GESAMT geschuldete USt (Kz81/86 + § 13b + i.g. Erwerb), damit
// outputTax - inputTax == payable aufgeht. Einfuhr-USt (Kz62) gibt es nur eingereicht aus
// der authority; der Live-Rollup berechnet sie nicht (ehrlich 0 statt geraten).
function deriveUvaValues(preview: SteuerpaketPreview): UvaValues {
  const isFinal = preview.truth_status === 'final'
  const auth: SteuerpaketAuthority | null | undefined = preview.authority
  const rc = preview.rechner_cases?.[0]?.output as Record<string, unknown> | undefined

  if (isFinal && auth) {
    const kz66 = authValue(auth.kz66_vorsteuer)
    const kz62 = authValue(auth.kz62_vorsteuer)
    const kz67 = authValue(auth.kz67)
    const kz61 = authValue(auth.kz61)
    return {
      netRevenue: authValue(auth.kz81_base),
      outputTax: authValue(auth.kz37_summe_ust),
      kz66,
      kz62,
      kz67,
      kz61,
      inputTax: roundCurrency(kz66 + kz62 + kz67 + kz61),
      payable: authValue(auth.kz83_zahllast),
    }
  }

  // Live-Rollup: Backend-Feld 'vorsteuer_kz62' traegt den i.g.-Erwerb-Abzug (Kz61),
  // nicht die Einfuhr-USt - daher als kz61 gefuehrt, Kz62 bleibt 0 (keine Live-Quelle).
  const kz66 = rechnerValue(rc, 'vorsteuer_kz66')
  const kz67 = rechnerValue(rc, 'vorsteuer_kz67')
  const kz61 = rechnerValue(rc, 'vorsteuer_kz62')
  return {
    netRevenue: rechnerValue(rc, 'einnahmen_netto'),
    outputTax: rechnerValue(rc, 'ausgangs_ust'),
    kz66,
    kz62: 0,
    kz67,
    kz61,
    inputTax: roundCurrency(kz66 + kz67 + kz61),
    payable: rechnerValue(rc, 'ust_zahllast'),
  }
}

const zahlenJeKz = (value: unknown): Record<string, number> | null =>
  value && typeof value === 'object' && Object.values(value).every((v) => typeof v === 'number' && Number.isFinite(v))
    ? (value as Record<string, number>)
    : null

// Kennzahl-Aufschlüsselung des Live-Rollups (rechner.py ustva_kennzahlen). Eingereichte Perioden
// haben keine: ustva_authority speichert Kz46/47 und Kz86 nicht, eine Datei daraus wäre unvollständig.
function readKennzahlen(preview: SteuerpaketPreview): UvaKennzahlen | null {
  if (preview.truth_status === 'final') return null
  const output = preview.rechner_cases?.[0]?.output as Record<string, unknown> | undefined
  const raw = output?.ustva_kennzahlen as Record<string, unknown> | undefined
  const bemessung = zahlenJeKz(raw?.bemessung)
  const steuer = zahlenJeKz(raw?.steuer)
  const abziehbar = zahlenJeKz(raw?.abziehbar)
  return bemessung && steuer && abziehbar ? { bemessung, steuer, abziehbar } : null
}

function buildLines(values: UvaValues): UvaLineResult[] {
  return uvaLineDefinitions.map((definition) => {
    if (definition.basePosition === '81') {
      return { ...definition, baseAmount: roundCurrency(values.netRevenue), taxAmount: roundCurrency(values.outputTax) }
    }
    if (definition.taxPosition === '66') return { ...definition, baseAmount: 0, taxAmount: roundCurrency(values.kz66) }
    if (definition.taxPosition === '62') return { ...definition, baseAmount: 0, taxAmount: roundCurrency(values.kz62) }
    if (definition.taxPosition === '67') return { ...definition, baseAmount: 0, taxAmount: roundCurrency(values.kz67) }
    if (definition.taxPosition === '61') return { ...definition, baseAmount: 0, taxAmount: roundCurrency(values.kz61) }
    return { ...definition, baseAmount: 0, taxAmount: 0 }
  })
}

// ELSTER-Bemessungsgrundlagen sind auf volle Euro abgerundet; Steuerabweichungen unter 1 EUR
// sind Rundung, kein Berichtigungsbefund.
const CORRECTION_TOLERANCE_EUR = 1

// Eingereicht gegen Live-Rechnung (nur final, nur wenn das Backend einen Vergleich derselben
// Periode liefert). Einfuhr-USt (Kz62) hat keine Live-Quelle und wird vor dem Vergleich
// herausgerechnet, sonst entstünde ein Scheinbefund in jeder Periode mit EUSt.
function buildCorrectionHints(preview: SteuerpaketPreview): UvaCorrectionHint[] {
  const cmp = preview.truth_status === 'final' ? preview.live_comparison : null
  if (!cmp) return []
  // Nur die Zahllast ist bekannt (Formular fehlt): einzig belastbarer Vergleich ist die Zahllast.
  if (preview.authority?.kz37_summe_ust == null) {
    const zahllast = { label: 'Zahllast', filed: cmp.authority.ust_zahllast, live: cmp.live.ust_zahllast }
    return Math.abs(roundCurrency(zahllast.filed - zahllast.live)) >= CORRECTION_TOLERANCE_EUR ? [zahllast] : []
  }
  const kz62 = authValue(preview.authority?.kz62_vorsteuer)
  const rows: UvaCorrectionHint[] = [
    { label: 'Umsatzsteuer', filed: cmp.authority.ausgangs_ust, live: cmp.live.ausgangs_ust },
    {
      label: kz62 ? 'Vorsteuer ohne Kz.62 (keine Live-Quelle)' : 'Vorsteuer',
      filed: roundCurrency(cmp.authority.vorsteuer - kz62),
      live: cmp.live.vorsteuer,
    },
  ]
  return rows.filter((row) => Math.abs(roundCurrency(row.filed - row.live)) >= CORRECTION_TOLERANCE_EUR)
}

export function buildUvaSelectionFromPreview(
  selectionId: UvaSelectionId,
  preview: SteuerpaketPreview,
): UvaSelectionResult {
  const values = deriveUvaValues(preview)
  // Monat einer Quartalsmeldung: das Backend liefert den Quartalsdatensatz mit dessen Label.
  const filedQuarter = preview.truth_status === 'final' && preview.authority && preview.authority.period_label !== selectionId
    ? preview.authority.period_label
    : null
  // Eingereicht, aber ohne Summe Umsatzsteuer (Kz37): nur die Zahllast ist bekannt.
  const filedValuesUnknown = preview.truth_status === 'final' && preview.authority?.kz37_summe_ust == null
  return {
    id: selectionId,
    // Label trägt die Kennzeichnung in Überschrift, CSV, Excel und Druck.
    label: filedQuarter
      ? `${periodLabel(selectionId)} - Quartalsmeldung ${periodLabel(filedQuarter)}`
      : filedValuesUnknown
        ? `${periodLabel(selectionId)} - nur Zahllast bekannt (Formular fehlt)`
        : periodLabel(selectionId),
    netRevenue: roundCurrency(values.netRevenue),
    outputTax: roundCurrency(values.outputTax),
    invoiceInputTax: roundCurrency(values.kz66),
    importInputTax: roundCurrency(values.kz62),
    reverseChargeInputTax: roundCurrency(values.kz67),
    igErwerbInputTax: roundCurrency(values.kz61),
    inputTax: roundCurrency(values.inputTax),
    payable: roundCurrency(values.payable),
    filingDueLabel: filingDueLabel(filedQuarter ?? selectionId),
    truthStatus: preview.truth_status,
    truthLabel: preview.truth_label,
    truthSourceLabel: preview.truth_status === 'final'
      ? `${preview.authority?.source_label ?? 'Eingereichte UStVA'}${filedQuarter ? `, eingereicht als Quartal ${periodLabel(filedQuarter)}` : ''}`
      : 'Live-Rollup aus erfassten Belegen (noch nicht eingereicht)',
    filedAsQuarterLabel: filedQuarter ? periodLabel(filedQuarter) : null,
    filedValuesUnknown,
    correctionHints: buildCorrectionHints(preview),
    kennzahlen: readKennzahlen(preview),
    lines: buildLines(values),
  }
}

// Monate einer eingereichten Quartalsmeldung sind auch ohne erfasste Belege wählbar; sie zeigen die
// Quartalswerte (Preview mit monat_aus_quartal). Selbst sind sie nicht eingereicht (authority_final false).
export function withQuarterCoveredMonths(periods: SteuerpaketPeriodOption[]): SteuerpaketPeriodOption[] {
  const monthIds = new Set(periods.filter((p) => p.kind === 'month').map((p) => p.id))
  const covered = periods
    .filter((p) => p.kind === 'quarter' && p.authority_final && p.quarter)
    .flatMap((q) => [1, 2, 3].map((i) => ({ q, month: ((q.quarter as number) - 1) * 3 + i })))
    .map(({ q, month }) => ({ q, month, id: `${q.year}-${String(month).padStart(2, '0')}` }))
    .filter(({ id }) => !monthIds.has(id))
    .map(({ q, month, id }): SteuerpaketPeriodOption => ({
      ...q,
      id,
      kind: 'month',
      month,
      quarter: null,
      record_count: 0,
      matcher_record_count: 0,
      detail: `in Quartalsmeldung ${q.id}`,
      authority_final: false,
      zahllast: null,
      zahllast_final: false,
    }))
  return [...periods, ...covered]
}
