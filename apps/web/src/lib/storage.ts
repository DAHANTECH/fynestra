import { isDemo } from './api/client'

// Die Demo liest auch keine Einstellungen einer vorherigen normalen Sitzung.
const values = new Map<string, string>()
export const appStorage = {
  getItem(key: string): string | null {
    return isDemo ? values.get(key) ?? null : localStorage.getItem(key)
  },
  setItem(key: string, value: string): void {
    if (isDemo) values.set(key, value)
    else localStorage.setItem(key, value)
  },
  removeItem(key: string): void {
    if (isDemo) values.delete(key)
    else localStorage.removeItem(key)
  },
}
