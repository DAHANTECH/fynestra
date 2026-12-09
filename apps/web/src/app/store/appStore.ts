import { appStorage } from '@/lib/storage'
import { isDemo } from '@/lib/api/client'
import { create } from 'zustand'
import { persist, createJSONStorage } from 'zustand/middleware'

interface AppState {
  selectedYear: number
  setYear: (year: number) => void
}

export const useAppStore = create<AppState>()(
  persist(
    set => ({
      selectedYear: isDemo ? 2026 : new Date().getFullYear(),
      setYear: (year: number) => set({ selectedYear: year }),
    }),
    { name: 'fynestra-app-state', storage: createJSONStorage(() => appStorage) }
  )
)
