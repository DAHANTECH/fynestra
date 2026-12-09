import { useQuery } from '@tanstack/react-query'
import { apiClient } from './client'
import type { OverviewResponse } from './types'

export function useOverviewQuery(year: number) {
  return useQuery({
    queryKey: ['overview', year],
    queryFn: ({ signal }) =>
      apiClient.get<OverviewResponse>(`/overview?year=${year}`, signal),
  })
}
