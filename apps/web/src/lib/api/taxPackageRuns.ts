import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ApiError, apiClient } from './client'

export type TaxPackageType = 'de_paket' | 'de_ustva' | 'at_uva' | 'oss' | 'jahresabschluss'
export type TaxPackagePeriodKind = 'monat' | 'quartal' | 'jahr'
export type TaxPackageStatus = 'prepared' | 'submitted' | 'paid'

export interface TaxPackageRun {
  id: string
  package_key: string
  package_type: TaxPackageType
  country: 'DE' | 'AT' | 'EU'
  period_year: number
  period_kind: TaxPackagePeriodKind
  period_index: number
  status: TaxPackageStatus
  prepared_at: string | null
  submitted_at: string | null
  paid_at: string | null
  package_ref: string | null
  protocol_ref: string | null
  note: string | null
  created_at: string
  updated_at: string | null
}

export interface TaxPackageRunUpsert {
  package_type: TaxPackageType
  period_year: number
  period_kind: TaxPackagePeriodKind
  period_index: number
  status: TaxPackageStatus
  package_ref?: string | null
  protocol_ref?: string | null
  note?: string | null
  submitted_at_override?: string | null
}

export interface TaxPackageBundleBuildRequest {
  package_type: TaxPackageType
  period_year: number
  period_kind: TaxPackagePeriodKind
  period_index: number
  confirmed: boolean
  drive_folder_ref?: string | null
}

export interface TaxPackageBundleDownload {
  blob: Blob
  filename: string
  folderName: string | null
  fileCount: number | null
  warningCount: number | null
}

export interface TaxPackageDriveUploadRequest {
  package_type: TaxPackageType
  period_year: number
  period_kind: TaxPackagePeriodKind
  period_index: number
  confirmed: boolean
  drive_upload_confirmed: boolean
  drive_parent_ref?: string | null
  persist_package_ref?: boolean
}

export interface TaxPackageDriveUploadResponse {
  mode: 'drive-write-confirmed'
  folderId: string
  folderName: string
  folderUrl: string
  fileId: string
  fileName: string
  fileUrl: string
  created: boolean
  packageRefSaved: boolean
  packageRef: string
  fileCount: number
  warningCount: number
}

export interface TaxPackageDriveSyncExportResponse {
  mode: 'local-drive-sync-export'
  folderName: string
  folderUrl: string
  localPath: string
  archivedPath: string | null
  packageRefSaved: boolean
  packageRef: string
  fileCount: number
  warningCount: number
  writtenFileCount: number
  receiptCoverageStatus: string
  missingReceiptCount: number
  coverageManifestPath: string | null
  exportedFolders: Array<{
    periodKind: 'monat' | 'quartal'
    periodIndex: number
    folderName: string
    localPath: string
    archivedPath: string | null
    fileCount: number
    warningCount: number
    writtenFileCount: number
    receiptCoverageStatus: string
    missingReceiptCount: number
    coverageManifestPath: string | null
  }>
}

function filenameFromContentDisposition(header: string | null): string | null {
  if (!header) return null
  const match = /filename="([^"]+)"/i.exec(header) ?? /filename=([^;]+)/i.exec(header)
  return match?.[1]?.trim() || null
}

