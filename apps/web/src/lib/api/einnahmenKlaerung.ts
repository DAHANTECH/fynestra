import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { apiClient } from './client'
import type { PeriodParams } from './taxReport'

/**
 * Die offene Ausgangslücke, Beleg für Beleg.
 *
 * ⛔ Dieselbe Menge, die `fetch_ausgang_luecke` als Zahl meldet und die das UStVA-Gate
 * blockiert - nur einzeln statt aggregiert. Die Bedingungen stehen im Backend genau
 * einmal (geteilte SQL-Fragmente in `tax_report_repo.py`), damit Liste und Aggregat
 * nicht auseinanderlaufen.
 */
export interface LueckeBeleg {
  id: string
  datum: string | null
  jahr: number | null
  rechnungsnummer: string | null
  quelle: string | null
  kunde: string | null
  /** Das Land, nach dem das Klaerungsmuster gebildet wurde (Kundenstamm). */
  land: string | null
  /** Das Land am Beleg selbst. Weicht es ab, ist die Einordnung fraglich. */
  beleg_land: string | null
  land_abweichung: boolean
  netto: number | null
  brutto: number | null
  /** null heisst: auf dem Beleg ist kein USt-Betrag hinterlegt - nicht "0 Euro USt". */
  ust: number | null
  satz: number | null
  bucket: string
  bucket_label: string
  zur_pruefung: boolean
  herkunft_zustand: string | null
  /** Beleg liegt in einem gegen die FiBu abgestimmten Jahr (2023 bis 2025). */
  fibu_abgestimmt: boolean
  /** `!fibu_abgestimmt` allein reicht nicht: ein Beleg mit österreichischer Warenherkunft
   *  darf nie eine deutsche tax_rate_id tragen (Migration 098), und ein 2026er
   *  WooCommerce-Beleg ohne bekannte Warenherkunft ebenfalls nicht - das Einordnen-Element
   *  richtet sich nach diesem Flag, nicht nach `fibu_abgestimmt`. */
  schreibbar: boolean
  /** Nur gesetzt bei `schreibbar=false` und `fibu_abgestimmt=false`: 'at_herkunft' oder
   *  'herkunft_ungeklaert' - zwei verschiedene Ursachen, nie unter einem Text zusammenfassen. */
  sperrgrund: string | null
  /** Ob der Beleg in der Paketsperre desselben Zeitraums zählt. Die Liste zeigt die ganze
   *  Ausgangslücke, die Sperre nur realisierte Umsätze (etwa keine noch nicht bezahlten). */
  in_sperre: boolean
}

export interface LueckeGruppe {
  count: number
  netto: number
  /** null heisst "nicht erhoben" - fuer die historische Lage liefert das Aggregat keine
   *  USt-Summe, und 0 wuerde behaupten, es sei keine ausgewiesen. */
  ust: number | null
  /** Belege, von denen nur der Bruttobetrag bekannt ist. Sie gehen NICHT mit netto 0 in
   *  `netto` ein - das waere ein Beleg ueber 0,00 Euro. */
  count_ohne_netto: number
  brutto_ohne_netto: number | null
  /** Wie viele der gezaehlten Belege einen bekannten Nettobetrag haben. 0 heisst: `netto`
   *  ist keine Aussage - die Seite laesst den Betrag dann weg. null = nicht erhoben. */
  netto_belege: number | null
  /** false heisst: `netto` deckt nicht sicher alle gezaehlten Belege ab. */
  netto_vollstaendig: boolean
  /** false heisst: mindestens ein Beleg traegt gar keinen USt-Betrag. */
  ust_vollstaendig: boolean
}

/**
 * Eine Klaerungsmuster-Gruppe der angezeigten Auswahl.
 *
 * ⛔ Kommt fertig gerechnet aus dem Backend. Diese Seite bildet KEINE eigene Geldsumme -
 * es gibt genau eine Stelle, an der gerundet wird, und die liegt in Python.
 */
