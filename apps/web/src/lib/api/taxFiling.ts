import { useQuery } from '@tanstack/react-query'
import { apiClient, apiUrl } from './client'

// Frühere Abgabe-/Erledigt-Markierungen je Steuerfrist, nur noch LESEND. Der Status wird
// ausschließlich in fristen.yaml gepflegt; die Oberfläche markiert nichts mehr (Markier-,
// Aufheben- und Upload-Code entfernt 09.12.2026). Angezeigt werden alte Markierungen und
// ihre Nachweise im Kalender-Rückfall und auf der Abgabeseite.
//
// filingKey() ist rein der client-seitige Join-Schlüssel (Map: gespeicherte Filings <->
// Fristen) und wird auf beiden Seiten aus denselben Strukturfeldern gebildet.

export type FilingCountry = 'DE' | 'AT'
export type FilingKind =
  | 'uva'
  | 'oss'
  | 'gewst_vz'
  | 'est_vz'
  | 'erk_est'
  | 'erk_ust'
  | 'erk_gewst'
  | 'at_uva'
  | 'at_datenfrist'
export type FilingPeriodKind = 'monat' | 'quartal' | 'jahr'
export type FilingStatus = 'eingereicht' | 'bezahlt'

/** Strukturierte Periode einer Frist - identisch in Kalender (uva/oss/gewst) und Cockpit (uva). */
export interface FilingPeriod {
  country: FilingCountry
  kind: FilingKind
  periodYear: number
  periodKind: FilingPeriodKind
  periodIndex: number
}

/** Eine gespeicherte Status-Zeile, wie sie das Backend zurueckgibt. */
export interface Filing {
  idempotenz_key: string
  country: FilingCountry
  kind: FilingKind
  period_year: number
  period_kind: FilingPeriodKind
  period_index: number
  /** Legacy-Kompatibilitaet: bei Doppelstatus ist 'bezahlt' bevorzugt. */
  status: FilingStatus
  erledigt_am: string
  eingereicht_am?: string | null
  bezahlt_am?: string | null
  faellig_at_filing: string | null
  rule_version: string | null
  nachweis_ref: string | null
  note: string | null
  created_at: string
  updated_at: string | null
}

export function filingHasStatus(filing: Filing | undefined, status: FilingStatus): boolean {
  if (!filing) return false
  const hasDualColumns = filing.eingereicht_am !== undefined || filing.bezahlt_am !== undefined
  if (status === 'eingereicht') {
    return filing.eingereicht_am != null || (!hasDualColumns && filing.status === 'eingereicht')
  }
  return filing.bezahlt_am != null || (!hasDualColumns && filing.status === 'bezahlt')
}

export function filingIsDone(filing: Filing | undefined): boolean {
  return filingHasStatus(filing, 'eingereicht') || filingHasStatus(filing, 'bezahlt')
}

export function filingStatusLabel(filing: Filing): string {
  const eingereicht = filingHasStatus(filing, 'eingereicht')
  const bezahlt = filingHasStatus(filing, 'bezahlt')
  if (eingereicht && bezahlt) return 'eingereicht + bezahlt'
  if (bezahlt) return 'bezahlt'
  return 'eingereicht'
}

export function nachweisHref(value: string): string | null {
  if (/^https?:\/\//i.test(value)) return value
  const prefix = 'upload:'
  if (!value.startsWith(prefix)) return null
  const stored = value.slice(prefix.length)
  return apiUrl(`/tax-filing/nachweis-file/${encodeURIComponent(stored)}`)
}

/**
 * Client-seitiger Join-Schluessel. Format identisch zum Backend (Debug-Komfort), aber
 * funktional unabhaengig: er wird nur fuer die Map verwendet, nie an das Backend gesendet.
 */
export function filingKey(p: FilingPeriod): string {
  const pk = p.periodKind === 'monat' ? 'M' : p.periodKind === 'quartal' ? 'Q' : 'Y'
  return `${p.country}:${p.kind}:${p.periodYear}:${pk}${p.periodIndex}`
}

/** Map gespeicherter Filings, indiziert per filingKey (aus den Strukturfeldern der Zeile). */
export function buildFilingIndex(filings: Filing[]): Map<string, Filing> {
  const m = new Map<string, Filing>()
  for (const f of filings) {
    m.set(
      filingKey({
        country: f.country,
        kind: f.kind,
        periodYear: f.period_year,
        periodKind: f.period_kind,
        periodIndex: f.period_index,
      }),
      f,
    )
  }
  return m
}

export function useFilingsQuery(year: number) {
  return useQuery({
    queryKey: ['tax-filing', year],
    queryFn: ({ signal }) =>
      apiClient.get<{ filings: Filing[] }>(`/tax-filing?year=${year}`, signal),
  })
}
