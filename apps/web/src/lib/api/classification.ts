import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { apiClient, apiUrl } from './client'
import { invalidiereSteuerSichten } from './taxReport'

export interface SampleBeleg {
  external_id: string
  date: string
  brutto: number | null
  invoice_number: string | null
}

export interface QueueVendor {
  vendor_id: string
  name: string
  land: string | null
  belege: number
  netto: number
  sample: SampleBeleg | null
  junk: boolean
}

export interface QueueResponse {
  open_vendors: QueueVendor[]
  total_belege: number
  resolved_belege: number
  open_belege: number
}

export interface VendorDecision {
  vendor_id: string
  action: 'classify' | 'review'
  land?: string | null
}

export interface DecisionResult {
  vendor_id: string
  action: string
  treatment: string | null
  belege_updated: number
}

export function useClassificationQueue() {
  return useQuery({
    queryKey: ['classification-queue'],
    queryFn: ({ signal }) => apiClient.get<QueueResponse>('/classification/queue', signal),
  })
}

export function useVendorDecision() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (d: VendorDecision) => apiClient.post<DecisionResult>('/classification/vendor', d),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['classification-queue'] })
      // Lieferantenland, § 13b-Satz und Prüfvorbehalt ändern Sperre und Kennzahlen.
      invalidiereSteuerSichten(qc)
    },
  })
}

// PDF-Proxy-URL (vite proxyt /api -> Backend). Direkt als <iframe src> nutzbar.
export function voucherFileUrl(externalId: string): string {
  return apiUrl(`/classification/voucher-file/${encodeURIComponent(externalId)}`)
}

export interface AttachResult {
  external_id: string
  beleg_path: string
  bytes: number
}

// PDF als Roh-Body senden; der zentrale Response-Zugang erhält den Content-Type.
export async function uploadInvoice(externalId: string, file: File): Promise<AttachResult> {
  const res = await apiClient.response(`/classification/beleg/${encodeURIComponent(externalId)}/invoice`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/pdf' },
    body: file,
  })
  if (!res.ok) {
    let msg = `HTTP ${res.status}`
    try { const j = await res.json(); if (j?.detail) msg = j.detail } catch { /* ignore */ }
    throw new Error(msg)
  }
  return res.json()
}
