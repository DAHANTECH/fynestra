import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { apiClient } from './client'
import { invalidiereSteuerSichten } from './taxReport'
import type { VendorRow, VendorWrite } from './types'

export interface VendorFilters {
  status?: string
  search?: string
  category_id?: string
  over_plan?: 1 | 0    // 1 = nur Vendors die Jahresbudget bereits überschritten (v2-DB)
  year?: number        // Benötigt wenn over_plan=1
  date_from?: string   // ISO YYYY-MM-DD, Zeitraum-Start (überschreibt year fuer Expense-Filter)
  date_to?: string     // ISO YYYY-MM-DD, Zeitraum-Ende
}

export function useVendorsQuery(filters: VendorFilters) {
  const params = new URLSearchParams()
  if (filters.status)            params.set('status',      filters.status)
  if (filters.search)            params.set('search',      filters.search)
  if (filters.category_id)       params.set('category_id', filters.category_id)
  if (filters.over_plan === 1)   params.set('over_plan',   '1')
  if (filters.year)              params.set('year',        String(filters.year))
  if (filters.date_from)         params.set('date_from',   filters.date_from)
  if (filters.date_to)           params.set('date_to',     filters.date_to)
  const qs = params.toString()

  return useQuery({
    queryKey: ['vendors', filters],
    queryFn: ({ signal }) =>
      apiClient.get<VendorRow[]>(`/vendors${qs ? `?${qs}` : ''}`, signal),
    placeholderData: prev => prev,
  })
}

// ---- Mutations (Slice 2 - CRUD) ----
// Nach jeder Schreibaktion ['vendors'] invalidieren (Liste + Summary neu laden).
// ['categories'] ebenfalls: die Kategorie-Zuordnung kann sich aendern, der
// Kategorie-Filter wird daraus gespeist.
function useVendorInvalidation() {
  const qc = useQueryClient()
  return () => {
    qc.invalidateQueries({ queryKey: ['vendors'] })
    qc.invalidateQueries({ queryKey: ['categories'] })
    // Land und biz_share bestimmen Vorsteuer und Sperre.
    invalidiereSteuerSichten(qc)
  }
}

// year fliesst in den Query-Param: der Server berechnet ist_jahr der
// zurueckgegebenen Zeile jahresspezifisch (konsistent mit der Liste).
export function useCreateVendor(year?: number) {
  const invalidate = useVendorInvalidation()
  return useMutation({
    mutationFn: (body: VendorWrite) =>
      apiClient.post<VendorRow>(`/vendors${year ? `?year=${year}` : ''}`, body),
    onSuccess: invalidate,
  })
}

export function useUpdateVendor(year?: number) {
  const invalidate = useVendorInvalidation()
  return useMutation({
    mutationFn: ({ id, body }: { id: string; body: VendorWrite }) =>
      apiClient.put<VendorRow>(`/vendors/${id}${year ? `?year=${year}` : ''}`, body),
    onSuccess: invalidate,
  })
}

export function useDeleteVendor() {
  const invalidate = useVendorInvalidation()
  return useMutation({
    mutationFn: (id: string) => apiClient.delete<void>(`/vendors/${id}`),
    onSuccess: invalidate,
  })
}
