import type { QuellFrist } from '@/lib/api/fristenQuelle'
import type { CockpitGran } from './cockpit'

// Abgabe-Status einer UVA-Periode aus der einzigen Fristenquelle fristen.yaml.
// Zuordnung über die ID-Konvention der Datei: Monat `ustva-YYYY-MM`, Quartal
// `ustva-YYYY-qN`. Einträge, deren ID mit dieser ID plus '-' beginnt (z.B.
// `ustva-2026-10-zahlung`), gehören als Teilschritte zur selben Periode.
// Kein Treffer heißt "kein Eintrag in der Datei", nicht "offen".

export interface UvaQuellStatus {
  /** Erwartete Haupt-ID der Periode, z.B. 'ustva-2026-10'. */
  id: string
  /** Haupteintrag der Periode, falls vorhanden. */
  haupt: QuellFrist | null
  /** Teilschritte derselben Periode, nach Fälligkeit sortiert. */
  teile: QuellFrist[]
}

export function uvaQuellId(gran: CockpitGran, periode: number, jahr: number): string {
  return gran === 'monat'
    ? `ustva-${jahr}-${String(periode).padStart(2, '0')}`
    : `ustva-${jahr}-q${periode}`
}

export function uvaQuellStatus(
  fristen: QuellFrist[],
  gran: CockpitGran,
  periode: number,
  jahr: number,
): UvaQuellStatus {
  const id = uvaQuellId(gran, periode, jahr)
  const haupt = fristen.find((f) => f.id === id) ?? null
  const teile = fristen
    .filter((f) => f.id.startsWith(`${id}-`))
    .sort((a, b) => (a.faellig < b.faellig ? -1 : a.faellig > b.faellig ? 1 : a.id < b.id ? -1 : 1))
  return { id, haupt, teile }
}

/** Nur der Wert 'erledigt' zählt als erledigt - wie im Steuerkalender. */
export function quellFristErledigt(f: QuellFrist | null): boolean {
  return f?.status === 'erledigt'
}
