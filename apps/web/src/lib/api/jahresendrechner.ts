import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { apiClient } from './client'
import type { JahresendEingaben } from '@/pages/jahresendrechner/modell'

export type JahresendPlan = JahresendEingaben & {
  materialAktiv?: boolean
  vergleich?: JahresendEingaben | null
}
export interface IstWert<T = number> { wert: T | null; quelle: string; stand: string | null }
export interface JahresendIst {
  kontostand: IstWert
  gewinnBisher: IstWert & { belegeMitZahlungsdatum?: number; belegeNachRechnungsdatum?: number }
  vorauszahlungenEst: IstWert
  vorauszahlungenGewst: IstWert
  hebesatz: IstWert
  ueberschussRuhigMonat: IstWert & { monatswerte?: { monat: number; saldo: number | null; stand: string; abgeschlossen: boolean }[] }
  vorauszahlungenFolgejahr: IstWert<{ [K in keyof JahresendEingaben['vorauszahlungenFolgejahr']]: number | null }> & {
    eintraege?: { id: string; titel: string; faellig: string; betrag: number | null }[]
    hinweise?: string[]
  }
}

export function useJahresendPlan(jahr: number) {
  return useQuery({
    queryKey: ['jahresendrechner', jahr],
    queryFn: ({ signal }) => apiClient.get<Partial<JahresendPlan> | null>(`/jahresendrechner/${jahr}`, signal),
  })
}
export function useJahresendIst(jahr: number) {
  return useQuery({
    queryKey: ['jahresendrechner', jahr, 'ist'],
    queryFn: ({ signal }) => apiClient.get<JahresendIst>(`/jahresendrechner/${jahr}/ist`, signal),
  })
}
export function useSpeichereJahresendPlan(jahr: number) {
  const client = useQueryClient()
  return useMutation({
    mutationFn: (plan: JahresendPlan) => apiClient.put<JahresendPlan>(`/jahresendrechner/${jahr}`, plan),
    onMutate: async (plan: JahresendPlan) => {
      const key = ['jahresendrechner', jahr]
      await client.cancelQueries({ queryKey: key, exact: true })
      const stand = client.getQueryState(key)
      return {
        version: stand?.dataUpdateCount,
        passend: stand?.data === undefined || JSON.stringify(stand.data) === JSON.stringify(plan),
      }
    },
    onSuccess: (antwort, plan, kontext) => {
      const key = ['jahresendrechner', jahr]
      if (kontext?.passend && client.getQueryState(key)?.dataUpdateCount === kontext.version) {
        client.setQueryData(key, antwort ?? plan)
      }
    },
  })
}
