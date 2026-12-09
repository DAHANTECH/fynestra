import { useQuery } from '@tanstack/react-query'
import { apiClient } from './client'

export interface SteuerpaketRechnerCase {
  input: Record<string, unknown>
  output: Record<string, unknown>
}

export interface SteuerpaketMatcherRow {
  position: string
  betrag: number
  status: string
  beleg_id: string
  booking_id?: string
  booking_date?: string
  source?: string
  matching_status?: string
  reconciliation_status?: string
  reconciliation_label?: string
  receipt_check?: string
  expense_id?: string
  receipt_id?: string
  receipt_task_id?: string
  matching_basis?: string
  suggestion_count?: number
  is_live?: boolean
}

export interface SteuerpaketStatusCount {
  status: string
  count: number
}

export interface SteuerpaketCoverage {
  zeitraum: string
  kind: string
  record_count: number
  classified_records: number
  unclassified_records: number
  cancelled_records: number
  coverage_pct: number
  status: 'empty' | 'partial' | 'complete'
  confidence: 'none' | 'medium' | 'high'
  output_gap_count: number
  output_gap_netto: number
  output_gap_ust: number
  foreign_vat_review_count: number
  voided_excluded: Record<string, number>
  datev_crosscheck: Record<string, number>
  source: string
  notes: string[]
}

export interface SteuerpaketPeriodOption {
  id: string
  kind: 'month' | 'quarter'
  year: number
  month?: number | null
  quarter?: number | null
  record_count: number
  matcher_record_count: number
  available: boolean
  detail: string
  authority_final: boolean
  truth_label: string
  // Zahllast (KZ 83) nur fuer finale Perioden gesetzt; vorlaeufige bleiben null.
  zahllast: number | null
  zahllast_final: boolean
}

export interface SteuerpaketMatcherSummary {
  period: string
  source: string
  data_available: boolean
  total: number
  fetched_count: number
  truncated: boolean
  auto_matched_count: number
  clarification_count: number
  no_receipt_needed_count: number
  missing_receipt_count: number
  unmatched_count: number
  matched_count: number
  ignored_count: number
  note: string
}

export interface SteuerpaketAuthority {
  period_label: string
  period_year: number
  period_kind: string
  period_month?: number | null
  period_quarter?: number | null
  period_start: string
  period_end: string
  source: string
  finality: string
  source_label: string
  source_file: string
  source_sha256: string
  filed_at?: string | null
  confidence: string
  owner_verified: boolean
  kz81_base?: number | null
  kz81_tax?: number | null
  kz37_summe_ust?: number | null
  kz66_vorsteuer?: number | null
  kz61?: number | null
  kz67?: number | null
  kz83_zahllast?: number | null
  kz43_base?: number | null
  kz89_base?: number | null
  kz89_tax?: number | null
  kz84_base?: number | null
  kz84_tax?: number | null
  kz45_base?: number | null
  kz60_base?: number | null
  kz62_vorsteuer?: number | null
  provenance: Record<string, unknown>
}

export interface SteuerpaketTruthSnapshot {
  ausgangs_ust: number
  vorsteuer: number
  ust_zahllast: number
}

// Eingereicht gegen Live-Rechnung derselben Periode (build_authority_output_overlay); null bei
// vorläufigen Perioden und bei Monaten einer Quartalsmeldung.
export interface SteuerpaketLiveComparison {
  live: SteuerpaketTruthSnapshot
  authority: SteuerpaketTruthSnapshot
  delta_authority_minus_live: SteuerpaketTruthSnapshot
}

export interface SteuerpaketPreview {
  zeitraum: string
  engine: 'native'
  fixture_mode: boolean
  hinweis: string
  truth_source: 'ustva_authority' | 'tax_report_repo'
  truth_status: 'final' | 'preliminary'
  truth_label: string
  authority?: SteuerpaketAuthority | null
  live_comparison?: SteuerpaketLiveComparison | null
  coverage: SteuerpaketCoverage
  available_periods: SteuerpaketPeriodOption[]
  rechner_cases: SteuerpaketRechnerCase[]
  matcher_summary: SteuerpaketMatcherSummary
  matcher_rows: SteuerpaketMatcherRow[]
  matcher_status_counts: SteuerpaketStatusCount[]
}

// monatAusQuartal (nur UVA-Tab): ein Monat ohne eigene Meldung zeigt die Quartalsmeldung, die ihn
// enthält. Eigener Cache-Key, damit die monatsgenaue Steuerpaket-Seite nie diese Antwort bekommt.
export function useSteuerpaketPreviewQuery(zeitraum: string, enabled = true, monatAusQuartal = false) {
  return useQuery({
    queryKey: ['steuerpaket-preview', zeitraum, monatAusQuartal],
    queryFn: ({ signal }) =>
      apiClient.get<SteuerpaketPreview>(
        `/steuerpaket/preview?zeitraum=${encodeURIComponent(zeitraum)}${monatAusQuartal ? '&monat_aus_quartal=true' : ''}`,
        signal,
      ),
    enabled: enabled && zeitraum.length > 0,
  })
}

export type ZahlungsStatus = 'bezahlt' | 'eingereicht' | 'vorlaeufig'

export interface ZahlungshistorieEntry {
  period_label: string
  kind: 'quarter' | 'month'
  zahllast: number | null
  status: ZahlungsStatus
  truth_label: string
  eingereicht_am?: string | null
  bezahlt_am?: string | null
}

export interface SteuerpaketZahlungshistorie {
  entries: ZahlungshistorieEntry[]
  summe_bezahlt: number
  summe_eingereicht: number
  summe_vorlaeufig: number
}

export function useZahlungshistorieQuery(year: number) {
  return useQuery({
    queryKey: ['steuerpaket-zahlungshistorie', year],
    queryFn: ({ signal }) =>
      apiClient.get<SteuerpaketZahlungshistorie>(`/steuerpaket/zahlungshistorie?year=${year}`, signal),
  })
}
