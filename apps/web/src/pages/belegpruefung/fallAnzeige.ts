import type { Ergebnis, Fall, FallStatus, KonfliktGrund } from '@/lib/api/belegpruefung'

export const STATUS_LABEL: Record<FallStatus, string> = {
  konflikt: 'Widersprüchlich',
  offen: 'Offen',
  vertagt: 'Zurückgestellt',
  entschieden: 'Entschieden',
}

/**
 * Die beiden Konfliktarten loesen sich verschieden auf und muessen deshalb
 * verschieden benannt werden: bei 'quellen' genuegt dieser eine Fall, bei
 * 'rollenstreit' braucht es den anderen Fall, in dem derselbe Beleg vorkommt.
 * Eine feste Meldung waere fuer die Haelfte der Faelle sachlich falsch.
 */
export const KONFLIKT_TEXT: Record<KonfliktGrund, string> = {
  '': 'Widersprüchlich',
  quellen: 'Zwei Prüfläufe haben gegensätzlich entschieden',
  rollenstreit: 'Ein Beleg soll hier bleiben und in einem anderen Fall weg',
}

export const ERGEBNIS_LABEL: Record<Ergebnis, string> = {
  entfernen: 'Dublette entfernen',
  alle_behalten: 'Alle behalten',
  komplett_entfernen: 'Komplett entfernen',
  vertagt: 'Zurückgestellt',
  sonstiges: 'Eigene Antwort',
}

/**
 * Anzeigereihenfolge der Warteschlange.
 *
 * Widersprüchliche Fälle zuerst: nur dort haben zwei Prüfläufe gegensätzlich
 * entschieden, und nur dort kostet ein unbemerkter Fehler am Ende einen Beleg in
 * DATEV. Danach das noch Unerledigte, zuletzt das Abgeschlossene.
 *
 * Der Server sortiert bereits so. Diese Funktion hält die Reihenfolge stabil,
 * wenn im Browser gefiltert oder nachgeladen wird - ohne eine zweite
 * Sortierregel zu erfinden.
 */
const RANG: Record<FallStatus, number> = {
  konflikt: 0,
  offen: 1,
  vertagt: 2,
  entschieden: 3,
}

export function statusReihenfolge(a: Fall, b: Fall): number {
  if (RANG[a.status] !== RANG[b.status]) return RANG[a.status] - RANG[b.status]
  if (a.periode_von !== b.periode_von) return a.periode_von < b.periode_von ? -1 : 1
  return a.id < b.id ? -1 : a.id > b.id ? 1 : 0
}
