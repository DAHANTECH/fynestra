import type { GeneratorStatus, ParitaetAntwort, ParitaetStatus } from '@/lib/api/ustvaParitaet'

export const GENERATOR_SPERRE = 'Eigener UStVA-Rechner: abweichend, gesperrt. Maßgeblich ist der Steuerpaket-Generator.'

export function eigenerRechnerGesperrt(status: {
  data?: GeneratorStatus; isError: boolean; isFetching: boolean
}): boolean {
  return status.isError || status.isFetching || status.data?.generator_eingerichtet !== false
}

export const paritaetStatustexte: Record<ParitaetStatus, string> = {
  gleich: 'gleich',
  abweichend: 'abweichend',
  nicht_geprueft: 'nicht geprüft',
  kein_soll: 'kein Sollwert',
  fehlt_im_generator: 'fehlt im Generator',
}

export function istMonatszeitraum(zeitraum: string): boolean {
  return /^\d{4}-(0[1-9]|1[0-2])$/.test(zeitraum)
}

export function passendeParitaet(antwort: ParitaetAntwort | undefined, zeitraum: string): ParitaetAntwort | undefined {
  return istMonatszeitraum(zeitraum) && antwort?.monat === zeitraum ? antwort : undefined
}

/** Betrag deutsch anzeigen, rein über den Text: Tausenderpunkt, Komma, mindestens zwei
 * Nachkommastellen bei Beträgen mit Nachkommateil. Nie runden oder kürzen (Datenwahrheit). */
export function kennzahlAnzeige(wert: string | null): string {
  if (wert === null) return '–'
  const treffer = /^(-?)(\d+)(?:\.(\d+))?$/.exec(wert)
  if (!treffer) return wert
  const [, vorzeichen, ganz, bruch] = treffer
  const gruppiert = ganz.replace(/\B(?=(\d{3})+(?!\d))/g, '.')
  return vorzeichen + gruppiert + (bruch === undefined ? '' : ',' + bruch.padEnd(2, '0'))
}

export const paritaetStatusfarbe: Record<ParitaetStatus, string> = {
  gleich: 'var(--color-success)',
  abweichend: 'var(--color-danger)',
  fehlt_im_generator: 'var(--color-danger)',
  nicht_geprueft: 'var(--color-text-muted)',
  kein_soll: 'var(--color-text-muted)',
}
