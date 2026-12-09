import { useQuery } from '@tanstack/react-query'
import { apiClient } from './client'

// Einzige Fristenquelle: `fristen.yaml` im DATEV-Datenort (DATEV_DATA_ROOT), gelesen
// über GET /api/fristen-quelle. Gepflegt wird die Datei im DATEV-Repo; FYNESTRA liest
// nur (kein Schreibpfad, keine Mutation).

export interface QuellFrist {
  id: string
  titel: string
  /** ISO YYYY-MM-DD */
  faellig: string
  /** Status wie in der Datei gepflegt, z.B. 'offen' oder 'erledigt'. */
  status: string
}

export interface FristenQuelleAntwort {
  datei: string
  /** Änderungszeit der Datei (ISO, lokale Zeit). */
  stand: string
  fristen: QuellFrist[]
  /** Ungültige Einträge der Datei - werden ausgewiesen, nicht verschluckt. */
  fehler: string[]
}

export function useFristenQuelleQuery() {
  return useQuery({
    queryKey: ['fristen-quelle'],
    queryFn: ({ signal }) => apiClient.get<FristenQuelleAntwort>('/fristen-quelle', signal),
    // Eine fehlende/kaputte Datei ist kein Netzwerk-Wackler - sofort in den Rückfall.
    retry: false,
  })
}
