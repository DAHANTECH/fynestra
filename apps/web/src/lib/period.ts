import type { Period, PeriodParams } from '@/lib/api/taxReport'

// Gemeinsame Perioden-Wahrheit fuer alle Module, die den periodengefilterten
// tax-report-Endpoint nutzen (reports, tax-package). Eine Quelle, kein Duplikat.

export const MONATE = ['Januar', 'Februar', 'März', 'April', 'Mai', 'Juni',
  'Juli', 'August', 'September', 'Oktober', 'November', 'Dezember']

export type Granularitaet = 'gesamt' | 'jahr' | 'quartal' | 'monat'

export const GRAN_LABEL: Record<Granularitaet, string> = {
  gesamt: 'Gesamt', jahr: 'Jahr', quartal: 'Quartal', monat: 'Monat',
}

/**
 * Baut die Query-Params aus der lokalen Granularitaet + dem (globalen) Jahr.
 * 'gesamt' -> undefined (= all-time, kein Filter). Jahr kommt aus dem globalen
 * selectedYear (eine Year-Wahrheit), Quartal/Monat sind die lokale Verfeinerung.
 */
export function buildPeriodParams(
  granularitaet: Granularitaet,
  year: number,
  quartal: number,
  monat: number,
): PeriodParams | undefined {
  switch (granularitaet) {
    case 'gesamt': return undefined
    case 'jahr': return { year }
    case 'quartal': return { year, quarter: quartal }
    case 'monat': return { year, month: monat }
  }
}

/** Menschlich lesbarer Zeitraum aus dem period-Echo der Antwort. */
export function periodLabel(p: Period): string {
  if (!p.scoped) return 'kumuliert über alle erfassten Jahre'
  if (p.month) return `${MONATE[p.month - 1]} ${p.year}`
  if (p.quarter) return `Quartal ${p.quarter}/${p.year}`
  return `Jahr ${p.year}`
}

// Übergabe des Voranmeldezeitraums vom Steuerpaket an die UVA-Seite (ELSTER-Export).
// Beide Seiten benutzen dasselbe Zeitraumformat der Steuerpaket-Vorschau: '2026-Q2' oder '2026-06'.
const UVA_PERIODE_PARAM = 'periode'
const UVA_PERIODE_FORMAT = /^\d{4}-(Q[1-4]|0[1-9]|1[0-2])$/

/** Link zur UVA-Seite mit vorgewähltem Zeitraum. */
export function uvaSeiteLink(zeitraum: string): string {
  return `/umsatzsteuer-voranmeldung?${UVA_PERIODE_PARAM}=${encodeURIComponent(zeitraum)}`
}

/** Übergebener Zeitraum aus den Suchparametern der UVA-Seite; null ohne oder bei ungültigem Wert. */
export function uvaPeriodeAusSuche(suche: URLSearchParams): string | null {
  const wert = suche.get(UVA_PERIODE_PARAM)
  return wert && UVA_PERIODE_FORMAT.test(wert) ? wert : null
}

/** Query-Params des tax-report-Fensters für einen Zeitraum ('2026-Q2' oder '2026-06'). */
export function zeitraumParams(zeitraum: string): PeriodParams | null {
  if (!UVA_PERIODE_FORMAT.test(zeitraum)) return null
  const year = Number(zeitraum.slice(0, 4))
  const rest = zeitraum.slice(5)
  return rest.startsWith('Q') ? { year, quarter: Number(rest.slice(1)) } : { year, month: Number(rest) }
}

/** Link zur Einnahmen-Klärung, gefiltert auf einen Zeitraum (gleiches Format und Param wie die UVA-Seite). */
export function einnahmenKlaerungLink(zeitraum: string): string {
  return `/einnahmen-klaerung?${UVA_PERIODE_PARAM}=${encodeURIComponent(zeitraum)}`
}

// Sprung zur Klärungsmaske eines Monats auf der Steuerpaket-Seite (Tab Deutschland, Einzelmonate).
const KLAERUNG_PARAM = 'klaerung'
const MONAT_FORMAT = /^\d{4}-(0[1-9]|1[0-2])$/

/** Link zur Klärungsmaske eines Monats ('2026-08'). */
export function steuerpaketKlaerungLink(monat: string): string {
  return `/steuerpaket?${KLAERUNG_PARAM}=${encodeURIComponent(monat)}`
}

/** Übergebener Klärungsmonat der Steuerpaket-Seite; null ohne oder bei ungültigem Wert. */
export function klaerungMonatAusSuche(suche: URLSearchParams): { year: number; month: number } | null {
  const wert = suche.get(KLAERUNG_PARAM)
  if (!wert || !MONAT_FORMAT.test(wert)) return null
  return { year: Number(wert.slice(0, 4)), month: Number(wert.slice(5)) }
}
