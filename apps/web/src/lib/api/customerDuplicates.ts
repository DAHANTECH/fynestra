import { useQuery } from '@tanstack/react-query'
import { apiClient } from './client'
import type { CustomerRow } from './customers'


export interface CustomerDuplicateSnapshot {
  id: string
  name: string
  display_name: string | null
  email: string | null
  phone: string | null
  plz: string | null
  ort: string | null
  land: string | null
  status: CustomerRow['status']
  external_source: string | null
  external_id: string | null
  first_order_date: string | null
  last_order_date: string | null
  order_count: number
  revenue_brutto: number
  testimonial_status: CustomerRow['testimonial_status']
  merged_into_customer_id: string | null
}

export interface CustomerDuplicateCandidate {
  review_key: string
  left_customer: CustomerDuplicateSnapshot
  right_customer: CustomerDuplicateSnapshot
  suggested_primary_customer_id: string
  confidence: number
  reasons: string[]
  reason_labels: string[]
}

export interface CustomerDuplicateDecisionPayload {
  customer_a_id: string
  customer_b_id: string
  reason?: string | null
}

export interface CustomerDuplicateMergePayload {
  primary_customer_id: string
  secondary_customer_id: string
  reason?: string | null
}

export interface CustomerDuplicateActionResponse {
  decision: 'merged' | 'keep_separate'
  primary_customer: CustomerRow
  secondary_customer_id: string
}

export function useCustomerDuplicatesQuery(limit = 200) {
  return useQuery({
    queryKey: ['customer-duplicates', limit],
    queryFn: ({ signal }) =>
      apiClient.get<CustomerDuplicateCandidate[]>(`/customers/review/duplicates?limit=${limit}`, signal),
    staleTime: 60_000,
  })
}

export function dismissCustomerDuplicate(payload: CustomerDuplicateDecisionPayload) {
  return apiClient.post<CustomerDuplicateActionResponse>('/customers/review/duplicates/dismiss', payload)
}

export function mergeCustomerDuplicate(payload: CustomerDuplicateMergePayload) {
  return apiClient.post<CustomerDuplicateActionResponse>('/customers/review/duplicates/merge', payload)
}
