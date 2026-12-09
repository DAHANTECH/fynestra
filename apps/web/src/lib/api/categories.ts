import { useQuery } from '@tanstack/react-query'
import { apiClient } from './client'

interface Category {
  id: string
  name: string
  cost_type: string
  tax_relevant: boolean
  sort_order: number
}

export function useCategoriesQuery() {
  return useQuery({
    queryKey: ['categories'],
    queryFn: ({ signal }) => apiClient.get<Category[]>('/categories', signal),
    staleTime: 5 * 60_000,  // Kategorien ändern sich selten
  })
}
