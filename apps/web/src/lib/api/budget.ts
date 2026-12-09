import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { apiClient } from './client'

// Budget-Planer-Items (B2 Slice 5). Persistiert NUR User-Items; das KV/PV-Auto-Item leitet die
// Sektion aus dem Kern-Rechner ab und stellt es voran (keine Persistenz abgeleiteter Werte).

/** Eine gespeicherte Budget-Zeile, wie sie das Backend zurueckgibt. */
export interface BudgetItem {
  id: string
  label: string
  /** Ganze Euro / Monat. */
  amount: number
  position: number
  created_at: string
  updated_at: string | null
}

/** POST/PUT-Body: Label + Betrag (position vergibt das Backend). */
export interface BudgetItemBody {
  label: string
  amount: number
}

export function useBudgetItemsQuery() {
  return useQuery({
    queryKey: ['budget-items'],
    queryFn: ({ signal }) => apiClient.get<{ items: BudgetItem[] }>('/budget-items', signal),
  })
}

export function useAddBudgetItem() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (body: BudgetItemBody) => apiClient.post<{ item: BudgetItem }>('/budget-items', body),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['budget-items'] }) },
  })
}

export function useUpdateBudgetItem() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ id, body }: { id: string; body: BudgetItemBody }) =>
      apiClient.put<{ item: BudgetItem }>(`/budget-items/${id}`, body),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['budget-items'] }) },
  })
}

export function useDeleteBudgetItem() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (id: string) => apiClient.delete<{ deleted: boolean }>(`/budget-items/${id}`),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['budget-items'] }) },
  })
}

// ---- Budget-Einstellungen: Einkommens-Override (026) ----
// manual_income = null bedeutet "auto": das Kern-Netto des Rechners bleibt die einzige
// Default-Quelle. Ein gesetzter Wert ist ein bewusstes Override (keine zweite Wahrheit,
// kein Reverse-Write-back in den Rechner).

/** Budget-weite Einstellungen, wie sie das Backend zurueckgibt. */
export interface BudgetSetting {
  /** Manuelles Monats-Netto-Override, oder null fuer "auto" (Kern-Netto). */
  manual_income: number | null
}

export function useBudgetSettingQuery() {
  return useQuery({
    queryKey: ['budget-setting'],
    queryFn: ({ signal }) => apiClient.get<BudgetSetting>('/budget-setting', signal),
  })
}

export function useUpdateBudgetSetting() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (body: BudgetSetting) => apiClient.put<BudgetSetting>('/budget-setting', body),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['budget-setting'] }) },
  })
}
