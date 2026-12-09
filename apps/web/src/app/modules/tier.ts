import type { Tier } from './types'

// Aufsteigend: Index = Rang. 'pro' schaltet alles von 'basis' frei.
export const TIER_ORDER: Tier[] = ['basis', 'pro']

/** true, wenn das aktuelle Tier mindestens das geforderte Tier erfuellt. */
export function tierAllows(current: Tier, required: Tier): boolean {
  return TIER_ORDER.indexOf(current) >= TIER_ORDER.indexOf(required)
}

/**
 * Aktuelles Tier dieser Installation. Lokal ueber Vite-ENV (VITE_TIER),
 * Default 'pro' (lokale Vollinstallation). Spaeter ohne Aenderung an Modulen
 * durch eine Backend-Capability-Aufloesung ersetzbar (SaaS-Pfad).
 *
 * ⚠️ FAIL-SAFE bei Tier-Einfuehrung (Codex-Review P2): Default 'pro' ist nur
 * fuer die lokale Einzelinstallation sicher. Sobald echte 'pro'-Module
 * existieren und das Produkt verteilt wird, MUSS der Default auf 'basis'
 * (niedrigstes Tier) gesetzt werden - sonst sieht jede Umgebung ohne
 * explizites VITE_TIER alle Module. In Phase 0 ohne Effekt (alle Module 'basis').
 */
export function getCurrentTier(): Tier {
  const raw = import.meta.env.VITE_TIER
  return raw === 'basis' || raw === 'pro' ? raw : 'pro'
}
