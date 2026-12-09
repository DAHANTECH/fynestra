import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { apiClient } from '@/lib/api/client'
import type {
  ReceiptBookingLinkResponse,
  ReceiptCreate,
  ReceiptItem,
  ReceiptSourceImportResponse,
  ReceiptSourceSearchResult,
  ReceiptSourceSearchService,
  ReceiptStatus,
  ReceiptUpdate,
} from '@/lib/api/types'

interface UseReceiptsQueryParams {
  status?: ReceiptStatus | ''
  year?: number
  includeUndated?: boolean
}

function buildReceiptsQueryString(params: UseReceiptsQueryParams): string {
  const search = new URLSearchParams()
  if (params.status) search.set('status', params.status)
  if (!params.includeUndated && params.year) search.set('year', String(params.year))
  const query = search.toString()
  return query ? `?${query}` : ''
}

export function useReceiptsQuery(params: UseReceiptsQueryParams) {
  const queryString = buildReceiptsQueryString(params)
  return useQuery({
    queryKey: ['receipts', params.status || '', params.year || null, params.includeUndated ? 'undated' : 'dated'],
    queryFn: ({ signal }) => apiClient.get<ReceiptItem[]>(`/receipts${queryString}`, signal),
    placeholderData: prev => prev,
  })
}

export function useUpdateReceipt() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ receiptId, body }: { receiptId: string; body: ReceiptUpdate }) => (
      apiClient.patch<ReceiptItem>(`/receipts/${receiptId}`, body)
    ),
    onSuccess: (updated) => {
      queryClient.setQueryData<ReceiptItem | undefined>(['receipt', updated.id], updated)
      queryClient.invalidateQueries({ queryKey: ['receipts'] })
      queryClient.invalidateQueries({ queryKey: ['bookings'] })
    },
  })
}

export function useCreateReceipt() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: ReceiptCreate) => apiClient.post<ReceiptItem>('/receipts', body),
    onSuccess: (created) => {
      queryClient.setQueryData<ReceiptItem | undefined>(['receipt', created.id], created)
      queryClient.invalidateQueries({ queryKey: ['receipts'] })
      queryClient.invalidateQueries({ queryKey: ['bookings'] })
    },
  })
}

export function useReceiptSourceSearch() {
  return useMutation({
    mutationFn: ({ receiptId, service }: { receiptId: string; service: ReceiptSourceSearchService }) => (
      apiClient.get<ReceiptSourceSearchResult>(
        `/receipts/${encodeURIComponent(receiptId)}/source-search?service=${encodeURIComponent(service)}`,
      )
    ),
  })
}

export function useReceiptSourceImport() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ receiptId, service, hitId }: { receiptId: string; service: 'google_drive' | 'gmail'; hitId: string }) => (
      apiClient.post<ReceiptSourceImportResponse>(
        `/receipts/${encodeURIComponent(receiptId)}/source-import`,
        { service, hit_id: hitId },
      )
    ),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['receipts'] })
    },
  })
}

export function useLinkReceiptToBooking() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ receiptId, bookingId }: { receiptId: string; bookingId: string }) => (
      apiClient.post<ReceiptBookingLinkResponse>(
        `/receipts/${encodeURIComponent(receiptId)}/link-booking`,
        { booking_id: bookingId },
      )
    ),
    onSuccess: (result) => {
      queryClient.setQueryData<ReceiptItem | undefined>(['receipt', result.receipt.id], result.receipt)
      queryClient.invalidateQueries({ queryKey: ['receipts'] })
      queryClient.invalidateQueries({ queryKey: ['bookings'] })
    },
  })
}
