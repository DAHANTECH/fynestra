import { useQuery, type QueryClient } from '@tanstack/react-query'
import { apiClient } from './client'

/**
 * Nach einer Stammdatenänderung, die Sperre oder Kennzahlen berühren kann (Kunden- oder
 * Lieferantenland, USt-IdNr, Steuersatz, Prüfvorbehalt, Kundenzuordnung von Belegen):
 * Paketsperre, Kennzahlen und Einnahmen-Klärung neu berechnen lassen.
 */
export function invalidiereSteuerSichten(queryClient: Pick<QueryClient, 'invalidateQueries'>) {
  queryClient.invalidateQueries({ queryKey: ['tax-classification'] })
  queryClient.invalidateQueries({ queryKey: ['steuerpaket-preview'] })
  queryClient.invalidateQueries({ queryKey: ['einnahmen-klaerung'] })
}

export interface TreatmentItem {
  treatment: string
  label: string
  count: number
  netto_sum: number
  ust_sum: number
}

export interface OpenReasonItem {
  key: string
  label: string
  count: number
}

export interface VorsteuerPart {
  count: number
  vst_sum: number
}

export interface VorsteuerReview {
  count: number
  ust_sum: number
}

export interface Vorsteuer {
  inland: VorsteuerPart
  reverse_charge_13b: VorsteuerPart
  review_auslands_ust: VorsteuerReview
  kz66_total: number
  /** Nicht bestimmt: in KZ 66 enthalten, Lieferantenland aber nicht belegt. */
  land_unbekannt?: VorsteuerPart
  /** Offen: Vorsteuer-Belege mit needs_review=1 (Prüfvorbehalt). */
  prüfvorbehalt?: VorsteuerReview
  /** Nicht bestimmt: USt aus einer Quelle ohne Belegautorität, nicht in KZ 66. */
  fremdquelle_ust?: VorsteuerReview
  /** Offen: dieselbe Rechnung in zwei Belegquellen (Verdacht auf Doppelabzug). */
  quellen_dublette?: { count: number }
}

export interface UstvaAusgangItem {
  kz_base: string | null
  kz_tax: string | null
  label: string
  kategorie: string
  count: number
  bemessung: number
  steuer: number
  ust_gebucht: number
  in_zahllast: boolean
}

export interface UstvaOss {
  count: number
  bemessung: number
  ust_bestimmungsland: number
  kz: string
}

export interface UstvaSummen {
  ausgangs_ust: number
  vorsteuer_kz66: number
  vorsteuer_kz67?: number
  igerwerb_vorsteuer_kz61: number
  vorsteuer_total: number
  zahllast: number
}

export interface Ustva {
  ausgang: UstvaAusgangItem[]
  oss: UstvaOss
  summen: UstvaSummen
}

export interface AusgangLueckeMuster {
  key: string
  label: string
  count: number
  netto: number
  ust: number
}

export interface AusgangLuecke {
  regime_grenze: string
  historisch: { count: number; netto: number }
  aktuell: {
    count: number
    netto: number
    ust: number
    by_muster: AusgangLueckeMuster[]
    betrag_unbekannt: { count: number; brutto: number }
  }
}

export interface Period {
  scoped: boolean
  year: number | null
  quarter: number | null
  month: number | null
  von: string | null
  bis: string | null
}

export interface OssByCountryItem {
  land: string
  bemessung_eur: number
  ust_bestimmungsland_eur: number
  anzahl_belege: number
}

/** Ein Grund der Paketsperre. `art` ist der feste Schlüssel für die Behebung, nie der Text. */
export interface SperrGrund {
  art: string
  text: string
  /** 'JJJJ-MM', nur bei Klärungspunkten (Monat des Punkts). */
  periode: string | null
  /** Nur Ausgangsgründe: listet die Einnahmen-Klärung genau diese Umsätze für dasselbe Fenster? */
  in_einnahmen_klaerung?: boolean | null
}

/** Befund der serverseitigen Paketsperre (prüfe_offene_punkte) für das angefragte Fenster. */
export interface Sperrbefund {
  offen: number
  nicht_bestimmt: number
  gesperrt: boolean
  /** Menschlich lesbare Gründe der Sperre, leer ohne Sperre. */
  zeilen: string[]
  /** Dieselben Gründe mit Art, in derselben Reihenfolge wie `zeilen`. */
  gruende: SperrGrund[]
}

