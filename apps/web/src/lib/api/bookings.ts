import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { apiClient } from './client'
import type { BookingItem, BookingFilters, BookingMatchReviewStatus } from './types'

export interface BookingYearsResponse {
  years: number[]
  fallback_year: number
}

export function useBookingsQuery(filters: BookingFilters) {
  const params = new URLSearchParams()
  if (filters.status)            params.set('status', filters.status)
  if (filters.search)            params.set('search', filters.search)
  if (filters.year)              params.set('year',   String(filters.year))
  const qs = params.toString()

  return useQuery({
    queryKey: ['bookings', filters],
    queryFn: ({ signal }) =>
      apiClient.get<BookingItem[]>(`/bookings${qs ? `?${qs}` : ''}`, signal),
    placeholderData: prev => prev,
  })
}

export function useBookingYearsQuery() {
  return useQuery({
    queryKey: ['bookings-years'],
    queryFn: ({ signal }) =>
      apiClient.get<BookingYearsResponse>('/bookings/years', signal),
    staleTime: 60_000,
  })
}

export interface BookingMatchReviewRequest {
  suggestion_id: string
  status: BookingMatchReviewStatus
  note?: string | null
}

export interface BookingMatchReviewResponse {
  booking: BookingItem
  note: string
}

export interface DocumentMatchRunRequest {
  year?: number | null
}

export interface DocumentMatchRunResponse {
  id: string
  scope_year: number | null
  status: 'success' | 'noop' | 'partial' | 'error'
  bookings_scanned: number
  suggestions_active: number
  suggestions_created: number
  suggestions_updated: number
  suggestions_stale: number
  error_count: number
  message: string
}

export function useReviewBookingMatchSuggestion() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ bookingId, body }: { bookingId: string; body: BookingMatchReviewRequest }) => (
      apiClient.post<BookingMatchReviewResponse>(
        `/bookings/${encodeURIComponent(bookingId)}/match-review`,
        body,
      )
    ),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['bookings'] })
    },
  })
}

export function useRunDocumentMatching() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: DocumentMatchRunRequest) => (
      apiClient.post<DocumentMatchRunResponse>('/bookings/matching-run', body)
    ),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['bookings'] })
    },
  })
}
