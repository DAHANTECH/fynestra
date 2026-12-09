import type { Vorschau } from '@/lib/api/fahrten'

export function vorschauText(v: Vorschau) {
  return `${v.zaehler.neu} neu, ${v.zaehler.dublette} bereits vorhanden, ${v.zaehler.fehler} fehlerhaft`
}
export function kannUebernehmen(v: Vorschau | undefined, laeuft: boolean) {
  return !!v && v.zaehler.neu > 0 && !laeuft
}
export function fehlerText(fehler: unknown) {
  return fehler instanceof Error ? fehler.message : 'Import fehlgeschlagen. Datei und Format prüfen.'
}
