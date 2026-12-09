import { useQuery } from '@tanstack/react-query'
import { apiClient } from './client'
import type { ExpenseItem } from './types'

interface ExpenseFilters {
  vendor_id?: string
  year?: number
  month?: number
  limit?: number
}

export function useExpensesQuery(filters: ExpenseFilters) {
  const params = new URLSearchParams()
  if (filters.vendor_id) params.set('vendor_id', filters.vendor_id)
  if (filters.year)      params.set('year',      String(filters.year))
  if (filters.month)     params.set('month',     String(filters.month))
  if (filters.limit)     params.set('limit',     String(filters.limit))
  const qs = params.toString()

  return useQuery({
    queryKey: ['expenses', filters],
    queryFn: ({ signal }) =>
      apiClient.get<ExpenseItem[]>(`/expenses${qs ? `?${qs}` : ''}`, signal),
    // Kein placeholderData — verhindert dass Expenses von Vendor A
    // kurz im Drawer von Vendor B erscheinen (Race/Stale)
    enabled: !!filters.vendor_id,
  })
}
