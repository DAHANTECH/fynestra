import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { apiClient } from './client'

export interface CustomField {
  id: string
  scope: 'customer_profile'
  label: string
  value?: string | null
  position: number
  created_at: string
  updated_at?: string | null
}

export type CustomConnectionCategory = 'data' | 'ai'
export type CustomConnectionGroupKey = 'accounting' | 'receipts' | 'other' | 'ai'

export interface CustomConnection {
  id: string
  category: CustomConnectionCategory
  group_key?: CustomConnectionGroupKey | null
  label: string
  endpoint_url?: string | null
  configured: boolean
  field_keys: string[]
  status: 'untested' | 'ok' | 'error'
  last_message?: string | null
  created_at: string
  updated_at?: string | null
}

export function useCustomFieldsQuery() {
  return useQuery({
    queryKey: ['settings-custom-fields', 'customer_profile'],
    queryFn: ({ signal }) =>
      apiClient.get<CustomField[]>('/settings/custom-fields?scope=customer_profile', signal),
  })
}

export function useCreateCustomField() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (body: { label: string; value?: string | null }) =>
      apiClient.post<CustomField>('/settings/custom-fields', { ...body, scope: 'customer_profile' }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['settings-custom-fields'] }) },
  })
}

export function useUpdateCustomField() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ id, ...body }: { id: string; label?: string; value?: string | null }) =>
      apiClient.patch<CustomField>(`/settings/custom-fields/${id}`, body),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['settings-custom-fields'] }) },
  })
}

export function useDeleteCustomField() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (id: string) =>
      apiClient.delete<{ id: string; removed: boolean }>(`/settings/custom-fields/${id}`),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['settings-custom-fields'] }) },
  })
}

export function useCustomConnectionsQuery(category: CustomConnectionCategory) {
  return useQuery({
    queryKey: ['settings-custom-connections', category],
    queryFn: ({ signal }) =>
      apiClient.get<CustomConnection[]>(`/settings/custom-connections?category=${category}`, signal),
  })
}

export function useCreateCustomConnection() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (body: {
      category: CustomConnectionCategory
      group_key?: CustomConnectionGroupKey | null
      label: string
      endpoint_url?: string | null
      fields?: Record<string, string>
    }) => apiClient.post<CustomConnection>('/settings/custom-connections', body),
    onSuccess: (_data, variables) => {
      qc.invalidateQueries({ queryKey: ['settings-custom-connections', variables.category] })
    },
  })
}

export function useUpdateCustomConnection() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ id, category, ...body }: {
      id: string
      category: CustomConnectionCategory
      group_key?: CustomConnectionGroupKey | null
      label?: string
      endpoint_url?: string | null
      fields?: Record<string, string>
    }) => apiClient.patch<CustomConnection>(`/settings/custom-connections/${id}`, { ...body, category }),
    onSuccess: (_data, variables) => {
      qc.invalidateQueries({ queryKey: ['settings-custom-connections', variables.category] })
    },
  })
}

export function useDeleteCustomConnection() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ id }: { id: string; category: CustomConnectionCategory }) =>
      apiClient.delete<{ id: string; removed: boolean }>(`/settings/custom-connections/${id}`),
    onSuccess: (_data, variables) => {
      qc.invalidateQueries({ queryKey: ['settings-custom-connections', variables.category] })
    },
  })
}
