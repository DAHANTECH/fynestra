import { useQuery } from '@tanstack/react-query'
import { ApiError, apiClient } from './client'

export type Grundlage = 'einwilligung' | 'bestandskunde_7_3' | 'widerspruch' | 'grundlage_fehlt' | 'ohne_email'

export interface UwgKriterium {
  belegt: boolean | null
  text: string
}

export interface KundenansichtKunde {
  id: string
  name: string
  email: string | null
  plz: string | null
  ort: string | null
  land: string | null
  ust_idnr: string | null
  b2b: boolean
  produkte: string[]
  lat: number | null
  lon: number | null
  karten_plz: string | null
  entfernung_km: number | null
  grundlage: Grundlage
  grundlage_text: string
  nachweis_quelle: string | null
  nachweis_datum: string | null
  uwg_7_3: Record<string, UwgKriterium>
}

export interface KundenansichtDaten {
  gesamt: number
  je_land: { land: string; anzahl: number }[]
  b2b_mit_ustidnr: number
  mit_koordinate: number
  ohne_koordinate: number
  grundlagen: Record<Grundlage, number>
  exportbereit: number
  produkte: string[]
  laender: string[]
  einwilligungsnachweise: number
  widersprüche: number
  kunden: KundenansichtKunde[]
  zentrum: { lat: number; lon: number } | null
}

export interface KundenansichtFilter {
  land?: string
  produkt?: string
  zentrumLand?: 'DE' | 'AT' | 'CH'
  zentrumPlz?: string
  radiusKm?: number
}

/** Dieselben Parameter für Ansicht und Export: die Datei enthält genau die gezeigte Auswahl. */
export function kundenansichtQuery(filter: KundenansichtFilter): string {
  const params = new URLSearchParams()
  if (filter.land) params.set('land', filter.land)
  if (filter.produkt) params.set('produkt', filter.produkt)
  if (filter.zentrumPlz && filter.radiusKm) {
    params.set('zentrum_land', filter.zentrumLand ?? 'DE')
    params.set('zentrum_plz', filter.zentrumPlz)
    params.set('radius_km', String(filter.radiusKm))
  }
  const qs = params.toString()
  return qs ? `?${qs}` : ''
}

export function useKundenansichtQuery(filter: KundenansichtFilter) {
  return useQuery({
    queryKey: ['kundenansicht', filter],
    queryFn: ({ signal }) => apiClient.get<KundenansichtDaten>(`/kundenansicht${kundenansichtQuery(filter)}`, signal),
    staleTime: 60_000,
  })
}

export interface BrevoExport {
  blob: Blob
  exportiert: number
  grundlageFehlt: number
}

/** Zähler aus dem Kopf der Antwort: sie beschreiben genau die heruntergeladene Datei. */
export async function ladeBrevoExport(filter: KundenansichtFilter): Promise<BrevoExport> {
  const res = await apiClient.response(`/kundenansicht/brevo-export.csv${kundenansichtQuery(filter)}`)
  if (!res.ok) {
    const body = await res.text().catch(() => '')
    let message = body
    try {
      const parsed = JSON.parse(body)
      if (typeof parsed?.detail === 'string') message = parsed.detail
    } catch { /* Rohtext behalten */ }
    throw new ApiError(res.status, message || 'Export fehlgeschlagen.')
  }
  const exportiert = Number(res.headers.get('X-Anzahl-Exportiert'))
  const grundlageFehlt = Number(res.headers.get('X-Anzahl-Grundlage-Fehlt'))
  if (!Number.isInteger(exportiert) || !Number.isInteger(grundlageFehlt)) {
    throw new ApiError(500, 'Export ohne Zähler erhalten.')
  }
  return { blob: await res.blob(), exportiert, grundlageFehlt }
}

export interface NachweisImport {
  neu: number
  aktualisiert: number
  gleich_geblieben: number
  abgelehnt: number
  fehler: string[]
}

export function importiereNachweise(file: File): Promise<NachweisImport> {
  const form = new FormData()
  form.append('file', file)
  return apiClient.upload<NachweisImport>('/kundenansicht/nachweise/import-csv', form)
}
