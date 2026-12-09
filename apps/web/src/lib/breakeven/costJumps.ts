/**
 * costJumps.ts - Kostensprung-Erkennung BYTE-TREU zu costJumps()/jumpFactor() im Original-Tool
 * (public/tools/breakeven/index.html). Markiert aktive, NICHT-einmalige Firmenposten, deren
 * juengster 2026-Monatswert deutlich (ab jumpPct % ueber dem Median der 2026-Monate) und absolut
 * (>= 15 EUR) ueber dem Ueblichen liegt - nur bei >= 3 Datenpunkten und aktueller Buchung (in den
 * letzten 2 erfassten Monaten).
 *
 * Reine Funktion auf den DB-Items (active/once) + der statischen Matrix FIRM_MONTHLY (mkey-Join)
 * -> differential-faehig gegen das iframe.
 */
import { FIRM_MONTHLY, MON } from './breakevenData'
import { isOneOff } from './freq'
import type { MatrixItem } from './monthMatrix'

const JUMP_MIN_ABS = 15
const JUMP_MIN_PTS = 3

export interface CostJump {
  id: string
  name: string
  /** aktueller (juengster) Monatswert 2026. */
  cur: number
  /** ueblicher Wert = Median der 2026-Monate (>0). */
  med: number
  /** Spaltenindex des Sprung-Monats in m26. */
  ci: number
  /** z.B. 'Jun 2026'. */
  mon: string
  /** Aufschlag in % gegenueber dem Median. */
  pct: number
}

/** Gueltige Kostensprung-Schwelle: number im 20..100-Bereich (= jumpFactor-Clamp-Bereich). Guard fuer
 *  den persistierten jumpPct-View-Pref (in index.tsx geliftet) - haelt einen stale/ungueltigen Wert
 *  auf dem Default, sodass Slider UND Export (die sich den Wert per Prop teilen) nie auseinanderlaufen. */
export function isValidJumpPct(v: unknown): v is number {
  return typeof v === 'number' && v >= 20 && v <= 100
}

/** jumpPct (20..100, Default 40) -> Faktor 1 + pct/100. */
export function jumpFactor(jumpPct: number): number {
  let p = jumpPct
  if (isNaN(p)) p = 40
  if (p < 20) p = 20
  if (p > 100) p = 100
  return 1 + p / 100
}

function median(a: number[]): number {
  const v = a.filter((x) => x > 0).sort((p, q) => p - q)
  if (!v.length) return 0
  const m = Math.floor(v.length / 2)
  return v.length % 2 ? v[m] : (v[m - 1] + v[m]) / 2
}

export function costJumps(items: MatrixItem[], jumpPct: number): CostJump[] {
  const out: CostJump[] = []
  const factor = jumpFactor(jumpPct)
  for (const it of items) {
    // Override-bewusste Einmalig-Unterdrueckung (B4): ein als 1x markierter Posten (per Override
    // ODER Legacy-once) ist kein wiederkehrender Kostensprung. isOneOff = EINE Wahrheit.
    if (!it.active || isOneOff(it.once, it.freq_override)) continue
    const m = FIRM_MONTHLY[it.mkey]
    if (!m) continue
    const b = m.m26 || []
    const n26 = b.length
    if (n26 < 2) continue
    let ci = -1
    for (let i = n26 - 1; i >= 0; i--) {
      if (b[i] > 0) { ci = i; break }
    }
    if (ci < 0 || ci < n26 - 2) continue // keine 2026-Buchung ODER nicht aktuell (vor den letzten 2 Monaten)
    const nz = b.filter((x) => x > 0)
    if (nz.length < JUMP_MIN_PTS) continue
    const med = median(b)
    if (med <= 0) continue
    const cur = b[ci]
    if (cur > med * factor && cur - med >= JUMP_MIN_ABS) {
      out.push({ id: it.id, name: it.name, cur, med, ci, mon: `${MON[ci]} 2026`, pct: Math.round((cur / med - 1) * 100) })
    }
  }
  return out
}

/** Tooltip-Text eines Sprungs (byte-treu jumpTitle). */
export function jumpTitle(j: CostJump): string {
  const f0 = (n: number) => Math.round(n).toLocaleString('de-DE') + ' €'
  return `Kostensprung: ${j.mon} ${f0(j.cur)} liegt ${j.pct}% über dem üblichen Monatswert (${f0(j.med)}). Prüfen: Preiserhöhung, Mehr-Nutzung oder versehentliches Upgrade?`
}
