import { useMutation, useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query'
import { apiClient, apiUrl, ApiError } from './client'
import { invalidiereSteuerSichten } from './taxReport'

export type Steuerfall = 'inland' | 'igl' | 'ausfuhr' | 'reverse_charge'
export type UstSatz = 0 | 0.07 | 0.19
export interface SteuerfallOption {
  id: Steuerfall
  label: string
  hinweis: string | null
  gesperrt: boolean
}
export interface EntwurfPosition {
  description: string
  quantity: number
  einheit: string
  unit_price_netto: number
  ust_rate: UstSatz
}
export interface EntwurfBody {
  customer_id: string
  steuerfall: Steuerfall
  leistungsdatum: string | null
  titel?: string | null
  notiz?: string | null
  zahlungsziel_tage: number
  positionen: EntwurfPosition[]
}
export interface Rechnungsentwurf extends EntwurfBody {
  id: string
  customer_name: string
  updated_at: string
  netto: number
  ust: number
  brutto: number
  befunde: string[]
}
export interface EigeneRechnung {
  id: string
  nummer: string
  art: 'rechnung' | 'storno'
  steuerfall: Steuerfall
  rechnungsdatum: string
  leistungsdatum: string | null
  storno_zu_nummer: string | null
  storniert_durch: string | null
  customer_id: string
  kunde_name: string
  netto: number
  ust: number
  brutto: number
  payment_status: string
  bezahlt_am: string | null
  pdf_sha256: string | null
  dokument: Record<string, unknown>
}
export interface Rechnungsabschluss {
  rechnung: EigeneRechnung
  hinweis: string | null
}
export interface VersandBody { an: string; betreff: string; text: string }
export interface VersandVorgaben extends Omit<VersandBody, 'an'> {
  an: string | null
  dateiname: string
}

export function istEigeneNummer(nummer: string | null | undefined): boolean {
  return nummer?.startsWith('FYR-') ?? false
}

export class Rechnungsfehler extends ApiError {
  constructor(status: number, public befunde: string[]) {
    super(status, befunde.join('; '))
  }
}

async function rechnungsResponse(path: string, init?: RequestInit): Promise<Response> {
  const response = await apiClient.response(path, init)
  if (!response.ok) {
    const body: unknown = await response.json().catch(() => null)
    const detail = body && typeof body === 'object' && 'detail' in body ? body.detail : null
    const befunde = Array.isArray(detail)
      ? detail.map(item => typeof item === 'string' ? item : String(item?.msg ?? 'Ungültige Eingabe.'))
      : [typeof detail === 'string' ? detail : `Anfrage fehlgeschlagen (HTTP ${response.status}).`]
    throw new Rechnungsfehler(response.status, befunde)
  }
  return response
}

function jsonRequest(method: string, body?: unknown): RequestInit {
  return { method, headers: { 'Content-Type': 'application/json' }, body: body === undefined ? undefined : JSON.stringify(body) }
}

export function invalidiereEigeneRechnungen(qc: Pick<QueryClient, 'invalidateQueries'>) {
  for (const key of ['invoices', 'eigene-rechnungen', 'customers', 'belegliste', 'vat-ledger', 'finance-cockpit']) {
    void qc.invalidateQueries({ queryKey: [key] })
  }
  invalidiereSteuerSichten(qc)
}

export function useSteuerfaelleQuery() {
  return useQuery({ queryKey: ['eigene-rechnungen', 'steuerfaelle'], queryFn: ({ signal }) => apiClient.get<SteuerfallOption[]>('/eigene-rechnungen/steuerfaelle', signal) })
}
export function useEntwuerfeQuery() {
  return useQuery({ queryKey: ['eigene-rechnungen', 'entwuerfe'], queryFn: ({ signal }) => apiClient.get<Rechnungsentwurf[]>('/eigene-rechnungen/entwuerfe', signal) })
}
export function ladeEntwurf(id: string, signal?: AbortSignal) {
  return apiClient.get<Rechnungsentwurf>(`/eigene-rechnungen/entwuerfe/${id}`, signal)
}
export function useSpeichereEntwurf() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async ({ id, body }: { id?: string; body: EntwurfBody }): Promise<Rechnungsentwurf> => {
      const response = await rechnungsResponse(`/eigene-rechnungen/entwuerfe${id ? `/${id}` : ''}`, jsonRequest(id ? 'PUT' : 'POST', body))
      return response.json()
    },
    onSuccess: () => { void qc.invalidateQueries({ queryKey: ['eigene-rechnungen', 'entwuerfe'] }) },
  })
}
export function useLoescheEntwurf() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (id: string) => apiClient.delete<void>(`/eigene-rechnungen/entwuerfe/${id}`),
    onSuccess: () => { void qc.invalidateQueries({ queryKey: ['eigene-rechnungen', 'entwuerfe'] }) },
  })
}
export async function finalisiereEntwurf(id: string): Promise<Rechnungsabschluss> {
  return (await rechnungsResponse(`/eigene-rechnungen/entwuerfe/${id}/finalisieren`, jsonRequest('POST'))).json()
}
export function useFinalisiereEntwurf() {
  const qc = useQueryClient()
  return useMutation({ mutationFn: finalisiereEntwurf, onSuccess: () => invalidiereEigeneRechnungen(qc) })
}
export function useEigeneRechnungenQuery() {
  return useQuery({ queryKey: ['eigene-rechnungen', 'liste'], queryFn: ({ signal }) => apiClient.get<EigeneRechnung[]>('/eigene-rechnungen', signal) })
}
export function useEigeneRechnungQuery(id: string | null) {
  return useQuery({ queryKey: ['eigene-rechnungen', id], queryFn: ({ signal }) => apiClient.get<EigeneRechnung>(`/eigene-rechnungen/${id}`, signal), enabled: !!id })
}
export function useStorniereEigeneRechnung() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async (id: string): Promise<Rechnungsabschluss> => (await rechnungsResponse(`/eigene-rechnungen/${id}/storno`, jsonRequest('POST'))).json(),
    onSuccess: () => invalidiereEigeneRechnungen(qc),
  })
}
export function eigeneRechnungPdfUrl(id: string) { return apiUrl(`/eigene-rechnungen/${id}/pdf`) }
export function eigeneRechnungXmlUrl(id: string) { return apiUrl(`/eigene-rechnungen/${id}/zugferd.xml`) }
export function useVersandVorgabenQuery(id: string | null) {
  return useQuery({ queryKey: ['eigene-rechnungen', id, 'versand-vorgaben'], queryFn: ({ signal }) => apiClient.get<VersandVorgaben>(`/eigene-rechnungen/${id}/versand-vorgaben`, signal), enabled: !!id })
}
export async function ladeVersandEntwurf(id: string, body: VersandBody) {
  const response = await rechnungsResponse(`/eigene-rechnungen/${id}/versand-entwurf.eml`, jsonRequest('POST', body))
  return { blob: await response.blob(), pdfSha256: response.headers.get('X-PDF-SHA256') }
}
