import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { apiClient } from './client'

export type ImportArt = 'fahrten' | 'tankbuchungen'
export type Status = 'OK' | 'WIDERSPRUCH' | 'OFFEN'
export interface Fahrt {
  id: string; datum: string; abfahrt: string | null; ankunft: string | null
  start: string; ziel: string; km: number; zweck: string; betrieblich: number
  fenster?: string
}
export interface Tankbuchung {
  id: string; datum: string; uhrzeit: string | null; ort: string; anbieter: string
  betrag: number | string; waehrung: string; klassifikation: 'privat' | 'betrieblich'
  bestaetigte_fahrt_id: string | null; erledigt: boolean | number; notiz: string
}
export interface AbgleichZeile {
  tankbuchung: Tankbuchung; status: Status; grund: string; fahrt: Fahrt | null
  kandidaten: Fahrt[]; km_seit: string | null; bestaetigt: boolean; ungeklaert: boolean
}
export interface Pauschale {
  monat: string; anzahl: number; km: string | null; satz: string
  pauschale: string | null; hinweis: string
}
export interface Vorschau {
  zeilen: { zeile: number; status: 'neu' | 'dublette' | 'fehler'; grund: string; daten: Record<string, unknown> | null }[]
  zaehler: { neu: number; dublette: number; fehler: number }; warnungen: string[]
}
export interface BankKandidat {
  bank_transaction_id: string; datum: string; uhrzeit: string | null
  ort: string; anbieter: string; betrag: string; waehrung: string
}
export type TankPatch = Partial<Pick<Tankbuchung, 'klassifikation' | 'bestaetigte_fahrt_id' | 'notiz'>> & { erledigt?: boolean }

export function useFahrten(monat: string) {
  return useQuery({ queryKey: ['fahrten', 'liste', monat], queryFn: ({ signal }) =>
    apiClient.get<{ fahrten: Fahrt[]; km_gesamt: string; pauschale: Pauschale }>(`/fahrten/fahrten?monat=${monat}`, signal) })
}
export function useAbgleich(monat: string) {
  return useQuery({ queryKey: ['fahrten', 'abgleich', monat], queryFn: ({ signal }) =>
    apiClient.get<{ zeilen: AbgleichZeile[]; ungeklaert: number }>(`/fahrten/abgleich?monat=${monat}`, signal) })
}
export function useBankKandidaten(monat: string, enabled: boolean) {
  return useQuery({ queryKey: ['fahrten', 'bank', monat], enabled, queryFn: ({ signal }) =>
    apiClient.get<BankKandidat[]>(`/fahrten/bank-kandidaten?monat=${monat}`, signal) })
}
export function useTankPatch() {
  const qc = useQueryClient()
  return useMutation({ mutationFn: ({ id, patch }: { id: string; patch: TankPatch }) =>
    apiClient.patch<Tankbuchung>(`/fahrten/tankbuchungen/${encodeURIComponent(id)}`, patch),
  onSuccess: () => qc.invalidateQueries({ queryKey: ['fahrten'] }) })
}
export function useFahrtenImport(art: ImportArt, vorschau: boolean) {
  const qc = useQueryClient()
  return useMutation({ mutationFn: (file: File) => {
    const form = new FormData(); form.append('file', file)
    return apiClient.upload<Vorschau>(`/fahrten/import/${art}${vorschau ? '/vorschau' : ''}`, form)
  }, onSuccess: () => { if (!vorschau) return qc.invalidateQueries({ queryKey: ['fahrten'] }) } })
}
export function useBankImport() {
  const qc = useQueryClient()
  return useMutation({ mutationFn: (ids: string[]) => apiClient.post<{ neu: number; dublette: number }>(
    '/fahrten/bank-import', { bank_transaction_ids: ids }),
  onSuccess: () => qc.invalidateQueries({ queryKey: ['fahrten'] }) })
}