export interface TaxClassificationResponse {
  period: Period
  total: number
  classified: number
  unclassified: number
  cancelled: number
  coverage_pct: number
  by_treatment: TreatmentItem[]
  by_open_reason: OpenReasonItem[]
  vorsteuer: Vorsteuer
  ustva: Ustva
  ausgang_luecke: AusgangLuecke
  oss_by_country?: OssByCountryItem[]
  /** Sperrbefund der Paketsperre; null ohne Periodenfenster (all-time). */
  sperrbefund?: Sperrbefund | null
}

export interface PeriodParams {
  year?: number
  quarter?: number
  month?: number
}

export function useTaxClassificationQuery(period?: PeriodParams) {
  const qs = new URLSearchParams()
  if (period?.year != null) qs.set('year', String(period.year))
  if (period?.quarter != null) qs.set('quarter', String(period.quarter))
  if (period?.month != null) qs.set('month', String(period.month))
  const suffix = qs.toString() ? `?${qs.toString()}` : ''
  return useQuery({
    // Periodenwerte im queryKey -> eigener Cache-Eintrag je Zeitraum.
    queryKey: ['tax-classification', period?.year ?? null, period?.quarter ?? null, period?.month ?? null],
    queryFn: ({ signal }) =>
      apiClient.get<TaxClassificationResponse>('/tax-report/classification' + suffix, signal),
  })
}

// --- Belegliste der Periode (Einzelbelege unter der UStVA-Vorschau) ---

export type BelegStatus = 'de_ustva' | 'oss' | 'at_ledger' | 'offen'

export interface BelegItem {
  id: string
  date: string
  invoice_number: string | null
  customer_name: string | null
  customer_land: string | null
  netto: number | null
  ust_amount: number | null
  brutto: number | null
  treatment: string | null
  kz: string | null
  kategorie: string | null
  in_zahllast: boolean
  status: BelegStatus
  status_label: string
  datev_konto: string | null
  datev_konto_name: string | null
  datev_gegenkonto: string | null
  datev_bu_schluessel: string | null
  datev_kontierungsstatus: string
  ledger_jurisdiction: string | null
  beleg_path: string | null
  external_id: string | null
  source: string | null
  shipment_origin: string | null
  description: string | null
}

export interface BeleglisteStatus {
  status: BelegStatus
  label: string
  count: number
  netto: number
  ust: number
}

export interface BeleglisteResponse {
  period: Period
  belege: BelegItem[]
  summary: {
    total: number
    by_status: BeleglisteStatus[]
  }
}

export function useBeleglisteQuery(period?: PeriodParams, enabled = true) {
  const qs = new URLSearchParams()
  if (period?.year != null) qs.set('year', String(period.year))
  if (period?.quarter != null) qs.set('quarter', String(period.quarter))
  if (period?.month != null) qs.set('month', String(period.month))
  const suffix = qs.toString() ? `?${qs.toString()}` : ''
  return useQuery({
    // Periodenwerte im queryKey -> eigener Cache-Eintrag je Zeitraum (wie useTaxClassificationQuery).
    queryKey: ['belegliste', period?.year ?? null, period?.quarter ?? null, period?.month ?? null],
    queryFn: ({ signal }) =>
      apiClient.get<BeleglisteResponse>('/tax-report/belegliste' + suffix, signal),
    enabled,
  })
}

// --- Vorsteuer-Belegliste der Periode (Ausgaben/KZ 66+61, expense-Gegenstueck) ---

export type VorsteuerStatus =
  | 'vorsteuer_inland'
  | 'reverse_charge_13b'
  | 'igerwerb_kz61'
  | 'review_auslands_ust'
  | 'privat_ausgeschlossen'

export interface VorsteuerBelegItem {
  id: string
  date: string
  invoice_number: string | null
  vendor_id: string | null
  vendor_name: string | null
  vendor_land: string | null
  category_id: string | null
  category_name: string | null
  cost_type: string | null
  netto: number | null
  ust_amount: number | null
  brutto: number | null
  rate: number | null
  biz_share: number
  vorsteuer_gewichtet: number
  vorsteuer_voll: number
  /** Nicht bestimmt: abziehbar, aber ohne belegtes Lieferantenland. */
  lieferantenland_unbekannt?: boolean
  status: VorsteuerStatus
  status_label: string
  kz: string | null
  datev_konto: string | null
  datev_konto_name: string | null
  datev_gegenkonto: string | null
  datev_bu_schluessel: string | null
  datev_kontierungsstatus: string
  mapping_status: 'kategorie_fehlt' | 'kategorie_ohne_skr04_mapping' | 'mapping_vorhanden'
  beleg_path: string | null
  external_id: string | null
  source: string | null
  description: string | null
}

