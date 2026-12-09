import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { apiClient, isDemo, demoBlocked } from './client'

export interface FieldSpec {
  key: string
  label: string
  secret: boolean
  filled: boolean
  value?: string | null   // nur fuer nicht-geheime, gefuellte Felder gesetzt
}

export interface IntegrationStatus {
  service: string
  category: 'ai' | 'data'
  label: string
  fields: FieldSpec[]
  note?: string | null
  oauth_authorized?: boolean
  oauth_scopes?: string[]
  oauth_has_drive_file?: boolean
  oauth_reauth_required?: boolean
  configured: boolean
  status: 'untested' | 'ok' | 'error'
  testable: boolean
  last_tested_at?: string | null
  last_message?: string | null
}

export interface TestResult { ok: boolean; message: string }

export function useIntegrationsQuery() {
  return useQuery({
    queryKey: ['integrations'],
    queryFn: ({ signal }) => apiClient.get<IntegrationStatus[]>('/integrations', signal),
  })
}

export function useSaveCredential() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ service, fields }: { service: string; fields: Record<string, string> }) =>
      apiClient.put<{ service: string; saved: boolean }>(`/integrations/${service}`, { fields }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['integrations'] }) },
  })
}

export function useResetCredential() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (service: string) =>
      apiClient.delete<{ service: string; removed: boolean }>(`/integrations/${service}`),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['integrations'] }) },
  })
}

// Startet den Google-Drive-OAuth-Flow: holt die Consent-URL und leitet den Browser dorthin.
export async function startGoogleDriveOAuth(returnTo?: string): Promise<void> {
  if (isDemo) demoBlocked()
  const query = returnTo ? `?return_to=${encodeURIComponent(returnTo)}` : ''
  const { url } = await apiClient.get<{ url: string }>(`/integrations/google_drive/oauth/start${query}`)
  window.location.href = url
}

export function useResetAllCredentials() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: () =>
      apiClient.delete<{ removed_count: number }>('/integrations?confirm=true'),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['integrations'] }) },
  })
}

export function useTestIntegration() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (service: string) =>
      apiClient.post<TestResult>(`/integrations/${service}/test`, {}),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['integrations'] }) },
  })
}
