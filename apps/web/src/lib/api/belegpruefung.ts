import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { apiClient, apiUrl } from './client'

export type FallStatus = 'offen' | 'entschieden' | 'konflikt' | 'vertagt'
export type KonfliktGrund = '' | 'quellen' | 'rollenstreit'
export type Ergebnis = 'entfernen' | 'alle_behalten' | 'komplett_entfernen' | 'vertagt' | 'sonstiges'

/** Anzeige-Info je Beleg-GUID aus `datev_document_export_row` - rein optisch
 * (Unterscheidbarkeit der Fälle in der Liste), keine Schreibgrundlage.
 * `name`/`betrag` sind `null`, wenn die GUID dort nicht gefunden wurde
 * (Deckung ~30%) - nicht: der Beleg existiert nicht. */
export interface BelegAnzeigeEintrag {
  guid: string
  name: string | null
  betrag: number | null
}

export interface Fall {
  id: string
  art: 'dublette' | 'fachlich'
  beleg_ids: string[]
  beleg_anzeige: BelegAnzeigeEintrag[]
  /**
   * 'JJJJ-MM' aus dem frühesten Belegdatum der Gruppe, sonst null.
   * ⛔ NICHT `periode_von` dafür verwenden: das trägt den Zeitraum des
   * Prüflaufs und kein Belegdatum.
   */
  monat: string | null
  dateien: string[]
  frage: string
  optionen: string[]
  periode_von: string
  periode_bis: string
  status: FallStatus
  /** false = die Belege sind in FYNESTRA nicht bekannt, die Entscheidung ist nicht vollziehbar. */
  vollziehbar: boolean
  hinweis: string
  /** true, sobald hier einmal ein Mensch entschieden hat - bleibt nach einer Ruecknahme gesetzt. */
  von_mensch: boolean
  /** false = nur die Loeschkandidaten der Gruppe sind bekannt; Entfernen ist gesperrt. */
  gruppe_vollstaendig: boolean
  /** '' | 'quellen' (zwei Pruefläufe desselben Falls) | 'rollenstreit' (Beleg in zwei Faellen). */
  konflikt_grund: KonfliktGrund
  ergebnis: Ergebnis | null
  antwort_text: string
  behalten_id: string | null
  entfernen_ids: string[]
  notiz: string
  herkunft: 'import' | 'fynestra' | null
  entschieden_am: string | null
}

export interface QuellStand {
  quelldatei: string
  quell_gruppen_id: string
  quell_antwort: string
  ergebnis: Ergebnis
  behalten_id: string | null
  entfernen_ids: string[]
  erfasst_am: string
}

export interface FallMitQuellen extends Fall {
  quellstaende: QuellStand[]
}

export interface Fortschritt {
  gesamt: number
  erledigt: number
  offen: number
  konflikt: number
  vertagt: number
}

/**
 * Kontobewegungen eines Monats, in dem Fälle liegen - KONTEXT, keine Fallzahlen.
 * Es sind die globalen Monatssummen des Kontos (`bank_transaction`), gruppiert
 * nach dem Belegdatum der Fälle. Eine Relation Beleg -> Kontoumsatz gibt es
 * nicht, fallgenaue Beträge wären erfunden. Beschriftung deshalb
 * "Kontobewegungen", nie "Belege".
 */
export interface MonatsZahlen {
  monat: string
  ein: number
  aus: number
  saldo: number
  /** 'keine' = gar keine Kontobewegung in diesem Monat · 'teil' = letzter angefangener Monat (siehe `bis`) · 'voll'. */
  status: 'keine' | 'teil' | 'voll'
  bis: string | null
  faelle: number
  /** Kontozeilen ohne bekannte Richtung: in KEINER der drei Zahlen enthalten, deshalb ausgewiesen. */
  ohne_richtung_anzahl: number
  ohne_richtung_summe: number
}

export interface JahresZahlen {
  jahr: string
  ein: number
  aus: number
  saldo: number
  /** "nur N von M Monaten mit Kontodaten" - M ist die Zahl der Fall-Monate, nicht 12. */
  monate_mit_daten: number
  monate_gesamt: number
  ohne_richtung_anzahl: number
  ohne_richtung_summe: number
  monate: MonatsZahlen[]
}

export interface Monatsbilanz {
  jahre: JahresZahlen[]
  /** Fälle, für die kein einziger Beleg ein Datum trägt. */
  ohne_datum: number
}

export interface FallFilter {
  status?: FallStatus
  art?: 'dublette' | 'fachlich'
  periode?: string
  limit?: number
  offset?: number
}