export async function downloadTaxPackageBundle(body: TaxPackageBundleBuildRequest): Promise<TaxPackageBundleDownload> {
  const res = await apiClient.response('/tax-package/bundle', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
  if (!res.ok) {
    const raw = await res.text().catch(() => '')
    let message = raw
    try {
      const parsed = JSON.parse(raw)
      if (typeof parsed?.detail === 'string') message = parsed.detail
      else if (Array.isArray(parsed?.detail)) {
        message = parsed.detail.map((item: { msg?: string }) => item.msg ?? '').join('; ')
      }
    } catch { /* response was not JSON */ }
    throw new ApiError(res.status, message || `HTTP ${res.status}: /tax-package/bundle`)
  }
  return {
    blob: await res.blob(),
    filename: filenameFromContentDisposition(res.headers.get('Content-Disposition')) ?? 'FYNESTRA_Steuerpaket.zip',
    folderName: res.headers.get('X-Fynestra-Tax-Package-Folder'),
    fileCount: Number(res.headers.get('X-Fynestra-Tax-Package-Files')) || null,
    warningCount: Number(res.headers.get('X-Fynestra-Tax-Package-Warnings')) || null,
  }
}

export async function uploadTaxPackageBundleToDrive(body: TaxPackageDriveUploadRequest): Promise<TaxPackageDriveUploadResponse> {
  const response = await apiClient.post<{
    mode: 'drive-write-confirmed'
    folder_id: string
    folder_name: string
    folder_url: string
    file_id: string
    file_name: string
    file_url: string
    created: boolean
    package_ref_saved: boolean
    package_ref: string
    file_count: number
    warning_count: number
  }>('/tax-package/bundle/drive-upload', body)
  return {
    mode: response.mode,
    folderId: response.folder_id,
    folderName: response.folder_name,
    folderUrl: response.folder_url,
    fileId: response.file_id,
    fileName: response.file_name,
    fileUrl: response.file_url,
    created: response.created,
    packageRefSaved: response.package_ref_saved,
    packageRef: response.package_ref,
    fileCount: response.file_count,
    warningCount: response.warning_count,
  }
}

export async function exportTaxPackageBundleToDriveSync(body: TaxPackageDriveUploadRequest): Promise<TaxPackageDriveSyncExportResponse> {
  const response = await apiClient.post<{
    mode: 'local-drive-sync-export'
    folder_name: string
    folder_url: string
    local_path: string
    archived_path: string | null
    package_ref_saved: boolean
    package_ref: string
    file_count: number
    warning_count: number
    written_file_count: number
    receipt_coverage_status: string
    missing_receipt_count: number
    coverage_manifest_path: string | null
    exported_folders: Array<{
      period_kind: 'monat' | 'quartal'
      period_index: number
      folder_name: string
      local_path: string
      archived_path: string | null
      file_count: number
      warning_count: number
      written_file_count: number
      receipt_coverage_status: string
      missing_receipt_count: number
      coverage_manifest_path: string | null
    }>
  }>('/tax-package/bundle/drive-sync-export', body)
  return {
    mode: response.mode,
    folderName: response.folder_name,
    folderUrl: response.folder_url,
    localPath: response.local_path,
    archivedPath: response.archived_path,
    packageRefSaved: response.package_ref_saved,
    packageRef: response.package_ref,
    fileCount: response.file_count,
    warningCount: response.warning_count,
    writtenFileCount: response.written_file_count,
    receiptCoverageStatus: response.receipt_coverage_status,
    missingReceiptCount: response.missing_receipt_count,
    coverageManifestPath: response.coverage_manifest_path,
    exportedFolders: response.exported_folders.map(folder => ({
      periodKind: folder.period_kind,
      periodIndex: folder.period_index,
      folderName: folder.folder_name,
      localPath: folder.local_path,
      archivedPath: folder.archived_path,
      fileCount: folder.file_count,
      warningCount: folder.warning_count,
      writtenFileCount: folder.written_file_count,
      receiptCoverageStatus: folder.receipt_coverage_status,
      missingReceiptCount: folder.missing_receipt_count,
      coverageManifestPath: folder.coverage_manifest_path,
    })),
  }
}

export function taxPackageRunKey(
  packageType: TaxPackageType,
  year: number,
  periodKind: TaxPackagePeriodKind,
  periodIndex: number,
) {
  const pk = periodKind === 'monat' ? 'M' : periodKind === 'quartal' ? 'Q' : 'Y'
  return `${packageType}:${year}:${pk}${periodIndex}`
}

export function useTaxPackageRunsQuery(year: number) {
  return useQuery({
    queryKey: ['tax-package-runs', year],
    queryFn: ({ signal }) =>
      apiClient.get<{ runs: TaxPackageRun[] }>(`/tax-package-runs?year=${year}`, signal),
  })
}

export function useUpsertTaxPackageRun() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (body: TaxPackageRunUpsert) =>
      apiClient.put<{ run: TaxPackageRun }>('/tax-package-runs', body),
    onSuccess: (_data, vars) => {
      qc.invalidateQueries({ queryKey: ['tax-package-runs', vars.period_year] })
    },
  })
}

export interface TaxPackageRunDeleteRequest {
  package_type: TaxPackageType
  period_year: number
  period_kind: TaxPackagePeriodKind
  period_index: number
}

// Nimmt eine Paket-Markierung zurueck. Noetig, weil der Status server-seitig nur
// monoton vorwaerts kann (kein Reset ueber PUT) - Loeschen ist der einzige Weg,
// eine falsche/versehentliche Einreichung sauber rueckgaengig zu machen.
export function useDeleteTaxPackageRun() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (body: TaxPackageRunDeleteRequest) => {
      const q = new URLSearchParams({
        package_type: body.package_type,
        period_year: String(body.period_year),
        period_kind: body.period_kind,
        period_index: String(body.period_index),
      })
      return apiClient.delete<{ deleted: boolean }>(`/tax-package-runs?${q.toString()}`)
    },
    onSuccess: (_data, vars) => {
      qc.invalidateQueries({ queryKey: ['tax-package-runs', vars.period_year] })
    },
  })
}
