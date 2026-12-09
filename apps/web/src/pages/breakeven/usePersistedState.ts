import { appStorage } from '@/lib/storage'
import { useCallback, useState } from 'react'

// usePersistedState - drop-in fuer useState, das den Wert in localStorage spiegelt, damit reine
// UI-VIEW-Praeferenzen des Break-Even-Moduls (gewaehltes Jahr, Tab, Sortierung, Sparziel, Dashboard-
// Modus ...) einen Reload ueberleben. BEWUSST localStorage, NICHT die DB: das sind Praesentations-
// Praeferenzen, keine Finanz-/Domaenendaten - sie gehoeren nicht in breakeven_setting (keine
// Domaenen-Vermischung, keine Migration), und die App ist local-first (ein Nutzer/Browser).
// Byte-treu zur localStorage-Persistenz des Original-Tools (save()/load()).
//
// Eine Wahrheit je Pref: localStorage ist die EINZIGE Persistenz dieser View-Toggles (kein
// zweiter Speicher). Lazy-Init + try/catch machen es robust (Private-Mode/voller Speicher -> der
// State lebt dann nur im Arbeitsspeicher, kein Crash). Schluessel sind genamespaced.

const NS = 'fynestra.breakeven.'

// isValid: optionaler Guard gegen STALE/ungueltige gespeicherte Werte. localStorage kann gueltiges
// JSON enthalten, das aber NICHT mehr zur erwarteten Menge passt (alter Build, manuell veraendert,
// geaenderte Union) - ein blindes Cast wuerde z.B. einen unbekannten 'view'/'year' uebernehmen und
// die UI leer/falsch rechnen lassen. Schlaegt der Guard fehl, faellt der Wert auf den Default zurueck.
function read<T>(key: string, fallback: T, isValid?: (v: unknown) => boolean): T {
  try {
    const raw = typeof localStorage !== 'undefined' ? appStorage.getItem(NS + key) : null
    if (raw == null) return fallback
    const parsed: unknown = JSON.parse(raw)
    if (isValid && !isValid(parsed)) return fallback
    return parsed as T
  } catch {
    return fallback
  }
}

export function usePersistedState<T>(
  key: string, fallback: T, isValid?: (v: unknown) => boolean,
): [T, (value: T | ((prev: T) => T)) => void] {
  const [state, setState] = useState<T>(() => read(key, fallback, isValid))
  const set = useCallback((value: T | ((prev: T) => T)) => {
    setState((prev) => {
      const next = typeof value === 'function' ? (value as (p: T) => T)(prev) : value
      try {
        if (typeof localStorage !== 'undefined') appStorage.setItem(NS + key, JSON.stringify(next))
      } catch {
        // localStorage blockiert/voll - Wert bleibt im Speicher (kein Crash, nur keine Persistenz).
      }
      return next
    })
  }, [key])
  return [state, set]
}
