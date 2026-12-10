import { useQuery } from '@tanstack/react-query'
import { apiClient } from './client'

export interface ErsteSchritteStatus {
  firmenprofil: boolean
  bankumsaetze: number
  ausgabebelege: number
  rechnungen: number
  kunden: number
  fixkosten: number
  fahrten: number
}

export function useErsteSchritte() {
  return useQuery({
    queryKey: ['erste-schritte'],
    queryFn: ({ signal }) => apiClient.get<ErsteSchritteStatus>('/erste-schritte', signal),
    staleTime: 0,
  })
}
