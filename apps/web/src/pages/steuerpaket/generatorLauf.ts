import type { GeneratorLaufAntwort } from '@/lib/api/steuerpaketGenerator'
import type { TaxPackagePeriodKind } from '@/lib/api/taxPackageRuns'

export function generatorZeitraum(periodKind: TaxPackagePeriodKind, jahr: number, index: number): string | null {
  if (!Number.isInteger(jahr) || jahr < 1000 || jahr > 9999 || !Number.isInteger(index)) return null
  if (periodKind === 'monat' && index >= 1 && index <= 12) return `${jahr}-${String(index).padStart(2, '0')}`
  if (periodKind === 'quartal' && index >= 1 && index <= 4) return `${jahr}-Q${index}`
  return null
}

export function bestätigungPasst(zeitraum: string | null, eingabe: string): boolean {
  return zeitraum !== null && /^\d{4}-(0[1-9]|1[0-2]|Q[1-4])$/.test(zeitraum) && eingabe === zeitraum
}

export function generatorErgebnistext(antwort: Pick<GeneratorLaufAntwort, 'ergebnis' | 'art'>): string {
  if (antwort.ergebnis === 'gate_rot') return 'Prüf-Gate rot: Paket nicht versandfertig oder Zeitraum gesperrt'
  if (antwort.ergebnis === 'fehler') return 'Generatorfehler: Ausgabe prüfen'
  return antwort.art === 'probelauf' ? 'Probelauf erfolgreich, keine Drive-Ablage' : 'Steuerpaket erstellt und in Google Drive abgelegt'
}

export const generatorStatusfarbe: Record<GeneratorLaufAntwort['ergebnis'], string> = {
  ok: 'var(--color-success)',
  gate_rot: 'var(--color-warning)',
  fehler: 'var(--color-danger)',
}