/**
 * Obergrenze der Schnittstelle. Ohne ausdrückliches Limit liefert das Backend
 * nur 200 Fälle. Weitere Entscheidungen wären über die Oberfläche nicht
 * sichtbar und könnten dort nicht zurückgenommen werden.
 */
export const FAELLE_MAX = 1000

function suchtext(filter: FallFilter): string {
  const paare = Object.entries(filter).filter(([, v]) => v !== undefined && v !== '')
  return paare.length ? `?${paare.map(([k, v]) => `${k}=${encodeURIComponent(String(v))}`).join('&')}` : ''
}

export function useBelegpruefungFaelle(filter: FallFilter = {}) {
  const vollstaendig: FallFilter = { limit: FAELLE_MAX, ...filter }
  return useQuery({
    queryKey: ['belegpruefung-faelle', vollstaendig],
    queryFn: ({ signal }) =>
      apiClient.get<Fall[]>(`/belegpruefung/faelle${suchtext(vollstaendig)}`, signal),
  })
}

export function useBelegpruefungMonatsbilanz() {
  return useQuery({
    queryKey: ['belegpruefung-monatsbilanz'],
    queryFn: ({ signal }) => apiClient.get<Monatsbilanz>('/belegpruefung/monatsbilanz', signal),
  })
}

export function useBelegpruefungFortschritt(periode?: string) {
  return useQuery({
    queryKey: ['belegpruefung-fortschritt', periode ?? null],
    queryFn: ({ signal }) => apiClient.get<Fortschritt>(
      `/belegpruefung/fortschritt${periode ? `?periode=${encodeURIComponent(periode)}` : ''}`, signal),
  })
}

export function useBelegpruefungFall(fallId: string | null) {
  return useQuery({
    queryKey: ['belegpruefung-fall', fallId],
    queryFn: ({ signal }) => apiClient.get<FallMitQuellen>(`/belegpruefung/faelle/${fallId}`, signal),
    enabled: Boolean(fallId),
  })
}

/** Ein lokal anzeigbares Beleg-Dokument des Falls. `nr` ist der interne Index
 * für die Auslieferungsroute (`dokumentUrl`) - nie ein Pfad. `vorhanden=false`
 * heisst "Datei lokal nicht auffindbar", nicht "Beleg existiert nicht". */
export interface DokumentEintrag {
  nr: number
  datei: string
  guid: string | null
  vorhanden: boolean
}

export function useBelegpruefungDokumente(fallId: string | null) {
  return useQuery({
    queryKey: ['belegpruefung-dokumente', fallId],
    queryFn: ({ signal }) =>
      apiClient.get<DokumentEintrag[]>(`/belegpruefung/faelle/${fallId}/dokumente`, signal),
    enabled: Boolean(fallId),
  })
}

/** Die Stream-URL eines Dokuments - relativ, damit der Vite-Proxy bzw. der
 * gemeinsame Origin sie auflöst (gleiches Präfix wie der apiClient). */
export function dokumentUrl(fallId: string, nr: number): string {
  return apiUrl(`/belegpruefung/faelle/${fallId}/dokumente/${nr}`)
}

export interface EntscheidungEingabe {
  ergebnis: Ergebnis
  antwort_text?: string
  behalten_id?: string | null
  entfernen_ids?: string[]
  notiz?: string
}

/**
 * Nach jeder Entscheidung werden Liste, Detail und Fortschritt neu geladen statt
 * lokal fortgeschrieben. Ein selbst gepflegter Zwischenstand wäre eine zweite
 * Wahrheit über denselben Zustand - genau das, was dieses Modul beseitigt.
 */
function useEntscheidungsMutation<TVars>(
  fn: (vars: TVars) => Promise<Fall>,
) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: fn,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['belegpruefung-faelle'] })
      queryClient.invalidateQueries({ queryKey: ['belegpruefung-fall'] })
      queryClient.invalidateQueries({ queryKey: ['belegpruefung-fortschritt'] })
    },
  })
}

export function useSetzeEntscheidung() {
  return useEntscheidungsMutation<{ fallId: string; eingabe: EntscheidungEingabe }>(
    ({ fallId, eingabe }) => apiClient.put<Fall>(`/belegpruefung/faelle/${fallId}/entscheidung`, eingabe),
  )
}

export function useEntferneEntscheidung() {
  return useEntscheidungsMutation<string>(
    (fallId) => apiClient.delete<Fall>(`/belegpruefung/faelle/${fallId}/entscheidung`),
  )
}
