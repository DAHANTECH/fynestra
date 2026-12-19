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
