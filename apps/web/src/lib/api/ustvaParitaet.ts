import { useMutation, useQuery } from '@tanstack/react-query'
import { apiClient } from './client'

export type ParitaetStatus = 'gleich' | 'abweichend' | 'nicht_geprueft' | 'kein_soll' | 'fehlt_im_generator'
export interface GeneratorStatus { generator_eingerichtet: boolean }
export interface ParitaetAntwort {
  monat: string
  ergebnis: 'gleich' | 'abweichend' | 'kein_soll'
  soll_quelle: { stand: string | null; ticket: string | null } | null
  kennzahlen: { kz: string; soll: string | null; ist: string | null; differenz: string | null; status: ParitaetStatus }[]
  /** Generator mit Exit 2 beendet: Paket nicht versandfertig, Kennzahlen trotzdem gerechnet. */
  paket_gate_rot: boolean
}

export function useGeneratorStatusQuery() {
  return useQuery({
    queryKey: ['ustva-paritaet-status'],
    queryFn: ({ signal }) => apiClient.get<GeneratorStatus>('/ustva-paritaet/status', signal),
    retry: false,
  })
}

export function useUstvaParitaetMutation() {
  return useMutation({
    mutationFn: (monat: string) => apiClient.get<ParitaetAntwort>(`/ustva-paritaet/${encodeURIComponent(monat)}`),
    retry: false,
  })
}