export interface VorsteuerBeleglisteStatus {
  status: VorsteuerStatus
  label: string
  count: number
  vorsteuer_gewichtet: number
  vorsteuer_voll: number
  ust_betroffen: number
}

export interface VorsteuerBeleglisteResponse {
  period: Period
  belege: VorsteuerBelegItem[]
  summary: {
    total: number
    by_status: VorsteuerBeleglisteStatus[]
    kz66_total: number
    igerwerb_vorsteuer_kz61: number
  }
}

export function useVorsteuerBeleglisteQuery(period?: PeriodParams, enabled = true) {
  const qs = new URLSearchParams()
  if (period?.year != null) qs.set('year', String(period.year))
  if (period?.quarter != null) qs.set('quarter', String(period.quarter))
  if (period?.month != null) qs.set('month', String(period.month))
  const suffix = qs.toString() ? `?${qs.toString()}` : ''
  return useQuery({
    // Periodenwerte im queryKey -> eigener Cache-Eintrag je Zeitraum (wie useBeleglisteQuery).
    queryKey: ['vorsteuer-belegliste', period?.year ?? null, period?.quarter ?? null, period?.month ?? null],
    queryFn: ({ signal }) =>
      apiClient.get<VorsteuerBeleglisteResponse>('/tax-report/vorsteuer-belegliste' + suffix, signal),
    enabled,
  })
}

// --- Mehrlaender-Ausgangssicht (VAT Ledger) ---

export interface VatLedgerJur {
  jurisdiction: string
  count: number
  bemessung: number
  steuer: number
  einreichbar: boolean
}

export interface VatLedgerView {
  jurisdictions: VatLedgerJur[]
  hinweis: string
}

/** Trennt Jurisdiktionen in einreichbar (DE) und nur-Abgleich (AT/OSS). */
export function summarizeLedger(v: VatLedgerView) {
  return {
    einreichbar: v.jurisdictions.filter(j => j.einreichbar),
    abgleich: v.jurisdictions.filter(j => !j.einreichbar),
  }
}

export function useVatLedgerQuery(period?: PeriodParams) {
  const qs = new URLSearchParams()
  if (period?.year != null) qs.set('year', String(period.year))
  if (period?.quarter != null) qs.set('quarter', String(period.quarter))
  if (period?.month != null) qs.set('month', String(period.month))
  const suffix = qs.toString() ? `?${qs.toString()}` : ''
  return useQuery({
    // Periodenwerte im queryKey -> eigener Cache-Eintrag je Zeitraum (wie useTaxClassificationQuery).
    queryKey: ['vat-ledger', period?.year ?? null, period?.quarter ?? null, period?.month ?? null],
    queryFn: ({ signal }) =>
      apiClient.get<VatLedgerView>('/reports/vat-ledger' + suffix, signal),
  })
}

// --- DATEV-Soll-Ist-Abgleich (welche App-Belege fehlen in DATEV) ---

export interface DatevAbgleichSummary {
  in_datev: number
  wahrscheinlich: number
  fehlt: number
  total: number
}

export interface DatevAbgleichFehltItem {
  id: string
  invoice_number: string | null
  brutto: number | null
  date: string | null
  classification: string
  source: string | null
  description: string | null
  has_beleg: boolean
}

export interface DatevAbgleichResponse {
  year: number
  month: number
  summary: DatevAbgleichSummary
  fehlt_items: DatevAbgleichFehltItem[]
  datev_rows_total: number
  datev_rows_ohne_betrag: number
}

/** Read-only Soll-Ist: belegpflichtige App-Belege des Monats gegen die DATEV-Belegliste.
 *  enabled steuert, dass nur bei gewaehltem Monat (year+month) abgefragt wird. */
export function useDatevAbgleichQuery(year?: number, month?: number, enabled = true) {
  return useQuery({
    queryKey: ['datev-abgleich', year ?? null, month ?? null],
    queryFn: ({ signal }) =>
      apiClient.get<DatevAbgleichResponse>(
        `/tax-report/datev-abgleich?year=${year}&month=${month}`,
        signal,
      ),
    enabled: enabled && year != null && month != null,
  })
}
