import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { apiClient } from './client'

export interface SteuerpaketGeneratorStatus {
  generator_eingerichtet: boolean
  echtlauf_erlaubt: boolean
  generator_branch: string | null
  hauptcheckout: boolean
  echtlauf_moeglich: boolean
  grund: string | null
  lauf_aktiv: boolean
  echtlauf_aktiv: boolean
}

export interface GeneratorLaufAntwort {
  zeitraum: string
  art: 'probelauf' | 'echtlauf'
  exit_code: number
  ergebnis: 'ok' | 'gate_rot' | 'fehler'
  kennzahlen: Record<string, string | null> | null
  ausgabe: string[]
  dauer_s: number
}

export function useSteuerpaketGeneratorStatus() {
  return useQuery({
    queryKey: ['steuerpaket-generator-status'],
    queryFn: ({ signal }) => apiClient.get<SteuerpaketGeneratorStatus>('/steuerpaket-generator/status', signal),
    retry: false,
    // Läuft ein Generator (auch aus einem anderen Fenster), Status nachziehen, bis er fertig ist.
    refetchInterval: (query) => (query.state.data?.lauf_aktiv || query.state.data?.echtlauf_aktiv ? 10_000 : false),
  })
}

export function probelauf(zeitraum: string) {
  return apiClient.post<GeneratorLaufAntwort>(`/steuerpaket-generator/${encodeURIComponent(zeitraum)}/probelauf`, {})
}

export function echtlauf(zeitraum: string, bestaetigung: string) {
  return apiClient.post<GeneratorLaufAntwort>(`/steuerpaket-generator/${encodeURIComponent(zeitraum)}/echtlauf`, { bestaetigung })
}

export function useSteuerpaketGeneratorLauf() {
  const qc = useQueryClient()
  return useMutation({
    mutationKey: ['steuerpaket-generator-lauf'],
    mutationFn: (lauf: { zeitraum: string; art: 'probelauf' | 'echtlauf'; bestaetigung?: string }) =>
      lauf.art === 'probelauf' ? probelauf(lauf.zeitraum) : echtlauf(lauf.zeitraum, lauf.bestaetigung ?? ''),
    onSuccess: (antwort) => {
      if (antwort.art === 'echtlauf' && antwort.ergebnis === 'ok') {
        void qc.invalidateQueries({ queryKey: ['tax-package-runs'] })
      }
    },
    retry: false,
  })
}
