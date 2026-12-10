import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ApiError, apiClient, demoBlocked, isDemo } from './client'

export interface Sicherungsbericht {
  ok: boolean
  abweichungen: string[]
  hinweise: string[]
  geprueft_am: string
  umgebung_passt: boolean
  erstellt_am?: string | null
  app_env?: string | null
  app_commit?: string | null
  schema_version?: string
  anzahl_dateien?: number
  anzahl_tabellen?: number
  zeilen_hauptdatenbank?: number
  tabellen?: Record<string, number>
  manifest_sha256?: string
}

export interface Sicherungsstatus {
  zustand: 'keiner' | 'geprueft' | 'vorgemerkt' | 'fehlgeschlagen'
  bericht?: Sicherungsbericht
  fehler?: string | null
  fruehere_staende: { name: string; zeitpunkt: string | null }[]
}

export function dateinameAusDisposition(header: string | null): string {
  const erweitert = header?.match(/filename\*=UTF-8'[^']*'([^;]+)/i)
  if (erweitert) {
    try { return decodeURIComponent(erweitert[1].trim()) } catch { /* Einfachen Dateinamen versuchen. */ }
  }
  const einfach = header?.match(/filename\s*=\s*(?:"([^"]+)"|([^;]+))/i)
  return einfach?.[1] || einfach?.[2]?.trim() || 'fynestra-sicherung.fbk'
}

export async function exportieren(passwort: string): Promise<{ blob: Blob; dateiname: string }> {
  if (isDemo) demoBlocked()
  const path = '/datensicherung/export'
  const res = await apiClient.response(path, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ passwort }),
  })
  if (!res.ok) {
    const body = await res.text().catch(() => '')
    let message = body
    try {
      const parsed = JSON.parse(body)
      if (typeof parsed?.detail === 'string') message = parsed.detail
      else if (Array.isArray(parsed?.detail)) message = parsed.detail.map((e: { msg?: string }) => e.msg ?? '').join('; ')
    } catch { /* Rohtext behalten. */ }
    throw new ApiError(res.status, message || `HTTP ${res.status}: ${path}`)
  }
  return { blob: await res.blob(), dateiname: dateinameAusDisposition(res.headers.get('Content-Disposition')) }
}

export async function einspielen(datei: File, passwort: string): Promise<Sicherungsbericht> {
  if (isDemo) demoBlocked()
  const form = new FormData()
  form.append('datei', datei)
  form.append('passwort', passwort)
  return apiClient.upload('/datensicherung/einspielen', form)
}

export async function holeStatus(): Promise<Sicherungsstatus> {
  if (isDemo) return { zustand: 'keiner', fruehere_staende: [] }
  return apiClient.get('/datensicherung/status')
}

export async function vormerken(andereUmgebungErlauben: boolean) {
  if (isDemo) demoBlocked()
  return apiClient.post<{ zustand: 'vorgemerkt'; hinweis: string }>('/datensicherung/vormerken', {
    bestaetigen: true, andere_umgebung_erlauben: andereUmgebungErlauben,
  })
}

export async function verwerfen() {
  if (isDemo) demoBlocked()
  return apiClient.post<{ zustand: 'keiner' }>('/datensicherung/verwerfen', {})
}

export const sicherungsstatusKey = ['datensicherung'] as const

export function useSicherungsstatus() {
  return useQuery({
    queryKey: sicherungsstatusKey, queryFn: holeStatus,
    refetchOnWindowFocus: false, refetchOnReconnect: false, retry: false,
  })
}

// Passwörter werden direkt aus der Komponente übergeben, niemals als Mutation-Variablen gespeichert.
export function useVormerken() {
  const qc = useQueryClient()
  return useMutation({ mutationFn: vormerken, onSuccess: () => qc.invalidateQueries({ queryKey: sicherungsstatusKey }) })
}

export function useVerwerfen() {
  const qc = useQueryClient()
  return useMutation({ mutationFn: verwerfen, onSuccess: () => qc.invalidateQueries({ queryKey: sicherungsstatusKey }) })
}
