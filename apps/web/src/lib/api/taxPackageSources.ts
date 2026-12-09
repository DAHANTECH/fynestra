import { useQuery } from '@tanstack/react-query'
import { apiClient } from './client'

export type TaxPackageSourceId = 'fyrst_csv' | 'woocommerce' | 'paypal' | 'stripe' | 'stripe_csv' | 'paypal_csv' | 'gmail' | 'tank_inbox'
export type TaxPackageSourceKind = 'csv' | 'api' | 'imap' | 'inbox'
// Fachliche Quellen-Kategorie kommt vom Backend (P3 #4) - das Frontend gruppiert danach, statt
// die Zuordnung selbst hartzukodieren. 'umsatz' = Steuer-KZ-/Kontoquelle, 'beleg' = Nachweis-Quelle.
export type TaxPackageSourceCategory = 'umsatz' | 'beleg'
export type TaxPackageSourceLocalFirst = 'possible' | 'partial' | 'not_possible'
export type TaxPackageSourceUiStatus = 'manual_ready' | 'needs_credentials' | 'configured' | 'connection_error' | 'planned' | 'blocked'
export type TaxPackageConnectionStatus = 'untested' | 'ok' | 'error' | 'not_applicable'

export interface TaxPackageSourceReadiness {
  id: TaxPackageSourceId
  label: string
  kind: TaxPackageSourceKind
  category: TaxPackageSourceCategory
  local_first: TaxPackageSourceLocalFirst
  ui_status: TaxPackageSourceUiStatus
  configured: boolean
  testable: boolean
  connection_status: TaxPackageConnectionStatus
  last_message: string | null
  coverage: string
  decision: string
  action_label: string
  action_enabled: boolean
  action_reason: string
  evidence: string[]
  next_step: string
  month_grid?: string[] | null
}

export interface TaxPackageSourceOrchestration {
  default_mode: 'polling_background_task'
  job_status_storage: 'persistent_import_job_required'
  sse_required: boolean
  note: string
}

export interface DriveFolderLink {
  label: string
  url: string
}

export interface TaxPackageSourceReadinessResponse {
  sources: TaxPackageSourceReadiness[]
  orchestration: TaxPackageSourceOrchestration
  drive_folders?: DriveFolderLink[]
}

export function useTaxPackageSourceReadinessQuery(year?: number) {
  return useQuery({
    queryKey: ['tax-package-source-readiness', year],
    queryFn: ({ signal }) =>
      apiClient.get<TaxPackageSourceReadinessResponse>(
        year ? `/tax-package/source-readiness?year=${year}` : '/tax-package/source-readiness',
        signal,
      ),
  })
}
