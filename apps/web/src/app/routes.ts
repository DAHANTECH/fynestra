// Zentrale, typisierte Frontend-Navigationspfade. EINZIGE Wahrheit fuer
// Cross-Modul-Links und KPI-Drilldowns: bei Modul-Umbenennungen (KONS) wird
// NUR diese Datei angefasst, statt verstreute String-Literale zu jagen.
//
// NICHT fuer Backend-API-Pfade (apiClient.get('/...')) - die sind serverseitig
// und aendern sich im KONS-Slice nicht.
//
// ID-Mapping alt -> neu (KONS-Renames, Stand nach Task 5):
//   expenses  : /suppliers -> /expenses
//   revenue   : /customers -> /revenue
//   documents : /matching  -> /documents
//   tax       : /taxes     -> /tax

type QueryParams = Record<string, string | number | undefined>

/** Baut einen Query-String in stabiler Schluessel-Reihenfolge. Leere/undefined-Werte fallen raus. */
function qs(params?: QueryParams): string {
  if (!params) return ''
  const pairs = Object.entries(params)
    .filter(([, v]) => v !== undefined && v !== '')
    .map(([k, v]) => `${k}=${encodeURIComponent(String(v))}`)
  return pairs.length ? `?${pairs.join('&')}` : ''
}

export const ROUTES = {
  dashboard: '/dashboard',
  expenses:  (params?: QueryParams) => `/expenses${qs(params)}`,
  documents: '/documents',
  classification: '/klaerung',
  bookings:  (params?: QueryParams) => `/bookings${qs(params)}`,
  receipts:  (params?: QueryParams) => `/receipts${qs(params)}`,
} as const
