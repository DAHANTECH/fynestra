import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ApiError, apiClient } from './client'

// ELSTER-Übertragungsprotokoll (Teilauftrag 1, docs/steuerpaket/spec-übertragungsprotokoll-upload.md):
// Momentaufnahme der heruntergeladenen XML, Upload des Protokolls, Stand je Zeitraum.

export type ProtokollPeriodKind = 'monat' | 'quartal'

export interface ProtokollPeriode {
  year: number
  kind: ProtokollPeriodKind
  index: number
}

export interface ProtokollStand {
  status: 'fehlt' | 'übernommen' | 'bereits übernommen' | 'link folgt'
  transferticket?: string
  eingang_server_at?: string
  drive_link?: string | null
  datei?: string
}

export interface ProtokollAbweichung {
  feld: string
  soll: string | null
  ist: string | null
}

/** 422 des Uploads: Protokoll unlesbar oder abweichend; nichts wurde übernommen. */
export class ProtokollAbgelehnt extends Error {
  constructor(message: string, public abweichungen: ProtokollAbweichung[]) {
    super(message)
    this.name = 'ProtokollAbgelehnt'
  }
}

export interface ExportSnapshotBody {
  period_year: number
  period_kind: ProtokollPeriodKind
  period_index: number
  berichtigt: boolean
  kennzahlen: Record<string, number>
  xml: string
}

/** UVA-Auswahl-ID ('2026-07' oder '2026-Q3') als Abgabezeitraum; sonst null. */
export function protokollPeriode(id: string): ProtokollPeriode | null {
  const quartal = id.match(/^(\d{4})-Q([1-4])$/)
  if (quartal) return { year: Number(quartal[1]), kind: 'quartal', index: Number(quartal[2]) }
  const monat = id.match(/^(\d{4})-(\d{2})$/)
  if (monat && Number(monat[2]) >= 1 && Number(monat[2]) <= 12) {
    return { year: Number(monat[1]), kind: 'monat', index: Number(monat[2]) }
  }
  return null
}

/** '2026-08-14T10:52:08' -> '14.08.2026, 10:52' (Ortszeit laut Protokoll, keine Umrechnung). */
export function eingangText(iso: string | undefined): string {
  const teile = iso?.match(/^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})/)
  return teile ? `${teile[3]}.${teile[2]}.${teile[1]}, ${teile[4]}:${teile[5]}` : (iso ?? '')
}

const periodQuery = (p: ProtokollPeriode) =>
  `period_year=${p.year}&period_kind=${p.kind}&period_index=${p.index}`

export function saveExportSnapshot(body: ExportSnapshotBody) {
  return apiClient.post<{ id: string; xml_sha256: string }>('/ustva/export-snapshot', body)
}

// Response-Zugang: Die 422-Antwort enthält die anzuzeigenden Abweichungen.
export async function uploadProtokoll(periode: ProtokollPeriode, datei: File): Promise<ProtokollStand> {
  const form = new FormData()
  form.append('datei', datei)
  const res = await apiClient.response(`/ustva/protokoll?${periodQuery(periode)}`, { method: 'POST', body: form })
  const text = await res.text()
  let body: { detail?: unknown; abweichungen?: unknown } | null = null
  try {
    body = text ? JSON.parse(text) : null
  } catch { /* kein JSON -> Rohtext */ }
  const detail = typeof body?.detail === 'string' ? body.detail : null
  if (res.status === 422) {
    throw new ProtokollAbgelehnt(
      detail ?? 'Das Protokoll wurde abgelehnt.',
      Array.isArray(body?.abweichungen) ? (body.abweichungen as ProtokollAbweichung[]) : [],
    )
  }
  if (!res.ok) throw new ApiError(res.status, detail ?? (text || `HTTP ${res.status}`))
  return body as ProtokollStand
}

export function useProtokollStandQuery(periode: ProtokollPeriode | null) {
  return useQuery({
    queryKey: ['ustva-protokoll', periode?.year, periode?.kind, periode?.index],
    queryFn: () => apiClient.get<ProtokollStand>(`/ustva/protokoll?${periodQuery(periode as ProtokollPeriode)}`),
    enabled: periode !== null,
  })
}

export function useProtokollUpload() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ periode, datei }: { periode: ProtokollPeriode; datei: File }) => uploadProtokoll(periode, datei),
    onSuccess: () => {
      for (const key of ['ustva-protokoll', 'tax-filing', 'tax-package-runs', 'steuerpaket-preview', 'steuerpaket-zahlungshistorie']) {
        qc.invalidateQueries({ queryKey: [key] })
      }
    },
  })
}