export interface LueckeMusterZeile {
  bucket: string
  label: string
  count: number
  netto: number | null
  ust: number | null
  brutto_ohne_netto: number | null
  count_ohne_netto: number
}

export interface EinnahmenKlaerung {
  regime_grenze: string
  /** Die gegen die FiBu abgestimmten Jahre - aus der Backend-SSOT, nicht als Text im UI. */
  fibu_jahre: number[]
  gesamt: LueckeGruppe
  bearbeitbar: LueckeGruppe
  fibu_abgestimmt: LueckeGruppe
  /** Nicht abgestimmt, aber trotzdem nicht schreibbar (aktuell: AT-Warenherkunft,
   *  Migration 098) - eigene Gruppe, statt kommentarlos aus `bearbeitbar` zu verschwinden. */
  nicht_schreibbar: LueckeGruppe
  historisch: LueckeGruppe
  muster: LueckeMusterZeile[]
  belege: LueckeBeleg[]
}

export type LueckeLage = 'alle' | 'bearbeitbar' | 'fibu_abgestimmt' | 'nicht_schreibbar'

export function useEinnahmenKlaerungQuery(lage: LueckeLage = 'alle', period?: PeriodParams) {
  const params = new URLSearchParams()
  if (lage !== 'alle') params.set('lage', lage)
  if (period?.year != null) params.set('year', String(period.year))
  if (period?.quarter != null) params.set('quarter', String(period.quarter))
  if (period?.month != null) params.set('month', String(period.month))
  const qs = params.toString()

  return useQuery({
    queryKey: ['einnahmen-klaerung', lage, period?.year ?? null, period?.quarter ?? null, period?.month ?? null],
    queryFn: ({ signal }) =>
      apiClient.get<EinnahmenKlaerung>(`/einnahmen-klaerung${qs ? `?${qs}` : ''}`, signal),
    staleTime: 2 * 60_000,
  })
}

/**
 * Zulässige tax_rate-Kandidaten für EINEN bearbeitbaren Beleg (siehe
 * `fetch_tax_rate_kandidaten` im Backend). Nur geladen, wenn die Zeile geöffnet ist
 * (`enabled`) - kein Kandidaten-Fetch für jede der 29 Zeilen beim Seitenaufbau.
 */
export interface TaxRateOption {
  id: string
  label: string
  rate: number
  treatment: string
  country: string | null
}

export function useTaxRateOptionenQuery(belegId: string, enabled: boolean) {
  return useQuery({
    queryKey: ['einnahmen-klaerung', belegId, 'tax-rate-optionen'],
    queryFn: ({ signal }) =>
      apiClient.get<TaxRateOption[]>(
        `/einnahmen-klaerung/${encodeURIComponent(belegId)}/tax-rate-optionen`, signal),
    enabled,
  })
}

export interface KlassifizierenResult {
  id: string
  tax_rate_id: string
}

/**
 * Ordnet EINEN bearbeitbaren Beleg einem tax_rate zu. Das Backend prüft die abgestimmten
 * Jahre und die Kandidatenliste serverseitig hart nach - diese Mutation setzt keine eigene
 * Sperre, sie zeigt nur den Fehler an, falls das Backend ablehnt.
 */
export function useKlassifizierenMutation() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ belegId, taxRateId }: { belegId: string; taxRateId: string }) =>
      apiClient.post<KlassifizierenResult>(
        `/einnahmen-klaerung/${encodeURIComponent(belegId)}/klassifizieren`,
        { tax_rate_id: taxRateId }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['einnahmen-klaerung'] })
      // Die Einordnung ändert Sperrbefund und Kennzahlen der Periode (ELSTER-Sperre im UVA-Tab).
      qc.invalidateQueries({ queryKey: ['tax-classification'] })
      qc.invalidateQueries({ queryKey: ['steuerpaket-preview'] })
    },
  })
}
