import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { apiClient } from './client'

// Nutzerentscheidungen im Steuerpaket (Migration 102): Klärungspunkte und Belegfakten je Monat.
// Die Paketsperre liest dieselbe Tabelle; `sperrt_versand` kommt deshalb fertig vom Server.

export type KlärungStatus = 'OFFEN' | 'ERLEDIGT' | 'HINWEIS'
export const KLÄRUNG_STATUS: KlärungStatus[] = ['OFFEN', 'ERLEDIGT', 'HINWEIS']

export interface Klärung {
  id: string
  period_year: number
  period_index: number
  position: number
  punkt: string
  status: KlärungStatus
  versandhindernis: boolean
  sperrt_versand: boolean
  sachverhalt: string
  nächster_schritt: string
  entschieden_am: string | null
  status_zusatz: string
  status_text: string
  quelle: string
  created_at: string
  updated_at: string | null
}

export interface Belegfakt {
  id: string
  period_year: number
  period_index: number
  position: number
  rechnungsdatum: string | null
  aussteller: string | null
  rechnungsnummer: string | null
  brutto: string | null
  währung: string | null
  steuer_im_dokument: string | null
  steuerwährung: string | null
  einordnung: string
  beleg_id: string
  dokumentnachweis: string | null
  steuerfreigabe: string
  prüfhinweis: string
  quelle: string
  updated_at: string | null
}

export interface KlärungListe {
  period_year: number
  klärungen: Klärung[]
  belegfakten: Belegfakt[]
}

export interface KlärungNeu {
  period_year: number
  period_index: number
  punkt: string
  status?: KlärungStatus
  versandhindernis?: boolean
  sachverhalt?: string
  nächster_schritt?: string
}

export const KLÄRUNG_TEXTFELDER = ['punkt', 'sachverhalt', 'nächster_schritt', 'status_zusatz'] as const
export type KlärungÄnderung = Partial<Pick<Klärung,
  'punkt' | 'status' | 'versandhindernis' | 'sachverhalt' | 'nächster_schritt' | 'entschieden_am' | 'status_zusatz'>>

export const BELEGFAKT_TEXTFELDER = ['einordnung', 'steuerfreigabe', 'prüfhinweis'] as const
export type BelegfaktÄnderung = Partial<Pick<Belegfakt, 'einordnung' | 'steuerfreigabe' | 'prüfhinweis'>>

const jahrKey = (year: number) => ['tax-package-klaerungen', year] as const

export function useKlärungenQuery(year: number) {
  return useQuery({
    queryKey: jahrKey(year),
    queryFn: ({ signal }) => apiClient.get<KlärungListe>(`/tax-package/klaerungen?period_year=${year}`, signal),
  })
}

// Nach jeder Änderung auch den Sperrbefund neu holen: er steckt in der Steuerklassifikation
// (useTaxClassificationQuery) und liest dieselben Klärungspunkte.
function useNachÄnderung(year: number) {
  const qc = useQueryClient()
  return () => {
    qc.invalidateQueries({ queryKey: jahrKey(year) })
    qc.invalidateQueries({ queryKey: ['tax-classification'] })
  }
}

export function useKlärungAnlegen(year: number) {
  const danach = useNachÄnderung(year)
  return useMutation({
    mutationFn: (body: KlärungNeu) => apiClient.post<Klärung>('/tax-package/klaerungen', body),
    onSuccess: danach,
  })
}

export function useKlärungÄndern(year: number) {
  const danach = useNachÄnderung(year)
  return useMutation({
    mutationFn: ({ id, änderung }: { id: string; änderung: KlärungÄnderung }) =>
      apiClient.patch<Klärung>(`/tax-package/klaerungen/${encodeURIComponent(id)}`, änderung),
    onSuccess: danach,
  })
}

export function useKlärungLöschen(year: number) {
  const danach = useNachÄnderung(year)
  return useMutation({
    mutationFn: (id: string) => apiClient.delete<void>(`/tax-package/klaerungen/${encodeURIComponent(id)}`),
    onSuccess: danach,
  })
}

export function useBelegfaktÄndern(year: number) {
  const danach = useNachÄnderung(year)
  return useMutation({
    mutationFn: ({ id, änderung }: { id: string; änderung: BelegfaktÄnderung }) =>
      apiClient.patch<Belegfakt>(`/tax-package/belegfakten/${encodeURIComponent(id)}`, änderung),
    onSuccess: danach,
  })
}

// --- reine Logik (Tests in taxPackageKlaerung.test.ts) ---

export function desMonats<T extends { period_index: number }>(zeilen: T[] | undefined, monat: number): T[] {
  return (zeilen ?? []).filter(z => z.period_index === monat)
}

export interface KlärungKurzinfo {
  gesamt: number
  offen: number
  sperrend: number
  belegfakten: number
}

export function klärungKurzinfo(klärungen: Klärung[], belegfakten: Belegfakt[]): KlärungKurzinfo {
  return {
    gesamt: klärungen.length,
    offen: klärungen.filter(k => k.status === 'OFFEN').length,
    sperrend: klärungen.filter(k => k.sperrt_versand).length,
    belegfakten: belegfakten.length,
  }
}

export function kurzinfoText(info: KlärungKurzinfo): string {
  if (info.gesamt === 0) return 'Klärungsbedarf: keine Punkte'
  const teile = [`Klärungsbedarf ${info.gesamt}`]
  teile.push(info.offen === 0 ? 'nichts offen' : `${info.offen} offen`)
  if (info.sperrend > 0) teile.push(`${info.sperrend} sperrt den Versand`)
  return teile.join(' · ')
}

// Nur tatsächlich geänderte Felder senden: ein Speichern überschreibt so keine Felder, die
// jemand anderes inzwischen geändert hat.
export function geänderteFelder<T extends object, K extends keyof T>(
  original: T, entwurf: Pick<T, K>, felder: readonly K[],
): Partial<Pick<T, K>> {
  const ergebnis: Partial<Pick<T, K>> = {}
  for (const f of felder) {
    if (entwurf[f] !== original[f]) ergebnis[f] = entwurf[f]
  }
  return ergebnis
}
